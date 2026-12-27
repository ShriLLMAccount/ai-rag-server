"""Uploaded file storage (attachments and project documents).

Files are stored under random names in ``<data>/uploads``; user-supplied
filenames are only metadata. Size is enforced while streaming to disk.
"""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, BinaryIO

from ..db import Database, new_id, now

IMAGE_MAGIC = {
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
    b"GIF87a": "image/gif",
    b"GIF89a": "image/gif",
}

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
    if lower.endswith(".docx"):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if b"\x00" in head[:4096]:
        return "application/octet-stream"
    if lower.endswith((".md", ".markdown")):
        return "text/markdown"
    return "text/plain"


class FileStore:
    def __init__(self, db: Database, uploads_dir: Path, max_bytes: int) -> None:
        self.db = db
        self.dir = uploads_dir
        self.max_bytes = max_bytes

    def save(self, owner_id: str, stream: BinaryIO, filename: str, *, project_id: str | None,
             conversation_id: str | None, classification: str, kind: str) -> dict[str, Any]:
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
                    chunk = stream.read(1 << 20)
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
        t = now()
        try:
            self.db.execute(
                "INSERT INTO files(id, owner_id, project_id, conversation_id, filename, mime, size, sha256, storage_name,"
                " classification, kind, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (fid, owner_id, project_id, conversation_id, name, mime, size, h.hexdigest(), storage, classification,
                 kind, t),
            )
        except BaseException:
            dest.unlink(missing_ok=True)  # no record would ever lead to it
            raise
        return {"id": fid, "filename": name, "mime": mime, "size": size, "sha256": h.hexdigest(),
                "project_id": project_id, "conversation_id": conversation_id, "classification": classification,
                "kind": kind, "created_at": t}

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

    def path(self, f: dict[str, Any]) -> Path:
        return self.dir / f["storage_name"]
