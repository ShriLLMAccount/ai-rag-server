"""Uploaded file storage (attachments and project documents).

Files are stored under random names in ``<data>/uploads``; user-supplied
filenames are only metadata. Size is enforced while streaming to disk.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, BinaryIO

from .. import privacy
from ..db import Database, new_id, now

IMAGE_MAGIC = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
}

OFFICE = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsm": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}

_RESERVED_WIN = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class UploadError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def sanitize_filename(name: str, max_len: int = 200) -> str:
    """Return a display-safe base filename (no directories or control chars)."""
    name = unicodedata.normalize("NFC", name or "")
    name = name.replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*\x00')
    name = re.sub(r"\s+", " ", name).strip().strip(".")
    if not name or name.lower().split(".")[0] in _RESERVED_WIN:
        name = f"file_{name}" if name else "file"
    if len(name) > max_len:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: max_len - len(ext) - 1] + "." + ext) if dot and len(ext) < 16 else name[:max_len]
    return name


def sniff_mime(filename: str, head: bytes) -> str:
    for magic, mime in IMAGE_MAGIC.items():
        if head.startswith(magic):
            return mime
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    lower = filename.lower()
    if lower.endswith(".zip"):
        return "application/zip"
    for ext, mime in OFFICE.items():
        if lower.endswith(ext):
            return mime
    if b"\x00" in head[:4096]:
        return "application/octet-stream"
    if lower.endswith((".md", ".markdown")):
        return "text/markdown"
    return "text/plain"


def hand_over(db: Database, f: Any, conversation_id: str, project_id: str | None) -> None:
    """Part of a transaction: from now on this is an attachment of that conversation, in its project. When it leaves a project, the
    protection that came from there stays with it."""
    old = db.scalar("SELECT classification FROM projects WHERE id = ?", (f["project_id"],)) if f["project_id"] != project_id else None
    db.execute("UPDATE files SET kind = 'attachment', conversation_id = ?, project_id = ?, classification = ? WHERE id = ?",
               (conversation_id, project_id, privacy.most_restrictive([f["classification"], old]), f["id"]))


class FileStore:
    def __init__(self, db: Database, uploads_dir: Path, max_bytes: int) -> None:
        self.db = db
        self.dir = uploads_dir
        self.max_bytes = max_bytes

    def save(self, owner_id: str, stream: BinaryIO, filename: str, *, project_id: str | None,
             conversation_id: str | None, classification: str, kind: str, once: bool = False) -> dict[str, Any]:
        """``once``: if the project has a document with this content, that one is returned (``already_there``), and nothing is stored."""
        fid = new_id("f_")
        storage = f"{fid}.bin"
        dest = self.dir / storage
        h = hashlib.sha256()
        size = 0
        head = b""
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = stream.read(1 << 16)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise UploadError(f"file exceeds the {self.max_bytes // (1024 * 1024)} MB limit", 413)
                    if len(head) < 8192:
                        head += chunk[: 8192 - len(head)]
                    h.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())  # the record that follows is flushed too: it must not outlive its file
            fd = os.open(self.dir, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        name = sanitize_filename(filename)
        mime = sniff_mime(name, head)
        rec = {"id": fid, "filename": name, "mime": mime, "size": size, "sha256": h.hexdigest(),
               "project_id": project_id, "conversation_id": conversation_id, "classification": classification,
               "kind": kind, "created_at": now()}
        try:
            # Looked up and recorded in one transaction: of several requests at the same moment, one stores it and the others find it.
            with self.db.tx():
                same = self.same_as(owner_id, project_id, rec["sha256"]) if once and project_id else None
                if same is None:
                    self.db.execute(
                        "INSERT INTO files(id, owner_id, project_id, conversation_id, filename, mime, size, sha256, storage_name,"
                        " classification, kind, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (fid, owner_id, project_id, conversation_id, name, mime, size, rec["sha256"], storage, classification,
                         kind, rec["created_at"]),
                    )
                elif (cls := privacy.most_restrictive([same["classification"], classification])) != same["classification"]:
                    same["classification"] = cls
                    self.db.execute("UPDATE files SET classification = ? WHERE id = ?", (cls, same["id"]))
                    self.db.execute("UPDATE documents SET classification = ? WHERE project_id = ? AND source = 'upload' AND source_ref = ?",
                                    (cls, project_id, same["id"]))
        except BaseException:
            dest.unlink(missing_ok=True)  # no record would ever lead to it
            raise
        if same is not None:
            dest.unlink(missing_ok=True)
            return {**{k: same[k] for k in rec}, "already_there": True}
        return rec

    def get(self, owner_id: str, file_id: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM files WHERE id = ? AND owner_id = ?", (file_id, owner_id))
        return dict(r) if r else None

    def delete(self, owner_id: str, file_id: str) -> bool:
        f = self.get(owner_id, file_id)
        if f is None:
            return False
        self.db.execute("DELETE FROM files WHERE id = ?", (file_id,))
        (self.dir / f["storage_name"]).unlink(missing_ok=True)
        return True

    def release(self, owner_id: str, project_id: str | None, conversation_id: str | None = None) -> list[dict[str, Any]]:
        """Part of the transaction that deletes this project, or only this conversation of it. An attachment that a conversation which stays
        still uses goes to that one. The records of the others are deleted; the caller removes their contents once that is settled."""
        goes, key = ("c.id = ?", conversation_id) if conversation_id else ("c.project_id = ?", project_id)
        files = self.db.query(f"SELECT f.*, c.project_id AS used_in, c.id IS NOT NULL AND ({goes}) IS NOT 1 AS used FROM files f"  # noqa: S608 - fixed texts
                              f" LEFT JOIN conversations c ON c.id = f.conversation_id AND f.kind = 'attachment' WHERE f.owner_id = ? AND ({goes}"
                              + ("" if conversation_id else " OR f.project_id = ?") + ")", (key, owner_id, key, *([] if conversation_id else [project_id])))
        users: dict[str, tuple[str, str | None]] = {}  # looked up once for all files: a project can have thousands
        for r in self.db.query("SELECT json_extract(a.value, '$.id') AS file_id, c.id, c.project_id FROM conversations c"  # noqa: S608
                               " JOIN messages m ON m.conversation_id = c.id, json_each(m.attachments_json) a"
                               f" WHERE c.owner_id = ? AND ({goes}) IS NOT 1 ORDER BY c.project_id IS NOT ?, c.created_at",
                               (owner_id, key, project_id)) if files else []:
            users.setdefault(r["file_id"], (r["id"], r["project_id"]))
        gone = []
        for f in files:
            if user := (f["conversation_id"], f["used_in"]) if f["used"] else users.get(f["id"]):
                hand_over(self.db, f, *user)
            else:
                self.db.execute("DELETE FROM files WHERE id = ?", (f["id"],))
                gone.append(dict(f))
        return gone

    def remove_contents(self, files: list[dict[str, Any]]) -> None:
        """Of records that are deleted. What an interruption leaves is found by the clean-up, because no record names it."""
        for f in files:
            self.path(f).unlink(missing_ok=True)

    def same_as(self, owner_id: str, project_id: str, sha256: str) -> dict[str, Any] | None:
        """A document of the project with exactly this content, which is really there."""
        for r in self.db.query("SELECT * FROM files WHERE owner_id = ? AND project_id = ? AND kind = 'document' AND sha256 = ? ORDER BY created_at",
                               (owner_id, project_id, sha256)):
            with contextlib.suppress(OSError), self.path(dict(r)).open("rb") as content:
                if hashlib.file_digest(content, "sha256").hexdigest() == sha256:
                    return dict(r)
        return None

    def replace(self, owner_id: str, old: dict[str, Any], new: dict[str, Any]) -> None:
        """``new`` takes the place of ``old`` in the index, and never with less protection."""
        with self.db.tx() as c:
            c.execute("UPDATE files SET classification = ? WHERE id = ?", (privacy.most_restrictive([old["classification"], new["classification"]]), new["id"]))
            c.execute("DELETE FROM documents WHERE project_id = ? AND source = 'upload' AND source_ref = ?", (new["project_id"], new["id"]))
            c.execute("UPDATE documents SET source_ref = ?, sha256 = '', mtime = 0 WHERE project_id = ? AND source = 'upload' AND source_ref = ?",
                      (new["id"], new["project_id"], old["id"]))
        self.delete(owner_id, old["id"])

    def path(self, f: dict[str, Any]) -> Path:
        return self.dir / f["storage_name"]
