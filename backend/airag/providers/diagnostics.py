"""Staged provider diagnostics: from "can I reach it" to "did it really generate".

A successful HTTP health check is not proof of working inference, so each stage is reported separately and a later
stage never claims success because an earlier one passed:

``network`` -> ``authentication`` -> ``model_discovery`` -> ``model_availability`` -> ``generation`` ->
``streaming`` -> ``usage_reporting`` -> ``embedding``

Stages that need data leaving the machine for a model to answer (``generation``/``streaming``/``embedding``) run only
when the caller asks for them (a cloud provider may be metered) and send a fixed synthetic prompt, never user data.
Results contain no credentials: messages are assembled from typed error codes and counts, never from request headers.
"""

from __future__ import annotations

import asyncio
import math
import time
from dataclasses import dataclass, field
from typing import Any

from ..aio import wait_for
from .base import ChatRequest, ErrorCode, GenerationParams, ModelInfo, Provider, ProviderError

DIAG_PROMPT = "Count from 1 to 5 using digits separated by spaces and write nothing else."
EMBED_SAMPLES = ["diagnostic sentence one", "a second, different diagnostic sentence"]
STAGES = ("network", "authentication", "model_discovery", "model_availability", "generation", "streaming",
          "usage_reporting", "embedding")


@dataclass
class Step:
    name: str
    status: str            # ok | fail | skipped | info
    detail: str = ""
    ms: float | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name, "status": self.status, "detail": self.detail}
        if self.ms is not None:
            d["ms"] = round(self.ms, 1)
        if self.data:
            d["data"] = self.data
        return d


def _skip(name: str, why: str) -> Step:
    return Step(name, "skipped", why)


