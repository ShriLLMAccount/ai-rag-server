"""User and session management."""

from __future__ import annotations

import logging
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any

from .. import outcome
from ..db import Database, new_id, now
from .passwords import check_password_policy, dummy_verify, hash_password, verify_password
from .tokens import generate_token, hash_token

log = logging.getLogger("airag.auth")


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


# Each check of a password takes 32 MB on purpose. Without a limit, as many run at once as the server has threads: 1.3 GB.
PASSWORD_CHECKS = 2


class AuthService:
    def __init__(self, db: Database, *, ttl_hours: int, idle_hours: int) -> None:
        self.db = db
        self.ttl_s = ttl_hours * 3600
        self.idle_s = idle_hours * 3600
        self.password_checks = threading.BoundedSemaphore(PASSWORD_CHECKS)

    # -- users -----------------------------------------------------------------
    def user_count(self) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM users", default=0))

    def create_user(self, username: str, password: str, *, is_admin: bool = False) -> User:
        username = username.strip()
        if not username or len(username) > 64 or not username.replace("-", "").replace("_", "").replace(".", "").isalnum():
            raise AuthError("username must be 1-64 characters: letters, digits, '-', '_' or '.'")
        check_password_policy(password)
        if self.db.one("SELECT 1 FROM users WHERE username = ?", (username,)):
            raise AuthError("username already exists")
        uid = new_id("u_")
        t = now()
        self.db.execute(
            "INSERT INTO users(id, username, password_hash, is_admin, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (uid, username, hash_password(password), 1 if is_admin else 0, t, t),
        )
        return User(uid, username, is_admin)

    def set_password(self, username: str, password: str) -> None:
        check_password_policy(password)
        with self.db.tx() as c:
            row = c.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if not row:
                raise AuthError("no such user")
            c.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (hash_password(password), now(), row["id"]),
            )
            # Changing a password invalidates all existing sessions.
            c.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))

    def set_disabled(self, username: str, disabled: bool) -> None:
        with self.db.tx() as c:
            row = c.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if not row:
                raise AuthError("no such user")
            c.execute("UPDATE users SET disabled = ?, updated_at = ? WHERE id = ?", (int(disabled), now(), row["id"]))
            if disabled:
                c.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))

    def authenticate(self, username: str, password: str) -> User | None:
        row = self.db.one(
            "SELECT id, username, password_hash, is_admin, disabled FROM users WHERE username = ?",
            (username.strip(),),
        )
        if row is None:
            dummy_verify(password)
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        if row["disabled"]:
            return None
        return User(row["id"], row["username"], bool(row["is_admin"]))

    # -- sessions --------------------------------------------------------------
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
            "SELECT s.token_hash, s.csrf_token, s.expires_at, s.last_seen_at, u.id AS uid, u.username,"
            " u.is_admin, u.disabled FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
            (th,),
        )
        if row is None:
            return None
        t = now()
        if row["expires_at"] <= t or row["last_seen_at"] + self.idle_s <= t or row["disabled"]:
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

    def delete_session(self, token_hash: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def purge_expired(self) -> int:
        t = now()
        cur = self.db.execute(
            "DELETE FROM sessions WHERE expires_at <= ? OR last_seen_at + ? <= ?", (t, self.idle_s, t)
        )
        return cur.rowcount
