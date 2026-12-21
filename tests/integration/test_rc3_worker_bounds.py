"""A notebook worker is a bounded run: it stops after ``max_jobs`` claims (real HTTP, fake inference server)."""

from __future__ import annotations

import time

from test_worker_e2e import _conversation, _start_worker, stack  # noqa: F401 - reuse the real-HTTP stack

from fixtures.fake_inference import make_fake_inference
from fixtures.servers import LiveServer


def test_worker_stops_after_max_jobs_and_deregisters(stack) -> None:  # noqa: F811
    with LiveServer(make_fake_inference()) as inf:
        w, t = _start_worker(stack, inf.url + "/v1", max_jobs=2)
        for i in range(2):
            cid = _conversation(stack["client"])
            r = stack["client"].post(f"/api/conversations/{cid}/messages",
                                     json={"content": f"job {i}", "stream": False, "use_retrieval": False})
            assert r.json()["status"] == "complete"
        t.join(timeout=20)
        assert not t.is_alive(), "the worker kept running past its job limit"
        assert w.jobs_claimed == 2 and w.jobs_done == 2
        row = stack["ctx"].db.one("SELECT status FROM workers WHERE id = ?", (w.worker_id,))
        assert row["status"] != "active"          # deregistered on the way out
        # a third request has no worker: it is queued, not silently executed by a stale worker
        cid = _conversation(stack["client"])
        t0 = time.monotonic()
        r = stack["client"].post(f"/api/conversations/{cid}/messages",
                                 json={"content": "third", "stream": False, "use_retrieval": False})
        assert r.json()["status"] == "error" and time.monotonic() - t0 < 30


def test_max_jobs_zero_means_unbounded_by_count() -> None:
    from airag_worker import WorkerConfig

    assert WorkerConfig(server_url="https://x.invalid", enrollment_token="we_x").max_jobs == 0
