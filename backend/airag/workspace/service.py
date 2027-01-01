"""Per-project workspace management (files under ``<data>/workspaces/<project_id>``)."""

from __future__ import annotations

import hashlib
import os
import stat
import threading
import weakref
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from ..config import Settings
from ..db import Database, loads
from . import safefs
from .archives import ArchiveLimits, ImportReport, export_zip, import_archive
from .safefs import PathError

MAX_EDIT_BYTES = 5 * 1024 * 1024


class WorkspaceError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


class WorkspaceService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.base = settings.workspaces_dir
        self._locks: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()  # as long as somebody holds or waits for one
        self._making = threading.Lock()
        # Told after files were changed: (project, paths or None for "anything", moved=(from, to)). The search index forgets their old content.
        self.on_change: Callable[..., None] | None = None

    def changed(self, project_id: str, paths: Iterable[str] | None = None, *, moved: tuple[str, str] | None = None) -> None:
        if self.on_change is not None:
            self.on_change(project_id, paths, moved=moved)

    def root(self, project_id: str) -> str:
        if not project_id.startswith("p_") or not project_id[2:].isalnum():
            raise WorkspaceError("invalid project id", 400)
        return str(self.base / project_id)

    def ensure(self, project_id: str) -> str:
        r = self.root(project_id)
        p = Path(r)
        if p.is_symlink():
            raise WorkspaceError("workspace root is a symlink", 500)
        p.mkdir(mode=0o755, exist_ok=True)
        return r

    def lock(self, project_id: str) -> threading.RLock:
        """Whoever compares files with what they should be, and then writes, holds this in between. Two that save at the same moment come one after the other."""
        with self._making:
            if (found := self._locks.get(project_id)) is None:
                found = self._locks[project_id] = threading.RLock()
            return found  # type: ignore[no-any-return]

    def quota_bytes(self) -> int:
        return self.settings.sandbox.workspace_quota_mb * 1024 * 1024

    # -- a project that is only looked at -------------------------------------------------
    def read_only(self, project_id: str) -> bool:
        return bool(loads(self.db.scalar("SELECT settings_json FROM projects WHERE id = ?", (project_id,)), {}).get("read_only"))

    def check_writable(self, project_id: str) -> None:
        """Every way to change the files of a project asks here: the editor, uploads, patches, git, commands, the end of an agent run."""
        if self.read_only(project_id):
            raise WorkspaceError("this project is set to read only; its files are not changed until you switch that off", 423)

    # -- browsing ----------------------------------------------------------------------
    def tree(self, project_id: str, sub: str = "", max_entries: int = 5000) -> list[dict[str, Any]]:
        root = self.ensure(project_id)
        try:
            sub = safefs.normalize_rel(sub, allow_empty=True, allow_git=False) if sub else ""
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc
        out = []
        for rel, typ, st in safefs.walk(root, sub, max_entries=max_entries,
                                        skip_dirs={".git", "node_modules", "__pycache__", ".venv"}):
            if rel == ".git" or rel.startswith(".git/"):
                if rel == ".git":
                    out.append({"path": rel, "type": "dir", "size": 0, "mtime": st.st_mtime, "readonly": True})
                continue
            out.append({"path": rel, "type": typ, "size": st.st_size if typ == "file" else 0, "mtime": st.st_mtime,
                        "executable": bool(st.st_mode & stat.S_IXUSR) if typ == "file" else False})
        return out

    def read(self, project_id: str, path: str) -> dict[str, Any]:
        root = self.ensure(project_id)
        try:
            rel = safefs.existing(root, path)
            data = safefs.read_file(root, rel, MAX_EDIT_BYTES)
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc
        except FileNotFoundError as exc:
            raise WorkspaceError("file not found", 404) from exc
        if is_binary(data):
            return {"path": rel, "binary": True, "size": len(data), "sha256": sha256(data), "content": None}
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return {"path": rel, "binary": True, "size": len(data), "sha256": sha256(data), "content": None}
        return {"path": rel, "binary": False, "size": len(data), "sha256": sha256(data), "content": text}

    def read_bytes(self, project_id: str, path: str, max_bytes: int = MAX_EDIT_BYTES) -> bytes:
        root = self.ensure(project_id)
        try:
            return safefs.read_file(root, safefs.existing(root, path), max_bytes)
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc
        except FileNotFoundError as exc:
            raise WorkspaceError("file not found", 404) from exc

    def current_hash(self, project_id: str, path: str) -> str | None:
        """SHA-256 of the file, or None if it does not exist."""
        root = self.ensure(project_id)
        try:
            return sha256(safefs.read_file(root, safefs.existing(root, path), MAX_EDIT_BYTES * 4))
        except FileNotFoundError:
            return None
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc

    def _check_quota(self, root: str, adding: int) -> None:
        if safefs.tree_size(root) + adding > self.quota_bytes():
            raise WorkspaceError("workspace storage quota exceeded", 507)

    # -- editing (direct user edits) ------------------------------------------------------
    def write(self, project_id: str, path: str, content: str | bytes, *, expected_sha256: str | None = None,
              create: bool = True, new: bool = False) -> dict[str, Any]:
        """``new``: only if there is no such file yet. ``expected_sha256``: only if the file is still the one that was read."""
        root = self.ensure(project_id)
        data = content.encode("utf-8") if isinstance(content, str) else content
        if len(data) > MAX_EDIT_BYTES:
            raise WorkspaceError("file too large for the editor", 413)
        self.check_writable(project_id)
        try:
            with self.lock(project_id):
                rel = safefs.existing(root, path)
                self._check_quota(root, len(data))
                if expected_sha256 is not None:
                    cur = self.current_hash(project_id, rel)
                    if cur != expected_sha256:
                        raise WorkspaceError("file changed since it was loaded (conflict)", 409)
                elif not create and not safefs.exists(root, rel):
                    raise WorkspaceError("file not found", 404)
                safefs.write_file(root, rel, data, overwrite=not new)
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc
        except FileExistsError as exc:
            raise WorkspaceError(f"{rel} exists already. It was not changed", 409) from exc
        self.changed(project_id, [rel])
        return {"path": rel, "size": len(data), "sha256": sha256(data)}

    def put_bytes(self, project_id: str, path: str, data: bytes, max_bytes: int, *, replace: bool = True) -> dict[str, Any]:
        """Store an uploaded file (binary allowed) inside the workspace. Without ``replace`` a file of the same name stays as it is."""
        root = self.ensure(project_id)
        if len(data) > max_bytes:
            raise WorkspaceError("file too large", 413)
        self.check_writable(project_id)
        try:
            rel = safefs.normalize_rel(path)
            with self.lock(project_id):
                self._check_quota(root, len(data))
                safefs.write_file(root, rel, data, overwrite=replace)
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc
        except FileExistsError as exc:
            raise WorkspaceError(f"{rel} exists already", 409) from exc
        self.changed(project_id, [rel])
        return {"path": rel, "size": len(data), "sha256": sha256(data)}

    def mkdir(self, project_id: str, path: str) -> None:
        root = self.ensure(project_id)
        self.check_writable(project_id)
        try:
            safefs.mkdir(root, safefs.normalize_rel(path))
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc

    def delete(self, project_id: str, path: str) -> None:
        root = self.ensure(project_id)
        self.check_writable(project_id)
        try:
            with self.lock(project_id):
                rel = safefs.existing(root, path)
                try:
                    safefs.delete(root, rel)
                finally:  # of a folder, some files can be gone also if the rest could not be deleted
                    self.changed(project_id, [rel])
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc
        except FileNotFoundError as exc:
            raise WorkspaceError("not found", 404) from exc

    def rename(self, project_id: str, src: str, dst: str) -> None:
        root = self.ensure(project_id)
        self.check_writable(project_id)
        try:
            with self.lock(project_id):
                old, new = safefs.existing(root, src), safefs.normalize_rel(dst)
                if new.startswith(f"{old}/"):
                    raise WorkspaceError("a folder cannot be moved into itself")
                safefs.rename(root, old, new)
                self.changed(project_id, moved=(old, new))
        except PathError as exc:
            raise WorkspaceError(str(exc)) from exc
        except FileExistsError as exc:
            raise WorkspaceError("destination exists", 409) from exc
        except FileNotFoundError as exc:
            raise WorkspaceError("not found", 404) from exc

    # -- archives ----------------------------------------------------------------------
    def import_archive(self, project_id: str, archive: Path, *, prefix: str = "", overwrite: bool = False
                       ) -> ImportReport:
        root = self.ensure(project_id)
        self.check_writable(project_id)
        s = self.settings
        limits = ArchiveLimits(max_files=s.max_zip_files, max_total_bytes=s.max_zip_uncompressed_mb * 1024 * 1024,
                               max_file_bytes=min(100, s.max_zip_uncompressed_mb) * 1024 * 1024,
                               max_ratio=s.max_zip_ratio)
        current = safefs.tree_size(root)
        limits.max_total_bytes = min(limits.max_total_bytes, max(0, self.quota_bytes() - current))
        with self.lock(project_id):
            try:
                return import_archive(root, archive, prefix=prefix, overwrite=overwrite, limits=limits)
            finally:
                self.changed(project_id)

    def export(self, project_id: str, sub: str = "", include_git: bool = False):
        root = self.ensure(project_id)
        return export_zip(root, sub, include_git=include_git, max_total_bytes=self.quota_bytes() * 2)

    def usage(self, project_id: str) -> dict[str, int]:
        root = self.ensure(project_id)
        return {"bytes": safefs.tree_size(root), "quota_bytes": self.quota_bytes()}

    def host_path(self, project_id: str) -> str:
        """Path of the workspace as seen by the Docker daemon (for bind mounts)."""
        hr = self.settings.sandbox.host_workspace_root
        return os.path.join(hr, project_id) if hr else self.root(project_id)
