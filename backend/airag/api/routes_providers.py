"""Provider configuration, health, models and worker enrollment (admin)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .. import privacy
from ..auth.service import User
from ..config import ConfigError, resolve_secret
from ..core import resources
from ..core.audit import audit
from ..core.chat import Beginning
from ..providers import costs
from ..providers.base import ErrorCode, ProviderConfig, ProviderError
from ..providers.diagnostics import diagnose, remember, summarize
from ..providers.registry import CONFIG_KEYS, NETWORK_KINDS, RoutingPolicy
from .deps import admin_user, current_user, get_ctx, owned_project

router = APIRouter(prefix="/api", tags=["providers"])

def key_status(cfg: ProviderConfig) -> str:
    """Whether the referenced variable or file has a value for the server process. The value itself is never returned."""
    ref = str(cfg.config.get("api_key_ref") or "")
    try:
        return "none" if not ref else ("set" if resolve_secret(ref) else "missing")
    except ConfigError:
        return "invalid"


def _public_cfg(cfg: ProviderConfig) -> dict[str, Any]:
    c = {k: v for k, v in cfg.config.items() if k in CONFIG_KEYS}
    return {
        "id": cfg.id, "kind": cfg.kind, "display_name": cfg.display_name, "locality": cfg.locality,
        "base_url": cfg.base_url, "approved_classifications": cfg.approved_classifications, "enabled": cfg.enabled,
        "priority": cfg.priority, "managed_by": cfg.managed_by, "config": c,
        "key_status": key_status(cfg),
    }


@router.get("/providers")
async def list_providers(request: Request, user: User = Depends(current_user)) -> list[dict]:
    """What there is to choose. Addresses, keys, budgets, prices and use are the business of an administrator."""
    ctx = get_ctx(request)
    out = []
    for cfg in ctx.providers.list_configs():
        d = _public_cfg(cfg)
        a = ctx.providers.avail(cfg.id)
        d["availability"], d["notice"] = a.to_dict(), ctx.providers.moved(cfg.id)
        p = ctx.providers.get(cfg.id) if cfg.enabled else None
        d["capabilities"] = p.capabilities().to_dict() if p else None
        d |= ctx.providers.describe(cfg, d["key_status"])
        d["models"] = [m.to_dict() for m in (await p.list_models())] if p and cfg.kind not in NETWORK_KINDS \
            else (a.models or [m for m in cfg.models])
        d["usage_today"] = ctx.providers.usage_today(cfg.id)
        if cfg.kind == "worker_pool":
            d["pool"] = ctx.broker.pool_status(cfg.id)
        out.append(d if user.is_admin else _for_everybody(d))
    return out


def _for_everybody(d: dict[str, Any]) -> dict[str, Any]:
    """An entry for a user who may ask the provider but not set it up: what it can do, what it may receive, where a text goes, and whether it works."""
    host = urlparse(d["base_url"]).hostname or "" if d["locality"] == "cloud" else ""  # a computer of the owner is named by nobody but the administrator
    return {**{k: v for k, v in d.items() if k not in ("costs_today", "usage_today", "pool", "capability_report", "tested_models")},
            "base_url": f"https://{host}" if host else "", "key_status": "missing" if d["key_status"] == "missing" else "",
            "config": {k: v for k, v in d["config"].items() if k in ("default_model", "models", "max_context")}}


@router.get("/providers/setup")
def provider_setup(user: User = Depends(admin_user)) -> dict[str, Any]:
    """What the form for a new provider has to know about this installation."""
    return {"container": resources.in_container()}


class ProviderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")  # ``free_only`` beside ``config`` instead of in it must not be overlooked

    id: str = Field(min_length=1, max_length=64)
    kind: str
    display_name: str = Field(min_length=1, max_length=120)
    locality: str = "cloud"
    base_url: str = ""
    approved_classifications: list[str] = Field(default_factory=lambda: ["public"])
    enabled: bool = True
    priority: int = 100
    config: dict[str, Any] = Field(default_factory=dict)
    create: bool = False  # refuse to replace one that exists


@router.put("/providers/{provider_id}")
def upsert_provider(provider_id: str, body: ProviderBody, request: Request, user: User = Depends(admin_user)) -> dict:
    ctx = get_ctx(request)
    if body.id != provider_id:
        raise HTTPException(status_code=400, detail="id mismatch")
    unknown = set(body.config) - CONFIG_KEYS
    if unknown:
        raise HTTPException(status_code=400, detail=f"unknown config keys: {sorted(unknown)}")
    existing = ctx.providers.get_config(provider_id)
    if existing is not None and existing.managed_by == "config":
        raise HTTPException(status_code=409, detail="provider is managed by the configuration file")
    cfg = ProviderConfig(id=body.id, kind=body.kind, display_name=body.display_name, locality=body.locality,
                         base_url=body.base_url, approved_classifications=body.approved_classifications,
                         enabled=body.enabled, priority=body.priority, config=body.config, managed_by="ui")
    if body.create and existing is not None:
        raise HTTPException(status_code=409, detail=f"there already is a provider with the ID {provider_id!r}: {existing.display_name}")
    try:
        cfg = ctx.providers.upsert(cfg)
    except (ValueError, privacy.ClassificationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ctx.retrieval.settle_consent()  # another address is another place for the text of the projects
    audit(ctx.db, user.id, "provider_upserted", "provider", cfg.id, approved=cfg.approved_classifications,
          locality=cfg.locality, enabled=cfg.enabled)
    return _public_cfg(cfg)


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: str, request: Request, user: User = Depends(admin_user)) -> dict:
    ctx = get_ctx(request)
    if not ctx.providers.delete(provider_id):
        raise HTTPException(status_code=404, detail="provider not found")
    ctx.retrieval.settle_consent()
    audit(ctx.db, user.id, "provider_deleted", "provider", provider_id)
    return {"ok": True}


class DiagnoseBody(BaseModel):
    generate: bool = False
    extended: bool = False  # with ``generate``: structured output, tool calls, image input and cancellation as well
    model: str | None = Field(default=None, max_length=200)
    embed_model: str | None = Field(default=None, max_length=200)


@router.post("/providers/{provider_id}/diagnose")
async def diagnose_provider(provider_id: str, request: Request, body: DiagnoseBody | None = None,
                            user: User = Depends(admin_user)) -> dict:
    """Staged diagnostics (network, auth, discovery, availability, generation, streaming, usage, embeddings).

    Without ``generate`` and ``embed_model`` only discovery-level requests are made. With them, tiny **synthetic** texts (never user
    data) are sent, which may count against a cloud provider's quota; the call is audited. Admin only.
    """
    body = body or DiagnoseBody()
    ctx = get_ctx(request)
    cfg = ctx.providers.get_config(provider_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="provider not found")
    if not cfg.enabled:
        raise HTTPException(status_code=409, detail="provider is disabled")
    if why := ctx.providers.no_connection(cfg):
        raise HTTPException(status_code=409, detail=f"nothing is sent: {why}")
    if costs.rule_of(cfg) == "undecided" and (body.generate or body.embed_model):
        raise HTTPException(status_code=409, detail=f"nothing is sent: {costs.UNDECIDED}")
    provider = ctx.providers.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=409, detail=f"the settings of this provider cannot be used: {ctx.providers.unusable.get(provider_id, 'unknown reason')}")
    if provider.charged and (body.generate or body.embed_model):
        raise HTTPException(status_code=409, detail=f"nothing is sent: {provider.charged}. Look at your account there, and confirm that under Costs")
    if provider.deferred and body.generate:  # it would create a job file that nobody asked for
        raise HTTPException(status_code=409, detail="this provider makes no requests: prepare a job in a conversation and import its result")
    steps = await diagnose(provider, model=body.model, generate=body.generate, extended=body.extended, embed_model=body.embed_model)
    remember(ctx.providers.checks, provider, steps, embed_model=body.embed_model)
    ctx.providers.seen(provider_id, steps)
    audit(ctx.db, user.id, "provider_diagnosed", "provider", provider_id, generate=body.generate, extended=body.extended, embedding=bool(body.embed_model))
    return {"provider_id": provider_id, "steps": [s.to_dict() for s in steps], "summary": summarize(steps),
            **ctx.providers.describe(cfg, key_status(cfg), body.model or "")}


@router.post("/providers/{provider_id}/health")
async def check_provider(provider_id: str, request: Request, user: User = Depends(admin_user)) -> dict:
    # Admin-only: an active probe makes outbound calls (possibly to a metered cloud API) and resets circuit-breaker
    # state. Ordinary users see availability from GET /providers, which reads the background checker's results.
    ctx = get_ctx(request)
    if ctx.providers.get_config(provider_id) is None:
        raise HTTPException(status_code=404, detail="provider not found")
    a = await ctx.providers.check_health(provider_id)
    audit(ctx.db, user.id, "provider_health_checked", "provider", provider_id)
    return a.to_dict()


# ---------------------------------------------------------------------------
# What requests cost, and where the application may connect to
# ---------------------------------------------------------------------------
@router.get("/routing")
def routing(request: Request, classification: str = "private", project_id: str = Query(default="", max_length=64), use: str = "chat",
            provider_id: str = Query(default="", max_length=64), model: str = Query(default="", max_length=200),
            fallbacks: str = Query(default="", max_length=600), local_only: bool = False, user: User = Depends(current_user)) -> dict[str, Any]:
    """Who would be asked at this moment, in which order, and why the others would not be. Sends nothing.

    Without ``provider_id`` it is what a new conversation of this project would begin with. ``use``: chat | code."""
    ctx = get_ctx(request)
    if use not in ("chat", "code"):
        raise HTTPException(status_code=400, detail="use must be chat or code")
    try:
        privacy.validate_classification(classification)
    except privacy.ClassificationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if project_id:
        classification = privacy.most_restrictive([classification, owned_project(ctx, user.id, project_id)["classification"]])
    begins = ctx.chat.beginning(user.id, project_id or None, classification, use)
    if provider_id:
        begins = Beginning(provider_id, model or None, [x for x in fallbacks.split(",") if x][:8], "asked")
    policy = RoutingPolicy(provider_id=begins.provider_id, model=begins.model, fallbacks=begins.fallbacks, local_only=local_only)
    told = ctx.providers.explain(classification, policy)
    if not user.is_admin:
        told = [{k: v for k, v in p.items() if k not in ("limits", "used_today")} for p in told]
    return {"classification": classification, "use": use, "from": begins.source, "providers": told}


@router.get("/usage")
def usage(request: Request, days: int = 14, user: User = Depends(admin_user)) -> dict[str, Any]:
    """What this application has counted itself, and what the providers have said about their limits. The two are never mixed."""
    ctx = get_ctx(request)
    return {"days": ctx.providers.usage_days(max(1, min(days, 90))), "failures": ctx.providers.failures(),
            "providers": [{"id": c.id, "display_name": c.display_name, "kind": c.kind, "locality": c.locality, "enabled": c.enabled,
                           "today": ctx.providers.usage_today(c.id), "limits": ctx.providers.known_limits(c), "can_ask": ctx.providers.can_ask_limits(c)}
                          for c in ctx.providers.list_configs()]}


@router.post("/providers/{provider_id}/limits")
async def ask_limits(provider_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """Ask the provider what is left for this key. Nothing but the key goes there."""
    ctx = get_ctx(request)
    if ctx.providers.get_config(provider_id) is None:
        raise HTTPException(status_code=404, detail="provider not found")
    try:
        found = await ctx.providers.ask_limits(provider_id)
    except ProviderError as exc:
        raise HTTPException(status_code=409 if exc.code in (ErrorCode.POLICY, ErrorCode.BAD_REQUEST) else 502, detail=exc.message) from exc
    audit(ctx.db, user.id, "provider_limits_asked", "provider", provider_id)
    return found


@router.get("/costs")
def costs_overview(request: Request, days: int = 30, user: User = Depends(admin_user)) -> dict[str, Any]:
    """What is known about the cost of requests to providers that may charge. Not a bill: only the provider can say what it charges."""
    ctx = get_ctx(request)
    ledger, now_ = ctx.providers.costs, datetime.now(UTC)
    month = now_.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    out = []
    for cfg in ctx.providers.list_configs():
        if cfg.locality == "cloud":
            out.append({"id": cfg.id, "display_name": cfg.display_name, "enabled": cfg.enabled, "rule": costs.rule_of(cfg),
                        "stopped": ctx.providers.stopped(cfg), "today": ledger.summary(cfg.id), "month": ledger.summary(cfg.id, since=month),
                        **{k: cfg.config.get(k) for k in ("daily_budget_usd", "monthly_budget_usd", "daily_request_limit")}})
    return {"providers": out, "today": ledger.summary(), "month": ledger.summary(since=month), "open": ledger.recent(open_only=True),
            "recent": ledger.recent(limit=100), "days": costs.days(ctx.db, max(1, min(days, 366)))}


@router.post("/providers/{provider_id}/costs/acknowledge")
def acknowledge_costs(provider_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """The administrator has looked at the account at the provider. What was reported or unknown so far stops nothing any more."""
    ctx = get_ctx(request)
    cfg = ctx.providers.get_config(provider_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="provider not found")
    n = ctx.providers.forgive(provider_id)
    audit(ctx.db, user.id, "provider_costs_acknowledged", "provider", provider_id, requests=n)
    return {"ok": True, "acknowledged": n, **ctx.providers.describe(cfg, key_status(cfg))}


@router.get("/connections")
def get_connections(request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    return get_ctx(request).connections.to_dict()


class ConnectionsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str


@router.put("/connections")
def put_connections(body: ConnectionsBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    try:
        ctx.connections.choose(body.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"mode {exc}") from exc
    audit(ctx.db, user.id, "connections_changed", "settings", "connections", mode=body.mode, in_force=ctx.connections.mode())
    return ctx.connections.to_dict()


# ---------------------------------------------------------------------------
# Worker enrollment (admin)
# ---------------------------------------------------------------------------
class EnrollmentBody(BaseModel):
    pool_id: str
    label: str = Field(default="", max_length=100)
    ttl_hours: float = Field(default=12, gt=0, le=168)
    max_uses: int = Field(default=1, ge=1, le=50)


@router.post("/workers/enrollments")
def create_enrollment(body: EnrollmentBody, request: Request, user: User = Depends(admin_user)) -> dict:
    ctx = get_ctx(request)
    try:
        token, info = ctx.broker.create_enrollment(body.pool_id, label=body.label, ttl_hours=body.ttl_hours,
                                                   max_uses=body.max_uses, created_by=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit(ctx.db, user.id, "worker_enrollment_created", "pool", body.pool_id, enrollment=info["id"],
          ttl_hours=body.ttl_hours, max_uses=body.max_uses)
    return {**info, "token": token,
            "note": "This token is shown once. Store it as a notebook secret; never commit it."}


@router.get("/workers/enrollments")
def list_enrollments(request: Request, user: User = Depends(admin_user)) -> list[dict]:
    ctx = get_ctx(request)
    return [dict(r) for r in ctx.db.query(
        "SELECT id, pool_id, label, created_at, expires_at, max_uses, uses, revoked_at FROM worker_enrollments"
        " ORDER BY created_at DESC LIMIT 200")]


@router.post("/workers/enrollments/{enrollment_id}/revoke")
def revoke_enrollment(enrollment_id: str, request: Request, user: User = Depends(admin_user)) -> dict:
    ctx = get_ctx(request)
    ok = ctx.broker.revoke_enrollment(enrollment_id)
    audit(ctx.db, user.id, "worker_enrollment_revoked", "enrollment", enrollment_id)
    return {"ok": ok}


@router.get("/workers")
def list_workers(request: Request, user: User = Depends(admin_user)) -> list[dict]:
    ctx = get_ctx(request)
    return [ctx.broker.pool_status(cfg.id) | {"pool_id": cfg.id}
            for cfg in ctx.providers.list_configs() if cfg.kind == "worker_pool"]


@router.post("/workers/{worker_id}/revoke")
def revoke_worker(worker_id: str, request: Request, user: User = Depends(admin_user)) -> dict:
    ctx = get_ctx(request)
    ok = ctx.broker.revoke_worker(worker_id)
    audit(ctx.db, user.id, "worker_revoked", "worker", worker_id)
    return {"ok": ok}


@router.get("/jobs")
def list_jobs(request: Request, status: str | None = None, user: User = Depends(admin_user)) -> list[dict]:
    ctx = get_ctx(request)
    sql = ("SELECT id, pool_id, message_id, model, classification, status, attempts, worker_id, last_seq, error,"
           " created_at, started_at, finished_at, output_chars FROM inference_jobs")
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    return [dict(r) for r in ctx.db.query(sql + " ORDER BY created_at DESC LIMIT 200", params)]
