"""Fault-injection tests added by the RC2 audit (docs/audit/RELIABILITY_RESULTS.md).

Real SQLite files, real HTTP servers on loopback and real git where possible; no mocks for the behaviour under
test except the explicit fault being injected. Synthetic data only.
"""

from __future__ import annotations

import asyncio
import errno
import json
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app, create_worker_app
from airag.config import ConfigError, load_settings
from airag.core.context import build_context
from airag.db import Database
from airag.ops import backup
from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.openai_compatible import OpenAICompatibleProvider
from conftest import TEST_PASSWORD, login, make_settings, requires_git
from fixtures.servers import LiveServer


def _project(client: TestClient) -> str:
    return client.post("/api/projects", json={"name": "faults"}).json()["id"]


# ---------------------------------------------------------------------------
# AUD-024: a stream that ends without a finish marker is not a completed answer
# ---------------------------------------------------------------------------
def _delta(text: str, finish: str | None = None) -> str:
    return "data: " + json.dumps({"choices": [{"delta": {"content": text} if text else {}, "finish_reason": finish}]}) + "\n\n"


def _stream_provider(body: bytes) -> OpenAICompatibleProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    cfg = ProviderConfig(id="p", kind="openai_compatible", display_name="p", locality="local",
                         base_url="http://127.0.0.1:9/v1", config={"trust_env_proxy": False})
    return OpenAICompatibleProvider(cfg, transport=httpx.MockTransport(handler))


async def _events(p: OpenAICompatibleProvider) -> list[Any]:
    req = ChatRequest(messages=[{"role": "user", "content": "x"}], model="m", params=GenerationParams())
    return [e async for e in p.stream_chat(req, asyncio.Event())]


async def test_stream_cut_off_after_partial_output_raises_interrupted_error() -> None:
    p = _stream_provider((_delta("Hello ") + _delta("wor")).encode())
    with pytest.raises(ProviderError) as ei:
        await _events(p)
    assert ei.value.started_output is True and ei.value.retryable is False


async def test_empty_stream_is_a_retryable_error_not_an_empty_answer() -> None:
    for body in (b"", b"\n\n: keep-alive\n\n"):
        with pytest.raises(ProviderError) as ei:
            await _events(_stream_provider(body))
        assert ei.value.started_output is False and ei.value.retryable is True
        assert ei.value.code == ErrorCode.UNAVAILABLE


@pytest.mark.parametrize("body", [
    (_delta("Hi") + _delta("", "stop")).encode(),                     # finish_reason without [DONE]
    (_delta("Hi") + "data: [DONE]\n\n").encode(),                     # [DONE] without finish_reason
    (_delta("Hi") + _delta("", "length") + "data: [DONE]\n\n").encode(),
])
async def test_cleanly_finished_streams_still_complete(body: bytes) -> None:
    events = await _events(_stream_provider(body))
    assert [e.type for e in events][-1] == "done"
    assert "".join(e.text for e in events if e.type == "delta") == "Hi"


