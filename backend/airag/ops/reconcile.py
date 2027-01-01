"""After a restore that could not learn what has happened since the backup: an operator says what was used, and that the permissions are right.

Until then offline mode holds (``policy.HOLD``). Nothing here guesses, and no number that is recorded is ever lowered."""

from __future__ import annotations

import math
import sqlite3
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from ..core.audit import audit
from ..providers.costs import account_of, rule_of
from . import policy
from .datadir import DataDirError

if TYPE_CHECKING:
    from ..core.context import AppContext
    from ..providers.base import ProviderConfig


class ReconcileError(DataDirError):
    pass


def _outside(ctx: AppContext) -> dict[str, ProviderConfig]:
    return {c.id: c for c in ctx.providers.list_configs() if c.locality == "cloud"}


def report(ctx: AppContext) -> dict[str, Any]:
    """What is known, in the words of the accounts that it is to be compared with. Changes nothing."""
    lines = []
    for c in _outside(ctx).values():
        used, requests = ctx.providers.costs.spent(c), ctx.providers.usage_today(c.id)["requests"]
        limits = [f"{c.config[k]:g} ({name})" for k, name in policy.LIMITS.items() if isinstance(c.config.get(k), int | float)]
        lines.append(f"provider {c.id}: {'enabled' if c.enabled else 'disabled'}, may receive {', '.join(c.approved_classifications) or 'nothing'}, costs: {rule_of(c)}; recorded today"
                     f" ${used['daily']:.4f} and {requests} request(s), this month ${used['monthly']:.4f}; limits: {', '.join(limits) or 'none'}")
    for s in ctx.research.services():
        lines.append(f"search service {s['id']}: {'enabled' if s['enabled'] else 'disabled'}; recorded today {ctx.research.used_today(s['id'])} question(s) of {s['config']['daily_limit']}")
    if policy.clock_is_behind(ctx.db.conn):
        lines.append(f"some of this is counted on days that are still to come: here it is {policy.today()} (UTC). Is that right? If not, set the clock first. Until those days have passed it counts as used today")
    return {"held": ctx.connections.held(), "lines": lines, "mode_afterwards": max(ctx.connections.configured, ctx.connections.chosen(), key=policy.CONNECTIONS.index)}


def _numbers(given: list[str], known: dict[str, Any], what: str, *, whole: bool = False) -> dict[str, float]:
    out = {}
    for text in given:
        name, _, value = text.partition("=")
        try:
            n = float(value)
        except ValueError:
            n = math.nan
        if not math.isfinite(n) or n < 0 or n > 1e9 or (whole and n != int(n)):
            raise ReconcileError(f"{what} {text!r}: expected NAME={'a whole number' if whole else 'an amount in US dollars'}. Nothing was changed")
        if name not in known:
            raise ReconcileError(f"{what}: {name!r} is not among {', '.join(sorted(known)) or 'the providers outside, because there are none'}. Nothing was changed")
        out[name] = n
    return out


def confirm(ctx: AppContext, *, spent_today: list[str], spent_month: list[str], requests_today: list[str]) -> dict[str, Any]:
    """Write down what was used in the meantime, and let connections follow the chosen mode again. All of it or nothing."""
    providers, services = _outside(ctx), {s["id"] for s in ctx.research.services()}
    day = _numbers(spent_today, providers, "--spent-today")
    month = _numbers(spent_month, providers, "--spent-month")
    asked = _numbers(requests_today, {**providers, **dict.fromkeys(services)}, "--requests-today", whole=True)
    now = time.time()
    first = datetime.fromtimestamp(now, UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
    noted: list[str] = []

    def add(c: sqlite3.Connection, cfg: ProviderConfig, usd: float, at: float, what: str) -> None:
        # Acknowledged, because the person who enters it has looked at the account: it is no reason to stop a provider for free use.
        c.execute("INSERT INTO provider_requests(provider_id, account, model, purpose, free_only, state, cost_kind, cost_usd, detail, holder, started_at, expires_at, ended_at, acknowledged_at)"
                  " VALUES (?,?,'','reconciled',0,'settled','reported',?,'entered by an operator after a restore','cli',?,?,?,?)", (cfg.id, account_of(cfg), usd, at, at, at, now))
        noted.append(f"{cfg.id}: ${usd:.4f} more {what}")

    with ctx.db.tx() as c:
        for name, n in asked.items():
            table, key = ("provider_usage", "provider_id") if name in providers else ("research_usage", "service_id")
            have = ctx.providers.usage_today(name)["requests"] if name in providers else ctx.research.used_today(name)
            if n < have:
                raise ReconcileError(f"--requests-today {name}: {have} are recorded already, and a recorded number is not lowered. Nothing was changed")
            c.execute(f"INSERT INTO {table}({key}, day, requests) VALUES (?,?,?) ON CONFLICT({key}, day) DO UPDATE SET requests = requests + excluded.requests",  # noqa: S608
                      (name, policy.today(), int(n) - have))  # what lies on days that are still to come is among those we have
            noted.append(f"{name}: {int(n)} request(s) today")
        for name in {**day, **month}:
            cfg, have_usd = providers[name], ctx.providers.costs.spent(providers[name])
            more_today = day.get(name, have_usd["daily"]) - have_usd["daily"]
            if more_today < -1e-9:
                raise ReconcileError(f"--spent-today {name}: ${have_usd['daily']:.4f} are recorded already, and a recorded amount is not lowered. Nothing was changed")
            if more_today > 1e-9:
                add(c, cfg, more_today, now, "today")
            if name in month:
                rest = month[name] - have_usd["monthly"] - max(more_today, 0.0)
                if rest < -1e-9:
                    raise ReconcileError(f"--spent-month {name}: ${have_usd['monthly'] + max(more_today, 0.0):.4f} are recorded already, and a recorded amount is not lowered. Nothing was changed")
                if rest > 1e-9:
                    add(c, cfg, rest, first, "this month")
        held = ctx.connections.held()
        c.execute("DELETE FROM settings WHERE key = ?", (policy.HOLD,))
        audit(ctx.db, "cli", "restore.reconciled", "settings", policy.HOLD, why=(held or {}).get("why", []), noted=noted)
    return {"was_held": held is not None, "noted": noted}
