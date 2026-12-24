"""Native Google AI Studio / Gemini API adapter (``generativelanguage.googleapis.com``, ``v1beta``).

Why a native adapter next to the OpenAI-compatibility endpoint: the native API has real system instructions,
model discovery with token limits, usage metadata, structured safety/finish reasons and ``RetryInfo`` in rate-limit
errors, none of which the compatibility layer reports faithfully.

EVIDENCE LEVEL: field names, methods and finish reasons were compared with Google's published API description
(discovery document of ``generativelanguage`` ``v1beta``, revision 20261221) and with the requests the official
``google-genai`` 3.12.0 package builds. No API key was available, so **no live Gemini request has ever been made**. Tests use fixtures of that shape (mocked / loopback);
``scripts/validate_provider.py`` lets an operator run the same checks against the real service. Model names,
free-tier availability and quotas change: nothing here hard-codes a model as available.

Security notes: the API key travels only in the ``x-goog-api-key`` header (never in the URL, so it cannot leak
through logs or redirects); redirects are never followed; image parts accept ``data:`` URLs only (the adapter
never fetches a URL on the model's or a user's behalf); responses are size-bounded.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx

from ..config import resolve_secret
from .base import Capabilities, ChatRequest, ErrorCode, ModelInfo, ProviderError, StreamEvent
from .http_common import (
    MAX_BODY_BYTES,
    MAX_ERROR_BYTES,
    bounded_lines,
    json_error_body,
    looks_like_context_overflow,
    parse_duration_s,
    parse_retry_after,
    read_limited,
)
from .openai_compatible import OpenAICompatibleProvider

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_DATA_URL = re.compile(r"^data:(image/[a-z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
MAX_EMBED_BATCH = 100  # documented per-request limit of batchEmbedContents

# finishReason values that mean "the model stopped normally" / "ran out of tokens" (CONTINUATION: the limit of one
# request); anything else is a refusal, a filter or a failure and must not be presented as a complete answer.
_FINISH_OK = {"STOP": "stop", "MAX_TOKENS": "length", "CONTINUATION": "length", "FINISH_REASON_UNSPECIFIED": "stop"}
_FINISH_FAILED = {"MALFORMED_RESPONSE", "MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL", "TOO_MANY_TOOL_CALLS",
                  "MISSING_THOUGHT_SIGNATURE"}


def _bare_model(model: str) -> str:
    return model.removeprefix("models/")


def _quota_is_daily(details: list[Any]) -> bool:
    for d in details:
        if not isinstance(d, dict):
            continue
        for v in d.get("violations", []) or []:
            if isinstance(v, dict) and "perday" in str(v.get("quotaId", "")).lower().replace("_", ""):
                return True
    return False


def _supported_schema(schema: Any) -> Any:
    """Without the keywords the API does not document as supported (string lengths)."""
    if isinstance(schema, dict):
        return {k: _supported_schema(v) for k, v in schema.items() if k not in ("maxLength", "minLength")}
    return schema


def map_gemini_error(status: int, body: str, provider_id: str, *, started: bool = False,
                     headers: Any = None) -> ProviderError:
    """Map a Gemini HTTP error (Google API error envelope) to a typed ``ProviderError``. Never raises."""
    err = json_error_body(body) or {}
    message = str(err.get("message") or body[:300])[:300]
    gstatus = str(err.get("status", ""))
    details = err.get("details") if isinstance(err.get("details"), list) else []
    reasons = {str(d.get("reason", "")) for d in details if isinstance(d, dict)}
    retry: float | None = parse_retry_after(headers.get("retry-after") if headers is not None else None)
    for d in details:
        if isinstance(d, dict) and str(d.get("@type", "")).endswith("RetryInfo"):
            hint = parse_duration_s(d.get("retryDelay"))
            if hint is not None:
                retry = hint
    low = message.lower()
    if reasons & {"API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED"} or "api key not valid" in low \
            or "api key expired" in low:
        # Gemini reports an invalid or expired key as HTTP 400, not 401.
        return ProviderError(ErrorCode.AUTH, "authentication failed: the API key is invalid or expired",
                             provider_id=provider_id)
    if status in (401, 403) or gstatus in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
        return ProviderError(ErrorCode.AUTH, f"authentication failed ({status}): {message[:120]}",
                             provider_id=provider_id)
    if status == 429 or gstatus == "RESOURCE_EXHAUSTED":
        if _quota_is_daily(details):
            return ProviderError(ErrorCode.RATE_LIMITED, f"daily quota exhausted: {message}", provider_id=provider_id,
                                 retryable=False, retry_after_s=retry)
        return ProviderError(ErrorCode.RATE_LIMITED, f"rate limited: {message}", provider_id=provider_id,
                             retry_after_s=retry)
    if status == 400 and looks_like_context_overflow(message):
        return ProviderError(ErrorCode.CONTEXT_LENGTH, f"context length exceeded: {message}", provider_id=provider_id)
    if status == 404 or gstatus == "NOT_FOUND":
        return ProviderError(ErrorCode.BAD_REQUEST, f"model not found or not supported for this method: {message}",
                             provider_id=provider_id)
    if status in (400, 422) or gstatus in ("INVALID_ARGUMENT", "FAILED_PRECONDITION"):
        return ProviderError(ErrorCode.BAD_REQUEST, f"bad request ({status}): {message}", provider_id=provider_id)
    if status == 504 or gstatus == "DEADLINE_EXCEEDED":
        return ProviderError(ErrorCode.TIMEOUT, "provider deadline exceeded (504)", provider_id=provider_id,
                             started_output=started, retry_after_s=retry)
    if status in (502, 503) or gstatus == "UNAVAILABLE":
        return ProviderError(ErrorCode.UNAVAILABLE, f"model overloaded or unavailable ({status}): {message[:120]}",
                             provider_id=provider_id, started_output=started, retry_after_s=retry)
    return ProviderError(ErrorCode.INTERNAL, f"unexpected status {status}: {message[:200]}", provider_id=provider_id,
                         retryable=status >= 500, started_output=started, retry_after_s=retry)


def to_gemini_contents(messages: list[dict[str, Any]], provider_id: str) -> tuple[dict[str, Any] | None,
                                                                                 list[dict[str, Any]]]:
    """OpenAI-style chat messages -> (``systemInstruction``, ``contents``).

    System messages become the system instruction; ``assistant`` becomes ``model``; consecutive turns of one role
    are merged (the API expects alternating turns). Images must be ``data:`` URLs.
    """
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    for m in messages:
        role, content = m.get("role"), m.get("content")
        parts: list[dict[str, Any]] = []
        if isinstance(content, str):
            if content:
                parts.append({"text": content})
        elif isinstance(content, list):
            for p in content:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text" and p.get("text"):
                    parts.append({"text": str(p["text"])})
                elif p.get("type") == "image_url":
                    url = str((p.get("image_url") or {}).get("url", ""))
                    mt = _DATA_URL.match(url)
                    if not mt:
                        raise ProviderError(ErrorCode.BAD_REQUEST, "images must be inline data: URLs",
                                            provider_id=provider_id)
                    parts.append({"inline_data": {"mime_type": mt.group(1).lower(),
                                                  "data": re.sub(r"\s+", "", mt.group(2))}})
        if not parts:
            continue
        if role == "system":
            system_parts.extend(p["text"] for p in parts if "text" in p)
            continue
        g_role = "model" if role == "assistant" else "user"
        if contents and contents[-1]["role"] == g_role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": g_role, "parts": parts})
    system = {"parts": [{"text": "\n\n".join(system_parts)}]} if system_parts else None
    return system, contents


class GeminiProvider(OpenAICompatibleProvider):
    """Gemini via the native REST API. Inherits the hardened HTTP client, URL validation and size bounds."""

    kind = "gemini"
    TOOL_REQUESTS = False   # its own request format; tools are described in the text

    def __init__(self, cfg: Any, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not cfg.base_url:
            cfg.base_url = DEFAULT_BASE_URL
        super().__init__(cfg, transport=transport)

    # -- request plumbing ---------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        key = resolve_secret(self.cfg.config.get("api_key_ref") or None)
        if key:
            headers["x-goog-api-key"] = key  # header only: a key in a URL would leak into logs and referrers
        return headers

    def _model_url(self, model: str, method: str) -> str:
        bare = _bare_model(model)
        if not _MODEL_ID.match(bare):
            raise ProviderError(ErrorCode.BAD_REQUEST, "invalid model id", provider_id=self.id)
        return f"{self.base_url}/models/{quote(bare, safe='')}:{method}"

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.usage_reporting = True
        caps.sources["usage_reporting"] = "adapter"
        return caps

    # -- discovery ------------------------------------------------------------------
    async def _discover(self) -> list[ModelInfo]:
        out: list[ModelInfo] = []
        token = ""
        for _ in range(5):  # at most 5 pages
            url = f"{self.base_url}/models?pageSize=1000" + (f"&pageToken={quote(token, safe='')}" if token else "")
            status, data = await self._get_json(url)
            if status != 200:
                raise map_gemini_error(status, str(data), self.id)
            if not isinstance(data, dict):
                break
            for m in (data.get("models") or [])[:1000]:
                if not isinstance(m, dict) or not isinstance(m.get("name"), str):
                    continue
                methods = [str(x) for x in (m.get("supportedGenerationMethods") or [])]
                ctx, outl = m.get("inputTokenLimit"), m.get("outputTokenLimit")
                caps: dict[str, Any] = {"methods": methods[:12]}
                if {"embedContent", "batchEmbedContents"} & set(methods):
                    caps["embeddings"] = True
                out.append(ModelInfo(
                    id=_bare_model(m["name"]),
                    context_length=ctx if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0 else None,
                    max_output_tokens=outl if isinstance(outl, int) and not isinstance(outl, bool) else None,
                    capabilities=caps, source="discovered"))
            token = str(data.get("nextPageToken") or "")
            if not token:
                break
        self._known = {m.id: m for m in out}
        return out

    def _supports(self, model: str, method: str) -> bool | None:
        known = self._known.get(_bare_model(model))
        return None if known is None else method in known.capabilities.get("methods", [])

    # -- generation -----------------------------------------------------------------
    def _payload(self, req: ChatRequest, stream: bool = True) -> dict[str, Any]:
        system, contents = to_gemini_contents(req.messages, self.id)
        if not contents:
            raise ProviderError(ErrorCode.BAD_REQUEST, "no user content to send", provider_id=self.id)
        known = self._known.get(_bare_model(req.model))
        limit = (self.cfg.model_settings(req.model).get("max_output_tokens")
                 or (known.max_output_tokens if known else None) or 65536)
        gen: dict[str, Any] = {"maxOutputTokens": min(req.params.max_tokens, int(limit)),
                               "temperature": req.params.temperature}
        if req.params.top_p is not None:
            gen["topP"] = req.params.top_p
        if req.params.stop:
            gen["stopSequences"] = req.params.stop[:5]  # the API accepts at most five
        if req.params.seed is not None:
            gen["seed"] = req.params.seed
        if req.response_schema:
            gen["responseMimeType"] = "application/json"
            gen["responseJsonSchema"] = _supported_schema(req.response_schema)
        payload: dict[str, Any] = {"contents": contents, "generationConfig": gen}
        if system:
            payload["systemInstruction"] = system
        for k, v in (self.cfg.model_settings(req.model).get("generation") or {}).items():
            gen.setdefault(k, v)
        return payload

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        url = self._model_url(req.model, "streamGenerateContent") + "?alt=sse"
        payload = self._payload(req)
        started = finished = False
        finish_reason = "stop"
        usage: dict[str, Any] = {}
        timeout = req.timeout_s or self.cfg.timeout_s
        try:
            async with self.client.stream(
                "POST", url, json=payload, headers=self._headers(),
                timeout=httpx.Timeout(timeout, connect=self.cfg.connect_timeout_s),
            ) as resp:
                if resp.status_code != 200:
                    body = (await read_limited(resp, MAX_ERROR_BYTES, strict=False,
                                               provider_id=self.id)).decode("utf-8", "replace")
                    raise map_gemini_error(resp.status_code, body, self.id, headers=resp.headers)
                async for line in bounded_lines(resp, self.id):
                    if cancel.is_set():
                        raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id,
                                            started_output=started)
                    if not line.startswith("data:"):
                        continue
                    try:
                        chunk = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if "error" in chunk:  # an error delivered inside the stream
                        code = (chunk["error"] or {}).get("code") if isinstance(chunk["error"], dict) else 500
                        raise map_gemini_error(code if isinstance(code, int) else 500, json.dumps(chunk), self.id,
                                               started=started)
                    block = (chunk.get("promptFeedback") or {}).get("blockReason")
                    if block and not started:
                        raise ProviderError(ErrorCode.POLICY, f"the prompt was blocked by the provider ({block})",
                                            provider_id=self.id, retryable=False)
                    um = chunk.get("usageMetadata")
                    if isinstance(um, dict):
                        usage = self._usage(um)
                    for cand in (chunk.get("candidates") or [])[:1]:
                        for part in ((cand.get("content") or {}).get("parts") or []):
                            if isinstance(part, dict) and part.get("text") and not part.get("thought"):
                                started = True
                                yield StreamEvent(type="delta", text=str(part["text"]))
                        fr = cand.get("finishReason")
                        if fr:
                            finished = True
                            if fr in _FINISH_OK:
                                finish_reason = _FINISH_OK[fr]
                            else:
                                raise ProviderError(
                                    ErrorCode.INTERNAL if fr in _FINISH_FAILED else ErrorCode.POLICY,
                                    f"the provider stopped the answer ({fr})", provider_id=self.id,
                                    retryable=False, started_output=started)
            if not finished:
                if started:
                    raise ProviderError(ErrorCode.UNAVAILABLE, "the stream ended before the provider finished"
                                        " the answer", provider_id=self.id, retryable=False, started_output=True)
                raise ProviderError(ErrorCode.UNAVAILABLE, "the provider closed the stream without an answer",
                                    provider_id=self.id, retryable=True, started_output=False)
            if usage:
                yield StreamEvent(type="usage", usage=usage)
            yield StreamEvent(type="done", finish_reason=finish_reason)
        except ProviderError:
            raise
        except httpx.TimeoutException as exc:
            raise ProviderError(ErrorCode.TIMEOUT, "request timed out", provider_id=self.id,
                                started_output=started) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(ErrorCode.UNAVAILABLE, f"connection error: {type(exc).__name__}",
                                provider_id=self.id, started_output=started) from exc

    @staticmethod
    def _usage(um: dict[str, Any]) -> dict[str, Any]:
        def n(key: str) -> int:
            v = um.get(key)
            return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0

        completion = n("candidatesTokenCount") + n("thoughtsTokenCount")
        prompt = n("promptTokenCount")
        return {"prompt_tokens": prompt, "completion_tokens": completion,
                "total_tokens": n("totalTokenCount") or prompt + completion}

    # -- embeddings ---------------------------------------------------------------------
    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        url = self._model_url(model, "batchEmbedContents")
        out: list[list[float]] = []
        task = self.cfg.config.get("embedding_task_type")
        dims = self.cfg.config.get("embedding_dimensions")
        for i in range(0, len(texts), MAX_EMBED_BATCH):
            batch = texts[i:i + MAX_EMBED_BATCH]
            reqs = []
            for t in batch:
                r: dict[str, Any] = {"model": f"models/{_bare_model(model)}", "content": {"parts": [{"text": t}]}}
                if task:
                    r["taskType"] = str(task)
                if isinstance(dims, int) and dims > 0:
                    r["outputDimensionality"] = dims
                reqs.append(r)
            try:
                async with self.client.stream("POST", url, json={"requests": reqs}, headers=self._headers()) as r_:
                    body = await read_limited(r_, MAX_BODY_BYTES if r_.status_code == 200 else MAX_ERROR_BYTES,
                                              strict=r_.status_code == 200, provider_id=self.id)
                    status, hdrs = r_.status_code, r_.headers
            except httpx.HTTPError as exc:
                raise ProviderError(ErrorCode.UNAVAILABLE, f"embedding request failed: {type(exc).__name__}",
                                    provider_id=self.id) from exc
            if status != 200:
                raise map_gemini_error(status, body.decode("utf-8", "replace"), self.id, headers=hdrs)
            try:
                items = json.loads(body)["embeddings"]
                if len(items) != len(batch):
                    raise ProviderError(ErrorCode.INTERNAL, "embedding count mismatch", provider_id=self.id)
                out += [[float(x) for x in it["values"]] for it in items]
            except ProviderError:
                raise
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ProviderError(ErrorCode.INTERNAL, "malformed embeddings response", provider_id=self.id) from exc
        return out


def encode_image(data: bytes, mime: str) -> str:
    """Helper for tests/tools: a ``data:`` URL the adapter accepts."""
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"
