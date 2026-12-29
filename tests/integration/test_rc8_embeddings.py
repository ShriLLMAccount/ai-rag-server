"""Embedding and keyword search that do not depend on each other, and text that goes nowhere without consent (0.1.0rc8).

EVIDENCE LEVEL: loopback server with made-up vectors, real application. Nothing here says anything about the quality of a model;
for a real embedding model see docs/rc8/EMBEDDING_COMPATIBILITY.md.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from airag import cli
from airag.api.app import create_app
from airag.core.context import build_context
from airag.db.migrate import _split_statements, available_migrations
from airag.providers.base import ProviderConfig
from conftest import TEST_PASSWORD, login, make_settings
from fixtures.servers import LiveServer
from integration.test_rc3_embedding_consistency import DOCS, env, make_fake_embeddings, write_docs


class World:
    def __init__(self, client: TestClient, ctx: Any, app: Any, url: str) -> None:
        self.c, self.ctx, self.app, self.url = client, ctx, app, url

    @property
    def sent(self) -> list[str]:
        return self.app.state.inputs  # type: ignore[no-any-return]

    def provider(self, pid: str = "emb", locality: str = "local", approved: tuple[str, ...] = ("public", "private"), **config: Any) -> None:
        self.ctx.providers.upsert(ProviderConfig(
            id=pid, kind="openai_compatible", display_name=pid.title(), locality=locality, base_url=f"{self.url}/v1",
            approved_classifications=list(approved), config={"trust_env_proxy": False, "max_retries": 0, **config}))

    def choose(self, provider: str = "emb", model: str = "m", **more: Any) -> Any:
        return self.c.put("/api/admin/embedding", json={"kind": "provider", "provider": provider, "model": model, **more})

    def project(self, docs: dict[str, str] | None = None, classification: str = "private") -> str:
        pid = self.c.post("/api/projects", json={"name": "p", "classification": classification}).json()["id"]
        write_docs(self.c, pid, DOCS if docs is None else docs)
        return pid

    def index(self, pid: str, **query: Any) -> dict[str, Any]:
        r = self.c.post(f"/api/projects/{pid}/index", params=query)
        assert r.status_code == 200, r.text
        return r.json()

    def state(self, pid: str) -> dict[str, Any]:
        return self.c.get(f"/api/projects/{pid}/index").json()

    def search(self, pid: str, query: str = "turbines", mode: str = "hybrid") -> dict[str, Any]:
        return self.c.post(f"/api/projects/{pid}/search", json={"query": query, "mode": mode}).json()


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    app = make_fake_embeddings()
    with LiveServer(app) as srv:
        ctx = build_context(make_settings(tmp_path))
        ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
        ctx.auth.create_user("bob", TEST_PASSWORD)
        with TestClient(create_app(ctx, background=False), base_url="http://testserver", raise_server_exceptions=False) as client:
            login(client)
            yield World(client, ctx, app, srv.url)


# =============================================================================================================
# A failing embedder
# =============================================================================================================
def test_new_documents_are_found_by_keyword_while_the_embedding_computer_is_off(world: World) -> None:
    world.provider()
    assert world.choose().status_code == 200
    pid = world.project({"a.md": DOCS["a.md"]})
    assert world.index(pid)["embedding"]["error"] == ""
    world.app.state.fail = True
    write_docs(world.c, pid, {"b.md": DOCS["b.md"], "c.md": DOCS["c.md"]})
    out = world.index(pid)
    assert out["indexed"] == 2 and out["errors"] == 0 and "exploded" in out["embedding"]["error"]
    st = world.state(pid)
    assert st["status"] == "idle" and "keyword search only" in st["error"]
    assert (st["embedding"]["embedded"], st["embedding"]["waiting"]) == (1, 2)
    assert [r["path"] for r in world.search(pid, "gearboxes")["results"]] == ["b.md"]
    # As long as nothing changes, another run rewrites nothing.
    before = world.ctx.db.query("SELECT id FROM chunks ORDER BY id")
    assert world.index(pid)["indexed"] == 0
    assert [tuple(r) for r in world.ctx.db.query("SELECT id FROM chunks ORDER BY id")] == [tuple(r) for r in before]
    world.app.state.fail = False
    n = len(world.sent)
    out = world.index(pid)
    assert out["embedding"]["waiting"] == 0 and len(world.sent) == n + 2  # only what was missing
    assert world.search(pid)["info"]["vector"] is True and world.state(pid)["error"] is None


def test_after_the_first_failure_the_run_does_not_ask_again(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.provider()
    world.choose()
    pid = world.project({f"{i}.md": f"text number {i}" for i in range(12)})
    calls = []
    provider = world.ctx.providers.get("emb")
    real = provider.embed

    async def counted(texts: list[str], model: str) -> Any:
        calls.append(len(texts))
        return await real(texts, model)

    monkeypatch.setattr(provider, "embed", counted)
    world.app.state.fail = True
    assert world.index(pid)["indexed"] == 12
    assert len(calls) == 1


def test_a_failed_change_of_the_model_leaves_the_old_vectors_alone(world: World) -> None:
    world.provider()
    world.choose(model="old")
    pid = world.project()
    world.index(pid)
    world.choose(model="new")
    world.app.state.fail = True
    assert world.index(pid)["unchanged"] == 3
    assert "have not been built" in world.search(pid)["info"]["vector_skipped"]
    world.app.state.fail = False
    world.choose(model="old")
    n = len(world.sent)
    assert world.search(pid)["info"]["vector"] is True
    assert world.index(pid)["indexed"] == 0 and len(world.sent) == n + 1  # the question of the search


def test_a_document_that_the_model_refuses_does_not_hold_up_the_others(world: World) -> None:
    world.app.state.special = lambda texts: JSONResponse(
        {"error": {"message": "input is too long for this model"}}, status_code=400) if any("giant" in t for t in texts) else None
    world.provider()
    world.choose()
    pid = world.project({**DOCS, "big.md": "giant turbines"})
    out = world.index(pid)
    assert out["indexed"] == 4 and out["embedding"]["error"] == ""
    assert (out["embedding"]["embedded"], out["embedding"]["refused"], out["embedding"]["waiting"]) == (3, 1, 0)
    doc = next(d for d in world.state(pid)["recent_documents"] if d["path"] == "big.md")
    assert doc["status"] == "indexed" and "too long" in doc["error"]
    res = world.search(pid, "turbines")
    assert res["info"]["vector"] is True and res["info"]["keyword_only_documents"] == 1
    assert "big.md" in [r["path"] for r in res["results"]]
    n = len(world.sent)
    assert world.index(pid)["indexed"] == 0 and len(world.sent) == n  # it is not asked again for the same text


def test_a_model_that_takes_nothing_is_a_failure_and_not_a_property_of_the_documents(world: World) -> None:
    world.provider()
    world.choose()
    world.app.state.special = lambda texts: JSONResponse({"error": {"message": "this server does not support embeddings"}}, status_code=400)
    pid = world.project()
    out = world.index(pid)
    assert "does not support embeddings" in out["embedding"]["error"] and out["embedding"]["waiting"] == 3 and out["embedding"]["refused"] == 0


def test_a_rebuild_replaces_vectors_only_once_new_ones_are_there(world: World) -> None:
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    world.app.state.fail = True
    assert "exploded" in world.index(pid, force=True)["embedding"]["error"]
    world.app.state.fail = False
    assert world.search(pid, "gearboxes", "vector")["info"]["vector"] is True


def test_a_rebuild_accepts_another_size_without_a_restart(world: World) -> None:
    """The model behind the name was exchanged. Until rc7 the advice to rebuild led to the same error until the next restart."""
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    world.app.state.dim = 4
    write_docs(world.c, pid, {"d.md": "delta document"})
    assert "4 dimensions" in world.index(pid)["embedding"]["error"]
    assert world.index(pid, force=True)["embedding"]["error"] == ""
    assert {r["dim"] for r in world.ctx.db.query("SELECT DISTINCT dim FROM embeddings")} == {4}
    assert world.search(pid)["info"]["vector"] is True


# =============================================================================================================
# Text that would leave this computer
# =============================================================================================================
def test_an_existing_collection_is_not_sent_to_an_embedder_elsewhere_without_consent(world: World) -> None:
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    world.provider("far", "private_remote")
    assert world.choose("far").status_code == 200
    n = len(world.sent)
    out = world.index(pid)
    e = out["embedding"]
    assert len(world.sent) == n and e["outside"] and e["consent"] and "has not agreed" in e["stopped"] and e["error"] == ""
    assert (e["name"], e["place"], e["host"], e["waiting"]) == ("Far", "private_remote", "127.0.0.1", 3)
    assert e["waiting_by_classification"] == {"private": 3} and e["waiting_characters"] >= sum(map(len, DOCS.values()))
    res = world.search(pid)
    assert len(world.sent) == n and "not agreed" in res["info"]["vector_skipped"] and res["results"]  # the question stays here as well
    out = world.index(pid, agree=e["consent"])
    assert out["embedding"]["waiting"] == 0 and out["embedding"]["consent"] == "" and len(world.sent) == n + 3
    assert world.search(pid)["info"]["vector"] is True
    noted = world.ctx.db.scalar("SELECT details_json FROM audit_log WHERE action = 'embedding_agreed'")
    assert json.loads(noted)["documents"] == 3
    # New documents of the same project go to the same place without asking again; another project has its own owner.
    write_docs(world.c, pid, {"d.md": "delta"})
    assert world.index(pid)["embedding"]["waiting"] == 0
    assert world.index(world.project())["embedding"]["consent"]


def test_consent_is_for_one_model_at_one_address(world: World) -> None:
    world.provider("far", "private_remote")
    world.choose("far")
    pid = world.project()
    first = world.index(pid)["embedding"]["consent"]
    world.index(pid, agree=first)
    cfg = world.ctx.providers.get_config("far")
    cfg.base_url = f"{world.url}/v1/"
    cfg.base_url = world.url.replace("127.0.0.1", "localhost") + "/v1"
    world.ctx.providers.upsert(cfg)
    n = len(world.sent)
    write_docs(world.c, pid, {"d.md": "delta"})
    second = world.index(pid)["embedding"]["consent"]
    assert second not in ("", first) and len(world.sent) == n
    assert "not agreed" in world.search(pid)["info"]["vector_skipped"] and len(world.sent) == n
    r = world.c.post(f"/api/projects/{pid}/index", params={"agree": first})
    assert r.status_code == 409 and "has changed" in r.json()["detail"] and len(world.sent) == n
    world.choose("far", "other-model")
    assert world.index(pid)["embedding"]["consent"] not in ("", first, second)


def test_no_consent_replaces_the_approval_of_a_classification(world: World) -> None:
    world.provider("far", "private_remote", approved=("public",))
    world.choose("far")
    pid = world.project()
    e = world.index(pid)["embedding"]
    assert (e["not_approved"], e["waiting"]) == (3, 0)
    n = len(world.sent)
    e = world.index(pid, agree=e["consent"])["embedding"]
    assert len(world.sent) == n and (e["not_approved"], e["embedded"]) == (3, 0)
    assert "not approved" in world.search(pid)["info"]["vector_skipped"] and len(world.sent) == n


def test_a_project_that_was_embedded_before_the_upgrade_stays_agreed_for_that_embedder_only(world: World) -> None:
    world.provider("far", "private_remote")
    world.choose("far")
    pid = world.project()
    world.index(pid, agree=world.index(pid)["embedding"]["consent"])
    db = world.ctx.db
    script = next(sql for v, _, sql in available_migrations() if v == 9)
    db.execute("ALTER TABLE index_state DROP COLUMN embedding_consent")
    for stmt in _split_statements(script):
        db.execute(stmt)
    assert db.scalar("SELECT embedding_consent FROM index_state") == "earlier"
    world.ctx.retrieval.settle_consent()  # as at the first start of the new version
    write_docs(world.c, pid, {"d.md": "delta"})
    assert world.search(pid)["info"]["vector"] is True
    assert world.index(pid)["embedding"]["waiting"] == 0 and db.scalar("SELECT embedding_consent FROM index_state") != "earlier"
    db.execute("UPDATE index_state SET embedding_consent = 'earlier'")
    world.choose("far", "another")
    n = len(world.sent)
    assert world.index(pid)["embedding"]["consent"] and len(world.sent) == n


def test_a_provider_that_is_switched_during_a_run_gets_no_more_text(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.provider()
    world.choose()
    pid = world.project({f"{i}.md": f"text number {i}" for i in range(6)})
    provider = world.ctx.providers.get("emb")
    real = provider.embed

    async def switching(texts: list[str], model: str) -> Any:
        out = await real(texts, model)
        world.ctx.retrieval.embedder = None
        return out

    n = len(world.sent)
    monkeypatch.setattr(provider, "embed", switching)
    out = world.index(pid)
    assert len(world.sent) == n + 1 and "changed during the run" in out["embedding"]["error"] and out["indexed"] == 6


def test_a_switched_off_provider_is_named_as_the_reason(world: World) -> None:
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    cfg = world.ctx.providers.get_config("emb")
    cfg.enabled = False
    world.ctx.providers.upsert(cfg)
    write_docs(world.c, pid, {"d.md": "delta"})
    out = world.index(pid)
    assert "switched off" in out["embedding"]["error"] and out["embedding"]["waiting"] == 1 and out["embedding"]["not_approved"] == 0
    assert "switched off" in world.search(pid)["info"]["vector_skipped"]
    assert "switched off" in world.c.get("/api/admin/embedding").json()["problem"]


# =============================================================================================================
# The choice of an embedder
# =============================================================================================================
def test_choosing_an_embedder_sends_no_documents_and_survives_a_restart(world: World, tmp_path: Path) -> None:
    pid = world.project()
    world.index(pid)
    world.provider()
    body = {"kind": "provider", "provider": "emb", "model": "m", "doc_prefix": "d: ", "query_prefix": "q: "}
    r = world.c.post("/api/admin/embedding/preview", json=body).json()
    assert r["test"]["ok"] and r["test"]["dimensions"] == 8 and r["outside"] is False
    assert [(x["classification"], x["documents"], x["projects"], x["allowed"]) for x in r["impact"]["to_embed"]] == [("private", 3, 1, True)]
    assert world.c.get("/api/admin/embedding").json()["source"] == "configuration file"  # a preview changes nothing
    assert world.c.put("/api/admin/embedding", json=body).json()["source"] == "interface"
    assert len(world.sent) == 6 and not any(d in s for s in world.sent for d in DOCS.values())
    world.index(pid)
    assert all(s.startswith("d: ") for s in world.sent)
    again = build_context(make_settings(tmp_path))
    try:
        assert again.retrieval.embedder.key == world.ctx.retrieval.embedder.key
    finally:
        again.db.close()
    assert world.c.delete("/api/admin/embedding").json()["choice"]["kind"] == "hash"
    assert world.ctx.retrieval.embedder.key == "hash-v1-256"


@pytest.mark.parametrize(("body", "status"), [
    ({"kind": "provider", "provider": "emb", "model": ""}, 400), ({"kind": "provider", "provider": "nobody", "model": "m"}, 404),
    ({"kind": "magic"}, 422), ({"kind": "provider", "provider": "emb", "model": "m", "max_chars": 10}, 422),
])
def test_an_unusable_choice_changes_nothing(world: World, body: dict[str, Any], status: int) -> None:
    world.provider()
    assert world.c.put("/api/admin/embedding", json=body).status_code == status
    world.app.state.fail = True
    r = world.choose()
    assert r.status_code == 409 and "Nothing was changed" in r.json()["detail"]
    assert world.ctx.retrieval.embedder.key == "hash-v1-256"


def test_only_an_administrator_may_choose(world: World) -> None:
    login(world.c, "bob")
    for call in (world.c.get, world.c.delete):
        assert call("/api/admin/embedding").status_code == 403
    assert world.c.put("/api/admin/embedding", json={"kind": "none"}).status_code == 403
    assert world.c.post("/api/admin/embedding/preview", json={"kind": "none"}).status_code == 403


def test_without_an_embedder_keyword_search_is_complete(world: World) -> None:
    assert world.c.put("/api/admin/embedding", json={"kind": "none"}).status_code == 200
    pid = world.project()
    out = world.index(pid)
    assert out["indexed"] == 3 and out["embedding"]["kind"] == "none"
    assert world.search(pid)["results"]


# =============================================================================================================
# Requests to the embedder
# =============================================================================================================
def test_embedding_requests_count_and_show_what_was_verified(world: World) -> None:
    world.provider()
    world.choose()
    used = world.ctx.providers.usage_today("emb")["requests"]
    assert used == 1
    shown = next(p for p in world.c.get("/api/providers").json() if p["id"] == "emb")
    assert (shown["status"]["levels"]["embeddings"]["state"], shown["status"]["levels"]["embeddings"]["model"]) == ("yes", "m")
    world.provider(daily_request_limit=1)
    out = world.index(world.project())
    assert "daily request limit" in out["embedding"]["error"] and world.ctx.providers.usage_today("emb")["requests"] == used


def test_a_question_does_not_wait_for_an_embedder_that_keeps_failing(world: World) -> None:
    world.provider()
    world.choose()
    pid = world.project()
    world.index(pid)
    world.app.state.fail = True
    for _ in range(world.ctx.providers.circuit_threshold):
        assert "exploded" in world.search(pid)["info"]["vector_skipped"]
    res = world.search(pid)
    assert "several times in a row" in res["info"]["vector_skipped"] and res["results"]


def test_one_bad_vector_is_never_stored(world: World) -> None:
    world.provider()
    world.choose()
    world.app.state.special = lambda texts: {"data": [{"index": i, "embedding": [0.1] * (3 if i else 2)} for i in range(len(texts))]}
    pid = world.project({"long.md": "\n\n".join(f"# Part {i}\n" + "words and more words " * 60 for i in range(8))})
    assert "inconsistent sizes" in world.index(pid)["embedding"]["error"]
    assert world.ctx.db.scalar("SELECT COUNT(*) FROM embeddings", (), 0) == 0


def test_unicode_empty_and_large_documents(world: World) -> None:
    world.provider()
    world.choose()
    docs = {"empty.md": "", "blank.md": " \n\n ", "ünïcode 文書.md": "Größe 文書 😀 e\u0301", "large.md": "\n\n".join(f"Section {i}: " + "rotor " * 150 for i in range(300))}
    pid = world.project(docs)
    out = world.index(pid)
    assert out["embedding"]["waiting"] == 0 and out["embedding"]["error"] == ""
    assert any("Größe 文書 😀" in s for s in world.sent)
    assert world.ctx.db.scalar("SELECT COUNT(*) FROM chunks", (), 0) == world.ctx.db.scalar("SELECT COUNT(*) FROM embeddings", (), 0)
    assert world.state(pid)["vector_coverage"]["complete"] is True


def test_projects_do_not_share_vectors(world: World) -> None:
    world.provider()
    world.choose()
    a, b = world.project({"a.md": "alpha secret plan"}), world.project({"b.md": "bravo"})
    world.index(a)
    assert world.search(b, "alpha", "vector")["results"] == []
    world.index(b)
    assert [r["path"] for r in world.search(b, "alpha", "vector")["results"]] == ["b.md"]


async def test_two_runs_at_once_embed_every_document_once(tmp_path: Path) -> None:
    app = make_fake_embeddings()
    with LiveServer(app) as srv, env(tmp_path, srv.url) as (c, ctx, pid):
        write_docs(c, pid, DOCS)
        first, second = await asyncio.gather(ctx.retrieval.index_project(pid), ctx.retrieval.index_project(pid))
        assert {first["status"], second["status"]} == {"ok", "already_running"} and len(app.state.inputs) == 3


def test_the_command_line_asks_for_the_same_consent(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    world.provider("far", "private_remote")
    world.choose("far")
    pid = world.project()
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: make_settings(tmp_path))
    n = len(world.sent)
    assert cli.main(["reindex", "--project", pid]) == 0
    out = capsys.readouterr().out
    assert "3 documents" in out and "Far (private_remote, 127.0.0.1)" in out and "--send-outside" in out and len(world.sent) == n
    assert cli.main(["reindex", "--project", pid, "--send-outside"]) == 0
    assert len(world.sent) == n + 3

