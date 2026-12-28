"""What the long run of the stability test found: things that only matter when the application runs for weeks."""

from __future__ import annotations

import asyncio
import gc
from typing import Any


def keyed_by(what: str) -> list[str]:
    """Collections in memory that still have an entry for this id."""
    def about(key: object) -> bool:
        return what in key if isinstance(key, tuple) else key == what

    return [f"{type(o).__name__} with {len(o)} entries" for o in gc.get_objects() if type(o) in (dict, set) and any(about(k) for k in list(o))]


def test_defect_nothing_stays_in_memory_of_a_project_that_is_gone(app_ctx: Any) -> None:
    """There was a lock for indexing for every project that had ever existed."""
    c, _ = app_ctx
    pid = c.post("/api/projects", json={"name": "short-lived"}).json()["id"]
    c.put(f"/api/projects/{pid}/files/content", json={"path": "a.md", "content": "# Zebra\n\nThe zebra eats grass.\n"}).raise_for_status()
    assert c.post(f"/api/projects/{pid}/index").json()["indexed"] == 1
    assert c.post(f"/api/projects/{pid}/search", json={"query": "zebra"}).json()["results"]
    assert keyed_by(pid), "the vectors of the project are in memory while it is in use: this test sees them"
    c.delete(f"/api/projects/{pid}").raise_for_status()
    gc.collect()
    assert keyed_by(pid) == []


def test_a_project_is_indexed_by_one_at_a_time_also_after_a_failure(app_ctx: Any, monkeypatch: Any) -> None:
    c, ctx = app_ctx
    pid = c.post("/api/projects", json={"name": "x"}).json()["id"]
    calls: list[str] = []

    async def slow(project_id: str, **_: Any) -> dict[str, Any]:
        calls.append(project_id)
        await asyncio.sleep(0.05)
        if len(calls) == 3:
            raise RuntimeError("synthetic")
        return {"status": "ready"}

    async def scenario() -> list[Any]:
        at_once = await asyncio.gather(*(ctx.retrieval.index_project(p) for p in (pid, pid, "p_other")))
        fails = await asyncio.gather(ctx.retrieval.index_project(pid), return_exceptions=True)
        return [*at_once, str(fails[0]), await ctx.retrieval.index_project(pid)]

    monkeypatch.setattr(ctx.retrieval, "_index", slow)
    ready, busy = {"status": "ready"}, {"status": "already_running"}
    assert asyncio.run(scenario()) == [ready, busy, ready, "synthetic", ready]
    assert calls == [pid, "p_other", pid, pid]