def test_chat_marks_a_truncated_answer_interrupted_and_keeps_the_text(app_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    from airag.providers.registry import ProviderRegistry

    real_build = ProviderRegistry._build
    monkeypatch.setattr(ProviderRegistry, "_build", lambda self, cfg: _stream_provider(
        (_delta("Hello ") + _delta("wor")).encode()) if cfg.id == "cut" else real_build(self, cfg))
    ctx.providers.upsert(ProviderConfig(id="cut", kind="simulated", display_name="cut", locality="local",
                                        approved_classifications=["public", "private"],
                                        config={"models": [{"id": "m"}], "max_retries": 0}))
    cid = client.post("/api/conversations", json={"provider_id": "cut", "model": "m"}).json()["id"]
    body = client.post(f"/api/conversations/{cid}/messages",
                       json={"content": "go", "stream": False, "use_retrieval": False}).json()
    assert body["status"] == "interrupted", body
    assert body["content"] == "Hello wor"


# ---------------------------------------------------------------------------
# Database: lock contention and interrupted migrations
# ---------------------------------------------------------------------------
def _db(tmp_path: Path, timeout_s: float) -> Database:
    db = Database(tmp_path / "t.db", timeout_s=timeout_s)
    db.execute("CREATE TABLE IF NOT EXISTS t(id INTEGER PRIMARY KEY, who TEXT)")
    return db


def test_writer_waits_for_a_busy_database_and_then_succeeds(tmp_path: Path) -> None:
    db = _db(tmp_path, 5.0)
    holding, release = threading.Event(), threading.Event()

    def holder() -> None:
        with db.tx() as c:
            c.execute("INSERT INTO t(who) VALUES ('holder')")
            holding.set()
            release.wait(5)

    th = threading.Thread(target=holder)
    th.start()
    holding.wait(5)
    threading.Timer(0.3, release.set).start()
    t0 = time.monotonic()
    db.execute("INSERT INTO t(who) VALUES ('waiter')")
    waited = time.monotonic() - t0
    th.join()
    assert 0.2 < waited < 3.0
    assert sorted(r["who"] for r in db.query("SELECT who FROM t")) == ["holder", "waiter"]
    db.close()


def test_busy_timeout_is_bounded_and_leaves_the_data_intact(tmp_path: Path) -> None:
    db = _db(tmp_path, 0.4)
    holding, release = threading.Event(), threading.Event()

    def holder() -> None:
        with db.tx() as c:
            c.execute("INSERT INTO t(who) VALUES ('holder')")
            holding.set()
            release.wait(5)

    th = threading.Thread(target=holder)
    th.start()
    holding.wait(5)
    t0 = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        db.execute("INSERT INTO t(who) VALUES ('loser')")
    assert time.monotonic() - t0 < 3.0, "the busy timeout did not bound the wait"
    release.set()
    th.join()
    assert [r["who"] for r in db.query("SELECT who FROM t")] == ["holder"]
    assert db.integrity_check() == "ok"
    db.close()


def test_many_concurrent_writers_lose_no_rows(tmp_path: Path) -> None:
    db = _db(tmp_path, 10.0)
    errors: list[BaseException] = []

    def work(n: int) -> None:
        try:
            for i in range(50):
                db.execute("INSERT INTO t(who) VALUES (?)", (f"{n}-{i}",))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors, errors[:1]
    assert db.scalar("SELECT COUNT(*) FROM t") == 400
    db.close()


def test_interrupted_migration_leaves_no_partial_schema_and_can_be_retried(tmp_path: Path,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.db import migrate as mig

    good = "CREATE TABLE a(x INTEGER);\nINSERT INTO a VALUES (1);\n"
    bad = "CREATE TABLE half_done(x INTEGER);\nINSERT INTO does_not_exist VALUES (1);\n"
    fixed = "CREATE TABLE half_done(x INTEGER);\nINSERT INTO half_done VALUES (1);\n"
    db = Database(tmp_path / "m.db")
    monkeypatch.setattr(mig, "available_migrations", lambda: [(1, "0001_a.sql", good), (2, "0002_b.sql", bad)])
    with pytest.raises(sqlite3.OperationalError):
        mig.migrate(db)
    tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "a" in tables and "half_done" not in tables, tables
    assert [r["version"] for r in db.query("SELECT version FROM schema_migrations")] == [1]
    monkeypatch.setattr(mig, "available_migrations", lambda: [(1, "0001_a.sql", good), (2, "0002_b.sql", fixed)])
    assert mig.migrate(db) == ["0002_b.sql"]
    assert db.scalar("SELECT COUNT(*) FROM half_done") == 1
    db.close()


def test_restart_during_indexing_is_marked_interrupted_and_indexing_can_resume(app_ctx) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.md", "content": "alpha beta gamma"})
    ctx.db.execute("INSERT INTO index_state(project_id, status, progress_json) VALUES (?, 'indexing', '{}')", (pid,))
    assert ctx.retrieval.mark_interrupted() == 1
    assert ctx.retrieval.state(pid)["status"] == "interrupted"
    r = client.post(f"/api/projects/{pid}/index")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert ctx.retrieval.state(pid)["status"] == "idle"


# ---------------------------------------------------------------------------
# Backup/restore failure atomicity
# ---------------------------------------------------------------------------
def test_failed_restore_leaves_the_existing_data_untouched(app_ctx, tmp_path: Path) -> None:
    import hashlib
    import io
    import tarfile

    client, ctx = app_ctx
    _project(client)
    good = backup.create_backup(ctx.settings, tmp_path / "good.tar.gz")
    broken = tmp_path / "broken.tar.gz"
    junk = b"this is not a sqlite database" * 100
    with tarfile.open(good, "r:gz") as src, tarfile.open(broken, "w:gz") as dst:
        manifest = json.loads(src.extractfile("manifest.json").read())  # type: ignore[union-attr]
        for m in src.getmembers():
            if m.name == "data/airag.db":
                continue
            if m.name != "manifest.json":
                dst.addfile(m, src.extractfile(m))
        for f in manifest["files"]:
            if f["path"] == "data/airag.db":
                f["size"], f["sha256"] = len(junk), hashlib.sha256(junk).hexdigest()
        ti = tarfile.TarInfo("data/airag.db")
        ti.size = len(junk)
        dst.addfile(ti, io.BytesIO(junk))
        mb = json.dumps(manifest).encode()
        mi = tarfile.TarInfo("manifest.json")
        mi.size = len(mb)
        dst.addfile(mi, io.BytesIO(mb))
    target = tmp_path / "live"
    target.mkdir()
    (target / "airag.db").write_bytes(b"precious existing database")
    (target / "uploads").mkdir()
    (target / "uploads" / "f.bin").write_bytes(b"precious upload")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(broken, target, force=True)
    assert (target / "airag.db").read_bytes() == b"precious existing database"
    assert (target / "uploads" / "f.bin").read_bytes() == b"precious upload"
    assert not [p for p in target.iterdir() if p.name.startswith(("pre-restore-", ".restore-"))]


# ---------------------------------------------------------------------------
# Disk full and invalid configuration
# ---------------------------------------------------------------------------
def test_disk_full_is_a_clean_507_for_workspace_writes_and_uploads(app_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    from airag.workspace import safefs

    def full(*a: Any, **k: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(safefs, "write_file", full)
    r = client.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "x"})
    assert r.status_code == 507 and "space" in r.json()["detail"].lower(), r.text
    r = client.post(f"/api/projects/{pid}/files/upload", files={"file": ("b.txt", b"data")})
    assert r.status_code == 507, r.text


def test_disk_full_during_a_document_upload_leaves_no_partial_file(app_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    import os as _os

    real_fdopen = _os.fdopen

    class _Full:
        def __init__(self, f: Any) -> None:
            self.f = f

        def __enter__(self) -> _Full:
            return self

        def __exit__(self, *a: Any) -> None:
            self.f.close()

        def write(self, b: bytes) -> int:
            raise OSError(errno.ENOSPC, "No space left on device")

    from airag.core import files as files_mod

    monkeypatch.setattr(files_mod.os, "fdopen", lambda fd, mode="r", *a, **k: _Full(real_fdopen(fd, mode)))
    r = client.post("/api/files", files={"file": ("doc.txt", b"hello")}, data={"project_id": pid, "kind": "document"})
    assert r.status_code == 507, r.text
    assert not list(ctx.settings.uploads_dir.iterdir()), "a partial upload file was left behind"
    assert client.get("/api/files", params={"project_id": pid}).json() == []


def test_invalid_configuration_is_rejected_with_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="port"):
        load_settings(env={"AIRAG_DATA_DIR": str(tmp_path), "AIRAG_PORT": "99999"})
    with pytest.raises(ConfigError, match="sandbox.backend"):
        load_settings(env={"AIRAG_DATA_DIR": str(tmp_path), "AIRAG_SANDBOX__BACKEND": "podman"})
    cfg = tmp_path / "bad.toml"
    cfg.write_text("no_such_setting = 1\n")
    with pytest.raises(ConfigError, match="unknown configuration key"):
        load_settings(env={"AIRAG_DATA_DIR": str(tmp_path)}, config_file=str(cfg))


# ---------------------------------------------------------------------------
# Git: an interrupted clone must not strand the workspace
# ---------------------------------------------------------------------------
@requires_git
def test_failed_clone_leaves_an_empty_workspace_that_can_be_retried(app_ctx, tmp_path: Path) -> None:
    client, ctx = app_ctx
    ctx.settings.git_allow_local_remotes = True
    pid = _project(client)
    r = client.post(f"/api/projects/{pid}/git/clone", json={"url": str(tmp_path / "does-not-exist.git")})
    assert r.status_code >= 400
    assert not list(Path(ctx.workspace.root(pid)).iterdir()), "a failed clone left files behind"
    bare = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    seed.mkdir()
    env = {"PATH": __import__("os").environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "seed"]):
        subprocess.run(["git", *args], cwd=seed, env=env, check=True, capture_output=True)
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(bare)], env=env, check=True, capture_output=True)
    ok = client.post(f"/api/projects/{pid}/git/clone", json={"url": str(bare)})
    assert ok.status_code == 200, ok.text


