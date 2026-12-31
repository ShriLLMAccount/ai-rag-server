"""Evaluations, for administrators: they use the computer for a long time and can use up the limits of a provider."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..auth.service import User
from ..evaluation.service import EvaluationError
from .deps import admin_user, get_ctx

router = APIRouter(prefix="/api/evaluations")


class QualityBody(BaseModel):
    dataset: str = Field(max_length=80)
    provider_id: str = Field(max_length=80)
    model: str = Field("", max_length=200)
    title: str = Field("", max_length=200)
    repetitions: int = Field(1, ge=1, le=5)
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int | None = Field(None, ge=16, le=16000)
    seed: int | None = Field(None, ge=0, le=2**31)
    grounding: str = Field("strict", max_length=20)
    retrieval: str = Field("hybrid", max_length=20)
    top_k: int | None = Field(None, ge=1, le=50)
    embedder: str = Field("words", max_length=20)
    reranker: bool = False
    max_cost_usd: float | None = Field(None, ge=0, le=1000)
    categories: list[str] = Field(default_factory=list, max_length=50)
    token: str = Field("", max_length=64)


class AppBody(BaseModel):
    only: list[str] = Field(default_factory=list, max_length=100)
    repetitions: int = Field(1, ge=1, le=5)


class ResumeBody(BaseModel):
    repeat_uncertain: bool = False


class CodeBody(BaseModel):
    digest: str = Field(max_length=64)


class JudgeBody(BaseModel):
    outcome: str = Field("", max_length=10)
    note: str = Field("", max_length=1000)


def _service(request: Request) -> Any:
    return get_ctx(request).evaluations


def _fail(exc: EvaluationError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/options")
def options(request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    return dict(_service(request).options())


@router.get("")
def list_evaluations(request: Request, kind: str = Query("", max_length=20), dataset: str = Query("", max_length=80), user: User = Depends(admin_user)) -> list[dict[str, Any]]:
    return list(_service(request).list(user.id, kind=kind, dataset=dataset))


@router.post("/preview")
def preview(body: QualityBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """What would be sent where, at most. Sends nothing. Its ``token`` is needed to start."""
    try:
        return dict(_service(request).preview(body.model_dump()))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.post("")
async def create(body: QualityBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).create(user.id, body.model_dump()))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.post("/app")
async def create_app_test(body: AppBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).create_app(user.id, only=body.only, repetitions=body.repetitions))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.get("/compare")
def compare(request: Request, a: str = Query(max_length=60), b: str = Query(max_length=60), user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).compare(user.id, a, b))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.get("/{evaluation_id}")
def get_one(evaluation_id: str, request: Request, items: bool = True, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).get(user.id, evaluation_id, items=items))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.delete("/{evaluation_id}")
def delete(evaluation_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, bool]:
    try:
        _service(request).delete(user.id, evaluation_id)
    except EvaluationError as exc:
        raise _fail(exc) from exc
    return {"ok": True}


@router.post("/{evaluation_id}/cancel")
async def cancel(evaluation_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).cancel(user.id, evaluation_id))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.post("/{evaluation_id}/resume")
async def resume(evaluation_id: str, body: ResumeBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).resume(user.id, evaluation_id, repeat_uncertain=body.repeat_uncertain))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.post("/{evaluation_id}/finish")
def finish(evaluation_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).finish(user.id, evaluation_id))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.post("/{evaluation_id}/answers")
def read_answers(evaluation_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """Open the single answers of a held-out set. It is remembered that this set was read."""
    try:
        return dict(_service(request).read_answers(user.id, evaluation_id))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.get("/{evaluation_id}/code")
def code(evaluation_id: str, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    """What the model wrote and what would run, for reading before the approval."""
    try:
        return dict(_service(request).code(user.id, evaluation_id))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.post("/{evaluation_id}/code")
async def run_code(evaluation_id: str, body: CodeBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).run_code(user.id, evaluation_id, body.digest))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.patch("/{evaluation_id}/items/{item_id}")
def judge(evaluation_id: str, item_id: int, body: JudgeBody, request: Request, user: User = Depends(admin_user)) -> dict[str, Any]:
    try:
        return dict(_service(request).judge(user.id, evaluation_id, item_id, body.outcome, body.note))
    except EvaluationError as exc:
        raise _fail(exc) from exc


@router.get("/{evaluation_id}/export")
def export(evaluation_id: str, request: Request, format: str = Query("json", pattern="^(json|csv)$"), user: User = Depends(admin_user)) -> Any:
    s = _service(request)
    try:
        if format == "csv":
            return PlainTextResponse(s.table(user.id, evaluation_id), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{_name(evaluation_id)}.csv"'})
        return s.report(user.id, evaluation_id)
    except EvaluationError as exc:
        raise _fail(exc) from exc


def _name(eid: str) -> str:
    return "evaluation-" + "".join(c for c in eid if c.isalnum())[:20]
