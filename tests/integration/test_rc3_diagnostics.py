"""Staged provider diagnostics (``providers/diagnostics.py``), the admin endpoint and the operator script.

EVIDENCE LEVEL: loopback fakes (see ``fixtures/fake_providers.py``). The same module was also run once against a
real llama.cpp server (docs/rc3/REAL_INFERENCE_RESULTS.md); that run is not repeatable offline.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from airag.providers.base import ProviderConfig
from airag.providers.diagnostics import diagnose, format_report, summarize
from airag.providers.gemini import GeminiProvider
from airag.providers.ollama import OllamaProvider
from airag.providers.openai_compatible import OpenAICompatibleProvider
from airag.providers.simulated import SimulatedProvider
from fixtures.fake_inference import make_fake_inference
from fixtures.fake_providers import GOOD_KEY, make_fake_gemini, make_fake_ollama
from fixtures.servers import LiveServer, free_port

ROOT = Path(__file__).resolve().parents[2]


def gemini(url: str, **cfg: Any) -> GeminiProvider:
    return GeminiProvider(ProviderConfig(
        id="g", kind="gemini", display_name="g", locality="local", base_url=f"{url}/v1beta",
        config={"api_key_ref": "env:FAKE_GEMINI_KEY", "trust_env_proxy": False,
                "models": [{"id": "gemini-example-flash"}], **cfg}))


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_GEMINI_KEY", GOOD_KEY)


def by_name(steps: list[Any]) -> dict[str, Any]:
    return {s.name: s for s in steps}


async def test_full_success_distinguishes_every_stage() -> None:
    app, _ = make_fake_gemini(words=5)
    with LiveServer(app) as srv:
        p = gemini(srv.url)
        try:
            steps = by_name(await diagnose(p, model="gemini-example-flash", generate=True,
                                           embed_model="embedding-example"))
        finally:
            await p.aclose()
    assert {n: s.status for n, s in steps.items()} == {
        "network": "ok", "authentication": "ok", "model_discovery": "ok", "model_availability": "ok",
        "generation": "ok", "streaming": "ok", "usage_reporting": "ok", "context": "ok", "embedding": "ok"}
    assert steps["model_availability"].data["context_length"] == 1048576
    assert steps["embedding"].data["dimensions"] == 2


async def test_without_generate_no_generation_request_is_made_and_inference_is_not_claimed() -> None:
    app, obs = make_fake_gemini()
    with LiveServer(app) as srv:
        p = gemini(srv.url)
        try:
            steps = await diagnose(p, model="gemini-example-flash")
        finally:
            await p.aclose()
    sm = summarize(steps)
    assert sm["reachable"] and sm["authenticated"] and not sm["inference_verified"]
    assert not any("body" in r for r in obs.requests)          # only discovery GETs
    assert "NOT verified" in format_report(steps)
    assert by_name(steps)["generation"].status == "skipped"


async def test_wrong_key_fails_authentication_and_skips_everything_after_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_GEMINI_KEY", "wrong-key-value")
    app, obs = make_fake_gemini()
    with LiveServer(app) as srv:
        p = gemini(srv.url)
        try:
            steps = by_name(await diagnose(p, model="gemini-example-flash", generate=True))
        finally:
            await p.aclose()
    assert steps["network"].status == "ok" and steps["authentication"].status == "fail"
    assert steps["model_discovery"].status == "skipped"
    assert steps["model_availability"].status in ("ok", "skipped", "info")   # from configuration only
    assert "wrong-key-value" not in json.dumps([s.to_dict() for s in steps.values()])


async def test_unreachable_server_is_a_network_failure_not_an_auth_failure() -> None:
    p = gemini(f"http://127.0.0.1:{free_port()}")
    try:
        steps = by_name(await diagnose(p, model="gemini-example-flash", generate=True))
    finally:
        await p.aclose()
    assert steps["network"].status == "fail" and steps["authentication"].status == "skipped"
    assert steps["generation"].status == "fail"          # the attempt was made and failed, not claimed
    assert not summarize(list(steps.values()))["inference_verified"]


async def test_listed_but_unable_to_generate_is_not_reported_as_working() -> None:
    app, obs = make_fake_ollama()
    obs.fail_next.append((500, {"error": "model requires more system memory (12.0 GiB) than is available (8.0 GiB)"},
                          {}))
    with LiveServer(app) as srv:
        p = OllamaProvider(ProviderConfig(id="o", kind="ollama", display_name="o", locality="local",
                                          base_url=srv.url, config={"trust_env_proxy": False}))
        try:
            steps = by_name(await diagnose(p, model="example-chat:3b", generate=True))
        finally:
            await p.aclose()
    assert steps["model_discovery"].status == "ok" and steps["model_availability"].status == "ok"
    assert steps["generation"].status == "fail" and "capacity" in steps["generation"].detail
    assert summarize(list(steps.values()))["failed"] == ["generation"]


async def test_unlisted_model_is_reported_but_generation_is_the_real_test() -> None:
    app, _ = make_fake_ollama()
    with LiveServer(app) as srv:
        p = OllamaProvider(ProviderConfig(id="o", kind="ollama", display_name="o", locality="local",
                                          base_url=srv.url, config={"trust_env_proxy": False}))
        try:
            steps = by_name(await diagnose(p, model="not-listed", generate=True))
        finally:
            await p.aclose()
    assert steps["model_availability"].status == "fail"
    # Ollama may pass a model on to ollama.com, so one that it does not list is not used.
    assert steps["generation"].status == "fail" and "The request was not sent" in steps["generation"].detail

    with LiveServer(make_fake_inference()) as srv:  # other servers answer whatever the model is called
        p = OpenAICompatibleProvider(ProviderConfig(id="l", kind="openai_compatible", display_name="l", locality="local",
                                                    base_url=f"{srv.url}/v1", config={"trust_env_proxy": False}))
        try:
            steps = by_name(await diagnose(p, model="not-listed", generate=True))
        finally:
            await p.aclose()
    assert steps["model_availability"].status == "fail"
    assert steps["generation"].status == "ok"


async def test_settings_of_a_model_that_nothing_reads_are_named() -> None:
    def simulated(entry: dict[str, Any]) -> SimulatedProvider:
        return SimulatedProvider(ProviderConfig(id="s", kind="simulated", display_name="s", locality="local", config={"models": [entry]}))

    good = {"id": "m", "context_length": 4096, "max_output_tokens": 100, "native_tools": False, "generation": {"top_k": 1}}
    step = by_name(await diagnose(simulated(good)))["model_availability"]
    assert "Without effect" not in step.detail
    step = by_name(await diagnose(simulated({"id": "m", "context_window": 4096, "top_k": 1})))["model_availability"]
    assert step.status == "info" and "Without effect in the entry of this model: context_window, top_k (known are" in step.detail


async def test_provider_without_http_discovery_is_skipped_not_failed() -> None:
    p = SimulatedProvider(ProviderConfig(id="s", kind="simulated", display_name="s", locality="local",
                                         config={"models": [{"id": "sim-echo"}], "token_delay_ms": 0}))
    steps = by_name(await diagnose(p, generate=True))
    assert steps["network"].status == "skipped"
    # canned text is not inference: it must never be reported as a verified generation
    assert steps["generation"].status == "info" and "no model" in steps["generation"].detail
    assert summarize(list(steps.values()))["inference_verified"] is False


# --- admin API ---------------------------------------------------------------------------------------------
def test_diagnose_endpoint_is_admin_only_audited_and_leaks_no_key(app_ctx: Any) -> None:
    client, ctx = app_ctx
    app, obs = make_fake_gemini()
    with LiveServer(app) as srv:
        ctx.providers.upsert(ProviderConfig(
            id="g", kind="gemini", display_name="g", locality="local", base_url=f"{srv.url}/v1beta",
            approved_classifications=["public"],
            config={"api_key_ref": "env:FAKE_GEMINI_KEY", "trust_env_proxy": False,
                    "models": [{"id": "gemini-example-flash"}]}))
        r = client.post("/api/providers/g/diagnose", json={"generate": True})
        assert r.status_code == 200
        body = r.json()
        assert body["summary"]["inference_verified"] and body["capability_report"]["tools"]["supported"] is False
        assert GOOD_KEY not in r.text
        assert ctx.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'provider_diagnosed'", (), 0) == 1
        # default: no generation request
        before = len([x for x in obs.requests if "body" in x])
        r2 = client.post("/api/providers/g/diagnose")
        assert r2.status_code == 200 and not r2.json()["summary"]["inference_verified"]
        assert len([x for x in obs.requests if "body" in x]) == before
    assert client.post("/api/providers/nope/diagnose").status_code == 404
    ctx.auth.create_user("bob", "another-synthetic-password-1", is_admin=False)
    client.post("/api/auth/logout")
    from conftest import login
    login(client, "bob", "another-synthetic-password-1")
    assert client.post("/api/providers/g/diagnose").status_code == 403


def test_provider_listing_exposes_a_capability_report_without_credentials(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.providers.upsert(ProviderConfig(
        id="g", kind="gemini", display_name="g", locality="cloud", approved_classifications=["public"],
        config={"api_key_ref": "env:FAKE_GEMINI_KEY", "models": ["gemini-example-flash"]}))
    out = client.get("/api/providers")
    assert GOOD_KEY not in out.text
    g = next(p for p in out.json() if p["id"] == "g")
    rep = g["capability_report"]
    assert rep["tools"]["source"] == "not_implemented" and rep["usage_reporting"]["supported"] is True
    assert g["config"]["api_key_ref"] == "env:FAKE_GEMINI_KEY"      # a reference, never the key itself


# --- operator script -----------------------------------------------------------------------------------------
def test_validate_provider_script_end_to_end_against_a_loopback_server(monkeypatch: pytest.MonkeyPatch) -> None:
    app, _ = make_fake_ollama()
    with LiveServer(app) as srv:
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_provider.py"), "--kind", "ollama",
                            "--locality", "local", "--base-url", srv.url, "--model", "example-chat:3b",
                            "--generate", "--json"], capture_output=True, text=True, timeout=60,
                           env={"PATH": "/usr/bin:/bin", "NO_PROXY": "*"}, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["summary"]["inference_verified"] is True and out["summary"]["failed"] == []


def test_validate_provider_script_refuses_a_missing_key_and_bad_urls() -> None:
    env = {"PATH": "/usr/bin:/bin"}
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_provider.py"), "--kind", "gemini",
                        "--locality", "cloud", "--api-key-env", "NO_SUCH_VARIABLE_SET"], capture_output=True,
                       text=True, timeout=60, env=env, check=False)
    assert r.returncode == 2 and "NO_SUCH_VARIABLE_SET" in r.stderr
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_provider.py"), "--kind", "gemini",
                        "--locality", "cloud", "--base-url", "http://169.254.169.254/x"], capture_output=True,
                       text=True, timeout=60, env=env, check=False)
    assert r.returncode == 2 and "invalid provider settings" in r.stderr


def test_fixtures_are_labelled_with_their_provenance() -> None:
    doc = (ROOT / "tests" / "fixtures" / "provider_protocols.py").read_text().lower()
    assert "captured from a real" in doc and "not captured from the live services" in doc
