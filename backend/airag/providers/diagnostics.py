"""Staged provider diagnostics: from "can I reach it" to "did it really generate".

A successful HTTP health check is not proof of working inference, so each stage is reported separately and a later
stage never claims success because an earlier one passed:

``network`` -> ``authentication`` -> ``model_discovery`` -> ``model_availability`` -> ``generation`` ->
``streaming`` -> ``usage_reporting`` -> ``structured_output`` / ``tools`` / ``vision`` / ``cancellation`` -> ``embedding``

The four before the last are optional (``extended``) and cost one request each. They are about what a model does when it is
asked, not about what its server claims; one good answer shows that something works, not how reliably.

Stages that need data leaving the machine for a model to answer (``generation``/``streaming``/``embedding``) run only
when the caller asks for them (a cloud provider may be metered) and send a fixed synthetic prompt, never user data. Away from this
computer they never pick a model by themselves: the first one of a list may be the most expensive.
Results contain no credentials: messages are assembled from typed error codes and counts, never from request headers.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import struct
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..aio import wait_for
from . import costs
from .base import (
    NOT_SENT,
    ChatRequest,
    ErrorCode,
    GenerationParams,
    ModelInfo,
    Provider,
    ProviderError,
    in_words,
    stream_until_cancelled,
)
from .http_common import load_json
from .status import ProviderChecks

DIAG_PROMPT = "Count from 1 to 5 using digits separated by spaces and write nothing else."
EMBED_SAMPLES = ["diagnostic sentence one", "a second, different diagnostic sentence"]
EXTENDED = ("structured_output", "tools", "vision", "cancellation")
STAGES = ("network", "authentication", "model_discovery", "model_availability", "generation", "streaming",
          "usage_reporting", "context", *EXTENDED, "embedding")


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


# What a request can fail with although the provider and the model are able to do what was asked.
_PASSING = {ErrorCode.UNAVAILABLE.value, ErrorCode.TIMEOUT.value, ErrorCode.RATE_LIMITED.value, ErrorCode.CAPACITY.value,
            ErrorCode.CANCELLED.value, ErrorCode.INTERNAL.value}
# Some models think before they answer, and the thoughts count as output. Short answers end long before this.
ANSWER_TOKENS = 1000


class _CutOff(Exception):
    """The answer ended at the limit before it said what was asked for."""


def encode_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A picture of one colour."""
    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\0" + bytes(rgb) * width) * height
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b""))


def _skip(name: str, why: str) -> Step:
    return Step(name, "skipped", why)


