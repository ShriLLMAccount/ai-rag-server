"""Shared helpers of these scripts (not a check itself): the unmodified application in this process, with a temporary data directory.

AIRAG_SRC names the source root; the default is two or three directories above this file.
"""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_here = Path(__file__).resolve()
SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in _here.parents[2:4] if (p / "backend" / "airag").is_dir()), _here.parents[2]))
sys.path[:0] = [str(SRC / "backend"), str(SRC / "tests"), str(_here.parent)]
PASSWORD = "correct-horse-battery-staple"  # invented
RESULTS: list[bool] = []


def verdict(ok: bool, text: str) -> bool:
    """PASS: the promise is kept. DEFECT: it is not."""
    RESULTS.append(ok)
    print(("PASS   " if ok else "DEFECT ") + text, flush=True)
    return ok


def note(text: str) -> None:
    print("       " + text, flush=True)


def settings(data: Path, **over: Any) -> Any:
    from airag.config import load_settings

    env = {"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_JSON": "false", "AIRAG_LOG_LEVEL": "CRITICAL", "AIRAG_ALLOWED_HOSTS": "testserver"}
    return load_settings(env=env | {f"AIRAG_{k.upper()}": str(v) for k, v in over.items()})


def login(client: Any, name: str = "alice") -> Any:
    r = client.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return client


@contextmanager
def app(data: Path, *, raise_errors: bool = True, **over: Any) -> Iterator[tuple[Any, Any]]:
    """(client, ctx) of a started application; leaving it is an orderly stop."""
    from airag.api.app import create_app
    from airag.core.context import build_context
    from fastapi.testclient import TestClient

    if os.environ.get("DBCHECK_SECURE_DELETE") == "off":  # as with a Python whose SQLite was built without SECURE_DELETE (conda-forge, some builds of 3.13)
        from airag.db import Database

        if not hasattr(Database, "_as_built"):
            Database._as_built = Database._connect

            def connect(self: Any) -> Any:
                conn = Database._as_built(self)
                conn.execute("PRAGMA secure_delete=OFF")
                return conn
            Database._connect = connect
    ctx = build_context(settings(data, **over))
    if ctx.auth.user_count() == 0:
        ctx.auth.create_user("alice", PASSWORD, is_admin=True)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver", raise_server_exceptions=raise_errors) as client:
        yield login(client), ctx


@contextmanager
def temp_data() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="airag-dbcheck-") as d:
        yield Path(d) / "data"


def ok(r: Any) -> Any:
    assert r.status_code < 300, f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text[:300]}"
    return r.json()


def new_project(c: Any, name: str = "p", **kw: Any) -> str:
    return ok(c.post("/api/projects", json={"name": name, **kw}))["id"]


def new_conv(c: Any, **kw: Any) -> str:
    return ok(c.post("/api/conversations", json={"title": "t", "provider_id": "simulated", **kw}))["id"]


def say(c: Any, cid: str, text: str, **kw: Any) -> dict[str, Any]:
    return ok(c.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, **kw}))


def upload(c: Any, name: str, text: str | bytes, **form: str) -> dict[str, Any]:
    return ok(c.post("/api/files", files={"file": (name, text)}, data=form))


def find(data: Path, needle: str, *, ignore: tuple[str, ...] = ()) -> list[str]:
    """Every file below ``data`` whose bytes contain the needle, in any case and in UTF-8."""
    n = needle.lower().encode()
    return sorted(str(p.relative_to(data)) for p in data.rglob("*") if p.is_file() and not str(p.relative_to(data)).startswith(ignore) and n in p.read_bytes().lower())


def done() -> None:
    print(f"{sum(RESULTS)} of {len(RESULTS)} checks passed")
