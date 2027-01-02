"""Regression tests for the RC2 audit reliability / data-integrity findings (docs/audit/FINDINGS.md).

Each test states the desired behaviour; each failed on the unmodified baseline (821916d) before its fix.
Synthetic data and loopback/in-process fixtures only.
"""

from __future__ import annotations

import io
import json
import secrets
import stat
import tarfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.config import validate_settings
from airag.core.context import build_context
from airag.ops import backup
from airag.providers.base import (
    ChatRequest,
    GenerationParams,
    HealthStatus,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
)
from airag.providers.openai_compatible import OpenAICompatibleProvider
from airag.workspace.patches import extract_edits
from conftest import TEST_PASSWORD, login, make_settings


def _project(client: TestClient, classification: str = "private") -> str:
    return client.post("/api/projects", json={"name": "rel", "classification": classification}).json()["id"]


def _put(client: TestClient, pid: str, path: str, content: str) -> None:
    r = client.put(f"/api/projects/{pid}/files/content", json={"path": path, "content": content})
    assert r.status_code == 200, r.text


# ---------------------------------------------------------------------------
# AUD-013: hostile model output must not stall the process (quadratic regex)
# ---------------------------------------------------------------------------
def test_extract_edits_is_linear_on_unterminated_blocks() -> None:
    hostile = "<<<FILE a\n" * 12000  # 120 KB of repeated unterminated block openers
    t0 = time.perf_counter()
    edits, diffs = extract_edits(hostile)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0, f"extract_edits needed {elapsed:.1f}s for 120 KB of model output"
    assert edits == {} and diffs == []


def test_extract_edits_delete_markers_are_linear() -> None:
    # The old <<<DELETE regex measured 10.4 s for 96 KB on the baseline (quadratic on one long line).
    for hostile in ("<<<DELETE a " * 16000, "<<<DELETE a>>" * 16000, "<<<FILE  " * 16000, "<<<FILE a >" * 16000):
        t0 = time.perf_counter()
        extract_edits(hostile)
        assert time.perf_counter() - t0 < 1.0


@pytest.mark.parametrize("text,expected", [
    ("<<<FILE a.txt\nx\nFILE>>>", {"a.txt": "x\n"}),
    ("<<<FILE   spaced.txt  \nbody\nFILE>>>", {"spaced.txt": "body\n"}),
    ("<<<FILE a.txt\n\nFILE>>>", {"a.txt": "\n"}),                      # empty file: blank body line
    ("<<<FILE bad>name\nx\nFILE>>>", {}),                               # '>' in the header: not a block
    ("<<<FILE bad>name\n<<<FILE good.txt\ny\nFILE>>>", {"good.txt": "y\n"}),
    ("<<<DELETE gone.txt>>>", {"gone.txt": None}),
    ("<<<DELETE  spaced.txt  >>>", {"spaced.txt": None}),
    ("<<<DELETE no-close\n<<<DELETE ok.txt>>>", {"ok.txt": None}),
    ("<<<FILE a.txt\nx\nFILE>>><<<DELETE a.txt>>>", {"a.txt": None}),   # a later delete wins
    ("no markers at all", {}),
])
def test_extract_edits_matches_the_documented_format(text: str, expected: dict) -> None:
    assert extract_edits(text)[0] == expected


def test_extract_edits_keeps_working_for_well_formed_output() -> None:
    text = ("Intro\n<<<FILE src/a.py\nprint('a')\nFILE>>>\nmiddle\n<<<DELETE old.txt>>>\n"
            "<<<FILE b.md\nline1\nline2\nFILE>>>\n<<<FILE broken.txt\nnever closed")
    edits, _ = extract_edits(text)
    assert edits == {"src/a.py": "print('a')\n", "old.txt": None, "b.md": "line1\nline2\n"}


