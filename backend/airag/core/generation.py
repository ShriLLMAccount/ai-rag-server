"""In-process registry of running generations with resumable subscriptions.

A generation runs as a background task decoupled from any HTTP connection.
Clients subscribe to its event stream and may reconnect from an offset; if
the client disconnects, generation continues and its output is persisted.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Generation:
    message_id: str
    owner_id: str
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    text: str = ""
    done: bool = False
    final: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    task: asyncio.Task[None] | None = None
    _cond: asyncio.Condition = field(default_factory=asyncio.Condition)
    _events: list[dict[str, Any]] = field(default_factory=list)

    async def emit(self, event: dict[str, Any]) -> None:
        async with self._cond:
            if event.get("type") == "delta":
                self.text += event.get("text", "")
            elif event.get("type") == "meta":
                self.meta.update(event)
            self._events.append(event)
            self._cond.notify_all()

    async def finish(self, final: dict[str, Any]) -> None:
        async with self._cond:
            self.done = True
            self.final = final
            self._events.append({"type": "end", **final})
            self._cond.notify_all()

    async def subscribe(self, from_event: int = 0) -> AsyncIterator[dict[str, Any]]:
        idx = from_event
        while True:
            async with self._cond:
                while idx >= len(self._events) and not self.done:
                    await self._cond.wait()
                batch = self._events[idx:]
                idx = len(self._events)
                finished = self.done
            for ev in batch:
                yield ev
            if finished and idx >= len(self._events):
                return


class GenerationRegistry:
    def __init__(self) -> None:
        self._gens: dict[str, Generation] = {}
        self._searching: list[tuple[str, str, str]] = []  # user, conversation and name of the requests that are not stored yet
        self._asked: dict[tuple[str, str], str] = {}  # user and the name that the page gave its request: the message, or "" if it was stopped before there was one

    def create(self, message_id: str, owner_id: str) -> Generation:
        g = Generation(message_id=message_id, owner_id=owner_id)
        self._gens[message_id] = g
        return g

    def get(self, message_id: str) -> Generation | None:
        return self._gens.get(message_id)

    def begun(self, owner_id: str, request_id: str, message_id: str) -> None:
        if request_id:
            self._note(owner_id, request_id, message_id)

    @contextlib.contextmanager
    def searching(self, owner_id: str, conversation_id: str, request_id: str) -> Iterator[None]:
        """While the passages for a question are looked for, only this knows of it: the message is stored afterwards."""
        entry = (owner_id, conversation_id, request_id)
        self._searching.append(entry)
        try:
            yield
        finally:
            self._searching.remove(entry)

    def asked(self, owner_id: str, conversation_id: str) -> list[str]:
        """The questions of a conversation that will be stored in a moment, by the names that the page gave them."""
        return [r for u, c, r in self._searching if r and (u, c) == (owner_id, conversation_id) and not self.withdrawn(u, r)]

    def withdrawn(self, owner_id: str, request_id: str) -> bool:
        return bool(request_id) and self._asked.get((owner_id, request_id)) == ""

    def withdraw(self, owner_id: str, request_id: str) -> bool:
        """Stop a question whose answer has no name yet: the search in the documents comes first, and can take a while."""
        if message_id := self._asked.get((owner_id, request_id)):
            return self.cancel(message_id)
        self._note(owner_id, request_id, "")
        return True

    def _note(self, owner_id: str, request_id: str, message_id: str) -> None:
        self._asked[(owner_id, request_id)] = message_id
        while len(self._asked) > 2000:
            self._asked.pop(next(iter(self._asked)))

    def active(self) -> list[Generation]:
        return [g for g in self._gens.values() if not g.done]

    def ended(self) -> list[Generation]:
        return [g for g in list(self._gens.values()) if g.done]

    def cancel(self, message_id: str) -> bool:
        g = self._gens.get(message_id)
        if g is None or g.done:
            return False
        g.cancel.set()
        return True

    def drop(self, message_id: str) -> None:
        self._gens.pop(message_id, None)

    def forget_later(self, message_id: str, delay_s: float = 300.0, keep: Callable[[], bool] = lambda: False) -> None:
        """``keep``: while this says so, for example because the disk does not take the answer, this is the only place that has it."""
        async def _drop() -> None:
            pause = delay_s
            while True:
                await asyncio.sleep(pause)
                if not keep():
                    break
                pause = 30.0
            self.drop(message_id)

        with contextlib.suppress(RuntimeError):
            asyncio.get_running_loop().create_task(_drop())

    async def shutdown(self) -> None:
        for g in list(self._gens.values()):
            g.cancel.set()
        tasks = [g.task for g in self._gens.values() if g.task and not g.task.done()]
        if tasks:
            await asyncio.wait(tasks, timeout=5)
