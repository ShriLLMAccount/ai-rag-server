"""What does not go back in time when data of before takes the place of the present data: with a restore, and when one is undone.

Both bring back the past, and with it permissions that were withdrawn and a record in which money was not spent yet. So before the earlier
database takes its place, it is told what has happened since:

* **Permissions: the stricter of the two applies.** Whether a provider or search service is used, what it may receive, what it may cost, its
  limits, offline mode, the confidentiality of projects, conversations and files, the consent to embeddings, and closed accounts.
  Whoever wants to allow something again does so afterwards, by hand.
* **What is used up stays used up.** Costs are taken over request by request, and the counters of a day are never smaller than either of both. Doing it
  again changes nothing, so a restore that is repeated or undone counts nothing twice.
* **Not known is not zero.** Where the present state cannot be read, because the data directory is empty, damaged, or belongs to another
  installation, offline mode holds (``HOLD``) until the operator has said what applies: ``airag reconcile``.

Undoing a restore needs one thing more. The restored data is stricter in places only because the backup was older, and nobody has decided that. So the
restored database remembers where it differs from what it has replaced (``BASE``), and only what has changed since counts as a decision.

Passwords: the present one stays, for an account that is surely the same one (``sign_in``). Otherwise nobody knows whether the one that comes back was given up, or became
known to somebody, since. Then it lets nobody in until a person at the machine has confirmed it or has set another one (``airag user confirm``). That is a question of its own:
neither does it release what waits for ``airag reconcile``, nor the other way round.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from ..auth import passwords
from ..auth.service import PUSH
from ..config import CONNECTIONS
from ..core.connections import HOLD, KEY

BASE = "recovery_base"  # in ``settings``: what a restored database had instead of what lies in a directory with the data of before
LIMITS = {"daily_budget_usd": "budget per day", "monthly_budget_usd": "budget per month", "daily_request_limit": "limit of requests per day", "unknown_cost_limit": "limit of requests with unknown costs"}
BUDGETS = ("daily_budget_usd", "monthly_budget_usd")
UNKNOWN_COSTS = 3       # as in providers/costs.py
RANK = {"public": 0, "private": 1, "sensitive": 2, "local_only": 3}
CONFIDENTIAL = ("projects", "conversations", "files")
CHOICES = {"embedding": "the model that reads all documents", "reranking": "the model that orders passages"}
COUNTERS = {"provider_usage": "provider_id", "research_usage": "service_id"}
Policy = dict[str, dict[str, Any]]


def tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def setting(conn: sqlite3.Connection, key: str) -> Any:
    r = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    return None if r is None else json.loads(r[0])


def put(conn: sqlite3.Connection, key: str, value: Any) -> None:
    if value is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        return
    conn.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                 (key, json.dumps(value), time.time()))


def _object(text: Any) -> dict[str, Any]:
    d = json.loads(text or "{}")
    return d if isinstance(d, dict) else {}


def _pushers(conn: sqlite3.Connection) -> list[str]:
    ids = setting(conn, PUSH)
    return [str(i) for i in ids] if isinstance(ids, list) else []


def read(conn: sqlite3.Connection) -> Policy:
    """Every decision that is stored, in values that can be compared and written down."""
    there, out = tables(conn), {k: {} for k in ("connections", "users", "providers", "services", *CONFIDENTIAL, "consent", "choices")}  # type: Policy
    mode = setting(conn, KEY)
    out["connections"][""] = "normal" if mode is None else mode if mode in CONNECTIONS else CONNECTIONS[-1]
    pushers = _pushers(conn)
    out["users"] = {r[0]: {"disabled": bool(r[1]), "is_admin": bool(r[2]), "may_push": r[3] in pushers} for r in conn.execute("SELECT username, disabled, is_admin, id FROM users")}
    out["providers"] = {r[0]: {"kind": r[1], "locality": r[2], "base_url": r[3], "approved": list(json.loads(r[4] or "[]")), "config": _object(r[5]), "enabled": bool(r[6])}
                        for r in conn.execute("SELECT id, kind, locality, base_url, approved_classifications_json, config_json, enabled FROM providers")}
    if "research_services" in there:
        out["services"] = {r[0]: {"kind": r[1], "base_url": r[2], "config": _object(r[3]), "enabled": bool(r[4])}
                           for r in conn.execute("SELECT id, kind, base_url, config_json, enabled FROM research_services")}
    out["projects"] = {r[0]: {"classification": r[1]} for r in conn.execute("SELECT id, classification FROM projects")}
    out["files"] = {r[0]: {"classification": r[1]} for r in conn.execute("SELECT id, classification FROM files")}
    for i, c, text in conn.execute("SELECT id, classification, settings_json FROM conversations"):
        s = _object(text)
        out["conversations"][i] = {"classification": c, "local_only": s.get("local_only") is True, "web_research": s.get("web_research") is True}
    if "embedding_consent" in columns(conn, "index_state"):
        out["consent"] = {r[0]: r[1] for r in conn.execute("SELECT project_id, embedding_consent FROM index_state")}
    out["choices"] = {k: setting(conn, k) for k in CHOICES}
    return out


# -- the stricter of two -----------------------------------------------------------------------------------------------------------
def _identity(row: dict[str, Any]) -> list[Any]:
    """Where its requests go, and on whose account."""
    return [row["kind"], row.get("locality"), row["base_url"], row["config"].get("api_key_ref") or ""]


def _prices(p: Any, c: Any) -> dict[str, Any]:
    """A budget is kept with the prices that are known. The higher ones are the careful ones; without a price nothing is sent against a budget."""
    p, c = (x if isinstance(x, dict) else {} for x in (p, c))
    return {m: {k: max(float(c[m].get(k, 0)), float(p[m].get(k, 0))) if c[m].get(k) != p[m].get(k) else c[m][k] for k in {*c[m], *p[m]}} for m in c if m in p}


def _provider(pid: str, p: dict[str, Any] | None, c: dict[str, Any], say: Callable[[str], None]) -> dict[str, Any]:
    who = f"provider {pid}"
    if p is None or not p["enabled"]:
        if c["enabled"]:
            say(f"{who} stays disabled: it was {'deleted' if p is None else 'disabled'} since")
        return c | {"enabled": False}
    r, a, b = dict(c), p["config"], dict(c["config"])
    if _identity(p) != _identity(c) and {p["locality"], c["locality"]} != {"local"}:
        r["enabled"] = False
        if c["enabled"]:
            say(f"{who} is disabled: its address, kind or key was another one since. Look at it, then enable it again")
    r["approved"] = [x for x in c["approved"] if x in p["approved"]]
    if c["enabled"] and (less := [x for x in c["approved"] if x not in r["approved"]]):
        say(f"{who}: nothing that is {' or '.join(less)} goes there, as decided since")
    rule = lambda x: 1 if x.get("free_only") else 0 if x.get("may_cost") else 2  # noqa: E731 - may cost, only free, nobody has decided
    if (rule(a) > rule(b)) if c["locality"] == "cloud" else (a.get("free_only") and not b.get("free_only")):
        for k in ("free_only", "may_cost"):
            b.pop(k, None)
        if a.get("free_only"):
            b["free_only"] = True
        say(f"{who} {'stays at what is free' if a.get('free_only') else 'sends nothing until somebody decides whether it may cost money'}, as decided since")
    for k, name in LIMITS.items():
        x, y = a.get(k), b.get(k)
        if k == "unknown_cost_limit" and (x is not None or y is not None):
            x, y = UNKNOWN_COSTS if x is None else x, UNKNOWN_COSTS if y is None else y
        if isinstance(x, int | float) and not (k in BUDGETS and b.get("free_only")) and (not isinstance(y, int | float) or y > x):
            b[k] = x
            say(f"{who} keeps the present {name}: {x:g}" + ("" if y is None else f" instead of {y:g}"))
    if b.get("free_only"):
        for k in BUDGETS:
            b.pop(k, None)
    if a.get("prices") != b.get("prices") and b.get("prices"):
        b["prices"] = _prices(a.get("prices"), b["prices"])
    asks = lambda x, where: bool(x.get("background_checks", where != "cloud"))  # noqa: E731 - as in providers/registry.py
    if asks(b, c["locality"]) and not asks(a, p["locality"]):
        b["background_checks"] = False
    return r | {"config": b}


def _service(sid: str, p: dict[str, Any] | None, c: dict[str, Any], say: Callable[[str], None]) -> dict[str, Any]:
    who = f"search service {sid}"
    if p is None or not p["enabled"]:
        if c["enabled"]:
            say(f"{who} stays disabled: it was {'deleted' if p is None else 'disabled'} since")
        return c | {"enabled": False}
    r, a, b = dict(c), p["config"], dict(c["config"])
    if _identity(p) != _identity(c):
        r["enabled"] = False
        if c["enabled"]:
            say(f"{who} is disabled: its address, kind or key was another one since. Look at it, then enable it again")
    x, y = a.get("daily_limit"), b.get("daily_limit")
    if isinstance(x, int) and (not isinstance(y, int) or y > x):
        b["daily_limit"] = x
        say(f"{who} keeps the present limit of questions per day: {x}" + ("" if y is None else f" instead of {y}"))
    if b.get("cannot_charge") and not a.get("cannot_charge"):
        b["cannot_charge"] = False
        say(f"{who}: it is open again whether it can cost money, as it is now")
    return r | {"config": b}


def _user(name: str, p: dict[str, Any] | None, c: dict[str, Any], say: Callable[[str], None]) -> dict[str, Any]:
    r = dict(c)
    if (p is None or p["disabled"]) and not c["disabled"]:
        r["disabled"] = True
        say(f"{name} stays disabled: the account was {'deleted' if p is None else 'disabled'} since. To let them in: airag user enable {name}")
    if p is not None and c["is_admin"] and not p["is_admin"]:
        r["is_admin"] = False
        say(f"{name} stays without the rights of an administrator")
    if c["may_push"] and (p is None or not p["may_push"]):
        r["may_push"] = False
        if p is not None and not r["is_admin"]:
            say(f"{name} still may not push with the credential of the server")
    return r


def _confidential(p: dict[str, Any] | None, c: dict[str, Any]) -> dict[str, Any]:
    """Deleted content that comes back is not made stricter: nobody has decided that it is."""
    if p is None:
        return c
    r = dict(c)
    if RANK.get(p["classification"], 9) > RANK.get(c["classification"], 9):
        r["classification"] = p["classification"]
    if "local_only" in c:
        r["local_only"] = c["local_only"] or p["local_only"]
        r["web_research"] = c["web_research"] and p["web_research"]
    return r


def stricter(present: Policy, coming: Policy, base: Policy, say: Callable[[str], None]) -> Policy:
    """``base``: where the present data differed from the coming one when it took its place. What is still as it was then is no decision since."""
    out: Policy = {}
    for kind, rows in coming.items():
        now_, was, done = present.get(kind, {}), base.get(kind, {}), {}
        softer = 0
        for key, c in rows.items():
            p = now_.get(key)
            if p == c or (key in was and was[key] == p):
                done[key] = c
            elif kind == "connections":
                done[key] = max(p, c, key=CONNECTIONS.index)
                if done[key] != c:
                    say("offline mode stays switched on, although it is off in the earlier data")
            elif kind == "users":
                done[key] = _user(key, p, c, say)
            elif kind == "providers":
                done[key] = _provider(key, p, c, say)
            elif kind == "services":
                done[key] = _service(key, p, c, say)
            elif kind == "consent":
                done[key] = ""
                softer += bool(c)
            elif kind == "choices":
                done[key] = p if isinstance(c, dict) and c.get("kind") == "provider" else c
                if done[key] != c:
                    say(f"{CHOICES[key]} stays the one that is chosen now")
            else:
                done[key] = _confidential(p, c)
                softer += done[key] != c
        if softer:
            say(f"{softer} project(s) have to agree again before their text goes to a model outside" if kind == "consent"
                else f"{softer} {kind[:-1]}(s) keep the stricter confidentiality that they have now")
        out[kind] = done
    return out


def differences(now_: Policy, instead: Policy) -> Policy:
    """Where ``instead`` is not what it replaces. ``None``: it is not there at all. For a later ``undo-restore``."""
    out = {}
    for kind, rows in now_.items():
        tell_absent = kind not in CONFIDENTIAL  # nothing follows from it for them
        d = {k: instead[kind].get(k) for k, v in rows.items() if instead[kind].get(k) != v and (k in instead[kind] or tell_absent)}
        if d:
            out[kind] = d
    return out


def write(conn: sqlite3.Connection, before: Policy, after: Policy) -> None:
    """Only what differs."""
    def changed(kind: str) -> list[tuple[str, Any]]:
        return [(k, v) for k, v in after[kind].items() if before[kind].get(k) != v]

    for _, mode in changed("connections"):
        put(conn, KEY, mode)
    for key, choice in changed("choices"):
        put(conn, key, choice)
    for name, u in changed("users"):
        conn.execute("UPDATE users SET disabled=?, is_admin=? WHERE username=?", (int(u["disabled"]), int(u["is_admin"]), name))
        if u["may_push"] != before["users"][name]["may_push"]:  # it is only ever taken away here
            uid = conn.execute("SELECT id FROM users WHERE username=?", (name,)).fetchone()[0]
            put(conn, PUSH, [i for i in _pushers(conn) if i != uid])
    for pid, p in changed("providers"):
        conn.execute("UPDATE providers SET enabled=?, approved_classifications_json=?, config_json=? WHERE id=?", (int(p["enabled"]), json.dumps(p["approved"]), json.dumps(p["config"]), pid))
    for sid, s in changed("services"):
        conn.execute("UPDATE research_services SET enabled=?, config_json=? WHERE id=?", (int(s["enabled"]), json.dumps(s["config"]), sid))
    for pid, c in changed("consent"):
        conn.execute("UPDATE index_state SET embedding_consent=? WHERE project_id=?", (c, pid))
    for cid, v in changed("conversations"):
        s = _object(conn.execute("SELECT settings_json FROM conversations WHERE id=?", (cid,)).fetchone()[0])
        s |= {k: v[k] for k in ("local_only", "web_research") if before["conversations"][cid][k] != v[k]}
        conn.execute("UPDATE conversations SET classification=?, settings_json=? WHERE id=?", (v["classification"], json.dumps(s), cid))
    projects = changed("projects")
    for pid, v in projects:
        conn.execute("UPDATE projects SET classification=? WHERE id=?", (v["classification"], pid))
    files = changed("files")
    for fid, v in files:
        conn.execute("UPDATE files SET classification=? WHERE id=?", (v["classification"], fid))
    # What was derived from them: the index, and work that has begun.
    for where, what in ((("project_id", pid), v["classification"]) for pid, v in projects):
        lower = [x for x, n in RANK.items() if n < RANK[what]]
        marks = ",".join("?" * len(lower))
        for t in {"documents", "agent_runs", "workflow_runs"} & tables(conn):
            conn.execute(f"UPDATE {t} SET classification=? WHERE {where[0]}=? AND classification IN ({marks})", (what, where[1], *lower))  # noqa: S608 - fixed names
    for fid, v in files:
        lower = [x for x, n in RANK.items() if n < RANK[v["classification"]]]
        conn.execute(f"UPDATE documents SET classification=? WHERE source='upload' AND source_ref=? AND classification IN ({','.join('?' * len(lower))})", (v["classification"], fid, *lower))  # noqa: S608


# -- what is used up -----------------------------------------------------------------------------------------------------------------
def counters(old: sqlite3.Connection, new: sqlite3.Connection) -> bool:
    """Per day, never less than either of both. Returns whether a table that holds something is missing in the coming data."""
    lost = False
    there, here = tables(old), tables(new)
    for t, key in COUNTERS.items():
        if t not in there:
            continue
        rows = old.execute(f"SELECT * FROM {t} WHERE requests > 0").fetchall()  # noqa: S608 - fixed names
        if t not in here:
            lost = lost or bool(old.execute(f"SELECT 1 FROM {t} WHERE day >= ? AND requests > 0", (today(-1),)).fetchone())  # noqa: S608
            continue
        names = [c for c in columns(old, t) if c in columns(new, t)]
        index = {c: i for i, c in enumerate(columns(old, t))}
        values = [c for c in names if c not in (key, "day")]
        new.executemany(f"INSERT INTO {t}({', '.join(names)}) VALUES ({', '.join('?' * len(names))}) ON CONFLICT({key}, day) DO UPDATE SET "  # noqa: S608
                        + ", ".join(f"{c} = max({c}, excluded.{c})" for c in values), [[r[index[c]] for c in names] for r in rows])
    return lost


def stops(old: sqlite3.Connection, new: sqlite3.Connection) -> None:
    """A provider for free use that has reported a cost stands still until its owner has looked."""
    if {"provider_checks"} <= tables(old) & tables(new):
        names = [c for c in columns(old, "provider_checks") if c in columns(new, "provider_checks")]
        for r in old.execute(f"SELECT {', '.join(names)} FROM provider_checks WHERE subject = 'charged'").fetchall():  # noqa: S608
            new.execute(f"INSERT OR IGNORE INTO provider_checks({', '.join(names)}) SELECT {', '.join('?' * len(names))} WHERE EXISTS (SELECT 1 FROM providers WHERE id = ?)",  # noqa: S608
                        (*r, r[names.index("provider_id")]))


def today(days: int = 0) -> str:
    return datetime.fromtimestamp(time.time() + days * 86400, UTC).strftime("%Y-%m-%d")


def clock_is_behind(conn: sqlite3.Connection) -> bool:
    """Something was counted or paid for on a day (UTC) that has not come yet. Then nobody knows which day it is, and the allowance of today may be used up already.

    The limits themselves count what lies on such a day as used today (``ProviderRegistry.usage_today``, ``Research.used_today``, ``costs._midnight``)."""
    there, day = tables(conn), today()
    if any(t in there and conn.execute(f"SELECT 1 FROM {t} WHERE day > ? AND requests > 0 LIMIT 1", (day,)).fetchone() for t in COUNTERS):  # noqa: S608
        return True
    tomorrow = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() + 86400
    return "provider_requests" in there and conn.execute("SELECT 1 FROM provider_requests WHERE started_at >= ? AND cost_kind <> 'refused' LIMIT 1", (tomorrow,)).fetchone() is not None


# -- who signs in ------------------------------------------------------------------------------------------------------------------------
def _print(encoded: object) -> str:
    """By which a password is recognised later as the one that a restore has put in place. Nothing can be tried out with it."""
    return hashlib.sha256(str(encoded).encode()).hexdigest()[:24]


def prints(conn: sqlite3.Connection) -> dict[str, str]:
    return {r[0]: _print(r[1]) for r in conn.execute("SELECT id, password_hash FROM users")}


def hold_sign_in(conn: sqlite3.Connection) -> None:
    """Of every account, also of a disabled one: whoever enables it again has not said with that that its old password is good."""
    conn.executemany("UPDATE users SET password_hash = ? WHERE id = ?", [(passwords.hold(h), i) for i, h in conn.execute("SELECT id, password_hash FROM users").fetchall()])


def began_with(base: dict[str, Any] | None) -> dict[str, str] | None:
    """The accounts that a restore has put in place, and by what their passwords are recognised. ``None``: an older version has not written it down."""
    found = (base or {}).get("sign_in")
    return found if isinstance(found, dict) else None


def sign_in(old: sqlite3.Connection, new: sqlite3.Connection, *, same: bool, base: dict[str, Any] | None, undone: bool) -> int:
    """With which password each account of the coming data can sign in. Returns how many keep the present one in place of their own.

    An account with the same number and the same name is the same one, if the present table of accounts is undamaged and of the same installation. It keeps the present
    password. Every other one waits for a confirmation, and so does one whose present password itself still waits: then nobody has said which is right.

    ``undone``: a restore is taken back, and the coming data was the present one before it. Its passwords were good until then. So only what has changed since counts, and the restored
    data remembers what it began with (``base["sign_in"]``, see ``prints``). Times are not asked: a clock can be wrong. Without that record, after a restore by an older version, a
    password that is not the same on both sides waits."""
    undamaged = str(old.execute("PRAGMA integrity_check(users)").fetchone()[0]) == "ok"
    here = {r[0]: (r[1].lower(), *r[2:]) for r in old.execute("SELECT id, username, password_hash, updated_at FROM users")} if undamaged and (same or undone) else {}
    began = began_with(base) if undone else None
    names = {r[0] for uid, r in here.items() if uid not in (began or {})}  # taken since, by another account
    kept = 0
    for uid, name, mine, at in new.execute("SELECT id, username, password_hash, updated_at FROM users").fetchall():
        p = here.get(uid)
        if p is not None and p[0] != name.lower():
            p = None
        good = p is not None and passwords.readable(p[1]) and not passwords.held(p[1])
        if not undone:
            put_in = p[1] if good else passwords.hold(mine)
        elif not undamaged:
            put_in = passwords.hold(mine)
        elif began is not None and (began.get(uid) == _print(p[1]) if p is not None else uid not in began and name.lower() not in names):
            put_in = mine  # as the restore has put it there, or not in the restored data at all
        elif began is None and p is None and name in (base or {}).get("users", {}) and base["users"][name] is None:  # type: ignore[index]
            put_in = mine  # not in the restored data, as the older version has written down
        elif began is not None:
            put_in = p[1] if good else passwords.hold(mine)
        else:
            put_in = mine if p is not None and p[1] == mine else passwords.hold(p[1] if good and p[2] >= at else mine)
        if put_in != mine:
            kept += good and put_in == p[1]
            new.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?", (put_in, p[2] if p is not None and put_in == p[1] else at, uid))
    return kept


# -- not known -----------------------------------------------------------------------------------------------------------------------
def hold(conn: sqlite3.Connection, why: list[str]) -> None:
    """Nothing leaves the own network until an operator has reconciled it. Reasons add up."""
    old = setting(conn, HOLD)
    before = [str(x) for x in old.get("why", [])] if isinstance(old, dict) else []
    put(conn, HOLD, {"at": old.get("at", time.time()) if isinstance(old, dict) else time.time(), "why": list(dict.fromkeys([*before, *why]))[:10]})