# ---------------------------------------------------------------------------
# AUD-014: provider responses are bounded (line length, error bodies, discovery bodies, total output)
# ---------------------------------------------------------------------------
class _Endless(httpx.AsyncByteStream):
    def __init__(self, prefix: bytes, chunk: bytes, count: int) -> None:
        self.prefix, self.chunk, self.count = prefix, chunk, count
        self.produced = 0

    async def __aiter__(self):  # type: ignore[override]
        if self.prefix:
            self.produced += len(self.prefix)
            yield self.prefix
        for _ in range(self.count):
            self.produced += len(self.chunk)
            yield self.chunk

    async def aclose(self) -> None:
        return None


def _provider(stream: _Endless, status: int = 200, ctype: str = "text/event-stream") -> OpenAICompatibleProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers={"content-type": ctype}, stream=stream)

    cfg = ProviderConfig(id="p", kind="openai_compatible", display_name="p", locality="local",
                         base_url="http://127.0.0.1:9/v1", config={"trust_env_proxy": False})
    return OpenAICompatibleProvider(cfg, transport=httpx.MockTransport(handler))


async def _drain(p: OpenAICompatibleProvider) -> None:
    import asyncio

    req = ChatRequest(messages=[{"role": "user", "content": "x"}], model="m", params=GenerationParams())
    async for _ in p.stream_chat(req, asyncio.Event()):
        pass


async def test_streaming_line_without_newline_is_bounded() -> None:
    stream = _Endless(b"data: ", b"x" * 65536, 1024)  # would be 64 MiB on one line
    p = _provider(stream)
    with pytest.raises(ProviderError):
        await _drain(p)
    assert stream.produced < 16 * 1024 * 1024, f"read {stream.produced} bytes of one SSE line"


async def test_error_body_is_bounded() -> None:
    stream = _Endless(b"", b"e" * 65536, 1024)
    p = _provider(stream, status=500, ctype="text/plain")
    with pytest.raises(ProviderError):
        await _drain(p)
    assert stream.produced < 2 * 1024 * 1024, f"read {stream.produced} bytes of an error body"


async def test_discovery_body_is_bounded() -> None:
    stream = _Endless(b'{"data": [', b" " * 65536, 1024)
    p = _provider(stream, ctype="application/json")
    health = await p.health()
    assert not health.ok
    assert stream.produced < 32 * 1024 * 1024


class _RunawayProvider(Provider):
    kind = "simulated"

    async def health(self) -> HealthStatus:
        return HealthStatus(ok=True)

    async def stream_chat(self, req: ChatRequest, cancel: Any):  # type: ignore[override]
        for _ in range(400):
            yield StreamEvent(type="delta", text="y" * 1000)
        yield StreamEvent(type="done", finish_reason="stop")


