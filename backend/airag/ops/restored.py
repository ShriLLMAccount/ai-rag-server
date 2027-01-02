"""What a restored installation must not take over from the time of the backup.

A backup brings back the past: sessions that were ended since, tokens of workers, half-finished work, approvals that were
given for a state of affairs that may no longer exist. So the credentials of the old installation are removed, and nothing
continues by itself: at the first start every unfinished run is held until a person continues it, and a command that was
approved before the backup is asked for again. The same holds for data that comes back because a restore is undone.
What protects privacy and money does not go back in time, see ``carry_over`` and ``policy``.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..auth import passwords
from ..core.audit import audit
from ..db import Database, dumps, loads, now
from . import policy
from .policy import tables as _tables

log = logging.getLogger("airag.ops")

CREDENTIAL_TABLES = ("sessions", "workers", "worker_enrollments")
MARK = "restored_from"  # in the table ``settings``, until the first start
NEVER_RAN = "held-after-restore"  # stands for an execution whose result is unknown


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


def prepare(db_file: Path, *, archive: str, created: str, undone: bool = False) -> None:
    """Before the restored database takes its place. ``undone``: it is what a restore had moved aside."""
    remove_credentials(db_file, mark={"archive": archive, "created_at_utc": created, "at": time.time()} | ({"undone": True} if undone else {}))


def revived(present: Path | None, coming: Path) -> tuple[list[str], int]:
    """Passwords that come back and count at once, which only happens when a restore is undone: in words, those that are not the present ones; and how many accounts can sign in
    with one that is not the present one. To be asked after ``carry_over``."""
    def read(db_file: Path) -> dict[str, tuple[Any, ...]]:
        conn = _readonly(db_file)
        try:
            return {r[0]: r[1:] for r in conn.execute("SELECT username, disabled, password_hash FROM users")}
        finally:
            conn.close()

    old_users = {name: u for name, u in read(coming).items() if not passwords.held(u[1])}
    try:
        users = read(present) if present is not None and present.is_file() else {}
    except (sqlite3.Error, OSError):  # the present data may be damaged; that is why one restores
        users = {}
    return ([f"{name} has the earlier password again" for name, (disabled, password) in sorted(old_users.items())
             if not disabled and (now_ := users.get(name)) is not None and not now_[0] and now_[1] != password],
            sum(not disabled and (name not in users or users[name][1] != password) for name, (disabled, password) in old_users.items()))


def waiting(db_file: Path) -> list[dict[str, Any]]:
    """The accounts that cannot sign in until somebody at the machine has confirmed or replaced their password, see ``policy.sign_in``."""
    conn = _readonly(db_file)
    try:
        return [{"username": r[0], "is_admin": bool(r[1]), "disabled": bool(r[2]), "unreadable": not passwords.readable(r[3])}
                for r in conn.execute("SELECT username, is_admin, disabled, password_hash FROM users ORDER BY created_at, id") if passwords.held(r[3])]
    finally:
        conn.close()


def _readonly(db_file: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=ro", uri=True, timeout=10)


def _costs(old: sqlite3.Connection, new: sqlite3.Connection, say: Callable[[str], None]) -> bool:
    """The record of every single request, without which a budget would begin again at zero. Returns whether it is lost."""
    if "provider_requests" not in _tables(old):
        return False
    newest = old.execute("SELECT MAX(started_at) FROM provider_requests").fetchone()[0]
    since = min(time.time(), newest or time.time()) - 62 * 86400  # more than any budget looks back; also if the clock runs ahead at present
    columns = [r[1] for r in old.execute("PRAGMA table_info(provider_requests)") if r[1] != "id"]
    there = [r[1] for r in new.execute("PRAGMA table_info(provider_requests)")] if "provider_requests" in _tables(new) else []
    use = [c for c in columns if c in there]
    same = "account, model, started_at"
    # A cost that nobody has looked at yet is the reason why a provider with "only free" stands still, however old it is.
    matters = "(started_at > ? OR acknowledged_at IS NULL AND free_only = 1 AND cost_kind IN ('reported', 'unknown'))"
    found = old.execute(f"SELECT {same}, state, cost_kind FROM provider_requests WHERE {matters}", (since,)).fetchall()  # noqa: S608 - names of columns
    if not there:
        if rows := sum(r[4] != "refused" for r in found):
            say(f"the backup is from a version without a record of costs: the {rows} request(s) to cloud providers of the last two months count in no budget any more")
        return bool(rows)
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
        say(f"{missing} request(s) to cloud providers since the backup still count in the budgets")
    return False


def carry_over(present: Path | None, coming: Path, *, aside: str = "", back_from: str = "") -> list[str]:
    """Tell a database that is about to take the place of the present one what has happened since, see ``policy``. In words, for the person who does it.

    ``present``: ``None`` if there is none. ``aside``: the directory where the present data will lie. ``back_from``: the coming data lay in this one, and the
    present database may remember what it had instead. Raises ``sqlite3.Error`` if the coming database cannot be written: then it must not be used."""
    out: list[str] = []
    unknown: list[str] = []
    new = sqlite3.connect(coming, isolation_level=None)
    try:
        new.execute("PRAGMA foreign_keys=OFF")
        if present is None or not present.is_file():
            unknown.append("there is no data of this installation from before, so nobody can tell what was decided, asked and spent since the backup")
        else:
            try:
                old = _readonly(present)
                try:
                    new.execute("BEGIN IMMEDIATE")
                    _merge(old, new, aside, back_from, out.append)
                    new.execute("COMMIT")
                finally:
                    old.close()
            except (sqlite3.Error, ValueError, KeyError, TypeError, OSError) as exc:  # the present data may be damaged; that is why one restores
                log.warning("nothing was carried over from the present data: %s", exc)
                with contextlib.suppress(sqlite3.Error):
                    new.execute("ROLLBACK")
                out = [f"nothing could be carried over from the present data ({type(exc).__name__}): look at offline mode and at the budgets before you go on"]
                unknown = ["the data from before could not be read, so nobody can tell what was decided, asked and spent since the backup"]
        if unknown:  # both, or the database does not take its place
            new.execute("BEGIN IMMEDIATE")
            policy.hold(new, unknown)
            policy.hold_sign_in(new)
            new.execute("COMMIT")
    finally:
        new.close()
    return out


def held(db_file: Path) -> list[str]:
    """Why this data will connect to nothing outside the own network, see ``policy.HOLD``."""
    conn = _readonly(db_file)
    try:
        h = policy.setting(conn, policy.HOLD)
        return [str(x) for x in h.get("why", [])] if isinstance(h, dict) else []
    finally:
        conn.close()


def _merge(old: sqlite3.Connection, new: sqlite3.Connection, aside: str, back_from: str, say: Callable[[str], None]) -> None:
    now_, before = policy.read(old), policy.read(new)
    bases = policy.setting(old, policy.BASE) or {}
    base = bases.get(back_from) if back_from else None
    if base is not None and isinstance(was := base.get("users"), dict):  # written by a version that did not know this right, so nobody had it
        base = base | {"users": {n: u if u is None else {"may_push": False} | u for n, u in was.items()}}
    here, there = ({r[0] for r in c.execute("SELECT id FROM users")} for c in (old, new))
    same = bool(here & there) or not (here or there)  # the same installation, earlier; without any account on both sides nobody has used another one
    if same or base is not None:
        after = policy.stricter(now_, before, base or {}, say)
    else:  # of another installation: what it does not have was not deleted there
        in_both = {k: {i: v for i, v in rows.items() if i in now_[k] and k not in ("users", "consent", "choices")} for k, rows in before.items()}
        after = {k: before[k] | rows for k, rows in policy.stricter(now_, in_both, {}, say).items()}
    # An account was removed, and another one has its name now. By the name alone it would look as if it were still there.
    accounts = {r[0]: r[1].lower() for r in old.execute("SELECT id, username FROM users")}
    was_there = policy.began_with(base) if back_from else {i: "" for i in there} if same else None
    for uid, name in new.execute("SELECT id, username FROM users").fetchall():
        if uid not in accounts and uid in (was_there or {}) and name.lower() in accounts.values() and not after["users"][name]["disabled"]:
            after["users"][name] = after["users"][name] | {"disabled": True}
            say(f"{name} stays disabled: that account was deleted since, and the present {name} is another one")
    policy.write(new, before, after)
    if n := policy.sign_in(old, new, same=same, base=base, undone=bool(back_from)):
        say(f"{n} account(s) keep their present password")
    lost = _costs(old, new, say)
    lost = policy.counters(old, new) or lost
    policy.stops(old, new)
    # Somebody may have reconciled the present data. What was asked there is answered for the earlier data as well, because it learns everything from it.
    held = policy.setting(old, policy.HOLD)
    if same and (base is None or held != base.get("hold")):
        policy.put(new, policy.HOLD, held)
    why = [] if same or base is not None else ["the data that was here belongs to another installation, so nobody can tell what was decided, asked and spent since the backup"]
    if lost:
        why.append("the backup is from a version that did not record costs or questions, so what was asked and spent since is not in it")
    if policy.clock_is_behind(new):
        why.append("requests are counted on days that are still to come, as the clock of this machine says, so nobody can tell what was used today")
    if why:
        policy.hold(new, why)
    if aside:
        differs = policy.differences(now_, after) | ({"hold": h} if (h := policy.setting(new, policy.HOLD)) else {}) | {"sign_in": policy.prints(new)}
        mine = {k: v for k, v in (policy.setting(new, policy.BASE) or {}).items() if k != aside} | {aside: differs}
        policy.put(new, policy.BASE, dict(list(mine.items())[-5:]))
    administrators = [sum(u["is_admin"] and not u["disabled"] for u in x["users"].values()) for x in (before, after)]
    if administrators[0] and not administrators[1]:
        say("no administrator can sign in: airag user enable NAME, or airag user create --admin NAME")


def hold(db: Database) -> dict[str, int] | None:
    """At the first start after a restore, when interrupted work has been brought in order and before anything runs."""
    row = db.one("SELECT value_json FROM settings WHERE key=?", (MARK,))
    if row is None:
        return None
    from ..agent.states import ACTIVE, S, transition

    mark = loads(row["value_json"], {}) or {}
    why = (f"brought back by undoing a restore ({mark.get('archive')})" if mark.get("undone") else f"restored from a backup ({mark.get('created_at_utc') or 'date unknown'})"
           ) + ". Check that everything is as you expect, then continue"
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
