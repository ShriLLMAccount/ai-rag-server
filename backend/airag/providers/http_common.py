"""HTTP helpers shared by the network provider adapters (OpenAI-compatible, Gemini, Ollama).

Remote systems are not trusted to bound their own responses or to format their errors consistently, so reading
is size-limited and parsing never raises anything but a ``ProviderError``.
"""

from __future__ import annotations

import asyncio
import functools
import json
import re
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

import httpx

from ..core.resources import in_container
from .base import ErrorCode, ProviderError, clean_retry_after

T = TypeVar("T")

MAX_LINE_BYTES = 4 * 1024 * 1024       # one SSE / NDJSON line
MAX_ERROR_BYTES = 64 * 1024            # error bodies (only a snippet is ever used)
MAX_BODY_BYTES = 16 * 1024 * 1024      # discovery / embedding responses
MAX_DOCUMENT_LINES = 100_000           # of an answer that is one JSON document instead of a stream
MAX_EVENT_LINES = 100                  # ``data:`` lines of one event; it is read again with every further one
QUIET_FACTOR = 5                       # signs of life without content are accepted for this many times the timeout


def clock() -> float:
    """Seconds that also pass while the computer sleeps. ``time.monotonic`` stands still then on Linux: a price list from before
    the weekend would look a minute old on Monday."""
    boot = getattr(time, "CLOCK_BOOTTIME", None)
    return time.clock_gettime(boot) if boot is not None else time.monotonic()


def load_json(text: str | bytes) -> Any:
    """``json.loads`` for what another system sent: whatever is wrong with it is a ``ValueError``."""
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError("nested too deeply") from None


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


_BOM = b"\xef\xbb\xbf"  # a mark of the byte order is allowed in front of the first event


async def bounded_lines(resp: httpx.Response, provider_id: str) -> AsyncIterator[str]:
    """Like ``aiter_lines`` but a line longer than MAX_LINE_BYTES is a protocol error, not unbounded memory."""
    buf = bytearray()
    scanned, begun = 0, False
    async for chunk in resp.aiter_bytes():
        buf += chunk
        if not begun:
            if len(buf) < 3 and _BOM.startswith(buf):
                continue
            begun = True
            if buf.startswith(_BOM):
                del buf[:3]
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
    if re.fullmatch(r"\d+(\.\d+)?", v):  # a number that is absurdly long still says: not soon
        return clean_retry_after(float(v) if len(v) < 30 else 1e9)
    try:
        when = parsedate_to_datetime(v)
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return clean_retry_after(max(0.0, (when - (now or datetime.now(UTC))).total_seconds()))


