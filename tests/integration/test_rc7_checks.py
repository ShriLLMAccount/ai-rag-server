"""airag preflight and airag diagnostics."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from airag.core import resources
from airag.ops import checks, datadir
from airag.ops.backup import create_backup
from conftest import make_settings
from integration.test_rc7_data_safety import airag, fill


def found(settings: Any, **kw: Any) -> dict[str, tuple[str, str]]:
    return {c["name"]: (c["status"], c["message"]) for c in checks.preflight(settings, **kw)}


def test_a_new_and_a_filled_installation(tmp_path: Path) -> None:
    s = make_settings(tmp_path, data_dir=tmp_path / "data")
    assert found(s)["data directory"][0] == "ok" and not s.data_dir.exists(), "it only looks"
    fill(s.data_dir)
    now = found(s)
    assert now["database"][0] == "ok" and "up to date" in now["database"][1]
    assert now["backup"] == ("warn", "there is no backup yet")
    create_backup(s)
    assert found(s)["backup"][0] == "ok"
    assert found(s, now=time.time() + 30 * 86400)["backup"][0] == "warn"
    r = airag(s.data_dir, "preflight")
    assert r.returncode == 0, r.stdout


def test_what_would_not_work_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    monkeypatch.setattr(checks, "file_system", lambda p: "nfs4")
    assert found(s)["file system"][0] == "fail"
    monkeypatch.setattr(checks.shutil, "disk_usage", lambda p: SimpleNamespace(free=100 << 20, total=1 << 30, used=1))
    assert found(s)["free space"][0] == "fail"
    s.sandbox.backend = "broker"
    monkeypatch.delenv("AIRAG_SANDBOX_BROKER_TOKEN", raising=False)
    assert found(s)["sandbox"][0] == "fail"
    conn = sqlite3.connect(data / "airag.db")
    conn.execute("INSERT INTO schema_migrations(version, name, checksum, applied_at) VALUES (999, 'x', 'x', 1)")
    conn.commit()
    conn.close()
    assert found(s)["database"][0] == "fail" and "newer version" in found(s)["database"][1]
    r = airag(data, "preflight", "--json")
    assert r.returncode == 1 and any(c["status"] == "fail" for c in json.loads(r.stdout))


def test_a_small_machine_and_a_wrong_clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = make_settings(tmp_path)
    s.ensure_dirs()
    limits = resources.limits()
    monkeypatch.setattr(resources, "limits", lambda: {**limits, "memory_limit_bytes": 600 << 20, "cpu_limit": 0.5})
    assert found(s)["memory"][0] == "warn" and found(s)["vector cache"][0] == "warn" and "0.5" in found(s)["processors"][1]
    datadir.note_state(s.data_dir, last_start={"at": time.time() + 86400})
    assert found(s)["clock"][0] == "warn"


def test_defect_a_directory_of_another_user_is_named_before_anything_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Docker makes a missing directory as root. In 0.1.0rc6 the server started, and every new project ended in an error 500."""
    s = make_settings(tmp_path)
    s.ensure_dirs()
    assert datadir.not_writable(s.data_dir) == ""
    real = os.access
    monkeypatch.setattr(os, "access", lambda p, mode, **kw: Path(p).name != "workspaces" and real(p, mode, **kw))
    assert "workspaces belongs to user" in datadir.not_writable(s.data_dir) and "chown" in datadir.not_writable(s.data_dir)
    assert found(s)["data directory"][0] == "fail"


PRIVATE = ["alice", "harbor-project", "10.11.12.13", "fd00::1234", "box.tailnet.ts.net", "bob@example.invalid", "/srv/private", "sk-proj-" + "a" * 30,
           "models.example.invalid", "secretword"]


def test_diagnostics_hold_nothing_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "srv-private"
    fill(data)
    conn = sqlite3.connect(data / "airag.db")
    conn.execute("UPDATE projects SET name='harbor-project'")
    conn.execute("INSERT INTO providers(id, kind, display_name, locality, base_url, config_json, enabled, created_at, updated_at) VALUES"
                 " ('box', 'openai_compatible', 'secretword', 'local', 'http://10.11.12.13:8000/v1', '{\"api_key_ref\": \"env:AIRAG_KEY_BOX\"}', 1, 1, 1)")
    conn.commit()
    conn.close()
    log = tmp_path / "log"
    lines = [{"level": "INFO", "logger": "a", "msg": "alice signed in"},
             {"level": "WARNING", "logger": "b", "msg": "cannot reach http://10.11.12.13:8000/v1 or 10.11.12.13 or fd00::1234 or box.tailnet.ts.net"},
             {"level": "WARNING", "logger": "b", "msg": "cannot reach http://10.11.12.13:8000/v1 or 10.11.12.13 or fd00::1234 or box.tailnet.ts.net"},
             {"level": "ERROR", "logger": "c", "msg": "no file /srv/private/a b for bob@example.invalid, key " + "sk-proj-" + "a" * 30,
              "exc": "Traceback\nPermissionError: [Errno 13] Permission denied: '/srv/private/secretword'"}]
    log.write_text("not json with secretword\n" + "\n".join("app-1 | " + json.dumps(x) for x in lines))
    r = airag(data, "diagnostics", "--log", str(log), AIRAG_PUBLIC_BASE_URL="https://models.example.invalid")
    assert r.returncode == 0, r.stderr
    for word in [*PRIVATE, str(tmp_path)]:
        assert word not in r.stdout, word
    out = json.loads(r.stdout)
    assert out["log"]["lines_by_level"] == {"other": 1, "INFO": 1, "WARNING": 2, "ERROR": 1}
    assert [p["times"] for p in out["log"]["problems"]] == [2, 1] and "PermissionError" in out["log"]["problems"][1]["message"]
    assert out["database"]["integrity"] == "ok" and out["database"]["counts"]["users"] == 1 and out["changed_settings"]["public_base_url"] == "<set>"


def test_limits_of_a_container_are_read_from_its_control_group(monkeypatch: pytest.MonkeyPatch) -> None:
    files = {"/sys/fs/cgroup/memory.max": "2147483648\n", "/sys/fs/cgroup/cpu.max": "150000 100000\n",
             "/sys/fs/cgroup/memory.current": "300000000\n", "/sys/fs/cgroup/memory.stat": "anon 1\ninactive_file 100000000\n"}
    real = open

    def fake(name: Any, *a: Any, **k: Any) -> Any:
        import io

        if str(name).startswith("/sys/fs/cgroup"):
            if str(name) in files:
                return io.StringIO(files[str(name)])
            raise FileNotFoundError(name)
        return real(name, *a, **k)

    monkeypatch.setattr("builtins.open", fake)
    lim = resources.limits()
    assert (lim["memory_limit_bytes"], lim["cpu_limit"], lim["memory_used_bytes"]) == (2147483648, 1.5, 200000000)
    files["/sys/fs/cgroup/memory.max"], files["/sys/fs/cgroup/cpu.max"] = "max\n", "max 100000\n"
    lim = resources.limits()
    assert lim["memory_limit_bytes"] is None and lim["cpu_limit"] is None
