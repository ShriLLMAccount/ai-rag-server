"""Limits of a run and what it has used. Both are stored with the run, so a restart does not reset them.

Requests are counted before they are sent. Tokens are the provider's numbers where it reports any (``measured``) and otherwise
the application's estimate, and the two are kept apart. Time is only counted while the application or a model works, not while
a person is being waited for.
"""

from __future__ import annotations

from typing import Any

from ..config import AgentSettings
from ..db import Database, dumps, loads, now
from ..providers.base import clean_usage

# name: (lowest, highest, explanation)
LIMITS: dict[str, tuple[int, int, str]] = {
    "max_requests": (1, 1000, "requests to a model, including failed and repeated ones"),
    "max_input_tokens": (1000, 50_000_000, "input tokens in total"),
    "max_output_tokens": (500, 5_000_000, "output tokens in total; looked at before each request, so the last one can go beyond it"),
    "max_minutes": (1, 10_000, "minutes of work (not of waiting for you)"),
    "request_timeout_s": (10, 14_400, "seconds for one request"),
    "max_repairs": (0, 20, "attempts to correct a step whose tests fail"),
    "max_files": (1, 200, "files that may be changed"),
    "max_changed_lines": (10, 50_000, "added and removed lines"),
    "max_tool_calls": (0, 2000, "files read, searches and similar requests of the model"),
    "context_tokens": (0, 2_000_000, "size of one request; 0 = what the model offers"),
    "answer_tokens": (256, 32_768, "size of one answer; Gemini models that think get up to 8192 tokens more for that"),
    "test_timeout_s": (5, 1800, "seconds for one test run"),
    "test_memory_mb": (128, 6144, "memory of one test run"),
}


class BudgetError(ValueError):
    pass


def defaults(s: AgentSettings) -> dict[str, int]:
    return {k: int(getattr(s, k)) for k in LIMITS}


def validate(values: dict[str, Any] | None, base: dict[str, int]) -> dict[str, int]:
    out = dict(base)
    for k, v in (values or {}).items():
        if k not in LIMITS:
            raise BudgetError(f"unknown limit {k!r}")
        if v is None:
            continue
        low, high, _ = LIMITS[k]
        if isinstance(v, bool) or not isinstance(v, int | float) or v != v or not low <= v <= high:
            raise BudgetError(f"{k} must be a number from {low} to {high}")
        out[k] = int(v)
    return out


EMPTY = {
    "requests": 0,
    "input_tokens": 0,
    "output_tokens": 0,
    "measured_input_tokens": 0,
    "measured_output_tokens": 0,
    "unmeasured_requests": 0,
    "tool_calls": 0,
    "executions": 0,
    "active_s": 0.0,
}


class Meter:
    def __init__(self, db: Database) -> None:
        self.db = db

    def usage(self, run_id: str) -> dict[str, Any]:
        return {**EMPTY, **loads(self.db.scalar("SELECT usage_json FROM agent_runs WHERE id=?", (run_id,)), {})}

    def add(self, run_id: str, **delta: float) -> dict[str, Any]:
        with self.db.tx() as c:
            u = {
                **EMPTY,
                **loads(c.execute("SELECT usage_json FROM agent_runs WHERE id=?", (run_id,)).fetchone()[0], {}),
            }
            for k, v in delta.items():
                u[k] = round(u.get(k, 0) + v, 3) if isinstance(v, float) else u.get(k, 0) + v
            c.execute("UPDATE agent_runs SET usage_json=?, updated_at=? WHERE id=?", (dumps(u), now(), run_id))
        return u

    def exhausted(self, limits: dict[str, int], used: dict[str, Any]) -> str:
        """Which limit is reached, as a sentence; empty if none."""
        for limit, key in (
            ("max_requests", "requests"),
            ("max_input_tokens", "input_tokens"),
            ("max_output_tokens", "output_tokens"),
        ):
            if used[key] >= limits[limit]:
                return f"the limit of {limits[limit]} {LIMITS[limit][2]} is reached"
        if used["active_s"] >= limits["max_minutes"] * 60:
            return f"the limit of {limits['max_minutes']} {LIMITS['max_minutes'][2]} is reached"
        return ""

    def reserve(self, run_id: str, limits: dict[str, int], est_input: int, running_s: float = 0.0) -> str:
        """Count one request before it is sent. Returns why it must not be sent, or an empty text. ``running_s``: working time
        that is not booked yet."""
        with self.db.tx() as c:
            u = {
                **EMPTY,
                **loads(c.execute("SELECT usage_json FROM agent_runs WHERE id=?", (run_id,)).fetchone()[0], {}),
            }
            if why := self.exhausted(limits, {**u, "active_s": u["active_s"] + running_s}):
                return why
            if u["input_tokens"] + est_input > limits["max_input_tokens"]:
                return (
                    f"the next request would exceed the limit of {limits['max_input_tokens']} input tokens in total"
                )
            u["requests"] += 1
            c.execute("UPDATE agent_runs SET usage_json=?, updated_at=? WHERE id=?", (dumps(u), now(), run_id))
        return ""

    def settle(self, run_id: str, reported: Any, est_input: int, est_output: int) -> tuple[int | None, int | None]:
        """Book the tokens of an answered request: reported numbers if there are any, otherwise the estimate."""
        use = clean_usage(reported)
        p, a = use.get("prompt_tokens") or None, use.get("completion_tokens") or None
        self.add(
            run_id,
            input_tokens=p or est_input,
            output_tokens=a or est_output,
            measured_input_tokens=p or 0,
            measured_output_tokens=a or 0,
            unmeasured_requests=int(p is None),
        )
        return p, a
