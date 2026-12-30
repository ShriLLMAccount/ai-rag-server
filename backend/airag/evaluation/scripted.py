"""Stand-ins that follow a script: a provider that answers what it is told to, a sandbox that runs nothing, and a clock. No inference and no
execution takes place here."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from ..providers.base import (
    Capabilities,
    ChatRequest,
    ErrorCode,
    HealthStatus,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
)
from ..sandbox.backends import SandboxBackend

ALL = ["public", "private", "sensitive", "local_only"]
Reply = str | ProviderError | Callable[[ChatRequest], str]


class ScriptedProvider(Provider):
    """Answers from a list, the last entry again and again, and keeps exactly what it was sent."""

    kind = "simulated"

    def __init__(self, cfg: ProviderConfig, replies: list[Reply], *, finish_reason: str = "stop",
                 first_token_delay_s: float = 0.0, structured: bool = False) -> None:
        super().__init__(cfg)
        self.replies = replies
        self.finish_reason = finish_reason
        self.first_token_delay_s = first_token_delay_s
        self.structured = structured
        self.requests: list[ChatRequest] = []
        self.closed_early = 0
        self.at_work = self.most_at_work = 0
        self.arrived = asyncio.Event()             # a request is here
        self.gate: asyncio.Event | None = None     # set: every answer waits for it before its first word
        self.half: asyncio.Event | None = None     # set: every answer waits for it after its first piece
        self.breaks: ProviderError | None = None   # raised after the first piece

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.max_context = int(self.cfg.config.get("max_context", 32768))
        if hasattr(caps, "structured_output"):
            caps.structured_output = self.structured
        return caps

    async def health(self) -> HealthStatus:
        return HealthStatus(ok=True, detail="scripted")

    async def _wait(self, gate: asyncio.Event, cancel: asyncio.Event) -> None:
        both = [asyncio.ensure_future(e.wait()) for e in (gate, cancel)]
        try:
            await asyncio.wait(both, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in both:
                t.cancel()

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        self.requests.append(req)
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        self.at_work += 1
        self.most_at_work = max(self.most_at_work, self.at_work)
        self.arrived.set()
        try:
            if self.first_token_delay_s:
                await asyncio.sleep(self.first_token_delay_s)
            if self.gate is not None:
                await self._wait(self.gate, cancel)
            if isinstance(reply, ProviderError):
                raise reply
            text = reply(req) if callable(reply) else reply
            for i in range(0, len(text), 12):
                if cancel.is_set():
                    raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id, started_output=i > 0)
                yield StreamEvent(type="delta", text=text[i:i + 12])
                if i == 0 and self.breaks is not None:
                    raise self.breaks
                if i == 0 and self.half is not None:
                    await self._wait(self.half, cancel)
                    if cancel.is_set():
                        raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id, started_output=True)
            yield StreamEvent(type="usage", usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
            yield StreamEvent(type="done", finish_reason=self.finish_reason)
        except (asyncio.CancelledError, GeneratorExit):
            self.closed_early += 1
            raise
        finally:
            self.at_work -= 1

    def prompt_text(self, i: int = -1) -> str:
        return text_of(self.requests[i])


def text_of(req: ChatRequest) -> str:
    out = []
    for m in req.messages:
        c = m["content"]
        out.append(c if isinstance(c, str) else "\n".join(p.get("text", "") for p in c))
    return "\n".join(out)


def install(ctx: Any, provider_id: str, replies: list[Reply], *, locality: str = "local",
            approved: list[str] | None = None, **kw: Any) -> ScriptedProvider:
    """Register a scripted provider in a running application context and return it."""
    config = kw.pop("config", {})
    cfg = ProviderConfig(id=provider_id, kind="simulated", display_name=provider_id, locality=locality,
                         approved_classifications=approved or ALL[:3 if locality == "cloud" else 4],
                         config={"models": [{"id": "scripted"}], "max_retries": 0, **config})
    ctx.providers.upsert(cfg)
    ctx.providers.get(provider_id)
    p = ScriptedProvider(ctx.providers.get_config(provider_id), replies, **kw)
    ctx.providers._providers[provider_id] = p
    return p


def citing(text: str) -> Callable[[ChatRequest], str]:
    """An answer in which ``{word}`` becomes the number of the source that contains this word, as a careful model would do it."""
    def reply(req: ChatRequest) -> str:
        sources = re.findall(r"<source number=\"(\d+)\"[^>]*>(.*?)</source>", text_of(req), re.DOTALL)

        def number(m: re.Match[str]) -> str:
            return next((n for n, body in sources if m.group(1).lower() in body.lower()), "0")
        return re.sub(r"\{([^{}]+)\}", number, text)
    return reply


class ScriptedSandbox(SandboxBackend):
    """Says what the command would have printed. ``answer`` gets the command and the directory and returns output and exit code; it reads files
    at most. It starts no process."""

    name = "scripted"

    def __init__(self, workspaces: Any, answer: Callable[[str, Any], tuple[str, int]]) -> None:
        self.workspaces, self.answer = workspaces, answer
        self.ran: list[str] = []

    async def available(self) -> bool:
        return True

    async def run(self, spec: Any) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        self.ran.append(spec.argv[-1])
        yield {"type": "started", "container": "scripted"}
        out, code = self.answer(spec.argv[-1], self.workspaces / spec.project_id)
        yield {"type": "output", "stream": "stdout", "data": out}
        yield {"type": "exit", "status": "completed" if code == 0 else "failed", "exit_code": code}


class Clock:
    """Replaces ``time.time`` in the process of the scenarios: it starts at a fixed moment and only moves when it is asked, by a millisecond each
    time, or when a scenario moves it. ``time.monotonic`` stays, because waiting depends on it."""

    START = 1_767_258_000.0  # 2026-01-01 09:00:00 UTC

    def __init__(self) -> None:
        self.at = self.START
        self._real = time.time

    def __call__(self) -> float:
        self.at = round(self.at + 0.001, 3)
        return self.at

    def forward(self, seconds: float) -> None:
        self.at += seconds

    def __enter__(self) -> Clock:
        self.at = self.START
        time.time = self  # type: ignore[assignment]
        return self

    def __exit__(self, *exc: object) -> None:
        time.time = self._real
