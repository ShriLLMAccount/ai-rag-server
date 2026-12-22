"""An in-process provider that answers from a script and records exactly what it was sent (no inference)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any

from airag.providers.base import (
    Capabilities,
    ChatRequest,
    ErrorCode,
    HealthStatus,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
)

ALL = ["public", "private", "sensitive", "local_only"]
Reply = str | ProviderError | Callable[[ChatRequest], str]


class ScriptedProvider(Provider):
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

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.max_context = int(self.cfg.config.get("max_context", 32768))
        if hasattr(caps, "structured_output"):
            caps.structured_output = self.structured
        return caps

    async def health(self) -> HealthStatus:
        return HealthStatus(ok=True, detail="scripted")

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        self.requests.append(req)
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        try:
            if self.first_token_delay_s:
                await asyncio.sleep(self.first_token_delay_s)
            if isinstance(reply, ProviderError):
                raise reply
            text = reply(req) if callable(reply) else reply
            for i in range(0, len(text), 12):
                if cancel.is_set():
                    raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id, started_output=i > 0)
                yield StreamEvent(type="delta", text=text[i:i + 12])
            yield StreamEvent(type="usage", usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
            yield StreamEvent(type="done", finish_reason=self.finish_reason)
        except (asyncio.CancelledError, GeneratorExit):
            self.closed_early += 1
            raise

    def prompt_text(self, i: int = -1) -> str:
        out = []
        for m in self.requests[i].messages:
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
