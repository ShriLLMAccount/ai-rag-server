"""Projects, conversations, messages (streaming), files and retrieval endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import shlex
import sqlite3
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from .. import outcome, privacy, sample
from ..auth.service import User
from ..core import forget, start
from ..core.audit import audit
from ..core.basis import in_words as basis_in_words
from ..core.chat import ChatError, SendOptions
from ..core.conversations import ConversationError, conversation_out
from ..core.files import FileStore, UploadError
from ..db import dumps, loads, new_id, now
from ..grounding.modes import MODES, STRICT
from ..retrieval.service import ConsentError
from ..workspace.patches import folders
from ..workspace.safefs import remove_tree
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
                             "default_grounding", "read_only", "for_code"}


def _texts(what: str, value: Any, most: int, longest: int) -> list[str]:
    if not isinstance(value, list | tuple) or not all(isinstance(x, str) for x in value):
        raise HTTPException(status_code=400, detail=f"{what} must be a list of texts")
    return [x[:longest] for x in value[:most]]


def _names(value: Any) -> list[str]:
    return [str(x)[:64] for x in value[:8]] if isinstance(value, list) else []


def _clean_project_settings(s: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in s.items() if k in _ALLOWED_PROJECT_SETTINGS}
    if "index_excludes" in out:
        out["index_excludes"] = _texts("index_excludes", out["index_excludes"], 100, 200)
    if out.get("default_grounding") is not None:
        out["default_grounding"] = _check_grounding(out["default_grounding"])
    for k, longest in (("default_provider", 64), ("default_model", 200)):
        if k in out:
            out[k] = str(out[k] or "")[:longest]
    if "fallbacks" in out:
        out["fallbacks"] = _names(out["fallbacks"])
    if "for_code" in out:  # work on code can begin with another provider than conversations do
        c = out["for_code"] if isinstance(out["for_code"], dict) else {}
        out["for_code"] = {"provider_id": str(c["provider_id"])[:64], "model": str(c.get("model") or "")[:200],
                           "fallbacks": _names(c.get("fallbacks"))} if c.get("provider_id") else None
    if "read_only" in out:
        out["read_only"] = bool(out["read_only"])
    if "test_command" in out:
        c = out["test_command"] or []
        try:
            out["test_command"] = _texts("the test command", shlex.split(c) if isinstance(c, str) else c, 64, 500)
        except ValueError as exc:  # a quotation mark that is not closed
            raise HTTPException(status_code=400, detail=f"the test command cannot be read: {exc}") from exc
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
    return get_project(_new_project(get_ctx(request), user, body, _clean_project_settings(body.settings)), request, user)


def _new_project(ctx: Any, user: User, body: ProjectBody, settings: dict[str, Any], files: dict[str, str] | None = None) -> str:
    """The record, the folder, its first files and the entry in the audit log: all of it, or nothing. A project that is there although its creation
    was reported as failed would be made a second time."""
    pid, t, before = new_id("p_"), now(), outcome.files_so_far()
    try:
        with ctx.db.tx() as c:
            c.execute(
                "INSERT INTO projects(id, owner_id, name, description, classification, settings_json, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (pid, user.id, body.name.strip(), body.description, _check_classification(body.classification), dumps(settings), t, t),
            )
            audit(ctx.db, user.id, "project_created", "project", pid)
            if ctx.workspace is not None:
                ctx.workspace.ensure(pid)
                for path, text in (files or {}).items():
                    ctx.workspace.write(pid, path, text)
    except BaseException:
        # If the record may be stored all the same, its folder stays. A start finds it, and never deletes a folder that it does not know.
        noted = outcome.current()
        if ctx.workspace is not None and not (noted is not None and noted.unknown) and remove_tree(ctx.settings.workspaces_dir / pid):
            outcome.undone(before)
        raise
    return pid


@router.post("/projects/sample")
def create_sample_project(request: Request, user: User = Depends(current_user)) -> dict:
    """A small invented project for trying things out, and questions about it whose answers are known."""
    ctx = get_ctx(request)
    body = ProjectBody(name=sample.NAME, classification="public")
    pid = _new_project(ctx, user, body, {**_clean_project_settings(body.settings), "sample": True}, sample.files())  # "sample": its questions can be shown again
    return {**get_project(pid, request, user), **sample_project(user)}


@router.get("/start")
def first_steps(request: Request, user: User = Depends(current_user)) -> dict:
    """What this user has already tried, for the page "First steps"."""
    return start.state(get_ctx(request), user)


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
        with ctx.db.tx():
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
    _end_answers(ctx, "conversation_id IN (SELECT id FROM conversations WHERE project_id = ?)", project_id)
    ctx.agent.remove_project_runs(project_id)
    store = FileStore(ctx.db, ctx.settings.uploads_dir, 0)
    with ctx.db.tx():
        files = store.release(user.id, project_id)
        copies = [r["id"] for r in ctx.db.query("SELECT id FROM projects WHERE parent_id = ?", (project_id,))]  # what a run of the agent could not remove
        patches = ctx.db.query("SELECT id FROM patches WHERE project_id = ? OR project_id IN (SELECT id FROM projects WHERE parent_id = ?)", (project_id, project_id))
        forget.worker_jobs_of(ctx.db, "c.project_id = ?", project_id)
        if ctx.retrieval.has_documents(project_id):
            forget.owe_scrub(ctx.db)
        ctx.db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        # In the same transaction: the clean-up removes the workspace of a project only if this says that it was deleted.
        for p in (project_id, *copies):
            audit(ctx.db, user.id, "project_deleted", "project", p)
    ctx.retrieval.cache.invalidate(project_id)
    left = store.remove_contents(files)
    # Whoever is writing into the workspace at this moment comes first.
    with ctx.workspace.lock(project_id):
        left += sum(not remove_tree(d) for d in (*(d for p in patches for d in folders(ctx.settings, p["id"])), *(ctx.settings.workspaces_dir / p for p in (project_id, *copies)))
                    if d.is_dir() and not d.is_symlink())
    return {"ok": True, **_left(left)}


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
    choose_provider: bool = False  # without provider_id: begin with the project's, or the one used last


class ConversationPatch(BaseModel):
    pinned: bool | None = None
    project_id: str | None = None  # null, if it is sent: no project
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
        out["fallbacks"] = _texts("fallbacks", s["fallbacks"] or [], 8, 64)
    if "params" in s and isinstance(s["params"], dict):
        out["params"] = {k: s["params"][k] for k in ("max_tokens", "temperature", "top_p", "seed")
                         if k in s["params"]}
    if "use_retrieval" in s:
        out["use_retrieval"] = bool(s["use_retrieval"])
    for k in ("local_only", "use_memory", "web_research"):
        if k in s:
            out[k] = bool(s[k])
    return out


_conv_out = conversation_out


def _refused(exc: ChatError | ConversationError) -> HTTPException:
    details = getattr(exc, "details", None)
    return HTTPException(status_code=exc.status, detail={"message": exc.message, **details} if details else exc.message)


@router.get("/conversations")
def list_conversations(request: Request, project_id: str | None = None, mode: str | None = None,
                       q: str = Query(default="", max_length=200), user: User = Depends(current_user)) -> list[dict]:
    """``q``: words that have to occur in the title or in a message."""
    return get_ctx(request).chat.conversations.list(user.id, project_id=project_id, mode=mode, text=q)


@router.post("/conversations")
def create_conversation(body: ConversationBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    if body.project_id:
        owned_project(ctx, user.id, body.project_id)
    if body.provider_id and ctx.providers.get_config(body.provider_id) is None:
        raise HTTPException(status_code=400, detail="unknown provider")
    cid = new_id("c_")
    t = now()
    cls = _check_classification(body.classification)
    if body.choose_provider and not body.provider_id:
        project_cls = ctx.db.scalar("SELECT classification FROM projects WHERE id = ?", (body.project_id,)) if body.project_id else None
        begins = ctx.chat.beginning(user.id, body.project_id, privacy.most_restrictive([cls, project_cls]), "code" if body.mode == "code" else "chat")
        body.provider_id, body.model = begins.provider_id, begins.model
        if begins.fallbacks:  # those that the project names. They stand in the settings of the conversation, where they can be seen and changed
            body.settings = {"fallbacks": begins.fallbacks, **body.settings}
    ctx.db.execute(
        "INSERT INTO conversations(id, owner_id, project_id, mode, title, classification, system_prompt, provider_id,"
        " model, settings_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid, user.id, body.project_id, body.mode, body.title.strip() or "New conversation",
         cls, body.system_prompt, body.provider_id, body.model,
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
    with contextlib.suppress(sqlite3.Error):  # with a full disk the conversation can still be read
        ctx.chat.settle(conversation_id)
    conv["searching"] = ctx.generations.asked(user.id, conversation_id)  # before the messages: what is no longer in here has been stored by then, or refused
    conv["messages"] = ctx.chat.history(conversation_id)
    versions = ctx.chat.conversations.version_counts(conversation_id)
    for m in conv["messages"]:
        m["basis"], m["versions"] = ctx.chat.basis(m), versions.get(m["id"], 0)
    conv["summary"] = ctx.chat.summary(conversation_id)
    if conv["forked_from"]:
        conv["forked_from_title"] = ctx.db.scalar("SELECT title FROM conversations WHERE id = ? AND owner_id = ?", (conv["forked_from"], user.id))
    ctx.retrieval.citation_states([c for m in conv["messages"] for c in m.get("citations") or []])
    conv["grounding"], conv["target"] = ctx.chat.mode_of(conv), ctx.chat.target(conv)
    return conv


@router.patch("/conversations/{conversation_id}")
def update_conversation(conversation_id: str, body: ConversationPatch, request: Request,
                        user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        conv = ctx.chat.get_conversation(user.id, conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    with ctx.db.tx():  # everything that was asked for, or nothing of it
        fields: dict[str, Any] = {}
        if body.pinned is not None:
            ctx.db.execute("UPDATE conversations SET pinned_at = ? WHERE id = ?", (now() if body.pinned else None, conversation_id))  # no use of it: same place in the list
        if "project_id" in body.model_fields_set and (body.project_id or None) != conv["project_id"]:
            project = owned_project(ctx, user.id, body.project_id) if body.project_id else None
            try:
                conv |= ctx.chat.conversations.move(conv, project)
            except ConversationError as exc:
                raise _refused(exc) from exc
            audit(ctx.db, user.id, "conversation_moved", "conversation", conversation_id, project=conv["project_id"])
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
    return {**out, "grounding": ctx.chat.mode_of(out), "target": ctx.chat.target(out)}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """The conversation, what was attached to it, and an answer that is being written: nobody would read it, and it can cost money."""
    ctx = get_ctx(request)
    conv = ctx.db.one("SELECT project_id FROM conversations WHERE id = ? AND owner_id = ?", (conversation_id, user.id))
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    _end_answers(ctx, "conversation_id = ?", conversation_id)
    store = FileStore(ctx.db, ctx.settings.uploads_dir, 0)
    with ctx.db.tx():
        alone = store.release(user.id, conv["project_id"], conversation_id)
        forget.worker_jobs_of(ctx.db, "c.id = ?", conversation_id)
        ctx.db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return {"ok": True, "attachments": len(alone), **_left(store.remove_contents(alone))}


def _left(n: int) -> dict[str, Any]:
    """For the answer to a deletion. The records are gone, so nothing shows or uses it any more; but the disk still has it, and that is said."""
    return {"left": n, "note": f"{n} file(s) could not be removed from the disk yet. Nothing uses them any more, no backup takes them along, and the"
                               " clean-up tries again every hour. If it stays so, the administrator can see them with: airag cleanup --dry-run"} if n else {"left": 0}


def _end_answers(ctx: Any, where: str, value: str) -> None:
    for r in ctx.db.query(f"SELECT id FROM messages WHERE status = 'streaming' AND {where}", (value,)):  # noqa: S608 - fixed texts
        ctx.generations.cancel(r["id"])


def _literal(name: Any) -> str:
    """A title or a file name in a Markdown document: it stays the text that it is. Strangers write the titles of web pages."""
    return re.sub(r"([\\`*_\[\]<>#|!~])", r"\\\1", " ".join(str(name or "").split()))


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
    for m in msgs:
        m["basis"] = ctx.chat.basis(m)
    if format == "json":
        body = json.dumps({"conversation": conv, "messages": msgs, "summary": ctx.chat.summary(conversation_id)}, indent=2, default=str)
        return PlainTextResponse(body, media_type="application/json", headers={
            "Content-Disposition": f'attachment; filename="{safe_title}.json"'})
    lines = [f"# {_literal(conv['title'])}", "", f"_Classification: {conv['classification']}_", ""]
    for m in msgs:
        who = "User" if m["role"] == "user" else f"Assistant ({m.get('provider_id') or '?'} / {m.get('model') or '?'})"
        lines += [f"## {who}", "", m["content"], ""]
        if m["basis"]:
            lines += [f"_{basis_in_words(m['basis'])}_", ""]
        for c in m.get("citations") or []:
            if c.get("kind") == "web":
                seen = datetime.fromtimestamp(c["retrieved_at"], UTC).strftime("%Y-%m-%d")
                lines.append(f"- [{c.get('n')}] from the web: {_literal(c.get('path'))}, <{c.get('url')}>, seen {seen}")
                continue
            lines.append(f"- [{c.get('n')}] {_literal(c.get('path'))} {c.get('start_line') or ''}-{c.get('end_line') or ''}")
        if m["status"] != "complete":
            lines.append(f"_(status: {m['status']})_")
        lines.append("")
    return PlainTextResponse("\n".join(lines), media_type="text/markdown", headers={
        "Content-Disposition": f'attachment; filename="{safe_title}.md"'})


# ---------------------------------------------------------------------------
# Messages / streaming
# ---------------------------------------------------------------------------
class GivenFile(BaseModel):
    """A file of the project that the model is to see, or some of its lines."""

    path: str = Field(min_length=1, max_length=1024)
    start: int | None = Field(default=None, ge=1)
    end: int | None = Field(default=None, ge=1)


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
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)  # for a changed question: left out means the ones it had
    files: list[GivenFile] = Field(default_factory=list, max_length=8)  # of the project; the same holds for them
    web: list[str] = Field(default_factory=list, max_length=8)  # excerpts from web pages that the user has chosen; the same holds for them
    stream: bool = True
    request_id: str = Field(default="", max_length=64)  # chosen by the page, to stop the request before it has an answer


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


def _opts(body: SendBody, *, keep_files: bool = False) -> SendOptions:
    return SendOptions(provider_id=body.provider_id, model=body.model, fallbacks=body.fallbacks,
                       grounding=body.grounding, use_retrieval=body.use_retrieval, retrieval_mode=body.retrieval_mode, top_k=body.top_k,
                       params=body.params, local_only=body.local_only, request_id=body.request_id,
                       attachment_ids=None if keep_files and "attachment_ids" not in body.model_fields_set else body.attachment_ids,
                       files=None if keep_files and "files" not in body.model_fields_set else [f.model_dump() for f in body.files],
                       web=None if keep_files and "web" not in body.model_fields_set else body.web)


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
        if gen and gen.done and r["status"] == "streaming":  # the disk does not take the answer yet; it is here, and it was paid for
            outcome.missing("answer")
            return {**res, "content": gen.text, "status": gen.final["status"], "error": gen.final["error"], "grounding_report": gen.final["grounding"], "stored": False}
        return {**res, "content": r["content"], "status": r["status"], "error": r["error"],
                "grounding_report": loads(r["grounding_json"], None)}
    return StreamingResponse(_stream_generation(ctx, res["message_id"]), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})


@router.post("/conversations/{conversation_id}/regenerate")
async def regenerate(conversation_id: str, body: SendBody, request: Request, user: User = Depends(current_user)) -> Any:
    ctx = get_ctx(request)
    try:
        res = await ctx.chat.regenerate(user.id, conversation_id, _opts(body, keep_files=True))
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail={"message": exc.message, **exc.details}) from exc
    return await _respond(ctx, res, body.stream)


class WithdrawBody(BaseModel):
    request_id: str = Field(min_length=1, max_length=64)


@router.post("/conversations/{conversation_id}/withdraw")
async def withdraw_request(conversation_id: str, body: WithdrawBody, request: Request, user: User = Depends(current_user)) -> dict:
    """Stop a question that was sent a moment ago. The page knows no message to stop until the search in the documents is over."""
    ctx = get_ctx(request)
    try:
        ctx.chat.get_conversation(user.id, conversation_id)
    except ChatError as exc:
        raise _refused(exc) from exc
    return {"ok": True, "cancelled": ctx.generations.withdraw(user.id, body.request_id)}


@router.post("/conversations/{conversation_id}/preview")
async def preview_message(conversation_id: str, body: SendBody, request: Request, user: User = Depends(current_user)) -> dict:
    """What a model would be given for this message, word for word. Nothing is sent and nothing is stored."""
    try:
        return await get_ctx(request).chat.preview(user.id, conversation_id, body.content, _opts(body))
    except ChatError as exc:
        raise _refused(exc) from exc


class SummaryBody(BaseModel):
    text: str = Field(min_length=1, max_length=6000)


@router.post("/conversations/{conversation_id}/summary")
async def write_summary(conversation_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """Ask the model of this conversation for a summary of its first part. This is a request like any other, with its cost."""
    try:
        return await get_ctx(request).chat.summarize(user.id, conversation_id, SendOptions())
    except ChatError as exc:
        raise _refused(exc) from exc


@router.put("/conversations/{conversation_id}/summary")
def change_summary(conversation_id: str, body: SummaryBody, request: Request, user: User = Depends(current_user)) -> dict | None:
    try:
        return get_ctx(request).chat.edit_summary(user.id, conversation_id, body.text)
    except ChatError as exc:
        raise _refused(exc) from exc


@router.delete("/conversations/{conversation_id}/summary")
def remove_summary(conversation_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    try:
        get_ctx(request).chat.edit_summary(user.id, conversation_id, None)
    except ChatError as exc:
        raise _refused(exc) from exc
    return {"ok": True}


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
    gen = ctx.generations.get(message_id)
    if not cancelled and r["status"] == "streaming" and not (gen and gen.done):  # (a finished one waits for room on the disk)
        # Orphaned (e.g. after a crash before startup recovery): mark it explicitly.
        ctx.db.execute("UPDATE messages SET status='cancelled', updated_at=? WHERE id=?", (now(), message_id))
    return {"ok": True, "cancelled": cancelled}


@router.delete("/messages/{message_id}")
def delete_message(message_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    try:
        done = ctx.chat.conversations.delete_message(dict(_owned_message(ctx, user.id, message_id)), FileStore(ctx.db, ctx.settings.uploads_dir, 0))
    except ConversationError as exc:
        raise _refused(exc) from exc
    return {"ok": True, **done, **_left(done["left"])}


@router.post("/messages/{message_id}/edit")
async def edit_message(message_id: str, body: SendBody, request: Request, user: User = Depends(current_user)) -> Any:
    """Send a changed version of an earlier question. It and what followed are set aside and can still be read."""
    ctx = get_ctx(request)
    try:
        res = await ctx.chat.edit(user.id, message_id, body.content, _opts(body, keep_files=True))
    except ChatError as exc:
        raise HTTPException(status_code=exc.status, detail={"message": exc.message, **exc.details}) from exc
    return await _respond(ctx, res, body.stream)


@router.get("/messages/{message_id}/versions")
def message_versions(message_id: str, request: Request, user: User = Depends(current_user)) -> list[dict]:
    ctx = get_ctx(request)
    return ctx.chat.conversations.versions(_owned_message(ctx, user.id, message_id)["conversation_id"], message_id)


@router.post("/messages/{message_id}/fork")
def fork_conversation(message_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """A new conversation that goes on from this message."""
    ctx = get_ctx(request)
    try:
        cid = ctx.chat.conversations.fork(user.id, message_id)
    except ConversationError as exc:
        raise _refused(exc) from exc
    return _conv_out(ctx.db.one("SELECT * FROM conversations WHERE id = ?", (cid,)))


# ---------------------------------------------------------------------------
# Files (attachments and project documents)
# ---------------------------------------------------------------------------
@router.post("/files")
def upload_file(request: Request, file: UploadFile = File(...), project_id: str | None = Form(None),
                conversation_id: str | None = Form(None), classification: str | None = Form(None),
                kind: str = Form("attachment"), once: bool = Form(False), user: User = Depends(current_user)) -> dict:
    """``once``: a document whose content the project has already is not stored a second time; the answer names the one that is there."""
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
                         conversation_id=conversation_id, classification=cls, kind=kind,
                         once=once and kind == "document")
    except UploadError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    if rec.get("already_there"):
        return rec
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
    if not store.path(f).is_file():
        raise HTTPException(status_code=404, detail="the content of this file is no longer on the server")
    inline_ok = f["mime"] in ("image/png", "image/jpeg", "image/gif", "image/webp")
    return FileResponse(store.path(f), media_type=f["mime"] if inline_ok else "application/octet-stream",
                        filename=f["filename"], content_disposition_type="inline" if inline_ok else "attachment")


@router.get("/files/{file_id}/text")
def file_text(file_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """The beginning of what can be read in a file, for a look at it before it is sent."""
    ctx = get_ctx(request)
    f = FileStore(ctx.db, ctx.settings.uploads_dir, 0).get(user.id, file_id)
    if f is None:
        raise HTTPException(status_code=404, detail="file not found")
    return {**{k: f[k] for k in ("id", "filename", "mime", "size", "classification")}, **ctx.chat.file_text(f)}


@router.delete("/files/{file_id}")
def delete_file(file_id: str, request: Request, anyway: bool = False, user: User = Depends(current_user)) -> dict:
    """For good, with everything that a search knew of it. An attachment that other conversations use as well (one goes on from the other) is
    refused with their number and names, unless ``anyway`` is set: then it is gone for all of them."""
    ctx = get_ctx(request)
    store = FileStore(ctx.db, ctx.settings.uploads_dir, 0)
    f = store.get(user.id, file_id)
    if f is None:
        raise HTTPException(status_code=404, detail="file not found")
    others = store.used_elsewhere(f)
    if others and not anyway:
        raise HTTPException(status_code=409, detail={
            "message": f"{len(others)} other conversation(s) use this file as well and would lose it. Nothing was deleted", "used_by": others[:20], "used_by_count": len(others)})
    left = store.delete(user.id, file_id)
    if left is None:  # by another request at the same moment
        raise HTTPException(status_code=404, detail="file not found")
    if f["project_id"]:
        ctx.retrieval.cache.invalidate(f["project_id"])
    return {"ok": True, **_left(left)}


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
