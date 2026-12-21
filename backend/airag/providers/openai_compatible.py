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


# Remote systems are not trusted to bound their own responses.
MAX_LINE_BYTES = 4 * 1024 * 1024       # one SSE line
MAX_ERROR_BYTES = 64 * 1024            # error bodies (only a snippet is ever used)
MAX_BODY_BYTES = 16 * 1024 * 1024      # discovery / embedding responses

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


async def _read_limited(resp: httpx.Response, limit: int, *, strict: bool, provider_id: str) -> bytes:
    """Read at most ``limit`` bytes of a response body (error out if ``strict``, else truncate)."""
    buf = bytearray()
    async for chunk in resp.aiter_bytes():
        buf += chunk
        if len(buf) > limit:
            if strict:
                raise ProviderError(ErrorCode.INTERNAL, "provider response exceeds the size limit",
                                    provider_id=provider_id)
            del buf[limit:]
            break
    return bytes(buf)


async def _bounded_lines(resp: httpx.Response, provider_id: str) -> AsyncIterator[str]:
    """Like ``aiter_lines`` but a line longer than MAX_LINE_BYTES is a protocol error, not unbounded memory."""
    buf = bytearray()
    scanned = 0
    async for chunk in resp.aiter_bytes():
        buf += chunk
        while True:
            i = buf.find(b"\n", scanned)
            if i < 0:
                scanned = len(buf)
                break
            line = bytes(buf[:i])
            del buf[:i + 1]
            scanned = 0
            yield line.decode("utf-8", "replace").rstrip("\r")
        if len(buf) > MAX_LINE_BYTES:
            raise ProviderError(ErrorCode.INTERNAL, "provider sent an oversized stream line",
                                provider_id=provider_id, retryable=False, started_output=True)
    if buf:
        yield bytes(buf).decode("utf-8", "replace").rstrip("\r")


def _map_status(status: int, body: str, provider_id: str, started: bool = False) -> ProviderError:
    snippet = body[:300]
    if status in (401, 403):
        return ProviderError(ErrorCode.AUTH, f"authentication failed ({status})", provider_id=provider_id)
    if status == 429:
        return ProviderError(ErrorCode.RATE_LIMITED, f"rate limited: {snippet}", provider_id=provider_id)
    if status == 400 and ("context" in body.lower() and "length" in body.lower()):
        return ProviderError(ErrorCode.CONTEXT_LENGTH, f"context length exceeded: {snippet}", provider_id=provider_id)
    if status in (400, 404, 422):
        return ProviderError(ErrorCode.BAD_REQUEST, f"bad request ({status}): {snippet}", provider_id=provider_id)
    if status in (502, 503, 504):
        return ProviderError(ErrorCode.UNAVAILABLE, f"upstream unavailable ({status})", provider_id=provider_id,
                             started_output=started)
    return ProviderError(ErrorCode.INTERNAL, f"unexpected status {status}: {snippet}", provider_id=provider_id,
                         retryable=status >= 500, started_output=started)


class OpenAICompatibleProvider(Provider):
    kind = "openai_compatible"

    def __init__(self, cfg: ProviderConfig, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(cfg)
        self.base_url = validate_base_url(cfg.base_url, cfg.locality)
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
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
        return caps

    async def list_models(self) -> list[ModelInfo]:
        configured = self.configured_models()
        try:
            discovered = await self._discover()
        except ProviderError:
            discovered = []
        known = {m.id for m in configured}
        return configured + [m for m in discovered if m.id not in known]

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
                return [ModelInfo(id=str(m["name"]), source="discovered")
                        for m in data.get("models", []) if isinstance(m, dict) and m.get("name")]
        status, data = await self._get_json(f"{self.base_url}/models")
        if status != 200:
            raise _map_status(status, str(data), self.id)
        items = data.get("data", []) if isinstance(data, dict) else []
        out = []
        for m in (items if isinstance(items, list) else [])[:500]:
            mid = m.get("id") if isinstance(m, dict) else None
            if mid:
                ctx_len = m.get("context_length")
                out.append(ModelInfo(id=str(mid), context_length=ctx_len if isinstance(ctx_len, int) else None,
                                     source="discovered"))
        return out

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
        # Model-specific generation settings from configuration (non-secret).
        for k, v in (model_settings.get("generation") or {}).items():
            payload.setdefault(k, v)
        return payload

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        payload = self._payload(req, stream=True)
        started = False
        finished = False  # a finish_reason or [DONE] was seen: the server says the answer is complete
        finish_reason = "stop"
        timeout = req.timeout_s or self.cfg.timeout_s
        try:
            async with self.client.stream(
                "POST", "/chat/completions", json=payload, headers=self._headers(),
                timeout=httpx.Timeout(timeout, connect=self.cfg.connect_timeout_s),
            ) as resp:
                if resp.status_code != 200:
                    body = (await _read_limited(resp, MAX_ERROR_BYTES, strict=False,
                                                provider_id=self.id)).decode("utf-8", "replace")
                    raise _map_status(resp.status_code, body, self.id)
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
                    if "error" in chunk:
                        err = chunk["error"]
                        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                        raise ProviderError(ErrorCode.INTERNAL, f"provider error: {msg[:300]}",
                                            provider_id=self.id, started_output=started, retryable=False)
                    if chunk.get("usage"):
                        yield StreamEvent(type="usage", usage=chunk["usage"])
                    for choice in chunk.get("choices", [])[:1]:
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            started = True
                            yield StreamEvent(type="delta", text=text)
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
            yield StreamEvent(type="done", finish_reason=finish_reason)
        except ProviderError:
            raise
        except httpx.TimeoutException as exc:
            raise ProviderError(ErrorCode.TIMEOUT, "request timed out", provider_id=self.id,
                                started_output=started) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"connection error: {type(exc).__name__}",
                                provider_id=self.id, started_output=started) from exc

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        try:
            async with self.client.stream("POST", "/embeddings", json={"model": model, "input": texts},
                                          headers=self._headers()) as r:
                body = await _read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                           strict=r.status_code == 200, provider_id=self.id)
                status = r.status_code
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"embedding request failed: {type(exc).__name__}",
                                provider_id=self.id) from exc
        if status != 200:
            raise _map_status(status, body.decode("utf-8", "replace"), self.id)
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
