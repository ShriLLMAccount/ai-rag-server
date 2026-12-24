"""Failures around an agent run: broken streams, a database that refuses to write, lost workers, a sandbox that goes away."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from typing import Any

import pytest

from airag.agent import engine as engine_module
from airag.agent.service import AgentError
from airag.core.context import build_context
from airag.providers.base import ChatRequest, ErrorCode, ProviderConfig, ProviderError, StreamEvent
from airag.workers import broker as broker_module
from fixtures.agent_harness import FIX, PLAN, TEST_COMMAND, Harness, until
from fixtures.scripted_provider import ScriptedProvider

RUN = {"run_tests": True, "command": TEST_COMMAND}


@pytest.fixture
async def h(settings: Any) -> AsyncIterator[Harness]:
    yield Harness(build_context(settings))


class _Breaks(ScriptedProvider):
    """The connection is lost in the middle of the answers named in ``at`` (1 = the first request)."""

    at: tuple[int, ...] = ()

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        n, sent = len(self.requests) + 1, 0
        async for ev in super().stream_chat(req, cancel):
            yield ev
            sent += 1
            if n in self.at and sent > 8:
                raise ProviderError(ErrorCode.UNAVAILABLE, "connection lost", provider_id=self.id, started_output=True)


def _breaking(h: Harness, *replies: str, at: tuple[int, ...], **kw: Any) -> _Breaks:
    p = h.model(*replies, **kw)
    p.__class__ = _Breaks
    p.at = at  # type: ignore[attr-defined]
    return p  # type: ignore[return-value]


async def test_half_an_answer_is_never_used(h: Harness) -> None:
    """The first half of an answer can be a complete change to a file, while the second file that belongs to it is missing."""
    two = FIX + "<<<FILE calc/extra.py\nX = 1\nFILE>>>\n"
    m = _breaking(h, PLAN, two, two, at=(2,), locality="cloud")
    p = h.project()
    run = await h.settle(h.create(p))
    run = await h.go(run)
    assert run["state"] == "BLOCKED" and run["reason_code"] == "provider" and "connection lost" in run["reason"]
    assert h.ctx.db.scalar("SELECT COUNT(*) FROM patches") == 0
    assert run["usage"]["requests"] == 2 and run["usage"]["output_tokens"] > 5, "what was received is counted"
    run = h.agent.resume(h.user, run["id"])
    run = await h.settle(run)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and len(m.requests) == 3
    assert sorted(f["path"] for f in run["approval"]["patch"]["files"]) == ["calc/extra.py", "calc/prices.py"]


async def test_a_local_model_is_asked_again_after_a_broken_answer(h: Harness, monkeypatch: Any) -> None:
    monkeypatch.setattr(engine_module, "retry_delay", lambda exc: 0.0)
    m = _breaking(h, PLAN, FIX, FIX, at=(2,))
    run = await h.go(await h.settle(h.create(h.project())))
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and len(m.requests) == 3 and run["usage"]["requests"] == 3


@pytest.mark.parametrize("phase", ["PLANNING", "GENERATING", "TESTING"])
async def test_a_database_that_refuses_once_stops_the_run_and_loses_nothing(h: Harness, monkeypatch: Any, phase: str) -> None:
    h.model(PLAN, FIX, FIX)
    p = h.project()
    run = h.create(p)
    steps = {"PLANNING": 0, "GENERATING": 1, "TESTING": 2}[phase]
    for _ in range(steps):
        run = await h.settle(run)
        run = h.decide(run, **(RUN if run["state"] == "AWAITING_PATCH_APPROVAL" else {}))
    real, broken = h.agent.engine.end, []

    def end(*a: Any, **kw: Any) -> None:
        if not broken and h.agent.get(h.user, run["id"])["state"] == phase:
            broken.append(1)
            raise sqlite3.OperationalError("database or disk is full")
        real(*a, **kw)

    monkeypatch.setattr(h.agent.engine, "end", end)
    run = await h.settle(run)
    assert broken and run["state"] == "BLOCKED" and run["reason_code"] == "internal_error" and "disk is full" in run["reason"]
    assert "price - percent" in h.text(p, "calc/prices.py"), "the project is untouched"
    run = await h.settle(h.agent.resume(h.user, run["id"]))
    for _ in range(4):
        if run["state"] == "COMPLETED":
            break
        run = await h.go(run, **(RUN if run["state"] == "AWAITING_PATCH_APPROVAL" else {}))
    assert run["state"] == "COMPLETED" and run["result"]["verified"]


async def test_a_database_that_refuses_for_longer_is_not_asked_all_the_time(h: Harness, monkeypatch: Any) -> None:
    """Without a pause the run would start again at once, and each time ask the model for an answer that cannot be kept."""
    m = h.model(PLAN)
    e, tries = h.agent.engine, []
    run = h.create(h.project())

    def full(*a: Any, **kw: Any) -> None:
        tries.append(1)
        raise sqlite3.OperationalError("database or disk is full")

    with monkeypatch.context() as mp:
        for name in ("reserve", "add", "settle"):
            mp.setattr(e.meter, name, full)
        mp.setattr(engine_module, "transition", full)
        h.agent.start()
        await until(lambda: e._hold)
        before = len(tries)
        for _ in range(5):
            e.wake()
            await asyncio.sleep(0.02)
        assert len(tries) == before and not m.requests and run["id"] not in e._running
    e._hold[run["id"]] = 0.0  # the time is over and the disk has space again
    e.wake()
    await until(lambda: h.agent.get(h.user, run["id"])["state"] == "AWAITING_PLAN_APPROVAL")
    assert len(m.requests) == 1
    await h.agent.aclose()


@pytest.mark.parametrize(("locality", "after"), [("local", "PLANNING"), ("cloud", "PAUSED")])
async def test_an_answer_that_could_not_be_stored_is_like_one_lost_in_a_restart(h: Harness, monkeypatch: Any, locality: str, after: str) -> None:
    m = h.model(PLAN, locality=locality)
    e = h.agent.engine
    run = h.create(h.project())

    def full(*a: Any, **kw: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    real, end = engine_module.transition, e.end
    monkeypatch.setattr(engine_module, "transition", lambda db, r, to, **kw: full() if r["state"] == "PLANNING" else real(db, r, to, **kw))
    with monkeypatch.context() as mp:
        mp.setattr(e, "end", lambda *a, **kw: full() if m.requests else end(*a, **kw))
        await e.drive(run["id"])
    assert run["id"] in e._hold and len(m.requests) == 1 and h.agent.get(h.user, run["id"])["state"] == "PLANNING"
    monkeypatch.setattr(engine_module, "transition", real)
    run = await h.settle(run)
    asked = h.ctx.db.query("SELECT status FROM agent_steps WHERE run_id=? AND kind='model' ORDER BY seq", (run["id"],))
    assert asked[0]["status"] == "interrupted"
    if after == "PAUSED":
        assert run["state"] == "PAUSED" and len(m.requests) == 1, "a remote request is not repeated without a decision"
    else:
        assert run["state"] == "AWAITING_PLAN_APPROVAL" and len(m.requests) == 2


async def test_the_same_task_sent_twice_is_one_run(h: Harness) -> None:
    h.model(PLAN)
    p = h.project()
    a = h.create(p, key="k1")
    assert h.create(p, key="k1")["id"] == a["id"]
    assert h.create(p, key="k2")["id"] != a["id"], "another form"
    assert h.create(p, "Something else.", key="k1")["id"] != a["id"], "a corrected task is a new task"
    assert h.create(p)["id"] != h.create(p)["id"], "without a key nothing is guessed"


async def test_a_worker_that_vanishes_before_and_after_its_first_words(h: Harness, monkeypatch: Any) -> None:
    """The lease ends. Without output the job goes to another worker; after output nobody continues it, and the run stops."""
    ctx = h.ctx
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool",
                                        approved_classifications=["public", "private"], config={"models": [{"id": "m"}], "default_model": "m"}))
    broker = ctx.broker
    token, _ = broker.create_enrollment("pool")
    _, secret, _ = broker.register(token, name="w", models=[{"id": "m"}], capabilities={})
    w = broker.authenticate(secret)
    run = h.create(h.project(), provider="pool", roles={"default": {"provider_id": "pool", "model": "m"}})
    task = asyncio.create_task(h.agent.engine.drive(run["id"]))

    def lose(job: dict[str, Any]) -> None:
        ctx.db.execute("UPDATE inference_jobs SET lease_expires_at=? WHERE id=?", (broker_module.now() - 1, job["id"]))
        broker.reap()

    first = await broker.claim(w, 10)
    lose(first)
    second = await broker.claim(w, 10)
    assert second["id"] == first["id"] and second["lease_id"] != first["lease_id"]
    broker.append(w, second["id"], second["lease_id"], 0, ['{"understanding": "x", "steps"'])
    lose(second)
    await asyncio.wait_for(task, 20)
    run = h.agent.get(h.user, run["id"])
    assert run["state"] == "BLOCKED" and run["reason_code"].startswith("provider") and run["usage"]["requests"] == 1
    # The old worker comes back with the rest: too late.
    assert broker.complete(w, second["id"], second["lease_id"], 1, [': []}'], None)["status"] == "failed"
    assert h.agent.get(h.user, run["id"])["state"] == "BLOCKED"


async def test_a_sandbox_that_is_gone_makes_no_result(h: Harness) -> None:
    h.model(PLAN, FIX)
    run = await h.settle(h.create(h.project()))
    run = await h.go(run)

    async def broken(spec: Any) -> AsyncIterator[dict[str, Any]]:
        raise ConnectionError("broker is not reachable")
        yield {}

    working, h.runner.run = h.runner.run, broken
    run = await h.go(run, **RUN)
    assert run["state"] == "BLOCKED" and run["reason_code"] == "execution_failed" and not run["result"]["verified"]
    h.runner.run = working
    run = await h.settle(h.agent.resume(h.user, run["id"]))
    assert run["state"] == "AWAITING_EXECUTION_APPROVAL", "the command is asked for again, not repeated silently"
    run = await h.go(run, command=TEST_COMMAND)
    assert run["state"] == "AWAITING_FINAL_APPROVAL" and run["result"]["verified"]


async def test_a_change_to_a_file_that_was_altered_meanwhile_is_not_applied(h: Harness) -> None:
    """Something else wrote to the working copy after the change was shown: the shown difference is no longer the real one."""
    h.model(PLAN, FIX, FIX)
    run = await h.go(await h.settle(h.create(h.project())))
    copy = h.agent.row(h.user, run["id"])["copy_id"]
    h.ctx.workspace.write(copy, "calc/prices.py", h.ctx.workspace.read(copy, "calc/prices.py")["content"] + "\nEXTRA = 1\n")
    with pytest.raises(AgentError):
        h.decide(run, **RUN)
    assert "EXTRA" in h.ctx.workspace.read(copy, "calc/prices.py")["content"]
    now = h.agent.get(h.user, run["id"])
    assert now["state"] in ("AWAITING_PATCH_APPROVAL", "BLOCKED") and not now["result"].get("applied")
