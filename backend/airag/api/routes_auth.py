from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..auth.passwords import PasswordPolicyError
from ..auth.service import ChangedMeanwhile, Session, SignInHeld
from ..core.audit import audit
from .deps import Told, current_session, get_ctx, origin_ok, request_ip

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class PasswordBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


HELD = ("your password is right, but this account came back with a backup, and sign-in waits until the person who runs this server has confirmed it. Ask them: they do it on the machine itself, "
        "with the command user confirm")


def _who(ctx: Any, session: Session) -> dict:
    u = session.user
    return {"user": {"id": u.id, "username": u.username, "is_admin": u.is_admin, "may_push": ctx.auth.may_push(u.id)}, "csrf_token": session.csrf_token}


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
        # Behind an SSH tunnel or a router everybody has the same address. So an address is stopped for failing with many names, and one name for failing often: whoever
        # mistypes their own password does not lock the others out.
        if ctx.login_limiter.blocked(f"ip:{ip}") or ctx.login_user_limiter.blocked(ukey) \
                or ctx.login_user_global_limiter.blocked(gkey):
            retry = max(ctx.login_limiter.retry_after(f"ip:{ip}"), ctx.login_user_limiter.retry_after(ukey),
                        ctx.login_user_global_limiter.retry_after(gkey))
            raise HTTPException(status_code=429, detail="too many failed login attempts; try again later",
                                headers={"Retry-After": str(retry)})

    def passed() -> None:
        # What this name has failed with from here is forgotten: whoever has the password needs no more guesses. Failures with other names stay. Otherwise anyone with one
        # valid account could go through the names of all others.
        ctx.login_user_limiter.reset(ukey)
        ctx.login_limiter.reset(f"ip:{ip}", uname)

    refuse_if_blocked()
    with ctx.auth.password_checks:
        refuse_if_blocked()  # others may have failed while this one waited for its turn
        try:
            made = ctx.auth.sign_in(body.username, body.password, client_ip=ip, user_agent=request.headers.get("user-agent", ""),
                                    instead_of=request.cookies.get(ctx.settings.cookie_name))
        except SignInHeld as exc:  # only somebody who knows the password gets this far
            passed()
            raise Told(403, HELD, {"code": "sign_in_held"}) from exc
        if made is None:
            ctx.login_limiter.hit(f"ip:{ip}", uname)
            ctx.login_user_limiter.hit(ukey)
            ctx.login_user_global_limiter.hit(gkey)
    if made is None:
        audit(ctx.db, f"ip:{ip}", "login_failed", "user", body.username[:64])
        raise HTTPException(status_code=401, detail="invalid username or password")
    passed()
    token, session = made
    response.set_cookie(
        ctx.settings.cookie_name, token, httponly=True, secure=ctx.settings.secure_cookies, samesite="strict",
        max_age=ctx.settings.session_ttl_hours * 3600, path="/",
    )
    return _who(ctx, session)


@router.post("/logout")
def logout(request: Request, response: Response, session: Session = Depends(current_session)) -> dict:
    ctx = get_ctx(request)
    ctx.auth.delete_session(session.token_hash)
    response.delete_cookie(ctx.settings.cookie_name, path="/")
    return {"ok": True}


@router.post("/logout-everywhere")
def logout_everywhere(request: Request, response: Response, session: Session = Depends(current_session)) -> dict:
    """Every browser of this account, also this one: for a device that was lost, or a browser that somebody else uses now."""
    ctx = get_ctx(request)
    n = ctx.auth.end_sessions(session.user.username, by=session.user.id)
    response.delete_cookie(ctx.settings.cookie_name, path="/")
    return {"ok": True, "sessions": n}


@router.get("/me")
def me(request: Request, session: Session = Depends(current_session)) -> dict:
    return _who(get_ctx(request), session)


@router.post("/password")
def change_password(body: PasswordBody, request: Request, session: Session = Depends(current_session)) -> dict:
    ctx = get_ctx(request)
    pkey = f"pw:{session.user.id}"  # same budget as login failures: a stolen session must not allow guessing
    with ctx.auth.password_checks:
        if ctx.login_user_limiter.blocked(pkey):
            raise HTTPException(status_code=429, detail="too many failed attempts; try again later",
                                headers={"Retry-After": str(ctx.login_user_limiter.retry_after(pkey))})
        try:
            if not ctx.auth.change_password(session, body.current_password, body.new_password):
                ctx.login_user_limiter.hit(pkey)
                raise HTTPException(status_code=403, detail="current password is incorrect")
        except PasswordPolicyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ChangedMeanwhile as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        ctx.login_user_limiter.reset(pkey)
    return {"ok": True, "detail": "password changed; all sessions were signed out"}
