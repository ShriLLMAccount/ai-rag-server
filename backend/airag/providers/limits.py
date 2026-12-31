"""What a provider itself says about its limits. Nothing here is calculated or known in advance: a number that no provider has said is not shown.

* Headers of an answer, as OpenAI, Groq and others send them: ``x-ratelimit-limit-requests``, ``x-ratelimit-remaining-requests``,
  ``x-ratelimit-reset-requests``, and the same with ``-tokens``; or without an ending (OpenRouter). They do not say for which time they hold, only
  when the count begins again, so that is all that is repeated.
* The answer to the question for the limits of a key (OpenRouter, ``GET /key``), only when a person asks.

It is kept in memory: after a restart, or when the time has come at which a count begins again, the answer is *unknown*.
"""

from __future__ import annotations

import re
import time
from collections.abc import Mapping
from typing import Any

from .http_common import clean_retry_after, parse_reset

_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s|d)")
_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}


def _number(value: str | None) -> int | None:
    m = re.fullmatch(r"\s*(\d{1,15})(?:\.\d+)?\s*", value or "")
    return int(m.group(1)) if m else None


def reset_in_s(value: str | None) -> float | None:
    """``2m59.56s``, ``7.66s``, ``6ms``, or a moment in seconds or milliseconds since 1970. Anything else is not understood."""
    if not value:
        return None
    text = value.strip()
    parts = _PART.findall(text)
    if parts and "".join(n + u for n, u in parts) == text:
        return clean_retry_after(sum(float(n) * _SECONDS[u] for n, u in parts))
    return parse_reset(text)


def from_headers(headers: Mapping[str, str], at: float | None = None) -> dict[str, dict[str, Any]]:
    """``{"requests": {"limit", "remaining", "resets_at"}, "tokens": …}``, with what was said and nothing else."""
    out: dict[str, dict[str, Any]] = {}
    at = time.time() if at is None else at
    for kind, end in (("requests", "-requests"), ("tokens", "-tokens"), ("requests", "")):
        limit, left = _number(headers.get(f"x-ratelimit-limit{end}")), _number(headers.get(f"x-ratelimit-remaining{end}"))
        if kind in out or limit is None and left is None:
            continue
        wait = reset_in_s(headers.get(f"x-ratelimit-reset{end}"))
        out[kind] = {"limit": limit, "remaining": left, "resets_at": at + wait if wait is not None else None, "seen_at": at}
    return out


def still_true(limits: dict[str, dict[str, Any]], at: float | None = None) -> dict[str, dict[str, Any]]:
    """Without what is over. A count whose end nobody has named is not repeated after an hour: it says nothing any more."""
    at = time.time() if at is None else at
    return {k: v for k, v in limits.items() if at < (v["resets_at"] if v.get("resets_at") is not None else v["seen_at"] + 3600)}


def key_still_true(key: dict[str, Any] | None, at: float | None = None) -> dict[str, Any] | None:
    """What was said about a key: for an hour, and not longer than the day (UTC) in which the provider counts. Every request changes it."""
    at = time.time() if at is None else at
    return key if key and at < key["seen_at"] + 3600 and int(at // 86400) == int(key["seen_at"] // 86400) else None


def of_key(data: Any) -> dict[str, Any]:
    """OpenRouter's description of a key, only the numbers. All amounts are US dollars. ``limit`` is the limit of this key, not the balance of the account."""
    d = data.get("data") if isinstance(data, dict) else None
    d = d if isinstance(d, dict) else {}
    number = lambda k: float(d[k]) if isinstance(d.get(k), int | float) and not isinstance(d.get(k), bool) else None  # noqa: E731
    out: dict[str, Any] = {k: number(k) for k in ("limit", "limit_remaining", "usage", "usage_daily", "usage_monthly")}
    return {**out, "limit_reset": str(d["limit_reset"])[:20] if d.get("limit_reset") else None, "seen_at": time.time()}
