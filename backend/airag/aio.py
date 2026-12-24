"""``asyncio.wait_for`` as it works since Python 3.12.

In 3.11 it swallows the cancellation of a task if what it waits for ends in the same moment. A background loop that is woken and
cancelled at once then goes on for ever, and the shutdown waits for it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TypeVar

T = TypeVar("T")


async def wait_for(awaitable: Awaitable[T], timeout: float | None) -> T:
    async with asyncio.timeout(timeout):
        return await awaitable
