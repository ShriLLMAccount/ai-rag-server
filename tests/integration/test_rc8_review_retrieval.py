"""RC8: findings of the internal review about embeddings and search.

EVIDENCE LEVEL: loopback server with made-up vectors, real application. Nothing here says anything about the quality of a model.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from airag import cli
from airag.api.app import create_app
from airag.core.context import build_context
from airag.providers.base import ProviderConfig
from airag.providers.registry import RoutingPolicy
from airag.retrieval import embeddings
from airag.retrieval.embeddings import ProviderEmbedder
from conftest import make_settings
from integration.test_rc3_embedding_consistency import DOCS, write_docs
from integration.test_rc8_embeddings import World, world  # noqa: F401

LONG = "\n\n".join(f"Section {i}: " + "rotor " * 280 for i in range(300))  # far more than one request


def away(w: World, pid: str = "far", **over: Any) -> None:
    """The same server under another name counts as another address."""
    cfg = w.ctx.providers.get_config(pid)
    cfg.base_url = w.url.replace("127.0.0.1", "localhost") + "/v1"
    for k, v in over.items():
        setattr(cfg, k, v)
    put(w, cfg)


def put(w: World, cfg: ProviderConfig) -> None:
    body = {k: getattr(cfg, k) for k in ("id", "kind", "display_name", "locality", "base_url", "approved_classifications", "enabled", "priority", "config")}
    r = w.c.put(f"/api/providers/{cfg.id}", json=body)
    assert r.status_code == 200, r.text


def far(w: World, docs: dict[str, str] | None = None, *, agree: bool = True, approved: tuple[str, ...] = ("public", "private"), classification: str = "private") -> str:
    w.provider("far", "private_remote", approved=approved)
    assert w.choose("far").status_code == 200
    pid = w.project(docs, classification)
    if agree:
        assert w.index(pid, agree=w.index(pid)["embedding"]["consent"])["embedding"]["embedded"]
    return pid


def meanwhile(w: World, provider: str, act: Any, call: int = 1) -> list[int]:
    """``act`` (in another thread, like another request) after the ``call``-th request for vectors has been answered."""
    p, sizes = w.ctx.providers.get(provider), []
    real = p.embed

    async def embed(texts: list[str], model: str) -> Any:
        out = await real(texts, model)
        sizes.append(len(texts))
        if len(sizes) == call:
            await asyncio.to_thread(act, texts)
        return out

    p.embed = embed
    return sizes


# --- where the owner has agreed to ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("was", ["local", "private_remote"])
def test_a_project_of_an_earlier_version_is_agreed_only_for_the_place_that_has_its_text(world: World, tmp_path: Path, was: str) -> None:  # noqa: F811
    world.provider("far", was)
    world.choose("far")
    pid = world.project()
    world.index(pid, **({"agree": world.index(pid)["embedding"]["consent"]} if was != "local" else {}))
    db = world.ctx.db
    db.execute("UPDATE index_state SET embedding_consent = 'earlier' WHERE embedding_model_key LIKE 'emb:%'")  # what the migration does
    with TestClient(create_app(build_context(make_settings(tmp_path)), background=False)):  # the first start of this version
        pass
    n = len(world.sent)
    if was != "local":
        assert world.search(pid)["info"]["vector"] is True and len(world.sent) == n + 1  # nothing has changed: goes on as before
        n += 1
    away(world, locality="private_remote")
    write_docs(world.c, pid, {"d.md": "delta confidential"})
    out = world.index(pid)["embedding"]
    assert world.search(pid, "a secret question")["info"]["vector"] is False
    assert len(world.sent) == n and out["consent"] and out["outside"]


def test_the_question_is_asked_again_even_if_no_document_waits(world: World) -> None:  # noqa: F811
    """All documents had vectors, so nobody was asked, and no question was compared with them any more."""
    pid = far(world)
    away(world)
    e = world.index(pid)["embedding"]
    assert e["waiting"] == 0 and e["consent"] and e["in_use"] is False
    n = len(world.sent)
    e = world.index(pid, agree=e["consent"])["embedding"]
    assert len(world.sent) == n and e["consent"] == "" and e["in_use"] is True and world.search(pid)["info"]["vector"] is True


def test_a_rebuild_says_that_everything_is_sent_again(world: World) -> None:  # noqa: F811
    pid = far(world)
    away(world)
    n = len(world.sent)
    e = world.index(pid, force="true")["embedding"]
    assert e["waiting"] == 3 and e["waiting_characters"] > 0 and e["consent"] and len(world.sent) == n
    e = world.index(pid, force="true", agree=e["consent"])["embedding"]
    assert e["waiting"] == 0 and len(world.sent) == n + 3


def test_consent_ends_when_another_model_is_chosen(world: World) -> None:  # noqa: F811
    pid = far(world)
    world.provider("emb")
    world.choose("emb")
    world.index(pid)
    world.choose("far")
    n = len(world.sent)
    assert world.index(pid)["embedding"]["consent"] and len(world.sent) == n


def test_consent_for_an_own_computer_is_none_for_the_cloud(world: World) -> None:  # noqa: F811
    world.provider("far", "private_remote")
    world.choose("far")
    pid, r = world.project(), world.ctx.retrieval
    away(world, base_url="https://embeddings.example.invalid/v1")
    r.agree(pid, r.embedding_status(pid)["consent"])
    assert r.embedding_status(pid)["consent"] == ""
    away(world, base_url="https://embeddings.example.invalid/v1", locality="cloud")
    assert r.embedding_status(pid)["consent"]


def test_consent_can_be_withdrawn(world: World) -> None:  # noqa: F811
    pid = far(world)
    n = len(world.sent)
    e = world.c.delete(f"/api/projects/{pid}/index/consent").json()
    assert e["consent"] and e["embedded"] == 3 and e["in_use"] is False
    write_docs(world.c, pid, {"d.md": "delta confidential"})
    world.index(pid)
    assert world.search(pid)["info"]["vector"] is False and len(world.sent) == n
    assert world.index(pid, agree=e["consent"])["embedding"]["waiting"] == 0 and world.search(pid)["info"]["vector"] is True


# --- changes while a run sends --------------------------------------------------------------------------------------------------
def test_a_classification_that_is_raised_during_a_run_counts_at_once(world: World) -> None:  # noqa: F811
    pid = far(world, {f"{i}.md": f"text number {i}" for i in range(6)}, agree=False, approved=("public",), classification="public")
    token = world.index(pid)["embedding"]["consent"]
    sizes = meanwhile(world, "far", lambda texts: world.c.patch(f"/api/projects/{pid}", json={"classification": "local_only"}))
    e = world.index(pid, agree=token)["embedding"]
    assert sizes == [1] and e["not_approved"] == 5
    assert {r["classification"] for r in world.ctx.db.query("SELECT classification FROM documents")} == {"local_only"}


def _off(w: World, pid: str) -> None:
    cfg = w.ctx.providers.get_config("far")
    cfg.enabled = False
    w.ctx.providers.upsert(cfg)


def _unapproved(w: World, pid: str) -> None:
    cfg = w.ctx.providers.get_config("far")
    cfg.approved_classifications = ["public"]
    w.ctx.providers.upsert(cfg)


@pytest.mark.parametrize("act", [_off, _unapproved, lambda w, pid: w.c.delete(f"/api/projects/{pid}/index/consent"), lambda w, pid: w.choose("emb")])
def test_a_long_document_stops_being_sent_in_the_middle(world: World, act: Any) -> None:  # noqa: F811
    world.provider("emb")
    pid = far(world, {"large.md": LONG}, agree=False)
    token = world.index(pid)["embedding"]["consent"]
    sizes = meanwhile(world, "far", lambda texts: act(world, pid))
    n = len(world.sent)
    e = world.index(pid, agree=token)["embedding"]
    assert sizes == [32] and e["embedded"] == 0 and world.search(pid, "rotor")["results"], sizes
    assert sum("rotor" in t for t in world.sent[n:]) == 32


@pytest.mark.parametrize("known", [False, True])
def test_an_upload_that_is_deleted_during_a_run_stays_deleted(world: World, known: bool) -> None:  # noqa: F811
    world.provider()
    world.choose()
    pid = world.project({})
    ids = [world.c.post("/api/files", data={"project_id": pid, "kind": "document"},
                        files={"file": (f"u{i}.md", f"upload {i} zebra".encode())}).json()["id"] for i in range(3)]
    if known:
        world.index(pid)
        world.ctx.db.execute("UPDATE documents SET embedding_key = ''")
    meanwhile(world, "emb", lambda texts: [world.c.delete(f"/api/files/{f}") for i, f in enumerate(ids) if f"u{i}.md" in texts[0]])
    out = world.index(pid)
    assert out["deleted"] == 1 and len(world.search(pid, "zebra", mode="keyword")["results"]) == 2
    assert world.state(pid)["status"] == "idle"


def test_a_project_that_is_deleted_during_a_run_ends_it(world: World) -> None:  # noqa: F811
    world.provider()
    world.choose()
    pid = world.project()
    sizes = meanwhile(world, "emb", lambda texts: world.c.delete(f"/api/projects/{pid}"))
    assert world.c.post(f"/api/projects/{pid}/index").status_code == 200
    assert len(sizes) == 1 and world.ctx.db.scalar("SELECT COUNT(*) FROM documents") == 0


def test_no_model_any_more_while_a_question_is_on_its_way(world: World) -> None:  # noqa: F811
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    meanwhile(world, "emb", lambda texts: world.c.put("/api/admin/embedding", json={"kind": "none"}))
    assert world.c.post(f"/api/projects/{pid}/search", json={"query": "turbines"}).json()["results"]


# --- documents that were refused, models that are gone ---------------------------------------------------------------------------
def test_a_model_that_disappears_is_no_judgement_about_documents(world: World) -> None:  # noqa: F811
    world.provider()
    world.choose()
    pid = world.project({f"{i}.md": f"text number {i}" for i in range(6)})
    asked: list[int] = []

    def gone(texts: list[str]) -> Any:
        asked.append(1)
        return JSONResponse({"error": {"message": "this server does not support embeddings"}}, status_code=400) if len(asked) > 2 else None

    world.app.state.special = gone
    e = world.index(pid)["embedding"]
    assert (e["embedded"], e["refused"], e["waiting"]) == (2, 0, 4) and e["error"] and len(asked) == 4
    world.app.state.special = None
    assert world.index(pid)["embedding"]["waiting"] == 0


def test_refused_documents_can_be_tried_again(world: World) -> None:  # noqa: F811
    world.app.state.special = lambda texts: JSONResponse(
        {"error": {"message": "input (700 tokens) is too large to process"}}, status_code=400) if any("giant" in t for t in texts) else None
    world.provider()
    world.choose()
    pid = world.project({**DOCS, "big.md": "giant turbines"})
    assert world.index(pid)["embedding"]["refused"] == 1
    world.app.state.special = None  # the server was started again with a larger batch
    n = len(world.sent)
    assert world.index(pid)["embedding"]["refused"] == 1 and len(world.sent) == n
    e = world.index(pid, retry_refused="true")["embedding"]
    assert (e["refused"], e["embedded"]) == (0, 4) and len(world.sent) == n + 1


# --- a model that hangs or fails ---------------------------------------------------------------------------------------------------
def test_a_question_does_not_wait_long_for_its_vector(world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    assert embeddings.QUESTION_TIMEOUT_S <= 10
    monkeypatch.setattr(embeddings, "QUESTION_TIMEOUT_S", 0.3)
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    p = world.ctx.providers.get("emb")
    asked: list[int] = []

    async def hangs(texts: list[str], model: str) -> Any:
        asked.append(1)
        await asyncio.sleep(60)

    p.embed = hangs
    for i in range(5):
        t0 = time.monotonic()
        r = world.search(pid)
        assert r["results"] and time.monotonic() - t0 < 3
        assert ("within 0 s" if i < 3 else "failed several times") in r["info"]["vector_skipped"]
        world.ctx.providers.record_result("emb", True, model="chat")  # the chat with the same provider works
    assert len(asked) == 3
    assert world.ctx.providers.route("private", RoutingPolicy(provider_id="emb", model="m"))[0].provider.id == "emb"


def test_vectors_say_nothing_about_a_failing_chat(world: World) -> None:  # noqa: F811
    from airag.providers.base import ErrorCode, ProviderError
    world.provider()
    world.choose()
    for _ in range(3):
        world.ctx.providers.record_result("emb", False, error=ProviderError(ErrorCode.UNAVAILABLE, "chat is broken"))
        world.ctx.providers.record_result("emb", True, subject="embeddings")
    a = world.ctx.providers.avail("emb")
    assert a.circuit_open_until > time.time() and "chat is broken" in a.last_error


@pytest.mark.parametrize("values", [[0.0] * 8, [1e300] + [1.0] * 7])
def test_numbers_that_cannot_be_compared_are_no_vectors(world: World, values: list[float]) -> None:  # noqa: F811
    world.provider()
    world.app.state.special = lambda t: {"data": [{"index": i, "embedding": values} for i in range(len(t))]}
    assert world.c.post("/api/admin/embedding/preview", json={"kind": "provider", "provider": "emb", "model": "m"}).json()["test"]["ok"] is False
    assert world.choose().status_code == 409


# --- vectors of different models ----------------------------------------------------------------------------------------------------
def test_a_long_model_name_does_not_hide_other_settings(world: World) -> None:  # noqa: F811
    name = "/srv/models/" + "x" * 188
    a, b = (ProviderEmbedder(world.ctx.providers, "emb", name, doc_prefix=p) for p in ("passage: ", "other: "))
    assert a.key != b.key and len(a.key) <= 200


def test_settings_of_the_provider_that_change_its_vectors_count(world: World) -> None:  # noqa: F811
    def key(**config: Any) -> str:
        world.ctx.providers.upsert(ProviderConfig(id="g", kind="gemini", display_name="g", locality="cloud", approved_classifications=["public"], config=config))
        return embedder.key

    embedder = ProviderEmbedder(world.ctx.providers, "g", "some-embedding-model")
    assert len({key(), key(embedding_task_type="CLASSIFICATION"), key(embedding_dimensions=256)}) == 3
    assert key() == key(timeout_s=5)


def test_the_command_line_rebuild_does_not_mix_models(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    old = {r["vector"] for r in world.ctx.db.query("SELECT vector FROM embeddings")}
    asked: list[int] = []

    def exchanged(texts: list[str]) -> Any:
        """Another model behind the same name, and the server ends after the first document."""
        asked.append(1)
        return JSONResponse({"error": {"message": "gone"}}, status_code=503) if len(asked) > 1 else {
            "data": [{"index": i, "embedding": [1, 0, 0, 0, 0, 0, 0, 0]} for i in range(len(texts))]}

    world.app.state.special = exchanged
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: make_settings(tmp_path))
    cli.main(["reindex", "--project", pid, "--force"])
    now = [r["vector"] for r in world.ctx.db.query("SELECT vector FROM embeddings")]
    assert len(now) == 1 and not old & set(now)


def test_the_interface_can_say_whether_meaning_counts(world: World) -> None:  # noqa: F811
    """One document without a vector switches the comparison off for the project; the state said that the others are found by meaning."""
    world.provider()
    world.choose()
    pid = world.project()
    assert world.index(pid)["embedding"]["in_use"] is True
    world.app.state.fail = True
    write_docs(world.c, pid, {"new.md": "one new"})
    e = world.index(pid)["embedding"]
    assert (e["embedded"], e["waiting"], e["in_use"]) == (3, 1, False) and world.search(pid)["info"]["vector"] is False
