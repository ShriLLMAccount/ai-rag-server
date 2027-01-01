"""A question is answered, or it is said that no model was asked; nothing stays "being written", and nothing is asked twice (CLAUDE-044).

The provider is the simulated one. What it is asked is counted; nothing leaves this computer. ``test_defect_…``: fails on RC10D.2B."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from airag.core import chat as chat_module
from airag.providers import simulated
from conftest import sse_events
from rc10d2c_tools import Faults, caught_up


def ok(r: Any) -> Any:
    assert r.status_code < 300, r.text
    return r.json()


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """One entry for each request that reaches the model."""
    real, out = simulated.SimulatedProvider.stream_chat, []  # type: ignore[var-annotated]

    async def counted(self: Any, req: Any, cancel: asyncio.Event) -> Any:
        out.append(req.messages[-1]["content"] if isinstance(req.messages[-1], dict) else req.messages[-1].content)
        async for ev in real(self, req, cancel):
            yield ev

    monkeypatch.setattr(simulated.SimulatedProvider, "stream_chat", counted)
    return out


def conversation(c: Any) -> str:
    return str(ok(c.post("/api/conversations", json={"title": "t", "provider_id": "simulated"}))["id"])


def ask(c: Any, cid: str, text: str = "hello", stream: bool = False) -> Any:
    return c.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": stream, "use_retrieval": False, "grounding": "general"})


def messages(c: Any, cid: str) -> list[dict[str, Any]]:
    return list(ok(c.get(f"/api/conversations/{cid}"))["messages"])


def wait(c: Any, cid: str) -> list[dict[str, Any]]:
    end = time.monotonic() + 15
    while any(m["status"] == "streaming" for m in messages(c, cid)) and time.monotonic() < end:
        time.sleep(0.02)
    return messages(c, cid)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("kind", ["full", "io"])
def test_defect_every_step_of_a_question_that_fails(app_ctx: Any, asked: list[str], monkeypatch: pytest.MonkeyPatch, kind: str, stream: bool) -> None:
    c, ctx = app_ctx
    faults, wrong = Faults(ctx, monkeypatch), []
    monkeypatch.setattr(ctx.chat._later, "_again", _soon)
    for step in range(1, 60):
        cid = conversation(c)
        asked.clear()
        with faults.armed(step, kind):
            r = ask(c, cid, stream=stream)
            said = [e for e in sse_events(r.text) if e["type"] == "end"][-1] if stream and r.status_code == 200 else r.json()
        if not faults.hit:
            break
        where = f"{step} ({faults.steps[step - 1]}): {r.status_code} {str(said)[:160]}"
        caught_up(ctx)
        found = wait(c, cid)
        if asked and "SET provider_id" in faults.steps[step - 1]:
            wrong.append(f"{where}: the model was asked although nothing could be stored at that moment")
        if len(asked) > 1:
            wrong.append(f"{where}: the model was asked {len(asked)} times")
        if any(m["status"] == "streaming" for m in found):
            wrong.append(f"{where}: an answer stays as being written")
        if r.status_code >= 400:
            if asked:
                wrong.append(f"{where}: an error, although the model was asked")
            if said.get("outcome") == "rejected" and found:
                wrong.append(f"{where}: it says that nothing was changed, and the question is stored")
            if "outcome" not in said:
                wrong.append(f"{where}: it does not say what has happened")
        elif not asked and said.get("status") == "complete":
            wrong.append(f"{where}: an answer that nobody gave")
        elif asked and not (said.get("status") == "complete" and found and found[-1]["status"] == "complete" and found[-1]["content"]):
            wrong.append(f"{where}: the answer was paid for and is lost: {[(m['role'], m['status']) for m in found]}")
        elif not asked and "was not asked" not in str(said.get("error")):
            wrong.append(f"{where}: it is not said that no model was asked")
    assert step > 5 and not wrong, "\n".join(wrong)


async def _soon(self_key: str, work: Any) -> None:
    """In place of the pauses of ``Later``: as soon as the storage allows it."""
    import contextlib
    import sqlite3

    for _ in range(400):
        await asyncio.sleep(0.02)
        with contextlib.suppress(sqlite3.Error):
            work()
            return


def test_defect_the_end_of_a_stream_says_that_its_answer_waits_for_room(app_ctx: Any, asked: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """The page shows the answer from the stream; it has to know that the answer is not stored."""
    c, ctx = app_ctx
    cid = conversation(c)
    for only, stored in (("SET content = ?, status", False), ("nothing at all", True)):
        with Faults(ctx, monkeypatch).armed(only=only):
            [end] = [e for e in sse_events(ask(c, cid, stream=True).text) if e["type"] == "end"]
        assert end["status"] == "complete" and end["stored"] is stored, end
        asyncio.run(_finish(ctx))


def test_defect_an_answer_that_waits_for_room_can_be_read_and_is_said_to_wait(app_ctx: Any, asked: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    c, ctx = app_ctx
    cid = conversation(c)
    faults = Faults(ctx, monkeypatch)
    with faults.armed(only="SET content = ?, status"):
        r = ask(c, cid)
        assert r.status_code == 200 and r.json()["status"] == "complete" and r.json()["content"] and r.json()["stored"] is False
        assert r.headers["X-AIRAG-Incomplete"] == "answer" and len(asked) == 1
        mid = r.json()["message_id"]
        seen = messages(c, cid)[-1]  # what the page shows when it is opened now
        assert seen["status"] == "complete" and seen["content"] == r.json()["content"] and seen["stored"] is False
        c.post(f"/api/messages/{mid}/cancel")  # nothing is left to stop; the answer must not be marked as stopped
    asyncio.run(_finish(ctx))
    assert messages(c, cid)[-1]["status"] == "complete" and messages(c, cid)[-1]["content"] == r.json()["content"] and len(asked) == 1


async def _finish(ctx: Any) -> None:
    for work, task in list(ctx.chat._later._waiting.values()):
        task.get_loop().call_soon_threadsafe(task.cancel)
        work()
    ctx.chat._later._waiting.clear()


def test_defect_an_answer_that_nobody_writes_is_ended_and_not_asked_again(app_ctx: Any, asked: list[str]) -> None:
    """What an earlier version, or a fault that nobody thought of, has left: it can be continued without a restart of the server."""
    c, ctx = app_ctx
    cid = conversation(c)
    ok(ask(c, cid))
    ctx.db.execute("UPDATE messages SET status='streaming', updated_at = updated_at - 3600 WHERE role='assistant'")
    asked.clear()
    last = messages(c, cid)[-1]
    assert last["status"] == "interrupted" and "nobody is writing" in last["error"] and asked == [], "no model is asked by itself: it can cost money"
    assert c.delete(f"/api/messages/{last['id']}").status_code == 200


def test_an_answer_that_is_young_or_under_way_is_left_alone(app_ctx: Any) -> None:
    c, ctx = app_ctx
    cid = conversation(c)
    ok(ask(c, cid))
    ctx.db.execute("UPDATE messages SET status='streaming', updated_at = ? WHERE role='assistant'", (time.time(),))
    assert messages(c, cid)[-1]["status"] == "streaming", "a command beside the server can be writing it"
    mid = messages(c, cid)[-1]["id"]
    ctx.db.execute("UPDATE messages SET updated_at = 1 WHERE id = ?", (mid,))
    ctx.generations.create(mid, "u")
    assert ctx.chat.settle(cid) == []
    ctx.generations.drop(mid)
    assert ctx.chat.settle(cid) == [mid]


def test_defect_waiting_for_the_write_lock_holds_up_nobody_else(tmp_path: Any, asked: list[str]) -> None:
    """Another program writes while a question is being stored, and while an answer is being written. Health and reading go on."""
    import sqlite3
    import threading

    import httpx

    from airag.api.app import create_app
    from airag.core.context import build_context
    from conftest import TEST_PASSWORD, make_settings
    from fixtures.servers import LiveServer

    ctx = build_context(make_settings(tmp_path, allowed_hosts="127.0.0.1"))
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    with LiveServer(create_app(ctx)) as srv, httpx.Client(base_url=srv.url, timeout=40, trust_env=False) as c, httpx.Client(base_url=srv.url, timeout=40, trust_env=False) as other:
        c.headers["X-CSRF-Token"] = ok(c.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD}))["csrf_token"]
        ok(c.put("/api/providers/slow", json={"id": "slow", "kind": "simulated", "display_name": "slow", "locality": "local", "approved_classifications": ["public", "private"],
                                              "config": {"mode": "lorem", "token_delay_ms": 30, "models": [{"id": "m"}]}}))
        cid = ok(c.post("/api/conversations", json={"title": "t", "provider_id": "slow", "model": "m"}))["id"]
        lock = sqlite3.connect(ctx.settings.db_path, isolation_level=None, check_same_thread=False)
        for when in ("before the question is stored", "while the answer is written"):
            got: list[Any] = []
            asked.clear()
            t = threading.Thread(target=lambda got=got: got.append(ask(c, cid)))  # type: ignore[misc]
            if when.startswith("before"):
                lock.execute("BEGIN IMMEDIATE")
                t.start()
            else:
                t.start()
                end = time.monotonic() + 10
                while not asked and time.monotonic() < end:
                    time.sleep(0.01)
                lock.execute("BEGIN IMMEDIATE")
            slowest, end = 0.0, time.monotonic() + 4
            while time.monotonic() < end:
                begin = time.monotonic()
                assert other.get("/healthz").status_code == 200 and c.get("/api/conversations").status_code == 200
                slowest = max(slowest, time.monotonic() - begin)
                time.sleep(0.1)
            lock.execute("ROLLBACK")
            t.join()
            assert slowest < 2, f"{when}: {slowest:.1f} s"
            assert got[0].status_code == 200 and got[0].json()["status"] == "complete" and len(asked) == 1, got[0].text
        lock.close()


async def test_what_is_stored_in_the_end_waits_in_a_thread() -> None:
    """Who stores waits for the write lock, and here for the event loop itself: it goes on, or this never ends well."""
    import threading

    from airag.core.later import Later

    goes_on, got = threading.Event(), []
    later = Later()
    asyncio.get_running_loop().call_later(0.05, goes_on.set)
    assert await later.store("x", lambda: got.append(goes_on.wait(5))) and got == [True]
    await later.aclose()


def test_the_limit_for_an_answer_that_nobody_writes_is_longer_than_a_slow_start() -> None:
    assert chat_module.NOBODY_WRITES_S >= 30


@pytest.mark.parametrize("kind", ["full", "io"])
def test_defect_indexing_that_broke_off_is_not_shown_as_going_on(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    from rc10d2a_tools import project, upload

    c, ctx = app_ctx
    faults, wrong = Faults(ctx, monkeypatch), []
    for step in range(1, 60):
        p = project(c, f"n{step}")
        upload(c, p, "a.md", f"The Zqvorlax{step} valve is opened at 23 bar.\n")
        with faults.armed(step, kind):
            r = c.post(f"/api/projects/{p}/index?wait=true")
        if not faults.hit:
            break
        caught_up(ctx)
        now = ok(c.get(f"/api/projects/{p}/index"))["status"]
        if r.status_code < 500 or now == "indexing":
            wrong.append(f"{step} ({faults.steps[step - 1]}): {r.status_code}, {now}")
        assert ok(c.post(f"/api/projects/{p}/index?wait=true"))["status"] == "ok"
        assert f"Zqvorlax{step}" in str(ok(c.post(f"/api/projects/{p}/search", json={"query": f"Zqvorlax{step}"})))
    assert step > 5 and not wrong, "\n".join(wrong)


@pytest.mark.parametrize("kind", ["full", "io"])
def test_defect_a_review_on_a_disk_that_takes_nothing_ends_and_asks_nobody_twice(app_ctx: Any, asked: list[str], monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """A review asks several models. Whatever step the storage refuses: an answer that arrived is kept, and the review does not stay "running"."""
    from airag.core.later import Later
    from integration.test_orchestration import _definition, _setup, _sim

    c, ctx = app_ctx
    for pid in ("rev-a", "rev-b"):
        _sim(ctx, pid)
    p, wid = _setup(c, ctx, _definition())
    faults, wrong = Faults(ctx, monkeypatch), []

    async def again(self: Later, key: str, work: Any) -> None:
        await asyncio.sleep(0.01)
        faults.disarm()  # somebody has made room
        work()
        self._waiting.pop(key)

    monkeypatch.setattr(Later, "_again", again)
    for step in range(1, 120):
        rid = ok(c.post("/api/workflow-runs", json={"workflow_id": wid, "project_id": p, "paths": ["app.py"]}))["id"]
        asked.clear()
        with faults.armed(step, kind):
            try:
                c.portal.call(ctx.orchestrator.run_to_completion, rid)
            except Exception as exc:
                wrong.append(f"{step} ({faults.steps[step - 1]}): {exc}")
        if not faults.hit:
            break
        where, n = f"{step} ({faults.steps[step - 1]})", len(asked)
        r = ok(c.get(f"/api/workflow-runs/{rid}"))
        if r["status"] in ("running", "pending"):
            wrong.append(f"{where}: it stays as {r['status']}")
            continue
        if r["status"] != "completed":
            ok(c.post(f"/api/workflow-runs/{rid}/resume", json={}))
            c.portal.call(ctx.orchestrator.run_to_completion, rid)
            r = ok(c.get(f"/api/workflow-runs/{rid}"))
        if r["status"] != "completed" or len(asked) != len(r["steps"]):
            wrong.append(f"{where}: {r['status']}, {n} and then {len(asked) - n} requests for {len(r['steps'])} steps")
    assert step > 10 and not wrong, "\n".join(wrong)
