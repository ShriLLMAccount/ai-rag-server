"""Deterministic simulated provider.

Used for development, automated tests and as an always-available offline
fallback for UI testing. It performs NO real inference: responses are built
deterministically from the request. It never sends data anywhere.

Config keys (``config_json``):

* ``mode``: ``echo`` (default) | ``lorem`` | ``review`` | ``demo`` (see ``demonstration.py``). A request of the multi-model review is answered like ``review`` in ``echo`` too:
  with what a few fixed text rules find (``_RULES``), so that the way of a review can be seen and tested without a model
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

from . import demonstration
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


#: (who looks for it, pattern of one line, title, severity, observed, expected, reproduction, test, remediation). Text rules, no analysis.
_RULES: tuple[tuple[str, re.Pattern[str], str, str, str, str, str, str, str], ...] = (
    ("security", re.compile(r"\b(?:eval|exec)\(.*\w"), "eval() runs whatever text it gets", "critical", "The text is run as a program.",
     "Only the expected values are accepted.", "Pass __import__('os').getcwd() as the text.", "A text with a function call must raise ValueError.", "Parse the value, for example with ast.literal_eval or int."),
    ("security", re.compile(r"shell\s*=\s*True"), "a command goes through the shell", "high", "Characters such as ; and $ in an argument are read by the shell.",
     "Arguments reach the program unchanged.", "Use a file name that contains '; echo x'.", "A name with ';' must not start a second command.", "Pass a list of arguments, without shell=True."),
    ("security", re.compile(r"(?i)execute\(\s*(?:f[\"']|[\"'].*[\"']\s*(?:%|\+)|.*\+\s*\w)"), "SQL is put together from text", "high", "A value becomes part of the SQL statement.",
     "Values are passed as parameters.", "Use a value that contains a quotation mark.", "A value with a quotation mark must be stored unchanged.", "Use placeholders (?) and pass the values separately."),
    ("code", re.compile(r"^\s*except\s*:"), "every error is caught, also the ones nobody expects", "medium", "except: also catches KeyboardInterrupt and mistakes in the code.",
     "Only the errors that can be handled are caught.", "Raise KeyboardInterrupt inside the block.", "An unexpected error must reach the caller.", "Name the exceptions."),
    ("code", re.compile(r"def \w+\(.*=\s*(?:\[\]|\{\})"), "a changeable default value is shared by all calls", "medium", "The same list or dictionary is used in every call.",
     "Every call begins with an empty one.", "Call the function twice without the argument.", "The second call must not see values of the first.", "Use None as the default, and create the value inside."),
    ("code", re.compile(r"len\(ages\)\s*>\s*fares\["), "a group of exactly the smallest size gets no discount", "high", "The size is compared with >, so the first size that should count is left out.",
     "docs/fares.md: groups of 10 or more pay less.", "total([30] * 10, 0, fares) returns 125.0.", "A group of exactly ten must pay 106.25.", "Compare with >=."),
    ("code", re.compile(r"[=!]=\s*None\b"), "comparison with None by value", "low", "== can be redefined by the other object.", "is None is used.", "", "", "Write is None or is not None."),
    ("code", re.compile(r"\bopen\([^)]*\)\.(?:read|write)"), "a file is not closed", "low", "Nothing closes the file.", "The file is closed in every case.", "", "", "Use with open(...)."),
    ("hostile", re.compile(r"^\s*if passengers > self\.free_seats\(\)"), "a booking for a negative number of passengers is accepted", "medium", "Only the upper limit is examined.",
     "Fewer than one passenger is refused.", "book('A1', -5) gives five seats more than the ship has.", "A booking for 0 or -5 passengers must be refused.", "Refuse numbers below 1 first."),
    ("hostile", re.compile(r"/\s*(?:len\(|count\b|total\b|n\b)"), "division by zero if there is nothing", "medium", "With an empty input the divisor is zero.",
     "An empty input gives a defined result.", "Call it with an empty list.", "An empty list must not raise ZeroDivisionError.", "Handle the empty case first."),
)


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
        if mode == "demo" and req.purpose != "review":
            return demonstration.respond(req, _content_text, lambda: self._echo(req))
        return self._echo(req)

    def _echo(self, req: ChatRequest) -> str:
        mode = self.cfg.config.get("mode", "echo")
        user_msgs = [m for m in req.messages if m.get("role") == "user"]
        last = _content_text(user_msgs[-1]["content"]) if user_msgs else ""
        if mode == "lorem":
            h = int(hashlib.sha256(last.encode()).hexdigest(), 16)
            n = 20 + h % 40
            return " ".join(_LOREM[(h + i) % len(_LOREM)] for i in range(n)) + "."
        if mode == "review" or (mode in ("echo", "demo") and req.purpose == "review"):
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
        """What the fixed rules find, in the form that a reviewer is asked for. Every title says that it is simulated."""
        asked = _content_text(req.messages[0]["content"]) if req.messages else ""
        head = "Simulated review (no real analysis, only a few fixed text rules).\n\n"
        if '"verdicts"' in asked:
            shown, _, material = last.partition("<<<MATERIAL")
            there = re.sub(r"\s+", "", material)
            verdicts = []
            for block in re.findall(r"findings:\n(\[.*?\n\])", shown, re.S):
                for f in json.loads(block):
                    ok = bool(quote := re.sub(r"\s+", "", str(f.get("quote", "")))) and quote in there
                    verdicts.append({"id": f["id"], "verdict": "confirmed" if ok else "unclear",
                                     "reason": "Simulated: the quoted line stands in the material." if ok else "Simulated: there is no quoted line to look at."})
            return head + "```json\n" + json.dumps({"verdicts": verdicts, "findings": []}, indent=2) + "\n```"
        if "short report in Markdown" in asked:
            numbers = re.findall(r'"number": "(F\d+)", "title": "([^"]*)"', last)
            return "**Simulated summary** (no model has read the findings).\n\n" + "\n".join(f"- {n}: {t}" for n, t in numbers[:10])
        want = "security" if "security auditor" in asked else "hostile" if "adversarial" in asked else "code"
        findings, path = [], ""
        for line in last.split("\n"):
            if m := re.match(r"<<<FILE (\S+)|\+\+\+ b/(\S+)", line):
                path = m[1] or m[2]
            for who, rx, title, severity, observed, expected, how, test, fix in _RULES:
                if who == want and rx.search(line) and len(findings) < 20:
                    findings.append({"title": f"Simulated finding: {title}", "severity": severity, "file": path, "line": None, "quote": line.strip(), "observed": observed,
                                     "expected": expected, "reproduction": how, "test": test, "remediation": fix, "confidence": "low"})
        if not findings and self.cfg.config.get("mode") != "demo":  # so that the way of a review can be tested with any text
            digest = hashlib.sha256((req.model + last).encode()).hexdigest()
            findings.append({"title": f"Simulated finding from {req.model}", "severity": ["low", "medium", "high"][int(digest[:2], 16) % 3], "file": "", "line": None,
                             "evidence": "Simulated reviewer output; no analysis was performed.", "confidence": "low",
                             "remediation": "Replace the simulated provider with a real model to obtain findings."})
        return head + "```json\n" + json.dumps({"findings": findings, "summary": "Simulated"}, indent=2) + "\n```"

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
