"""Shared by the tests of RC10D.2A: where can a text still be found, and what is the same in every version of the application."""

from __future__ import annotations

import io
import json
import sqlite3
import tarfile
from pathlib import Path
from typing import Any

from airag.ops import backup


def ok(r: Any) -> Any:
    assert r.status_code == 200, (r.status_code, r.text[:400])
    return r.json()


def project(client: Any, name: str = "Willow", **kw: Any) -> str:
    return str(ok(client.post("/api/projects", json={"name": name, "classification": "public", **kw}))["id"])


def upload(client: Any, pid: str, name: str, body: str, **data: Any) -> str:
    return str(ok(client.post("/api/files", files={"file": (name, body.encode(), "text/plain")}, data={"project_id": pid, "kind": "document", **data}))["id"])


def write(client: Any, pid: str, path: str, text: str) -> None:
    ok(client.put(f"/api/projects/{pid}/files/content", json={"path": path, "content": text}))


def remove(client: Any, pid: str, path: str, forever: bool = True) -> None:
    ok(client.post(f"/api/projects/{pid}/files/delete", json={"path": path, "forever": forever}))


def index(client: Any, pid: str) -> dict[str, Any]:
    return dict(ok(client.post(f"/api/projects/{pid}/index")))


def search(client: Any, pid: str, words: str, mode: str = "hybrid", k: int = 10) -> dict[str, Any]:
    return dict(ok(client.post(f"/api/projects/{pid}/search", json={"query": words, "mode": mode, "top_k": k})))


def texts(client: Any, pid: str, words: str, mode: str = "hybrid", k: int = 10) -> str:
    return json.dumps(search(client, pid, words, mode, k)["results"])


def conversation(client: Any, pid: str | None, provider: str = "simulated", **kw: Any) -> str:
    return str(ok(client.post("/api/conversations", json={"title": "t", "provider_id": provider, "project_id": pid, "classification": "public", **kw}))["id"])


def ask(client: Any, cid: str, text: str, **kw: Any) -> Any:
    return client.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, **kw})


def attach(client: Any, cid: str, pid: str | None, name: str, body: str) -> str:
    where = {"conversation_id": cid, "kind": "attachment"} | ({"project_id": pid} if pid else {})
    return str(ok(client.post("/api/files", files={"file": (name, body.encode(), "text/plain")}, data=where))["id"])


def settle(ctx: Any) -> None:
    """What the application does by itself soon after a deletion. (A version that does nothing has nothing to wait for.)"""
    try:
        from airag.core import forget
    except ImportError:
        return
    assert forget.scrub(ctx.db)["done"] is True


def in_database(db_file: Path, marker: str) -> list[str]:
    """In which tables, and in which entries of the search index. The index is asked for its words, also those of deleted rows."""
    found = []
    conn = sqlite3.connect(db_file)
    try:
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            for row in conn.execute(f'SELECT * FROM "{table}"'):  # noqa: S608
                if any(marker.lower() in (v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)).lower() for v in row):
                    found.append(table)
                    break
    finally:
        conn.close()
    return found


def in_files(data: Path, marker: str) -> list[str]:
    """Which files of the data directory hold it, byte by byte; the archives are looked at in ``in_backup``."""
    m = marker.lower().encode()
    return sorted(str(p.relative_to(data)) for p in data.rglob("*") if p.is_file() and not p.is_symlink() and "backups" not in p.relative_to(data).parts[:1]
                  and m in p.read_bytes().lower())


def in_archive(archive: Path, marker: str) -> list[str]:
    m, found = marker.lower().encode(), []
    with tarfile.open(archive) as tar:
        for member in tar:
            if member.isfile() and m in io.BufferedReader(tar.extractfile(member)).read().lower():  # type: ignore[arg-type]
                found.append(member.name)
    return found


def new_backup(ctx: Any) -> Path:
    return Path(backup.run_backup(ctx.settings)["path"])
