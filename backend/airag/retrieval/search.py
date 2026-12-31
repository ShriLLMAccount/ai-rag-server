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


PREFIX_MIN = 6  # shorter beginnings are shared by unrelated words (claim / claimed_amount, car / carrier)


def _forms(word: str) -> list[str]:
    """The word and its regular English forms: ``closing`` -> close, closes, closed, closing. The index stores whole
    words; forms that do not exist cost nothing."""
    if len(word) < 3 or not word.isascii() or not word.isalpha():
        return [word]
    base = word
    if word.endswith("ies") and len(word) > 4:
        base = word[:-3] + "y"
    elif word.endswith(("sses", "shes", "ches", "xes")):
        base = word[:-2]
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
        base = word[:-1]
    else:
        for suffix in ("ing", "ed"):
            if word.endswith(suffix) and len(word) - len(suffix) >= 3:
                base = word[:-len(suffix)]
    bases = [base]
    if base != word and word.endswith(("ing", "ed")):
        bases.append(base + "e")                                    # closing -> close
        if len(base) > 3 and base[-1] == base[-2]:
            bases.append(base[:-1])                                 # stopping -> stop
    out = [word]
    for b in bases:
        if b.endswith("e"):
            out += [b, b + "s", b + "d", b[:-1] + "ing"]
        elif b.endswith("y") and b[-2:-1] not in "aeiou":
            out += [b, b[:-1] + "ies", b[:-1] + "ied", b + "ing"]
        else:
            out += [b, b + ("es" if b.endswith(("s", "sh", "ch", "x")) else "s"), b + "ed", b + "ing"]
    return list(dict.fromkeys(out))


def _term(word: str) -> list[str]:
    """The FTS5 phrases for one word: its forms, or for long words everything that begins like them, so that
    ``segments`` also finds ``segment_max_bytes``."""
    forms = _forms(word)
    root = min(forms, key=len)
    if len(root) >= PREFIX_MIN and root.isalpha():
        return [f'"{root}"*']
    return [f'"{f}"' for f in forms]


def fts_query(text: str, max_terms: int = 24, max_joins: int = 16) -> str:
    return " OR ".join(fts_phrases(text, max_terms, max_joins))


def fts_phrases(text: str, max_terms: int = 24, max_joins: int = 16) -> list[str]:
    """Build a safe FTS5 MATCH expression (quoted terms OR-ed together).

    Each word is searched with its regular forms (``_term``). Adjacent words are also tried joined (``smtp host`` ->
    ``smtp_host`` and ``smtphost``, ``send with retry`` -> ``send_with_retry``): the index tokenizer keeps ``_``
    inside tokens and does not split camelCase, so an identifier such as ``smtp_host`` or ``InvoiceCalculator`` is a
    single token that a natural-language query never matches otherwise. Every term is quoted: query text cannot inject
    FTS operators.
    """
    words = [t for t in _FTS_TOKEN.findall(text.lower()) if t]
    terms: list[str] = []
    seen = set()
    n_words = 0
    for t in words:
        if len(t) < 2 or t in _STOP or t in seen:
            continue
        seen.add(t)
        terms += _term(t)
        n_words += 1
        if n_words >= max_terms:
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
    return terms + joins[:max_joins] if terms else []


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
    title: str = ""
    document_sha256: str = ""
    outdated: str = ""  # why the document says about itself that it is not current

    def citation(self) -> dict[str, Any]:
        """The stored record of this passage. ``chunk_id`` changes with every re-index of the document; the document
        id, its content hash and the excerpt (added by ``assemble_context``) are what stays meaningful."""
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "document_sha256": self.document_sha256,
            "project_id": self.project_id,
            "path": self.path,
            "title": self.title,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "symbol": self.symbol,
            "chunk_kind": self.kind,
            "score": round(self.score, 5),
            "retrievers": sorted(self.sources),
            "page": self.metadata.get("page"),
            "outdated": self.outdated,
        }


