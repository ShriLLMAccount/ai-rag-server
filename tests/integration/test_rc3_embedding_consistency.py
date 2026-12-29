"""Embedding identity, dimension checks, interrupted re-embedding, privacy gating and weighted ranking (RC3).

EVIDENCE LEVEL: loopback fake embedding server with deterministic hash-derived vectors. These tests prove the
*consistency machinery* (incompatible vectors are never compared, partial indexes are never used silently, text is
only sent where approved). They say nothing about semantic quality: for that see
docs/rc3/SEMANTIC_RETRIEVAL_EVALUATION.md (real nomic-embed-text-v1.5 model) and ``tests/live``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core.context import build_context
from airag.db import Database
from airag.db.migrate import _split_statements, available_migrations
from airag.providers.base import ErrorCode, ProviderError
from airag.retrieval.embeddings import EmbeddingProfile, validate_vectors
from airag.retrieval.search import Hit, path_symbol_boost, rrf_fuse
from conftest import TEST_PASSWORD, login, make_settings
from fixtures.servers import LiveServer


def make_fake_embeddings() -> FastAPI:
    app = FastAPI()
    app.state.inputs = []
    app.state.dim = 8
    app.state.special = None  # texts -> an answer instead of the usual one, or None
    app.state.fail = False
    app.state.fail_after_texts: int | None = None  # type: ignore[valid-type]

    @app.post("/v1/embeddings")
    async def embeddings(request: Request) -> Any:
        body = await request.json()
        texts = body["input"]
        st = app.state
        if st.special is not None and (special := st.special(texts)) is not None:
            return special
        if st.fail or (st.fail_after_texts is not None and len(st.inputs) >= st.fail_after_texts):
            return JSONResponse({"error": {"message": "embedding backend exploded"}}, status_code=500)
        st.inputs.extend(texts)
        data = []
        for i, t in enumerate(texts):
            h = hashlib.sha256(t.encode()).digest()
            data.append({"index": i, "embedding": [(b + 1) / 256 for b in h[:st.dim]]})
        return {"data": data}

    return app


@contextmanager
def env(tmp_path: Path, emb_url: str, *, approved: list[str] | None = None, project_class: str = "private",
        **retrieval: Any) -> Iterator[tuple[TestClient, Any, str]]:
    approved = approved or ["public", "private"]
    prov = tmp_path / "providers.toml"
    prov.write_text(
        '[[providers]]\nid = "emb"\nkind = "openai_compatible"\ndisplay_name = "emb"\nlocality = "local"\n'
        f'base_url = "{emb_url}/v1"\napproved_classifications = {approved!r}\n'.replace("'", '"')
        + '[providers.config]\ndefault_model = "emb-m"\ntrust_env_proxy = false\nmax_retries = 0\n')
    overrides = {"RETRIEVAL__EMBEDDER": "openai_compatible", "RETRIEVAL__EMBEDDING_PROVIDER": "emb",
                 "RETRIEVAL__EMBEDDING_MODEL": "emb-m"}
    overrides.update({f"RETRIEVAL__{k.upper()}": v for k, v in retrieval.items()})
    settings = make_settings(tmp_path, providers_file=str(prov), **overrides)
    c = build_context(settings)
    if not c.auth.user_count():
        c.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    app = create_app(c, background=False)
    with TestClient(app, base_url="http://testserver", raise_server_exceptions=False) as client:
        login(client)
        pid = next((p["id"] for p in client.get("/api/projects").json()), None) or client.post(
            "/api/projects", json={"name": "p", "classification": project_class}).json()["id"]
        yield client, c, pid


def write_docs(client: TestClient, pid: str, docs: dict[str, str]) -> None:
    for name, text in docs.items():
        assert client.put(f"/api/projects/{pid}/files/content", json={"path": name, "content": text}).status_code == 200


DOCS = {"a.md": "alpha document about turbines and rotors", "b.md": "bravo document about gearboxes",
        "c.md": "charlie document about cooling pumps"}


def keys(ctx: Any) -> set[str]:
    return {r["model_key"] for r in ctx.db.query("SELECT DISTINCT model_key FROM embeddings")}


# =============================================================================================================
# Profile identity
# =============================================================================================================
def test_the_key_changes_with_every_factor_that_makes_vectors_incomparable() -> None:
    base = EmbeddingProfile(provider="p", model="m", revision="r1", doc_prefix="d: ", query_prefix="q: ")
    same = EmbeddingProfile(provider="p", model="m", revision="r1", doc_prefix="d: ", query_prefix="q: ")
    assert base.key() == same.key()
    variants = [
        {"provider": "p2"}, {"model": "m2"}, {"revision": "r2"}, {"doc_prefix": "doc: "}, {"query_prefix": ""},
        {"max_chars": 100}, {"expected_dim": 768}, {"normalization": "none"}, {"index_format": 99},
    ]
    keys_ = {EmbeddingProfile(**{**base.__dict__, **v}).key() for v in variants}
    assert len(keys_) == len(variants) and base.key() not in keys_
    # The observed dimension is enforced separately and does not rename the index.
    assert EmbeddingProfile(**{**base.__dict__, "dim": 768}).key() == base.key()
    assert base.describe()["fingerprint"] == base.fingerprint()


def test_validate_vectors_refuses_unusable_batches() -> None:
    assert validate_vectors([[0.1, 0.2], [0.3, 0.4]], 0, 0, "p") == 2
    for bad, expected, hint in [([[0.1], [0.1, 0.2]], 0, 0), ([[]], 0, 0), ([[float("nan"), 1.0]], 0, 0),
                                ([[float("inf"), 1.0]], 0, 0), ([[0.1, 0.2]], 3, 0), ([[0.1, 0.2]], 0, 3)]:
        with pytest.raises(ProviderError) as ei:
            validate_vectors(bad, expected, hint, "p")
        assert ei.value.code == ErrorCode.INTERNAL
    assert validate_vectors([], 5, 7, "p") == 7


# =============================================================================================================
# Prefixes and truncation
# =============================================================================================================
def test_document_and_query_prefixes_and_truncation_are_applied(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv, env(tmp_path, srv.url, embedding_doc_prefix="search_document: ",
                                     embedding_query_prefix="search_query: ", embedding_max_chars=400) as (c, ctx, pid):
        write_docs(c, pid, {"long.md": "word " * 500})
        c.post(f"/api/projects/{pid}/index")
        assert app.state.inputs and all(t.startswith("search_document: ") for t in app.state.inputs)
        assert all(len(t) <= len("search_document: ") + 400 for t in app.state.inputs)
        n = len(app.state.inputs)
        c.post(f"/api/projects/{pid}/search", json={"query": "word", "mode": "vector"})
        assert app.state.inputs[n:] == ["search_query: word"]


# =============================================================================================================
# Model / revision change: rebuild, never mix
# =============================================================================================================
def test_changing_the_model_revision_rebuilds_vectors_and_never_mixes_keys(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv:
        with env(tmp_path, srv.url, embedding_revision="r1") as (c, ctx, pid):
            write_docs(c, pid, DOCS)
            assert c.post(f"/api/projects/{pid}/index").json()["indexed"] == 3
            first = keys(ctx)
            assert len(first) == 1
        before = len(app.state.inputs)
        with env(tmp_path, srv.url, embedding_revision="r2") as (c, ctx, pid):
            out = c.post(f"/api/projects/{pid}/index").json()
            assert out["indexed"] == 3                      # every document was re-embedded
            second = keys(ctx)
            assert len(second) == 1 and second != first      # old-key vectors are gone, not mixed in
            st = ctx.retrieval.state(pid)
            assert st["embedding_model_key"] == next(iter(second)) and st["vector_coverage"]["complete"] is True
            assert st["built_with"]["profile"]["revision"] == "r2"
            res = c.post(f"/api/projects/{pid}/search", json={"query": "turbines", "mode": "vector"}).json()
            assert res["info"]["vector"] is True and res["results"]
        assert len(app.state.inputs) - before >= 3
        with env(tmp_path, srv.url, embedding_revision="r2") as (c, ctx, pid):   # nothing changed: nothing re-sent
            n = len(app.state.inputs)
            assert c.post(f"/api/projects/{pid}/index").json()["indexed"] == 0
            assert len(app.state.inputs) == n


def test_a_chunking_change_rebuilds_the_index(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv:
        with env(tmp_path, srv.url) as (c, ctx, pid):
            write_docs(c, pid, DOCS)
            c.post(f"/api/projects/{pid}/index")
        with env(tmp_path, srv.url, chunk_chars=900, chunk_overlap_chars=100) as (c, ctx, pid):
            assert c.post(f"/api/projects/{pid}/index").json()["indexed"] == 3
            assert ctx.retrieval.state(pid)["built_with"]["chunking"].startswith("900/100/")


# =============================================================================================================
# Interrupted re-embedding
# =============================================================================================================
def test_interrupted_reembedding_is_never_used_and_resumes_where_it_stopped(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv:
        with env(tmp_path, srv.url, embedding_revision="r1") as (c, ctx, pid):
            write_docs(c, pid, DOCS)
            c.post(f"/api/projects/{pid}/index")
            old_key = ctx.retrieval.embedder.key
        with env(tmp_path, srv.url, embedding_revision="r2") as (c, ctx, pid):
            new_key = ctx.retrieval.embedder.key
            assert new_key != old_key
            app.state.fail_after_texts = len(app.state.inputs) + 1       # the backend dies after one more document
            r = c.post(f"/api/projects/{pid}/index")
            assert r.status_code == 200 and "exploded" in r.json()["embedding"]["error"]      # since rc8 only the vectors are missing
            st = ctx.retrieval.state(pid)
            assert "keyword search only" in st["error"] and st["embedding_model_key"] == old_key  # the state never claimed the new model
            assert st["vector_coverage"]["complete"] is False
            done = ctx.db.scalar("SELECT COUNT(*) FROM documents WHERE project_id=? AND embedding_key=?", (pid, new_key), 0)
            assert 1 <= done < 3
            res = c.post(f"/api/projects/{pid}/search", json={"query": "turbines rotors", "mode": "hybrid"}).json()
            assert res["info"]["vector"] is False and "have not been built" in res["info"]["vector_skipped"]   # so nothing is asked
            assert res["results"], "keyword search must keep working while the embedding backend is down"
            app.state.fail_after_texts = None                       # the backend recovers, the re-index has not run
            res = c.post(f"/api/projects/{pid}/search", json={"query": "turbines rotors", "mode": "hybrid"}).json()
            assert res["info"]["vector"] is False and "have not been built" in res["info"]["vector_skipped"]
            assert res["results"], "keyword search must keep working while vectors are being rebuilt"
            # resume
            n = len(app.state.inputs)
            out = c.post(f"/api/projects/{pid}/index").json()
            assert out["indexed"] == 3 - done                 # only the documents that were not finished
            assert len(app.state.inputs) - n == 3 - done
            st = ctx.retrieval.state(pid)
            assert st["embedding_model_key"] == new_key and st["vector_coverage"]["complete"] is True
            assert keys(ctx) == {new_key}
            res = c.post(f"/api/projects/{pid}/search", json={"query": "gearboxes", "mode": "vector"}).json()
            assert res["info"]["vector"] is True


def test_switching_back_to_the_old_model_after_an_interruption_does_not_use_a_partial_index(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv:
        with env(tmp_path, srv.url, embedding_revision="r1") as (c, ctx, pid):
            write_docs(c, pid, DOCS)
            c.post(f"/api/projects/{pid}/index")
        with env(tmp_path, srv.url, embedding_revision="r2") as (c, ctx, pid):
            app.state.fail_after_texts = len(app.state.inputs) + 1
            c.post(f"/api/projects/{pid}/index")
        app.state.fail_after_texts = None
        with env(tmp_path, srv.url, embedding_revision="r1") as (c, ctx, pid):
            # state names r1 and r1 is the active model, but one document lost its r1 vectors to the r2 attempt
            st = ctx.retrieval.state(pid)
            assert st["vector_coverage"]["complete"] is False
            res = c.post(f"/api/projects/{pid}/search", json={"query": "pumps", "mode": "hybrid"}).json()
            assert res["info"]["vector"] is False and "incomplete" in res["info"]["vector_skipped"]
            assert c.post(f"/api/projects/{pid}/index").json()["indexed"] >= 1      # repaired
            assert ctx.retrieval.state(pid)["vector_coverage"]["complete"] is True


# =============================================================================================================
# Dimension safety
# =============================================================================================================
def test_a_provider_that_changes_dimensions_mid_index_is_refused_not_stored(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv, env(tmp_path, srv.url) as (c, ctx, pid):
        write_docs(c, pid, {"a.md": DOCS["a.md"]})
        c.post(f"/api/projects/{pid}/index")
        app.state.dim = 4                                          # the model behind the alias was swapped
        write_docs(c, pid, {"b.md": DOCS["b.md"]})
        c.post(f"/api/projects/{pid}/index")
        assert ctx.retrieval.state(pid)["status"] == "idle"
        assert "dimensions" in (ctx.retrieval.state(pid)["error"] or "")
        dims = {r["dim"] for r in ctx.db.query("SELECT DISTINCT dim FROM embeddings")}
        assert dims == {8}


def test_a_new_process_also_refuses_a_dimension_change_for_the_same_key(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv:
        with env(tmp_path, srv.url) as (c, ctx, pid):
            write_docs(c, pid, {"a.md": DOCS["a.md"]})
            c.post(f"/api/projects/{pid}/index")
        app.state.dim = 4
        with env(tmp_path, srv.url) as (c, ctx, pid):            # fresh embedder: it has no in-memory dimension
            write_docs(c, pid, {"b.md": DOCS["b.md"]})
            c.post(f"/api/projects/{pid}/index")
            assert "same key" in (ctx.retrieval.state(pid)["error"] or "")
            assert {r["dim"] for r in ctx.db.query("SELECT DISTINCT dim FROM embeddings")} == {8}


def test_a_declared_dimension_that_the_model_does_not_return_is_refused(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv, env(tmp_path, srv.url, embedding_dim=16) as (c, ctx, pid):
        write_docs(c, pid, {"a.md": DOCS["a.md"]})
        c.post(f"/api/projects/{pid}/index")
        assert ctx.db.scalar("SELECT COUNT(*) FROM embeddings", (), 0) == 0
        assert "declared" in (ctx.retrieval.state(pid)["error"] or "")


def test_a_query_embedding_with_the_wrong_dimension_is_reported_and_keyword_search_still_answers(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv, env(tmp_path, srv.url) as (c, ctx, pid):
        write_docs(c, pid, DOCS)
        c.post(f"/api/projects/{pid}/index")
        app.state.dim = 4
        res = c.post(f"/api/projects/{pid}/search", json={"query": "turbines", "mode": "hybrid"}).json()
        assert res["info"]["vector"] is False and "dimensions" in res["info"]["vector_skipped"]
        assert res["results"]


# =============================================================================================================
# Privacy
# =============================================================================================================
def test_text_is_not_embedded_where_the_provider_is_not_approved_and_is_embedded_once_it_is(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv:
        with env(tmp_path, srv.url, approved=["public"]) as (c, ctx, pid):     # project is "private"
            write_docs(c, pid, DOCS)
            c.post(f"/api/projects/{pid}/index")
            assert app.state.inputs == []                                     # nothing was sent
            key = ctx.retrieval.embedder.key
            assert {r["embedding_key"] for r in ctx.db.query("SELECT embedding_key FROM documents")} == {"skip:" + key}
            assert ctx.retrieval.state(pid)["vector_coverage"]["complete"] is True    # accounted for, not "broken"
            n = c.post(f"/api/projects/{pid}/index").json()["indexed"]
            assert n == 0 and app.state.inputs == []                           # and not retried every run
        with env(tmp_path, srv.url, approved=["public", "private"]) as (c, ctx, pid):   # the admin approves it
            assert c.post(f"/api/projects/{pid}/index").json()["indexed"] == 3
            assert len(app.state.inputs) == 3 and keys(ctx) == {ctx.retrieval.embedder.key}


# =============================================================================================================
# Migration backfill (upgrade from RC2)
# =============================================================================================================
def test_migration_0002_backfills_embedding_keys_from_existing_vectors(tmp_path: Path) -> None:
    db = Database(tmp_path / "old.db")
    migs = {v: sql for v, _, sql in available_migrations()}
    for stmt in _split_statements(migs[1]):
        db.conn.execute(stmt)
    db.conn.execute("INSERT INTO users(id, username, password_hash, is_admin, created_at, updated_at) VALUES"
                    " ('u','u','x',1,0,0)")
    db.conn.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p','u','n',0,0)")
    for i, key in enumerate(("hash-v1-256", None)):
        db.conn.execute("INSERT INTO documents(id, project_id, source, source_ref, path, status, chunk_count,"
                        " created_at, updated_at) VALUES (?, 'p', 'upload', ?, ?, 'indexed', 1, 0, 0)",
                        (f"d{i}", f"r{i}", f"f{i}.md"))
        db.conn.execute("INSERT INTO chunks(id, document_id, project_id, ordinal, path, text, kind) VALUES"
                        " (?, ?, 'p', 0, 'f', 't', 'text')", (i + 1, f"d{i}"))
        if key:
            db.conn.execute("INSERT INTO embeddings(chunk_id, project_id, model_key, dim, vector)"
                            " VALUES (?, 'p', ?, 1, x'00000000')", (i + 1, key))
    for stmt in _split_statements(migs[2]):
        db.conn.execute(stmt)
    got = {r["id"]: r["embedding_key"] for r in db.query("SELECT id, embedding_key FROM documents")}
    assert got == {"d0": "hash-v1-256", "d1": ""}
    db.close()


# =============================================================================================================
# Weighted, explainable ranking
# =============================================================================================================
def _hit(i: int, path: str = "x.py", symbol: str = "") -> Hit:
    return Hit(i, f"d{i}", "p", path, "t", 1, 2, symbol, "code", "private", 0.0, {})


def test_weighted_rrf_lets_the_operator_prefer_one_retriever() -> None:
    kw, vec = [_hit(1), _hit(2)], [_hit(2), _hit(1)]
    assert [h.chunk_id for h in rrf_fuse([kw, vec], weights=[1.0, 1.0], limit=2)][:1] in ([1], [2])
    assert rrf_fuse([kw, vec], weights=[3.0, 1.0])[0].chunk_id == 1
    assert rrf_fuse([kw, vec], weights=[1.0, 3.0])[0].chunk_id == 2
    assert rrf_fuse([kw, vec], weights=None)[0].score == pytest.approx(1 / 61 + 1 / 62)


def test_path_and_symbol_boost_is_explainable_and_off_by_default() -> None:
    hits = [_hit(1, "docs/notes.md"), _hit(2, "src/billing/invoice_calculator.py", "InvoiceCalculator.compute")]
    for h in hits:
        h.score = 0.01
    assert path_symbol_boost([*hits], "invoice calculator", 0.0)[0].chunk_id == 1      # weight 0 = no-op, order kept
    boosted = path_symbol_boost([_hit(1, "docs/notes.md"), _hit(2, "src/billing/invoice_calculator.py",
                                                                "InvoiceCalculator.compute")], "invoice calculator", 1.0)
    assert boosted[0].chunk_id == 2 and boosted[0].sources["path_symbol"] == 1.0
    assert "path_symbol" not in boosted[1].sources


def test_vector_search_min_score_floor(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv, env(tmp_path, srv.url, min_vector_score=0.999) as (c, ctx, pid):
        write_docs(c, pid, DOCS)
        c.post(f"/api/projects/{pid}/index")
        res = c.post(f"/api/projects/{pid}/search", json={"query": "unrelated query text", "mode": "vector"}).json()
        assert res["results"] == []


def test_a_zero_cosine_floor_is_a_no_op_and_keeps_negative_similarities(tmp_path: Path) -> None:
    """Regression: the floor's 'off' value (0.0) used to drop negative-cosine hits, changing RC2 behaviour for the
    signed hash embedder."""
    import numpy as np

    from airag.retrieval.search import VectorCache, vector_search

    app = make_fake_embeddings()
    with LiveServer(app) as srv, env(tmp_path, srv.url) as (c, ctx, pid):
        write_docs(c, pid, {"a.md": "alpha"})
        c.post(f"/api/projects/{pid}/index")
        key = ctx.retrieval.embedder.key
        cache = VectorCache()
        ids, mat = cache.get(ctx.db, pid, key, int(ctx.db.scalar("SELECT version FROM index_state", (), 0)))
        opposite = (-mat[0]).tolist()                                    # cosine exactly -1 against the stored vector
        assert np.isclose(float(mat[0] @ (-mat[0] / np.linalg.norm(mat[0]))), -1.0, atol=1e-5)
        assert vector_search(ctx.db, cache, [pid], opposite, key, 5, min_score=0.0), "negative similarity was dropped"
        assert vector_search(ctx.db, cache, [pid], opposite, key, 5, min_score=0.1) == []