async def diagnose(provider: Provider, *, model: str | None = None, generate: bool = False,
                   embed_model: str | None = None, timeout_s: float = 60.0) -> list[Step]:
    """Run the stages in order. Never raises; every failure becomes a ``fail`` step with a typed reason."""
    steps: list[Step] = []
    discover = getattr(provider, "discover_models", None)
    models: list[ModelInfo] = []

    # -- network / authentication / discovery (one request, three questions) -----------------------------------
    if not callable(discover):
        steps += [_skip("network", "this provider kind makes no outbound HTTP request from the server"),
                  _skip("authentication", "not applicable"), _skip("model_discovery", "not applicable")]
        models = provider.configured_models()
        discovered_ok = None
    else:
        t0 = time.monotonic()
        try:
            models = await wait_for(discover(), timeout=min(timeout_s, 30))
            ms = (time.monotonic() - t0) * 1000
            steps.append(Step("network", "ok", "the server answered over HTTP", ms))
            has_key = bool(provider.cfg.config.get("api_key_ref"))
            steps.append(Step("authentication", "ok",
                              "the credential was accepted" if has_key
                              else "no api_key_ref is configured and the server accepted anonymous requests", ms))
            steps.append(Step("model_discovery", "ok", f"{len(models)} model(s) listed", ms,
                              {"models": [m.id for m in models][:20]}))
            discovered_ok = True
        except (ProviderError, TimeoutError) as exc:
            ms = (time.monotonic() - t0) * 1000
            code = exc.code if isinstance(exc, ProviderError) else ErrorCode.TIMEOUT
            reason = exc.message if isinstance(exc, ProviderError) else "discovery timed out"
            if code in (ErrorCode.UNAVAILABLE, ErrorCode.TIMEOUT) and ("discovery failed" in reason
                                                                       or code == ErrorCode.TIMEOUT):
                steps += [Step("network", "fail", f"could not reach the server: {reason}", ms),
                          _skip("authentication", "network unreachable"), _skip("model_discovery", "network unreachable")]
            elif code == ErrorCode.AUTH:
                steps += [Step("network", "ok", "the server answered over HTTP", ms),
                          Step("authentication", "fail", reason, ms),
                          _skip("model_discovery", "authentication failed")]
            else:
                steps += [Step("network", "ok", "the server answered over HTTP", ms),
                          Step("authentication", "info", "no authentication error was reported", ms),
                          Step("model_discovery", "fail", f"{code.value}: {reason}", ms)]
            models = provider.configured_models()
            discovered_ok = False

    # -- model availability --------------------------------------------------------------------------------------
    chosen = model or provider.cfg.default_model or (models[0].id if models else "")
    if not chosen:
        steps.append(_skip("model_availability", "no model id given and none configured"))
    elif discovered_ok:
        listed = {m.id for m in models}
        if chosen in listed:
            info = next(m for m in models if m.id == chosen)
            steps.append(Step("model_availability", "ok", f"{chosen!r} is listed by the server",
                              data={"context_length": info.context_length}))
        else:
            steps.append(Step("model_availability", "fail",
                              f"{chosen!r} is not in the server's model list (some servers serve a single"
                              " model under any name; generation below is the real test)"))
    elif discovered_ok is None:
        steps.append(Step("model_availability", "info", f"{chosen!r} is taken from configuration"))
    else:
        steps.append(_skip("model_availability", "discovery did not succeed"))
    if chosen and (unused := provider.cfg.unused_settings(chosen)):
        steps[-1].detail += (f". Without effect in the entry of this model: {', '.join(unused)[:300]} (known are "
                             f"{', '.join(provider.cfg.MODEL_SETTINGS[1:])}; settings of the server's request belong into generation)")

    # -- generation + streaming + usage (one tiny real request) ------------------------------------------------------
    if not generate:
        for name in ("generation", "streaming", "usage_reporting"):
            steps.append(_skip(name, "not requested (pass generate=true; this sends one tiny synthetic prompt and may"
                                     " count against a provider quota)"))
    elif not chosen:
        for name in ("generation", "streaming", "usage_reporting"):
            steps.append(_skip(name, "no model to test"))
    else:
        steps += await _generation_steps(provider, chosen, timeout_s)

    # -- embeddings ------------------------------------------------------------------------------------------------
    if not embed_model:
        steps.append(_skip("embedding", "no embedding model requested"))
    elif not generate:
        steps.append(_skip("embedding", "not requested (pass generate=true to send two synthetic sentences)"))
    else:
        steps.append(await _embedding_step(provider, embed_model, timeout_s))
    if provider.kind == "simulated":
        # A simulated provider emits canned text: it exercises the application, not a model.
        for st in steps:
            if st.name in ("generation", "streaming", "usage_reporting") and st.status == "ok":
                st.status = "info"
                st.detail = "simulated provider (deterministic text, no model): " + st.detail
    return steps


async def _generation_steps(provider: Provider, model: str, timeout_s: float) -> list[Step]:
    req = ChatRequest(messages=[{"role": "user", "content": DIAG_PROMPT}], model=model,
                      params=GenerationParams(max_tokens=24, temperature=0.0), classification="public",
                      request_id="diagnostic")
    deltas: list[tuple[float, str]] = []
    usage: dict[str, Any] = {}
    finish: str | None = None
    t0 = time.monotonic()
    try:
        async with asyncio.timeout(timeout_s):
            async for ev in provider.stream_chat(req, asyncio.Event()):
                if ev.type == "delta" and ev.text:
                    deltas.append((time.monotonic() - t0, ev.text))
                elif ev.type == "usage" and ev.usage:
                    usage = ev.usage
                elif ev.type == "done":
                    finish = ev.finish_reason
    except ProviderError as exc:
        ms = (time.monotonic() - t0) * 1000
        extra = {"code": exc.code.value, "retryable": exc.retryable}
        if exc.retry_after_s is not None:
            extra["retry_after_s"] = exc.retry_after_s
        return [Step("generation", "fail", f"{exc.code.value}: {exc.message}", ms, extra),
                _skip("streaming", "generation failed"), _skip("usage_reporting", "generation failed")]
    except TimeoutError:
        return [Step("generation", "fail", f"no complete answer within {timeout_s:.0f}s",
                     (time.monotonic() - t0) * 1000),
                _skip("streaming", "generation failed"), _skip("usage_reporting", "generation failed")]
    total_ms = (time.monotonic() - t0) * 1000
    text = "".join(t for _, t in deltas)
    steps = []
    if not text.strip():
        steps.append(Step("generation", "fail", "the stream completed but contained no text", total_ms))
        return steps + [_skip("streaming", "no text"), _skip("usage_reporting", "no text")]
    steps.append(Step("generation", "ok", f"the model answered ({len(text)} characters, finish={finish})", total_ms,
                      {"sample": text[:60]}))
    first_ms = deltas[0][0] * 1000
    if len(deltas) >= 2:
        steps.append(Step("streaming", "ok", f"{len(deltas)} incremental events; first text after {first_ms:.0f} ms",
                          total_ms, {"events": len(deltas), "first_token_ms": round(first_ms, 1)}))
    else:
        steps.append(Step("streaming", "info", "the answer arrived as a single event (too short to tell, or the"
                                               " server/proxy buffers the stream)", total_ms,
                          {"events": len(deltas), "first_token_ms": round(first_ms, 1)}))
    if usage:
        steps.append(Step("usage_reporting", "ok", "the provider reported token usage", data={k: usage[k] for k in usage}))
    else:
        steps.append(Step("usage_reporting", "info", "no usage numbers were reported for this request"))
    return steps


