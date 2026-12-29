"""RC8: findings of the internal review about adapters, settings, keys and what is said about a provider.

EVIDENCE LEVEL: mocked HTTP and loopback servers with prepared answers; no external service was contacted.
"""

from __future__ import annotations

import asyncio
import json
import ssl
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from airag.core import netpolicy
from airag.core.context import build_context
from airag.ops import trial
from airag.providers.base import ChatRequest, ErrorCode, ProviderConfig, ProviderError
from airag.providers.diagnostics import diagnose
from airag.providers.openai_compatible import OpenAICompatibleProvider, _map_status
from airag.providers.registry import validate_provider_config
from conftest import TEST_PASSWORD, login, make_settings
from fixtures.servers import LiveServer
from integration.test_rc8_provider_protocols import DONE, chunk, fails, make, run, stream, text
from integration.test_rc8_provider_status import CLEVER, config, register, server, shown

KEY = "AIza" + "SyINVENTED0123456789abcdefghijklmno"  # invented, but it looks like a key of Google


def refused(status: int, message: str) -> httpx.MockTransport:
    return httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [{"id": "m"}]}) if r.method == "GET" else httpx.Response(
        status, json={"error": {"code": status, "message": message}}))


def steps(r: Any) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in r.json()["steps"]}


# --- whether a key is accepted ----------------------------------------------------------------------------------------------
def test_a_list_that_everybody_gets_does_not_prove_a_key(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    login(client)
    monkeypatch.setenv("K1", "wrong")
    register(ctx, refused(401, "No auth credentials found"), api_key_ref="env:K1")
    r = client.post("/api/providers/srv/diagnose", json={})
    assert steps(r)["authentication"]["status"] == "info" and r.json()["summary"]["authenticated"] is False
    assert shown(client)["status"]["levels"]["authenticated"]["state"] == "unknown"
    r = client.post("/api/providers/srv/diagnose", json={"generate": True, "model": "m"})
    assert steps(r)["authentication"]["status"] == "fail" and r.json()["status"]["state"] == "auth_failed"
    ctx.providers.get("srv")._transport, ctx.providers.get("srv")._client = server(), None
    r = client.post("/api/providers/srv/diagnose", json={"generate": True, "model": "m"})
    assert steps(r)["authentication"]["status"] == "ok" and r.json()["status"]["state"] == "verified"  # nothing of the old error is left


def test_a_repaired_quota_is_no_longer_shown_after_a_test(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    register(ctx, server())
    ctx.providers.record_result("srv", False, error=ProviderError(ErrorCode.POLICY, "provider quota exhausted", retryable=False), model="m")
    assert shown(client)["status"]["state"] == "quota"
    assert client.post("/api/providers/srv/diagnose", json={"generate": True}).json()["status"]["state"] == "verified"


def test_a_refused_key_is_not_called_offline(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    login(client)
    monkeypatch.setenv("K1", "wrong")
    register(ctx, httpx.MockTransport(lambda r: httpx.Response(401, json={"error": {"message": "bad key"}})), api_key_ref="env:K1")
    client.post("/api/providers/srv/health")
    s = shown(client)["status"]
    assert (s["state"], s["levels"]["reachable"]["state"], s["levels"]["authenticated"]["state"]) == ("auth_failed", "yes", "no")
    ctx.providers.get("srv")._transport = server()
    ctx.providers.get("srv")._client = None
    client.post("/api/providers/srv/health")
    assert shown(client)["status"]["state"] == "reachable"


def test_a_key_that_is_missing_is_no_accepted_one(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    login(client)
    monkeypatch.delenv("NOPE", raising=False)
    seen: list[Any] = []
    register(ctx, server(seen=seen), api_key_ref="env:NOPE")
    got = steps(client.post("/api/providers/srv/diagnose", json={"generate": True, "model": "m"}))
    assert got["authentication"]["status"] == "fail" and "NOPE has no value" in got["authentication"]["detail"] and got["network"]["status"] == "skipped"
    assert not seen and shown(client)["status"]["state"] == "no_credential"


@pytest.mark.parametrize("key", ["abc\ndef", "“abc”", "schlüssel"])
async def test_a_value_that_cannot_be_a_key_is_explained(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    monkeypatch.setenv("K1", key)
    e = await fails(make("openai_compatible", lambda r: httpx.Response(200, json={}), api_key_ref="env:K1"))
    assert e.code == ErrorCode.AUTH and "cannot be a key" in e.message and key not in e.message


# --- keys stay out of texts and settings ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", [KEY, "invented-key-0815-abcdef"])
def test_a_key_that_the_provider_repeats_is_not_stored_or_shown(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    client, ctx = app_ctx
    login(client)
    monkeypatch.setenv("AIRAG_KEY_G", key)
    app = FastAPI()

    @app.api_route("/{p:path}", methods=["GET", "POST"])
    async def suspended(p: str, request: Request) -> JSONResponse:
        given = request.headers.get("x-goog-api-key") or request.headers["authorization"]
        return JSONResponse({"error": {"code": 403, "status": "PERMISSION_DENIED", "message": f"Consumer 'api_key:{given}' has been suspended."}}, 403)

    with LiveServer(app) as srv:
        for kind, path in (("gemini", ""), ("openai_compatible", "/v1")):
            ctx.providers.upsert(ProviderConfig(id="g", kind=kind, display_name="G", locality="private_remote", base_url=srv.url + path,
                                                approved_classifications=["public"], config={"api_key_ref": "env:AIRAG_KEY_G", "default_model": "m"}))
            said = client.post("/api/providers/g/diagnose", json={"generate": True}).text
            cid = client.post("/api/conversations", json={"provider_id": "g", "classification": "public"}).json()["id"]
            said += client.post(f"/api/conversations/{cid}/messages", json={"content": "hi", "stream": False}).text
            client.post("/api/providers/g/health")
            said += client.get("/api/providers").text + client.get(f"/api/conversations/{cid}").text
            said += json.dumps([dict(r) for r in ctx.db.query("SELECT * FROM provider_checks")])
            assert key not in said and "suspended" in said


@pytest.mark.parametrize("ref", [f"env:{KEY}", "env:sk-" + "or-v1-0123456789abcdef", "env:abcDEF0123456789ghiJKL", "env:my key", "env:", "file:", KEY, "env:AIRAG_SANDBOX_BROKER_TOKEN"])
def test_a_pasted_key_is_not_taken_for_a_name(app_ctx: Any, ref: str) -> None:
    client, ctx = app_ctx
    login(client)
    r = client.put("/api/providers/g", json={"id": "g", "kind": "gemini", "display_name": "G", "locality": "cloud", "config": {"api_key_ref": ref}})
    assert r.status_code == 400 and ctx.providers.get_config("g") is None
    assert len(ref) < 12 or ref.removeprefix("env:") not in r.text


@pytest.mark.parametrize("ref", ["", "env:AIRAG_KEY_GEMINI", "env:OPENROUTER_API_KEY", "env:key2", "file:/run/secrets/gemini_api_key"])
def test_usual_names_are_accepted(ref: str) -> None:
    validate_provider_config(ProviderConfig(id="g", kind="gemini", display_name="G", locality="cloud", config={"api_key_ref": ref}))


# --- what is "this computer" ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["https://api.example.invalid/v1", "http://93.184.216.34/v1", "http://192.0.2.7:9931/v1", "http://inference-box:9931/v1", "http://box.local/v1"])
def test_another_computer_is_not_called_local(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setattr(netpolicy, "in_container", lambda: False)
    client, ctx = app_ctx
    login(client)
    body = {"id": "x", "kind": "openai_compatible", "display_name": "X", "locality": "local", "base_url": url,
            "approved_classifications": ["public", "local_only"], "config": {"models": ["m"]}}
    r = client.put("/api/providers/x", json=body)
    assert r.status_code == 400 and "is not this computer" in r.json()["detail"]
    ctx.db.execute("INSERT INTO providers(id, kind, display_name, locality, base_url, approved_classifications_json, config_json, enabled, priority, managed_by,"
                   " created_at, updated_at) VALUES ('old','openai_compatible','old','local',?,'[\"public\",\"local_only\"]','{}',1,1,'ui',0,0)", (url,))
    cfg = ctx.providers.get_config("old")  # saved by an earlier version
    assert (cfg.locality, cfg.approved_classifications) == ("private_remote", ["public"])


@pytest.mark.parametrize(("host", "container", "here"), [
    ("127.0.0.1", False, True), ("[::1]", False, True), ("localhost", False, True), ("host.docker.internal", True, True), ("172.17.0.1", True, True),
    ("llama", True, True), ("llama", False, False), ("8.8.8.8", True, False), ("0.0.0.0", False, False), ("224.0.0.1", False, False)])  # noqa: S104
def test_which_addresses_are_this_computer(monkeypatch: pytest.MonkeyPatch, host: str, container: bool, here: bool) -> None:
    monkeypatch.setattr(netpolicy, "in_container", lambda: container)
    assert netpolicy.is_this_computer(host) is here


# --- settings that cannot work ------------------------------------------------------------------------------------------------------
BAD = [{"base_url": "http://127.0.0.1:99310/v1"}, *({"config": c} for c in (
    {"max_concurrency": "many"}, {"capabilities": ["vision"]}, {"daily_request_limit": "x"}, {"capabilities": {"max_context": "8k"}}, {"models": "m"},
    {"models": [{"id": "m", "context_length": "8k"}]}, {"models": [{"id": "m", "generation": ["x"]}]}, {"free_only": "yes"}, {"num_ctx": True}, {"timeout_s": "soon"}))]


@pytest.mark.parametrize("over", BAD)
def test_a_wrong_setting_is_refused_and_an_old_one_stops_only_its_provider(app_ctx: Any, over: dict[str, Any]) -> None:
    client, ctx = app_ctx
    login(client)
    body = {"id": "bad", "kind": "openai_compatible", "display_name": "b", "locality": "local", "base_url": "http://127.0.0.1:9/v1", "config": {}} | over
    r = client.put("/api/providers/bad", json=body)
    assert r.status_code == 400, r.text
    ctx.db.execute("INSERT INTO providers(id, kind, display_name, locality, base_url, approved_classifications_json, config_json, enabled, priority, managed_by,"
                   " created_at, updated_at) VALUES ('bad','openai_compatible','b','local',?,'[\"public\"]',?,1,1,'ui',0,0)", (body["base_url"], json.dumps(body["config"])))
    r = client.get("/api/providers")
    assert r.status_code == 200 and {p["id"] for p in r.json()} == {"bad", "simulated"}
    assert client.post("/api/providers/bad/health").status_code == 200


def test_none_in_a_setting_means_not_set() -> None:
    cfg = validate_provider_config(config(timeout_s=None, daily_request_limit=None))
    assert cfg.timeout_s > 0 and "daily_request_limit" not in cfg.config


def test_a_new_provider_does_not_replace_one_with_the_same_id(app_ctx: Any) -> None:
    client, _ = app_ctx
    login(client)
    body = {"id": "x", "kind": "openai_compatible", "display_name": "first", "locality": "local", "base_url": "http://127.0.0.1:9/v1", "create": True}
    assert client.put("/api/providers/x", json=body).status_code == 200
    r = client.put("/api/providers/x", json={**body, "display_name": "second"})
    assert r.status_code == 409 and "first" in r.json()["detail"]
    assert client.put("/api/providers/x", json={**body, "display_name": "second", "create": False}).status_code == 200


# --- a change of the settings --------------------------------------------------------------------------------------------------------
def test_what_was_seen_at_the_old_address_is_not_said_of_the_new_one(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    register(ctx, server())
    client.post("/api/providers/srv/health")
    assert shown(client)["status"]["state"] == "reachable"
    cfg = config()
    cfg.base_url = "http://127.0.0.1:1/v1"
    ctx.providers.upsert(cfg)
    s = shown(client)
    assert s["status"]["state"] == "unknown" and s["status"]["levels"]["reachable"]["state"] == "unknown" and s["availability"]["models"] == []


@pytest.mark.parametrize("change", [{"stream_usage": False}, {"capabilities": {"vision": False}}, {"embedding_dimensions": 7}, {"native_tags": True},
                                    {"num_ctx": 4096}, {"free_only": True}])
def test_results_do_not_outlive_settings_they_depend_on(app_ctx: Any, change: dict[str, Any]) -> None:
    client, ctx = app_ctx
    login(client)
    t = server(CLEVER)
    register(ctx, t)
    client.post("/api/providers/srv/diagnose", json={"generate": True, "embed_model": "e"})
    assert shown(client)["status"]["levels"]["generation"]["state"] == "yes"
    register(ctx, t, **change)
    assert shown(client)["status"]["levels"]["generation"]["state"] == "unknown"


async def test_saving_a_provider_lets_a_running_answer_finish(app_ctx: Any) -> None:
    ctx = app_ctx[1]

    async def answer(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        await r.readuntil(b"\r\n\r\n")
        w.write(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\nconnection: close\r\n\r\n")
        for part in (*(chunk(f"{i} ") for i in range(8)), chunk("", "stop")):
            w.write(b"data: " + json.dumps(part).encode() + b"\n\n")
            await w.drain()
            await asyncio.sleep(0.03)
        w.close()

    srv = await asyncio.start_server(answer, "127.0.0.1", 0)
    reg, got = ctx.providers, []

    def save(**cfg: Any) -> None:
        c = config(**cfg)
        c.base_url = f"http://127.0.0.1:{srv.sockets[0].getsockname()[1]}/v1"
        reg.upsert(c)

    save()
    p = reg.get("srv")
    async for ev in p.stream_chat(ChatRequest(messages=[{"role": "user", "content": "x"}], model="m"), asyncio.Event()):
        got.append(ev.text)
        if len(got) == 3:
            save(default_model="m")
            assert reg.get("srv") is not p
    assert "".join(got) == "0 1 2 3 4 5 6 7 " and p._client is None  # finished, and closed after that
    srv.close()


# --- what a test concludes ----------------------------------------------------------------------------------------------------------
async def test_a_model_that_thinks_before_it_answers_passes() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "m"}]})
        n = json.loads(r.content)["max_tokens"]
        thoughts = [chunk(None, reasoning_content="hm ") for _ in range(min(n, 200))]
        return stream(*thoughts, *([chunk("1 2 3 4 5", "stop")] if n > 200 else [chunk("", "length")]), DONE)(r)

    got = {s.name: s for s in await diagnose(make("openai_compatible", handler), model="m", generate=True)}
    assert got["generation"].status == "ok"


async def test_a_model_that_only_thinks_is_unclear_and_not_broken() -> None:
    p = make("openai_compatible", lambda r: httpx.Response(200, json={"data": [{"id": "m"}]}) if r.method == "GET" else stream(
        chunk(None, reasoning_content="hm"), chunk("", "length"), DONE)(r))
    got = {s.name: s for s in await diagnose(p, model="m", generate=True)}
    assert got["generation"].status == "info" and "without writing an answer" in got["generation"].detail


async def test_a_server_for_embeddings_alone_passes() -> None:
    p = make("openai_compatible", server({"models": [{"id": "nomic"}]}).handler)
    got = {s.name: s.status for s in await diagnose(p, generate=True, embed_model="nomic")}
    assert got["generation"] == "skipped" and got["embedding"] == "ok"
    assert {s.name: s.status for s in await diagnose(p, embed_model="nomic")}["embedding"] == "ok"


@pytest.mark.parametrize("entry", [{"meta": {"n_ctx": 4096}}, {"max_model_len": 4096}])
async def test_the_context_that_the_server_states_is_used(entry: dict[str, Any]) -> None:
    p = make("openai_compatible", lambda r: httpx.Response(200, json={"data": [{"id": "m", **entry}]}) if r.method == "GET" else stream(
        chunk("1 2 3", "stop"), DONE)(r))
    got = {s.name: s for s in await diagnose(p, model="m", generate=True)}
    assert p.context_window("m") == 4096 and got["context"].status != "fail"


# --- answers of servers --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("pieces", "calls"), [
    ([{"id": "a", "function": {"name": "read", "arguments": ""}}, {"function": {"arguments": '{"path":'}}, {"function": {"arguments": '"a.py"}'}}], 1),
    ([{"index": None, "id": "a", "function": {"name": "read", "arguments": '{"path":"a.py"}'}}], 1),
    ([{"index": 0, "id": "a", "function": {"name": "read", "arguments": '{"path":"a.py"}'}}, {"index": 0, "id": "b", "function": {"name": "find", "arguments": '{"q":"b"}'}}], 2),
    ([{"index": 0, "id": "a", "function": {"name": "read", "arguments": '{"path"'}}, {"index": 0, "id": "a", "function": {"arguments": ':"a.py"}'}}], 1),
    ([{"index": 1, "id": "b", "function": {"name": "find", "arguments": '{"q":'}}, {"index": 0, "id": "a", "function": {"name": "read", "arguments": '{"path":"a.py"}'}},
      {"index": 1, "function": {"arguments": '"b"}'}}], 2),
])
async def test_tool_calls_without_usable_numbers(pieces: list[dict[str, Any]], calls: int) -> None:
    tools = [{"type": "function", "function": {"name": "read"}}]
    got = text(await run(make("openai_compatible", stream(*(chunk(None, None, tool_calls=[p]) for p in pieces), chunk("", "tool_calls"), DONE)), tools=tools))
    assert got.count('"tool"') == calls and '"a.py"' in got and (calls == 1 or '"b"' in got)


@pytest.mark.parametrize(("status", "message", "code"), [
    (403, "Your chosen model requires moderation and your input was flagged", ErrorCode.POLICY), (403, "This key has no access to the model", ErrorCode.AUTH),
    (429, "Rate limit reached: Limit 3. Visit https://example.invalid/account/billing to add a payment method.", ErrorCode.RATE_LIMITED),
    (429, "You exceeded your quota (insufficient_quota)", ErrorCode.POLICY)])
def test_the_reason_of_a_refusal_is_kept(status: int, message: str, code: ErrorCode) -> None:
    e = _map_status(status, json.dumps({"error": {"message": message}}), "p")
    assert e.code == code and message[:30] in e.message


async def test_geminis_errors_are_understood_behind_the_other_interface() -> None:
    body = [{"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}]
    e = await fails(make("openai_compatible", lambda r: httpx.Response(400, json=body), locality="cloud", preset="gemini"))
    assert e.code == ErrorCode.AUTH


def test_an_unknown_certificate_is_called_that(tmp_path: Path) -> None:
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(tmp_path / "k"), "-out", str(tmp_path / "c"), "-days", "1",
                    "-subj", "/CN=localhost"], check=True, capture_output=True)
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    c.load_cert_chain(tmp_path / "c", tmp_path / "k")

    async def ask() -> ProviderError:
        srv = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0, ssl=c)
        p = OpenAICompatibleProvider(ProviderConfig(id="p", kind="openai_compatible", display_name="p", locality="local",
                                                    base_url=f"https://127.0.0.1:{srv.sockets[0].getsockname()[1]}/v1", config={"trust_env_proxy": False}))
        try:
            return await fails(p)
        finally:
            srv.close()

    e = asyncio.run(ask())
    assert "certificate" in e.message and not e.maybe_processed


# --- answers that never end or are built to hurt ----------------------------------------------------------------------------------------
class Drip(httpx.AsyncByteStream):
    def __init__(self, piece: bytes, pause: float = 0.0, times: int = 10**9) -> None:
        self.piece, self.pause, self.times = piece, pause, times

    async def __aiter__(self) -> Any:
        for _ in range(self.times):
            yield self.piece
            await asyncio.sleep(self.pause)


@pytest.mark.parametrize("piece", [b": still working\n\n", b"\n\n"])
async def test_signs_of_life_are_no_answer(piece: bytes) -> None:
    p = make("openai_compatible", lambda r: httpx.Response(200, stream=Drip(piece, 0.01)), timeout_s=0.05)
    async with asyncio.timeout(5):
        e = await fails(p)
    assert e.code == ErrorCode.TIMEOUT and e.maybe_processed


@pytest.mark.parametrize("piece", [b"data: {\n" * 100, b"{\n" + b"\n" * 60_000])
async def test_an_answer_of_endless_pieces_is_given_up(piece: bytes) -> None:
    p = make("openai_compatible", lambda r: httpx.Response(200, stream=Drip(piece)))
    async with asyncio.timeout(20):
        e = await fails(p)
    assert e.code == ErrorCode.INTERNAL


@pytest.mark.parametrize("kind", ["openai_compatible", "gemini", "ollama"])
async def test_an_answer_that_is_nested_too_deeply_is_an_error_like_any_other(kind: str) -> None:
    deep = b"[" * 200_000
    p = make(kind, lambda r: httpx.Response(200, content=(b"data: " if kind != "ollama" else b"") + deep + b"\n\n"))
    assert isinstance(await fails(p), ProviderError)
    with pytest.raises(ProviderError):
        await p.embed(["x"], "m")
    p = make(kind, lambda r: httpx.Response(200, content=deep), own_tags=True)
    assert {s.name: s.status for s in await diagnose(p)}["model_discovery"] == "fail"


# --- the trial ------------------------------------------------------------------------------------------------------------------------
def test_the_temporary_installation_of_a_trial_has_a_password_that_nobody_knows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    passwords: list[str] = []
    real = trial._application

    def spy(*a: Any, **k: Any) -> Any:
        from airag.auth.service import AuthService
        create = AuthService.create_user
        monkeypatch.setattr(AuthService, "create_user", lambda self, name, password, **kw: (passwords.append(password), create(self, name, password, **kw))[1])
        return real(*a, **k)

    monkeypatch.setattr(trial, "_application", spy)
    cfg = ProviderConfig(id="simulated", kind="simulated", display_name="S", locality="local", approved_classifications=["public"], config={"models": [{"id": "sim-echo"}], "token_delay_ms": 0})
    for _ in range(2):
        asyncio.run(trial.run(make_settings(tmp_path), cfg, "sim-echo", say=lambda s: None))
    assert len(set(passwords)) == 2 and min(map(len, passwords)) > 30


def test_the_requests_of_a_trial_count_in_the_installation_and_keep_its_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag import cli
    from fixtures.fake_inference import make_fake_inference

    settings = make_settings(tmp_path)
    ctx = build_context(settings)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: settings)
    with LiveServer(make_fake_inference()) as srv:
        def go(**cfg: Any) -> int:
            ctx.providers.upsert(ProviderConfig(id="s", kind="openai_compatible", display_name="s", locality="local", base_url=f"{srv.url}/v1",
                                                approved_classifications=["public"], config={"trust_env_proxy": False, "default_model": "fake-chat-1", **cfg}))
            cli.main(["try", "s"])
            return int(ctx.providers.usage_today("s")["requests"])

        first = go()
        assert first >= 11
        assert go(daily_request_limit=first + 3) == first + 3
    ctx.db.close()
