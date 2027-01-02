"""RC10D.3A: credentials of workers that were withdrawn, while the worker waits, works or comes back. The protocol is used as a worker uses it; no model is asked."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_worker_app
from airag.providers.base import ProviderConfig
from airag.workers import broker as module
from airag.workers.broker import JobConflict, WorkerAuthError
from conftest import TEST_PASSWORD
from rc10d3a_tools import OTHER, ask_without_body


@pytest.fixture
def broker(ctx: Any) -> Any:
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool", approved_classifications=["public"]))
    return ctx.broker


def worker(broker: Any, by: str = "") -> tuple[Any, str, str]:
    token, info = broker.create_enrollment("pool", created_by=by)
    _, secret, _ = broker.register(token, name="w", models=[{"id": "m"}], capabilities={})
    return broker.authenticate(secret), secret, info["id"]


async def submit(broker: Any) -> str:
    return await broker.submit("pool", {"messages": [{"role": "user", "content": "the question"}], "params": {}}, classification="public", model="m", message_id=None, deadline_s=60.0)


@pytest.mark.parametrize("what", ["worker", "enrollment", "pool"])
def test_defect_a_worker_that_was_revoked_while_it_waited_gets_no_question(broker: Any, what: str) -> None:
    """It asks for work and waits for up to half a minute. Its credential was looked at only before that."""
    w, _, eid = worker(broker)

    async def both() -> Any:
        waiting = asyncio.ensure_future(broker.claim(w, 3))
        while not broker._cond("pool")._waiters:  # noqa: ASYNC110 - the broker says to nobody that somebody waits
            await asyncio.sleep(0.01)
        broker.db.execute({"worker": "UPDATE workers SET status = 'revoked'", "enrollment": "UPDATE worker_enrollments SET revoked_at = 1", "pool": "UPDATE providers SET enabled = 0 WHERE id = 'pool'"}[what])
        await submit(broker)
        return await waiting

    assert asyncio.run(both()) is None
    assert broker.db.scalar("SELECT worker_id FROM inference_jobs") is None


def test_defect_what_a_revoked_worker_still_sends_is_not_taken(broker: Any) -> None:
    w, _, eid = worker(broker)
    asyncio.run(submit(broker))
    job = asyncio.run(broker.claim(w, 0))
    broker.db.execute("UPDATE worker_enrollments SET revoked_at = 1 WHERE id = ?", (eid,))
    for send in (lambda: broker.append(w, job["id"], job["lease_id"], 0, ["text"]), lambda: broker.complete(w, job["id"], job["lease_id"], 0, [], None),
                 lambda: broker.fail(w, job["id"], job["lease_id"], "e", True)):
        with pytest.raises(JobConflict, match="revoked"):
            send()
    assert broker.db.scalar("SELECT output_chars FROM inference_jobs") == 0


def test_defect_a_worker_that_was_quiet_is_revoked_with_its_enrollment(broker: Any) -> None:
    """CLAUDE-102: only active ones were. One that had been quiet for a while stayed on the list, as if it could come back."""
    w, secret, eid = worker(broker)
    broker.db.execute("UPDATE workers SET status = 'stale'")
    assert broker.revoke_enrollment(eid) and broker.db.scalar("SELECT status FROM workers WHERE id = ?", (w.id,)) == "revoked"
    with pytest.raises(WorkerAuthError):
        broker.authenticate(secret)


def test_defect_coming_back_does_not_undo_a_revocation_at_the_same_moment(broker: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    w, secret, _ = worker(broker)
    broker.db.execute("UPDATE workers SET status = 'stale'")
    real = broker.db.one

    def one(sql: str, params: Any = ()) -> Any:
        row = real(sql, params)
        if "FROM workers WHERE token_hash" in sql:
            broker.db.execute("UPDATE workers SET status = 'revoked' WHERE id = ?", (w.id,))  # right after it was read as quiet
        return row

    monkeypatch.setattr(broker.db, "one", one)
    with pytest.raises(WorkerAuthError):
        broker.authenticate(secret)
    assert broker.db.scalar("SELECT status FROM workers WHERE id = ?", (w.id,)) == "revoked"


def test_a_quiet_worker_that_was_not_revoked_comes_back(broker: Any) -> None:
    w, secret, _ = worker(broker)
    broker.db.execute("UPDATE workers SET status = 'stale'")
    assert broker.authenticate(secret).id == w.id and broker.db.scalar("SELECT status FROM workers") == "active"


@pytest.mark.parametrize("change", ["disabled", "no administrator any more", "removed"])
def test_defect_tokens_of_an_administrator_end_with_their_rights(ctx: Any, broker: Any, change: str) -> None:
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    carol, dave = ctx.auth.create_user("carol", OTHER, is_admin=True).id, ctx.auth.create_user("dave", OTHER, is_admin=True).id
    unused, _ = broker.create_enrollment("pool", created_by=carol)
    _, hers, _ = worker(broker, carol)
    _, his, _ = worker(broker, dave)
    if change == "no administrator any more":
        ctx.auth.set_admin("carol", False)
    else:
        ctx.auth.set_disabled("carol", True)
        if change == "removed":
            ctx.auth.remove("carol")
    with pytest.raises(WorkerAuthError):
        broker.authenticate(hers)
    with pytest.raises(WorkerAuthError):
        broker.register(unused, name="x", models=[], capabilities={})
    assert broker.authenticate(his)


def test_defect_a_clock_that_was_set_back_does_not_make_tokens_last(broker: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _, secret, _ = worker(broker)
    unused, _ = broker.create_enrollment("pool")
    t = time.time()
    monkeypatch.setattr(module, "now", lambda: t - 30 * 86400)
    with pytest.raises(WorkerAuthError, match="clock"):
        broker.authenticate(secret)
    with pytest.raises(WorkerAuthError):
        broker.register(unused, name="x", models=[], capabilities={})
    monkeypatch.setattr(module, "now", lambda: t)
    assert broker.authenticate(secret), "nothing was withdrawn: the clock is right again"


def test_defect_a_large_body_is_not_read_from_an_unknown_worker(ctx: Any, broker: Any) -> None:
    _, secret, _ = worker(broker)
    for app in (create_worker_app(ctx), __import__("airag.api.app", fromlist=["create_app"]).create_app(ctx, background=False)):
        path = "/worker-api/v1/jobs/j_1/events"
        for given in ({}, {"authorization": "Bearer wk_unknown"}, {"authorization": "Basic x"}):
            assert ask_without_body(app, path, 3_000_000, given) == (401, 0)
        assert ask_without_body(app, path, 300_000, {"authorization": f"Bearer {secret}"})[1] > 0
        assert ask_without_body(app, "/worker-api/v1/register", 300_000) == (413, 0)


def test_a_worker_goes_through_its_whole_life(ctx: Any, broker: Any) -> None:
    token, _ = broker.create_enrollment("pool")
    with TestClient(create_worker_app(ctx)) as c:
        r = c.post("/worker-api/v1/register", json={"name": "w", "models": [{"id": "m"}]}, headers={"Authorization": f"Bearer {token}"}).json()
        mine = {"Authorization": f"Bearer {r['token']}"}
        asyncio.run(submit(broker))
        job = c.post("/worker-api/v1/jobs/claim", json={"wait_s": 0}, headers=mine).json()["job"]
        big = ["x" * 1000] * 200
        sent = c.post(f"/worker-api/v1/jobs/{job['id']}/complete", json={"lease_id": job["lease_id"], "seq": 0, "chunks": big}, headers=mine)
        assert sent.status_code == 200, sent.text
        assert c.post("/worker-api/v1/heartbeat", headers=mine).status_code == 200
