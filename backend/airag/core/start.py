"""First steps: what somebody who has just installed the application has already tried. Read from what really exists; nothing is ticked by hand."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .. import sample
from ..db import loads

if TYPE_CHECKING:
    from ..auth.service import User
    from .context import AppContext

DEMO = "simulated"  # the provider that every installation has


def _tried(ctx: AppContext, sql: str, *args: Any) -> bool:
    return bool(ctx.db.scalar(f"SELECT EXISTS({sql})", args))


def state(ctx: AppContext, user: User) -> dict[str, Any]:
    """``by``: "demonstration" if only simulated providers have answered so far. That is worth trying, but it is no experience with a model."""
    me = user.id
    configs = [c for c in ctx.providers.list_configs() if c.enabled]
    unreal = {c.id for c in configs if c.kind == "simulated"} | {DEMO}
    marks = ",".join("?" * len(unreal))
    answers = ("SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE c.owner_id = ? AND m.role = 'assistant' AND m.status = 'complete'"
               " AND m.citations_json != '[]'")
    projects = [dict(r) for r in ctx.db.query("SELECT id, name, settings_json FROM projects WHERE owner_id = ? ORDER BY created_at DESC", (me,))]
    mine = next((p for p in projects if loads(p["settings_json"], {}).get("sample")), None)
    demo = ctx.providers.get_config(DEMO)
    answered = _tried(ctx, answers, me)
    steps: list[dict[str, Any]] = [
        {"id": "provider", "done": any(c.kind != "simulated" for c in configs)},
        {"id": "project", "done": bool(projects)},
        {"id": "documents", "done": _tried(ctx, "SELECT 1 FROM documents d JOIN projects p ON p.id = d.project_id WHERE p.owner_id = ? AND d.status = 'indexed'", me)},
        {"id": "answer", "done": answered, "by": "demonstration" if answered and not _tried(ctx, f"{answers} AND m.provider_id NOT IN ({marks})", me, *unreal) else ""},
        {"id": "coding", "done": _tried(ctx, "SELECT 1 FROM agent_runs WHERE owner_id = ? AND state = 'COMPLETED'", me),
         "started": _tried(ctx, "SELECT 1 FROM agent_runs WHERE owner_id = ?", me)},
        {"id": "review", "done": _tried(ctx, "SELECT 1 FROM workflow_runs WHERE owner_id = ? AND status = 'completed'", me)},
    ]
    if user.is_admin:
        from ..ops import backup  # only here: it reads the directory of the backups

        steps += [{"id": "evaluation", "done": _tried(ctx, "SELECT 1 FROM evaluations WHERE status = 'completed'")},
                  {"id": "backup", "done": bool(backup.list_backups(ctx.settings.backups_dir))}]
    return {
        "fresh": not projects and not _tried(ctx, "SELECT 1 FROM conversations WHERE owner_id = ?", me),
        "steps": steps,
        "sample": {"id": mine["id"], "name": mine["name"]} if mine else None,
        "ask": next(q["ask"] for q in sample.questions()["questions"] if not q.get("unanswerable")),
        "ask_wrong": next(q["ask"] for q in sample.questions()["questions"] if q.get("unanswerable") and q.get("demo")),
        "demonstration": bool(demo and demo.enabled and demo.config.get("mode") == "demo"),
    }


def demonstrate(ctx: AppContext) -> bool:
    """Let the simulated provider play the prepared answers. Returns whether anything changed. It never becomes the choice of anybody: people choose it."""
    ctx.providers.seed_defaults(simulated=True)  # somebody may have deleted it
    cfg = ctx.providers.get_config(DEMO)
    if cfg is None or cfg.kind != "simulated":
        raise ValueError(f"the provider “{DEMO}” of this installation is not the simulated one; the demonstration needs that name")
    if cfg.enabled and cfg.config.get("mode") == "demo":
        return False
    ctx.providers.upsert(replace(cfg, enabled=True, config={**cfg.config, "mode": "demo"}))
    return True
