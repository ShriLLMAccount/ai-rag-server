"""ASGI middleware: Host allowlist, body-size limits, security headers, request IDs, client IP."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import secrets
import time
from collections.abc import Callable
from typing import Any

from .. import outcome

log = logging.getLogger("airag.http")

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'; object-src 'none'"
)

SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
    (b"content-security-policy", CSP.encode()),
]


def _send_simple(status: int, body: bytes, *more: tuple[bytes, bytes]) -> list[dict[str, Any]]:
    return [
        {"type": "http.response.start", "status": status,
         "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *more]},
        {"type": "http.response.body", "body": body},
    ]


LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def host_name(header: str) -> str:
    """The host part of a Host header value, lower-cased, without port or brackets."""
    h = header.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        return h[1:end] if end > 0 else ""
    if h.count(":") == 1:
        h = h.rsplit(":", 1)[0]
    return h.rstrip(".")


def effective_allowed_hosts(allowed: list[str], public_base_url: str = "") -> frozenset[str] | None:
    """Hosts the UI listener answers to, or None when checking is disabled ("*")."""
    if "*" in allowed:
        return None
    out = set(LOOPBACK_HOSTS)
    out.update(host_name(h) for h in allowed if h)
    if public_base_url:
        from urllib.parse import urlsplit

        hn = urlsplit(public_base_url).hostname
        if hn:
            out.add(hn.lower())
    return frozenset(out)


class HostAllowlistMiddleware:
    """Reject requests whose Host header is not an expected name for this server.

    The UI listens on loopback by default, but a web page on another site can still reach it through DNS
    rebinding (its own host name re-pointed at 127.0.0.1). Such requests carry the attacker's host name, so
    answering only to known names closes that path, including for the unauthenticated endpoints.
    """

    def __init__(self, app: Any, allowed: frozenset[str]) -> None:
        self.app = app
        self.allowed = allowed

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket"):
            host = ""
            for k, v in scope.get("headers") or []:
                if k == b"host":
                    host = v.decode("latin-1")
                    break
            if host_name(host) not in self.allowed:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                for msg in _send_simple(400, b'{"detail":"invalid Host header"}'):
                    await send(msg)
                return
        await self.app(scope, receive, send)


class BodyLimitMiddleware:
    """Reject oversized bodies; require Content-Length for request bodies.

    Requiring Content-Length prevents unbounded chunked uploads from being
    spooled to disk by the multipart parser before handlers can check size.
    """

    def __init__(self, app: Any, max_bytes: int, per_path: dict[str, int] | None = None) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.per_path = per_path or {}

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS", "DELETE"):
            await self.app(scope, receive, send)
            return
        limit = self.max_bytes
        for prefix, lim in self.per_path.items():
            if scope["path"].startswith(prefix):
                limit = lim
                break
        headers = dict(scope.get("headers") or [])
        cl = headers.get(b"content-length")
        if cl is None:
            if headers.get(b"transfer-encoding", b"").lower() == b"chunked":
                for m in _send_simple(411, b'{"detail":"Content-Length required"}'):
                    await send(m)
                return
            declared = 0
        else:
            try:
                declared = int(cl)
            except ValueError:
                for m in _send_simple(400, b'{"detail":"invalid Content-Length"}'):
                    await send(m)
                return
        if declared > limit:
            for m in _send_simple(413, b'{"detail":"request body too large"}'):
                await send(m)
            return
        received = 0

        async def limited_receive() -> dict[str, Any]:
            nonlocal received
            msg = await receive()
            if msg["type"] == "http.request":
                received += len(msg.get("body", b""))
                if received > max(declared, 0) or received > limit:
                    raise ValueError("request body exceeded declared length")
            return msg

        await self.app(scope, limited_receive, send)


SMALL_BODY = 64 * 1024  # so much is read from anybody


class KnownBeforeBodyMiddleware:
    """A large body is read only from somebody who is signed in. Otherwise anyone who reaches the port could make the server take in, and write to its disk, as much as the
    largest upload, again and again, and would only then hear that they have to sign in.

    ``known`` gets the headers and says whether the sender may be somebody. It only opens this door: the route decides who it is and what they may do."""

    def __init__(self, app: Any, known: Callable[[dict[bytes, bytes]], bool], prefix: str) -> None:
        self.app, self.known, self.prefix = app, known, prefix

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"].startswith(self.prefix):
            headers = dict(scope.get("headers") or [])
            # ``BodyLimitMiddleware`` stands outside and has looked at the length. Without one there is no body, or the request was refused already.
            # DELETE passes there without a look, so its length may be missing here.
            length = headers.get(b"content-length", b"0")
            large = int(length) > SMALL_BODY if length.isdigit() else True
            if (large or b"transfer-encoding" in headers) and not await asyncio.to_thread(self.known, headers):
                for m in _send_simple(401, b'{"detail":"authentication required"}', (b"connection", b"close")):
                    await send(m)
                return
        await self.app(scope, receive, send)


def cookie(headers: dict[bytes, bytes], name: str) -> str | None:
    for part in headers.get(b"cookie", b"").decode("latin-1").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return None


class OutcomeMiddleware:
    """Notes what a request makes permanent (see ``airag.outcome``). If what was asked for is done, and something beside it is not, the answer is
    still a success, and the header ``X-AIRAG-Incomplete`` names what is missing."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with outcome.request() as noted:
            async def say(msg: dict[str, Any]) -> None:
                if msg["type"] == "http.response.start" and noted.missing and msg["status"] < 400:
                    msg = {**msg, "headers": [*msg.get("headers", []), (b"x-airag-incomplete", ",".join(noted.missing).encode("ascii", "replace"))]}
                await send(msg)

            await self.app(scope, receive, say)


