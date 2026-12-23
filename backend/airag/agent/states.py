"""The states of an agent run and the only function that changes one.

A change is a compare-and-swap on ``(state, rev)``: whoever comes second (a second click, another browser tab, the late
answer of a model whose run was cancelled) changes nothing and is told so. Every change leaves an event.
"""

from __future__ import annotations

import enum
import sqlite3
from typing import Any

from ..core.redaction import redact
from ..db import Database, dumps, now


class State(enum.StrEnum):
    CREATED = "CREATED"
    ANALYZING = "ANALYZING"
    PLANNING = "PLANNING"
    AWAITING_PLAN_APPROVAL = "AWAITING_PLAN_APPROVAL"
    READY = "READY"
    GENERATING = "GENERATING"
    AWAITING_PATCH_APPROVAL = "AWAITING_PATCH_APPROVAL"
    AWAITING_EXECUTION_APPROVAL = "AWAITING_EXECUTION_APPROVAL"
    TESTING = "TESTING"
    ANALYZING_FAILURE = "ANALYZING_FAILURE"
    REPAIRING = "REPAIRING"
    REVIEWING = "REVIEWING"
    AWAITING_FINAL_APPROVAL = "AWAITING_FINAL_APPROVAL"
    COMPLETED = "COMPLETED"
    PAUSED = "PAUSED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


S = State

# The application works without a person in these states.
ACTIVE = frozenset(
    {
        S.CREATED,
        S.ANALYZING,
        S.PLANNING,
        S.READY,
        S.GENERATING,
        S.TESTING,
        S.ANALYZING_FAILURE,
        S.REPAIRING,
        S.REVIEWING,
    }
)
# A person decides.
WAITING = frozenset(
    {S.AWAITING_PLAN_APPROVAL, S.AWAITING_PATCH_APPROVAL, S.AWAITING_EXECUTION_APPROVAL, S.AWAITING_FINAL_APPROVAL}
)
STOPPED = frozenset({S.PAUSED, S.BLOCKED})
TERMINAL = frozenset({S.COMPLETED, S.FAILED, S.CANCELLED})

_ALWAYS = frozenset({S.PAUSED, S.BLOCKED, S.FAILED, S.CANCELLED})
TRANSITIONS: dict[State, frozenset[State]] = {
    S.CREATED: _ALWAYS | {S.ANALYZING},
    S.ANALYZING: _ALWAYS | {S.PLANNING},
    S.PLANNING: _ALWAYS | {S.AWAITING_PLAN_APPROVAL},
    S.AWAITING_PLAN_APPROVAL: _ALWAYS | {S.PLANNING, S.READY, S.TESTING},
    S.READY: _ALWAYS
    | {S.GENERATING, S.REVIEWING, S.AWAITING_EXECUTION_APPROVAL, S.AWAITING_FINAL_APPROVAL, S.ANALYZING_FAILURE},
    S.GENERATING: _ALWAYS | {S.AWAITING_PATCH_APPROVAL, S.READY},
    S.AWAITING_PATCH_APPROVAL: _ALWAYS
    | {S.AWAITING_EXECUTION_APPROVAL, S.TESTING, S.READY, S.GENERATING, S.REPAIRING},
    S.AWAITING_EXECUTION_APPROVAL: _ALWAYS | {S.TESTING, S.READY},
    S.TESTING: _ALWAYS | {S.READY, S.ANALYZING_FAILURE, S.AWAITING_EXECUTION_APPROVAL},
    S.ANALYZING_FAILURE: _ALWAYS | {S.REPAIRING, S.READY},
    S.REPAIRING: _ALWAYS | {S.AWAITING_PATCH_APPROVAL, S.READY},
    S.REVIEWING: _ALWAYS | {S.AWAITING_FINAL_APPROVAL},
    S.AWAITING_FINAL_APPROVAL: _ALWAYS | {S.COMPLETED, S.READY, S.AWAITING_EXECUTION_APPROVAL},
    # Where a stopped run may continue is stored with it (``return_state``) and checked in ``transition``.
    S.PAUSED: (ACTIVE | WAITING) | {S.BLOCKED, S.CANCELLED, S.FAILED},
    S.BLOCKED: (ACTIVE | WAITING) | {S.PAUSED, S.CANCELLED, S.FAILED},
    S.COMPLETED: frozenset(),
    S.FAILED: frozenset(),
    S.CANCELLED: frozenset(),
}


class StateConflict(Exception):
    """The run is no longer in the state that the caller saw."""

    def __init__(self, message: str, state: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.state = state
        self.status = 409


def event(
    c: sqlite3.Connection | Database,
    run_id: str,
    type_: str,
    message: str = "",
    *,
    actor: str = "app",
    from_state: str | None = None,
    to_state: str | None = None,
    **data: Any,
) -> None:
    """One line of a run's history. Never pass file contents, prompts or answers: events are shown and exported."""
    c.execute(
        "INSERT INTO agent_events(run_id, at, type, from_state, to_state, actor, message, data_json)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (run_id, now(), type_, from_state, to_state, actor, redact(message[:2000])[0][:1000], dumps(data)),
    )


def transition(
    db: Database,
    run: dict[str, Any],
    to: State,
    *,
    actor: str = "app",
    reason: str = "",
    code: str = "",
    item_id: str | None = "",
    **data: Any,
) -> dict[str, Any]:
    """Move ``run`` (a row as the caller read it) to ``to``. Updates and returns ``run``; raises ``StateConflict``.

    ``item_id``: "" keeps the current item. ``data`` goes into the event. May be called inside ``db.tx()``.
    """
    src = State(run["state"])
    if to not in TRANSITIONS[src]:
        raise StateConflict(f"a run in state {src} cannot change to {to}", src)
    back = run.get("return_state")
    if to in STOPPED:
        back = run.get("return_state") if src in STOPPED else str(src)
    elif src in STOPPED:
        back = None
    t = now()
    with db.tx() as c:
        cur = c.execute(
            "UPDATE agent_runs SET state=?, rev=rev+1, return_state=?, reason_code=?, reason=?, updated_at=?,"
            " pause_requested=CASE WHEN ? THEN 0 ELSE pause_requested END,"
            " item_id=CASE WHEN ? THEN item_id ELSE ? END,"
            " started_at=COALESCE(started_at, ?), finished_at=CASE WHEN ? THEN ? ELSE finished_at END"
            " WHERE id=? AND state=? AND rev=?",
            (
                str(to),
                back,
                code,
                redact(reason[:4000])[0][:2000],
                t,
                to in STOPPED or to in TERMINAL or to in WAITING,  # it does not work any more, which was the wish
                item_id == "",
                item_id or None,
                t,
                to in TERMINAL,
                t,
                run["id"],
                str(src),
                run["rev"],
            ),
        )
        if cur.rowcount != 1:
            state = c.execute("SELECT state FROM agent_runs WHERE id=?", (run["id"],)).fetchone()
            raise StateConflict("the run changed in the meantime; reload it", state[0] if state else "")
        event(
            c,
            run["id"],
            "state",
            reason,
            actor=actor,
            from_state=str(src),
            to_state=str(to),
            **({"code": code} if code else {}),
            **data,
        )
        run.update(dict(c.execute("SELECT * FROM agent_runs WHERE id=?", (run["id"],)).fetchone()))
    return run
