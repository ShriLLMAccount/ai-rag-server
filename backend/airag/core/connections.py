"""Where this installation may connect to: one switch above all providers and services.

Three places are kept apart. *This computer* and *your own network* (``local`` and ``private_remote``) are yours; everything else is
*outside*. In ``own_network`` ("offline mode") the application opens no connection to the outside for any purpose; in
``this_computer`` not even one to another computer of yours. What people do with a browser or a file that they carry is not affected.

The switch is asked where a request leaves (``providers.openai_compatible``, ``gitops``, ``workers.broker``), not only where a provider
is chosen: a new caller cannot forget it.
"""

from __future__ import annotations

from typing import Any

from ..config import CONNECTIONS
from ..db import Database, dumps, loads, now

KEY = "connections"
HOLD = "recovery_hold"  # after a restore that could not learn what has happened since the backup, see ops/policy.py
LABELS = {"normal": "As approved for each provider", "own_network": "Offline mode: this computer and your own network only",
          "this_computer": "Strict offline mode: this computer only"}
OUTSIDE = "outside"     # a place, like the localities of a provider: git hosts, search services
_BLOCKED = {"normal": frozenset[str](), "own_network": frozenset({"cloud", "worker_pool", OUTSIDE}),
            "this_computer": frozenset({"cloud", "worker_pool", OUTSIDE, "private_remote"})}

#: What the application itself connects to, and what becomes of it in both offline modes. Shown in the interface and checked by a test.
OPERATIONS = [
    {"what": "Answers from a cloud provider", "own_network": False, "this_computer": False},
    {"what": "Embeddings from a cloud provider", "own_network": False, "this_computer": False},
    {"what": "Lists of models, prices, tests and checks of a cloud provider", "own_network": False, "this_computer": False},
    {"what": "Web research with a search service", "own_network": False, "this_computer": False},
    {"what": "Jobs for connected notebook workers", "own_network": False, "this_computer": False},
    {"what": "git clone and push", "own_network": False, "this_computer": False},
    {"what": "Commands in the sandbox with network access, if the owner allowed any", "own_network": False, "this_computer": False},
    {"what": "Model servers on another computer of yours", "own_network": True, "this_computer": False},
    {"what": "Model servers on this computer", "own_network": True, "this_computer": True},
    {"what": "Keyword search, documents, projects, editing, tests in the sandbox, backups", "own_network": True, "this_computer": True},
    {"what": "Job files that you carry to a notebook yourself, and their results", "own_network": True, "this_computer": True},
    {"what": "Telemetry, update checks", "own_network": False, "this_computer": False, "note": "do not exist, in no mode"},
]


class Connections:
    """The strictest of what the configuration demands, what an administrator chose, and what holds after a restore until it is reconciled."""

    def __init__(self, db: Database, configured: str = "normal") -> None:
        self.db = db
        self.configured = configured

    def chosen(self) -> str:
        v = loads(self.db.scalar("SELECT value_json FROM settings WHERE key = ?", (KEY,)), None)
        if v is None:
            return "normal"
        return v if v in CONNECTIONS else "this_computer"  # a value that nobody understands must not open anything

    def held(self) -> dict[str, Any] | None:
        """Why nothing leaves the own network after a restore, until ``airag reconcile``. No choice of a mode ends it."""
        v = self.db.scalar("SELECT value_json FROM settings WHERE key = ?", (HOLD,))
        if v is None:
            return None
        d = loads(v, None)
        return {"at": d.get("at"), "why": [str(x) for x in d["why"]]} if isinstance(d, dict) and isinstance(d.get("why"), list) else {"at": None, "why": ["the reason cannot be read"]}

    def mode(self) -> str:
        return max(self.configured, self.chosen(), "own_network" if self.held() else "normal", key=CONNECTIONS.index)

    def choose(self, mode: str) -> None:
        if mode not in CONNECTIONS:
            raise ValueError(f"must be one of {', '.join(CONNECTIONS)}")
        self.db.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET"
                        " value_json = excluded.value_json, updated_at = excluded.updated_at", (KEY, dumps(mode), now()))

    def blocks(self, place: str) -> str:
        """Why nothing may be sent to ``place`` (a locality, or ``OUTSIDE``) at present, '' if it may."""
        mode = self.mode()
        if place not in _BLOCKED[mode]:
            return ""
        return "offline mode is on: AIRAG connects to " + ("nothing but this computer" if mode == "this_computer" else "nothing outside your own network") + (
            ". It holds since data was restored, until an administrator says what was used in the meantime: airag reconcile" if self.held() else "")

    def to_dict(self) -> dict[str, Any]:
        mode, held = self.mode(), self.held()
        least = max(self.configured, "own_network" if held else "normal", key=CONNECTIONS.index)
        return {"mode": mode, "label": LABELS[mode], "chosen": self.chosen(), "configured": self.configured, "offline": mode != "normal", "held": held,
                "modes": [{"value": m, "label": LABELS[m], "possible": CONNECTIONS.index(m) >= CONNECTIONS.index(least)} for m in CONNECTIONS],
                "operations": OPERATIONS}
