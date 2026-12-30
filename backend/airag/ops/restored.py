"""What a restored installation must not take over from the time of the backup.

A backup brings back the past: sessions that were ended since, tokens of workers, half-finished work, approvals that were
given for a state of affairs that may no longer exist. So the credentials of the old installation are removed, and nothing
continues by itself: at the first start every unfinished run is held until a person continues it, and a command that was
approved before the backup is asked for again. Two things do not go back in time, see ``carry_over``: offline mode, and what
the requests since the backup have cost.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..config import CONNECTIONS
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
    def read(db_file: Path) -> tuple[dict[str, tuple[Any, ...]], dict[str, tuple[Any, ...]], dict[str, int]]:
        conn = _readonly(db_file)
        try:
            return ({r[0]: r[1:] for r in conn.execute("SELECT username, disabled, is_admin, password_hash FROM users")},
                    {r[0]: r[1:] for r in conn.execute("SELECT id, enabled, approved_classifications_json, base_url, config_json FROM providers")},
                    dict(conn.execute("SELECT id, enabled FROM research_services").fetchall()) if "research_services" in _tables(conn) else {})
        finally:
            conn.close()

    try:
        (users, providers, services), (old_users, old_providers, old_services) = read(present), read(coming)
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
    for pid, (enabled, approved, url, config) in sorted(old_providers.items()):
        now_ = providers.get(pid)
        if not enabled:
            continue
        if now_ is None or not now_[0]:
            found.append(f"provider {pid} is enabled again: it was {'deleted' if now_ is None else 'disabled'} after the backup")
        elif more := set(loads(approved, [])) - set(loads(now_[1], [])):
            found.append(f"provider {pid} may receive {', '.join(sorted(more))} data again")
        elif now_[2] != url:
            found.append(f"provider {pid} has its earlier address again")
        if now_ is not None and now_[0]:
            found += [f"provider {pid} {what}" for what in _looser(loads(now_[3], {}) or {}, loads(config, {}) or {})]
    for sid, enabled in sorted(old_services.items()):
        if enabled and not services.get(sid):
            found.append(f"the search service {sid} is enabled again: it was {'disabled' if sid in services else 'deleted'} after the backup")
    return found


LIMITS = {"daily_budget_usd": "budget per day", "monthly_budget_usd": "budget per month", "daily_request_limit": "limit of requests per day", "unknown_cost_limit": "limit of requests with unknown costs"}


def _looser(present: dict[str, Any], coming: dict[str, Any]) -> list[str]:
    """What the owner has tightened since the backup, and what would be as loose as before."""
    out = []
    if coming.get("may_cost") and not coming.get("free_only") and (present.get("free_only") or not present.get("may_cost")):
        out.append("may cost money again: that was forbidden after the backup")
    for k, name in LIMITS.items():
        a, b = present.get(k), coming.get(k)
        if isinstance(a, int | float) and (b is None or (isinstance(b, int | float) and b > a)):
            out.append(f"has its earlier {name} again: {'none' if b is None else f'{b:g}'} instead of {a:g}")
    return out


def _readonly(db_file: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=ro", uri=True, timeout=10)


def carry_over(present: Path, coming: Path) -> list[str]:
    """What protects privacy and money does not go back in time: offline mode, if it is stricter now, and the record of what the requests since the backup
    have cost, without which a budget would begin again at zero. In words, for the person who restores."""
    from ..core.connections import KEY

    out: list[str] = []
    try:
        old, new = _readonly(present), sqlite3.connect(coming, isolation_level=None)
    except (sqlite3.Error, OSError):
        return out
    try:
        new.execute("BEGIN IMMEDIATE")
        a, b = ((json.loads(r[0]) if (r := c.execute("SELECT value_json FROM settings WHERE key = ?", (KEY,)).fetchone()) else "normal") for c in (old, new))
        if a in CONNECTIONS and CONNECTIONS.index(a) > (CONNECTIONS.index(b) if b in CONNECTIONS else 0):
            new.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                        (KEY, json.dumps(a), time.time()))
            out.append("offline mode stays switched on, although it was off at the time of the backup")
        if "provider_requests" in _tables(old):
            since = time.time() - 62 * 86400  # more than any budget looks back
            columns = [r[1] for r in old.execute("PRAGMA table_info(provider_requests)") if r[1] != "id"]
            there = [r[1] for r in new.execute("PRAGMA table_info(provider_requests)")] if "provider_requests" in _tables(new) else []
            use = [c for c in columns if c in there]
            same = "account, model, started_at"
            # A cost that nobody has looked at yet is the reason why a provider with "only free" stands still, however old it is.
            matters = "(started_at > ? OR acknowledged_at IS NULL AND free_only = 1 AND cost_kind IN ('reported', 'unknown'))"
            found = old.execute(f"SELECT {same}, state, cost_kind FROM provider_requests WHERE {matters}", (since,)).fetchall()  # noqa: S608 - names of columns
            if not there:
                if rows := sum(r[4] != "refused" for r in found):
                    out.append(f"the backup is from a version without a record of costs: the {rows} request(s) to cloud providers of the last two months count in no budget any more")
            else:
                # What was on its way at the time of the backup has ended since, a cost that was unknown may have been learned, and the present record knows it.
                there_as: dict[tuple[Any, ...], set[tuple[str, str]]] = {}
                for r in new.execute(f"SELECT {same}, state, cost_kind FROM provider_requests"):  # noqa: S608
                    there_as.setdefault(tuple(r[:3]), set()).add((r[3], r[4]))
                missing, newer = 0, {}
                for *k, state, kind in found:
                    was = there_as.get(tuple(k), set())
                    learned = state != "in_flight" and kind != "unknown" and any(x == "unknown" for _, x in was)
                    if learned or any(x == "in_flight" for x, _ in was) or (not was and kind != "refused"):
                        newer[tuple(k)] = True
                        missing += kind != "refused"
                this = "account = ? AND model = ? AND started_at = ?"
                for k in newer:  # all rows of such a request as they are now, so that none is lost and none is there twice
                    new.execute(f"DELETE FROM provider_requests WHERE {this}", k)  # noqa: S608
                    new.executemany(f"INSERT INTO provider_requests({', '.join(use)}) VALUES ({', '.join('?' * len(use))})",  # noqa: S608
                                    old.execute(f"SELECT {', '.join(use)} FROM provider_requests WHERE {this}", k).fetchall())  # noqa: S608
                if missing:
                    out.append(f"{missing} request(s) to cloud providers since the backup still count in the budgets")
        new.execute("COMMIT")
    except (sqlite3.Error, ValueError) as exc:  # the present data may be damaged; that is why one restores
        log.warning("nothing was carried over from the present data: %s", exc)
        out = [f"nothing could be carried over from the present data ({type(exc).__name__}): look at offline mode and at the budgets before you go on"]
        with contextlib.suppress(sqlite3.Error):
            new.execute("ROLLBACK")
    finally:
        old.close()
        new.close()
    return out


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