def test_chat_output_is_capped(app_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    from airag.providers.registry import ProviderRegistry

    real_build = ProviderRegistry._build
    monkeypatch.setattr(ProviderRegistry, "_build",
                        lambda self, cfg: _RunawayProvider(cfg) if cfg.id == "runaway" else real_build(self, cfg))
    ctx.providers.upsert(ProviderConfig(id="runaway", kind="simulated", display_name="r", locality="local",
                                        approved_classifications=["public", "private"],
                                        config={"models": [{"id": "m"}], "max_retries": 0}))
    ctx.chat.max_output_chars = 50_000  # attribute introduced by the fix; ignored by the baseline
    cid = client.post("/api/conversations", json={"provider_id": "runaway", "model": "m"}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": "go", "stream": False,
                                                                "use_retrieval": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["content"]) <= 60_000, f"stored {len(body['content'])} chars from a runaway provider"
    assert body["status"] == "interrupted"
    assert "output limit" in (body["error"] or "")


# ---------------------------------------------------------------------------
# AUD-015: regenerate must never lose the user's message when it cannot proceed
# ---------------------------------------------------------------------------
def test_regenerate_failure_keeps_the_user_message(client: TestClient) -> None:
    pid = _project(client)
    cid = client.post("/api/conversations", json={"project_id": pid, "provider_id": "simulated"}).json()["id"]
    f = client.post("/api/files", files={"file": ("note.txt", b"attachment text")},
                    data={"project_id": pid, "conversation_id": cid, "kind": "attachment"})
    assert f.status_code == 200, f.text
    fid = f.json()["id"]
    sent = client.post(f"/api/conversations/{cid}/messages",
                       json={"content": "please keep this question", "attachment_ids": [fid], "stream": False,
                             "use_retrieval": False})
    assert sent.status_code == 200, sent.text
    assert client.delete(f"/api/files/{fid}").status_code == 200  # the attachment disappears afterwards
    r = client.post(f"/api/conversations/{cid}/regenerate", json={"stream": False, "use_retrieval": False})
    assert r.status_code >= 400  # cannot regenerate with a missing attachment ...
    msgs = client.get(f"/api/conversations/{cid}").json()["messages"]
    assert any(m["role"] == "user" and m["content"] == "please keep this question" for m in msgs), \
        "the user's message was deleted by a failed regenerate"
    assert any(m["role"] == "assistant" for m in msgs), "the previous answer was deleted by a failed regenerate"


# ---------------------------------------------------------------------------
# AUD-016/012: backup consistency, exec bits, restore allow-list
# ---------------------------------------------------------------------------
def test_backup_is_consistent_when_a_workspace_file_changes_while_it_is_written(app_ctx, tmp_path: Path,
                                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    _put(client, pid, "live.txt", "a" * 4096)
    root = ctx.settings.workspaces_dir / pid
    real_add = tarfile.TarFile.addfile

    def racing_add(self: tarfile.TarFile, tarinfo: tarfile.TarInfo, fileobj: Any = None) -> None:
        if tarinfo.name.endswith("/live.txt"):
            (root / "live.txt").write_text("b" * 4096)  # same size, different bytes: an edit mid-backup
        real_add(self, tarinfo, fileobj)

    monkeypatch.setattr(tarfile.TarFile, "addfile", racing_add)
    out = backup.create_backup(ctx.settings, tmp_path / "b.tar.gz")
    monkeypatch.undo()
    info = backup.verify_backup(out)  # an archive that was produced must verify
    assert info["ok"] is True


def _shrinking(root: Path, monkeypatch: pytest.MonkeyPatch, *, times: int) -> None:
    real_add = tarfile.TarFile.addfile
    left = {"n": times}

    def shrinking_add(self: tarfile.TarFile, tarinfo: tarfile.TarInfo, fileobj: Any = None) -> None:
        if tarinfo.name.endswith("/live.txt") and tarinfo.size > 1 and left["n"] > 0:
            left["n"] -= 1
            (root / "live.txt").write_text("x" * (tarinfo.size // 2))  # shorter than the size already announced
        real_add(self, tarinfo, fileobj)

    monkeypatch.setattr(tarfile.TarFile, "addfile", shrinking_add)


def test_backup_fails_cleanly_when_a_file_keeps_shrinking(app_ctx, tmp_path: Path,
                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    _put(client, pid, "live.txt", "a" * 4096)
    _shrinking(ctx.settings.workspaces_dir / pid, monkeypatch, times=99)
    out = tmp_path / "b.tar.gz"
    with pytest.raises(backup.BackupError, match="changed while"):
        backup.create_backup(ctx.settings, out)
    assert not out.exists() and not list(tmp_path.glob("*.partial")), "a failed backup left files behind"


def test_backup_recovers_when_a_file_shrinks_once(app_ctx, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    _put(client, pid, "live.txt", "a" * 4096)
    _shrinking(ctx.settings.workspaces_dir / pid, monkeypatch, times=1)
    out = backup.create_backup(ctx.settings, tmp_path / "b.tar.gz")
    monkeypatch.undo()
    assert backup.verify_backup(out)["ok"] is True


def test_restore_preserves_executable_bit(app_ctx, tmp_path: Path) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    _put(client, pid, "run.sh", "#!/bin/sh\necho hi\n")
    (ctx.settings.workspaces_dir / pid / "run.sh").chmod(0o755)
    out = backup.create_backup(ctx.settings, tmp_path / "b.tar.gz")
    target = tmp_path / "restored"
    backup.restore_backup(out, target)
    mode = (target / "workspaces" / pid / "run.sh").stat().st_mode
    assert mode & stat.S_IXUSR, "restored script lost its executable bit"
    assert not mode & (stat.S_IRWXG | stat.S_IRWXO), "restored files must stay private to the owner"


def test_restore_rejects_members_outside_the_known_layout(app_ctx, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _project(client)
    good = backup.create_backup(ctx.settings, tmp_path / "good.tar.gz")
    forged = tmp_path / "forged.tar.gz"
    payload = b"not a real wal"
    with tarfile.open(good, "r:gz") as src, tarfile.open(forged, "w:gz") as dst:
        manifest = json.loads(src.extractfile("manifest.json").read())  # type: ignore[union-attr]
        for m in src.getmembers():
            if m.name != "manifest.json":
                dst.addfile(m, src.extractfile(m))
        import hashlib

        manifest["files"].append({"path": "data/airag.db-wal", "size": len(payload),
                                  "sha256": hashlib.sha256(payload).hexdigest()})
        mb = json.dumps(manifest).encode()
        ti = tarfile.TarInfo("manifest.json")
        ti.size = len(mb)
        dst.addfile(ti, io.BytesIO(mb))
        wi = tarfile.TarInfo("data/airag.db-wal")
        wi.size = len(payload)
        dst.addfile(wi, io.BytesIO(payload))
    with pytest.raises(backup.BackupError):
        backup.restore_backup(forged, tmp_path / "target")


# ---------------------------------------------------------------------------
# AUD-017: patch apply must not overwrite an edit that slips in after the staleness check
# ---------------------------------------------------------------------------
def test_patch_apply_detects_edit_between_staleness_check_and_backup(app_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    _put(client, pid, "a.txt", "old\n")
    patch = client.post(f"/api/projects/{pid}/patches", json={"title": "t", "edits": {"a.txt": "new\n"}}).json()
    root = ctx.settings.workspaces_dir / pid
    real = ctx.workspace.current_hash
    armed = {"on": True}

    def hook(project_id: str, path: str) -> str | None:
        h = real(project_id, path)
        if armed["on"]:
            armed["on"] = False
            (root / "a.txt").write_text("a concurrent edit that must survive\n")
        return h

    monkeypatch.setattr(ctx.workspace, "current_hash", hook)
    r = client.post(f"/api/projects/{pid}/patches/{patch['id']}/decision", json={"approve": True})
    assert r.status_code == 409, r.text
    assert (root / "a.txt").read_text() == "a concurrent edit that must survive\n"


def test_patch_rollback_failure_is_reported_honestly(app_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    _put(client, pid, "one.txt", "1\n")
    _put(client, pid, "two.txt", "2\n")
    patch = client.post(f"/api/projects/{pid}/patches",
                        json={"title": "t", "edits": {"one.txt": "11\n", "two.txt": "22\n"}}).json()
    from airag.workspace import patches as patches_mod

    real_write = patches_mod.safefs.write_file
    calls = {"n": 0}

    def flaky(root: str, rel: str, data: bytes, **kw: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            return real_write(root, rel, data, **kw)
        raise OSError("disk went away")  # the second write fails, and so does restoring the first file

    real_put = patches_mod.safefs.put

    def flaky_put(root: str, rel: str, src: Any, **kw: Any) -> None:  # since RC10D.2C a patch moves files that lie ready
        calls["n"] += 1
        if calls["n"] == 1:
            return real_put(root, rel, src, **kw)
        raise OSError("disk went away")

    monkeypatch.setattr(patches_mod.safefs, "write_file", flaky)
    monkeypatch.setattr(patches_mod.safefs, "put", flaky_put)
    r = client.post(f"/api/projects/{pid}/patches/{patch['id']}/decision", json={"approve": True})
    assert r.status_code >= 400
    monkeypatch.undo()
    err = client.get(f"/api/projects/{pid}/patches/{patch['id']}").json()["error"] or ""
    assert "could not be restored" in err or "rollback incomplete" in err.lower(), err


# ---------------------------------------------------------------------------
# AUD-018 / AUD-019 / AUD-011: orchestration accounting, malformed usage, redaction of review input
# ---------------------------------------------------------------------------
def _sim(ctx: Any, pid: str, **cfg: Any) -> None:
    ctx.providers.upsert(ProviderConfig(id=pid, kind="simulated", display_name=pid, locality="local",
                                        approved_classifications=["public", "private"],
                                        config={"mode": "review", **({"token_delay_ms": 0} | cfg)}))


def _indep_definition(budget: dict[str, Any]) -> dict[str, Any]:
    return {"stages": [{"name": "independent", "type": "independent", "reviewers": [
        {"key": k, "role": "code_reviewer", "provider_id": f"rev-{k}"} for k in ("a", "b", "c")]}],
        "budget": budget}


def _run_review(client: TestClient, ctx: Any, definition: dict[str, Any], paths: list[str], pid: str) -> dict:
    wf = client.post("/api/workflows", json={"name": "t", "definition": definition})
    assert wf.status_code == 200, wf.text
    r = client.post("/api/workflow-runs", json={"workflow_id": wf.json()["id"], "project_id": pid, "paths": paths})
    assert r.status_code == 200, r.text
    run = r.json()
    client.portal.call(ctx.orchestrator.run_to_completion, run["id"])
    return client.get(f"/api/workflow-runs/{run['id']}").json()


def test_parallel_steps_cannot_exceed_the_request_budget(app_ctx) -> None:
    client, ctx = app_ctx
    for k in ("a", "b", "c"):
        _sim(ctx, f"rev-{k}", token_delay_ms=15)  # real providers await network I/O, so steps overlap
    pid = _project(client)
    _put(client, pid, "app.py", "print('x')\n")
    run = _run_review(client, ctx, _indep_definition({"max_model_requests": 1, "max_parallel": 3}), ["app.py"], pid)
    assert run["usage"]["model_requests"] <= 1, run["usage"]
    assert run["status"] == "budget_exhausted", run["status"]


def test_review_input_is_redacted_and_secret_files_are_excluded(app_ctx) -> None:
    client, ctx = app_ctx
    for k in ("a", "b", "c"):
        _sim(ctx, f"rev-{k}")
    pid = _project(client)
    key = "sk-" + secrets.token_hex(24)
    env_secret = "S3cr3t-" + secrets.token_hex(12)
    _put(client, pid, "config.py", f'OPENAI = "{key}"\nprint("hello")\n')
    _put(client, pid, ".env", f"DATABASE_PASSWORD={env_secret}\n")
    run = _run_review(client, ctx, _indep_definition({"max_model_requests": 10}), ["config.py", ".env"], pid)
    stored = ctx.db.one("SELECT input_json FROM workflow_runs WHERE id = ?", (run["id"],))["input_json"]
    assert key not in stored, "a secret-shaped value was stored in (and would be sent from) the review input"
    assert env_secret not in stored, "a credential file was included in the review input"
    assert "hello" in stored


def test_malformed_provider_usage_does_not_break_accounting(app_ctx) -> None:
    _, ctx = app_ctx
    ctx.providers.record_result("simulated", True, usage={"prompt_tokens": "abc", "completion_tokens": {"x": 1}})
    ctx.providers.record_result("simulated", True, usage={"prompt_tokens": 10 ** 30, "completion_tokens": -5})
    u = ctx.providers.usage_today("simulated")
    assert u["requests"] >= 2


def test_worker_usage_is_sanitised_before_it_is_stored(app_ctx) -> None:
    client, ctx = app_ctx
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool",
                                        approved_classifications=["public", "private"]))
    token, _ = ctx.broker.create_enrollment("pool", max_uses=1)
    import asyncio

    wid, wtoken, _ = ctx.broker.register(token, name="w", models=[{"id": "*"}], capabilities={})
    w = ctx.broker.authenticate(wtoken)
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(ctx.broker.submit("pool", {"messages": [], "params": {}}, classification="public",
                                                  model="m", message_id=None, deadline_s=60))
        job = loop.run_until_complete(ctx.broker.claim(w, 0))
    finally:
        loop.close()
    assert job is not None
    ctx.broker.complete(w, job["id"], job["lease_id"], 0, ["ok"],
                        {"prompt_tokens": "<script>", "completion_tokens": 7, "evil": {"nested": "x" * 1000}})
    stored = json.loads(ctx.db.one("SELECT usage_json FROM inference_jobs WHERE id = ?", (job["id"],))["usage_json"])
    assert set(stored) <= {"prompt_tokens", "completion_tokens", "total_tokens"}
    assert all(isinstance(v, int) for v in stored.values())
    assert stored.get("completion_tokens") == 7


# ---------------------------------------------------------------------------
# AUD-009 / AUD-010: login lock-out must not be remotely triggerable against another client; password
# change must be throttled like login
# ---------------------------------------------------------------------------
def _proxied_client(tmp_path: Path):
    settings = make_settings(tmp_path, trusted_proxies="10.0.0.0/8")
    c = build_context(settings)
    c.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    app = create_app(c, background=False)
    return c, TestClient(app, base_url="http://testserver", client=("10.0.0.2", 5555))


def test_remote_failures_for_a_username_do_not_lock_out_the_owner(tmp_path: Path) -> None:
    c, client = _proxied_client(tmp_path)
    with client:
        for attacker in ("203.0.113.9", "203.0.113.10"):
            for _ in range(5):
                r = client.post("/api/auth/login", json={"username": "alice", "password": "wrong-password-xx"},
                                headers={"X-Forwarded-For": attacker})
                assert r.status_code in (401, 429)
        ok = client.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD},
                         headers={"X-Forwarded-For": "198.51.100.7"})
        assert ok.status_code == 200, "an anonymous remote attacker locked the owner out of login"
    c.db.close()


def test_single_source_is_still_throttled_after_repeated_failures(tmp_path: Path) -> None:
    c, client = _proxied_client(tmp_path)
    with client:
        codes = [client.post("/api/auth/login", json={"username": "alice", "password": "wrong-password-xx"},
                             headers={"X-Forwarded-For": "203.0.113.9"}).status_code for _ in range(8)]
        assert 429 in codes
        again = client.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD},
                            headers={"X-Forwarded-For": "203.0.113.9"})
        assert again.status_code == 429
    c.db.close()


def test_password_change_attempts_are_throttled(app_ctx) -> None:
    client, _ = app_ctx
    codes = [client.post("/api/auth/password", json={"current_password": f"wrong-guess-{i:04d}",
                                                     "new_password": "another-long-password-1"}).status_code
             for i in range(12)]
    assert 429 in codes, codes


def test_missing_trusted_proxies_with_public_base_url_is_flagged(tmp_path: Path) -> None:
    s = make_settings(tmp_path, public_base_url="https://airag.example.invalid", secure_cookies="true")
    warnings = validate_settings(s)
    assert any("trusted_proxies" in w for w in warnings), warnings


def test_login_session_still_works_after_changes(tmp_path: Path) -> None:
    """Guard: a correct login from a fresh source succeeds and yields a usable session."""
    c, client = _proxied_client(tmp_path)
    with client:
        data = login(client)
        assert client.get("/api/auth/me").status_code == 200
        assert data["user"]["username"] == "alice"
    c.db.close()
