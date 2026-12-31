"""The demonstration without a model: a simulated provider plays prepared answers and one prepared coding task, everything around it is the application.

EVIDENCE LEVEL: integration. The search, the check of answers, the approvals and the project's own tests are real; what the "model" says is prepared, and the
tests of the project run in the stand-in for the sandbox (``agent_harness.LocalRunner``), not in Docker. Nothing here says anything about the quality of a model.
"""

from __future__ import annotations

from typing import Any

import pytest

from airag import sample
from airag.api.app import create_app
from airag.providers.base import ProviderConfig
from conftest import login
from fixtures.agent_harness import Harness

QUESTIONS = sample.questions()["questions"]


def demo(ctx: Any) -> None:
    ctx.providers.upsert(ProviderConfig(id="demonstration", kind="simulated", display_name="Demonstration", locality="local", approved_classifications=["public", "private"],
                                        config={"mode": "demo", "token_delay_ms": 0}))


@pytest.fixture
def world(ctx: Any) -> Any:
    from starlette.testclient import TestClient

    ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
    demo(ctx)
    with TestClient(create_app(ctx)) as client:
        login(client, "alice")
        pid = client.post("/api/projects/sample").json()["id"]
        client.post(f"/api/projects/{pid}/index")
        yield client, pid


def ask(client: Any, pid: str, question: str, grounding: str) -> dict[str, Any]:
    cid = client.post("/api/conversations", json={"project_id": pid, "provider_id": "demonstration", "settings": {"grounding": grounding}}).json()["id"]
    client.post(f"/api/conversations/{cid}/messages", json={"content": question, "stream": False})
    return dict(client.get(f"/api/conversations/{cid}").json()["messages"][-1])


@pytest.mark.parametrize("grounding", ["strict", "assisted"])
def test_every_question_of_the_sample_has_an_answer_from_its_documents(world: Any, grounding: str) -> None:
    client, pid = world
    for q in QUESTIONS:
        if q.get("unanswerable"):
            continue
        m = ask(client, pid, q["ask"], grounding)
        words = [w for e in q["expect"] for w in (e if isinstance(e, list) else [e])]
        assert all(w in m["content"] for w in words), (q["id"], m["content"])
        used = {c["path"] for c in m["citations"] if f"[{c['n']}]" in m["content"]}
        assert used & set(q["sources"]), (q["id"], used)
        assert m["grounding"]["outcome"] == ("answered" if grounding == "strict" else "supported"), (q["id"], m["grounding"])


def test_the_answer_that_is_wrong_on_purpose_is_withheld_or_marked(world: Any) -> None:
    """A name that the documents do have, with an office that they do not give to anybody. That is what the check of answers is shown with."""
    client, pid = world
    q = next(q for q in QUESTIONS if q["id"] == "captain")
    strict, assisted = ask(client, pid, q["ask"], "strict"), ask(client, pid, q["ask"], "assisted")
    assert strict["grounding"]["outcome"] == "abstained" and "Falk" not in strict["content"]
    assert assisted["grounding"]["outcome"] == "unsupported" and "Falk" in assisted["content"]


def test_a_question_that_the_documents_do_not_answer_stays_open(world: Any) -> None:
    client, pid = world
    q = next(q for q in QUESTIONS if q["id"] == "dog")
    assert ask(client, pid, q["ask"], "strict")["grounding"]["outcome"] == "abstained"


def test_outside_the_sample_it_says_what_it_is(world: Any) -> None:
    client, _ = world
    cid = client.post("/api/conversations", json={"provider_id": "demonstration"}).json()["id"]
    client.post(f"/api/conversations/{cid}/messages", json={"content": "Write a poem about the sea.", "stream": False})
    said = client.get(f"/api/conversations/{cid}").json()["messages"][-1]["content"]
    assert "This is the demonstration" in said and "Choose a real model" in said


def tried(client: Any) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in client.get("/api/start").json()["steps"]}


