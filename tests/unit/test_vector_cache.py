"""Vector cache memory behaviour (AUD-023): loading must not copy the embedding matrix several times,
and the cache must be bounded by bytes rather than by the number of projects."""

from __future__ import annotations

import tracemalloc
from pathlib import Path

import numpy as np

from airag.config import load_settings
from airag.core.context import build_context
from airag.db import now
from airag.retrieval.embeddings import to_blob
from airag.retrieval.search import VectorCache


def _fill(tmp_path: Path, n: int, dim: int, project: str = "p_" + "a" * 32):
    ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(tmp_path / "data"), "AIRAG_LOG_JSON": "false"}))
    u = ctx.auth.create_user("vc" + project[2:6], "synthetic-password-1234")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                   (project, u.id, "vc", now(), now()))
    ctx.db.execute("INSERT INTO documents(id, project_id, source, source_ref, path, size, sha256, mtime, classification,"
                   " status, created_at, updated_at) VALUES (?,?,'workspace','a','a',1,'x',0,'private','indexed',0,0)",
                   ("d_" + project[2:8], project))
    rng = np.random.default_rng(5)
    vecs = rng.standard_normal((n, dim)).astype("float32")
    c = ctx.db.conn
    c.execute("BEGIN")
    ids = []
    for i in range(n):
        cur = c.execute("INSERT INTO chunks(document_id, project_id, ordinal, path, text, start_line, end_line, symbol,"
                        " kind, token_estimate, metadata_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        ("d_" + project[2:8], project, i, "a", "t", 1, 1, "", "code", 1, "{}"))
        ids.append(cur.lastrowid)
    c.executemany("INSERT INTO embeddings(chunk_id, project_id, model_key, dim, vector) VALUES (?,?,?,?,?)",
                  [(ids[i], project, "k", dim, to_blob(vecs[i].tolist())) for i in range(n)])
    c.execute("COMMIT")
    return ctx, vecs, ids


def test_loading_does_not_copy_the_matrix_several_times(tmp_path: Path) -> None:
    ctx, vecs, _ = _fill(tmp_path, 12000, 128)
    matrix_bytes = vecs.nbytes
    cache = VectorCache()
    tracemalloc.start()
    tracemalloc.reset_peak()
    ids, mat = cache.get(ctx.db, "p_" + "a" * 32, "k", 1)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert mat.shape == (12000, 128) and len(ids) == 12000
    assert peak < 1.6 * matrix_bytes, f"peak {peak / matrix_bytes:.1f}x the matrix while loading"
    ctx.db.close()


def test_loaded_matrix_is_row_normalised_and_matches_the_stored_vectors(tmp_path: Path) -> None:
    ctx, vecs, ids = _fill(tmp_path, 500, 32)
    got_ids, mat = VectorCache().get(ctx.db, "p_" + "a" * 32, "k", 1)
    assert sorted(got_ids.tolist()) == sorted(ids)
    expect = vecs / np.linalg.norm(vecs, axis=1, keepdims=True)
    order = {cid: i for i, cid in enumerate(ids)}
    for pos, cid in enumerate(got_ids.tolist()):
        assert np.allclose(mat[pos], expect[order[cid]], atol=1e-6)
    assert np.allclose(np.linalg.norm(mat, axis=1), 1.0, atol=1e-5)
    ctx.db.close()


def test_cache_is_bounded_by_bytes_not_project_count(tmp_path: Path) -> None:
    ctx, _, _ = _fill(tmp_path, 400, 64, "p_" + "a" * 32)
    # a second and third project in the same database
    for suffix in ("b", "c"):
        pid = "p_" + suffix * 32
        u = ctx.auth.create_user("vc" + suffix, "synthetic-password-1234")
        ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                       (pid, u.id, "vc", now(), now()))
        ctx.db.execute("INSERT INTO documents(id, project_id, source, source_ref, path, size, sha256, mtime,"
                       " classification, status, created_at, updated_at)"
                       " VALUES (?,?,'workspace','a','a',1,'x',0,'private','indexed',0,0)", ("d_" + suffix * 6, pid))
        cur = ctx.db.conn.execute("INSERT INTO chunks(document_id, project_id, ordinal, path, text, start_line, end_line,"
                                  " symbol, kind, token_estimate, metadata_json) VALUES (?,?,0,'a','t',1,1,'','code',1,'{}')",
                                  ("d_" + suffix * 6, pid))
        ctx.db.conn.execute("INSERT INTO embeddings(chunk_id, project_id, model_key, dim, vector) VALUES (?,?,?,?,?)",
                            (cur.lastrowid, pid, "k", 64, to_blob([1.0] * 64)))
    one_project = 400 * 64 * 4
    cache = VectorCache(max_bytes=one_project + 1000)  # room for the big project only
    cache.get(ctx.db, "p_" + "a" * 32, "k", 1)
    cache.get(ctx.db, "p_" + "b" * 32, "k", 1)
    cache.get(ctx.db, "p_" + "c" * 32, "k", 1)
    assert cache.bytes_used <= one_project + 1000
    assert ("p_" + "c" * 32, "k", 1) in cache._cache  # the most recent entry is always kept
    ctx.db.close()
