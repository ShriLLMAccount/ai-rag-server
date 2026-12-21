"""Keyword (FTS5/BM25), vector (cosine, brute force) and hybrid (RRF) search.

Vector search loads a project's embedding matrix lazily and caches it keyed by
(project, model, index version). Brute-force cosine over float32 is adequate
for personal-scale corpora (tens of thousands of chunks); see ADR-007.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..db import Database, loads
from .embeddings import from_blob

_FTS_TOKEN = re.compile(r"[\w]+", re.UNICODE)
_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "is", "it", "for", "on", "with", "as", "be", "this",
    "that", "what", "how", "why", "where", "when", "which", "who", "does", "do", "are", "was", "can", "i",
    "you", "me", "my", "we", "our", "your", "from", "by", "at", "about", "into", "show", "tell", "explain",
}


def fts_query(text: str, max_terms: int = 24, max_joins: int = 16) -> str:
    """Build a safe FTS5 MATCH expression (quoted terms OR-ed together).

    Besides the words themselves, adjacent words are also tried joined (``smtp host`` -> ``smtp_host`` and
    ``smtphost``, ``send with retry`` -> ``send_with_retry``). The index tokenizer keeps ``_`` inside tokens and
    does not split camelCase, so an identifier such as ``smtp_host`` or ``InvoiceCalculator`` is a single token
    that a natural-language query never matches otherwise. Every term is quoted: query text cannot inject FTS
    operators.
    """
    words = [t for t in _FTS_TOKEN.findall(text.lower()) if t]
    terms = []
    seen = set()
    for t in words:
        if len(t) < 2 or t in _STOP or t in seen:
            continue
        seen.add(t)
        terms.append('"' + t.replace('"', "") + '"')
        if len(terms) >= max_terms:
            break
    joins: list[str] = []
    for n in (2, 3):
        for i in range(len(words) - n + 1):
            parts = words[i:i + n]
            if any(len(w) < 2 for w in parts):
                continue
            for cand in ("_".join(parts), "".join(parts)):
                if cand not in seen:
                    seen.add(cand)
                    joins.append('"' + cand.replace('"', "") + '"')
    return " OR ".join(terms + joins[:max_joins]) if terms else ""


@dataclass
class Hit:
    chunk_id: int
    document_id: str
    project_id: str
    path: str
    text: str
    start_line: int | None
    end_line: int | None
    symbol: str
    kind: str
    classification: str
    score: float
    sources: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def citation(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "project_id": self.project_id,
            "path": self.path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "symbol": self.symbol,
            "score": round(self.score, 5),
            "retrievers": sorted(self.sources),
            "page": self.metadata.get("page"),
        }


_CHUNK_SQL = (
    "SELECT c.id, c.document_id, c.project_id, c.path, c.text, c.start_line, c.end_line, c.symbol, c.kind,"
    " c.metadata_json, d.classification FROM chunks c JOIN documents d ON d.id = c.document_id"
)


def _row_hit(r: Any, score: float, source: str) -> Hit:
    return Hit(r["id"], r["document_id"], r["project_id"], r["path"], r["text"], r["start_line"], r["end_line"],
               r["symbol"], r["kind"], r["classification"], score, {source: score}, loads(r["metadata_json"], {}))


class VectorCache:
    """Per-project embedding matrices (float32, rows L2-normalised), bounded by total bytes.

    Loading streams rows into one preallocated matrix and normalises it in place; building a list of blobs, a
    ``vstack`` copy and a normalised copy needed ~3x the matrix size at peak (967 MB for 100k x 768-d). The most
    recently loaded entry is always kept even if it alone exceeds ``max_bytes``.
    """

    def __init__(self, max_bytes: int = 512 * 1024 * 1024) -> None:
        self._cache: dict[tuple[str, str, int], tuple[np.ndarray, np.ndarray]] = {}
        self._lock = threading.Lock()
        self.max_bytes = max_bytes

    @property
    def bytes_used(self) -> int:
        with self._lock:
            return sum(m.nbytes + i.nbytes for i, m in self._cache.values())

    @staticmethod
    def _load(db: Database, project_id: str, model_key: str) -> tuple[np.ndarray, np.ndarray]:
        n = int(db.scalar("SELECT COUNT(*) FROM embeddings WHERE project_id = ? AND model_key = ?",
                          (project_id, model_key), 0))
        if n == 0:
            return np.zeros(0, dtype=np.int64), np.zeros((0, 1), dtype=np.float32)
        ids = np.empty(n, dtype=np.int64)
        mat: np.ndarray | None = None
        i = 0
        cur = db.conn.execute("SELECT chunk_id, vector FROM embeddings WHERE project_id = ? AND model_key = ?",
                              (project_id, model_key))
        for chunk_id, blob in cur:
            v = from_blob(blob)
            if mat is None:
                mat = np.empty((n, v.shape[0]), dtype=np.float32)
            if i >= n or v.shape[0] != mat.shape[1]:
                continue  # rows added during the scan, or an inconsistent vector: skip rather than fail
            mat[i] = v
            ids[i] = chunk_id
            i += 1
        if mat is None or i == 0:
            return np.zeros(0, dtype=np.int64), np.zeros((0, 1), dtype=np.float32)
        ids, mat = ids[:i], mat[:i]
        for start in range(0, i, 16384):  # in place, in blocks: no full-size temporaries
            blk = mat[start:start + 16384]
            norms = np.sqrt(np.einsum("ij,ij->i", blk, blk))
            norms[norms == 0] = 1.0
            blk /= norms[:, None]
        return ids, mat

    def get(self, db: Database, project_id: str, model_key: str, version: int) -> tuple[np.ndarray, np.ndarray]:
        key = (project_id, model_key, version)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        ids, mat = self._load(db, project_id, model_key)
        with self._lock:
            for k in [k for k in self._cache if k[0] == project_id]:
                del self._cache[k]
            self._cache[key] = (ids, mat)
            total = sum(m.nbytes + i.nbytes for i, m in self._cache.values())
            for k in [k for k in self._cache if k != key]:  # oldest first (dicts keep insertion order)
                if total <= self.max_bytes:
                    break
                i_, m_ = self._cache.pop(k)
                total -= m_.nbytes + i_.nbytes
        return ids, mat

    def invalidate(self, project_id: str) -> None:
        with self._lock:
            for k in [k for k in self._cache if k[0] == project_id]:
                del self._cache[k]


_KEYWORD_SQL = (
    "SELECT c.id, c.document_id, c.project_id, c.path, c.text, c.start_line, c.end_line, c.symbol, c.kind,"
    " c.metadata_json, d.classification, bm25(chunks_fts, 1.0, 0.6, 1.5) AS rank"
    " FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid JOIN documents d ON d.id = c.document_id"
    " WHERE chunks_fts MATCH ? AND c.project_id IN (@MARKS@) ORDER BY rank LIMIT ?"
)


def keyword_search(db: Database, project_ids: list[str], query: str, limit: int) -> list[Hit]:
    q = fts_query(query)
    if not q or not project_ids:
        return []
    marks = ",".join("?" * len(project_ids))
    sql = _KEYWORD_SQL.replace("@MARKS@", marks)  # only "?" placeholders are inserted
    rows = db.query(
        sql,
        (q, *project_ids, limit),
    )
    return [_row_hit(r, -float(r["rank"]), "keyword") for r in rows]


def vector_search(db: Database, cache: VectorCache, project_ids: list[str], query_vec: list[float],
                  model_key: str, limit: int) -> list[Hit]:
    if not project_ids or not query_vec:
        return []
    qv = np.asarray(query_vec, dtype=np.float32)
    qn = np.linalg.norm(qv)
    if qn == 0:
        return []
    qv = qv / qn
    scored: list[tuple[float, int]] = []
    for pid in project_ids:
        st = db.one("SELECT version, embedding_model_key FROM index_state WHERE project_id = ?", (pid,))
        if st is None or st["embedding_model_key"] != model_key:
            continue
        ids, mat = cache.get(db, pid, model_key, int(st["version"]))
        if len(ids) == 0 or mat.shape[1] != qv.shape[0]:
            continue
        sims = mat @ qv
        k = min(limit, len(ids))
        top = np.argpartition(-sims, k - 1)[:k]
        scored += [(float(sims[i]), int(ids[i])) for i in top]
    scored.sort(reverse=True)
    scored = scored[:limit]
    if not scored:
        return []
    by_id = {cid: s for s, cid in scored}
    marks = ",".join("?" * len(by_id))
    rows = db.query(f"{_CHUNK_SQL} WHERE c.id IN ({marks})", tuple(by_id))
    hits = [_row_hit(r, by_id[r["id"]], "vector") for r in rows]
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits


def rrf_fuse(result_lists: list[list[Hit]], k: int = 60, limit: int = 8) -> list[Hit]:
    """Reciprocal Rank Fusion."""
    fused: dict[int, Hit] = {}
    for results in result_lists:
        for rank, h in enumerate(results):
            s = 1.0 / (k + rank + 1)
            if h.chunk_id in fused:
                fused[h.chunk_id].score += s
                fused[h.chunk_id].sources.update(h.sources)
            else:
                h2 = Hit(**{**h.__dict__, "score": s, "sources": dict(h.sources)})
                fused[h.chunk_id] = h2
    out = sorted(fused.values(), key=lambda h: h.score, reverse=True)
    return out[:limit]
