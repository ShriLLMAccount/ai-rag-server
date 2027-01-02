"""Health answers within a bounded time, writes nothing, and says what is wrong (the delay of /healthz under a write lock).

``test_defect_…``: fails on RC10D.2B. The pages on a disk that is really full: test_rc10d2c_small_disk.py."""

from __future__ import annotations

import errno
import os
import sqlite3
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from rc10d2c_tools import Faults, sql_error


def test_the_page_for_supervision_keeps_its_form(app_ctx: Any) -> None:
    c, _ = app_ctx
    r = c.get("/healthz")
    assert r.status_code == 200 and set(r.json()) == {"ok", "version"} and r.json()["ok"] is True


def test_defect_three_questions_three_answers(app_ctx: Any) -> None:
    c, _ = app_ctx
    c.cookies.clear()
    assert c.get("/livez").json() == {"alive": True}
    r = c.get("/readyz")
    assert r.status_code == 200 and set(r.json()) == {"ready", "database", "storage"} and r.json()["database"] == "ok"


def test_health_stores_nothing_in_the_database(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, ctx = app_ctx
    faults = Faults(ctx, monkeypatch)
    with faults.armed():
        for path in ("/livez", "/healthz"):
            assert c.get(path).status_code == 200
        assert not [s for s in faults.steps if not s.startswith(("open", "write"))], faults.steps
        if hasattr(ctx, "health"):
            r = c.get("/readyz")
            assert r.status_code == 503 and r.json() == {"ready": False, "database": "ok", "storage": "not_writable"}, "a quota, for example: the file system has room, and does not take anything"
    assert not list((ctx.settings.data_dir / "tmp").glob(".airag-probe-*"))


def test_defect_a_device_that_does_not_answer_holds_up_one_thread_and_no_page(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reading hangs, as on a network disk that went away. Each page comes after the limit at the latest, and the questions do not pile up."""
    c, ctx = app_ctx
    go, n = threading.Event(), []
    monkeypatch.setattr(ctx.db, "readable", lambda: n.append(1) or go.wait(30))
    ctx.health.wait_s = 0.2
    before = threading.active_count()
    for _ in range(4):
        begin = time.monotonic()
        r = c.get("/healthz")
        assert r.status_code == 503 and r.json()["ok"] is False and time.monotonic() - begin < 2
        assert c.get("/livez").status_code == 200
    r = c.get("/readyz")
    assert r.status_code == 503 and r.json()["database"] == "no_answer"
    assert len(n) == 1 and threading.active_count() <= before + 2, "one question is out, and everybody waits for that one"
    go.set()
    end = time.monotonic() + 10
    while c.get("/healthz").status_code != 200 and time.monotonic() < end:
        time.sleep(0.05)
    assert c.get("/healthz").status_code == 200, "and it recovers by itself"


def test_a_database_that_cannot_be_read_is_not_healthy(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    c, ctx = app_ctx
    monkeypatch.setattr(ctx.db, "readable", lambda: (_ for _ in ()).throw(sqlite3.DatabaseError("file is not a database")))
    assert c.get("/healthz").status_code == 503


@pytest.mark.parametrize(("free", "files", "flags", "state"), [
    (1 << 40, 10, 0, "ok"), (1 << 30, 10, 0, "low"), (4096, 10, 0, "full"), (1 << 40, 0, 0, "no_files"), (1 << 40, 10, os.ST_RDONLY, "read_only")])
def test_defect_the_state_of_the_storage(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, free: int, files: int, flags: int, state: str) -> None:
    c, ctx = app_ctx
    real = os.statvfs
    monkeypatch.setattr(os, "statvfs", lambda p: SimpleNamespace(f_bavail=free // 512, f_frsize=512, f_favail=files, f_files=100, f_flag=flags) if "data" in str(p) else real(p))
    r = c.get("/readyz")
    assert r.json()["storage"] == state and r.status_code == (200 if state in ("ok", "low") else 503)


def test_a_file_system_that_does_not_count_files_is_not_full(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from airag.ops import storage

    monkeypatch.setattr(os, "statvfs", lambda p: SimpleNamespace(f_bavail=1 << 40, f_frsize=512, f_favail=0, f_files=0, f_flag=0))
    assert storage.state(tmp_path) == "ok", "btrfs, for example"


def test_exhaustion_and_damage_are_told_apart(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from airag.ops import storage
    from airag.ops.upgrade import UpgradeError

    def caused(exc: BaseException) -> UpgradeError:
        out = UpgradeError("the database cannot be opened")
        out.__cause__ = exc
        return out

    bad = sqlite3.DatabaseError("file is not a database")
    bad.sqlite_errorcode = 26  # type: ignore[attr-defined]
    io, full, quota = sql_error("io"), sql_error("full"), OSError(errno.EDQUOT, "Disk quota exceeded")
    monkeypatch.setattr(storage, "room", lambda p: (1 << 40, 1000, False))
    assert storage.exhausted(tmp_path, caused(io)) == "", "an error of the device while there is room is an error of the device"
    assert storage.exhausted(tmp_path, caused(bad)) == "" and storage.exhausted(tmp_path, ValueError("x")) == ""
    assert "quota" in storage.exhausted(tmp_path, quota) and "quota" in storage.exhausted(tmp_path, caused(full))
    monkeypatch.setattr(storage, "room", lambda p: (0, 1000, False))
    assert "full" in storage.exhausted(tmp_path, caused(io)) and storage.exhausted(tmp_path, ValueError("x")) == ""
    monkeypatch.setattr(storage, "room", lambda p: (1 << 40, 1000, True))
    assert storage.exhausted(tmp_path, OSError(errno.EROFS, "x")) == "", "this does not pass by itself: the server says it and ends"


def test_defect_the_overview_says_what_waits_for_the_storage(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.core.audit import audit

    c, ctx = app_ctx
    assert c.get("/api/admin/status").json()["storage"]["waiting"] == {"audit_entries": 0, "patches": 0}
    faults = Faults(ctx, monkeypatch)
    with faults.armed():
        audit(ctx.db, "u", "x")
    r = c.get("/api/admin/status").json()["storage"]
    assert r["waiting"] == {"audit_entries": 1, "patches": 0} and r["state"] in ("ok", "low")
