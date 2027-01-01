"""What goes with something that is deleted, and how its text leaves the database file. The rules are in docs/rc10d2a/OWNERSHIP_AND_DELETION.md.

Every function here is part of the transaction that deletes, so that an interruption leaves both or nothing. Files on the disk come afterwards:
a file without a record is found by the clean-up, a record without its file would be lost data.

The full-text index is the exception. FTS5 only notes that a row is gone; its words stay in the older parts of the index until these are written
anew, and a copy of the database takes them along. ``scrub`` writes them anew in small steps beside the normal work. It is owed from the
transaction that deletes on (``owe_scrub``), so a restart does not lose it. A backup writes its own copy anew (``clean_copy``) and does not wait.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from ..db import Database, dumps, loads, now

log = logging.getLogger("airag.forget")

OWED = "search_index_scrub"  # in the table ``settings``: {"owed": n, "done": m, "since": when the oldest one that is open was noted, "at": the latest}
STEP_PAGES = 200             # of the index, for each short transaction: about 20 ms
QUIET_S = 10.0               # several deletions in a row are cleaned up together
LONGEST_S = 3600.0           # but not later than this, also while documents are being indexed
_scrubbing = threading.Lock()


def _part(ids: Iterable[str], n: int = 400) -> Iterable[list[str]]:
    todo = list(ids)
    return (todo[i:i + n] for i in range(0, len(todo), n))


# -- the search index ----------------------------------------------------------------------------------------------------------
def owe_scrub(db: Database) -> None:
    """Part of a transaction that has deleted passages."""
    s, t = _state(db), now()
    s |= {"owed": s["owed"] + 1, "since": s["since"] if s["owed"] > s["done"] and s["since"] else t, "at": t}
    _write(db, s)


def _state(db: Database) -> dict[str, Any]:
    # Nothing is written there yet: the data comes from a version that did not do this, and may hold remains.
    return {"owed": 1, "done": 0, "since": 0.0, "at": 0.0} | (loads(db.scalar("SELECT value_json FROM settings WHERE key = ?", (OWED,)), None) or {})


def _write(db: Database, s: dict[str, Any]) -> None:
    db.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,"
               " updated_at = excluded.updated_at", (OWED, dumps(s), now()))


def scrub_owed(db: Database) -> bool:
    s = _state(db)
    return bool(s["owed"] > s["done"])


def scrub_due(db: Database) -> bool:
    """Is it time? Not between two deletions, and not while an index run deletes and writes all the time."""
    s, t = _state(db), now()
    if s["owed"] <= s["done"]:
        return False
    if s["at"] > t:  # the clock was set back
        return True
    busy = t - s["at"] < QUIET_S or db.one("SELECT 1 FROM index_state WHERE status = 'indexing'") is not None
    return not busy or t - s["since"] > LONGEST_S


def scrub(db: Database, stop: Callable[[], bool] = lambda: False, wait_s: float = 0) -> dict[str, Any]:
    """Write the parts of the full-text index anew that still hold words of deleted passages. Between two steps others can write.

    ``merge`` with a negative number begins with everything that there is at this moment, with a positive one it goes on. (``optimize`` does the same
    in one transaction, which takes a second for every 100 MB. The option ``secure-delete`` of FTS5 is not used: it needs SQLite 3.42, with 3.45 the
    index then fails its own check, and older versions cannot read it any more.)"""
    if not (_scrubbing.acquire(timeout=wait_s) if wait_s else _scrubbing.acquire(blocking=False)):
        return {"done": False, "steps": 0, "why": "it is running already"}
    try:
        t0, steps, first, longest, upto = time.monotonic(), 0, True, 0.0, 0
        while True:
            if stop():
                return {"done": False, "steps": steps, "why": "stopped"}
            with db.tx(relaxed=True) as c:
                t1 = time.monotonic()
                if first:
                    upto = int(_state(db)["owed"])
                before = c.total_changes
                c.execute("INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('merge', ?)", (-STEP_PAGES if first else STEP_PAGES,))
                more = c.total_changes - before >= 2  # as the documentation of FTS5 says: less means that there was nothing to do
            took = time.monotonic() - t1
            longest, steps, first = max(longest, took), steps + 1, False
            if not more:
                break
            time.sleep(min(0.1, max(0.002, took)))  # whoever waits for the write lock gets it
        with db.tx():
            s = _state(db)
            s |= {"done": max(int(s["done"]), upto)}
            if s["owed"] > s["done"]:
                s["since"] = s["at"]
            _write(db, s)
        # What was overwritten in the write-ahead log is still in the file until it is copied over. A reader can hold that up; the next writes repeat it.
        db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        return {"done": True, "steps": steps, "seconds": round(time.monotonic() - t0, 3), "longest_write_s": round(longest, 4)}
    finally:
        _scrubbing.release()


def clean_copy(db_file: Path, sha_of: Callable[[str, str, bool], str | None]) -> None:
    """For a copy of the database that nobody else uses, and that can be of any earlier version: it is about to become a backup. Deleted text leaves
    its search index at once, and so do the passages, vectors and titles of files that are not there any more or have other content now.

    ``sha_of(project, path, compare)`` says what the content of a file of a workspace is, and not only when it was changed: size and time can be the same
    after a change. "": there is no such file. None: that cannot be told, because the whole workspace is missing or the file cannot be read. Then nothing
    confirms the passages either, and they go; the document stays known. Without ``compare`` any other answer will do if the file is there."""
    conn = sqlite3.connect(db_file, isolation_level=None)
    try:
        there = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not {"chunks_fts", "documents", "files", "projects"} <= there:
            return
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA secure_delete=ON")
        gone, changed = [], []
        for i, project, ref, sha, indexed in conn.execute("SELECT id, project_id, source_ref, sha256, status = 'indexed' FROM documents WHERE source = 'workspace'"):
            now_ = sha_of(project, ref, bool(indexed))
            if now_ == "":
                gone.append((i,))
            elif indexed and now_ != sha:
                changed.append((i,))
        waiting = "status = 'pending', sha256 = '', mtime = 0, chunk_count = 0, title = '', error = NULL, redactions = 0"  # as in ``documents`` below
        waiting += "".join(f", {c} = ''" for c in ("embedding_key", "chunk_format") if c in {r[1] for r in conn.execute("PRAGMA table_info(documents)")})
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM documents WHERE source = 'upload' AND NOT EXISTS (SELECT 1 FROM files f WHERE f.id = source_ref)")
        changed += conn.execute("SELECT d.id FROM documents d JOIN files f ON f.id = d.source_ref WHERE d.source = 'upload' AND d.status = 'indexed'"
                                " AND d.sha256 NOT IN ('', f.sha256)").fetchall()
        conn.executemany("DELETE FROM documents WHERE id = ?", gone)
        conn.executemany("DELETE FROM chunks WHERE document_id = ?", changed)
        conn.executemany(f"UPDATE documents SET {waiting} WHERE id = ?", changed)  # noqa: S608 - only names of columns
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('optimize')")
        conn.execute("COMMIT")
    finally:
        conn.close()


# -- documents -----------------------------------------------------------------------------------------------------------------
def new_index_version(db: Database, project_id: str) -> None:
    """Vectors in memory belong to a version of the index. Part of the transaction that changes passages, so that no old ones are used after it."""
    db.execute("UPDATE index_state SET version = version + 1 WHERE project_id = ?", (project_id,))


def documents(db: Database, project_id: str, ids: Iterable[str], *, waiting: bool = False) -> int:
    """Passages, vectors and full-text entries of these documents go. ``waiting``: the document itself stays, for the content that
    has taken the place of the old one, which the next run of the index reads. Says how many documents were touched."""
    n = 0
    with db.tx():
        for part in _part(ids):
            marks = ",".join("?" * len(part))
            if db.one(f"SELECT 1 FROM chunks WHERE document_id IN ({marks}) LIMIT 1", part) is not None:  # noqa: S608 - only marks
                owe_scrub(db)
            if waiting:
                db.execute(f"DELETE FROM chunks WHERE document_id IN ({marks})", part)  # noqa: S608
                n += db.execute("UPDATE documents SET status = 'pending', sha256 = '', mtime = 0, chunk_count = 0, embedding_key = '', chunk_format = '',"  # noqa: S608
                                f" title = '', error = NULL, redactions = 0, updated_at = ? WHERE id IN ({marks})", (now(), *part)).rowcount
            else:
                n += db.execute(f"DELETE FROM documents WHERE id IN ({marks})", part).rowcount  # noqa: S608
        if n:
            new_index_version(db, project_id)
    return n


def documents_without_upload(db: Database) -> int:
    """Up to 0.1.0rc9 an upload was deleted in several steps. After an interruption in between, its text was still found."""
    n = 0
    with db.tx():
        rows = db.query("SELECT d.id, d.project_id FROM documents d WHERE d.source = 'upload' AND NOT EXISTS"
                        " (SELECT 1 FROM files f WHERE f.id = d.source_ref AND f.project_id = d.project_id AND f.kind = 'document')")
        for p in {r["project_id"] for r in rows}:
            n += documents(db, p, [r["id"] for r in rows if r["project_id"] == p])
    return n


# -- questions ----------------------------------------------------------------------------------------------------------------
NO_TEXT = "{}"
DELETED_JOB = "the question of this job was deleted, and the text of the job with it"


def worker_jobs(db: Database, message_ids: Iterable[str]) -> list[str]:
    """What was handed to workers for these answers, with the whole prompt. A worker that is busy with one is told to stop: its row stays
    without text until then. Says which these are."""
    busy = []
    with db.tx():
        for part in _part(message_ids):
            marks = ",".join("?" * len(part))
            db.execute(f"DELETE FROM inference_jobs WHERE status != 'leased' AND message_id IN ({marks})", part)  # noqa: S608
            db.execute(f"UPDATE inference_jobs SET request_json = ?, cancel_requested = 1 WHERE message_id IN ({marks})", (NO_TEXT, *part))  # noqa: S608
            busy += [r["id"] for r in db.query(f"SELECT id FROM inference_jobs WHERE message_id IN ({marks})", part)]  # noqa: S608
    return busy


def worker_jobs_of(db: Database, where: str, value: str) -> list[str]:
    """``where``: which conversations ``c`` are deleted."""
    return worker_jobs(db, [r["id"] for r in db.query(
        "SELECT m.id FROM messages m JOIN conversations c ON c.id = m.conversation_id JOIN inference_jobs j ON j.message_id = m.id WHERE " + where,  # noqa: S608 - fixed texts
        (value,))])


def batch_jobs(db: Database, conversation_id: str, message_ids: Iterable[str], since: float) -> None:
    """Jobs that are carried to a notebook by hand. Of these messages: that there was one stays in the list, its text goes. Later ones of the same
    conversation have these messages in their text (``since``: when the first was written): that goes too, but their result can still be imported,
    because the notebook may be at work on it."""
    with db.tx():
        db.execute("UPDATE batch_jobs SET job_json = json_set(job_json, '$.input.messages', json('[]'), '$.text_deleted', 1)"
                   " WHERE conversation_id = ? AND created_at >= ? AND json_valid(job_json) AND json_extract(job_json, '$.input') IS NOT NULL", (conversation_id, since))
        for part in _part(message_ids):
            db.execute("UPDATE batch_jobs SET job_json = ?, status = CASE status WHEN 'exported' THEN 'cancelled' ELSE status END"  # noqa: S608
                       f" WHERE message_id IN ({','.join('?' * len(part))})", (NO_TEXT, *part))


def summary(db: Database, conversation_id: str, message_ids: Iterable[str]) -> None:
    """The summary of a conversation, if it covers one of these messages: it repeats what they said."""
    r = db.one("SELECT message_ids_json FROM conversation_summaries WHERE conversation_id = ?", (conversation_id,))
    if r is not None and set(loads(r["message_ids_json"], [])) & set(message_ids):
        db.execute("DELETE FROM conversation_summaries WHERE conversation_id = ?", (conversation_id,))
