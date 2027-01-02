"""User and session management."""

from __future__ import annotations

import logging
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any

from .. import outcome
from ..core.audit import audit
from ..db import Database, dumps, loads, new_id, now
from . import passwords
from .passwords import check_password_policy, dummy_verify, hash_password, verify_password
from .tokens import generate_token, hash_token

log = logging.getLogger("airag.auth")

PUSH = "git_push"  # in ``settings``: the numbers of the accounts, besides the administrators, that may push with the credential of the server
AHEAD_S = 300.0    # so far may a time that was noted lie ahead of the clock. Beyond that the clock was set back, and nobody knows how old the thing is


@dataclass
class User:
    id: str
    username: str
    is_admin: bool


@dataclass
class Session:
    user: User
    token_hash: str
    csrf_token: str
    expires_at: float


class AuthError(Exception):
    pass


class LastAdministrator(AuthError):
    """Afterwards nobody could administer this installation in the browser."""


class SignInHeld(AuthError):
    """The password is right, and it came back with a restore: nobody on the machine has confirmed yet that it still applies."""


class ChangedMeanwhile(AuthError):
    """Somebody else has changed the account between the check and the change. Theirs stays."""


# Each check of a password takes 32 MB on purpose. Without a limit, as many run at once as the server has threads: 1.3 GB.
PASSWORD_CHECKS = 2

USABLE_ADMIN = "is_admin = 1 AND disabled = 0"


def can_sign_in(row: Any) -> bool:
    """Of a row of ``users``: whether its owner gets in with the right password."""
    return not row["disabled"] and not passwords.held(row["password_hash"]) and passwords.readable(row["password_hash"])


def owning_tables(c: sqlite3.Connection) -> list[str]:
    """Every table whose rows belong to an account. Asked of the database, so that a table of a later version is not forgotten: what is forgotten here is deleted with the account."""
    return [t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()
            if any(r[1] == "owner_id" for r in c.execute(f"PRAGMA table_info({t})"))]


# Work that goes on by itself. ``?``: the account.
UNFINISHED = {
    "workflow_runs": "SELECT 1 FROM workflow_runs WHERE owner_id = ? AND status IN ('pending','running')",
    "evaluations": "SELECT 1 FROM evaluations WHERE owner_id = ? AND status IN ('queued','running')",
    "agent_runs": "SELECT 1 FROM agent_runs WHERE owner_id = ? AND state NOT IN ('COMPLETED','FAILED','CANCELLED','PAUSED','BLOCKED') AND state NOT LIKE 'AWAITING%'",
    "messages": "SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE c.owner_id = ? AND m.status = 'streaming'",
    "executions": "SELECT 1 FROM executions e JOIN projects p ON p.id = e.project_id WHERE p.owner_id = ? AND e.status IN ('queued','running')",
}


