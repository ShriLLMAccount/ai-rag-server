from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..auth.passwords import PasswordPolicyError
from ..auth.service import AuthError, Session
from ..core.audit import audit
from .deps import current_session, get_ctx, origin_ok, request_ip

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class PasswordBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


@router.get("/status")
def auth_status(request: Request) -> dict:
    ctx = get_ctx(request)
    return {"configured": ctx.auth.user_count() > 0}


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response) -> dict:
    ctx = get_ctx(request)
    if not origin_ok(request, ctx):
        # Prevents login CSRF (a foreign page logging the browser into another account).
        raise HTTPException(status_code=403, detail="cross-origin request rejected")
    ip = request_ip(request)
    uname = body.username.strip().lower()
    ukey = f"user:{uname}|ip:{ip}"   # strict limit: one username from one client
    gkey = f"user:{uname}"           # high ceiling: one username from everywhere

    def refuse_if_blocked() -> None:
        if ctx.login_limiter.blocked(f"ip:{ip}") or ctx.login_user_limiter.blocked(ukey) \
                or ctx.login_user_global_limiter.blocked(gkey):
            retry = max(ctx.login_limiter.retry_after(f"ip:{ip}"), ctx.login_user_limiter.retry_after(ukey),
                        ctx.login_user_global_limiter.retry_after(gkey))
            raise HTTPException(status_code=429, detail="too many failed login attempts; try again later",
                                headers={"Retry-After": str(retry)})

    refuse_if_blocked()
    with ctx.auth.password_checks:
        refuse_if_blocked()  # others may have failed while this one waited for its turn
        user = ctx.auth.authenticate(body.username, body.password)
        if user is None:
            ctx.login_limiter.hit(f"ip:{ip}")
            ctx.login_user_limiter.hit(ukey)
            ctx.login_user_global_limiter.hit(gkey)
    if user is None:
        audit(ctx.db, f"ip:{ip}", "login_failed", "user", body.username[:64])
        raise HTTPException(status_code=401, detail="invalid username or password")
    # Only this client's per-username counter is cleared. The IP-wide counter is not: resetting it on success
    # would let anyone holding one valid account spray guesses at other usernames indefinitely.
    ctx.login_user_limiter.reset(ukey)
    token, session = ctx.auth.create_session(user, client_ip=ip, user_agent=request.headers.get("user-agent", ""))
    response.set_cookie(
        ctx.settings.cookie_name, token, httponly=True, secure=ctx.settings.secure_cookies, samesite="strict",
        max_age=ctx.settings.session_ttl_hours * 3600, path="/",
    )
    audit(ctx.db, user.id, "login", "user", user.id, ip=ip)
    return {"user": {"id": user.id, "username": user.username, "is_admin": user.is_admin},
            "csrf_token": session.csrf_token}


@router.post("/logout")
def logout(request: Request, response: Response, session: Session = Depends(current_session)) -> dict:
    ctx = get_ctx(request)
    ctx.auth.delete_session(session.token_hash)
    response.delete_cookie(ctx.settings.cookie_name, path="/")
    return {"ok": True}


@router.get("/me")
def me(session: Session = Depends(current_session)) -> dict:
    u = session.user
    return {"user": {"id": u.id, "username": u.username, "is_admin": u.is_admin}, "csrf_token": session.csrf_token}


@router.post("/password")
def change_password(body: PasswordBody, request: Request, session: Session = Depends(current_session)) -> dict:
    ctx = get_ctx(request)
    pkey = f"pw:{session.user.id}"  # same budget as login failures: a stolen session must not allow guessing
    with ctx.auth.password_checks:
        if ctx.login_user_limiter.blocked(pkey):
            raise HTTPException(status_code=429, detail="too many failed attempts; try again later",
                                headers={"Retry-After": str(ctx.login_user_limiter.retry_after(pkey))})
        if ctx.auth.authenticate(session.user.username, body.current_password) is None:
            ctx.login_user_limiter.hit(pkey)
            raise HTTPException(status_code=403, detail="current password is incorrect")
        ctx.login_user_limiter.reset(pkey)
        try:
            ctx.auth.set_password(session.user.username, body.new_password)
        except (PasswordPolicyError, AuthError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit(ctx.db, session.user.id, "password_changed", "user", session.user.id)
    return {"ok": True, "detail": "password changed; all sessions were signed out"}
