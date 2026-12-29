"""RC8: what the application says about a provider, and whether it is true.

EVIDENCE LEVEL: a mocked OpenAI-compatible server that behaves as each test needs it. No model is involved, which is why these
tests check *what is concluded* from an answer. The same diagnosis was run against a real local model; see docs/rc8/LOCAL_INFERENCE.md.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from airag.providers.base import ErrorCode, ProviderConfig, ProviderError
from airag.providers.diagnostics import diagnose, encode_png, summarize
from airag.providers.openai_compatible import OpenAICompatibleProvider
from conftest import TEST_PASSWORD, login

Answer = Callable[[dict[str, Any]], Any]
CLEVER = {"structured_output": '{"city": "Paris", "letters": 5}', "vision": "Red.", "tools": {"city": "Oslo"}}


def server(answers: dict[str, Any] | None = None, *, usage: bool = True, seen: list[Any] | None = None) -> httpx.MockTransport:
    """``answers``: by what the request asks for; an int is an HTTP error with that status."""
    said = {"chat": "1 2 3 4 5", **(answers or {})}

    def sse(*parts: Any) -> httpx.Response:
        return httpx.Response(200, content=b"".join(b"data: " + json.dumps(p).encode() + b"\n\n" for p in parts) + b"data: [DONE]\n\n")

    def handler(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"data": said.get("models", [{"id": "m", "context_length": 4096}])})
        body = json.loads(r.content)
        if seen is not None:
            seen.append(body)
        if r.url.path.endswith("/embeddings"):
            n = said.get("embeddings", 3)
            return httpx.Response(n, json={"error": {"message": "no"}}) if n > 99 else httpx.Response(
                200, json={"data": [{"index": i, "embedding": [1.0] * n} for i in range(len(body["input"]))]})
        kind = "tools" if body.get("tools") else "structured_output" if body.get("response_format") else (
            "vision" if isinstance(body["messages"][0]["content"], list) else "chat")
        a = said.get(kind, "I do not understand.")
        if isinstance(a, int):
            return httpx.Response(a, json={"error": {"message": f"{kind} is not supported"}})
        if isinstance(a, dict):
            call = {"index": 0, "function": {"name": "get_temperature", "arguments": json.dumps(a)}}
            return sse({"choices": [{"delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]})
        words = re.findall(r"\S+\s*", a)
        return sse(*({"choices": [{"delta": {"content": w}}]} for w in words), {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                   *([{"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 5, "total_tokens": 8}}] if usage else []))

    return httpx.MockTransport(handler)


def config(**cfg: Any) -> ProviderConfig:
    return ProviderConfig(id="srv", kind="openai_compatible", display_name="srv", locality="local", base_url="http://127.0.0.1:9/v1",
                          approved_classifications=["public", "private"],
                          config={"trust_env_proxy": False, "models": [{"id": "m"}], "max_retries": 0, **cfg})


def register(ctx: Any, transport: httpx.MockTransport, **cfg: Any) -> None:
    ctx.providers.upsert(config(**cfg))
    ctx.providers.get("srv")._transport = transport


def shown(client: Any) -> dict[str, Any]:
    return next(p for p in client.get("/api/providers").json() if p["id"] == "srv")


def test_the_test_picture_is_a_valid_png() -> None:
    import zlib

    png = encode_png(3, 2, (1, 2, 3))
    assert png.startswith(b"\x89PNG\r\n\x1a\n") and zlib.decompress(png[png.index(b"IDAT") + 4:-16]) == (b"\0" + b"\1\2\3" * 3) * 2


# --- the extended tests ---------------------------------------------------------------------------------------------------
async def test_a_server_that_can_do_everything_passes_and_each_test_sends_what_it_is_about() -> None:
    seen: list[Any] = []
    p = OpenAICompatibleProvider(config(), transport=server(CLEVER, seen=seen))
    steps = await diagnose(p, generate=True, extended=True, embed_model="e")
    assert summarize(steps)["extended"] == {"structured_output": "ok", "tools": "ok", "vision": "ok", "cancellation": "ok"}
    assert [sorted(set(b) & {"response_format", "tools"}) for b in seen[1:4]] == [["response_format"], ["tools"], []]
    assert "JSON" not in json.dumps(seen[1]["messages"]), "otherwise any obedient model would pass"
    assert seen[3]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


@pytest.mark.parametrize(("name", "answer", "status", "why"), [
    ("structured_output", "Paris has five letters.", "fail", "does not follow"),
    ("structured_output", '{"city": "Paris"}', "fail", "does not follow"),
    ("structured_output", 400, "fail", "not supported"),
    ("structured_output", 503, "info", "unavailable"),
    ("tools", "It is cold.", "fail", "did not call"),
    ("tools", {}, "fail", "did not call"),
    ("tools", 400, "fail", "not supported"),
    ("vision", "I cannot see pictures.", "fail", "did not recognize"),
    ("vision", 429, "info", "rate limited"),
])
async def test_an_accepted_request_is_not_yet_an_ability(name: str, answer: Any, status: str, why: str) -> None:
    p = OpenAICompatibleProvider(config(), transport=server({**CLEVER, name: answer}))
    step = next(s for s in await diagnose(p, generate=True, extended=True) if s.name == name)
    assert step.status == status and why in step.detail


async def test_nothing_is_tried_after_a_failed_generation_or_without_being_asked() -> None:
    seen: list[Any] = []
    p = OpenAICompatibleProvider(config(), transport=server({"chat": 500}, seen=seen))
    steps = {s.name: s.status for s in await diagnose(p, generate=True, extended=True)}
    assert steps["generation"] == "fail" and steps["tools"] == steps["vision"] == "skipped" and len(seen) == 1
    seen.clear()
    await diagnose(p, extended=True)
    assert seen == []


# --- what is remembered ---------------------------------------------------------------------------------------------------
def test_a_provider_is_only_called_verified_after_an_answer_and_no_longer_after_a_change(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    transport = server({**CLEVER, "vision": "no idea"})
    register(ctx, transport)
    assert shown(client)["status"]["state"] == "unknown"
    # A diagnosis has talked to the server, so nobody has to press another button to see that it can be reached.
    assert client.post("/api/providers/srv/diagnose", json={}).json()["status"]["state"] == "reachable"
    ctx.providers.avail("srv").healthy = None
    client.post("/api/providers/srv/health")
    s = shown(client)
    assert s["status"]["state"] == "reachable" and s["status"]["levels"]["generation"]["state"] == "unknown"
    assert s["status"]["levels"]["model_found"]["state"] == "yes" and s["status"]["levels"]["authenticated"]["state"] == "none"
    assert s["capability_report"]["embeddings"]["supported"] is None and s["capability_report"]["max_context"] == {
        "supported": True, "source": "reported", "value": 4096}

    r = client.post("/api/providers/srv/diagnose", json={"generate": True, "extended": True, "embed_model": "e"}).json()
    s = shown(client)
    for got in (r, s):
        assert got["status"]["state"] == "verified" and got["status"]["levels"]["generation"]["origin"] == "test"
        rep = got["capability_report"]
        assert {k: rep[k]["supported"] for k in ("chat", "structured_output", "tools", "vision", "streaming")} == {
            "chat": True, "structured_output": True, "tools": True, "vision": False, "streaming": True}
        assert all(rep[k]["source"] == "tested" for k in ("chat", "structured_output", "tools", "vision"))
        assert rep["json_mode"]["supported"] is False and rep["batch"]["supported"] is False
    assert s["tested_models"]["e"] == {"embeddings": "ok"} and s["tested_models"]["m"]["vision"] == "failed"

    register(ctx, transport, timeout_s=33)          # has no influence on what the model can do
    assert shown(client)["capability_report"]["tools"]["source"] == "tested"
    register(ctx, transport, models=[{"id": "m", "omit_params": ["temperature"]}])
    s = shown(client)
    assert s["capability_report"]["tools"]["source"] == "unknown" and s["tested_models"] == {"e": {"embeddings": "ok"}}
    ctx.providers.delete("srv")
    assert ctx.db.scalar("SELECT COUNT(*) FROM provider_checks") == 0


def test_an_answer_in_a_conversation_verifies_the_model_that_gave_it(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    register(ctx, server(), models=[{"id": "m"}, {"id": "n"}])
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "n", "classification": "public"}).json()
    client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hi", "stream": False})
    s = shown(client)
    assert s["tested_models"] == {"n": {"chat": "ok"}}
    assert s["status"]["model"] == "m" and s["status"]["levels"]["generation"]["state"] == "unknown"


def test_simulated_answers_never_verify_anything(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    conv = client.post("/api/conversations", json={"provider_id": "simulated"}).json()
    client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hi", "stream": False})
    r = client.post("/api/providers/simulated/diagnose", json={"generate": True, "extended": True}).json()
    assert r["status"]["state"] == "simulated" and not r["summary"]["inference_verified"]
    assert set(r["summary"]["extended"].values()) <= {"info", "skipped"}
    assert all("simulated" in c["detail"] and c["source"] != "tested" for c in r["capability_report"].values())
    assert ctx.db.scalar("SELECT COUNT(*) FROM provider_checks") == 0


@pytest.mark.parametrize(("error", "state"), [
    (ProviderError(ErrorCode.AUTH, "authentication failed (401)"), "auth_failed"),
    (ProviderError(ErrorCode.RATE_LIMITED, "slow down", retry_after_s=90), "rate_limited"),
    (ProviderError(ErrorCode.POLICY, "provider quota exhausted: x", retryable=False), "quota"),
    (ProviderError(ErrorCode.POLICY, "provider reports that payment or credits are required (402)", retryable=False), "quota"),
    (ProviderError(ErrorCode.POLICY, "the prompt was blocked", retryable=False), "verified"),
    (ProviderError(ErrorCode.BAD_REQUEST, "model not found"), "verified"),
    (ProviderError(ErrorCode.CANCELLED, "cancelled"), "verified"),
])
def test_what_the_last_failure_means_until_the_next_success(app_ctx: Any, error: ProviderError, state: str) -> None:
    client, ctx = app_ctx
    login(client)
    register(ctx, server())
    client.post("/api/providers/srv/diagnose", json={"generate": True})
    client.post("/api/providers/srv/health")
    ctx.providers.record_result("srv", False, error=error, model="m")
    s = shown(client)["status"]
    assert s["state"] == state and (s["last_error"] != "") is (error.code != ErrorCode.CANCELLED)
    if state == "rate_limited":
        assert 80 < s["retry_in_s"] <= 90
    ctx.providers.record_result("srv", True, model="m")
    s = shown(client)["status"]
    assert s["state"] == "verified" and s["last_error"] == "" and s["retry_in_s"] is None


def test_offline_disabled_and_missing_credentials_are_told_apart(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    login(client)

    def refuse(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    register(ctx, httpx.MockTransport(refuse))
    client.post("/api/providers/srv/health")
    s = shown(client)["status"]
    assert s["state"] == "offline" and s["levels"]["reachable"]["state"] == "no"
    monkeypatch.delenv("AIRAG_TEST_NOT_SET", raising=False)
    register(ctx, server(), api_key_ref="env:AIRAG_TEST_NOT_SET")
    assert shown(client)["status"]["state"] == "no_credential"
    ctx.providers.upsert(ProviderConfig(id="srv", kind="batch_export", display_name="srv", locality="cloud", config={"models": ["x"]}))
    s = shown(client)
    assert s["status"]["state"] == "manual" and s["capability_report"]["batch"]["supported"] is True
    assert client.post("/api/providers/srv/diagnose", json={"generate": True}).status_code == 409
    assert ctx.db.scalar("SELECT COUNT(*) FROM batch_jobs") == 0, "a diagnosis must not leave a job behind"
    cfg = config()
    cfg.enabled = False
    ctx.providers.upsert(cfg)
    s = shown(client)
    assert s["status"]["state"] == "disabled" and s["capability_report"] is None


def test_with_free_only_the_interface_offers_only_free_models(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    paid = [{"id": f"paid/{i}", "pricing": {"prompt": "1", "completion": "1"}} for i in range(1200)]
    register(ctx, server({"models": [*paid, {"id": "free/x", "pricing": {"prompt": "0", "completion": "0"}}]}), free_only=True)
    client.post("/api/providers/srv/health")
    assert [m["id"] for m in shown(client)["availability"]["models"]] == ["free/x"]


@pytest.mark.parametrize(("container", "url", "told"), [
    (True, "http://127.0.0.1:9/v1", True), (True, "http://localhost:9/v1", True),
    (False, "http://127.0.0.1:9/v1", False), (True, "http://192.0.2.7:9/v1", False)])
async def test_in_a_container_the_own_address_is_explained(monkeypatch: pytest.MonkeyPatch, container: bool, url: str, told: bool) -> None:
    """There 127.0.0.1 is the container, not the computer on which the model server runs."""
    monkeypatch.setattr("airag.providers.http_common.in_container", lambda: container)

    def nobody(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=r)

    cfg = config()
    cfg.base_url = url
    p = OpenAICompatibleProvider(cfg, transport=httpx.MockTransport(nobody))
    steps = await diagnose(p)
    await p.aclose()
    assert steps[0].status == "fail" and ("host.docker.internal" in steps[0].detail) is told


def test_only_an_administrator_learns_how_the_server_is_installed(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    client.cookies.clear()
    assert client.get("/api/providers/setup").status_code == 401
    ctx.auth.create_user("bob", TEST_PASSWORD)
    login(client, "bob")
    assert client.get("/api/providers/setup").status_code == 403
    login(client)
    monkeypatch.setattr("airag.core.resources.in_container", lambda: True)
    assert client.get("/api/providers/setup").json() == {"container": True}