_CHUNK_SQL = (
    "SELECT c.id, c.document_id, c.project_id, c.path, c.text, c.start_line, c.end_line, c.symbol, c.kind,"
    " c.metadata_json, d.classification, d.title, d.sha256 FROM chunks c JOIN documents d ON d.id = c.document_id"
)


def _row_hit(r: Any, score: float, source: str) -> Hit:
    return Hit(r["id"], r["document_id"], r["project_id"], r["path"], r["text"], r["start_line"], r["end_line"],
               r["symbol"], r["kind"], r["classification"], score, {source: score}, loads(r["metadata_json"], {}),
               r["title"], r["sha256"])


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


# The best ones first, then their text: sorting the matches together with their text took time in proportion to it.
_KEYWORD_SQL = (
    "SELECT c.id, bm25(chunks_fts, 1.0, 0.6, 1.5) AS rank FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid"
    " WHERE chunks_fts MATCH ? AND c.project_id IN (@MARKS@) ORDER BY rank LIMIT ?"
)


def keyword_search(db: Database, project_ids: list[str], query: str, limit: int) -> list[Hit]:
    # Ranking looks at every phrase for every match, so forms and joined words that the index does not contain are left out.
    # They could not match anything; the order of the results is the same.
    # (Looking up a beginning costs as much as using it, so these stay.)
    phrases = [p for p in fts_phrases(query) if project_ids and (
        p.endswith("*") or db.one("SELECT 1 FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT 1", (p,)))]
    if not phrases:
        return []
    marks = ",".join("?" * len(project_ids))
    sql = _KEYWORD_SQL.replace("@MARKS@", marks)  # only "?" placeholders are inserted
    rank = {r["id"]: -float(r["rank"]) for r in db.query(sql, (" OR ".join(phrases), *project_ids, limit))}
    if not rank:
        return []
    rows = {r["id"]: r for r in db.query(f"{_CHUNK_SQL} WHERE c.id IN ({','.join('?' * len(rank))})", tuple(rank))}
    return [_row_hit(rows[i], score, "keyword") for i, score in rank.items() if i in rows]


def _accounted(model_key: str) -> tuple[str, str, str]:
    """The values of ``documents.embedding_key`` that need no further work for an embedder.

    Its own key: the vectors are there. ``skip:``: it was not approved for the document's classification, so nothing was sent.
    ``fail:``: it refused this document (too long, for example) although it works; asking again would end the same way."""
    return model_key, "skip:" + model_key, "fail:" + model_key


def vector_coverage(db: Database, project_id: str, model_key: str) -> tuple[int, int]:
    """(documents accounted for under ``model_key``, documents that have chunks).

    Anything less than all means an interrupted or not-yet-run re-embedding, and the vectors must not be used as if they
    were the whole index.
    """
    r = db.one("SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN embedding_key IN (?, ?, ?) THEN 1 ELSE 0 END), 0) AS ok"
               " FROM documents WHERE project_id = ? AND status = 'indexed' AND chunk_count > 0",
               (*_accounted(model_key), project_id))
    return int(r["ok"]), int(r["total"])


def without_vectors(db: Database, project_ids: list[str], model_key: str) -> int:
    """Documents that only keyword search can find."""
    marks = ",".join("?" * len(project_ids))
    sql = ("SELECT COUNT(*) FROM documents WHERE status = 'indexed' AND chunk_count > 0 AND embedding_key != ?"  # noqa: S608
           f" AND project_id IN ({marks})")
    return int(db.scalar(sql, (model_key, *project_ids), 0)) if project_ids else 0


def vectors_ready(db: Database, project_id: str, model_key: str, notes: list[str]) -> bool:
    """May the stored vectors of the project be compared with a question? If not, ``notes`` says why."""
    st = db.one("SELECT embedding_model_key FROM index_state WHERE project_id = ?", (project_id,))
    if st is None:
        return False
    if st["embedding_model_key"] != model_key:
        notes.append("vectors for the current embedding model have not been built for this project yet"
                     " (run a re-index; keyword search is unaffected)")
        return False
    ok, total = vector_coverage(db, project_id, model_key)
    if ok < total:
        notes.append(f"the vector index is incomplete ({ok} of {total} documents embedded with the current model;"
                     " update the index)")
        return False
    return db.scalar("SELECT 1 FROM embeddings WHERE project_id = ? AND model_key = ? LIMIT 1", (project_id, model_key)) is not None


