"""Adapter for OpenAI-compatible chat-completions servers.

Covers (via presets / configuration):

* llama.cpp ``llama-server`` (``/v1/chat/completions``, ``/v1/models``)
* vLLM OpenAI-compatible server
* Ollama (``/v1`` compatibility API, with native ``/api/tags`` discovery)
* LM Studio, LocalAI, text-generation-inference (Messages API)
* OpenRouter (``https://openrouter.ai/api/v1``)
* Google AI Studio / Gemini OpenAI-compatibility endpoint
* OpenAI itself or any other compatible endpoint

Live compatibility with each server is NOT verified in CI; see
``docs/PROVIDER_COMPATIBILITY.md``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import resolve_secret
from ..core import netpolicy
from ..core.redaction import contains_secret
from .base import (
    Capabilities,
    ChatRequest,
    ErrorCode,
    HealthStatus,
    ModelInfo,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
)
from .http_common import (
    MAX_BODY_BYTES,
    MAX_ERROR_BYTES,
    MAX_LINE_BYTES,
    bounded_lines,
    json_error_body,
    looks_like_context_overflow,
    parse_retry_after,
    read_limited,
)

__all__ = ["MAX_BODY_BYTES", "MAX_ERROR_BYTES", "MAX_LINE_BYTES", "PRESETS", "OpenAICompatibleProvider",
           "validate_base_url", "validate_extra_headers"]

log = logging.getLogger("airag.providers")

PRESETS: dict[str, dict[str, Any]] = {
    "llama_cpp": {"base_url": "http://127.0.0.1:8080/v1", "locality": "local"},
    "ollama": {"base_url": "http://127.0.0.1:11434/v1", "locality": "local", "native_tags": True},
    "vllm": {"base_url": "http://127.0.0.1:8000/v1", "locality": "local"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "locality": "cloud"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "locality": "cloud"},
    "openai": {"base_url": "https://api.openai.com/v1", "locality": "cloud"},
}


def validate_base_url(url: str, locality: str) -> str:
    """Validate a provider endpoint.

    Local and private inference servers may live on loopback/private/CGNAT addresses. No provider may point at
    link-local (cloud instance metadata), unspecified or multicast addresses or a metadata host name, and a
    ``cloud`` provider must not point at an internal address or ``localhost``. Host names are not resolved here
    (DNS may change); see docs/SECURITY_MODEL.md for the residual DNS risk of admin-configured URLs.
    """
    p = urlparse(url)
    if p.scheme not in {"http", "https"} or not p.hostname:
        raise ValueError("base_url must be an http(s) URL with a host")
    if p.username or p.password:
        raise ValueError("base_url must not embed credentials; use api_key_ref")
    if locality == "cloud" and p.scheme != "https":
        raise ValueError("cloud providers must use https")
    host = p.hostname.lower().rstrip(".")
    if host in netpolicy.METADATA_HOSTS:
        raise ValueError("base_url must not point at a cloud metadata service")
    ip = netpolicy.parse_host_literal(host)
    if ip is not None:
        if netpolicy.is_link_local_or_unusable(ip):
            raise ValueError("base_url must not use a link-local, unspecified or multicast address")
        if locality == "cloud" and netpolicy.is_internal_address(ip):
            raise ValueError("a cloud provider must not use a loopback, private or otherwise internal address;"
                             " declare it as local or private_remote instead")
    elif locality == "cloud" and (host == "localhost" or host.endswith(".localhost")):
        raise ValueError("a cloud provider must not use localhost; declare it as local instead")
    return url.rstrip("/")


_CREDENTIAL_HEADER = re.compile(
    r"(?i)(^|[-_])(authorization|auth|api[-_]?key|apikey|key|token|secret|password|passwd|cookie|session|credentials?)s?($|[-_])")


def is_credential_header(name: str) -> bool:
    return bool(_CREDENTIAL_HEADER.search(name))


def validate_extra_headers(headers: Any) -> None:
    """``extra_headers`` is for non-secret metadata (e.g. OpenRouter attribution), never credentials."""
    if headers is None:
        return
    if not isinstance(headers, dict) or len(headers) > 16:
        raise ValueError("extra_headers must be an object with at most 16 entries")
    for k, v in headers.items():
        if not isinstance(k, str) or not isinstance(v, str | int | float):
            raise ValueError("extra_headers must map header names to simple values")
        if is_credential_header(k):
            raise ValueError(f"extra_headers must not carry credentials ({k!r}); use api_key_ref instead")
        if contains_secret(str(v)):
            raise ValueError(f"extra_headers value for {k!r} looks like a credential; use api_key_ref instead")
        if any(c in str(k) + str(v) for c in "\r\n\x00"):
            raise ValueError("extra_headers must not contain control characters")


_read_limited = read_limited
_bounded_lines = bounded_lines


def _retry_hint(headers: Any, body: str) -> float | None:
    """Seconds the provider asked us to wait: ``Retry-After`` first, then the body hints some providers use."""
    hint = parse_retry_after(headers.get("retry-after") if headers is not None else None)
    if hint is not None:
        return hint
    err = json_error_body(body) or {}
    meta = err.get("metadata") if isinstance(err.get("metadata"), dict) else {}
    for src in (err, meta):
        for key in ("retry_after", "retry_after_seconds", "retry_after_s"):
            v = src.get(key)
            if isinstance(v, int | float) and not isinstance(v, bool):
                return float(v)
    return None


def _map_status(status: int, body: str, provider_id: str, started: bool = False,
                headers: Any = None) -> ProviderError:
    """Map an HTTP error from any OpenAI-compatible server to a typed error (never raises)."""
    # Only the message: other fields can hold the text the model wrote (``failed_generation``), which a strict answer
    # must not show unchecked.
    err = json_error_body(body)
    snippet = body[:300] if err is None else (
        " ".join(str(err[k]) for k in ("message", "code") if isinstance(err.get(k), str | int))[:300] or "no error message")
    low = body.lower()
    hint = _retry_hint(headers, body)
    if status in (401, 403):
        return ProviderError(ErrorCode.AUTH, f"authentication failed ({status})", provider_id=provider_id)
    if status == 402:
        # OpenRouter and others: out of credits. Never retried, never an invitation to spend money.
        return ProviderError(ErrorCode.POLICY, "provider reports that payment or credits are required (402);"
                             " no request was retried", provider_id=provider_id, retryable=False)
    if status == 429:
        if "insufficient_quota" in low or "billing" in low:
            return ProviderError(ErrorCode.POLICY, f"provider quota exhausted: {snippet}", provider_id=provider_id,
                                 retryable=False)
        return ProviderError(ErrorCode.RATE_LIMITED, f"rate limited: {snippet}", provider_id=provider_id,
                             retry_after_s=hint)
    if status in (400, 413) and looks_like_context_overflow(body):
        return ProviderError(ErrorCode.CONTEXT_LENGTH, f"context length exceeded: {snippet}",
                             provider_id=provider_id)
    if status == 408:
        return ProviderError(ErrorCode.TIMEOUT, "provider reported a request timeout (408)", provider_id=provider_id,
                             started_output=started, retry_after_s=hint)
    if status in (400, 404, 413, 422):
        return ProviderError(ErrorCode.BAD_REQUEST, f"bad request ({status}): {snippet}", provider_id=provider_id)
    if status in (502, 503, 504, 529):
        return ProviderError(ErrorCode.UNAVAILABLE, f"upstream unavailable ({status})", provider_id=provider_id,
                             started_output=started, retry_after_s=hint)
    return ProviderError(ErrorCode.INTERNAL, f"unexpected status {status}: {snippet}", provider_id=provider_id,
                         retryable=status >= 500, started_output=started, retry_after_s=hint)


def _price_is_zero(v: Any) -> bool | None:
    """OpenRouter prices are decimal strings per token; ``None`` when absent or unparsable."""
    try:
        return float(v) == 0.0
    except (TypeError, ValueError):
        return None


def _model_info_from_entry(m: dict[str, Any]) -> ModelInfo | None:
    """Build a ModelInfo from one ``/models`` entry, keeping only what the server really reported."""
    mid = m.get("id")
    if not mid or not isinstance(mid, str):
        return None
    meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
    top = m.get("top_provider") if isinstance(m.get("top_provider"), dict) else {}
    ctx: Any = meta.get("n_ctx") or m.get("context_length") or top.get("context_length") or meta.get("n_ctx_train")
    ctx = ctx if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0 else None
    out_tokens = top.get("max_completion_tokens")
    out_tokens = out_tokens if isinstance(out_tokens, int) and not isinstance(out_tokens, bool) else None
    caps: dict[str, Any] = {}
    arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
    modalities = arch.get("input_modalities")
    if isinstance(modalities, list):
        caps["vision"] = "image" in modalities
    params = m.get("supported_parameters")
    if isinstance(params, list):  # reported by the server; the application does not use these yet
        caps["server_reports_tools"] = "tools" in params
        caps["server_reports_structured_output"] = bool({"response_format", "structured_outputs"} & set(params))
    pricing = m.get("pricing") if isinstance(m.get("pricing"), dict) else None
    free: bool | None = None
    if pricing is not None:
        zeros = [_price_is_zero(pricing.get(k)) for k in ("prompt", "completion")]
        if all(z is not None for z in zeros):
            free = all(zeros)
    return ModelInfo(id=mid, context_length=ctx, capabilities=caps, source="discovered",
                     max_output_tokens=out_tokens, free=free)


class _ToolCalls:
    """Puts the pieces of streamed tool calls together. Bounded; whatever is malformed is passed on as it is and refused by
    the reader of the answer, which also validates every call."""

    MAX_CALLS = 16
    MAX_CHARS = 600_000

    def __init__(self) -> None:
        self.parts: dict[int, dict[str, Any]] = {}
        self.chars = 0

    def add(self, deltas: Any) -> None:
        for d in deltas if isinstance(deltas, list) else []:
            f = d.get("function") if isinstance(d, dict) else None
            if not isinstance(f, dict):
                continue
            i = d.get("index", len(self.parts))
            if not isinstance(i, int) or i not in self.parts and len(self.parts) >= self.MAX_CALLS:
                continue
            p = self.parts.setdefault(i, {"name": "", "arguments": []})
            if isinstance(f.get("name"), str) and not p["name"]:
                p["name"] = f["name"][:100]
            args = f.get("arguments")
            if isinstance(args, dict):   # some servers send an object instead of its text
                args = json.dumps(args)
            if isinstance(args, str) and self.chars + len(args) <= self.MAX_CHARS:
                p["arguments"].append(args)
                self.chars += len(args)

    def text(self) -> str:
        out = []
        for _, p in sorted(self.parts.items()):
            raw = "".join(p["arguments"])
            try:
                args = json.loads(raw or "{}")
            except ValueError:
                args = {"unreadable": raw[:200]}
            out.append(json.dumps({"tool": p["name"], "arguments": args}, ensure_ascii=False))
        return "\n" + "\n".join(out) if out else ""


class OpenAICompatibleProvider(Provider):
    kind = "openai_compatible"
    SCHEMA_REQUESTS = True
    TOOL_REQUESTS = True

    def __init__(self, cfg: ProviderConfig, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(cfg)
        self.base_url = validate_base_url(cfg.base_url, cfg.locality)
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._known: dict[str, ModelInfo] = {}  # last discovery result, by model id
        ignored = [str(k) for k in (cfg.config.get("extra_headers") or {}) if is_credential_header(str(k))]
        if ignored:  # configurations written before credential headers were refused keep working, but visibly
            log.warning("provider %s: extra_headers %s look like credentials and are NOT sent; use api_key_ref"
                        " (Authorization: Bearer) instead", cfg.id, ignored)

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        key = resolve_secret(self.cfg.config.get("api_key_ref") or None)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        for k, v in (self.cfg.config.get("extra_headers") or {}).items():
            # Only non-secret, explicitly configured headers (e.g. OpenRouter attribution).
            if not is_credential_header(str(k)):
                headers[str(k)] = str(v)
        return headers

    def _trust_env(self) -> bool:
        """Use HTTP(S)_PROXY from the environment? Only for cloud providers unless explicitly configured.

        Traffic to local/private inference servers must never be handed to a proxy by default: that would send
        ``local_only`` prompts to whatever the proxy is.
        """
        configured = self.cfg.config.get("trust_env_proxy")
        if configured is None:
            return self.cfg.locality == "cloud"
        return bool(configured)

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(self.cfg.timeout_s, connect=self.cfg.connect_timeout_s),
                transport=self._transport,
                follow_redirects=False,
                trust_env=self._trust_env(),
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.model_discovery = True
        caps.sources["model_discovery"] = "adapter"
        if "usage_reporting" not in caps.sources:
            # Usage is requested with stream_options.include_usage; whether a given server honours it is only
            # known after a real request, so this is the adapter's intent, not a guarantee.
            caps.usage_reporting = bool(self.cfg.config.get("stream_usage", True))
            caps.sources["usage_reporting"] = "adapter"
        return caps

    def context_length_for(self, model: str) -> int | None:
        """Configured context length, else the one the server reported at the last discovery."""
        configured = self.cfg.model_settings(model).get("context_length")
        if isinstance(configured, int) and configured > 0:
            return configured
        known = self._known.get(model)
        return known.context_length if known else None

    def model_vision(self, model: str) -> bool:
        """Image input: configured per model or per provider, else what the server reported for the model."""
        mc = self.cfg.model_settings(model)
        if "vision" in mc or "vision" in (mc.get("capabilities") or {}):
            return bool(mc.get("vision", (mc.get("capabilities") or {}).get("vision")))
        known = self._known.get(model)
        if known and "vision" in known.capabilities:
            return bool(known.capabilities["vision"])
        return bool(self.capabilities().vision)

    async def list_models(self) -> list[ModelInfo]:
        configured = self.configured_models()
        try:
            discovered = await self._discover()
        except ProviderError:
            discovered = []
        known = {m.id for m in configured}
        return configured + [m for m in discovered if m.id not in known]

    @property
    def free_only(self) -> bool:
        return bool(self.cfg.config.get("free_only"))

    def _check_free_only(self, model: str) -> None:
        """``free_only``: never send a request for a model that is not known to be free.

        Known-free means the provider reported zero prompt and completion prices for it at the last discovery, or
        the id carries the ``:free`` suffix OpenRouter uses. An unknown or paid model is refused *before* any
        request is made; there is no automatic substitution of another model.
        """
        if not self.free_only:
            return
        known = self._known.get(model)
        if known is not None and known.free is True:
            return
        if known is None and model.endswith(":free"):
            return
        raise ProviderError(
            ErrorCode.POLICY,
            f"free_only is set and model {model!r} is not known to be free (run a health check to refresh the"
            " model list, or choose a ':free' model); the request was not sent",
            provider_id=self.id, retryable=False)

    async def _get_json(self, url: str) -> tuple[int, Any]:
        """GET with a bounded body. Returns (status, parsed JSON or error text)."""
        try:
            async with self.client.stream("GET", url, headers=self._headers(), timeout=10) as r:
                body = await _read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                           strict=r.status_code == 200, provider_id=self.id)
                status = r.status_code
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"model discovery failed: {type(exc).__name__}",
                                provider_id=self.id) from exc
        if status != 200:
            return status, body.decode("utf-8", "replace")
        try:
            return status, json.loads(body)
        except ValueError as exc:
            raise ProviderError(ErrorCode.INTERNAL, "provider returned malformed JSON", provider_id=self.id) from exc

    async def _discover(self) -> list[ModelInfo]:
        if self.cfg.config.get("native_tags"):
            root = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
            status, data = await self._get_json(f"{root}/api/tags")
            if status == 200 and isinstance(data, dict):
                out = [ModelInfo(id=str(m["name"]), source="discovered")
                       for m in data.get("models", []) if isinstance(m, dict) and m.get("name")]
                self._known.update({m.id: m for m in out})
                return out
        status, data = await self._get_json(f"{self.base_url}/models")
        if status != 200:
            raise _map_status(status, str(data), self.id)
        items = data.get("data", []) if isinstance(data, dict) else []
        out = []
        for m in (items if isinstance(items, list) else [])[:500]:
            info = _model_info_from_entry(m) if isinstance(m, dict) else None
            if info is not None:
                out.append(info)
        self._known = {m.id: m for m in out}
        return out

    async def discover_models(self) -> list[ModelInfo]:
        """Public discovery entry point (raises ``ProviderError``); used by the staged diagnostics."""
        return await self._discover()

    async def health(self) -> HealthStatus:
        t0 = time.monotonic()
        try:
            models = await self._discover()
        except ProviderError as exc:
            return HealthStatus(ok=False, detail=exc.message, latency_ms=(time.monotonic() - t0) * 1000)
        return HealthStatus(ok=True, detail="reachable", latency_ms=(time.monotonic() - t0) * 1000,
                            models=models)

    def _payload(self, req: ChatRequest, stream: bool) -> dict[str, Any]:
        model_settings = self.cfg.model_settings(req.model)
        payload: dict[str, Any] = {
            "model": req.model,
            "messages": req.messages,
            "stream": stream,
            "max_tokens": min(req.params.max_tokens, int(model_settings.get("max_output_tokens", 32768))),
            "temperature": req.params.temperature,
        }
        if req.params.top_p is not None:
            payload["top_p"] = req.params.top_p
        if req.params.stop:
            payload["stop"] = req.params.stop
        if req.params.seed is not None:
            payload["seed"] = req.params.seed
        if stream and self.cfg.config.get("stream_usage", True):
            payload["stream_options"] = {"include_usage": True}
        if req.response_schema:
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "answer", "strict": True, "schema": req.response_schema}}
        if req.tools:
            payload["tools"] = req.tools
        # Model-specific generation settings from configuration (non-secret).
        for k, v in (model_settings.get("generation") or {}).items():
            if self.free_only and k in ("models", "route", "provider", "transforms"):
                continue  # OpenRouter routing fields could substitute a different (paid) model
            payload.setdefault(k, v)
        return payload

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        self._check_free_only(req.model)
        payload = self._payload(req, stream=True)
        started = False
        finished = False  # a finish_reason or [DONE] was seen: the server says the answer is complete
        finish_reason = "stop"
        calls = _ToolCalls() if req.tools or req.described_tools else None
        timeout = req.timeout_s or self.cfg.timeout_s
        try:
            async with self.client.stream(
                "POST", "/chat/completions", json=payload, headers=self._headers(),
                timeout=httpx.Timeout(timeout, connect=self.cfg.connect_timeout_s),
            ) as resp:
                if resp.status_code != 200:
                    body = (await _read_limited(resp, MAX_ERROR_BYTES, strict=False,
                                                provider_id=self.id)).decode("utf-8", "replace")
                    raise _map_status(resp.status_code, body, self.id, headers=resp.headers)
                async for line in _bounded_lines(resp, self.id):
                    if cancel.is_set():
                        raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id,
                                            started_output=started)
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        finished = True
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk, dict) and "error" in chunk:
                        raise self._stream_error(chunk["error"], started)
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("usage"):
                        yield StreamEvent(type="usage", usage=chunk["usage"])
                    for choice in chunk.get("choices", [])[:1]:
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            started = True
                            yield StreamEvent(type="delta", text=text)
                        if calls is not None:
                            calls.add(delta.get("tool_calls"))
                        if choice.get("finish_reason"):
                            # keep reading: a trailing usage chunk may follow
                            finish_reason = str(choice["finish_reason"])
                            finished = True
            if not finished:
                # EOF with neither a finish_reason nor [DONE]: the connection ended early. Reporting this as a
                # completed answer would store a silently truncated (or empty) message as "complete".
                if started:
                    raise ProviderError(ErrorCode.UNAVAILABLE, "the stream ended before the provider finished"
                                        " the answer", provider_id=self.id, retryable=False, started_output=True)
                raise ProviderError(ErrorCode.UNAVAILABLE, "the provider closed the stream without an answer",
                                    provider_id=self.id, retryable=True, started_output=False)
            if finish_reason == "error":  # OpenRouter: the model behind it failed; what arrived is not an answer
                raise ProviderError(ErrorCode.INTERNAL, "the provider reported an error while answering",
                                    provider_id=self.id, retryable=False, started_output=started)
            if finish_reason == "content_filter":  # as for Gemini: a filtered answer is not a complete one
                raise ProviderError(ErrorCode.POLICY, "the provider stopped the answer (content_filter)",
                                    provider_id=self.id, retryable=False, started_output=started)
            if calls is not None and (text := calls.text()):
                yield StreamEvent(type="delta", text=text)
            yield StreamEvent(type="done", finish_reason=finish_reason)
        except ProviderError:
            raise
        except httpx.TimeoutException as exc:
            raise ProviderError(ErrorCode.TIMEOUT, "request timed out", provider_id=self.id,
                                started_output=started) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"connection error: {type(exc).__name__}",
                                provider_id=self.id, started_output=started) from exc

    def _stream_error(self, err: Any, started: bool) -> ProviderError:
        """An error object delivered *inside* a stream (OpenRouter does this): classify it by its own code."""
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        code = err.get("code") if isinstance(err, dict) else None
        if isinstance(code, int) and not isinstance(code, bool) and 400 <= code < 600:
            mapped = _map_status(code, json.dumps({"error": err}, default=str)[:2000], self.id, started)
            mapped.started_output = started
            mapped.retryable = False if started else mapped.retryable
            return mapped
        return ProviderError(ErrorCode.INTERNAL, f"provider error: {str(msg)[:300]}", provider_id=self.id,
                             started_output=started, retryable=False)

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        self._check_free_only(model)   # an embedding model can be paid too
        try:
            async with self.client.stream("POST", "/embeddings", json={"model": model, "input": texts},
                                          headers=self._headers()) as r:
                body = await _read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                           strict=r.status_code == 200, provider_id=self.id)
                status = r.status_code
                hdrs = r.headers
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"embedding request failed: {type(exc).__name__}",
                                provider_id=self.id) from exc
        if status != 200:
            raise _map_status(status, body.decode("utf-8", "replace"), self.id, headers=hdrs)
        try:
            payload = json.loads(body)
            data = sorted(payload.get("data", []), key=lambda d: d.get("index", 0))
            if len(data) != len(texts):
                raise ProviderError(ErrorCode.INTERNAL, "embedding count mismatch", provider_id=self.id)
            return [[float(x) for x in d["embedding"]] for d in data]
        except ProviderError:
            raise
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ProviderError(ErrorCode.INTERNAL, "malformed embeddings response", provider_id=self.id) from exc
