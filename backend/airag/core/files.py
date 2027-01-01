"""Uploaded file storage (attachments and project documents).

Files are stored under random names in ``<data>/uploads``; user-supplied
filenames are only metadata. Size is enforced while streaming to disk.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, BinaryIO

from .. import privacy
from ..db import Database, new_id, now
from . import forget

log = logging.getLogger("airag.files")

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

    def used_elsewhere(self, f: dict[str, Any]) -> list[dict[str, Any]]:
        """The conversations that would lose this attachment together with the one that it belongs to."""
        return [dict(r) for r in self.db.query(
            "SELECT DISTINCT c.id, c.title FROM conversations c JOIN messages m ON m.conversation_id = c.id, json_each(m.attachments_json) a"
            " WHERE c.owner_id = ? AND c.id IS NOT ? AND json_extract(a.value, '$.id') = ? ORDER BY c.created_at",
            (f["owner_id"], f["conversation_id"], f["id"]))] if f["kind"] == "attachment" else []

    def delete(self, owner_id: str, file_id: str) -> int | None:
        """The file and what the search knows of it, for good. Says how many contents could not be removed from the disk, or None: no such file."""
        with self.db.tx():
            f = self.get(owner_id, file_id)
            if f is None:
                return None
            self._forget(f)
        return self.remove_contents([f])

    def _forget(self, f: dict[str, Any]) -> None:
        """Part of a transaction: the record and the document made of it, so that none is there without the other."""
        if f["project_id"]:
            forget.documents(self.db, f["project_id"], [r["id"] for r in self.db.query(
                "SELECT id FROM documents WHERE project_id = ? AND source = 'upload' AND source_ref = ?", (f["project_id"], f["id"]))])
        self.db.execute("DELETE FROM files WHERE id = ?", (f["id"],))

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

    def release_from(self, owner_id: str, conversation_id: str, file_ids: list[str]) -> list[dict[str, Any]]:
        """Part of the transaction that has deleted messages of this conversation: ``file_ids`` were attached to them. What another message still
        uses, also one of another conversation or an earlier version, stays. The records of the others are deleted, as in ``release``."""
        gone = []
        for fid in dict.fromkeys(file_ids):
            f = self.get(owner_id, fid)
            if f is None or f["kind"] != "attachment":
                continue
            user = self.db.one("SELECT c.id, c.project_id FROM conversations c JOIN messages m ON m.conversation_id = c.id, json_each(m.attachments_json) a"
                               " WHERE c.owner_id = ? AND json_extract(a.value, '$.id') = ? ORDER BY c.id IS NOT ?, c.id IS NOT ?, c.created_at LIMIT 1",
                               (owner_id, fid, f["conversation_id"], conversation_id))
            if user is None:
                self.db.execute("DELETE FROM files WHERE id = ?", (fid,))
                gone.append(f)
            elif user["id"] != f["conversation_id"]:
                hand_over(self.db, f, user["id"], user["project_id"])
        return gone

    def remove_contents(self, files: list[dict[str, Any]]) -> int:
        """Of records that are deleted. What an interruption or an error leaves is found by the clean-up, because no record names it.
        Says how many could not be removed now."""
        left = 0
        for f in files:
            try:
                self.path(f).unlink(missing_ok=True)
            except OSError as exc:
                left += 1
                log.warning("the content of a deleted file could not be removed: %s: %s", f["storage_name"], exc.strerror)
        return left

    def same_as(self, owner_id: str, project_id: str, sha256: str) -> dict[str, Any] | None:
        """A document of the project with exactly this content, which is really there."""
        for r in self.db.query("SELECT * FROM files WHERE owner_id = ? AND project_id = ? AND kind = 'document' AND sha256 = ? ORDER BY created_at",
                               (owner_id, project_id, sha256)):
            with contextlib.suppress(OSError), self.path(dict(r)).open("rb") as content:
                if hashlib.file_digest(content, "sha256").hexdigest() == sha256:
                    return dict(r)
        return None

    def replace(self, owner_id: str, old: dict[str, Any], new: dict[str, Any]) -> int | None:
        """``new`` takes the place of ``old``, and never with less protection. The old text is not found from then on; the new one is found when
        the index has read it. Says how many contents are left on the disk, or None: one of the two files is not there any more."""
        with self.db.tx() as c:
            now_old, now_new = self.get(owner_id, old["id"]), self.get(owner_id, new["id"])
            if now_old is None or now_new is None:
                return None
            old, new = now_old, now_new
            forget.documents(self.db, new["project_id"], [r["id"] for r in c.execute(  # the document that stays is the one of the earlier file
                "SELECT id FROM documents WHERE project_id = ? AND source = 'upload' AND source_ref = ?", (new["project_id"], new["id"]))])
            forget.documents(self.db, new["project_id"], [r["id"] for r in c.execute(
                "SELECT id FROM documents WHERE project_id = ? AND source = 'upload' AND source_ref = ?", (new["project_id"], old["id"]))], waiting=True)
            c.execute("UPDATE files SET classification = ? WHERE id = ?", (privacy.most_restrictive([old["classification"], new["classification"]]), new["id"]))
            c.execute("UPDATE documents SET source_ref = ?, path = ? WHERE project_id = ? AND source = 'upload' AND source_ref = ?",
                      (new["id"], new["filename"], new["project_id"], old["id"]))
            self._forget(old)
        return self.remove_contents([old])

    def path(self, f: dict[str, Any]) -> Path:
        return self.dir / f["storage_name"]
