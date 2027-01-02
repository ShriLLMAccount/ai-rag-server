"""What the tests of RC10D.3A share. Only names that were there before this batch are imported here, so that every test can also be run against the version before it and fails there
for what it is about, not for a missing function."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from airag.auth import service
from airag.ops import backup, datadir
from conftest import TEST_PASSWORD, make_settings
from rc10d2b_tools import db

OTHER = "another-long-password"
NEW = "a-brand-new-long-password"


def browser(client: TestClient) -> TestClient:
    """Another browser at the same application, and behind the same address."""
    return TestClient(client.app, base_url="http://testserver")


def sign_in(client: TestClient, name: str = "alice", password: str = TEST_PASSWORD) -> Any:
    r = client.post("/api/auth/login", json={"username": name, "password": password})
    if r.status_code == 200:
        client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return r


def while_checking(monkeypatch: Any, then: Any) -> list[int]:
    """Calls ``then`` once, right after a password was found to be right: the moment that a change by somebody else can fall into."""
    real, done = service.verify_password, []

    def checked(password: str, encoded: str) -> bool:
        good = real(password, encoded)
        if good and not done:
            done.append(1)
            then()
        return good

    monkeypatch.setattr(service, "verify_password", checked)
    return done


def ask_without_body(app: Any, path: str, size: int, headers: dict[str, str] | None = None, method: str = "POST") -> tuple[int, int]:
    """Announces a body of ``size`` bytes and counts how often the server asks for a part of it. Returns the status and that number."""
    status, asked = [], [0]

    async def receive() -> dict[str, Any]:
        asked[0] += 1
        if asked[0] * 65536 >= size:
            return {"type": "http.request", "body": b"x" * (size - (asked[0] - 1) * 65536), "more_body": False}
        return {"type": "http.request", "body": b"x" * 65536, "more_body": True}

    async def send(msg: dict[str, Any]) -> None:
        if msg["type"] == "http.response.start":
            status.append(msg["status"])

    given = {"host": "testserver", "content-length": str(size), "content-type": "multipart/form-data; boundary=x"} | (headers or {})
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
             "root_path": "", "headers": [(k.encode(), v.encode()) for k, v in given.items()], "client": ("127.0.0.1", 1), "server": ("testserver", 80)}
    asyncio.run(app(scope, receive, send))
    return status[0], asked[0]


def settings(data: Path) -> Any:
    return make_settings(data.parent, data_dir=data)


def make(data: Path, name: str = "b.tar.gz") -> Path:
    made = Path(backup.run_backup(settings(data))["path"])
    return made.rename(data.parent / name)


def restore(archive: Path, data: Path) -> dict[str, Any]:
    info = backup.restore_backup(archive, data, force=True)
    datadir.finish_interrupted_restore(data)
    return info


def undo(data: Path, name: str = "") -> dict[str, Any]:
    return backup.undo_restore(data, name)


def account(data: Path, name: str) -> dict[str, Any]:
    r = db(data, ("SELECT id, password_hash, is_admin, disabled FROM users WHERE username = ?", (name,)))[0]
    return dict(zip(("id", "password_hash", "is_admin", "disabled"), r, strict=True))
