"""Append-only audit log for consequential actions.

An entry that is part of a transaction stands or falls with the action that it describes. One that is written after the action (a file was
deleted, a commit was pushed) cannot undo it any more when the disk is full: saying "failed" would be wrong, and the repetition that it asks
for would do the action twice. Such an entry waits in memory with the time of the action, is named in the log of the server and in the answer
to the request, and is written as soon as the database takes it. Only entries wait, and only for trouble with the storage.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Any

from .. import outcome
from ..db import Database, dumps, now

log = logging.getLogger("airag.audit")

MOST_WAITING = 5000
MOST_OF_STRANGERS = 1000  # of these, about sign-ins that failed: anybody can cause them, and they must not take the place of the others
_INSERT = "INSERT INTO audit_log(ts, actor, action, target_type, target_id, details_json) VALUES (?,?,?,?,?,?)"


def audit(db: Database, actor: str, action: str, target_type: str = "", target_id: str = "",
          **details: Any) -> None:
    entry = (now(), actor, action, target_type, target_id, dumps(details))
    if db.in_transaction:
        db.execute(_INSERT, entry)
        return
    try:
        store_waiting(db)
        with outcome.aside():
            db.execute(_INSERT, entry)
    except sqlite3.Error as exc:
        if not outcome.storage_trouble(exc):
            raise
        log.error("the audit log could not be written (%s). %s of %s %s by %s waits in memory until it can", exc, action, target_type, target_id, actor)
        with db.unaudited_lock:
            strangers = sum(e[1].startswith("ip:") for e in db.unaudited) if actor.startswith("ip:") else 0
            if len(db.unaudited) < MOST_WAITING and strangers < MOST_OF_STRANGERS:
                db.unaudited.append(entry)
            else:
                db.unaudited_lost += 1
        outcome.missing("audit")


def store_waiting(db: Database) -> int:
    """Write the entries that wait. Raises what stands in the way; then they all go on waiting. Says how many were written."""
    if not db.unaudited or not db.unaudited_writer.acquire(blocking=False):
        return 0  # nothing waits, or another thread is writing it at this moment
    try:
        with db.unaudited_lock:
            waiting, lost = list(db.unaudited), db.unaudited_lost
        with outcome.aside(), db.tx() as c:
            c.executemany(_INSERT, waiting)
            if lost:
                c.execute(_INSERT, (now(), "system", "audit_entries_lost", "", "", dumps({"entries": lost})))
        with db.unaudited_lock:
            del db.unaudited[:len(waiting)]
            db.unaudited_lost -= lost
    finally:
        db.unaudited_writer.release()
    log.warning("%d entries of the audit log that waited for storage are written now", len(waiting))
    return len(waiting)


def last_attempt(db: Database) -> None:
    """Before the database closes. What cannot be written now is gone, and the log of the server is the only place that names it."""
    try:
        store_waiting(db)
    except sqlite3.Error as exc:
        for ts, actor, action, kind, target, _ in db.unaudited:
            log.error("an entry of the audit log is lost (%s): at %.0f, %s of %s %s by %s", exc, ts, action, kind, target, actor)