class SecurityHeadersMiddleware:
    def __init__(self, app: Any, *, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = secrets.token_hex(8)
        scope.setdefault("state", {})["request_id"] = rid
        path = scope.get("path", "")
        t0 = time.monotonic()

        async def wrapped(msg: dict[str, Any]) -> None:
            if msg["type"] == "http.response.start":
                headers = list(msg.get("headers", []))
                names = {h[0].lower() for h in headers}
                for k, v in SECURITY_HEADERS:
                    if k not in names:
                        headers.append((k, v))
                headers.append((b"x-request-id", rid.encode()))
                if path.startswith(("/api/", "/worker-api/")) and b"cache-control" not in names:
                    headers.append((b"cache-control", b"no-store"))
                if self.hsts:
                    headers.append((b"strict-transport-security", b"max-age=31536000"))
                msg["headers"] = headers
                status = msg.get("status", 0)
                if status >= 500:
                    log.warning("http %s %s -> %s", scope.get("method"), path, status,
                                extra={"request_id": rid})
                elif status >= 400 and path.startswith(("/api/", "/worker-api/")):
                    log.info("http %s %s -> %s (%.1f ms)", scope.get("method"), path, status,
                             (time.monotonic() - t0) * 1000, extra={"request_id": rid})
            await send(msg)

        await self.app(scope, receive, wrapped)


def client_ip(scope_client: tuple[str, int] | None, headers: dict[str, str], trusted: list[str]) -> str:
    """Determine the client IP, honouring X-Forwarded-For only from trusted proxies."""
    peer = scope_client[0] if scope_client else ""
    if not trusted or not peer:
        return peer
    nets = [ipaddress.ip_network(t, strict=False) for t in trusted]

    def is_trusted(ip: str) -> bool:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(a in n for n in nets)

    if not is_trusted(peer):
        return peer
    xff = headers.get("x-forwarded-for", "")
    chain = [p.strip() for p in xff.split(",") if p.strip()]
    for ip in reversed(chain):
        if not is_trusted(ip):
            return ip
    return chain[0] if chain else peer
