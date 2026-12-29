"""What a restored installation must not take over from the time of the backup.

A backup brings back the past: sessions that were ended since, tokens of workers, half-finished work, approvals that were
given for a state of affairs that may no longer exist. So the credentials of the old installation are removed, and nothing
continues by itself: at the first start every unfinished run is held until a person continues it, and a command that was
approved before the backup is asked for again.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..core.audit import audit
from ..db import Database, dumps, loads, now

log = logging.getLogger("airag.ops")

CREDENTIAL_TABLES = ("sessions", "workers", "worker_enrollments")
MARK = "restored_from"  # in the table ``settings``, until the first start
NEVER_RAN = "held-after-restore"  # stands for an execution whose result is unknown


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def remove_credentials(db_file: Path, *, mark: dict[str, Any] | None = None) -> None:
    conn = sqlite3.connect(db_file, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA secure_delete=ON")  # overwritten, not only unlinked
        there = _tables(conn)
        conn.execute("BEGIN IMMEDIATE")
        for t in CREDENTIAL_TABLES:
            if t in there:
                conn.execute(f"DELETE FROM {t}")  # noqa: S608
        if mark is not None:
            conn.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET"
                         " value_json=excluded.value_json, updated_at=excluded.updated_at", (MARK, json.dumps(mark), time.time()))
        conn.execute("COMMIT")
    finally:
        conn.close()


def prepare(db_file: Path, *, archive: str, created: str) -> None:
    """Before the restored database takes its place."""
    remove_credentials(db_file, mark={"archive": archive, "created_at_utc": created, "at": time.time()})


def revived(present: Path, coming: Path) -> list[str]:
    """What a restore gives back although it was taken away after the backup. The names are for the person who restores."""
    def read(db_file: Path) -> tuple[dict[str, tuple[Any, ...]], dict[str, tuple[Any, ...]]]:
        conn = sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
        try:
            return ({r[0]: r[1:] for r in conn.execute("SELECT username, disabled, is_admin, password_hash FROM users")},
                    {r[0]: r[1:] for r in conn.execute("SELECT id, enabled, approved_classifications_json, base_url FROM providers")})
        finally:
            conn.close()

    try:
        (users, providers), (old_users, old_providers) = read(present), read(coming)
    except (sqlite3.Error, OSError):  # the present data may be damaged; that is why one restores
        return []
    found = []
    for name, (disabled, admin, password) in sorted(old_users.items()):
        now_ = users.get(name)
        if disabled:
            continue
        if now_ is None or now_[0]:
            found.append(f"{name} can sign in again: the account was {'deleted' if now_ is None else 'disabled'} after the backup")
        elif now_[2] != password:
            found.append(f"{name} has the earlier password again")
        if admin and now_ is not None and not now_[1]:
            found.append(f"{name} is an administrator again")
    for pid, (enabled, approved, url) in sorted(old_providers.items()):
        now_ = providers.get(pid)
        if not enabled:
            continue
        if now_ is None or not now_[0]:
            found.append(f"provider {pid} is enabled again: it was {'deleted' if now_ is None else 'disabled'} after the backup")
        elif more := set(loads(approved, [])) - set(loads(now_[1], [])):
            found.append(f"provider {pid} may receive {', '.join(sorted(more))} data again")
        elif now_[2] != url:
            found.append(f"provider {pid} has its earlier address again")
    return found


def hold(db: Database) -> dict[str, int] | None:
    """At the first start after a restore, when interrupted work has been brought in order and before anything runs."""
    row = db.one("SELECT value_json FROM settings WHERE key=?", (MARK,))
    if row is None:
        return None
    from ..agent.states import ACTIVE, S, transition

    mark = loads(row["value_json"], {}) or {}
    why = f"restored from a backup ({mark.get('created_at_utc') or 'date unknown'}). Check that everything is as you expect, then continue"
    held = {"agent_runs": 0, "commands_to_approve_again": 0, "workflow_runs": 0}
    with db.tx() as c:
        for r in db.query("SELECT * FROM agent_runs WHERE state NOT IN ('COMPLETED','FAILED','CANCELLED')"):
            run, work = dict(r), loads(r["work_json"], {})
            if work.get("command"):
                ex = db.one("SELECT status FROM executions WHERE id=?", (work.get("execution_id") or "",))
                if ex is None or ex["status"] in ("pending_approval", "queued", "running", "interrupted"):
                    # The engine asks before it repeats a command whose execution it cannot find.
                    c.execute("UPDATE agent_runs SET work_json=? WHERE id=?", (dumps({**work, "execution_id": NEVER_RAN}), run["id"]))
                    held["commands_to_approve_again"] += 1
            if S(run["state"]) in ACTIVE:
                transition(db, run, S.PAUSED, code="restored", reason=why)
                held["agent_runs"] += 1
        held["workflow_runs"] = c.execute(
            "UPDATE workflow_runs SET status='paused', error=?, updated_at=? WHERE status IN ('pending','running')", (why, now())).rowcount
        c.execute("DELETE FROM settings WHERE key=?", (MARK,))
        audit(db, "system", "restore.first_start", "backup", str(mark.get("archive", "")), created_at_utc=mark.get("created_at_utc"), **held)
    log.warning("first start after a restore: %d agent run(s) and %d workflow run(s) wait for you; sessions and worker tokens are not part of a backup",
                held["agent_runs"], held["workflow_runs"])
    return held