# ---------------------------------------------------------------------------
# Worker API over real HTTP: malformed messages and competing workers
# ---------------------------------------------------------------------------
@pytest.fixture
def worker_http(tmp_path: Path):
    settings = make_settings(tmp_path)
    ctx = build_context(settings)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool",
                                        approved_classifications=["public", "private"]))
    with LiveServer(create_worker_app(ctx)) as srv:
        yield ctx, srv.url
    ctx.db.close()


def _register(ctx: Any, url: str, name: str = "w") -> dict[str, str]:
    token, _ = ctx.broker.create_enrollment("pool", max_uses=5)
    r = httpx.post(f"{url}/worker-api/v1/register", headers={"Authorization": f"Bearer {token}"},
                   json={"name": name, "models": [{"id": "*"}]}, timeout=10)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_malformed_worker_messages_get_4xx_never_500(worker_http) -> None:
    ctx, url = worker_http
    h = _register(ctx, url)
    cases: list[tuple[str, dict[str, Any], int]] = [
        ("/worker-api/v1/jobs/j_x/events", {"content": b"{not json", "headers": {**h, "Content-Type": "application/json"}}, 422),
        ("/worker-api/v1/jobs/j_x/events", {"json": {"lease_id": "abcdefgh", "seq": -1, "chunks": []}}, 422),
        ("/worker-api/v1/jobs/j_x/events", {"json": {"lease_id": "abcdefgh", "seq": 0, "chunks": [1, 2]}}, 422),
        ("/worker-api/v1/jobs/j_x/events", {"json": {"lease_id": "abcdefgh", "seq": 0, "chunks": ["a"] * 2001}}, 422),
        ("/worker-api/v1/jobs/j_x/events", {"json": {"lease_id": "abcdefgh", "seq": 0, "chunks": [], "usage": "x"}}, 422),
        ("/worker-api/v1/jobs/j_x/events", {"json": {"lease_id": "abcdefgh", "seq": 0, "chunks": ["ok"]}}, 409),  # unknown job
        ("/worker-api/v1/jobs/j_x/complete", {"json": {"lease_id": "abcdefgh", "seq": 0}}, 409),
        ("/worker-api/v1/jobs/j_x/fail", {"json": {"lease_id": "short"}}, 422),
        ("/worker-api/v1/jobs/claim", {"json": {"wait_s": 9999}}, 422),
        ("/worker-api/v1/jobs/claim", {"json": {"wait_s": "soon"}}, 422),
    ]
    for path, kw, expected in cases:
        headers = kw.pop("headers", h)
        r = httpx.post(url + path, headers=headers, timeout=10, **kw)
        assert r.status_code == expected, (path, kw, r.status_code, r.text[:200])
    big = httpx.post(f"{url}/worker-api/v1/jobs/j_x/events", headers=h, timeout=20,
                     json={"lease_id": "abcdefgh", "seq": 0, "chunks": ["x" * 1_000_000] * 5})
    assert big.status_code == 413, big.status_code
    assert httpx.get(f"{url}/worker-api/v1/health", timeout=5).status_code == 200  # server still healthy


