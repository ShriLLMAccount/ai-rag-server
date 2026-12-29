"""Forward-only schema migrations.

Migrations are numbered SQL files in ``airag/db/migrations``. Each applied
migration is recorded with a SHA-256 checksum; if an applied file is later
modified, startup fails rather than silently diverging.
"""

from __future__ import annotations

import hashlib
import re
from importlib import resources

from .database import Database, now

_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    pass


def available_migrations() -> list[tuple[int, str, str]]:
    pkg = resources.files("airag.db") / "migrations"
    out: list[tuple[int, str, str]] = []
    for entry in pkg.iterdir():
        m = _NAME.match(entry.name)
        if not m:
            continue
        out.append((int(m.group(1)), entry.name, entry.read_text(encoding="utf-8")))
    out.sort()
    versions = [v for v, _, _ in out]
    if len(set(versions)) != len(versions):
        raise MigrationError("duplicate migration version numbers")
    return out


def _split_statements(sql: str) -> list[str]:
    """Split a migration into statements, respecting BEGIN...END trigger bodies."""
    statements: list[str] = []
    buf: list[str] = []
    in_trigger = False
    for line in sql.splitlines():
        stripped = line.strip()
        if not buf and (not stripped or stripped.startswith("--")):
            continue
        buf.append(line)
        upper = stripped.upper()
        if upper.startswith("CREATE TRIGGER"):
            in_trigger = True
        if in_trigger:
            if upper.endswith("END;"):
                statements.append("\n".join(buf))
                buf = []
                in_trigger = False
        elif stripped.endswith(";"):
            statements.append("\n".join(buf))
            buf = []
    if "".join(buf).strip():
        statements.append("\n".join(buf))
    return statements


def migrate(db: Database) -> list[str]:
    """Apply pending migrations. Returns the names applied."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL,"
        " applied_at REAL NOT NULL)"
    )
    applied = {r["version"]: r for r in db.query("SELECT * FROM schema_migrations")}
    done: list[str] = []
    for version, name, sql in available_migrations():
        checksum = hashlib.sha256(sql.encode()).hexdigest()
        if version in applied:
            if applied[version]["checksum"] != checksum:
                raise MigrationError(
                    f"migration {name} was modified after being applied (checksum mismatch)"
                )
            continue
        with db.tx() as c:
            if c.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                continue  # another process was faster
            for stmt in _split_statements(sql):
                c.execute(stmt)
            c.execute(
                "INSERT INTO schema_migrations(version, name, checksum, applied_at) VALUES (?,?,?,?)",
                (version, name, checksum, now()),
            )
        done.append(name)
    known = {v for v, _, _ in available_migrations()}
    unknown = set(applied) - known
    if unknown:
        raise MigrationError(
            f"database has migrations unknown to this version: {sorted(unknown)} (downgrade?)"
        )
    return done


def current_version(db: Database) -> int:
    return int(db.scalar("SELECT COALESCE(MAX(version), 0) FROM schema_migrations", default=0))
