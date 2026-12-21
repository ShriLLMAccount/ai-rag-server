"""LIVE local tests against a real ``llama-server`` (real pretrained model, real sockets).

Run (see docs/rc3/REAL_INFERENCE_RESULTS.md for how the servers were started)::

    AIRAG_LIVE_LLAMACPP_URL=http://127.0.0.1:18081/v1 AIRAG_LIVE_LLAMACPP_MODEL=<alias> \\
    AIRAG_LIVE_LLAMACPP_KEY_ENV=AIRAG_SMOKE_KEY AIRAG_SMOKE_KEY=... \\
    AIRAG_LIVE_EMBED_URL=http://127.0.0.1:18082/v1 AIRAG_LIVE_EMBED_MODEL=<alias> pytest tests/live -q

These show the adapter works with the real server; they say nothing about large-model quality.
"""

from __future__ import annotations

import asyncio
import math

import pytest

from airag.providers.base import ChatRequest, ErrorCode, GenerationParams, ProviderConfig, ProviderError
from airag.providers.diagnostics import diagnose, summarize
from airag.providers.openai_compatible import OpenAICompatibleProvider

from .conftest import env_or_skip, key_ref

pytestmark = pytest.mark.live


def provider(url: str, model: str, *, key: str | None = None, **cfg: object) -> OpenAICompatibleProvider:
    ref = key_ref("LLAMACPP") if key is None else key
    return OpenAICompatibleProvider(ProviderConfig(
        id="live", kind="openai_compatible", display_name="live", locality="local", base_url=url,
        config={"api_key_ref": ref, "trust_env_proxy": False, "models": [{"id": model}], "max_retries": 0, **cfg}))


def req(content: str, model: str, max_tokens: int = 32) -> ChatRequest:
    return ChatRequest(messages=[{"role": "user", "content": content}], model=model,
                       params=GenerationParams(max_tokens=max_tokens, temperature=0.0))


async def test_real_server_discovery_generation_streaming_usage() -> None:
    url, model = env_or_skip("AIRAG_LIVE_LLAMACPP_URL", "AIRAG_LIVE_LLAMACPP_MODEL")
    p = provider(url, model)
    try:
        steps = await diagnose(p, model=model, generate=True, timeout_s=120)
    finally:
        await p.aclose()
    sm = summarize(steps)
    assert sm["failed"] == [] and sm["inference_verified"] and sm["streaming_verified"]
    assert (await p.discover_models())[0].context_length  # the served context window is discovered


async def test_real_server_context_overflow_is_classified_correctly() -> None:
    url, model = env_or_skip("AIRAG_LIVE_LLAMACPP_URL", "AIRAG_LIVE_LLAMACPP_MODEL")
    p = provider(url, model)
    ctx = (await p.discover_models())[0].context_length or 4096
    try:
        with pytest.raises(ProviderError) as ei:
            [e async for e in p.stream_chat(req("lorem ipsum dolor sit amet " * ctx, model), asyncio.Event())]
    finally:
        await p.aclose()
    assert ei.value.code == ErrorCode.CONTEXT_LENGTH


async def test_real_server_rejects_a_wrong_key() -> None:
    url, model = env_or_skip("AIRAG_LIVE_LLAMACPP_URL", "AIRAG_LIVE_LLAMACPP_MODEL")
    if not key_ref("LLAMACPP"):
        pytest.skip("the local server was started without an API key")
    import os

    os.environ["AIRAG_LIVE_WRONG_KEY"] = "definitely-not-the-key"
    p = provider(url, model, key="env:AIRAG_LIVE_WRONG_KEY")
    try:
        with pytest.raises(ProviderError) as ei:
            [e async for e in p.stream_chat(req("hi", model, 4), asyncio.Event())]
    finally:
        await p.aclose()
    assert ei.value.code == ErrorCode.AUTH


async def test_real_server_stream_can_be_cancelled_quickly() -> None:
    url, model = env_or_skip("AIRAG_LIVE_LLAMACPP_URL", "AIRAG_LIVE_LLAMACPP_MODEL")
    p = provider(url, model)
    cancel = asyncio.Event()
    got = 0
    try:
        with pytest.raises(ProviderError) as ei:
            async for ev in p.stream_chat(req("Write a long story about the sea.", model, 800), cancel):
                got += ev.type == "delta"
                if got == 3:
                    cancel.set()
    finally:
        await p.aclose()
    assert ei.value.code == ErrorCode.CANCELLED and got == 3


async def test_real_embedding_server_returns_consistent_unit_vectors_that_rank_by_meaning() -> None:
    url, model = env_or_skip("AIRAG_LIVE_EMBED_URL", "AIRAG_LIVE_EMBED_MODEL")
    p = provider(url, model, key="")
    try:
        docs = ["search_document: To change your login secret, open Account Settings and choose Update Credentials.",
                "search_document: The cafeteria serves lunch from noon until two o'clock."]
        vecs = await p.embed(docs + ["search_query: How do I reset my password?"], model)
    finally:
        await p.aclose()
    assert len({len(v) for v in vecs}) == 1 and len(vecs[0]) >= 64
    assert all(math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, abs_tol=1e-3) for v in vecs)
    cos = [sum(a * b for a, b in zip(vecs[2], d, strict=True)) for d in vecs[:2]]
    assert cos[0] > cos[1] + 0.1     # the password-reset passage shares no words with the query, yet ranks first