def test_two_workers_competing_for_one_job_only_one_gets_it(worker_http) -> None:
    ctx, url = worker_http
    h1, h2 = _register(ctx, url, "w1"), _register(ctx, url, "w2")
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(ctx.broker.submit("pool", {"messages": [], "params": {}}, classification="public",
                                                  model="m", message_id=None, deadline_s=60))
    finally:
        loop.close()
    results: list[httpx.Response] = []

    def poll(h: dict[str, str]) -> None:
        results.append(httpx.post(f"{url}/worker-api/v1/jobs/claim", headers=h, json={"wait_s": 1}, timeout=15))

    threads = [threading.Thread(target=poll, args=(h,)) for h in (h1, h2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(r.status_code for r in results) == [200, 204], [r.status_code for r in results]


def test_worker_credentials_survive_a_server_restart_but_in_flight_jobs_fail_visibly(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    ctx = build_context(settings)
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool",
                                        approved_classifications=["public"]))
    with LiveServer(create_worker_app(ctx)) as srv:
        h = _register(ctx, srv.url)
        loop = asyncio.new_event_loop()
        try:
            jid = loop.run_until_complete(ctx.broker.submit("pool", {"messages": [], "params": {}}, classification="public",
                                                            model="m", message_id=None, deadline_s=60))
        finally:
            loop.close()
        job = httpx.post(f"{srv.url}/worker-api/v1/jobs/claim", headers=h, json={"wait_s": 1}, timeout=10).json()["job"]
        assert job["id"] == jid
    ctx.db.close()
    # "Restart": a fresh process on the same database.
    ctx2 = build_context(settings)
    ctx2.broker.recover_on_startup()
    with LiveServer(create_worker_app(ctx2)) as srv2:
        assert httpx.post(f"{srv2.url}/worker-api/v1/heartbeat", headers=h, timeout=10).status_code == 200
        r = httpx.post(f"{srv2.url}/worker-api/v1/jobs/{jid}/events", headers=h, timeout=10,
                       json={"lease_id": job["lease_id"], "seq": 0, "chunks": ["late"]})
        assert r.status_code == 200 and r.json().get("cancel") is True, r.text  # told to stop, not an error
    assert ctx2.db.one("SELECT status, error FROM inference_jobs WHERE id = ?", (jid,))["status"] == "failed"
    ctx2.db.close()


def test_ui_app_still_serves_login_after_all_of_the_above(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c:
        assert login(c)["user"]["username"] == "alice"
    ctx.db.close()


# ---------------------------------------------------------------------------
# Real process: SIGKILL during a streaming answer, then restart on the same data directory
# ---------------------------------------------------------------------------
def _start_server(data: Path) -> tuple[subprocess.Popen, str]:
    import os
    import socket
    import sys

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        wport = s.getsockname()[1]
    root = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
    env.update({"AIRAG_DATA_DIR": str(data), "AIRAG_PORT": str(port), "AIRAG_WORKER_PORT": str(wport),
                "AIRAG_LOG_LEVEL": "WARNING", "AIRAG_STATIC_DIR": str(root / "frontend" / "static"),
                "PYTHONPATH": f"{root / 'backend'}{os.pathsep}{os.environ['PYTHONPATH']}"})
    cli = [sys.executable, "-c", "from airag.cli import main; import sys; sys.exit(main())"]
    p = subprocess.Popen([*cli, "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            if httpx.get(base + "/healthz", timeout=1).status_code == 200:
                return p, base
        except httpx.HTTPError:
            time.sleep(0.05)
    p.kill()
    raise AssertionError("server did not become healthy")


def test_sigkill_during_streaming_then_restart_recovers_the_conversation(tmp_path: Path) -> None:
    import os
    import signal
    import sys

    data = tmp_path / "data"
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "AIRAG_DATA_DIR": str(data), "PYTHONPATH": f"{root / 'backend'}{os.pathsep}{os.environ['PYTHONPATH']}"}
    cli = [sys.executable, "-c", "from airag.cli import main; import sys; sys.exit(main())"]
    subprocess.run([*cli, "user", "create", "--admin", "alice", "--password-stdin"], input=TEST_PASSWORD + "\n",
                   text=True, env=env, check=True, capture_output=True)
    p, base = _start_server(data)
    try:
        with httpx.Client(base_url=base, timeout=30) as c:
            d = c.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD}).json()
            c.headers["X-CSRF-Token"] = d["csrf_token"]
            slow = {"id": "slow", "kind": "simulated", "display_name": "slow", "locality": "local",
                    "approved_classifications": ["public", "private"],
                    "config": {"mode": "lorem", "token_delay_ms": 150, "models": [{"id": "m"}]}}
            assert c.put("/api/providers/slow", json=slow).status_code == 200
            cid = c.post("/api/conversations", json={"provider_id": "slow", "model": "m"}).json()["id"]
            with c.stream("POST", f"/api/conversations/{cid}/messages",
                          json={"content": "write something long", "use_retrieval": False,
                                "params": {"max_tokens": 400}}) as r:
                seen = 0
                for line in r.iter_lines():
                    if line.startswith("data:") and '"delta"' in line:
                        seen += 1
                    if seen >= 3:
                        break
                os.kill(p.pid, signal.SIGKILL)  # no graceful shutdown, no WAL checkpoint
        p.wait(timeout=10)
    finally:
        if p.poll() is None:
            p.kill()
    con = sqlite3.connect(data / "airag.db")
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()
    p2, base2 = _start_server(data)
    try:
        with httpx.Client(base_url=base2, timeout=30) as c:
            d = c.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD}).json()
            c.headers["X-CSRF-Token"] = d["csrf_token"]
            conv = c.get(f"/api/conversations/{cid}").json()
            roles = [(m["role"], m["status"]) for m in conv["messages"]]
            assert ("user", "complete") in roles, roles
            assert ("assistant", "interrupted") in roles, roles
            a = next(m for m in conv["messages"] if m["role"] == "assistant")
            assert "restart" in (a["error"] or "")
            # The conversation is usable again.
            ok = c.post(f"/api/conversations/{cid}/messages", json={"content": "hi again", "stream": False,
                                                                     "use_retrieval": False, "provider_id": "simulated"})
            assert ok.status_code == 200 and ok.json()["status"] == "complete", ok.text
    finally:
        p2.terminate()
        p2.wait(timeout=15)