async def _embedding_step(provider: Provider, model: str, timeout_s: float) -> Step:
    t0 = time.monotonic()
    try:
        vecs = await wait_for(provider.embed(EMBED_SAMPLES, model), timeout=timeout_s)
    except ProviderError as exc:
        return Step("embedding", "fail", f"{exc.code.value}: {exc.message}", (time.monotonic() - t0) * 1000)
    except TimeoutError:
        return Step("embedding", "fail", f"no answer within {timeout_s:.0f}s", (time.monotonic() - t0) * 1000)
    ms = (time.monotonic() - t0) * 1000
    dims = {len(v) for v in vecs}
    if len(vecs) != len(EMBED_SAMPLES) or len(dims) != 1 or 0 in dims:
        return Step("embedding", "fail", f"unexpected result: {len(vecs)} vectors with dimensions {sorted(dims)}", ms)
    norm = math.sqrt(sum(x * x for x in vecs[0]))
    if not all(math.isfinite(x) for v in vecs for x in v):
        return Step("embedding", "fail", "the vectors contain non-finite numbers", ms)
    return Step("embedding", "ok", f"{len(vecs)} vectors of {dims.pop()} dimensions", ms,
                {"dimensions": len(vecs[0]), "l2_norm_first": round(norm, 4)})


def summarize(steps: list[Step]) -> dict[str, Any]:
    """``inference_verified`` is true only when a real generation succeeded - not merely when the server answered."""
    by = {s.name: s for s in steps}
    return {
        "reachable": by.get("network", Step("network", "skipped")).status == "ok",
        "authenticated": by.get("authentication", Step("authentication", "skipped")).status == "ok",
        "inference_verified": by.get("generation", Step("generation", "skipped")).status == "ok",
        "streaming_verified": by.get("streaming", Step("streaming", "skipped")).status == "ok",
        "embeddings_verified": by.get("embedding", Step("embedding", "skipped")).status == "ok",
        "failed": [s.name for s in steps if s.status == "fail"],
    }


_MARK = {"ok": "PASS", "fail": "FAIL", "skipped": "skip", "info": "info"}


def format_report(steps: list[Step]) -> str:
    """Plain-text table for terminals and logs (no credentials: see the module docstring)."""
    lines = []
    for st in steps:
        t = f" ({st.ms:.0f} ms)" if st.ms is not None else ""
        lines.append(f"[{_MARK.get(st.status, st.status):>4}] {st.name:<19}{st.detail}{t}")
    sm = summarize(steps)
    lines.append("")
    lines.append(f"reachable={sm['reachable']}  authenticated={sm['authenticated']}  "
                 f"inference_verified={sm['inference_verified']}  streaming_verified={sm['streaming_verified']}  "
                 f"embeddings_verified={sm['embeddings_verified']}")
    if not sm["inference_verified"]:
        lines.append("NOTE: inference is NOT verified (no real generation succeeded). A reachable server or a listed"
                     " model is not proof that it can answer.")
    return "\n".join(lines)
