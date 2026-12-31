"""RC9: the optional second look at the order of passages. Off, nothing changes; on, a search never gets worse by a failure, and nothing leaves this computer for it.

EVIDENCE LEVEL: the real search over a real index, with a simulated server for the reranking model (``httpx.MockTransport``). What a real model brings is in
docs/rc9/EMBEDDING_AND_RERANKING.md.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from airag.providers.base import ProviderConfig
from airag.retrieval import reranking
from airag.retrieval.reranking import RerankChoice, word_scores
from conftest import login
from fixtures import scripted_provider

DOCS = {"pump.md": "# Pump\n\nThe pump of the night shift workshop runs at 1450 revolutions.\n", "shift.md": "# Shifts\n\nThe night shift is led by Ilse Varga.\n",
        "garden.md": "# Garden\n\nTomatoes grow behind the workshop, also at night.\n"}
QUESTION = "Who leads the night shift?"


class Rerankers:
    """A server with ``/v1/rerank``. ``score`` decides about each passage; ``answer`` replaces the whole answer."""

    def __init__(self, score: Any = None, answer: Any = None, wait: float = 0.0) -> None:
        self.asked: list[dict[str, Any]] = []
        self.score, self.answer, self.wait = score or (lambda text: float("Varga" in text)), answer, wait

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if "rerank" not in request.url.path:
            return httpx.Response(200, json={"data": [{"id": "rr"}]})
        body = json.loads(request.content)
        self.asked.append(body)
        await asyncio.sleep(self.wait)
        if self.answer is not None:
            return self.answer if isinstance(self.answer, httpx.Response) else httpx.Response(200, json=self.answer)
        results = sorted(({"index": i, "relevance_score": self.score(d)} for i, d in enumerate(body["documents"])), key=lambda r: -r["relevance_score"])
        return httpx.Response(200, json={"results": results, "usage": {"prompt_tokens": 90, "total_tokens": 90}})


def server(ctx: Any, found: Rerankers, approved: tuple[str, ...] = ("public", "private", "sensitive"), locality: str = "local", **cfg: Any) -> None:
    if ctx.providers.get_config("rr"):
        ctx.providers.delete("rr")  # an adapter keeps its connection, and here that is the simulated server
    ctx.providers.upsert(ProviderConfig(id="rr", kind="openai_compatible", display_name="My reranker", locality=locality,
                                        base_url={"local": "http://127.0.0.1:9/v1", "private_remote": "http://192.168.7.7:9931/v1", "cloud": "https://inference.example.invalid/v1"}[locality],
                                        approved_classifications=list(approved), config={"trust_env_proxy": False, "max_retries": 0, "models": ["rr"], **cfg}))
    ctx.providers.get("rr")._transport = httpx.MockTransport(found)


async def project(ctx: Any, classification: str = "private", docs: dict[str, str] | None = None) -> str:
    uid = ctx.auth.create_user("alice", "correct-horse-battery-staple").id
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_1', ?, 'P', ?, 1, 1)", (uid, classification))
    ctx.workspace.ensure("p_1")
    for path, text in (docs or DOCS).items():
        ctx.workspace.write("p_1", path, text)
    await ctx.retrieval.index_project("p_1")
    return "p_1"


def use(ctx: Any, **choice: Any) -> None:
    c = RerankChoice(**{"kind": "provider", "provider": "rr", "model": "rr", **choice})
    assert not c.problem()
    ctx.retrieval.reranker = reranking.build(c, ctx.providers)


async def paths(ctx: Any, **kw: Any) -> tuple[list[str], dict[str, Any]]:
    hits, info = await ctx.retrieval.search(["p_1"], QUESTION, classification="private", **kw)
    return [h.path for h in hits], info


# --- off, built in, a model --------------------------------------------------------------------------------------------------------------------
async def test_it_is_off_unless_somebody_chooses_it(ctx: Any) -> None:
    await project(ctx)
    assert ctx.retrieval.reranker is None and reranking.chosen(ctx.db).kind == "none"
    _, info = await paths(ctx)
    assert not {"reranked", "rerank_skipped"} & set(info)


async def test_a_model_puts_the_right_passage_first_and_all_others_stay(ctx: Any) -> None:
    await project(ctx)
    before, _ = await paths(ctx)
    found = Rerankers(score=lambda t: float("Tomatoes" in t))
    server(ctx, found)
    use(ctx)
    after, info = await paths(ctx)
    assert after[0] == "garden.md" and sorted(after) == sorted(before) and before[0] != "garden.md"
    assert [p for p in after if p != "garden.md"] == [p for p in before if p != "garden.md"]  # equal marks keep the order of the search
    assert info["reranked"]["by"] == "rr (My reranker)" and info["reranked"]["passages"] == 3 and info["reranked"]["moved"] >= 2
    assert found.asked[0]["query"] == QUESTION and len(found.asked[0]["documents"]) == 3


async def test_only_the_chosen_number_of_passages_is_looked_at_and_top_k_still_holds(ctx: Any) -> None:
    await project(ctx, docs={f"d{i}.md": f"# D{i}\n\nThe night shift number {i} of the workshop.\n" for i in range(9)})
    found = Rerankers(score=len)
    server(ctx, found)
    use(ctx, passages=5, max_chars=200)
    hits, info = await ctx.retrieval.search(["p_1"], QUESTION, top_k=2, classification="private")
    assert len(hits) == 2 and info["reranked"]["passages"] == 5 and len(found.asked[0]["documents"]) == 5 and max(map(len, found.asked[0]["documents"])) <= 210


def test_the_built_in_one_prefers_passages_with_the_rare_words_close_together() -> None:
    scores = word_scores(QUESTION, ["The night was long. " + "Nothing happened. " * 20 + "A new shift began.", "The night shift is led by somebody.", "Tomatoes."])
    assert scores[1] > scores[0] > scores[2] == 0.0
    assert word_scores("the of and", ["a", "b"]) == [0.0, 0.0] and word_scores("night", []) == []


async def test_the_built_in_one_contacts_nobody(ctx: Any) -> None:
    await project(ctx)
    use(ctx, kind="words", provider="", model="")
    found, info = await paths(ctx)
    assert found[0] == "shift.md" and info["reranked"]["by"].startswith("built-in") and not ctx.db.scalar("SELECT COUNT(*) FROM provider_requests")


# --- a search goes on whatever happens ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", [httpx.Response(500, text="broken"), httpx.Response(404, json={"error": {"message": "no such thing"}}), {"results": []}, {"results": [{"index": 0, "relevance_score": 1}] * 3},
                                    {"results": [{"index": i, "relevance_score": "NaN"} for i in range(3)]}, {"results": [{"index": i, "relevance_score": None} for i in range(3)]}, {"other": 1}, []])
async def test_a_wrong_answer_changes_nothing_and_is_named(ctx: Any, answer: Any) -> None:
    await project(ctx)
    before, _ = await paths(ctx)
    server(ctx, Rerankers(answer=answer))
    use(ctx)
    after, info = await paths(ctx)
    assert after == before and info["rerank_skipped"] and "reranked" not in info


async def test_a_slow_server_is_not_waited_for_and_after_three_failures_left_alone_for_a_while(ctx: Any) -> None:
    await project(ctx)
    found = Rerankers(wait=30)
    server(ctx, found)
    use(ctx, timeout_s=1)
    ctx.retrieval.reranker.choice = RerankChoice("provider", "rr", "rr", timeout_s=0.05)
    before = [(await paths(ctx))[1]["rerank_skipped"] for _ in range(4)]
    assert "no order within" in before[0] and "several times in a row" in before[3] and len(found.asked) == 3
    ctx.retrieval.reranker.pause_until = 0.0
    found.wait = 0
    assert "reranked" in (await paths(ctx))[1]
    assert not ctx.providers.avail("rr").circuit_open_until  # the same server may still answer questions


# --- privacy, cost, offline ------------------------------------------------------------------------------------------------------------------
async def test_a_provider_without_approval_for_the_passages_gets_nothing(ctx: Any) -> None:
    await project(ctx, classification="public")
    ctx.db.execute("UPDATE documents SET classification = 'sensitive' WHERE path = 'garden.md'")
    found = Rerankers()
    server(ctx, found, approved=("public", "private"))
    use(ctx)
    _, info = await ctx.retrieval.search(["p_1"], QUESTION, classification="public")
    assert "not approved for sensitive data" in info["rerank_skipped"] and not found.asked


async def test_an_entry_that_is_moved_to_another_computer_is_not_used_any_more(ctx: Any) -> None:
    await project(ctx)
    found = Rerankers()
    server(ctx, found)
    use(ctx)
    server(ctx, found, locality="private_remote")
    assert "not on this computer" in (await paths(ctx))[1]["rerank_skipped"] and not found.asked


async def test_a_provider_that_is_switched_off_or_gone_is_not_asked(ctx: Any) -> None:
    await project(ctx)
    server(ctx, Rerankers())
    use(ctx)
    ctx.providers.delete("rr")
    assert "missing or switched off" in (await paths(ctx))[1]["rerank_skipped"]


async def test_its_requests_are_counted_and_keep_to_the_daily_limit(ctx: Any) -> None:
    await project(ctx)
    found = Rerankers()
    server(ctx, found, daily_request_limit=1)
    use(ctx)
    assert "reranked" in (await paths(ctx))[1]
    assert "rerank_skipped" in (await paths(ctx))[1] and len(found.asked) == 1
    assert ctx.providers.usage_today("rr")["requests"] == 1


# --- choosing it -------------------------------------------------------------------------------------------------------------------------------
def test_choosing_it_needs_a_model_that_works_and_a_provider_on_this_computer(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    want = {"kind": "provider", "provider": "rr", "model": "rr"}
    assert client.put("/api/admin/reranking", json=want).status_code == 404
    server(ctx, Rerankers(), locality="cloud", api_key_ref="env:NOT_SET")
    r = client.put("/api/admin/reranking", json=want)
    assert r.status_code == 400 and "on this computer" in r.json()["detail"]
    server(ctx, Rerankers(answer=httpx.Response(501, json={"error": {"message": "start the server with --reranking"}})))
    r = client.put("/api/admin/reranking", json=want)
    assert r.status_code == 409 and "Nothing was changed" in r.json()["detail"] and ctx.retrieval.reranker is None
    server(ctx, Rerankers(score=lambda t: -float("Varga" in t)))
    r = client.post("/api/admin/reranking/preview", json=want).json()
    assert "did not come first" in r.get("warning", ""), r
    server(ctx, Rerankers())
    assert client.put("/api/admin/reranking", json=want).json()["name"] == "rr (My reranker)"
    assert reranking.chosen(ctx.db).model == "rr" and ctx.retrieval.reranker is not None  # and so it is there after a restart: core/context.py builds it from this
    assert client.get("/api/admin/reranking").json()["providers"] == [{"id": "rr", "name": "My reranker"}]
    assert client.put("/api/admin/reranking", json={"kind": "none"}).json()["name"] == "" and ctx.retrieval.reranker is None
    assert client.put("/api/admin/reranking", json={"kind": "words", "passages": 99}).status_code == 422


def test_an_answer_says_that_the_order_was_changed(app_ctx: Any) -> None:
    from integration.test_rc9_conversations import conv, say

    client, ctx = app_ctx
    login(client)
    scripted_provider.install(ctx, "writer", ["Ilse Varga leads the night shift [1]."])
    pid = client.post("/api/projects", json={"name": "P"}).json()["id"]
    for path, text in DOCS.items():
        ctx.workspace.write(pid, path, text)
    client.post(f"/api/projects/{pid}/index")
    server(ctx, Rerankers())
    assert client.put("/api/admin/reranking", json={"kind": "provider", "provider": "rr", "model": "rr"}).status_code == 200
    cid = client.post("/api/conversations", json={"project_id": pid, "provider_id": "writer"}).json()["id"]
    say(client, cid, QUESTION)
    m = conv(client, cid)["messages"][-1]
    assert m["routing"]["retrieval"]["reranked"]["by"] == "rr (My reranker)"


async def test_a_choice_of_another_version_is_ignored(ctx: Any) -> None:
    ctx.db.execute("INSERT INTO settings(key, value_json, updated_at) VALUES ('reranking', '{\"kind\": \"words\", \"unknown\": 1}', 1)")
    assert reranking.chosen(ctx.db).kind == "none"
