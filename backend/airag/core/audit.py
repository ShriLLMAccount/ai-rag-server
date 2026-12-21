"""Append-only audit log for consequential actions."""

from __future__ import annotations

from typing import Any

from ..db import Database, dumps, now


def audit(db: Database, actor: str, action: str, target_type: str = "", target_id: str = "",
          **details: Any) -> None:
    db.execute(
        "INSERT INTO audit_log(ts, actor, action, target_type, target_id, details_json) VALUES (?,?,?,?,?,?)",
        (now(), actor, action, target_type, target_id, dumps(details)),
    )
