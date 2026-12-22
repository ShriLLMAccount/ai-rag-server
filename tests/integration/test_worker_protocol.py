"""Job broker protocol: enrollment, leases, fencing, idempotent appends, reaping, revocation."""

from __future__ import annotations

import asyncio
import time

import pytest

from airag.providers.base import ProviderConfig
from airag.workers.broker import JobConflict, WorkerAuthError


@pytest.fixture
def broker(ctx):
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool",
                                        approved_classifications=["public"]))
    return ctx.broker


def _worker(broker, models=("m",)):
    token, _ = broker.create_enrollment("pool")
    wid, wtoken, _ = broker.register(token, name="w", models=[{"id": m} for m in models], capabilities={})
    return broker.authenticate(wtoken), wtoken


def _submit(broker, model="m", deadline_s=60.0) -> str:
    return asyncio.run(broker.submit("pool", {"messages": [{"role": "user", "content": "hi"}], "params": {}},
                                     classification="public", model=model, message_id=None, deadline_s=deadline_s))


def _claim(broker, w):
    return asyncio.run(broker.claim(w, 0))


def test_enrollment_rules(broker) -> None:
    with pytest.raises(ValueError):
        broker.create_enrollment("simulated")  # not a worker pool
    token, info = broker.create_enrollment("pool", max_uses=1)
    broker.register(token, name="a", models=[], capabilities={})
    with pytest.raises(WorkerAuthError):
        broker.register(token, name="b", models=[], capabilities={})
    token2, info2 = broker.create_enrollment("pool")
    broker.revoke_enrollment(info2["id"])
    with pytest.raises(WorkerAuthError):
        broker.register(token2, name="c", models=[], capabilities={})


def test_expired_enrollment_rejected(broker) -> None:
    token, info = broker.create_enrollment("pool")
    broker.db.execute("UPDATE worker_enrollments SET expires_at = ? WHERE id = ?", (time.time() - 1, info["id"]))
    with pytest.raises(WorkerAuthError):
        broker.register(token, name="x", models=[], capabilities={})


def test_bad_worker_tokens(broker) -> None:
    for t in (None, "", "we_notaworkertoken", "wk_" + "0" * 40, "x" * 500):
        with pytest.raises(WorkerAuthError):
            broker.authenticate(t)


def test_model_matching(broker) -> None:
    w, _ = _worker(broker, models=("other",))
    _submit(broker, model="m")
    assert _claim(broker, w) is None
    w2, _ = _worker(broker, models=("m",))
    assert _claim(broker, w2) is not None


def test_lease_fencing_and_idempotent_append(broker, monkeypatch) -> None:
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(broker, "_publish", lambda job_id, ev: sent.append((job_id, ev)))

    def received() -> str:
        return "".join(ev["text"] for job_id, ev in sent if job_id == jid and ev["type"] == "delta")

    w, _ = _worker(broker)
    jid = _submit(broker)
    job = _claim(broker, w)
    assert job["id"] == jid
    broker.append(w, jid, job["lease_id"], 0, ["a", "b"])
    broker.append(w, jid, job["lease_id"], 0, ["a", "b"])  # duplicate retry: ignored
    broker.append(w, jid, job["lease_id"], 1, ["b", "c"])  # overlapping retry
    assert received() == "abc"
    with pytest.raises(JobConflict):
        broker.append(w, jid, job["lease_id"], 10, ["gap"])
    with pytest.raises(JobConflict):
        broker.append(w, jid, "0" * 32, 3, ["x"])  # stale / forged lease
    other, _ = _worker(broker)
    with pytest.raises(JobConflict):
        broker.append(other, jid, job["lease_id"], 3, ["x"])  # another worker
    res = broker.complete(w, jid, job["lease_id"], 3, ["d"], {"completion_tokens": 4})
    assert res["status"] == "completed"
    assert received() == "abcd"
    # The job keeps the length only: an answer that is not checked yet must not be readable there.
    row = broker.db.one("SELECT output_text, output_chars FROM inference_jobs WHERE id=?", (jid,))
    assert (row["output_text"], row["output_chars"]) == ("", 4)


def test_output_size_cap(broker) -> None:
    broker.max_output_chars = 10
    w, _ = _worker(broker)
    jid = _submit(broker)
    job = _claim(broker, w)
    with pytest.raises(JobConflict):
        broker.append(w, jid, job["lease_id"], 0, ["x" * 11])


def test_retryable_failure_requeues_only_without_output(broker) -> None:
    w, _ = _worker(broker)
    jid = _submit(broker)
    job = _claim(broker, w)
    assert broker.fail(w, jid, job["lease_id"], "oom", retryable=True)["status"] == "queued"
    job2 = _claim(broker, w)
    broker.append(w, jid, job2["lease_id"], 0, ["partial"])
    assert broker.fail(w, jid, job2["lease_id"], "oom", retryable=True)["status"] == "failed"


def test_expired_lease_requeued_then_failed(broker) -> None:
    w, _ = _worker(broker)
    jid = _submit(broker)
    _claim(broker, w)
    broker.db.execute("UPDATE inference_jobs SET lease_expires_at = ? WHERE id = ?", (time.time() - 1, jid))
    broker.reap()
    assert broker.db.scalar("SELECT status FROM inference_jobs WHERE id=?", (jid,)) == "queued"
    job = _claim(broker, w)
    broker.append(w, jid, job["lease_id"], 0, ["x"])
    broker.db.execute("UPDATE inference_jobs SET lease_expires_at = ? WHERE id = ?", (time.time() - 1, jid))
    broker.reap()
    # Output had started: never handed to another worker (no splicing of two generations).
    assert broker.db.scalar("SELECT status FROM inference_jobs WHERE id=?", (jid,)) == "failed"


def test_stale_worker_and_revocation(broker) -> None:
    w, token = _worker(broker)
    jid = _submit(broker)
    _claim(broker, w)
    broker.db.execute("UPDATE workers SET last_heartbeat_at = ? WHERE id = ?", (time.time() - 10_000, w.id))
    broker.reap()
    assert broker.db.scalar("SELECT status FROM workers WHERE id=?", (w.id,)) == "stale"
    assert broker.db.scalar("SELECT status FROM inference_jobs WHERE id=?", (jid,)) == "queued"
    broker.revoke_worker(w.id)
    with pytest.raises(WorkerAuthError):
        broker.authenticate(token)


def test_cancel_queued_and_leased(broker) -> None:
    w, _ = _worker(broker)
    j1 = _submit(broker)
    broker.cancel(j1)
    assert broker.db.scalar("SELECT status FROM inference_jobs WHERE id=?", (j1,)) == "cancelled"
    j2 = _submit(broker)
    job = _claim(broker, w)
    assert job["id"] == j2
    broker.cancel(j2)
    assert broker.append(w, j2, job["lease_id"], 0, ["x"])["cancel"] is True


def test_deadline_expiry(broker) -> None:
    jid = _submit(broker, deadline_s=0.01)
    time.sleep(0.05)
    broker.reap()
    assert broker.db.scalar("SELECT status FROM inference_jobs WHERE id=?", (jid,)) == "expired"


def test_restart_fails_inflight_jobs(broker) -> None:
    jid = _submit(broker)
    broker.recover_on_startup()
    assert broker.db.scalar("SELECT status FROM inference_jobs WHERE id=?", (jid,)) == "failed"


def test_worker_api_auth_failures_are_rate_limited(client) -> None:
    codes = [client.post("/worker-api/v1/heartbeat", headers={"Authorization": "Bearer wk_bad"}).status_code
             for _ in range(35)]
    assert codes[0] == 401
    assert codes[-1] == 429