def test_the_first_steps_are_read_from_what_exists(app_ctx: Any) -> None:
    client, ctx = app_ctx
    now = client.get("/api/start").json()
    assert now["fresh"] and now["sample"] is None and not now["demonstration"] and not any(s["done"] for s in now["steps"])
    assert client.post("/api/admin/demonstration").json() == {"provider_id": "simulated", "changed": True}
    assert client.post("/api/admin/demonstration").json()["changed"] is False  # pressing it again does nothing
    pid = client.post("/api/projects/sample").json()["id"]
    now = client.get("/api/start").json()
    assert not now["fresh"] and now["demonstration"] and now["sample"]["id"] == pid
    done = tried(client)
    assert done["project"]["done"] and not done["documents"]["done"] and not done["provider"]["done"]  # a simulated provider is no model
    client.post(f"/api/projects/{pid}/index")
    cid = client.post("/api/conversations", json={"project_id": pid, "provider_id": "simulated", "settings": {"grounding": "strict"}}).json()["id"]
    client.post(f"/api/conversations/{cid}/messages", json={"content": now["ask"], "stream": False})
    done = tried(client)
    assert done["documents"]["done"] and done["answer"] == {"id": "answer", "done": True, "by": "demonstration"}
    ctx.db.execute("UPDATE messages SET provider_id = 'a-real-one' WHERE conversation_id = ?", (cid,))
    assert tried(client)["answer"]["by"] == ""


def test_first_steps_show_nothing_of_other_users_and_no_administration(app_ctx: Any) -> None:
    client, ctx = app_ctx
    client.post("/api/projects/sample")
    ctx.auth.create_user("bob", "correct-horse-battery-staple")
    from starlette.testclient import TestClient

    other = TestClient(client.app)
    login(other, "bob")
    seen = other.get("/api/start").json()
    assert seen["fresh"] and seen["sample"] is None and {s["id"] for s in seen["steps"]}.isdisjoint({"evaluation", "backup"})
    assert other.post("/api/admin/demonstration").status_code == 403


def test_the_audit_log_names_who_it_was(app_ctx: Any) -> None:
    client, ctx = app_ctx
    client.post("/api/admin/demonstration")
    last = next(r for r in client.get("/api/admin/audit").json() if r["action"] == "demonstration_on")
    assert last["actor_name"] == ctx.db.scalar("SELECT username FROM users WHERE id = ?", (last["actor"],))


def test_the_demonstration_does_not_take_over_a_provider_with_that_name(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.providers.delete("simulated")
    ctx.providers.upsert(ProviderConfig(id="simulated", kind="openai_compatible", display_name="Mine", locality="local", base_url="http://127.0.0.1:9/v1"))
    assert client.post("/api/admin/demonstration").status_code == 409
    assert ctx.providers.get_config("simulated").kind == "openai_compatible"


@pytest.mark.parametrize("acceptance", ["never", "always"])
async def test_the_prepared_coding_task_runs_to_its_end_and_only_with_approval(ctx: Any, acceptance: str) -> None:
    h = Harness(ctx)
    demo(ctx)
    p = h.project(sample.files())
    task = sample.questions()["agent"]
    before = h.text(p, task["file"])
    assert before is not None and task["find"] in before
    run = await h.settle(h.create(p, task["request"], provider="demonstration", add_tests=True, acceptance_tests=acceptance, test_command=" ".join(task["test"])))
    kinds = []
    for _ in range(8):
        if run["approval"] is None:
            break
        kinds.append(run["approval"]["kind"])
        run = await h.go(run)
    assert run["state"] == "COMPLETED", (run["state"], run["reason"], kinds)
    assert {"plan", "patch"} <= set(kinds), kinds
    after = h.text(p, task["file"])
    assert after == before.replace(task["find"], task["replace"])  # one comparison, nothing else
    assert h.runner.ran, "the tests of the project ran"


async def test_it_says_that_it_cannot_do_another_task(ctx: Any) -> None:
    h = Harness(ctx)
    demo(ctx)
    p = h.project(sample.files())
    run = await h.settle(h.create(p, "Add a page with the weather forecast.", provider="demonstration"))
    if run["approval"]:  # the fallback of the application: the task as one step
        run = await h.go(run)
    assert run["state"] == "BLOCKED" and "only one task" in run["reason"], (run["state"], run["reason"])
    assert all(h.text(p, f) == text for f, text in sample.files().items())