async def diagnose(provider: Provider, *, model: str | None = None, generate: bool = False, extended: bool = False,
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
            steps.append(_authentication(provider, ms))
            steps.append(Step("model_discovery", "ok", f"{len(models)} model(s) listed", ms,
                              {"models": [m.id for m in models][:20]}))
            discovered_ok = True
        except (ProviderError, TimeoutError) as exc:
            ms = (time.monotonic() - t0) * 1000
            code = exc.code if isinstance(exc, ProviderError) else ErrorCode.TIMEOUT
            reason = exc.message if isinstance(exc, ProviderError) else "discovery timed out"
            if NOT_SENT in reason:
                steps += [_skip("network", "the server was not asked: there is no usable key"), Step("authentication", "fail", reason),
                          _skip("model_discovery", "no usable key")]
            elif code in (ErrorCode.UNAVAILABLE, ErrorCode.TIMEOUT) and ("discovery failed" in reason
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
                          Step("model_discovery", "fail", in_words(code, reason), ms)]
            models = provider.configured_models()
            discovered_ok = False

    # -- model availability --------------------------------------------------------------------------------------
    chosen = model or provider.cfg.default_model
    if not chosen and (provider.cfg.locality == "local" or provider.kind == "simulated"):
        chosen = next((m.id for m in models if m.id != embed_model and not m.capabilities.get("embeddings")), "")
    if not chosen:
        steps.append(_skip("model_availability", "no model for answers was named"))
    elif discovered_ok:
        info = provider.listed(chosen) or next((m for m in models if m.id == chosen), None)
        if info is not None:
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
        for name in ("generation", "streaming", "usage_reporting", "context"):
            steps.append(_skip(name, "not requested (pass generate=true; this sends one tiny synthetic prompt and may"
                                     " count against a provider quota)"))
    elif not chosen:
        for name in ("generation", "streaming", "usage_reporting", "context"):
            steps.append(_skip(name, "no model for answers was named: choose one from the list. The test does not pick one, because it could"
                                     " cost money" if models and provider.cfg.locality != "local" else "no model for answers to test"))
    else:
        steps += await _generation_steps(provider, chosen, timeout_s)
        steps[-3].data["model"] = chosen
        _settle_authentication(provider, steps, steps[-3])
        steps.append(await _attempt("context", _context_step(provider, chosen), timeout_s) if steps[-3].status == "ok"
                     else _skip("context", "generation failed"))
        if extended:
            why = "a simulated provider has no model to test" if provider.kind == "simulated" else (
                "" if any(s.name == "generation" and s.status == "ok" for s in steps) else "generation failed")
            for name, test in (("structured_output", _schema_step), ("tools", _tools_step), ("vision", _vision_step),
                               ("cancellation", _cancel_step)):
                steps.append(await _attempt(name, test(provider, chosen), timeout_s) if not why else _skip(name, why))

    # -- embeddings ------------------------------------------------------------------------------------------------
    if not embed_model:
        steps.append(_skip("embedding", "no embedding model was named"))
    else:
        steps.append(await _embedding_step(provider, embed_model, timeout_s))
        _settle_authentication(provider, steps, steps[-1])
    if provider.kind == "simulated":
        # A simulated provider emits canned text: it exercises the application, not a model.
        for st in steps:
            if st.name in ("generation", "streaming", "usage_reporting", *EXTENDED) and st.status == "ok":
                st.status = "info"
                st.detail = "simulated provider (deterministic text, no model): " + st.detail
    return steps


def _authentication(provider: Provider, ms: float) -> Step:
    """What the list of models says about the key. Several providers give it to everybody, so that it proves nothing."""
    if not provider.cfg.config.get("api_key_ref"):
        return Step("authentication", "ok" if provider.cfg.locality != "cloud" else "info", "no key is set, and the server gave its list of models"
                    " without one", ms)
    if getattr(provider, "list_needs_key", False):
        return Step("authentication", "ok", "the key was accepted", ms)
    return Step("authentication", "info", "the server gave its list of models, which some give without a valid key too. An answer of a model shows"
                " whether the key is accepted", ms)


def _settle_authentication(provider: Provider, steps: list[Step], result: Step) -> None:
    step = next((s for s in steps if s.name == "authentication"), None)
    if step is None or not provider.cfg.config.get("api_key_ref"):
        return
    if result.data.get("code") == ErrorCode.AUTH.value:
        step.status, step.detail = "fail", result.detail
    elif step.status == "info" and result.status in ("ok", "info") and "code" not in result.data:
        step.status, step.detail = "ok", "the key was accepted: a model has answered"


async def _context_step(provider: Provider, model: str) -> Step:
    """Prompts are built for the context that is configured. The server decides which one there is."""
    assumed = provider.context_window(model)
    real = await provider.loaded_context(model)
    if not real:
        return Step("context", "info", f"the provider does not say how long a prompt may be; {assumed} tokens are assumed")
    data = {"assumed": assumed, "real": real}
    if real >= assumed:
        return Step("context", "ok", f"the server runs the model with {real} tokens; prompts are built for {assumed}", data=data)
    silent = provider.kind == "openai_compatible" and getattr(provider, "is_ollama", False)
    return Step("context", "fail", f"prompts are built for {assumed} tokens, but the server runs the model with only {real}. "
                + ("Through this interface Ollama drops what does not fit without saying so. Use the provider kind 'ollama', or set" if silent
                   else "Longer prompts will be refused. Set") + f" context_length to {real} in the entry of this model", data=data)


async def _generation_steps(provider: Provider, model: str, timeout_s: float) -> list[Step]:
    req = ChatRequest(messages=[{"role": "user", "content": DIAG_PROMPT}], model=model,
                      params=GenerationParams(max_tokens=ANSWER_TOKENS, temperature=0.0), classification="public",
                      request_id="diagnostic", purpose="test")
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
        return [Step("generation", "fail", in_words(exc.code, exc.message), ms, extra),
                _skip("streaming", "generation failed"), _skip("usage_reporting", "generation failed")]
    except TimeoutError:
        return [Step("generation", "fail", f"no complete answer within {timeout_s:.0f}s",
                     (time.monotonic() - t0) * 1000),
                _skip("streaming", "generation failed"), _skip("usage_reporting", "generation failed")]
    total_ms = (time.monotonic() - t0) * 1000
    text = "".join(t for _, t in deltas)
    steps = []
    if not text.strip():
        used = f"{usage['completion_tokens']} tokens" if usage.get("completion_tokens") else "the length that the test allows"
        steps.append(Step("generation", "info", f"the model used up {used} without writing an answer, as models do that think for long."
                                                " Ask it something in a conversation", total_ms) if finish == "length"
                     else Step("generation", "fail", "the stream completed but contained no text", total_ms))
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


async def _attempt(name: str, work: Any, timeout_s: float) -> Step:
    t0 = time.monotonic()
    try:
        step: Step = await wait_for(work, timeout=timeout_s)
    except ProviderError as exc:
        refused = exc.code == ErrorCode.BAD_REQUEST
        step = Step(name, "fail" if refused else "info", in_words(exc.code, exc.message), data={"code": exc.code.value})
    except TimeoutError:
        step = Step(name, "info", f"no complete answer within {timeout_s:.0f}s")
    except _CutOff:
        step = Step(name, "info", "the model used up the length that the test allows before it had answered")
    step.ms = (time.monotonic() - t0) * 1000
    return step


async def _say(provider: Provider, model: str, content: Any, good: Callable[[str], bool], **more: Any) -> bool:
    """Is the answer to ``content`` as it should be?"""
    req = ChatRequest(messages=[{"role": "user", "content": content}], model=model, classification="public", request_id="diagnostic", purpose="test",
                      params=GenerationParams(max_tokens=ANSWER_TOKENS, temperature=0.0), **more)
    text, finish = "", None
    async for ev in provider.stream_chat(req, asyncio.Event()):
        text += ev.text if ev.type == "delta" else ""
        finish = ev.finish_reason or finish
    if good(text):
        return True
    if finish == "length":
        raise _CutOff
    return False


def _json_objects(text: str) -> list[dict[str, Any]]:
    out, i, dec = [], 0, json.JSONDecoder()
    while (i := text.find("{", i)) >= 0:
        try:
            obj, i = dec.raw_decode(text, i)
            out.append(obj)
        except (ValueError, RecursionError):
            i += 1
    return [o for o in out if isinstance(o, dict)]


async def _schema_step(provider: Provider, model: str) -> Step:
    """The question does not mention JSON: only a server that applies the schema answers with it."""
    if not provider.capabilities().structured_output:
        return _skip("structured_output", "this kind of provider cannot be asked for it")
    schema = {"type": "object", "properties": {"city": {"type": "string"}, "letters": {"type": "integer"}},
              "required": ["city", "letters"], "additionalProperties": False}

    def good(text: str) -> bool:
        try:
            obj = load_json(text)
        except ValueError:
            return False
        return isinstance(obj, dict) and set(obj) == {"city", "letters"} and isinstance(obj["city"], str) and isinstance(obj["letters"], int)

    if await _say(provider, model, "What is the capital of France, and how many letters does its name have?", good, response_schema=schema):
        return Step("structured_output", "ok", "the answer followed the schema that was sent with the request")
    return Step("structured_output", "fail", "the server accepted the schema, but the answer does not follow it")


async def _tools_step(provider: Provider, model: str) -> Step:
    if not provider.TOOL_REQUESTS:
        return _skip("tools", "for this kind of provider the functions of the coding agent are described in the text")
    tool = {"type": "function", "function": {"name": "get_temperature", "description": "The present temperature in a city.", "parameters": {
        "type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}

    def good(text: str) -> bool:
        return any(call.get("tool") == "get_temperature" and isinstance(call.get("arguments"), dict) and call["arguments"].get("city")
                   for call in _json_objects(text))

    if await _say(provider, model, "What is the temperature in Oslo right now? Use the function.", good, tools=[tool]):
        return Step("tools", "ok", "the model called the function that was offered (nothing was executed)")
    return Step("tools", "fail", "the model did not call the function that was offered")


async def _vision_step(provider: Provider, model: str) -> Step:
    """A plain red square. A server that ignores images answers as well, but does not know the colour."""
    image = "data:image/png;base64," + base64.b64encode(encode_png(64, 64, (220, 20, 20))).decode()
    if await _say(provider, model, [{"type": "text", "text": "Which single colour fills this picture? Answer with one word."},
                                    {"type": "image_url", "image_url": {"url": image}}], lambda text: "red" in text.lower()):
        return Step("vision", "ok", "the model named the colour of a test picture")
    return Step("vision", "fail", "the request was accepted, but the model did not recognize the test picture")


async def _cancel_step(provider: Provider, model: str) -> Step:
    cancel = asyncio.Event()
    req = ChatRequest(messages=[{"role": "user", "content": "Count from 1 to 500 in words."}], model=model, classification="public",
                      request_id="diagnostic", purpose="test", params=GenerationParams(max_tokens=600, temperature=0.0))
    at = 0.0
    try:
        async for ev in stream_until_cancelled(provider.stream_chat(req, cancel), cancel):
            if ev.type == "delta" and not at:
                at = time.monotonic()
                cancel.set()
    except ProviderError as exc:
        if exc.code != ErrorCode.CANCELLED or not at:
            raise
        ms = (time.monotonic() - at) * 1000
        return Step("cancellation", "ok", f"the connection was closed {ms:.0f} ms after the request to stop; whether the provider stops"
                    " computing or charging then cannot be seen from here")
    return Step("cancellation", "info", "the answer was complete before it could be cancelled")


async def _embedding_step(provider: Provider, model: str, timeout_s: float) -> Step:
    t0 = time.monotonic()
    try:
        with costs.purpose("test"):
            vecs = await wait_for(provider.embed(EMBED_SAMPLES, model), timeout=timeout_s)
    except ProviderError as exc:
        return Step("embedding", "fail", in_words(exc.code, exc.message), (time.monotonic() - t0) * 1000, {"code": exc.code.value})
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


_SUBJECT = {"network": "connection", "model_discovery": "discovery", "generation": "chat", "embedding": "embeddings"}


def remember(checks: ProviderChecks, provider: Provider, steps: list[Step], *, embed_model: str | None = None) -> None:
    """Keep what was tried, so that the interface can say later what is verified. Statements of the server are not kept."""
    model = next((s.data["model"] for s in steps if s.data.get("model")), "")
    for s in steps:
        if s.status not in ("ok", "fail", "info") or provider.kind in ("simulated", "batch_export") or s.name == "model_availability":
            continue
        if s.data.get("code") in _PASSING | {ErrorCode.AUTH.value, ErrorCode.POLICY.value} or s.name == "generation" and s.status == "info":
            continue  # a full queue, a lost connection, a wrong key or a used up quota says nothing about an ability
        subject = _SUBJECT.get(s.name, s.name)
        # Streaming and usage are only observed, they do not fail; a single event proves neither the one nor the other.
        outcome = {"ok": "ok", "fail": "failed"}.get(s.status, "unclear")
        if s.name == "authentication" and not provider.cfg.config.get("api_key_ref"):
            outcome = "unclear"
        checks.note(provider.cfg, subject, outcome, model=embed_model or "" if s.name == "embedding" else model, detail=s.detail)


def summarize(steps: list[Step]) -> dict[str, Any]:
    """``inference_verified`` is true only when a real generation succeeded - not merely when the server answered."""
    by = {s.name: s for s in steps}
    return {
        "reachable": by.get("network", Step("network", "skipped")).status == "ok",
        "authenticated": by.get("authentication", Step("authentication", "skipped")).status == "ok",
        "inference_verified": by.get("generation", Step("generation", "skipped")).status == "ok",
        "streaming_verified": by.get("streaming", Step("streaming", "skipped")).status == "ok",
        "embeddings_verified": by.get("embedding", Step("embedding", "skipped")).status == "ok",
        "extended": {n: by[n].status for n in EXTENDED if n in by},
        # What a model cannot do is no fault of the connection, so it is only listed under ``extended``.
        "failed": [s.name for s in steps if s.status == "fail" and s.name not in EXTENDED],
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
