"""Deterministic simulated provider.

Used for development, automated tests and as an always-available offline
fallback for UI testing. It performs NO real inference: responses are built
deterministically from the request. It never sends data anywhere.

Config keys (``config_json``):

* ``mode``: ``echo`` (default) | ``lorem`` | ``review``
* ``token_delay_ms``: delay between streamed tokens (default 15)
* ``fail``: ``never`` (default) | ``always`` | ``after_tokens``
* ``fail_after_tokens``: token count before failure in ``after_tokens`` mode
* ``fail_code``: error code to raise (default ``unavailable``)
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import AsyncIterator

from .base import (
    Capabilities,
    ChatRequest,
    ErrorCode,
    HealthStatus,
    ModelInfo,
    Provider,
    ProviderError,
    StreamEvent,
)

_LOREM = (
    "Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore "
    "et dolore magna aliqua"
).split()


def _content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "text":
                parts.append(str(p.get("text", "")))
            elif isinstance(p, dict) and p.get("type") == "image_url":
                parts.append("[image]")
        return "\n".join(parts)
    return str(content)


class SimulatedProvider(Provider):
    kind = "simulated"

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.vision = True
        caps.json_mode = True
        caps.model_discovery = True
        caps.max_context = int(self.cfg.config.get("max_context", 32768))
        return caps

    async def list_models(self) -> list[ModelInfo]:
        models = self.configured_models()
        return models or [ModelInfo(id="sim-echo", context_length=32768, source="config")]

    async def health(self) -> HealthStatus:
        if self.cfg.config.get("fail") == "always":
            return HealthStatus(ok=False, detail="simulated outage", latency_ms=0.1)
        return HealthStatus(ok=True, detail="simulated provider (no real inference)", latency_ms=0.1,
                            models=await self.list_models())

    def _build_response(self, req: ChatRequest) -> str:
        mode = self.cfg.config.get("mode", "echo")
        user_msgs = [m for m in req.messages if m.get("role") == "user"]
        last = _content_text(user_msgs[-1]["content"]) if user_msgs else ""
        if mode == "lorem":
            h = int(hashlib.sha256(last.encode()).hexdigest(), 16)
            n = 20 + h % 40
            return " ".join(_LOREM[(h + i) % len(_LOREM)] for i in range(n)) + "."
        if mode == "review":
            return self._review_response(req, last)
        citations = sorted(set(re.findall(r'^<source number="(\d{1,3})"', last, re.MULTILINE)))
        if citations:  # retrieved sources stand in front of the question
            last = last.rpartition("\n\nQuestion: ")[2]
        lines = [
            "**Simulated response** (no real model was called).",
            "",
            f"You asked: {last[:500]}" if last else "You sent an empty message.",
        ]
        if citations:
            refs = " ".join(f"[{c}]" for c in citations[:5])
            lines += ["", f"Relevant retrieved sources: {refs}"]
        lines += [
            "",
            f"- Model: `{req.model}`",
            f"- Messages in context: {len(req.messages)}",
            f"- Data classification: `{req.classification}`",
        ]
        if "```" in last or "def " in last:
            lines += ["", "```python", "def simulated_example():", "    return 42", "```"]
        return "\n".join(lines)

    def _review_response(self, req: ChatRequest, last: str) -> str:
        digest = hashlib.sha256((req.model + last).encode()).hexdigest()
        severity = ["low", "medium", "high"][int(digest[:2], 16) % 3]
        findings = [
            {
                "title": f"Simulated finding from {req.model}",
                "severity": severity,
                "file": "",
                "line": None,
                "evidence": "Simulated reviewer output; no analysis was performed.",
                "remediation": "Replace the simulated provider with a real model to obtain findings.",
            }
        ]
        return "Simulated review (no real analysis).\n\n```json\n" + json.dumps({"findings": findings}, indent=2) + "\n```"

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        cfg = self.cfg.config
        fail = cfg.get("fail", "never")
        code = ErrorCode(cfg.get("fail_code", "unavailable"))
        if fail == "always":
            raise ProviderError(code, "simulated provider failure", provider_id=self.id)
        text = self._build_response(req)
        tokens = re.findall(r"\S+\s*|\s+", text)
        delay = float(cfg.get("token_delay_ms", 15)) / 1000.0
        fail_after = int(cfg.get("fail_after_tokens", 5))
        budget = req.params.max_tokens
        emitted = 0
        for tok in tokens:
            if cancel.is_set():
                raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id, started_output=emitted > 0)
            if fail == "after_tokens" and emitted >= fail_after:
                raise ProviderError(code, "simulated mid-stream failure", provider_id=self.id, started_output=True)
            if emitted >= budget:
                yield StreamEvent(type="done", finish_reason="length")
                return
            if delay:
                await asyncio.sleep(delay)
            emitted += 1
            yield StreamEvent(type="delta", text=tok)
        prompt_chars = sum(len(_content_text(m.get("content", ""))) for m in req.messages)
        yield StreamEvent(
            type="usage",
            usage={"prompt_tokens": prompt_chars // 4, "completion_tokens": emitted, "estimated": True},
        )
        yield StreamEvent(type="done", finish_reason="stop")

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        from ..retrieval.embeddings import hash_embed

        return [hash_embed(t, 64) for t in texts]