def parse_reset(value: str | None) -> float | None:
    """``X-RateLimit-Reset`` as OpenRouter sends it: a moment, in milliseconds since 1970. It is all that its limit for free models says.

    Others send seconds since 1970. A small number could be a pause or something else, so it is no hint."""
    if not value or not re.fullmatch(r"\d{10,14}", value.strip()):
        return None
    at = float(value)
    left = (at / 1000 if at > 1e11 else at) - time.time()
    return clean_retry_after(left) if left > 0 else None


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
    (``{"error": {...}}``, ``{"error": "text"}``, ``[{"error": {...}}]``, ``{"errors": [{...}]}``); ``None`` when it is not JSON."""
    try:
        data = load_json(body)
    except ValueError:
        return None
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        return None
    err = data.get("error", data)
    if "error" not in data and isinstance(several := data.get("errors"), list) and several and isinstance(several[0], dict):  # Cloudflare
        err = several[0]
    if isinstance(err, str):
        return {"message": err}
    return err if isinstance(err, dict) else None


_CONTEXT_MARKERS = (
    "exceed_context_size", "context_length_exceeded", "context size", "context length", "context window",
    "maximum context", "too many tokens", "prompt is too long", "input token count", "token limit",
    "exceeds the maximum number of tokens", "reduce the length", "num_ctx",
    "too large to process", "physical batch size",  # llama.cpp for an embedding, with status 500
)


def looks_like_context_overflow(body: str) -> bool:
    """Do the error words of any supported server family say the prompt did not fit the model's context?

    Real wording differs: llama.cpp ``exceed_context_size_error`` / "exceeds the available context size", OpenAI
    ``context_length_exceeded`` / "maximum context length", OpenRouter "maximum context length", Gemini "input token
    count exceeds the maximum number of tokens allowed".
    """
    low = body.lower()
    return any(m in low for m in _CONTEXT_MARKERS)


# httpx raises these before the request has left, so repeating it can never do anything twice.
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ProxyError, httpx.UnsupportedProtocol)


def _own_container(exc: httpx.HTTPError) -> str:
    """The most frequent reason in an installation with Docker: a server on the computer, asked at the address of the container."""
    try:
        host = exc.request.url.host
    except RuntimeError:  # no request is attached
        return ""
    if host not in ("localhost", "127.0.0.1", "::1") or not in_container():
        return ""
    return (f" AIRAG runs in a container, where {host} is the container itself. Use the host name host.docker.internal, and let the"
            " model server listen at the address of Docker's bridge, usually 172.17.0.1")


def transport_error(exc: httpx.HTTPError, provider_id: str, what: str = "") -> ProviderError:
    """A failure below HTTP as a typed error that knows whether the request had been sent."""
    sent = not isinstance(exc, _NOT_SENT)
    if isinstance(exc, httpx.ConnectError) and "CERTIFICATE" in str(exc).upper():
        why = ("the server's certificate could not be verified, so nothing was sent. Is the address right, and does this computer trust the"
               " authority that signed it?")
    elif isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
        why = "nothing answers at the provider's address. Is the server running, and can this computer reach it?" + _own_container(exc)
    elif isinstance(exc, httpx.ProxyError):
        why = "the proxy that this server uses for outgoing connections refused or failed"
    else:
        why = "the connection broke off. The provider may have been stopped or restarted"
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError(ErrorCode.TIMEOUT, f"{what or 'request'} timed out" + ("" if sent else f": {why}"), provider_id=provider_id,
                             maybe_processed=sent)
    return ProviderError(ErrorCode.UNAVAILABLE, f"{what + ' failed' if what else 'connection error'}: {type(exc).__name__}: {why}",
                         provider_id=provider_id, maybe_processed=sent)


def unreadable(provider_id: str, what: str = "an event of the stream") -> ProviderError:
    """Skipping what cannot be read would store an answer with a gap as a complete one."""
    return ProviderError(ErrorCode.INTERNAL, f"the provider sent {what} that cannot be read", provider_id=provider_id,
                         retryable=False, maybe_processed=True)


def http_answer(mapped: Callable[..., ProviderError]) -> Callable[..., ProviderError]:
    """For the functions that turn an HTTP status into an error: the server said no, so it is there."""
    @functools.wraps(mapped)
    def mark(*args: Any, **kwargs: Any) -> ProviderError:
        exc = mapped(*args, **kwargs)
        exc.answered = True
        return exc

    return mark


def ended_early(provider_id: str, started: bool) -> ProviderError:
    """The connection ended without the provider saying that the answer is complete."""
    if started:
        return ProviderError(ErrorCode.UNAVAILABLE, "the stream ended before the provider finished the answer",
                             provider_id=provider_id, retryable=False, started_output=True)
    return ProviderError(ErrorCode.UNAVAILABLE, "the provider closed the stream without an answer", provider_id=provider_id,
                         retryable=True, maybe_processed=True)


def field(data: dict[str, Any], key: str, kind: type[T], provider_id: str) -> T | None:
    """``data[key]`` if it is there; a value of another type than ``kind`` is a protocol error, not a crash."""
    v = data.get(key)
    if v is not None and not isinstance(v, kind):
        raise unreadable(provider_id)
    return v


async def json_events(resp: httpx.Response, provider_id: str, *, timeout_s: float = 120.0) -> AsyncIterator[dict[str, Any] | None]:
    """The JSON objects of a server-sent event stream; ``None`` for ``[DONE]``. A server that does not stream although it was
    asked to sends one JSON document instead: that is returned as the only object.

    Most servers put one object on one ``data:`` line, and some leave out the empty line between events. The standard also
    allows an event of several ``data:`` lines. What is no JSON object after all is an error (see ``unreadable``); an event
    that is still incomplete when the stream ends is left to the caller, who knows whether the answer was finished.

    Comments and empty lines keep a connection open while a provider has the request in its queue. They are no answer, so they do
    that only for a limited time.
    """
    pending, parts, document, size, seen, heard = "", 0, [], 0, 0, time.monotonic()
    async for line in bounded_lines(resp, provider_id):
        if (seen := seen + 1) % 1000 == 0:
            await asyncio.sleep(0)  # a compressed answer can bring very many lines at once
        if document or line.startswith("{"):  # no line of an event stream begins like this
            size += len(line) + 1
            if line.strip():
                document.append(line)
            if size > MAX_BODY_BYTES or len(document) > MAX_DOCUMENT_LINES:
                raise unreadable(provider_id, "an answer")
            continue
        if not line or line.startswith(":"):
            if time.monotonic() - heard > QUIET_FACTOR * timeout_s:
                raise ProviderError(ErrorCode.TIMEOUT, f"the provider kept the connection open for {QUIET_FACTOR * timeout_s:.0f} s without sending"
                                    " anything", provider_id=provider_id, maybe_processed=True)
        if not line:
            if pending:
                raise unreadable(provider_id)
            continue
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]" and not pending:
            yield None
            return
        if not data:
            continue
        pending, parts, heard = f"{pending}\n{data}" if pending else data, parts + 1, time.monotonic()
        try:
            obj = load_json(pending)
        except ValueError:
            if len(pending) > MAX_LINE_BYTES or parts >= MAX_EVENT_LINES:
                raise unreadable(provider_id) from None
            continue
        pending, parts = "", 0
        if not isinstance(obj, dict):
            raise unreadable(provider_id)
        yield obj
    if document:
        try:
            whole = load_json("\n".join(document))
        except ValueError:
            raise unreadable(provider_id, "an answer") from None
        if not isinstance(whole, dict):
            raise unreadable(provider_id, "an answer")
        yield whole


class TextJoiner:
    """Makes streamed text storable. A character such as an emoji can arrive as two halves in two events (JSON writes it as
    two ``\\uXXXX``); half a character can neither be stored nor sent on."""

    def __init__(self) -> None:
        self._half = ""

    def add(self, text: str) -> str:
        text, self._half = self._half + text, ""
        if text and "\ud800" <= text[-1] <= "\udbff":
            text, self._half = text[:-1], text[-1]
        return whole_characters(text)

    def rest(self) -> str:
        half, self._half = self._half, ""
        return "\ufffd" if half else ""


def whole_characters(text: str) -> str:
    """Join surrogate pairs; what has no partner becomes the replacement character."""
    try:
        text.encode()
        return text
    except UnicodeEncodeError:
        return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
