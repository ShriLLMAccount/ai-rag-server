"""RC3 provider adapters over **real loopback sockets** (fake Gemini / Ollama servers) and through the application.

EVIDENCE LEVEL: real local HTTP integration against fakes written by the author from the public API shape. This
shows connection handling (cancellation closes the socket, redirects are not followed, headers sent) and the
application's retry/privacy behaviour with these adapters; it is not contact with Gemini or Ollama.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.gemini import THINKING_ROOM, GeminiProvider
from airag.providers.ollama import OllamaProvider
from airag.providers.openai_compatible import OpenAICompatibleProvider
from airag.providers.registry import validate_provider_config
from fixtures import provider_protocols as fx
from fixtures.fake_providers import (
    GOOD_KEY,
    make_fake_gemini,
    make_fake_ollama,
    make_header_recorder,
    make_redirector,
)
from fixtures.servers import LiveServer


def gemini_cfg(url: str, **cfg: Any) -> ProviderConfig:
    return ProviderConfig(id="g", kind="gemini", display_name="g", locality="local", base_url=f"{url}/v1beta",
                          approved_classifications=["public", "private"],
                          config={"api_key_ref": "env:FAKE_GEMINI_KEY", "trust_env_proxy": False,
                                  "models": [{"id": "gemini-example-flash", "context_length": 100000}], **cfg})


def ollama_cfg(url: str, **cfg: Any) -> ProviderConfig:
    return ProviderConfig(id="o", kind="ollama", display_name="o", locality="local", base_url=url,
                          approved_classifications=["public", "private"],
                          config={"trust_env_proxy": False, "models": [{"id": "example-chat:3b"}], **cfg})


def request(model: str) -> ChatRequest:
    return ChatRequest(messages=[{"role": "user", "content": "hi"}], model=model, params=GenerationParams())


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_GEMINI_KEY", GOOD_KEY)


async def test_gemini_over_a_real_socket_with_the_key_in_a_header_only() -> None:
    app, obs = make_fake_gemini()
    with LiveServer(app) as srv:
        p = GeminiProvider(gemini_cfg(srv.url))
        try:
            hs = await p.health()
            assert hs.ok and "gemini-example-flash" in {m.id for m in hs.models}
            events = [e async for e in p.stream_chat(request("gemini-example-flash"), asyncio.Event())]
        finally:
            await p.aclose()
    assert "".join(e.text for e in events if e.type == "delta") == "w0 w1 w2 w3 w4 w5 "
    assert next(e.usage for e in events if e.type == "usage")["total_tokens"] == 16
    gen = [r for r in obs.requests if "body" in r][0]
    assert gen["key"] == GOOD_KEY and "key" not in gen["query"]


async def test_gemini_wrong_key_is_an_auth_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_GEMINI_KEY", "wrong-key")
    app, _ = make_fake_gemini()
    with LiveServer(app) as srv:
        p = GeminiProvider(gemini_cfg(srv.url))
        try:
            hs = await p.health()
            assert not hs.ok and "authentication" in hs.detail
            with pytest.raises(ProviderError) as ei:
                [e async for e in p.stream_chat(request("gemini-example-flash"), asyncio.Event())]
        finally:
            await p.aclose()
    assert ei.value.code == ErrorCode.AUTH
    assert "wrong-key" not in ei.value.message


@pytest.mark.parametrize("which", ["gemini", "ollama"])
async def test_cancelling_a_stream_closes_the_connection_so_the_server_stops(which: str) -> None:
    app, obs = (make_fake_gemini(endless=True, delay_s=0.02) if which == "gemini"
                else make_fake_ollama(endless=True, delay_s=0.02))
    with LiveServer(app) as srv:
        p = GeminiProvider(gemini_cfg(srv.url)) if which == "gemini" else OllamaProvider(ollama_cfg(srv.url))
        cancel = asyncio.Event()
        model = "gemini-example-flash" if which == "gemini" else "example-chat:3b"
        got = 0
        try:
            with pytest.raises(ProviderError) as ei:
                async for ev in p.stream_chat(request(model), cancel):
                    got += ev.type == "delta"
                    if got == 3:
                        cancel.set()
        finally:
            await p.aclose()
        assert ei.value.code == ErrorCode.CANCELLED
        for _ in range(100):  # the server notices the closed socket on its next write
            if obs.disconnects:
                break
            await asyncio.sleep(0.05)
        assert obs.disconnects == 1


async def test_ollama_over_a_real_socket() -> None:
    app, obs = make_fake_ollama()
    with LiveServer(app) as srv:
        p = OllamaProvider(ollama_cfg(srv.url, api_key_ref="env:FAKE_GEMINI_KEY"))
        try:
            assert (await p.health()).ok
            events = [e async for e in p.stream_chat(request("example-chat:3b"), asyncio.Event())]
        finally:
            await p.aclose()
    assert "".join(e.text for e in events if e.type == "delta") == "w0 w1 w2 w3 w4 w5 "
    assert obs.requests[0]["auth"] == f"Bearer {GOOD_KEY}"


@pytest.mark.parametrize("kind", ["gemini", "ollama", "openai_compatible"])
async def test_redirects_are_not_followed_and_credentials_do_not_travel(kind: str) -> None:
    target_app, seen = make_header_recorder()
    with LiveServer(target_app) as target, LiveServer(make_redirector(target.url)) as hop:
        if kind == "gemini":
            p: Any = GeminiProvider(gemini_cfg(hop.url))
        elif kind == "ollama":
            p = OllamaProvider(ollama_cfg(hop.url, api_key_ref="env:FAKE_GEMINI_KEY"))
        else:
            p = OpenAICompatibleProvider(ProviderConfig(
                id="x", kind="openai_compatible", display_name="x", locality="local", base_url=f"{hop.url}/v1",
                config={"api_key_ref": "env:FAKE_GEMINI_KEY", "trust_env_proxy": False}))
        try:
            with pytest.raises(ProviderError):
                [e async for e in p.stream_chat(request("m"), asyncio.Event())]
            assert not (await p.health()).ok
        finally:
            await p.aclose()
    assert seen == []   # the redirect target never received a request, so it never saw the key


# --- through the application ------------------------------------------------------------------------------
def _conv(client: Any, provider: str, model: str) -> str:
    return client.post("/api/conversations", json={"title": "t", "provider_id": provider, "model": model}).json()["id"]


def _send(client: Any, cid: str, **extra: Any) -> dict[str, Any]:
    return client.post(f"/api/conversations/{cid}/messages",
                       json={"content": "hello", "stream": False, "use_retrieval": False,
                             "params": {"max_tokens": 32}, **extra}).json()


def test_app_chat_through_the_gemini_adapter_records_usage(app_ctx: Any) -> None:
    client, ctx = app_ctx
    app, obs = make_fake_gemini()
    with LiveServer(app) as srv:
        ctx.providers.upsert(gemini_cfg(srv.url))
        body = _send(client, _conv(client, "g", "gemini-example-flash"))
    assert body["status"] == "complete" and body["content"].startswith("w0 w1")
    use = ctx.providers.usage_today("g")
    assert use["requests"] == 1 and use["prompt_tokens"] == 11 and use["completion_tokens"] == 5
    assert obs.requests[-1]["body"]["generationConfig"]["maxOutputTokens"] == 32 + THINKING_ROOM  # RC8: its name says that it may think


def test_rate_limit_with_a_short_retry_after_is_retried_once_after_the_wait(app_ctx: Any) -> None:
    client, ctx = app_ctx
    app, obs = make_fake_gemini()
    obs.fail_next.append((429, fx.gemini_error(429, "RESOURCE_EXHAUSTED", "slow down"), {"Retry-After": "1"}))
    with LiveServer(app) as srv:
        ctx.providers.upsert(gemini_cfg(srv.url, max_retries=1))
        t0 = time.monotonic()
        body = _send(client, _conv(client, "g", "gemini-example-flash"))
        waited = time.monotonic() - t0
    assert body["status"] == "complete"
    assert 0.9 <= waited < 6 and len([r for r in obs.requests if "body" in r]) == 2


def test_rate_limit_with_a_very_long_retry_after_fails_fast_and_says_how_long(app_ctx: Any) -> None:
    client, ctx = app_ctx
    app, obs = make_fake_gemini()
    obs.fail_next.append((429, fx.gemini_error(429, "RESOURCE_EXHAUSTED", "slow down"), {"Retry-After": "3600"}))
    with LiveServer(app) as srv:
        ctx.providers.upsert(gemini_cfg(srv.url, max_retries=3))
        t0 = time.monotonic()
        body = _send(client, _conv(client, "g", "gemini-example-flash"))
        elapsed = time.monotonic() - t0
    assert body["status"] == "error" and "rate limited" in body["error"] and "3600" in body["error"]
    assert elapsed < 5 and len([r for r in obs.requests if "body" in r]) == 1


def test_daily_quota_exhaustion_is_not_retried(app_ctx: Any) -> None:
    client, ctx = app_ctx
    app, obs = make_fake_gemini()
    obs.fail_next.append((429, fx.gemini_error(429, "RESOURCE_EXHAUSTED", "Quota exceeded", fx.GEMINI_QUOTA_PER_DAY),
                          {}))
    with LiveServer(app) as srv:
        ctx.providers.upsert(gemini_cfg(srv.url, max_retries=3))
        body = _send(client, _conv(client, "g", "gemini-example-flash"))
    assert body["status"] == "error" and len([r for r in obs.requests if "body" in r]) == 1


def test_a_failing_provider_never_falls_back_to_an_unlisted_one(app_ctx: Any) -> None:
    client, ctx = app_ctx
    app, obs = make_fake_ollama()
    obs.fail_next.append((500, {"error": "boom"}, {}))
    with LiveServer(app) as srv:
        ctx.providers.upsert(ollama_cfg(srv.url, max_retries=0))
        body = _send(client, _conv(client, "o", "example-chat:3b"))   # the simulated provider exists but is not listed
    assert body["status"] == "error" and body["provider_id"] == "o"


def test_cloud_gemini_is_not_eligible_for_private_data(app_ctx: Any) -> None:
    """A cloud Gemini provider approved for public data only must not receive a private conversation."""
    client, ctx = app_ctx
    cfg = ProviderConfig(id="gc", kind="gemini", display_name="gc", locality="cloud", approved_classifications=["public"],
                         config={"api_key_ref": "env:FAKE_GEMINI_KEY", "models": ["gemini-example-flash"]})
    ctx.providers.upsert(cfg)
    pid = client.post("/api/projects", json={"name": "p", "classification": "private"}).json()["id"]
    cid = client.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "gc",
                                                  "model": "gemini-example-flash"}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": "hi", "stream": False})
    assert r.status_code == 409


# --- configuration validation -----------------------------------------------------------------------------
def _cfg(kind: str, locality: str, base_url: str = "", **config: Any) -> ProviderConfig:
    return ProviderConfig(id="x", kind=kind, display_name="x", locality=locality, base_url=base_url, config=config)


@pytest.mark.parametrize(("kind", "locality", "url", "match"), [
    ("gemini", "cloud", "http://generativelanguage.googleapis.com/v1beta", "https"),
    ("gemini", "cloud", "https://169.254.169.254/v1beta", "metadata|link-local"),
    ("gemini", "cloud", "https://user:" + "pw" + "@generativelanguage.googleapis.com/v1beta", "credentials"),
    ("gemini", "cloud", "https://127.0.0.1/v1beta", "internal"),
    ("ollama", "local", "http://metadata.google.internal:11434", "metadata"),
    ("ollama", "local", "http://169.254.169.254:11434", "link-local"),
    ("ollama", "cloud", "http://203.0.113.9:11434", "https"),
])
def test_network_kinds_are_validated_like_every_other_provider(kind: str, locality: str, url: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        validate_provider_config(_cfg(kind, locality, url))


def test_gemini_and_ollama_defaults_and_header_rules() -> None:
    g = validate_provider_config(_cfg("gemini", "cloud"))
    assert g.base_url == "https://generativelanguage.googleapis.com/v1beta"
    o = validate_provider_config(_cfg("ollama", "local"))
    assert o.base_url == "http://127.0.0.1:11434"
    with pytest.raises(ValueError, match="credentials"):
        validate_provider_config(_cfg("gemini", "cloud", extra_headers={"x-goog-api-key": "x"}))
    with pytest.raises(ValueError, match="literal key"):
        validate_provider_config(_cfg("gemini", "cloud", api_key_ref="AIzaSyNOTAREALKEYBUTLOOKSLIKEONE0123456789"))
    with pytest.raises(ValueError, match="models entries"):
        validate_provider_config(_cfg("ollama", "local", models=[7]))


def test_the_shipped_example_providers_can_actually_be_used(app_ctx: Any) -> None:
    """Regression: ``models = ["name"]`` loaded fine and then crashed on first use (AttributeError)."""
    from pathlib import Path

    _, ctx = app_ctx
    root = Path(__file__).resolve().parents[2]
    ids = ctx.providers.load_file(str(root / "configuration" / "providers.toml.example"))
    assert ids
    for pid in ids:
        cfg = ctx.providers.get_config(pid)
        assert cfg is not None
        if cfg.kind in ("openai_compatible", "gemini", "ollama"):
            provider = ctx.providers.get(pid)
            assert provider is not None
            assert [m.id for m in provider.configured_models()] == [m["id"] for m in cfg.models]
            assert isinstance(cfg.default_model, str)
