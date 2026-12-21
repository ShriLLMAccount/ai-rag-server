"""HTTP helpers shared by the network provider adapters (OpenAI-compatible, Gemini, Ollama).

Remote systems are not trusted to bound their own responses or to format their errors consistently, so reading
is size-limited and parsing never raises anything but a ``ProviderError``.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from .base import ErrorCode, ProviderError, clean_retry_after

MAX_LINE_BYTES = 4 * 1024 * 1024       # one SSE / NDJSON line
MAX_ERROR_BYTES = 64 * 1024            # error bodies (only a snippet is ever used)
MAX_BODY_BYTES = 16 * 1024 * 1024      # discovery / embedding responses


async def read_limited(resp: httpx.Response, limit: int, *, strict: bool, provider_id: str) -> bytes:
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


async def bounded_lines(resp: httpx.Response, provider_id: str) -> AsyncIterator[str]:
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


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """``Retry-After`` is either delay-seconds or an HTTP date (RFC 9110 §10.2.3). Returns seconds or ``None``."""
    if not value:
        return None
    v = value.strip()
    if re.fullmatch(r"\d{1,9}(\.\d+)?", v):
        return clean_retry_after(float(v))
    try:
        when = parsedate_to_datetime(v)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return clean_retry_after(max(0.0, (when - (now or datetime.now(UTC))).total_seconds()))


_DURATION = re.compile(r"^(\d+(?:\.\d+)?)s$")


def parse_duration_s(value: Any) -> float | None:
    """Protobuf JSON durations such as ``"33s"`` / ``"0.5s"`` (Google error ``RetryInfo.retryDelay``)."""
    if isinstance(value, str):
        m = _DURATION.match(value.strip())
        if m:
            return clean_retry_after(float(m.group(1)))
    return None


def json_error_body(body: str) -> dict[str, Any] | None:
    """Parse an error body into the inner ``error`` object when it is JSON of any of the shapes providers use
    (``{"error": {...}}``, ``{"error": "text"}``, ``[{"error": {...}}]``); ``None`` when it is not JSON."""
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        return None
    err = data.get("error", data)
    if isinstance(err, str):
        return {"message": err}
    return err if isinstance(err, dict) else None


_CONTEXT_MARKERS = (
    "exceed_context_size", "context_length_exceeded", "context size", "context length", "context window",
    "maximum context", "too many tokens", "prompt is too long", "input token count", "token limit",
    "exceeds the maximum number of tokens", "reduce the length", "num_ctx",
)


def looks_like_context_overflow(body: str) -> bool:
    """Do the error words of any supported server family say the prompt did not fit the model's context?

    Real wording differs: llama.cpp ``exceed_context_size_error`` / "exceeds the available context size", OpenAI
    ``context_length_exceeded`` / "maximum context length", OpenRouter "maximum context length", Gemini "input token
    count exceeds the maximum number of tokens allowed".
    """
    low = body.lower()
    return any(m in low for m in _CONTEXT_MARKERS)
