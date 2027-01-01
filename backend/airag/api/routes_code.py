"""Coding workspace endpoints: files, archives, patches, executions, git."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..auth.service import User
from ..core.audit import audit
from ..gitops.service import GitError
from ..sandbox.service import ExecutionError
from ..workspace.archives import ArchiveError
from ..workspace.patches import PatchError, extract_edits
from ..workspace.service import WorkspaceError
from .deps import Told, current_user, get_ctx, owned_project

router = APIRouter(prefix="/api/projects/{project_id}", tags=["code"])


def _err(exc: Exception) -> HTTPException:
    status = getattr(exc, "status", 400)
    msg = getattr(exc, "message", None) or str(exc)
    if more := getattr(exc, "more", None):
        return Told(status_code=status, detail=msg, more=more)
    return HTTPException(status_code=status, detail=msg)


def _proj(request: Request, user: User, project_id: str) -> Any:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    if ctx.workspace is None:
        raise HTTPException(status_code=503, detail="workspace support unavailable")
    return ctx


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------
@router.get("/files/tree")
def tree(project_id: str, request: Request, path: str = "", user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        entries = ctx.workspace.tree(project_id, path, 5001)
        return {"entries": entries[:5000], "more": len(entries) > 5000, "usage": ctx.workspace.usage(project_id)}
    except WorkspaceError as exc:
        raise _err(exc) from exc


@router.get("/files/content")
def read_file(project_id: str, path: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        return ctx.workspace.read(project_id, path)
    except WorkspaceError as exc:
        raise _err(exc) from exc


class WriteBody(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    content: str = Field(max_length=5 * 1024 * 1024)
    expected_sha256: str | None = Field(default=None, max_length=64)
    create: bool = True
    new: bool = False  # refuse if the file exists


@router.put("/files/content")
def write_file(project_id: str, body: WriteBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        res = ctx.workspace.write(project_id, body.path, body.content, expected_sha256=body.expected_sha256,
                                  create=body.create, new=body.new)
    except WorkspaceError as exc:
        raise _err(exc) from exc
    audit(ctx.db, user.id, "file_written", "project", project_id, path=res["path"], size=res["size"])
    return res


class PathBody(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


class DeleteBody(PathBody):
    forever: bool = False


class RenameBody(BaseModel):
    src: str = Field(min_length=1, max_length=1024)
    dst: str = Field(min_length=1, max_length=1024)


@router.post("/files/mkdir")
def mkdir(project_id: str, body: PathBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        ctx.workspace.mkdir(project_id, body.path)
    except WorkspaceError as exc:
        raise _err(exc) from exc
    return {"ok": True}


@router.post("/files/delete")
def delete(project_id: str, body: DeleteBody, request: Request, user: User = Depends(current_user)) -> dict:
    """What is deleted is kept like the backup of a patch, and ``patch_id`` brings it back (revert). Status 422: it cannot be kept; whoever
    wants to delete it all the same says ``forever``."""
    ctx = _proj(request, user, project_id)
    kept = {"files": 0, "patch_id": ""}
    try:
        if body.forever:
            ctx.workspace.delete(project_id, body.path)
        else:
            kept = ctx.patches.delete_path(project_id, body.path, user.id)
    except (WorkspaceError, PatchError) as exc:
        raise _err(exc) from exc
    audit(ctx.db, user.id, "file_deleted", "project", project_id, path=body.path, forever=body.forever)
    return {"ok": True, "files": kept["files"], "patch_id": kept["patch_id"]}


@router.post("/files/rename")
def rename(project_id: str, body: RenameBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        ctx.workspace.rename(project_id, body.src, body.dst)
    except WorkspaceError as exc:
        raise _err(exc) from exc
    return {"ok": True}


@router.post("/files/upload")
def upload(project_id: str, request: Request, file: UploadFile = File(...), path: str = Form(""), replace: bool = Form(False),
           user: User = Depends(current_user)) -> dict:
    """Upload a single file into the workspace at ``path`` (directory) / original name. 409: there is one, and ``replace`` was not said."""
    ctx = _proj(request, user, project_id)
    from ..core.files import sanitize_filename

    name = sanitize_filename(file.filename or "upload")
    target = f"{path.strip('/')}/{name}" if path.strip("/") else name
    limit = ctx.settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail="file too large")
    try:
        res = ctx.workspace.put_bytes(project_id, target, data, limit, replace=replace)
    except WorkspaceError as exc:
        raise _err(exc) from exc
    rel = res["path"]
    audit(ctx.db, user.id, "workspace_upload", "project", project_id, path=rel, size=len(data))
    return res


@router.post("/archive/import")
def import_archive(project_id: str, request: Request, file: UploadFile = File(...), prefix: str = Form(""),
                   overwrite: bool = Form(False), user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    limit = ctx.settings.max_upload_mb * 1024 * 1024
    fd, tmp = tempfile.mkstemp(prefix="import-", suffix=".bin", dir=ctx.settings.tmp_dir)
    try:
        size = 0
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = file.file.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail="archive too large")
                out.write(chunk)
        from pathlib import Path

        report = ctx.workspace.import_archive(project_id, Path(tmp), prefix=prefix, overwrite=overwrite)
    except (ArchiveError, WorkspaceError) as exc:
        raise HTTPException(status_code=getattr(exc, "status", 400), detail=str(exc)) from exc
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    audit(ctx.db, user.id, "archive_imported", "project", project_id, files=len(report.files),
          skipped=len(report.skipped))
    return report.to_dict()


@router.get("/archive/export")
def export_archive(project_id: str, request: Request, path: str = "", include_git: bool = False,
                   user: User = Depends(current_user)) -> StreamingResponse:
    ctx = _proj(request, user, project_id)
    try:
        gen = ctx.workspace.export(project_id, path, include_git=include_git)
    except (WorkspaceError, ArchiveError) as exc:
        raise _err(exc) from exc
    return StreamingResponse(gen, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{project_id}.zip"'})


# ---------------------------------------------------------------------------
# Patches
# ---------------------------------------------------------------------------
class ProposeBody(BaseModel):
    title: str = Field(default="Proposed change", max_length=200)
    description: str = Field(default="", max_length=5000)
    edits: dict[str, str | None] = Field(default_factory=dict)
    diff: str | None = Field(default=None, max_length=5_000_000)


@router.get("/patches")
def list_patches(project_id: str, request: Request, user: User = Depends(current_user)) -> list[dict]:
    ctx = _proj(request, user, project_id)
    return ctx.patches.list(project_id)


@router.post("/patches")
def propose_patch(project_id: str, body: ProposeBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    from ..workspace.patches import parse_unified_diff

    try:
        return ctx.patches.propose(project_id, body.edits, title=body.title, description=body.description,
                                   origin="user", created_by=user.id,
                                   diffs=parse_unified_diff(body.diff) if body.diff else None)
    except (PatchError, WorkspaceError) as exc:
        raise _err(exc) from exc


@router.post("/patches/from-message/{message_id}")
def patch_from_message(project_id: str, message_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """Turn edits proposed in an assistant message into a patch proposal (NOT applied)."""
    ctx = _proj(request, user, project_id)
    m = ctx.db.one("SELECT m.*, c.project_id AS cp FROM messages m JOIN conversations c ON c.id = m.conversation_id"
                   " WHERE m.id = ? AND c.owner_id = ? AND m.role = 'assistant'", (message_id, user.id))
    if m is None or m["cp"] != project_id:
        raise HTTPException(status_code=404, detail="message not found in this project")
    edits, diffs = extract_edits(m["content"])
    if not edits and not diffs:
        raise HTTPException(status_code=400, detail="no file edits found in the message")
    try:
        return ctx.patches.propose(project_id, edits, diffs=diffs, title="Model-proposed change",
                                   description=f"Extracted from assistant message {message_id}",
                                   origin=f"model:{m['provider_id']}/{m['model']}", created_by=user.id,
                                   conversation_id=m["conversation_id"])
    except (PatchError, WorkspaceError) as exc:
        raise _err(exc) from exc


@router.get("/patches/{patch_id}")
def get_patch(project_id: str, patch_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        p = ctx.patches.get(project_id, patch_id)
        p["stale_files"] = ctx.patches.check_stale(project_id, patch_id) if p["status"] == "proposed" else []
        return p
    except PatchError as exc:
        raise _err(exc) from exc


class SplitBody(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)


@router.post("/patches/{patch_id}/split")
def split_patch(project_id: str, patch_id: str, body: SplitBody, request: Request, user: User = Depends(current_user)) -> dict:
    """Keep only some files in a proposal. The others become a second proposal; nothing is applied or thrown away."""
    ctx = _proj(request, user, project_id)
    try:
        return ctx.patches.split(project_id, patch_id, body.paths, user.id)
    except PatchError as exc:
        raise _err(exc) from exc


class DecisionBody(BaseModel):
    approve: bool


@router.post("/patches/{patch_id}/decision")
def decide_patch(project_id: str, patch_id: str, body: DecisionBody, request: Request,
                 user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        if body.approve:
            return ctx.patches.apply(project_id, patch_id, user.id)
        return ctx.patches.reject(project_id, patch_id, user.id)
    except PatchError as exc:
        raise _err(exc) from exc


@router.post("/patches/{patch_id}/finish")
def finish_patch(project_id: str, patch_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """Bring a patch in order whose application was interrupted and whose files could not all be put back at once. The server does the same by
    itself every few seconds and when it starts."""
    ctx = _proj(request, user, project_id)
    try:
        return ctx.patches.finish(project_id, patch_id)
    except PatchError as exc:
        raise _err(exc) from exc


@router.post("/patches/{patch_id}/revert")
def revert_patch(project_id: str, patch_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        return ctx.patches.revert(project_id, patch_id, user.id)
    except PatchError as exc:
        raise _err(exc) from exc


# ---------------------------------------------------------------------------
# Executions (sandboxed)
# ---------------------------------------------------------------------------
class ExecBody(BaseModel):
    model_config = ConfigDict(extra="forbid")  # who asks for another image, or misspells a limit, must hear that it does not count

    command: str | None = Field(default=None, max_length=8000)
    argv: list[str] | None = Field(default=None, max_length=128)
    timeout_s: int | None = Field(default=None, ge=1, le=86400)
    memory_mb: int | None = Field(default=None, ge=64)
    cpus: float | None = Field(default=None, gt=0)
    network: bool = False
    origin: str = Field(default="user", pattern="^(user|model)$")


@router.get("/executions")
def list_executions(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return {"enabled": ctx.executions.enabled, "backend": ctx.settings.sandbox.backend,
            "items": ctx.executions.list(project_id)}


@router.post("/executions")
async def request_execution(project_id: str, body: ExecBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        return ctx.executions.request(project_id, command=body.command, argv=body.argv, origin=body.origin,
                                      user_id=user.id, timeout_s=body.timeout_s, memory_mb=body.memory_mb,
                                      cpus=body.cpus, network=body.network)
    except ExecutionError as exc:
        raise _err(exc) from exc


@router.get("/executions/{exec_id}")
def get_execution(project_id: str, exec_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        return ctx.executions.get(project_id, exec_id)
    except ExecutionError as exc:
        raise _err(exc) from exc


@router.post("/executions/{exec_id}/decision")
async def decide_execution(project_id: str, exec_id: str, body: DecisionBody, request: Request,
                     user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        if body.approve:
            return ctx.executions.approve(project_id, exec_id, user.id)
        return ctx.executions.reject(project_id, exec_id, user.id)
    except ExecutionError as exc:
        raise _err(exc) from exc


@router.post("/executions/{exec_id}/cancel")
async def cancel_execution(project_id: str, exec_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    try:
        return await ctx.executions.cancel(project_id, exec_id, user.id)
    except ExecutionError as exc:
        raise _err(exc) from exc


@router.get("/executions/{exec_id}/stream")
async def stream_execution(project_id: str, exec_id: str, request: Request,
                           user: User = Depends(current_user)) -> StreamingResponse:
    ctx = _proj(request, user, project_id)
    try:
        ctx.executions.get(project_id, exec_id)
    except ExecutionError as exc:
        raise _err(exc) from exc

    async def gen() -> Any:
        async for ev in ctx.executions.subscribe(project_id, exec_id):
            yield f"data: {json.dumps(ev)}\n\n".encode()

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


# ---------------------------------------------------------------------------
# Git
# ---------------------------------------------------------------------------
def _git_call(fn: Any, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except (GitError, WorkspaceError) as exc:
        raise _err(exc) from exc


@router.get("/git/status")
def git_status(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.status, project_id)


@router.get("/git/log")
def git_log(project_id: str, request: Request, limit: int = 50, path: str | None = None, user: User = Depends(current_user)) -> list:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.log, project_id, limit, path)


@router.get("/git/commits/{sha}")
def git_commit_diff(project_id: str, sha: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.commit_diff, project_id, sha)


@router.get("/git/branches")
def git_branches(project_id: str, request: Request, user: User = Depends(current_user)) -> list:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.branches, project_id)


@router.get("/git/diff")
def git_diff(project_id: str, request: Request, staged: bool = False, path: str | None = None,
             user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return {"diff": _git_call(ctx.git.diff, project_id, staged=staged, path=path)}


@router.post("/git/init")
def git_init(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.init, project_id)


class CloneBody(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    branch: str | None = Field(default=None, max_length=200)


@router.post("/git/clone")
def git_clone(project_id: str, body: CloneBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    res = _git_call(ctx.git.clone, project_id, body.url, body.branch)
    audit(ctx.db, user.id, "git_cloned", "project", project_id, url=body.url)
    return res


class BranchBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    checkout: bool = True


@router.post("/git/branches")
def git_branch(project_id: str, body: BranchBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.create_branch, project_id, body.name, body.checkout)


@router.post("/git/checkout")
def git_checkout(project_id: str, body: BranchBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.checkout, project_id, body.name)


class CommitBody(BaseModel):
    message: str = Field(min_length=1, max_length=10000)
    paths: list[str] | None = None


@router.post("/git/commit")
def git_commit(project_id: str, body: CommitBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    res = _git_call(ctx.git.commit, project_id, body.message, paths=body.paths, author_name=user.username,
                    author_email=f"{user.username}@localhost.invalid")
    audit(ctx.db, user.id, "git_commit", "project", project_id, sha=res["commit"]["sha"])
    return res


class PushBody(BaseModel):
    branch: str = Field(min_length=1, max_length=200)
    remote: str = Field(default="origin", max_length=64)
    confirm: bool = False


@router.post("/git/push")
def git_push(project_id: str, body: PushBody, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    res = _git_call(ctx.git.push, project_id, body.branch, confirm=body.confirm, remote=body.remote)
    audit(ctx.db, user.id, "git_push", "project", project_id, branch=body.branch, remote=body.remote)
    return res


@router.post("/git/sanitize")
def git_sanitize(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    res = _git_call(ctx.git.sanitize, project_id)
    audit(ctx.db, user.id, "git_sanitized", "project", project_id)
    return res


@router.get("/git/pr-draft")
def git_pr_draft(project_id: str, base: str, head: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = _proj(request, user, project_id)
    return _git_call(ctx.git.pr_draft, project_id, base, head)
