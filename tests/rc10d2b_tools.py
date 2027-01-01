"""What the tests of RC10D.2B share: a small installation with a provider, a budget and a search service, and ways to damage it.

Nothing here asks a provider: the addresses end in ``example.invalid``, and what "was spent" is written into the database."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import sqlite3
import tarfile
import time
import zlib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from airag.ops import datadir
from airag.providers.base import ProviderConfig
from airag.providers.costs import account_of
from integration.test_rc7_data_safety import fill

URL = "https://api.example.invalid/v1"
REQUEST = ("INSERT INTO provider_requests(provider_id, account, model, purpose, free_only, state, cost_kind, cost_usd, holder, started_at, expires_at)"
           " VALUES (?,?,?,'chat',0,?,?,?,'server',?,?)")


def damaged_in_the_middle(raw: bytes) -> bytes:
    """One other byte, and it matters. About one byte in six thousand does not: in a row of zeros two references back to earlier text can give the same content."""
    content = gzip.decompress(raw)
    for i in range(len(raw) // 2, len(raw)):
        other = raw[:i] + bytes([raw[i] ^ 0xFF]) + raw[i + 1:]
        try:
            if gzip.decompress(other) != content:
                return other
        except (OSError, EOFError, zlib.error):
            return other
    raise AssertionError("nothing in it matters")


def cloud(pid: str = "far", **more: Any) -> ProviderConfig:
    row: dict[str, Any] = {"kind": "openai_compatible", "display_name": "Far", "locality": "cloud", "base_url": URL, "approved_classifications": ["public", "private"]} | {
        k: more.pop(k) for k in ("kind", "display_name", "locality", "base_url", "approved_classifications", "enabled") if k in more}
    return ProviderConfig(id=pid, **row, config={"keyless": True, "models": ["x"], "default_model": "x", "may_cost": True, "daily_budget_usd": 5.0, "prices": {"x": {"prompt": 1, "completion": 1}}, **more})


def db(data: Path, *sql: str | tuple[str, tuple[Any, ...]]) -> list[Any]:
    """Runs the statements and returns the rows of the last one."""
    conn = sqlite3.connect(data / "airag.db" if data.is_dir() else data)
    conn.execute("PRAGMA foreign_keys=ON")
    rows: list[Any] = []
    try:
        for s in sql:
            rows = conn.execute(*((s,) if isinstance(s, str) else s)).fetchall()
        conn.commit()
    finally:
        conn.close()
    return rows


def put(data: Path, cfg: ProviderConfig) -> None:
    db(data, ("INSERT INTO providers(id, kind, display_name, locality, base_url, approved_classifications_json, config_json, enabled, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,1,1)"
              " ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, locality=excluded.locality, base_url=excluded.base_url, enabled=excluded.enabled,"
              " approved_classifications_json=excluded.approved_classifications_json, config_json=excluded.config_json",
              (cfg.id, cfg.kind, cfg.display_name, cfg.locality, cfg.base_url, json.dumps(list(cfg.approved_classifications)), json.dumps(cfg.config), int(cfg.enabled))))


def service(data: Path, sid: str = "sx", *, enabled: bool = True, limit: int = 50, url: str = "https://s.example.invalid") -> None:
    db(data, ("INSERT INTO research_services(id, kind, display_name, base_url, config_json, enabled, created_at, updated_at) VALUES (?,'mediawiki','S',?,?,?,1,1)"
              " ON CONFLICT(id) DO UPDATE SET base_url=excluded.base_url, config_json=excluded.config_json, enabled=excluded.enabled",
              (sid, url, json.dumps({"daily_limit": limit, "cannot_charge": True}), int(enabled))))


def today(back: int = 0) -> str:
    """``back`` days ago, so -1 is tomorrow. (``policy.today`` in the application counts the other way round.)"""
    return datetime.fromtimestamp(time.time() - back * 86400, UTC).strftime("%Y-%m-%d")


def used(data: Path, requests: int, *, pid: str = "far", sid: str = "sx", day: str = "") -> None:
    db(data, ("INSERT INTO provider_usage(provider_id, day, requests) VALUES (?,?,?) ON CONFLICT(provider_id, day) DO UPDATE SET requests=excluded.requests", (pid, day or today(), requests)),
       ("INSERT INTO research_usage(service_id, day, requests) VALUES (?,?,?) ON CONFLICT(service_id, day) DO UPDATE SET requests=excluded.requests", (sid, day or today(), requests)))


def spent(data: Path, usd: float, model: str = "x", *, cfg: ProviderConfig | None = None, at: float = 0.0) -> None:
    cfg, at = cfg or cloud(), at or time.time()
    db(data, (REQUEST, (cfg.id, account_of(cfg), model, "settled", "reported", usd, at, at)))


def counted(data: Path) -> dict[str, Any]:
    """What is used up today and what is still allowed, as the application itself would read it."""
    rows = db(data, "SELECT COALESCE(SUM(cost_usd), 0), COUNT(*) FROM provider_requests")[0]
    get = lambda sql: (db(data, (sql, (today(),))) or [(0,)])[0][0]  # noqa: E731
    return {"usd": rows[0], "records": rows[1], "requests": get("SELECT requests FROM provider_usage WHERE provider_id='far' AND day=?"),
            "searches": get("SELECT requests FROM research_usage WHERE service_id='sx' AND day=?")}


def provider(data: Path, pid: str = "far") -> dict[str, Any]:
    r = db(data, ("SELECT enabled, approved_classifications_json, base_url, config_json FROM providers WHERE id=?", (pid,)))[0]
    return {"enabled": bool(r[0]), "approved": json.loads(r[1]), "base_url": r[2], **json.loads(r[3])}


def setting(data: Path, key: str) -> Any:
    r = db(data, ("SELECT value_json FROM settings WHERE key=?", (key,)))
    return json.loads(r[0][0]) if r else None


def choose(data: Path, mode: str) -> None:
    db(data, ("INSERT INTO settings(key, value_json, updated_at) VALUES ('connections', ?, 1) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json", (json.dumps(mode),)))


def world(data: Path, title: str = "first") -> dict[str, str]:
    """``fill``, with a provider that may cost money, a search service, and something used today."""
    ids = fill(data, title)
    put(data, cloud())
    service(data)
    used(data, 2)
    spent(data, 0.5)
    return ids


def upload_of(data: Path) -> Path:
    return data / "uploads" / str(db(data, "SELECT storage_name FROM files")[0][0])


def damage_upload(data: Path) -> Path:
    """Other bytes of the same length, and nothing of the file's metadata tells."""
    import os

    p = upload_of(data)
    st = p.stat()
    p.write_bytes(b"S" + p.read_bytes()[1:] if p.read_bytes()[:1] != b"S" else b"T" + p.read_bytes()[1:])
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert p.stat().st_size == st.st_size
    return p