class AuthService:
    """Accounts, their rights and their sessions.

    Checking or computing a password takes a tenth of a second and longer on purpose. It never happens inside a transaction, because everybody else who writes would wait for it. So
    every change looks again, inside its transaction, whether what it was decided on still holds: an account that was disabled while its password was being checked does not get
    a session any more. ``by``: who does it, for the audit log. It is written in the same transaction."""

    def __init__(self, db: Database, *, ttl_hours: int, idle_hours: int) -> None:
        self.db = db
        self.ttl_s = ttl_hours * 3600
        self.idle_s = idle_hours * 3600
        self.password_checks = threading.BoundedSemaphore(PASSWORD_CHECKS)

    # -- accounts ----------------------------------------------------------------
    def user_count(self) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM users", default=0))

    def accounts(self) -> list[dict[str, Any]]:
        """For the command line and the overview. Without the passwords."""
        may_push = set(self._pushers())
        return [{"id": r["id"], "username": r["username"], "is_admin": bool(r["is_admin"]), "disabled": bool(r["disabled"]), "created_at": r["created_at"],
                 "waits": passwords.held(r["password_hash"]), "unreadable": not passwords.readable(r["password_hash"]), "may_push": bool(r["is_admin"]) or r["id"] in may_push,
                 "sessions": r["sessions"]}
                for r in self.db.query("SELECT u.*, (SELECT COUNT(*) FROM sessions s WHERE s.user_id = u.id AND s.expires_at > ?) AS sessions FROM users u ORDER BY u.created_at, u.id", (now(),))]

    @staticmethod
    def _row(c: sqlite3.Connection, username: str) -> sqlite3.Row:
        row = c.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
        if row is None:
            raise AuthError("no such user")
        return row

    @staticmethod
    def _keep_an_administrator(c: sqlite3.Connection, row: sqlite3.Row, force: bool) -> None:
        """Only an account that can sign in counts. Inside the transaction of the change, so that two administrators cannot remove each other at the same moment."""
        if force or not row["is_admin"] or not can_sign_in(row):
            return
        if not any(can_sign_in(r) for r in c.execute(f"SELECT * FROM users WHERE {USABLE_ADMIN} AND id <> ?", (row["id"],))):  # noqa: S608 - fixed text
            raise LastAdministrator(f"{row['username']} is the only administrator who can sign in")

    def create_user(self, username: str, password: str, *, is_admin: bool = False, by: str = "cli") -> User:
        username = username.strip()
        if not username or len(username) > 64 or not username.replace("-", "").replace("_", "").replace(".", "").isalnum():
            raise AuthError("username must be 1-64 characters: letters, digits, '-', '_' or '.'")
        check_password_policy(password)
        if self.db.one("SELECT 1 FROM users WHERE username = ?", (username,)):
            raise AuthError("username already exists")
        uid, encoded = new_id("u_"), hash_password(password)
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
                raise AuthError("username already exists")
            t = now()
            c.execute("INSERT INTO users(id, username, password_hash, is_admin, created_at, updated_at) VALUES (?,?,?,?,?,?)", (uid, username, encoded, 1 if is_admin else 0, t, t))
            audit(self.db, by, "user_created", "user", uid, username=username, is_admin=is_admin)
        return User(uid, username, is_admin)

    def set_password(self, username: str, password: str, *, by: str = "cli") -> None:
        """Also of an account whose sign-in waits after a restore: with a new password, the old one that came back does not matter any more."""
        check_password_policy(password)
        encoded = hash_password(password)
        with self.db.tx() as c:
            row = self._row(c, username)
            self._put_password(c, row["id"], encoded)
            audit(self.db, by, "password_set", "user", row["id"], username=row["username"], waited=passwords.held(row["password_hash"]))

    @staticmethod
    def _put_password(c: sqlite3.Connection, uid: str, encoded: str) -> None:
        c.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?", (encoded, now(), uid))
        c.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))  # a new password ends all existing sessions

    def change_password(self, session: Session, current: str, new: str) -> bool:
        """By the person themselves. ``False``: the current one is wrong."""
        row = self.db.one("SELECT password_hash FROM users WHERE id = ?", (session.user.id,))
        if row is None or not verify_password(current, row["password_hash"]):
            return False
        check_password_policy(new)
        encoded = hash_password(new)
        with self.db.tx() as c:
            still = c.execute("SELECT u.password_hash, u.disabled FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", (session.token_hash,)).fetchone()
            if still is None or still["disabled"] or still["password_hash"] != row["password_hash"]:
                raise ChangedMeanwhile("the account was changed elsewhere in the same moment; the password was not changed here")
            self._put_password(c, session.user.id, encoded)
            audit(self.db, session.user.id, "password_changed", "user", session.user.id)
        return True

    def set_disabled(self, username: str, disabled: bool, *, force: bool = False, by: str = "cli") -> None:
        with self.db.tx() as c:
            row = self._row(c, username)
            if disabled:
                self._keep_an_administrator(c, row, force)
            c.execute("UPDATE users SET disabled = ?, updated_at = ? WHERE id = ?", (int(disabled), now(), row["id"]))
            withdrawn = 0
            if disabled:
                c.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
                withdrawn = self._withdraw_workers(c, row["id"])
            audit(self.db, by, "user_disabled" if disabled else "user_enabled", "user", row["id"], username=row["username"], **({"worker_access_withdrawn": withdrawn} if withdrawn else {}))

    def set_admin(self, username: str, is_admin: bool, *, force: bool = False, by: str = "cli") -> None:
        """Counts from the next request on, because every request reads it anew."""
        with self.db.tx() as c:
            row = self._row(c, username)
            if not is_admin:
                self._keep_an_administrator(c, row, force)
            c.execute("UPDATE users SET is_admin = ?, updated_at = ? WHERE id = ?", (int(is_admin), now(), row["id"]))
            withdrawn = 0 if is_admin else self._withdraw_workers(c, row["id"])
            audit(self.db, by, "admin_granted" if is_admin else "admin_revoked", "user", row["id"], username=row["username"], **({"worker_access_withdrawn": withdrawn} if withdrawn else {}))

    @staticmethod
    def _withdraw_workers(c: sqlite3.Connection, uid: str) -> int:
        """Only administrators let workers in. A token that one has made, and knows, must not outlive that right."""
        ids = [r[0] for r in c.execute("SELECT id FROM worker_enrollments WHERE created_by = ? AND revoked_at IS NULL", (uid,))]
        c.executemany("UPDATE worker_enrollments SET revoked_at = ? WHERE id = ?", [(now(), i) for i in ids])
        c.executemany("UPDATE workers SET status = 'revoked' WHERE enrollment_id = ? AND status IN ('active','stale')", [(i,) for i in ids])
        return len(ids)

    # -- after a restore -----------------------------------------------------------
    def waiting(self) -> list[dict[str, Any]]:
        """Accounts whose sign-in waits for a confirmation."""
        return [a for a in self.accounts() if a["waits"]]

    def confirm(self, usernames: list[str], *, by: str = "cli") -> list[str]:
        """The passwords that came back with a restore are the right ones, says who has access to the machine. All of them or none. Nothing else is decided with it: what is
        disabled stays so, and so does what waits for ``airag reconcile``."""
        done = []
        with self.db.tx() as c:
            for name in usernames:
                row = self._row(c, name)
                if not passwords.held(row["password_hash"]):
                    raise AuthError(f"the sign-in of {row['username']} does not wait for a confirmation")
                if not passwords.readable(row["password_hash"]):
                    raise AuthError(f"the password of {row['username']} came back damaged; set a new one: airag user set-password {row['username']}")
                c.execute("UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?", (passwords.released(row["password_hash"]), now(), row["id"]))
                audit(self.db, by, "sign_in_confirmed", "user", row["id"], username=row["username"], is_admin=bool(row["is_admin"]))
                done.append(row["username"])
        return done

    # -- who may use the credential for git --------------------------------------------
    def _pushers(self) -> list[str]:
        ids = loads(self.db.scalar("SELECT value_json FROM settings WHERE key = ?", (PUSH,)), [])
        return [str(i) for i in ids] if isinstance(ids, list) else []

    def may_push(self, user_id: str) -> bool:
        """The server has one credential for pushing, and it is its owner's. So it is used for administrators, and for whom one of them has named."""
        row = self.db.one("SELECT * FROM users WHERE id = ?", (user_id,))
        return row is not None and can_sign_in(row) and (bool(row["is_admin"]) or user_id in self._pushers())

    def set_push(self, username: str, allowed: bool, *, by: str = "cli") -> None:
        with self.db.tx() as c:
            row = self._row(c, username)
            self._put_pushers(c, [i for i in self._pushers() if i != row["id"]] + ([row["id"]] if allowed else []))
            audit(self.db, by, "git_push_granted" if allowed else "git_push_revoked", "user", row["id"], username=row["username"])

    @staticmethod
    def _put_pushers(c: sqlite3.Connection, ids: list[str]) -> None:
        c.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
                  (PUSH, dumps(sorted(set(ids))), now()))

    # -- removing an account ------------------------------------------------------------
    def belongings(self, username: str) -> dict[str, int]:
        """How many rows of which table belong to the account."""
        c = self.db.conn
        uid = self._row(c, username)["id"]
        return {t: n for t in owning_tables(c) if (n := int(c.execute(f"SELECT COUNT(*) FROM {t} WHERE owner_id = ?", (uid,)).fetchone()[0]))}  # noqa: S608 - names of tables

    def remove(self, username: str, *, transfer_to: str | None = None, by: str = "cli") -> dict[str, int]:
        """Take an account away for good. Nothing that it owns is deleted: it goes to another account, or the removal is refused. Returns what went there.

        Only a disabled account, because disabling is the step that ends its sessions and its work, and the one that can be taken back."""
        with self.db.tx() as c:
            row = self._row(c, username)
            name, uid = row["username"], row["id"]
            if not row["disabled"]:
                raise AuthError(f"{name} is not disabled. Disable the account first (airag user disable {name}); that can be undone, a removal cannot")
            if any(c.execute(f"{sql} LIMIT 1", (uid,)).fetchone() for sql in UNFINISHED.values()):
                raise AuthError(f"work of {name} has not ended yet. A server that runs ends it within a few seconds; one that is stopped does so at its next start")
            own = self.belongings(name)
            if own and transfer_to is None:
                raise AuthError(f"{name} owns {', '.join(f'{n} {t}' for t, n in own.items())}. Nothing of it is deleted with the account: name who gets it (--transfer-to OTHER), or leave the account disabled")
            to = None
            if transfer_to is not None:
                to = self._row(c, transfer_to)
                if to["id"] == uid or to["disabled"]:
                    raise AuthError("the other account must be another one, and not disabled")
                for t in own:
                    c.execute(f"UPDATE {t} SET owner_id = ? WHERE owner_id = ?", (to["id"], uid))  # noqa: S608 - names of tables
            self._withdraw_workers(c, uid)
            self._put_pushers(c, [i for i in self._pushers() if i != uid])
            c.execute("DELETE FROM users WHERE id = ?", (uid,))
            audit(self.db, by, "user_removed", "user", uid, username=name, was_admin=bool(row["is_admin"]), transferred_to=to["id"] if to else None, transferred=own)
        return own

    def _checked(self, username: str, password: str) -> sqlite3.Row | None:
        """The account, if this is its password and it is not disabled. The same time passes for a name that does not exist."""
        row = self.db.one("SELECT * FROM users WHERE username = ?", (username.strip(),))
        if row is None or not passwords.readable(row["password_hash"]):
            dummy_verify(password)
            return None
        return row if verify_password(password, passwords.released(row["password_hash"])) and not row["disabled"] else None

    def authenticate(self, username: str, password: str) -> User | None:
        row = self._checked(username, password)
        return None if row is None or passwords.held(row["password_hash"]) else User(row["id"], row["username"], bool(row["is_admin"]))

    # -- sessions --------------------------------------------------------------
    def sign_in(self, username: str, password: str, *, client_ip: str = "", user_agent: str = "", instead_of: str | None = None) -> tuple[str, Session] | None:
        """A new session, or ``None``: wrong, unknown or disabled, and nobody is told which. Raises ``SignInHeld`` only to somebody who knows the password.

        ``instead_of``: the token that this browser still had. The session behind it ends, whoever it belonged to."""
        row = self._checked(username, password)
        if row is None:
            return None
        if passwords.held(row["password_hash"]):
            audit(self.db, f"ip:{client_ip}", "login_held", "user", row["id"])
            raise SignInHeld("the sign-in of this account waits for a confirmation after a restore")
        with self.db.tx() as c:
            u = c.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
            if u is None or u["disabled"] or u["password_hash"] != row["password_hash"]:
                return None  # disabled, removed or given another password while this one was being checked
            made = self.create_session(User(u["id"], u["username"], bool(u["is_admin"])), client_ip=client_ip, user_agent=user_agent)
            if instead_of:
                c.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(instead_of),))
            audit(self.db, u["id"], "login", "user", u["id"], ip=client_ip)
        return made

    def create_session(self, user: User, *, client_ip: str = "", user_agent: str = "") -> tuple[str, Session]:
        token = generate_token("s_")
        th = hash_token(token)
        csrf = secrets.token_urlsafe(32)
        t = now()
        exp = t + self.ttl_s
        self.db.execute(
            "INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, last_seen_at, expires_at, client_ip, user_agent)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (th, user.id, csrf, t, t, exp, client_ip[:64], user_agent[:256]),
        )
        return token, Session(user, th, csrf, exp)

    def get_session(self, token: str | None) -> Session | None:
        if not token or len(token) > 200:
            return None
        th = hash_token(token)
        row = self.db.one(
            "SELECT s.token_hash, s.csrf_token, s.created_at, s.expires_at, s.last_seen_at, u.id AS uid, u.username,"
            " u.is_admin, u.disabled, u.password_hash FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
            (th,),
        )
        if row is None:
            return None
        t = now()
        ahead = max(row["created_at"], row["last_seen_at"]) > t + AHEAD_S  # the clock was set back: nobody knows how old this session is
        if row["expires_at"] <= t or row["last_seen_at"] + self.idle_s <= t or ahead or row["disabled"] or passwords.held(row["password_hash"]):
            self._note("DELETE FROM sessions WHERE token_hash = ?", (th,))
            return None
        if t - row["last_seen_at"] > 60:
            self._note("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (t, th))
        return Session(User(row["uid"], row["username"], bool(row["is_admin"])), th, row["csrf_token"], row["expires_at"])

    def _note(self, sql: str, params: tuple[Any, ...]) -> None:
        """Bookkeeping that the next request does again. With a full disk, what is there can still be read; without it a session only ends earlier."""
        try:
            with outcome.aside():
                self.db.execute(sql, params)
        except sqlite3.Error as exc:
            if not outcome.storage_trouble(exc):
                raise
            log.warning("when a session was used last could not be noted: %s", exc)

    def peek(self, token: str | None) -> bool:
        """Whether this may be a session, without noting anything: asked before the body of a request is read. ``get_session`` decides."""
        return bool(token) and len(str(token)) <= 200 and self.db.one("SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at > ?", (hash_token(str(token)), now())) is not None

    def delete_session(self, token_hash: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def sessions(self, username: str) -> list[dict[str, Any]]:
        """The first characters of the hash name a session. They open nothing."""
        uid = self._row(self.db.conn, username)["id"]
        return [{"id": r["token_hash"][:12], "created_at": r["created_at"], "last_seen_at": r["last_seen_at"], "expires_at": r["expires_at"], "client_ip": r["client_ip"] or "",
                 "user_agent": r["user_agent"] or ""} for r in self.db.query("SELECT * FROM sessions WHERE user_id = ? ORDER BY last_seen_at DESC", (uid,))]

    def end_sessions(self, username: str | None, *, session: str = "", by: str = "cli") -> int:
        """All of an account, one of them, or (without a name) everybody's."""
        with self.db.tx() as c:
            row = self._row(c, username) if username else None
            if session and not (len(session) >= 8 and session.isalnum()):
                raise AuthError("name the session as it is listed: airag user sessions NAME")
            where, params = ("user_id = ? AND token_hash LIKE ?", (row["id"], session + "%")) if row else ("1", ())
            n = c.execute(f"DELETE FROM sessions WHERE {where}", params).rowcount  # noqa: S608 - fixed text
            audit(self.db, by, "sessions_ended", "user", row["id"] if row else "", sessions=n, **({"username": row["username"]} if row else {"of": "everybody"}))
        return n

    def purge_expired(self) -> int:
        t = now()
        cur = self.db.execute(
            "DELETE FROM sessions WHERE expires_at <= ? OR last_seen_at + ? <= ? OR max(created_at, last_seen_at) > ?", (t, self.idle_s, t, t + AHEAD_S)
        )
        return cur.rowcount
