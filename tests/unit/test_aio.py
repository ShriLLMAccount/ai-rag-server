"""Before Python 3.12 ``asyncio.wait_for`` loses a cancellation that comes in the same moment as the result (seen as a CI job that never ended)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

import airag
from airag.aio import wait_for


async def test_a_loop_that_is_woken_and_cancelled_at_once_ends() -> None:
    wake = asyncio.Event()

    async def loop() -> None:
        while True:
            wake.clear()
            await wait_for(wake.wait(), 5)

    for turns in range(4):  # the wake-up is on its way, has arrived, was already noticed
        t = asyncio.create_task(loop())
        await asyncio.sleep(0.01)
        wake.set()
        for _ in range(turns):
            await asyncio.sleep(0)
        t.cancel()
        done, _ = await asyncio.wait({t}, timeout=2)
        assert done and t.cancelled(), turns


async def test_it_gives_the_result_or_a_timeout() -> None:
    assert await wait_for(asyncio.sleep(0, "x"), 1) == "x" and await wait_for(asyncio.sleep(0, "x"), None) == "x"
    with pytest.raises(TimeoutError):
        await wait_for(asyncio.sleep(5), 0.01)
    kept = asyncio.create_task(asyncio.sleep(0.05, "kept"))
    with pytest.raises(TimeoutError):
        await wait_for(asyncio.shield(kept), 0.01)
    assert await kept == "kept"


@pytest.mark.parametrize("name", ["agent", "orchestrator"])
async def test_a_shutdown_ends_the_background_loops(ctx, name: str) -> None:
    part = ctx.agent.engine if name == "agent" else ctx.orchestrator
    for turns in range(4):
        part.start()
        await asyncio.sleep(0.02)
        part._wake.set()
        for _ in range(turns):
            await asyncio.sleep(0)
        t = asyncio.create_task(part.aclose())
        done, _ = await asyncio.wait({t}, timeout=5)
        assert done, turns


def test_the_application_uses_only_this_one() -> None:
    root = Path(airag.__file__).parent
    assert [str(p) for p in root.rglob("*.py") if p.name != "aio.py" and "asyncio.wait_for(" in p.read_text()] == []
