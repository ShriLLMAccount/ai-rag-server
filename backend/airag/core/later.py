"""Results that must not be lost because the disk is full or the database is busy at the moment they are ready."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
from collections.abc import Callable

log = logging.getLogger("airag.store")


class Later:
    """Writes at once, or again and again until it works. Until then the result is only in memory."""

    def __init__(self) -> None:
        self._waiting: dict[str, tuple[Callable[[], object], asyncio.Task[None]]] = {}
        self._first: set[asyncio.Task[bool]] = set()

    def write(self, key: str, work: Callable[[], object]) -> bool:
        try:
            work()
            return True
        except sqlite3.Error as exc:
            log.error("the result of %s could not be stored (%s); trying again until it is", key, exc)
            self._waiting[key] = work, asyncio.get_running_loop().create_task(self._again(key, work))
            return False

    async def store(self, key: str, work: Callable[[], object]) -> bool:
        """As ``write``, in a thread: a database that somebody else is writing to holds up this result, and not every other request. Whoever waits
        here can be cancelled; the writing cannot."""
        async def first() -> bool:
            try:
                await asyncio.to_thread(work)
                return True
            except sqlite3.Error as exc:
                log.error("the result of %s could not be stored (%s); trying again until it is", key, exc)
                self._waiting[key] = work, asyncio.get_running_loop().create_task(self._again(key, work))
                return False

        job = asyncio.get_running_loop().create_task(first())
        self._first.add(job)
        job.add_done_callback(self._first.discard)
        return await asyncio.shield(job)

    async def until(self, key: str, work: Callable[[], object]) -> None:
        """As ``store``, and comes back when it is stored. For work whose next step reads this one. Whoever waits here can be cancelled."""
        if not await self.store(key, work) and key in self._waiting:
            await asyncio.wait({self._waiting[key][1]})

    def waiting(self, key: str) -> bool:
        return key in self._waiting

    async def _again(self, key: str, work: Callable[[], object]) -> None:
        delay = 2.0
        while True:
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, 30.0)
            with contextlib.suppress(sqlite3.Error):
                await asyncio.to_thread(work)
                self._waiting.pop(key, None)
                log.warning("the result of %s is stored now", key)
                return

    async def aclose(self) -> None:
        """One last attempt, before the database closes."""
        if self._first:
            await asyncio.wait(set(self._first))
        for key, (work, task) in list(self._waiting.items()):
            task.cancel()
            try:
                work()
            except sqlite3.Error as exc:
                log.error("the result of %s is lost: %s", key, exc)
        self._waiting.clear()
