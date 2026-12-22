"""``batch_export`` provider: "inference" that produces a job file for a notebook you run by hand.

It sits in the normal provider list so every existing rule applies unchanged: the data classification must be approved for
it (the locality is forced to ``worker_pool``: hardware you do not control), retrieval context and history are built by
the chat pipeline, there is no implicit fallback. Its answer is a short message telling the operator which job file to
download; importing the result later replaces that message's text in place (see ``workers/batch.py``).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from ..db import Database
from ..workers import batch
from .base import (
    Capabilities,
    ChatRequest,
    ErrorCode,
    HealthStatus,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
)


class BatchExportProvider(Provider):
    kind = "batch_export"
    deferred = True

    def __init__(self, cfg: ProviderConfig, db: Database) -> None:
        super().__init__(cfg)
        self.db = db

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.streaming = False          # the "answer" is the job notice; the real answer arrives by import
        caps.cancellation = True
        caps.sources["streaming"] = "adapter"
        return caps

    async def health(self) -> HealthStatus:
        return HealthStatus(ok=True, detail="exports job files; no network request is made")

    def context_length_for(self, model: str) -> int | None:
        configured = self.cfg.model_settings(model).get("context_length")
        return configured if isinstance(configured, int) and configured > 0 else None

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        owner = self.db.one("SELECT c.owner_id, c.id AS cid FROM messages m JOIN conversations c ON c.id = m.conversation_id"
                            " WHERE m.id = ?", (req.request_id,))
        if owner is None:
            raise ProviderError(ErrorCode.INTERNAL, "no message to attach the batch job to", provider_id=self.id)
        try:
            job = batch.create_job(
                self.db, owner_id=owner["owner_id"], conversation_id=owner["cid"], message_id=req.request_id,
                provider_id=self.id, model=req.model, messages=req.messages, params=req.params.to_dict(),
                classification=req.classification, ttl_hours=float(self.cfg.config.get("export_ttl_hours", 24)))
        except batch.BatchError as exc:
            raise ProviderError(ErrorCode.POLICY, exc.message, provider_id=self.id, retryable=False) from exc
        yield StreamEvent(type="delta", text=(
            f"Batch job {job['job_id']} was prepared for model '{req.model}' and expires in "
            f"{(job['expires_at'] - job['created_at']) / 3600:.0f} h. Download the job file, run it in a notebook you start "
            "yourself (airag_batch.py), then import the result file; this message will then be replaced by the answer."))
        yield StreamEvent(type="done", finish_reason="stop")
