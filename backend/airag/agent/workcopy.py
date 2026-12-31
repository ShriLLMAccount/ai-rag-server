"""The two scratch projects of a run.

*Working copy*: made once from the project, changed only by patches a person approved. *Test copy*: made from the working copy
before every execution; sandboxed code can write only there, so what it does never reaches the result.

Both are rows in ``projects`` with ``kind = 'agent_copy'``, which lets the patch and execution services handle them like any
project. They are not listed, not indexed and removed with the run.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
from pathlib import Path
from typing import Any

from ..core.redaction import is_secret_path
from ..db import Database, loads, new_id, now
from ..workspace import safefs
from ..workspace.service import WorkspaceService, sha256

log = logging.getLogger("airag.agent")

SKIP_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    ".hypothesis",
    "node_modules",
    ".venv",
    "venv",
    ".idea",
    ".vscode",
}


NO_FILE = "no regular file"  # in place of a hash


class CopyError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def remove_tree(root: Path) -> bool:
    """Delete a directory in which a test run may have left directories without write permission. Never follows links."""
    try:
        shutil.rmtree(root)
    except FileNotFoundError:
        pass
    except OSError:
        for base, dirs, _ in os.walk(root):  # does not enter linked directories
            for p in (base, *(os.path.join(base, d) for d in dirs)):
                if not os.path.islink(p):
                    with contextlib.suppress(OSError):
                        os.chmod(p, 0o700)
        shutil.rmtree(root, ignore_errors=True)
    return not root.exists()


class WorkCopies:
    def __init__(self, db: Database, ws: WorkspaceService, *, max_files: int, max_mb: int) -> None:
        self.db = db
        self.ws = ws
        self.max_files = max_files
        self.max_bytes = max_mb * 1024 * 1024

    def _new_project(self, run: dict[str, Any], what: str) -> str:
        pid = new_id("p_")
        t = now()
        self.db.execute(
            "INSERT INTO projects(id, owner_id, name, description, classification, settings_json, created_at,"
            " updated_at, kind, parent_id) VALUES (?,?,?,?,?,'{}',?,?,'agent_copy',?)",
            (
                pid,
                run["owner_id"],
                f"{what} of {run['title']}"[:200],
                run["id"],
                run["classification"],
                t,
                t,
                run["project_id"],
            ),
        )
        return pid

    def _clear(self, project_id: str) -> str:
        root = Path(self.ws.root(project_id))
        if root.is_symlink():
            raise CopyError("the directory of the copy is a symlink")
        if not remove_tree(root):
            raise CopyError("the files of an earlier copy belong to another system user and cannot be deleted")
        return self.ws.ensure(project_id)

    def create(self, run: dict[str, Any]) -> dict[str, Any]:
        """Make the working copy and record what the project looked like. Safe to repeat after an interruption."""
        src = self.ws.ensure(run["project_id"])
        files: list[str] = []
        left_out: list[tuple[str, int, str]] = []
        total = 0
        most = self.max_files * 5
        for n, (rel, typ, st) in enumerate(safefs.walk(src, max_entries=most + 1, skip_dirs=SKIP_DIRS)):
            if n >= most:
                raise CopyError(f"the project is too large for an agent run (more than {most} files, directories and links)")
            if typ == "dir":
                continue
            if typ != "file":
                left_out.append((rel, 0, "symbolic link" if typ == "symlink" else "not a regular file"))
            elif is_secret_path(rel):
                left_out.append((rel, st.st_size, "looks like a credential file"))
            elif rel.endswith((".pyc", ".pyo")):
                continue
            else:
                files.append(rel)
                total += st.st_size
            if len(files) > self.max_files or total > self.max_bytes:
                raise CopyError(
                    f"the project is too large for an agent run (limits: {self.max_files} files, "
                    f"{self.max_bytes // 1024 // 1024} MB); work on a smaller project or raise the limits"
                )
        copy_id = run.get("copy_id")
        if not copy_id or not self.db.one("SELECT 1 FROM projects WHERE id=? AND kind='agent_copy'", (copy_id,)):
            copy_id = self._new_project(run, "Working copy")
            self.db.execute("UPDATE agent_runs SET copy_id=? WHERE id=?", (copy_id, run["id"]))
            run["copy_id"] = copy_id
        dst = self._clear(copy_id)
        rows: list[tuple[Any, ...]] = [(run["id"], p, "", size, 0, why) for p, size, why in left_out[:1000]]
        for rel, data, problem in safefs.copy_files(src, dst, files, self.max_bytes):
            rows.append(
                (
                    run["id"],
                    rel,
                    sha256(data) if data is not None else "",
                    len(data or b""),
                    int(data is not None),
                    problem,
                )
            )
        with self.db.tx() as c:
            c.execute("DELETE FROM agent_base_files WHERE run_id=?", (run["id"],))
            c.executemany(
                "INSERT INTO agent_base_files(run_id, path, sha256, size, copied, note) VALUES (?,?,?,?,?,?)", rows
            )
        return {
            "files": sum(1 for r in rows if r[4]),
            "bytes": total,
            "left_out": [{"path": p, "why": w} for p, _, w in left_out[:50]],
            "left_out_count": len(left_out),
        }

    def fresh_test_copy(self, run: dict[str, Any], without: dict[str, str | None] | None = None) -> str:
        """An empty directory filled from the working copy: nothing that earlier test runs left behind survives. ``without``: files
        that get their original text back (``None``: did not exist), to see what the tests say without the change."""
        pid, dst = run.get("test_copy_id"), ""
        if pid and self.db.one("SELECT 1 FROM projects WHERE id=? AND kind='agent_copy'", (pid,)):
            with contextlib.suppress(CopyError):  # what the sandbox's user wrote may not be ours to delete
                dst = self._clear(pid)
        if not dst:
            pid = self._new_project(run, "Test copy")
            self.db.execute("UPDATE agent_runs SET test_copy_id=? WHERE id=?", (pid, run["id"]))
            run["test_copy_id"] = pid
            dst = self._clear(pid)
        src = self.root(run)
        files = [rel for rel, typ, _ in safefs.walk(src, max_entries=self.max_files * 6) if typ == "file"]
        for rel, data, problem in safefs.copy_files(src, dst, files, self.max_bytes):
            if data is None:
                raise CopyError(f"{rel} could not be copied: {problem}")
        for rel, text in (without or {}).items():
            if text is not None:
                safefs.write_file(dst, rel, text.encode())
            elif safefs.exists(dst, rel):
                safefs.delete(dst, rel)
        return pid

    def fingerprint(self, run: dict[str, Any]) -> str:
        """Names the exact content of the working copy; an approved command is only valid for the content it was shown with."""
        root = self.root(run)
        parts = []
        try:
            for rel, typ, _ in safefs.walk(root, max_entries=self.max_files * 6):
                if typ == "file":
                    parts.append(f"{rel}\0{sha256(safefs.read_file(root, rel, self.max_bytes))}")
        except (FileNotFoundError, NotADirectoryError) as exc:  # a run that ends takes its copy away while somebody looks at it
            raise CopyError("the working copy of this run was changed while it was read") from exc
        return sha256("\n".join(sorted(parts)).encode())

    def drift(self, run: dict[str, Any], paths: list[str] | None = None) -> list[str]:
        """Files of the project that are not what they were when the working copy was made. ``paths``: look only at these."""
        base = {
            r["path"]: (r["sha256"], r["copied"])
            for r in self.db.query("SELECT path, sha256, copied FROM agent_base_files WHERE run_id=?", (run["id"],))
        }
        if paths is None:
            root = self.ws.ensure(run["project_id"])
            here = [
                rel
                for rel, typ, _ in safefs.walk(root, max_entries=self.max_files * 6, skip_dirs=SKIP_DIRS)
                if typ == "file" and not is_secret_path(rel) and not rel.endswith((".pyc", ".pyo"))
            ]
            paths = sorted(set(here) | {p for p, (sha, copied) in base.items() if copied and sha})
        out = []
        for p in paths:
            sha, copied = base.get(p, ("", 1))
            if (copied or not sha) and self.read(run, p)[0] != sha:
                out.append(p)
        return out

    def read(self, run: dict[str, Any], path: str) -> tuple[str, bytes | None]:
        """A file of the project as it is now: hash and content. No hash: there is none; ``NO_FILE``: something else is there."""
        try:
            data = safefs.read_file(self.ws.ensure(run["project_id"]), path, self.max_bytes)
        except (FileNotFoundError, NotADirectoryError):
            return "", None
        except (OSError, safefs.PathError):
            return NO_FILE, None
        return sha256(data), data

    def exists(self, run: dict[str, Any]) -> bool:
        """Is the working copy still there? An empty directory in its place would look as if everything had been deleted."""
        root = Path(self.ws.root(run["copy_id"])) if run["copy_id"] else None
        if root is None or not root.is_dir():
            return False
        gone: set[str] = set()
        for r in self.db.query(
            "SELECT files_json FROM patches WHERE project_id=? AND status='applied' ORDER BY applied_at", (run["copy_id"],)
        ):
            for f in loads(r["files_json"], []):
                gone.add(f["path"]) if f["op"] == "delete" else gone.discard(f["path"])
        rows = self.db.query(
            "SELECT path FROM agent_base_files WHERE run_id=? AND copied=1 AND sha256 NOT IN ('', ?) LIMIT 300", (run["id"], NO_FILE)
        )
        there = [r["path"] for r in rows if r["path"] not in gone]
        return not there or any(safefs.exists(str(root), p) for p in there)

    def root(self, run: dict[str, Any]) -> str:
        """The directory of the working copy. Never creates it."""
        if not self.exists(run):
            raise CopyError(
                "the working copy of this run no longer exists (was it restored from a backup without workspaces?)"
            )
        return str(self.ws.root(run["copy_id"]))

    def empty(self, run: dict[str, Any]) -> None:
        """Delete the files and the map of the copies, but keep the record of the patches."""
        for pid in self._of(run["id"]):
            remove_tree(Path(self.ws.root(pid)))
            for r in self.db.query("SELECT id FROM patches WHERE project_id=?", (pid,)):
                shutil.rmtree(self.ws.settings.patch_backups_dir / r["id"], ignore_errors=True)
            for table in ("repo_refs", "repo_symbols", "repo_files"):
                self.db.execute(f"DELETE FROM {table} WHERE project_id=?", (pid,))  # noqa: S608 - fixed names

    def _of(self, run_id: str) -> list[str]:
        """The scratch copies of a run; their description is the run's id."""
        q = "SELECT id FROM projects WHERE kind='agent_copy' AND description=?"
        return [r["id"] for r in self.db.query(q, (run_id,))]

    def remove(self, run: dict[str, Any]) -> None:
        for pid in self._of(run["id"]):
            patches = [r["id"] for r in self.db.query("SELECT id FROM patches WHERE project_id=?", (pid,))]
            remove_tree(Path(self.ws.root(pid)))
            for p in patches:
                shutil.rmtree(self.ws.settings.patch_backups_dir / p, ignore_errors=True)
            self.db.execute("DELETE FROM projects WHERE id=? AND kind='agent_copy'", (pid,))

    def remove_orphans(self) -> int:
        """Scratch projects whose run no longer exists (a deletion that was interrupted)."""
        rows = self.db.query(
            "SELECT id FROM projects WHERE kind='agent_copy' AND description NOT IN (SELECT id FROM agent_runs)"
        )
        for r in rows:
            remove_tree(Path(self.ws.root(r["id"])))
            self.db.execute("DELETE FROM projects WHERE id=? AND kind='agent_copy'", (r["id"],))
        return len(rows)
