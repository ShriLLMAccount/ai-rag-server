"""Projects, conversations, messages (streaming), files and retrieval endpoints."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from .. import privacy, sample
from ..auth.service import User
from ..core.audit import audit
from ..core.chat import ChatError, SendOptions
from ..core.files import FileStore, UploadError
from ..db import dumps, loads, new_id, now
from ..grounding.modes import MODES, STRICT
from ..retrieval.service import ConsentError
from .deps import current_user, get_ctx, owned_project

router = APIRouter(prefix="/api", tags=["chat"])


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------
class ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    classification: str = "private"
    settings: dict[str, Any] = Field(default_factory=dict)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    classification: str | None = None
    settings: dict[str, Any] | None = None


def _check_classification(value: str) -> str:
    try:
        return privacy.validate_classification(value)
    except privacy.ClassificationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _check_grounding(value: Any) -> str:
    if value not in MODES:
        raise HTTPException(status_code=400, detail=f"grounding must be one of {', '.join(MODES)}")
    return str(value)


_ALLOWED_PROJECT_SETTINGS = {"index_excludes", "default_provider", "default_model", "fallbacks", "test_command",
                             "default_grounding"}


def _clean_project_settings(s: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in s.items() if k in _ALLOWED_PROJECT_SETTINGS}
    if "index_excludes" in out:
        out["index_excludes"] = [str(x)[:200] for x in list(out["index_excludes"])[:100]]
    if out.get("default_grounding") is not None:
        out["default_grounding"] = _check_grounding(out["default_grounding"])
    if "fallbacks" in out:
        out["fallbacks"] = [str(x)[:64] for x in list(out["fallbacks"])[:8]]
    if "test_command" in out:
        out["test_command"] = [str(x)[:500] for x in list(out["test_command"])[:64]]
    return out


@router.get("/projects")
def list_projects(request: Request, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    rows = ctx.db.query("SELECT * FROM projects WHERE owner_id = ? AND kind = 'user' ORDER BY updated_at DESC", (user.id,))
    out = []
    for r in rows:
        d = dict(r)
        d["settings"] = loads(d.pop("settings_json"), {})
        d["workspace_exists"] = (ctx.settings.workspaces_dir / d["id"]).is_dir()
        out.append(d)
    return out


@router.post("/projects")
def create_project(body: ProjectBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    pid = new_id("p_")
    t = now()
    ctx.db.execute(
        "INSERT INTO projects(id, owner_id, name, description, classification, settings_json, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (pid, user.id, body.name.strip(), body.description, _check_classification(body.classification),
         dumps(_clean_project_settings(body.settings)), t, t),
    )
    if ctx.workspace is not None:
        ctx.workspace.ensure(pid)
    audit(ctx.db, user.id, "project_created", "project", pid)
    return get_project(pid, request, user)


@router.post("/projects/sample")
def create_sample_project(request: Request, user: User = Depends(current_user)) -> dict:
    """A small invented project for trying things out, and questions about it whose answers are known."""
    ctx = get_ctx(request)
    p = create_project(ProjectBody(name=sample.NAME, classification="public"), request, user)
    for path, text in sample.files().items():
        ctx.workspace.write(p["id"], path, text)
    p["settings"] = {**p["settings"], "sample": True}  # so that its questions can be shown again
    ctx.db.execute("UPDATE projects SET settings_json = ? WHERE id = ?", (dumps(p["settings"]), p["id"]))
    return {**p, **sample_project(user)}


@router.get("/projects/sample")
def sample_project(user: User = Depends(current_user)) -> dict:
    """What can be asked about the sample project."""
    q = sample.questions()
    return {"questions": [x["ask"] for x in q["questions"]], "agent_request": q["agent"]["request"], "test_command": " ".join(q["agent"]["test"])}


@router.get("/projects/{project_id}")
def get_project(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    p = owned_project(ctx, user.id, project_id)
    p["settings"] = loads(p.pop("settings_json"), {})
    p["index"] = ctx.retrieval.state(project_id)
    return p


@router.patch("/projects/{project_id}")
def update_project(project_id: str, body: ProjectPatch, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    p = owned_project(ctx, user.id, project_id)
    fields: dict[str, Any] = {}
    if body.name is not None:
        fields["name"] = body.name.strip()
    if body.description is not None:
        fields["description"] = body.description
    if body.classification is not None:
        fields["classification"] = _check_classification(body.classification)
    if body.settings is not None:
        merged = {**loads(p["settings_json"], {}), **_clean_project_settings(body.settings)}
        fields["settings_json"] = dumps(merged)
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        ctx.db.execute(f"UPDATE projects SET {sets}, updated_at = ? WHERE id = ?",  # noqa: S608 - fixed keys
                       (*fields.values(), now(), project_id))
        if "classification" in fields:
            # Documents inherit the project classification; force re-evaluation on next index.
            ctx.db.execute("UPDATE documents SET classification = ? WHERE project_id = ? AND source = 'workspace'",
                           (fields["classification"], project_id))
        audit(ctx.db, user.id, "project_updated", "project", project_id, fields=sorted(fields))
    return get_project(project_id, request, user)


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    files = ctx.db.query("SELECT storage_name FROM files WHERE project_id = ?", (project_id,))
    patches = ctx.db.query("SELECT id FROM patches WHERE project_id = ?", (project_id,))
    ctx.agent.remove_project_runs(project_id)
    ctx.db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    for f in files:
        (ctx.settings.uploads_dir / f["storage_name"]).unlink(missing_ok=True)
    for p in patches:
        shutil.rmtree(ctx.settings.patch_backups_dir / p["id"], ignore_errors=True)
    ws = ctx.settings.workspaces_dir / project_id
    if ws.is_dir() and not ws.is_symlink():
        shutil.rmtree(ws, ignore_errors=True)
    ctx.retrieval.cache.invalidate(project_id)
    audit(ctx.db, user.id, "project_deleted", "project", project_id)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------
class ConversationBody(BaseModel):
    title: str = Field(default="New conversation", max_length=200)
    project_id: str | None = None
    mode: str = Field(default="chat", pattern="^(chat|code)$")
    classification: str = "private"
    system_prompt: str = Field(default="", max_length=20000)
    provider_id: str | None = None
    model: str | None = Field(default=None, max_length=200)
    settings: dict[str, Any] = Field(default_factory=dict)


class ConversationPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    classification: str | None = None
    system_prompt: str | None = Field(default=None, max_length=20000)
    provider_id: str | None = None
    model: str | None = Field(default=None, max_length=200)
    settings: dict[str, Any] | None = None


def _clean_conv_settings(s: dict[str, Any], mode: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if s.get("grounding") is not None:
        out["grounding"] = _check_grounding(s["grounding"])
        if mode == "code" and out["grounding"] == STRICT:
            raise HTTPException(status_code=400, detail="strict grounding is not available in code conversations:"
                                                        " proposed changes are new text, not statements about sources")
    if "fallbacks" in s:
        out["fallbacks"] = [str(x)[:64] for x in list(s["fallbacks"])[:8]]
    if "params" in s and isinstance(s["params"], dict):
        out["params"] = {k: s["params"][k] for k in ("max_tokens", "temperature", "top_p", "seed")
                         if k in s["params"]}
    if "use_retrieval" in s:
        out["use_retrieval"] = bool(s["use_retrieval"])
    if "local_only" in s:
        out["local_only"] = bool(s["local_only"])
    return out


def _conv_out(r: Any) -> dict[str, Any]:
    d = dict(r)
    d["settings"] = loads(d.pop("settings_json"), {})
    return d


@router.get("/conversations")
def list_conversations(request: Request, project_id: str | None = None, mode: str | None = None,
                       user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    sql = "SELECT * FROM conversations WHERE owner_id = ?"
    params: list[Any] = [user.id]
    if project_id:
        sql += " AND project_id = ?"
        params.append(project_id)
    if mode:
        sql += " AND mode = ?"
        params.append(mode)
    else:
        sql += " AND mode != 'agent'"   # carries the notebook jobs of an agent run, shown there
    rows = ctx.db.query(sql + " ORDER BY updated_at DESC LIMIT 500", params)
    return [_conv_out(r) for r in rows]


@router.post("/conversations")
def create_conversation(body: ConversationBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    if body.project_id:
        owned_project(ctx, user.id, body.project_id)
    if body.provider_id and ctx.providers.get_config(body.provider_id) is None:
        raise HTTPException(status_code=400, detail="unknown provider")
    cid = new_id("c_")
    t = now()
    ctx.db.execute(
        "INSERT INTO conversations(id, owner_id, project_id, mode, title, classification, system_prompt, provider_id,"
        " model, settings_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid, user.id, body.project_id, body.mode, body.title.strip() or "New conversation",
         _check_classification(body.classification), body.system_prompt, body.provider_id, body.model,
         dumps(_clean_conv_settings(body.settings, body.mode)), t, t),
    )
    return _conv_out(ctx.db.one("SELECT * FROM conversations WHERE id = ?", (cid,)))


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        conv = ctx.chat.get_conversation(user.id, conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    conv["messages"] = ctx.chat.history(conversation_id)
    ctx.retrieval.citation_states([c for m in conv["messages"] for c in m.get("citations") or []])
    conv["grounding"] = ctx.chat.mode_of(conv)
    return conv


@router.patch("/conversations/{conversation_id}")
def update_conversation(conversation_id: str, body: ConversationPatch, request: Request,
                        user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        conv = ctx.chat.get_conversation(user.id, conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    fields: dict[str, Any] = {}
    if body.title is not None:
        fields["title"] = body.title.strip() or "Untitled"
    if body.classification is not None:
        fields["classification"] = _check_classification(body.classification)
    if body.system_prompt is not None:
        fields["system_prompt"] = body.system_prompt
    if "provider_id" in body.model_fields_set:
        if body.provider_id and ctx.providers.get_config(body.provider_id) is None:
            raise HTTPException(status_code=400, detail="unknown provider")
        fields["provider_id"] = body.provider_id or None
    if "model" in body.model_fields_set:
        fields["model"] = body.model or None
    if body.settings is not None:
        fields["settings_json"] = dumps({**conv["settings"], **_clean_conv_settings(body.settings, conv["mode"])})
    if fields:
        sets = ", ".join(f"{k} = ?" for k in fields)
        ctx.db.execute(f"UPDATE conversations SET {sets}, updated_at = ? WHERE id = ?",  # noqa: S608 - fixed keys
                       (*fields.values(), now(), conversation_id))
    out = _conv_out(ctx.db.one("SELECT * FROM conversations WHERE id = ?", (conversation_id,)))
    return {**out, "grounding": ctx.chat.mode_of(out)}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    cur = ctx.db.execute("DELETE FROM conversations WHERE id = ? AND owner_id = ?", (conversation_id, user.id))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="conversation not found")
    return {"ok": True}


@router.get("/conversations/{conversation_id}/export")
def export_conversation(conversation_id: str, request: Request, format: str = "markdown",
                        user: User = Depends(current_user)) -> Any:
    ctx = get_ctx(request)
    try:
        conv = ctx.chat.get_conversation(user.id, conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    msgs = ctx.chat.history(conversation_id)
    safe_title = re.sub(r"[^A-Za-z0-9._-]+", "_", conv["title"])[:60] or "conversation"
    if format == "json":
        body = json.dumps({"conversation": conv, "messages": msgs}, indent=2, default=str)
        return PlainTextResponse(body, media_type="application/json", headers={
            "Content-Disposition": f'attachment; filename="{safe_title}.json"'})
    lines = [f"# {conv['title']}", "", f"_Classification: {conv['classification']}_", ""]
    for m in msgs:
        who = "User" if m["role"] == "user" else f"Assistant ({m.get('provider_id') or '?'} / {m.get('model') or '?'})"
        lines += [f"## {who}", "", m["content"], ""]
        for c in m.get("citations") or []:
            lines.append(f"- [{c.get('n')}] {c.get('path')} {c.get('start_line') or ''}-{c.get('end_line') or ''}")
        if m["status"] != "complete":
            lines.append(f"_(status: {m['status']})_")
        lines.append("")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown", headers={
        "Content-Disposition": f'attachment; filename="{safe_title}.md"'})


# ---------------------------------------------------------------------------
# Messages / streaming
# ---------------------------------------------------------------------------
class SendBody(BaseModel):
    content: str = Field(default="", max_length=200_000)
    provider_id: str | None = None
    model: str | None = Field(default=None, max_length=200)
    fallbacks: list[str] | None = None
    grounding: Literal["general", "assisted", "strict"] | None = None  # null: the conversation's setting
    use_retrieval: bool | None = None  # the older switch; false means grounding "general"
    retrieval_mode: str = Field(default="hybrid", pattern="^(hybrid|keyword|vector)$")
    top_k: int | None = Field(default=None, ge=1, le=50)
    params: dict[str, Any] | None = None
    local_only: bool = False
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)
    stream: bool = True


def _sse(ev: dict[str, Any]) -> bytes:
    return f"data: {json.dumps(ev, default=str)}\n\n".encode()


async def _stream_generation(ctx: Any, message_id: str, from_event: int = 0) -> Any:
    gen = ctx.generations.get(message_id)
    if gen is None:
        r = ctx.db.one("SELECT * FROM messages WHERE id = ?", (message_id,))
        if r is not None:
            yield _sse({"type": "snapshot", "text": r["content"]})
            yield _sse({"type": "end", "status": r["status"], "error": r["error"],
                        "grounding": loads(r["grounding_json"], None),
                        "provider_id": r["provider_id"], "model": r["model"]})
        return
    async for ev in gen.subscribe(from_event):
        yield _sse(ev)


def _opts(body: SendBody) -> SendOptions:
    return SendOptions(provider_id=body.provider_id, model=body.model, fallbacks=body.fallbacks,
                       grounding=body.grounding, use_retrieval=body.use_retrieval, retrieval_mode=body.retrieval_mode, top_k=body.top_k,
                       params=body.params, local_only=body.local_only, attachment_ids=body.attachment_ids)


@router.post("/conversations/{conversation_id}/messages")
async def send_message(conversation_id: str, body: SendBody, request: Request,
                       user: User = Depends(current_user)) -> Any:
    ctx = get_ctx(request)
    try:
        res = await ctx.chat.send(user.id, conversation_id, body.content, _opts(body))
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail={"message": exc.message, **exc.details}) from exc
    return await _respond(ctx, res, body.stream)


async def _respond(ctx: Any, res: dict[str, Any], stream: bool) -> Any:
    if not stream:
        gen = ctx.generations.get(res["message_id"])
        if gen and gen.task:
            await asyncio.shield(gen.task)
        r = ctx.db.one("SELECT content, status, error, grounding_json FROM messages WHERE id = ?", (res["message_id"],))
        return {**res, "content": r["content"], "status": r["status"], "error": r["error"],
                "grounding_report": loads(r["grounding_json"], None)}
    return StreamingResponse(_stream_generation(ctx, res["message_id"]), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})


@router.post("/conversations/{conversation_id}/regenerate")
async def regenerate(conversation_id: str, body: SendBody, request: Request, user: User = Depends(current_user)) -> Any:
    ctx = get_ctx(request)
    try:
        res = await ctx.chat.regenerate(user.id, conversation_id, _opts(body))
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail={"message": exc.message, **exc.details}) from exc
    return await _respond(ctx, res, body.stream)


def _owned_message(ctx: Any, user_id: str, message_id: str) -> Any:
    r = ctx.db.one("SELECT m.* FROM messages m JOIN conversations c ON c.id = m.conversation_id"
                   " WHERE m.id = ? AND c.owner_id = ?", (message_id, user_id))
    if r is None:
        raise HTTPException(status_code=404, detail="message not found")
    return r


@router.get("/messages/{message_id}/stream")
async def resume_stream(message_id: str, request: Request, from_event: int = 0,
                        user: User = Depends(current_user)) -> Any:
    ctx = get_ctx(request)
    _owned_message(ctx, user.id, message_id)
    return StreamingResponse(_stream_generation(ctx, message_id, max(0, from_event)), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})


@router.post("/messages/{message_id}/cancel")
def cancel_message(message_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    r = _owned_message(ctx, user.id, message_id)
    cancelled = ctx.generations.cancel(message_id)
    if not cancelled and r["status"] == "streaming":
        # Orphaned (e.g. after a crash before startup recovery): mark it explicitly.
        ctx.db.execute("UPDATE messages SET status='cancelled', updated_at=? WHERE id=?", (now(), message_id))
    return {"ok": True, "cancelled": cancelled}


@router.delete("/messages/{message_id}")
def delete_message(message_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    r = _owned_message(ctx, user.id, message_id)
    if r["status"] == "streaming":
        raise HTTPException(status_code=409, detail="cannot delete a message that is still streaming")
    ctx.db.execute("DELETE FROM messages WHERE id = ?", (message_id,))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Files (attachments and project documents)
# ---------------------------------------------------------------------------
@router.post("/files")
def upload_file(request: Request, file: UploadFile = File(...), project_id: str | None = Form(None),
                conversation_id: str | None = Form(None), classification: str | None = Form(None),
                kind: str = Form("attachment"), user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    if kind not in ("attachment", "document"):
        raise HTTPException(status_code=400, detail="kind must be attachment or document")
    base_cls = "private"
    if project_id:
        base_cls = owned_project(ctx, user.id, project_id)["classification"]
    if conversation_id:
        c = ctx.db.one("SELECT project_id, classification FROM conversations WHERE id = ? AND owner_id = ?",
                       (conversation_id, user.id))
        if c is None:
            raise HTTPException(status_code=404, detail="conversation not found")
        if project_id and c["project_id"] and c["project_id"] != project_id:
            raise HTTPException(status_code=400, detail="conversation belongs to a different project")
        base_cls = privacy.most_restrictive([base_cls, c["classification"]])
    if kind == "document" and not project_id:
        raise HTTPException(status_code=400, detail="documents must belong to a project")
    cls = privacy.most_restrictive([base_cls, _check_classification(classification)]) if classification else base_cls
    store = FileStore(ctx.db, ctx.settings.uploads_dir, ctx.settings.max_upload_mb * 1024 * 1024)
    try:
        rec = store.save(user.id, file.file, file.filename or "upload", project_id=project_id,
                         conversation_id=conversation_id, classification=cls, kind=kind)
    except UploadError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    audit(ctx.db, user.id, "file_uploaded", "file", rec["id"], size=rec["size"], kind=kind)
    return rec


@router.get("/files")
def list_files(request: Request, project_id: str | None = None, conversation_id: str | None = None,
               user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    sql = "SELECT id, filename, mime, size, sha256, project_id, conversation_id, classification, kind, created_at" \
          " FROM files WHERE owner_id = ?"
    params: list[Any] = [user.id]
    if project_id:
        sql += " AND project_id = ?"
        params.append(project_id)
    if conversation_id:
        sql += " AND conversation_id = ?"
        params.append(conversation_id)
    return [dict(r) for r in ctx.db.query(sql + " ORDER BY created_at DESC LIMIT 1000", params)]


@router.get("/files/{file_id}/content")
def download_file(file_id: str, request: Request, user: User = Depends(current_user)) -> Any:
    ctx = get_ctx(request)
    store = FileStore(ctx.db, ctx.settings.uploads_dir, 0)
    f = store.get(user.id, file_id)
    if f is None:
        raise HTTPException(status_code=404, detail="file not found")
    inline_ok = f["mime"] in ("image/png", "image/jpeg", "image/gif", "image/webp")
    return FileResponse(store.path(f), media_type=f["mime"] if inline_ok else "application/octet-stream",
                        filename=f["filename"], content_disposition_type="inline" if inline_ok else "attachment")


@router.delete("/files/{file_id}")
def delete_file(file_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    store = FileStore(ctx.db, ctx.settings.uploads_dir, 0)
    f = store.get(user.id, file_id)
    if f is None:
        raise HTTPException(status_code=404, detail="file not found")
    store.delete(user.id, file_id)
    if f["project_id"]:
        ctx.db.execute("DELETE FROM documents WHERE project_id = ? AND source = 'upload' AND source_ref = ?",
                       (f["project_id"], file_id))
        ctx.retrieval.cache.invalidate(f["project_id"])
    return {"ok": True}


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------
class SearchBody(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=8, ge=1, le=50)
    mode: str = Field(default="hybrid", pattern="^(hybrid|keyword|vector)$")


@router.post("/projects/{project_id}/index")
async def index_project(project_id: str, request: Request, force: bool = False, retry_refused: bool = False,
                        agree: str = Query(default="", max_length=64), user: User = Depends(current_user)) -> dict:
    """``agree``: the value of ``embedding.consent`` that the caller has shown to the owner. It allows the text of this project to
    be sent to that embedding model at that address. Without it, documents are indexed for keyword search only.

    ``force``: build everything again. ``retry_refused``: try the documents again that the embedding model did not take.

    A failing embedder does not fail the run: ``embedding.error`` says what happened, and the next run goes on from there."""
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    if agree:
        try:
            ctx.retrieval.agree(project_id, agree)
        except ConsentError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        st = ctx.retrieval.embedding_status(project_id, rebuild=force)
        audit(ctx.db, user.id, "embedding_agreed", "project", project_id, provider=st.get("provider"), host=st.get("host"),
              model=st.get("model"), documents=st["waiting"], characters=st["waiting_characters"])
    return await (ctx.retrieval.reindex(project_id) if force else ctx.retrieval.index_project(project_id, retry_refused=retry_refused))


@router.delete("/projects/{project_id}/index/consent")
def withdraw_consent(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """From now on nothing of this project is sent to the embedding model. What was sent before cannot be called back."""
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    ctx.retrieval.withdraw(project_id)
    audit(ctx.db, user.id, "embedding_withdrawn", "project", project_id)
    return ctx.retrieval.embedding_status(project_id)


@router.get("/projects/{project_id}/index")
def index_status(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    st = ctx.retrieval.state(project_id)
    st["recent_documents"] = [dict(r) for r in ctx.db.query(
        "SELECT id, source, path, language, size, status, error, chunk_count, redactions, updated_at"
        " FROM documents WHERE project_id = ? ORDER BY updated_at DESC LIMIT 200", (project_id,))]
    return st


@router.post("/projects/{project_id}/search")
async def search_project(project_id: str, body: SearchBody, request: Request,
                         user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    p = owned_project(ctx, user.id, project_id)
    hits, info = await ctx.retrieval.search([project_id], body.query, top_k=body.top_k,
                                            classification=p["classification"], mode=body.mode)
    return {"info": info, "results": [{**h.citation(), "text": h.text[:2000], "kind": h.kind} for h in hits]}