def repack(archive: Path, out: Path, change: Callable[[dict[str, Any], dict[str, bytes]], None]) -> Path:
    """The same archive with something changed: (manifest, members). The hashes of changed members are put right, as a careful forger or an older version would."""
    members: dict[str, bytes] = {}
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar:
            members[m.name] = (tar.extractfile(m) or io.BytesIO()).read()
    manifest = json.loads(members.pop("manifest.json"))
    change(manifest, members)
    for f in manifest["files"]:
        if f["path"] in members:
            f["size"], f["sha256"] = len(members[f["path"]]), hashlib.sha256(members[f["path"]]).hexdigest()
    with gzip.open(out, "wb", compresslevel=1) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        for name, data in [*members.items(), ("manifest.json", json.dumps(manifest).encode())]:
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), 0o600
            tar.addfile(ti, io.BytesIO(data))
    return out


def newer(db_file: Path, version: int = 999) -> None:
    db(db_file, ("INSERT INTO schema_migrations(version, name, checksum, applied_at) VALUES (?, 'later', 'x', 1)", (version,)))


def snapshot(data: Path) -> dict[str, str]:
    """Every file of the installation apart from what an operation may note about itself."""
    skip = {"ops", "tmp", "logs", *(x for x in (datadir.USE, datadir.OPS, datadir.SERVER))}
    out = {str(p.relative_to(data)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(data.rglob("*"))
           if p.is_file() and not p.is_symlink() and p.relative_to(data).parts[0] not in skip and not p.name.startswith("airag.db")}
    conn = sqlite3.connect(data / "airag.db")
    try:
        out["airag.db"] = hashlib.sha256("\n".join(conn.iterdump()).encode()).hexdigest()
    except sqlite3.DatabaseError:
        out["airag.db"] = hashlib.sha256((data / "airag.db").read_bytes()).hexdigest()
    finally:
        conn.close()
    return out
