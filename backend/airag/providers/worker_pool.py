"""Provider backed by the distributed worker job queue.

A request becomes an ``inference_jobs`` row for this pool. Registered workers
(e.g. a manually launched Kaggle notebook) claim it, run inference on their own
accelerator and stream chunks back over authenticated HTTPS. The application
never connects *to* the worker.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

from ..aio import wait_for
from .base import (
    LAST_CHECK,
    Capabilities,
    ChatRequest,
    ErrorCode,
    HealthStatus,
    ModelInfo,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
)

if TYPE_CHECKING:
    from ..workers.broker import JobBroker


class WorkerPoolProvider(Provider):
    kind = "worker_pool"

    def __init__(self, cfg: ProviderConfig, broker: JobBroker, *, queue_timeout_s: float = 120.0) -> None:
        super().__init__(cfg)
        self.broker = broker
        self.queue_timeout_s = float(cfg.config.get("queue_timeout_s", queue_timeout_s))

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.model_discovery = True
        return caps

    async def list_models(self) -> list[ModelInfo]:
        configured = {m.id: m for m in self.configured_models()}
        for m in self.broker.active_models(self.id):
            if m["id"] not in configured:
                configured[m["id"]] = ModelInfo(id=m["id"], context_length=m.get("context_length"), source="worker")
        return list(configured.values())

    async def health(self) -> HealthStatus:
        st = self.broker.pool_status(self.id)
        n = st["active_workers"]
        models = await self.list_models()
        if n == 0:
            return HealthStatus(ok=False, detail="no active workers (launch a worker notebook to enable)",
                                models=models)
        return HealthStatus(ok=True, detail=f"{n} active worker(s)", models=models)

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        if self.on_connect is not None:
            await self.on_connect()
        deadline = float(self.cfg.config.get("job_deadline_s", max(self.cfg.timeout_s, 60) + self.queue_timeout_s))
        model = req.model or self.cfg.default_model
        job_id = await self.broker.submit(
            self.id,
            {"messages": req.messages, "params": req.params.to_dict()},
            classification=req.classification,
            model=model,
            message_id=req.request_id or None,
            deadline_s=deadline,
            max_attempts=int(self.cfg.config.get("max_attempts", 2)),
            last_check=LAST_CHECK.get(),
        )
        started = False
        leased = taken = False  # taken: a worker has had the question, whatever became of it
        loop = asyncio.get_running_loop()
        queue_deadline = loop.time() + self.queue_timeout_s
        hard_deadline = loop.time() + deadline
        try:
            async with self.broker.subscribe(job_id) as q:
                # Re-check in case the job changed before we subscribed.
                row = self.broker.db.one("SELECT status FROM inference_jobs WHERE id = ?", (job_id,))
                if row and row["status"] == "leased":
                    leased = taken = True
                while True:
                    if cancel.is_set():
                        raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id,
                                            started_output=started)
                    limit = (hard_deadline if leased else queue_deadline) - loop.time()
                    if limit <= 0:
                        if not leased:
                            raise ProviderError(ErrorCode.UNAVAILABLE,
                                                "no worker claimed the job in time (is a worker running?)" if not taken else "the worker was lost, and no other one took the job in time",
                                                provider_id=self.id, maybe_processed=taken)
                        raise ProviderError(ErrorCode.TIMEOUT, "worker job exceeded its deadline",
                                            provider_id=self.id, started_output=started, maybe_processed=True)
                    try:
                        ev = await wait_for(q.get(), timeout=min(limit, 0.5))
                    except TimeoutError:
                        continue
                    t = ev.get("type")
                    if t == "leased":
                        leased = taken = True
                    elif t == "requeued":
                        leased = False
                        queue_deadline = loop.time() + self.queue_timeout_s
                    elif t == "delta":
                        started = True
                        yield StreamEvent(type="delta", text=ev["text"])
                    elif t == "done":
                        if ev.get("usage"):
                            yield StreamEvent(type="usage", usage=ev["usage"])
                        yield StreamEvent(type="done", finish_reason=ev.get("finish_reason", "stop"))
                        return
                    elif t == "error":
                        code = ErrorCode.CANCELLED if ev.get("status") == "cancelled" else ErrorCode.POLICY if ev.get("refused") else ErrorCode.UNAVAILABLE
                        raise ProviderError(code, f"worker job {ev.get('status')}: {ev.get('error', '')}",
                                            provider_id=self.id, started_output=started or bool(ev.get("started_output")), maybe_processed=taken)
        except BaseException:
            with contextlib.suppress(Exception):
                self.broker.cancel(job_id)
            raise
