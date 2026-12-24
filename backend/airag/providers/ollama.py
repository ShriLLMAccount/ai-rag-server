"""Native Ollama API adapter (``/api/chat``, ``/api/tags``, ``/api/show``, ``/api/embed``).

Why native instead of Ollama's OpenAI-compatible ``/v1``: the compatibility layer cannot set the context window
(``num_ctx``). Ollama then silently truncates a prompt that is longer than its default window, which for retrieval-
augmented prompts means the retrieved sources are dropped without any error. The native API accepts ``options.num_ctx``.

EVIDENCE LEVEL: field names were compared with the request and response types of the official ``ollama`` 0.6.5 Python
package. The Ollama binary could not be obtained in the development environment (``ollama.com`` is blocked), so **no live Ollama
request has ever been made**; tests use fixtures (mocked and loopback). ``scripts/validate_provider.py`` lets an
operator run the staged checks against a real Ollama.

Ollama has no built-in authentication. If it sits behind a reverse proxy that requires a bearer token, set
``api_key_ref``; otherwise keep it on loopback or a private network (``locality`` ``local`` / ``private_remote``).
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..config import resolve_secret
from .base import Capabilities, ChatRequest, ErrorCode, ModelInfo, ProviderConfig, ProviderError, StreamEvent
from .http_common import (
    MAX_BODY_BYTES,
    MAX_ERROR_BYTES,
    bounded_lines,
    json_error_body,
    looks_like_context_overflow,
    parse_retry_after,
    read_limited,
)
from .openai_compatible import OpenAICompatibleProvider, _ToolCalls

DEFAULT_BASE_URL = "http://127.0.0.1:11434"
_DATA_URL = re.compile(r"^data:image/[a-z0-9.+-]+;base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)


def map_ollama_error(status: int, body: str, provider_id: str, *, started: bool = False,
                     headers: Any = None) -> ProviderError:
    err = json_error_body(body) or {}
    message = str(err.get("message") or body[:300])[:300]
    low = message.lower()
    retry = parse_retry_after(headers.get("retry-after") if headers is not None else None)
    if status in (401, 403):
        return ProviderError(ErrorCode.AUTH, f"authentication failed ({status})", provider_id=provider_id)
    if status == 404:
        return ProviderError(ErrorCode.BAD_REQUEST, f"model not found (pull it first): {message}",
                             provider_id=provider_id)
    if status == 429:
        return ProviderError(ErrorCode.RATE_LIMITED, f"rate limited: {message}", provider_id=provider_id,
                             retry_after_s=retry)
    if "requires more system memory" in low or "out of memory" in low:
        return ProviderError(ErrorCode.CAPACITY, f"the server cannot load the model: {message}",
                             provider_id=provider_id, retryable=False)
    if "server busy" in low or "maximum pending requests" in low:
        return ProviderError(ErrorCode.CAPACITY, f"server busy: {message}", provider_id=provider_id,
                             started_output=started, retry_after_s=retry)
    if status == 400 and looks_like_context_overflow(message):
        return ProviderError(ErrorCode.CONTEXT_LENGTH, f"context length exceeded: {message}", provider_id=provider_id)
    if status in (400, 405, 413, 422):
        return ProviderError(ErrorCode.BAD_REQUEST, f"bad request ({status}): {message}", provider_id=provider_id)
    if status in (502, 503, 504):
        return ProviderError(ErrorCode.UNAVAILABLE, f"upstream unavailable ({status})", provider_id=provider_id,
                             started_output=started, retry_after_s=retry)
    return ProviderError(ErrorCode.INTERNAL, f"unexpected status {status}: {message[:200]}", provider_id=provider_id,
                         retryable=status >= 500, started_output=started, retry_after_s=retry)


def to_ollama_messages(messages: list[dict[str, Any]], provider_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        content = m.get("content")
        images: list[str] = []
        if isinstance(content, list):
            texts: list[str] = []
            for p in content:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text":
                    texts.append(str(p.get("text", "")))
                elif p.get("type") == "image_url":
                    mt = _DATA_URL.match(str((p.get("image_url") or {}).get("url", "")))
                    if not mt:
                        raise ProviderError(ErrorCode.BAD_REQUEST, "images must be inline data: URLs",
                                            provider_id=provider_id)
                    images.append(re.sub(r"\s+", "", mt.group(1)))
            content = "\n".join(t for t in texts if t)
        msg: dict[str, Any] = {"role": m.get("role", "user"), "content": str(content or "")}
        if images:
            msg["images"] = images
        out.append(msg)
    return out


class OllamaProvider(OpenAICompatibleProvider):
    """Ollama via its native API. ``base_url`` is the server root (a trailing ``/v1`` is tolerated and removed)."""

    kind = "ollama"
    TOOL_REQUESTS = False   # its own request format; tools are described in the text

    def __init__(self, cfg: ProviderConfig, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not cfg.base_url:
            cfg.base_url = DEFAULT_BASE_URL
        super().__init__(cfg, transport=transport)
        if self.base_url.endswith("/v1"):
            self.base_url = self.base_url[:-3]

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        key = resolve_secret(self.cfg.config.get("api_key_ref") or None)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.usage_reporting = True  # prompt_eval_count / eval_count arrive in the final chunk
        caps.sources["usage_reporting"] = "adapter"
        return caps

    def context_window(self, model: str) -> int:
        """The window requested with ``num_ctx``. A model's *trained* length (``/api/show``) only caps it: loading a
        128k window because the model could do it would exhaust the memory of a personal computer."""
        ms = self.cfg.model_settings(model)
        for v in (ms.get("num_ctx"), (ms.get("generation") or {}).get("num_ctx"), ms.get("context_length"),
                  self.cfg.config.get("num_ctx")):
            if isinstance(v, int) and not isinstance(v, bool) and v > 0:
                return v
        default = self.capabilities().max_context
        known = self._known.get(model)
        return min(default, known.context_length) if known and known.context_length else default

    # -- discovery ------------------------------------------------------------------
    async def _discover(self) -> list[ModelInfo]:
        status, data = await self._get_json(f"{self.base_url}/api/tags")
        if status != 200:
            raise map_ollama_error(status, str(data), self.id)
        out: list[ModelInfo] = []
        for m in (data.get("models", []) if isinstance(data, dict) else [])[:500]:
            name = m.get("name") or m.get("model") if isinstance(m, dict) else None
            if not isinstance(name, str) or not name:
                continue
            det = m.get("details") if isinstance(m.get("details"), dict) else {}
            out.append(ModelInfo(id=name, source="discovered",
                                 capabilities={k: det[k] for k in ("family", "parameter_size", "quantization_level")
                                               if isinstance(det.get(k), str)}))
        self._known = {m.id: m for m in out}
        return out

    async def show(self, model: str) -> dict[str, Any]:
        """``/api/show``: trained context length and (on recent servers) the model's capability list."""
        try:
            async with self.client.stream("POST", f"{self.base_url}/api/show", json={"model": model},
                                          headers=self._headers(), timeout=15) as r:
                body = await read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                          strict=r.status_code == 200, provider_id=self.id)
                status = r.status_code
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"model lookup failed: {type(exc).__name__}",
                                provider_id=self.id) from exc
        if status != 200:
            raise map_ollama_error(status, body.decode("utf-8", "replace"), self.id)
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise ProviderError(ErrorCode.INTERNAL, "provider returned malformed JSON", provider_id=self.id) from exc
        info = data.get("model_info") if isinstance(data, dict) and isinstance(data.get("model_info"), dict) else {}
        ctx = next((v for k, v in info.items() if k.endswith(".context_length") and isinstance(v, int)), None)
        caps = [c for c in (data.get("capabilities") or []) if isinstance(c, str)] if isinstance(data, dict) else []
        res = {"context_length": ctx, "capabilities": caps}
        known = self._known.get(model)
        if known is not None:
            known.context_length = ctx if known.context_length is None else known.context_length
            if caps:
                known.capabilities["vision"] = "vision" in caps
                known.capabilities["embeddings"] = "embedding" in caps
                known.capabilities["server_reports_tools"] = "tools" in caps
        return res

    # -- generation -----------------------------------------------------------------
    def _options(self, req: ChatRequest) -> dict[str, Any]:
        ms = self.cfg.model_settings(req.model)
        opts: dict[str, Any] = {"num_predict": min(req.params.max_tokens, int(ms.get("max_output_tokens", 32768))),
                                "temperature": req.params.temperature}
        # The context window is the whole point of the native API: always send the one the prompt was built for, so
        # the server never silently truncates a long (retrieval-augmented) prompt to its own default.
        opts["num_ctx"] = self.context_window(req.model)
        if req.params.top_p is not None:
            opts["top_p"] = req.params.top_p
        if req.params.stop:
            opts["stop"] = req.params.stop
        if req.params.seed is not None:
            opts["seed"] = req.params.seed
        for k, v in (ms.get("generation") or {}).items():
            if k != "think":
                opts.setdefault(k, v)
        return opts

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        payload: dict[str, Any] = {"model": req.model, "messages": to_ollama_messages(req.messages, self.id),
                                   "stream": True, "options": self._options(req)}
        if self.cfg.config.get("keep_alive") is not None:
            payload["keep_alive"] = self.cfg.config["keep_alive"]
        think = (self.cfg.model_settings(req.model).get("generation") or {}).get("think")
        if think is not None:  # not one of the "options": a separate field of the request
            payload["think"] = think
        if req.response_schema:
            payload["format"] = req.response_schema
        started = finished = False
        finish_reason = "stop"
        calls = _ToolCalls()
        usage: dict[str, Any] = {}
        timeout = req.timeout_s or self.cfg.timeout_s
        try:
            async with self.client.stream(
                "POST", f"{self.base_url}/api/chat", json=payload, headers=self._headers(),
                timeout=httpx.Timeout(timeout, connect=self.cfg.connect_timeout_s),
            ) as resp:
                if resp.status_code != 200:
                    body = (await read_limited(resp, MAX_ERROR_BYTES, strict=False,
                                               provider_id=self.id)).decode("utf-8", "replace")
                    raise map_ollama_error(resp.status_code, body, self.id, headers=resp.headers)
                async for line in bounded_lines(resp, self.id):
                    if cancel.is_set():
                        raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id,
                                            started_output=started)
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if "error" in chunk:  # delivered with HTTP 200 once streaming has begun
                        raise map_ollama_error(500, json.dumps(chunk), self.id, started=started)
                    text = (chunk.get("message") or {}).get("content")
                    if isinstance(text, str) and text:
                        started = True
                        yield StreamEvent(type="delta", text=text)
                    if req.described_tools:
                        calls.add((chunk.get("message") or {}).get("tool_calls"))
                    if chunk.get("done") is True:
                        finished = True
                        finish_reason = str(chunk.get("done_reason") or "stop")
                        pe, ev = chunk.get("prompt_eval_count"), chunk.get("eval_count")
                        if isinstance(pe, int) and isinstance(ev, int):
                            usage = {"prompt_tokens": pe, "completion_tokens": ev, "total_tokens": pe + ev}
                        break
            if not finished:
                if started:
                    raise ProviderError(ErrorCode.UNAVAILABLE, "the stream ended before the provider finished"
                                        " the answer", provider_id=self.id, retryable=False, started_output=True)
                raise ProviderError(ErrorCode.UNAVAILABLE, "the provider closed the stream without an answer",
                                    provider_id=self.id, retryable=True, started_output=False)
            if usage:
                yield StreamEvent(type="usage", usage=usage)
            if text := calls.text():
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

    # -- embeddings ---------------------------------------------------------------------
    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        try:
            async with self.client.stream("POST", f"{self.base_url}/api/embed",
                                          json={"model": model, "input": texts}, headers=self._headers()) as r:
                body = await read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                          strict=r.status_code == 200, provider_id=self.id)
                status, hdrs = r.status_code, r.headers
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"embedding request failed: {type(exc).__name__}",
                                provider_id=self.id) from exc
        if status != 200:
            raise map_ollama_error(status, body.decode("utf-8", "replace"), self.id, headers=hdrs)
        try:
            items = json.loads(body)["embeddings"]
            if len(items) != len(texts):
                raise ProviderError(ErrorCode.INTERNAL, "embedding count mismatch", provider_id=self.id)
            return [[float(x) for x in it] for it in items]
        except ProviderError:
            raise
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ProviderError(ErrorCode.INTERNAL, "malformed embeddings response", provider_id=self.id) from exc
