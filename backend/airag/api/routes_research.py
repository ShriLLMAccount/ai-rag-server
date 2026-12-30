"""Web research: search services (administrators), and what one conversation asks and keeps (its owner)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..auth.service import User
from ..core.audit import audit
from ..core.chat import ChatError
from ..providers.base import ChatRequest, GenerationParams, ProviderError, in_words
from ..providers.registry import RoutingError, RoutingPolicy
from ..research.engines import ENGINES
from ..research.service import MAX_ENTERED, MAX_QUERY, ResearchError
from .deps import admin_user, current_user, get_ctx

router = APIRouter(prefix="/api", tags=["research"])


class ServiceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(max_length=40)
    display_name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=1, max_length=500)
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


def _http(exc: ResearchError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/research/services")
def list_services(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    return {"services": get_ctx(request).research.services(),
            "kinds": [{"kind": e.kind, "label": e.label, "needs_key": e.needs_key, "default_url": e.default_url, "about": e.about} for e in ENGINES.values()]}


@router.put("/research/services/{service_id}")
def save_service(service_id: str, body: ServiceBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not (0 < len(service_id) <= 64 and service_id.replace("-", "").replace("_", "").isalnum() and service_id.isascii()):
        raise HTTPException(status_code=400, detail="the ID may contain letters, digits, - and _")
    try:
        s = ctx.research.save(service_id, body.kind, body.display_name.strip(), body.base_url.strip(), body.config, body.enabled)
    except ResearchError as exc:
        raise _http(exc) from exc
    audit(ctx.db, user.id, "research_service_saved", "research_service", service_id, kind=body.kind, enabled=body.enabled)
    return s


@router.delete("/research/services/{service_id}")
def delete_service(service_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    if not ctx.research.delete(service_id):
        raise HTTPException(status_code=404, detail="there is no such search service")
    audit(ctx.db, user.id, "research_service_deleted", "research_service", service_id)
    return {"ok": True}


def _conversation(ctx: Any, user: User, conversation_id: str) -> tuple[dict[str, Any], str]:
    """The conversation, and the strictest class of everything in it."""
    try:
        conv = ctx.chat.get_conversation(user.id, conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    return conv, ctx.chat.class_of(conv)


@router.get("/conversations/{conversation_id}/research")
def research_of(conversation_id: str, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    ctx = get_ctx(request)
    return ctx.research.of(*_conversation(ctx, user, conversation_id))


class QueryBody(BaseModel):
    service_id: str = Field(min_length=1, max_length=64)
    query: str = Field(max_length=MAX_QUERY)
    results: int = Field(default=5, ge=1, le=10)


class ApprovedQuery(QueryBody):
    token: str = Field(min_length=16, max_length=64)


@router.post("/conversations/{conversation_id}/research/preview")
def preview_query(conversation_id: str, body: QueryBody, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    """Exactly what would leave for this question. Nothing is sent."""
    ctx = get_ctx(request)
    try:
        return ctx.research.preview(*_conversation(ctx, user, conversation_id), body.service_id, body.query, body.results)
    except ResearchError as exc:
        raise _http(exc) from exc


@router.post("/conversations/{conversation_id}/research/search")
async def send_query(conversation_id: str, body: ApprovedQuery, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    """Send a question that was shown by ``preview`` and approved."""
    ctx = get_ctx(request)
    conv, _ = _conversation(ctx, user, conversation_id)

    def now_() -> str:  # a file or an answer can have come in while this question waited for the one before
        fresh, cls = _conversation(ctx, user, conversation_id)
        conv.update(fresh)
        return cls

    try:
        found = await ctx.research.search(conv, now_, body.service_id, body.query, body.results, body.token)
    except ResearchError as exc:
        raise _http(exc) from exc
    audit(ctx.db, user.id, "research_query_sent", "conversation", conversation_id, service=body.service_id, host=found["host"], status=found["status"], results=len(found["results"]))
    return dict(found)


SUGGEST = ("Write one search query for a web search engine that would help to answer the question of the user. Use at most twelve words. Leave out names of private persons, addresses, numbers of"
           " accounts and everything else that is private. Reply with the query only, on one line, without quotation marks.")


class SuggestBody(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


@router.post("/conversations/{conversation_id}/research/suggest")
async def suggest_query(conversation_id: str, body: SuggestBody, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    """Ask the model of this conversation for a query. It is only a proposal: it goes nowhere before a person has approved it."""
    ctx = get_ctx(request)
    conv, cls = _conversation(ctx, user, conversation_id)
    if why := ctx.research.closed(conv, cls):
        raise HTTPException(status_code=409, detail=f"no proposal: {why}")
    try:
        cand = ctx.providers.route(cls, RoutingPolicy(provider_id=conv["provider_id"], model=conv["model"]))[0]
        if cand.provider.deferred:
            raise HTTPException(status_code=409, detail="a proposal needs a model that answers at once, not a notebook")
        text, _ = await ctx.providers.complete(cand, ChatRequest(
            messages=[{"role": "system", "content": SUGGEST}, {"role": "user", "content": body.question}], model=cand.model,
            params=GenerationParams(max_tokens=60, temperature=0.0), classification=cls, purpose="research", ref=f"chat:{conversation_id}"))
    except RoutingError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=f"no proposal: {in_words(exc.code, exc.message)}") from exc
    line = next((x.strip().strip("\"'`").strip() for x in text.splitlines() if x.strip()), "")
    return {"query": " ".join(line.split())[:MAX_QUERY], "provider_id": cand.provider.id, "model": cand.model, "simulated": cand.provider.cfg.kind == "simulated"}


class ExcerptBody(BaseModel):
    """Either results of a search (``query_id`` and ``picks``), or what a person has copied out of a page."""

    query_id: str | None = Field(default=None, max_length=64)
    picks: list[int] = Field(default_factory=list, max_length=10)
    title: str = Field(default="", max_length=300)
    url: str = Field(default="", max_length=2000)
    text: str = Field(default="", max_length=MAX_ENTERED)
    published: str = Field(default="", max_length=40)


@router.post("/conversations/{conversation_id}/research/excerpts")
def add_excerpts(conversation_id: str, body: ExcerptBody, request: Request, user: User = Depends(current_user)) -> list[dict[str, Any]]:
    ctx = get_ctx(request)
    conv, _ = _conversation(ctx, user, conversation_id)
    try:
        if body.query_id:
            return list(ctx.research.choose(conv, body.query_id, body.picks))
        return [ctx.research.enter(conv, body.title, body.url, body.text, body.published)]
    except ResearchError as exc:
        raise _http(exc) from exc


@router.delete("/conversations/{conversation_id}/research/excerpts/{excerpt_id}")
def remove_excerpt(conversation_id: str, excerpt_id: str, request: Request, user: User = Depends(current_user)) -> dict[str, Any]:
    """Answers that were given it keep their copy."""
    ctx = get_ctx(request)
    if not ctx.research.remove(_conversation(ctx, user, conversation_id)[0], excerpt_id):
        raise HTTPException(status_code=404, detail="there is no such excerpt")
    return {"ok": True}
