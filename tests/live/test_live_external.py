"""LIVE tests against external services. Disabled unless you provide your own credentials.

**Nothing in this repository has ever been run against these services.** To close that gap, run the operator script
first (``scripts/validate_provider.py``) and then, if you want, these tests::

    AIRAG_LIVE_GEMINI_KEY_ENV=MY_GEMINI_KEY_VAR AIRAG_LIVE_GEMINI_MODEL=<model id> pytest tests/live -k gemini -q
    AIRAG_LIVE_OPENROUTER_KEY_ENV=MY_OR_KEY_VAR AIRAG_LIVE_OPENROUTER_MODEL=<id ending in :free> pytest tests/live -k openrouter
    AIRAG_LIVE_OLLAMA_URL=http://127.0.0.1:11434 AIRAG_LIVE_OLLAMA_MODEL=<model> pytest tests/live -k ollama

Each test sends one tiny synthetic prompt (about 24 output tokens). Cloud free tiers may use submitted prompts to
improve products: these prompts are synthetic. You are responsible for the provider's terms and quotas.
"""

from __future__ import annotations

import pytest

from airag.providers.base import ProviderConfig
from airag.providers.diagnostics import diagnose, summarize
from airag.providers.gemini import GeminiProvider
from airag.providers.ollama import OllamaProvider
from airag.providers.openai_compatible import OpenAICompatibleProvider

from .conftest import env_or_skip, key_ref

pytestmark = pytest.mark.live


async def _verify(p: object, model: str) -> None:
    try:
        steps = await diagnose(p, model=model, generate=True, timeout_s=90)  # type: ignore[arg-type]
    finally:
        await p.aclose()  # type: ignore[attr-defined]
    sm = summarize(steps)
    assert sm["authenticated"], [s.to_dict() for s in steps]
    assert sm["inference_verified"], [s.to_dict() for s in steps]


async def test_gemini_native_live() -> None:
    (model,) = env_or_skip("AIRAG_LIVE_GEMINI_MODEL")
    ref = key_ref("GEMINI")
    if not ref:
        pytest.skip("set AIRAG_LIVE_GEMINI_KEY_ENV to the NAME of an environment variable holding your key")
    p = GeminiProvider(ProviderConfig(id="g", kind="gemini", display_name="g", locality="cloud",
                                      config={"api_key_ref": ref, "models": [{"id": model}], "max_retries": 0}))
    await _verify(p, model)


async def test_openrouter_free_only_live() -> None:
    (model,) = env_or_skip("AIRAG_LIVE_OPENROUTER_MODEL")
    ref = key_ref("OPENROUTER")
    if not ref:
        pytest.skip("set AIRAG_LIVE_OPENROUTER_KEY_ENV to the NAME of an environment variable holding your key")
    assert model.endswith(":free"), "choose a ':free' model; the test enables free_only"
    p = OpenAICompatibleProvider(ProviderConfig(
        id="o", kind="openai_compatible", display_name="o", locality="cloud", base_url="https://openrouter.ai/api/v1",
        config={"api_key_ref": ref, "free_only": True, "models": [{"id": model}], "max_retries": 0}))
    await _verify(p, model)


async def test_ollama_native_live() -> None:
    url, model = env_or_skip("AIRAG_LIVE_OLLAMA_URL", "AIRAG_LIVE_OLLAMA_MODEL")
    p = OllamaProvider(ProviderConfig(id="o", kind="ollama", display_name="o", locality="local", base_url=url,
                                      config={"models": [{"id": model}], "max_retries": 0, "trust_env_proxy": False}))
    await _verify(p, model)
