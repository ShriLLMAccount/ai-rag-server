"""FastAPI dependencies: authentication, CSRF, authorization helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request

from ..auth.service import Session
from ..auth.tokens import tokens_equal
from .middleware import client_ip

if TYPE_CHECKING:
    from ..core.context import AppContext

class Told(HTTPException):
    """``more``: stands beside ``detail`` in the answer, for programs. ``detail`` stays the sentence that it was."""

    def __init__(self, status_code: int, detail: str, more: dict[str, Any]) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.more = more


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def request_ip(request: Request) -> str:
    ctx = get_ctx(request)
    headers = {k.lower(): v for k, v in request.headers.items()}
    return client_ip(request.scope.get("client"), headers, ctx.settings.trusted_proxies)


def origin_ok(request: Request, ctx: AppContext) -> bool:
    origin = request.headers.get("origin")
    if origin is None:
        # Non-browser clients and same-origin GET navigations may omit Origin;
        # the CSRF token is still required for unsafe methods.
        return True
    allowed = set(ctx.settings.allowed_origins)
    if ctx.settings.public_base_url:
        p = urlparse(ctx.settings.public_base_url)
        allowed.add(f"{p.scheme}://{p.netloc}")
    host = request.headers.get("host", "")
    scheme = request.url.scheme
    if request.headers.get("x-forwarded-proto") and ctx.settings.trusted_proxies:
        scheme = request.headers["x-forwarded-proto"].split(",")[0].strip()
    allowed.add(f"{scheme}://{host}")
    return origin in allowed


def current_session(request: Request) -> Session:
    ctx = get_ctx(request)
    token = request.cookies.get(ctx.settings.cookie_name)
    session = ctx.auth.get_session(token)
    if session is None:
        raise HTTPException(status_code=401, detail="authentication required")
    # The cookie belongs to the whole browser. A page that somebody else has left open in another tab must not act, or read, as the one who has signed in since.
    page = request.headers.get("x-airag-user", "")
    if page and page != session.user.id:
        raise Told(409, "somebody else has signed in with this browser since this page was opened", {"code": "other_user"})
    if request.method in UNSAFE_METHODS:
        sent = request.headers.get("x-csrf-token", "")
        if not sent or not tokens_equal(sent, session.csrf_token):
            raise Told(403, "CSRF token missing or invalid", {"code": "csrf"})
        if not origin_ok(request, ctx):
            raise HTTPException(status_code=403, detail="cross-origin request rejected")
    key = f"api:{session.token_hash[:16]}"
    if not ctx.api_limiter.check_and_hit(key):
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers={"Retry-After": str(ctx.api_limiter.retry_after(key))})
    request.state.session = session
    return session


def current_user(session: Session = Depends(current_session)) -> Any:
    return session.user


def admin_user(session: Session = Depends(current_session)) -> Any:
    if not session.user.is_admin:
        raise HTTPException(status_code=403, detail="administrator privileges required")
    return session.user


def owned_project(ctx: AppContext, user_id: str, project_id: str) -> dict[str, Any]:
    r = ctx.db.one("SELECT * FROM projects WHERE id = ? AND owner_id = ? AND kind = 'user'", (project_id, user_id))
    if r is None:
        # 404 (not 403) so project IDs of other users cannot be probed.
        raise HTTPException(status_code=404, detail="project not found")
    return dict(r)