def vector_search(db: Database, cache: VectorCache, project_ids: list[str], query_vec: list[float],
                  model_key: str, limit: int, notes: list[str] | None = None, min_score: float = 0.0) -> list[Hit]:
    """Cosine search over the vectors stored under ``model_key`` only.

    Never raises for an unusable index: it explains in ``notes`` why a project contributed nothing (model not built
    yet, incomplete re-embedding, dimension mismatch) so the caller can say so instead of silently returning less.
    """
    notes = notes if notes is not None else []
    if not project_ids or not query_vec:
        return []
    qv = np.asarray(query_vec, dtype=np.float32)
    if not np.all(np.isfinite(qv)):
        notes.append("the query embedding contained non-finite numbers")
        return []
    qn = np.linalg.norm(qv)
    if qn == 0:
        return []
    qv = qv / qn
    scored: list[tuple[float, int]] = []
    for pid in project_ids:
        if not vectors_ready(db, pid, model_key, notes):
            continue
        version = db.scalar("SELECT version FROM index_state WHERE project_id = ?", (pid,), 0)
        ids, mat = cache.get(db, pid, model_key, int(version))
        if len(ids) == 0:
            continue
        if mat.shape[1] != qv.shape[0]:
            notes.append(f"dimension mismatch: stored vectors have {mat.shape[1]} dimensions, the query has"
                         f" {qv.shape[0]}; the embedding model behind the provider changed - rebuild the index")
            continue
        sims = mat @ qv
        k = min(limit, len(ids))
        top = np.argpartition(-sims, k - 1)[:k]
        scored += [(float(sims[i]), int(ids[i])) for i in top if min_score <= 0 or float(sims[i]) >= min_score]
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


def rrf_fuse(result_lists: list[list[Hit]], k: int = 60, limit: int = 8,
             weights: list[float] | None = None) -> list[Hit]:
    """Weighted Reciprocal Rank Fusion: each list contributes ``weight / (k + rank)``.

    Explainable on purpose: a hit's score is the sum of its per-retriever reciprocal-rank terms, and ``sources``
    keeps each retriever's own score (BM25 for keyword, cosine for vector).
    """
    fused: dict[int, Hit] = {}
    for li, results in enumerate(result_lists):
        w = weights[li] if weights and li < len(weights) else 1.0
        for rank, h in enumerate(results):
            s = w / (k + rank + 1)
            if h.chunk_id in fused:
                fused[h.chunk_id].score += s
                fused[h.chunk_id].sources.update(h.sources)
            else:
                h2 = Hit(**{**h.__dict__, "score": s, "sources": dict(h.sources)})
                fused[h.chunk_id] = h2
    out = sorted(fused.values(), key=lambda h: h.score, reverse=True)
    return out[:limit]


_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def _name_tokens(text: str) -> set[str]:
    """Words of a path or symbol, with snake_case and camelCase split (``InvoiceCalculator`` -> invoice, calculator)."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text.replace("_", " "))
    return {w.lower() for w in _WORD.findall(spaced) if len(w) >= 3}


def path_symbol_boost(hits: list[Hit], query: str, weight: float, k: int = 60) -> list[Hit]:
    """Add up to ``weight`` rank-1 reciprocal-rank credits to hits whose file path or symbol name contains the
    query's words. ``weight`` 0 is a no-op. The matched fraction is recorded in ``sources['path_symbol']``."""
    if weight <= 0 or not hits:
        return hits
    q = {w for w in _name_tokens(query) if w not in _STOP}
    if not q:
        return hits
    unit = weight / (k + 1)
    for h in hits:
        names = _name_tokens(h.path) | _name_tokens(h.symbol or "")
        overlap = len(q & names) / len(q)
        if overlap > 0:
            h.score += unit * overlap
            h.sources["path_symbol"] = round(overlap, 3)
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits
