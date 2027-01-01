"""The documents of a project: what was read, what was not and why, what a search finds in one of them, and new versions."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..auth.service import User
from ..core.audit import audit
from ..core.files import FileStore
from ..db import loads
from ..retrieval.parsers import FORMATS
from .deps import current_user, get_ctx, owned_project

router = APIRouter(prefix="/api", tags=["documents"])

# Uploaded files that no run of the index has seen yet are part of the list: their owner looks for them there.
_ALL = """
SELECT d.id, d.source, d.source_ref, d.path, d.title, d.mime, d.language, d.size, d.sha256, d.classification, d.status, d.error,
       d.chunk_count, d.redactions, d.updated_at, d.embedding_key, f.created_at AS uploaded_at
  FROM documents d LEFT JOIN files f ON d.source = 'upload' AND f.id = d.source_ref WHERE d.project_id = :p
UNION ALL
SELECT '', 'upload', f.id, f.filename, '', f.mime, '', f.size, f.sha256, f.classification, 'waiting', NULL, 0, 0, f.created_at, '', f.created_at
  FROM files f WHERE f.project_id = :p AND f.kind = 'document'
   AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.project_id = :p AND d.source = 'upload' AND d.source_ref = f.id)
"""
_STATES = {"all": "1", "read": "status = 'indexed'", "partly": "status = 'indexed' AND error IS NOT NULL", "not_read": "status IN ('skipped', 'error')",
           "waiting": "status NOT IN ('indexed', 'skipped', 'error')",
           "same": "sha256 != '' AND sha256 IN (SELECT sha256 FROM x WHERE sha256 != '' GROUP BY sha256 HAVING COUNT(*) > 1)"}


@router.get("/projects/{project_id}/documents")
def list_documents(project_id: str, request: Request, state: Literal["all", "read", "partly", "not_read", "waiting", "same"] = "all",
                   source: Literal["", "upload", "workspace"] = "", q: str = Query(default="", max_length=200),
                   limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0, le=1_000_000_000), user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    par: dict[str, Any] = {"p": project_id, "source": source, "q": q.strip().lower(), "limit": limit, "offset": offset}
    x = f"WITH x AS ({_ALL}) "  # fixed text, as in all statements here; every value is a parameter
    sums = ", ".join(f'COALESCE(SUM({cond}), 0) AS "{name}"' for name, cond in _STATES.items())
    counts = ctx.db.one(f"{x} SELECT {sums} FROM x", par)  # noqa: S608
    where = f" FROM x WHERE {_STATES[state]} AND (:source = '' OR source = :source) AND (:q = '' OR instr(lower(path), :q) > 0)"
    rows = [dict(r) for r in ctx.db.query(x + "SELECT *" + where + " ORDER BY source, lower(path), uploaded_at LIMIT :limit OFFSET :offset", par)]
    marks = sorted({r["sha256"] for r in rows if r["sha256"]})
    alike: dict[str, list[str]] = {}
    for i in range(0, len(marks), 400):
        part = marks[i:i + 400]
        names = ", ".join(f":h{j}" for j in range(len(part)))
        for r in ctx.db.query(f"{x} SELECT sha256, path FROM x WHERE sha256 IN ({names}) ORDER BY path",  # noqa: S608
                              {**par, **{f"h{j}": h for j, h in enumerate(part)}}):
            alike.setdefault(r["sha256"], []).append(r["path"])
    key = getattr(ctx.retrieval.embedder, "key", None)
    for r in rows:
        same = alike.get(r["sha256"], [r["path"]]).copy()
        same.remove(r["path"])
        r["same_as"] = same[:10]
        r["by_meaning"] = None if key is None or r["status"] != "indexed" else r["embedding_key"] == key
        del r["sha256"], r["embedding_key"]
    s = ctx.settings
    return {"items": rows, "total": ctx.db.scalar(x + "SELECT COUNT(*)" + where, par, 0), "counts": dict(counts) if counts else {}, "formats": FORMATS,
            "limits": {"upload_mb": s.max_upload_mb, "read_bytes": s.retrieval.max_file_bytes, "pdf_pages": s.retrieval.max_pdf_pages}}


def _document(ctx: Any, project_id: str, document_id: str) -> dict[str, Any]:
    r = ctx.db.one("SELECT * FROM documents WHERE id = ? AND project_id = ?", (document_id, project_id))
    if r is None:
        raise HTTPException(status_code=404, detail="document not found")
    return dict(r)


@router.get("/projects/{project_id}/documents/{document_id}/passages")
def document_passages(project_id: str, document_id: str, request: Request, offset: int = Query(default=0, ge=0, le=1_000_000_000),
                      user: User = Depends(current_user)) -> dict:
    """The passages as they are searched and given to a model: divided, and with secrets replaced."""
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    d = _document(ctx, project_id, document_id)
    rows = ctx.db.query("SELECT ordinal, text, start_line, end_line, symbol, metadata_json FROM chunks WHERE document_id = ? ORDER BY ordinal LIMIT 50 OFFSET ?",
                        (document_id, offset))
    return {**{k: d[k] for k in ("id", "path", "source", "language", "status", "error", "chunk_count", "redactions", "classification")},
            "passages": [{**{k: r[k] for k in ("ordinal", "text", "start_line", "end_line", "symbol")}, "page": loads(r["metadata_json"], {}).get("page")}
                         for r in rows]}


@router.post("/projects/{project_id}/documents/{document_id}/read-again")
async def read_again(project_id: str, document_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    _document(ctx, project_id, document_id)
    ctx.db.execute("UPDATE documents SET sha256 = '', mtime = 0, chunk_format = '' WHERE id = ?", (document_id,))
    return await ctx.retrieval.index_project(project_id)


@router.post("/projects/{project_id}/index/stop")
def stop_index(project_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    return {"stopping": ctx.retrieval.stop_indexing(project_id)}


class ReplaceBody(BaseModel):
    old: str = Field(max_length=80)
    new: str = Field(max_length=80)


@router.post("/projects/{project_id}/documents/replace")
def replace_document(project_id: str, body: ReplaceBody, request: Request, user: User = Depends(current_user)) -> dict:
    """An uploaded file takes the place of an earlier one. The document stays the same one, so that answers which used it can tell that it
    changed since. The earlier file is deleted, and its text is not found any more; the new one is found when the index has read it."""
    ctx = get_ctx(request)
    owned_project(ctx, user.id, project_id)
    store = FileStore(ctx.db, ctx.settings.uploads_dir, 0)
    a, b = store.get(user.id, body.old), store.get(user.id, body.new)
    if a is None or b is None or body.old == body.new or any(f["project_id"] != project_id or f["kind"] != "document" for f in (a, b)):
        raise HTTPException(status_code=404, detail="file not found")
    left = store.replace(user.id, a, b)
    if left is None:
        raise HTTPException(status_code=404, detail="file not found")
    ctx.retrieval.cache.invalidate(project_id)
    audit(ctx.db, user.id, "document_replaced", "file", body.new, size=b["size"])
    return {"ok": True, **({"left": left} if left else {})}  # contents that the disk does not give up yet
