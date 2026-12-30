"""Everything that works, waits, stopped or ended, from every part of the application, in one form for one page.

Nothing is stored here and nothing is decided here. Each part keeps its own state and its own rules; an entry only names the address that the
page of that part would use as well (``actions``). An approval is never offered in this list, because what is approved has to be seen first:
``link`` leads to it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..agent.states import STOPPED, WAITING, State
from ..db import loads, now
from ..retrieval.service import STOPPED as INDEX_STOPPED
from ..workers import batch

if TYPE_CHECKING:
    from .context import AppContext

KINDS = {
    "answer": "Answer in a conversation", "agent": "Run of the coding agent", "review": "Review by several models", "index": "Index of a project",
    "command": "Command in the sandbox", "patch": "Proposed change", "notebook": "Request for a notebook", "backup": "Backup", "evaluation": "Evaluation",
}
GROUPS = ("waiting", "active", "stopped", "finished")
_REVIEW = {"pending": "active", "running": "active", "paused": "stopped", "budget_exhausted": "stopped"}
_COMMAND = {"pending_approval": "waiting", "queued": "active", "running": "active"}
_BAD = {"failed", "error", "timeout", "oom", "interrupted", "FAILED", "stale"}


def _action(label: str, url: str, *, method: str = "POST", body: Any = None, ask: str = "", danger: bool = False) -> dict[str, Any]:
    return {"label": label, "url": url, "method": method, "body": body, "ask": ask, "danger": danger}


def _entry(kind: str, id_: str, title: str, group: str, state: str, link: str, **more: Any) -> dict[str, Any]:
    base = {"project_id": None, "detail": "", "progress": None, "started_at": None, "finished_at": None, "updated_at": None, "kept": "", "actions": [], "open": None,
            "bad": state in _BAD}
    return {"kind": kind, "id": id_, "title": title or KINDS[kind], "group": group, "state": state, "link": link, **base, **more}


def _answers(ctx: AppContext, uid: str, limit: int) -> list[dict[str, Any]]:
    out, live = [], {g.message_id for g in ctx.generations.active() if g.owner_id == uid}
    rows = ctx.db.query(
        "SELECT m.id, m.status, m.error, m.created_at, m.updated_at, m.provider_id, c.id AS cid, c.title, c.project_id FROM messages m JOIN conversations c"
        " ON c.id=m.conversation_id WHERE c.owner_id=? AND m.role='assistant' AND m.status IN ('streaming','error','interrupted') ORDER BY m.status='streaming' DESC, m.created_at DESC LIMIT ?", (uid, limit))
    for r in rows:
        working = r["id"] in live
        out.append(_entry("answer", r["id"], r["title"], "active" if working else "finished", r["status"], f"#/chat/{r['cid']}", project_id=r["project_id"],
                          detail=r["error"] or (r["provider_id"] or "" if working else ""), started_at=r["created_at"], updated_at=r["updated_at"],
                          finished_at=None if working else r["updated_at"], kept="What had arrived is kept in the conversation. Nothing is asked again by itself.",
                          actions=[_action("Stop", f"/api/messages/{r['id']}/cancel")] if working else []))
    return out


def _agent(ctx: AppContext, uid: str, limit: int) -> list[dict[str, Any]]:
    out = []
    for r in ctx.db.query("SELECT r.*, (SELECT COUNT(*) FROM agent_items i WHERE i.run_id=r.id) AS n, (SELECT COUNT(*) FROM agent_items i WHERE i.run_id=r.id AND"
                          " i.status IN ('verified','unverified','skipped')) AS done FROM agent_runs r WHERE r.owner_id=?"
                          " ORDER BY r.state IN ('COMPLETED','FAILED','CANCELLED'), r.updated_at DESC LIMIT ?", (uid, limit)):
        d, url = ctx.agent.describe(dict(r)), f"/api/agent/runs/{r['id']}"
        state = State(d["state"])
        actions = []
        if d["group"] in ("active", "waiting"):
            actions.append(_action("Pause", f"{url}/pause", body={"immediately": False}))
        if state is State.PAUSED:
            actions.append(_action("Continue", f"{url}/resume", body={"action": "continue"}))
        if d["group"] != "finished":
            actions.append(_action("Cancel", f"{url}/cancel", ask="Stop this run for good? Your project is not changed. The history is kept.", danger=True))
        # What is blocked goes on only when the owner says how, so it waits just like an approval.
        group = "waiting" if state is State.BLOCKED or state in WAITING else "stopped" if state in STOPPED else d["group"]
        out.append(_entry("agent", d["id"], d["title"], group, d["state"], f"#/agent/run/{d['id']}", project_id=d["project_id"], bad=state is State.FAILED,
                          detail=d["reason"] if d["group"] in ("stopped", "finished") else d["next"], started_at=d["created_at"], updated_at=d["updated_at"], finished_at=d["finished_at"],
                          progress={"done": r["done"], "total": r["n"], "unit": "steps"} if r["n"] else None, work_s=d["usage"]["active_s"],
                          kept="Every step is stored. An approval holds only for exactly what was shown.", actions=actions))
    return out


def _reviews(ctx: AppContext, uid: str, limit: int) -> list[dict[str, Any]]:
    out = []
    for r in ctx.db.query("SELECT r.*, (SELECT COUNT(*) FROM workflow_steps s WHERE s.run_id=r.id) AS n, (SELECT COUNT(*) FROM workflow_steps s WHERE s.run_id=r.id AND"
                          " s.status NOT IN ('pending','running')) AS done FROM workflow_runs r WHERE r.owner_id=?"
                          " ORDER BY r.status IN ('pending','running','paused','budget_exhausted') DESC, r.updated_at DESC LIMIT ?", (uid, limit)):
        group = _REVIEW.get(r["status"], "finished")
        ask = "Stop this review? What has been found so far is kept."
        out.append(_entry("review", r["id"], r["title"], group, r["status"], f"#/reviews/runs/{r['id']}", project_id=r["project_id"], detail=r["error"] or "",
                          started_at=r["created_at"], updated_at=r["updated_at"], finished_at=r["finished_at"], work_s=loads(r["usage_json"], {}).get("runtime_s"),
                          progress={"done": r["done"], "total": r["n"], "unit": "answers"} if r["n"] else None, kept="Every answer that arrived is stored and is not asked for again.",
                          actions=[_action("Cancel", f"/api/workflow-runs/{r['id']}/cancel", ask=ask, danger=True)] if group != "finished" else []))
    return out


def _indexes(ctx: AppContext, uid: str) -> list[dict[str, Any]]:
    out = []
    for r in ctx.db.query("SELECT i.*, p.name FROM index_state i JOIN projects p ON p.id=i.project_id WHERE p.owner_id=?", (uid,)):
        p, working = loads(r["progress_json"], {}), r["status"] == "indexing"
        if not working and not r["error"] and not p:
            continue  # never indexed
        url, stopped, t = f"/api/projects/{r['project_id']}/index", not working and (r["error"] == INDEX_STOPPED or r["status"] == "interrupted"), now()
        state = "indexing" if working else "stopped" if stopped else "failed" if r["status"] == "error" else "completed"
        out.append(_entry("index", r["project_id"], r["name"], "active" if working else "stopped" if stopped else "finished", state, "#/documents", project_id=r["project_id"],
                          detail=str(p.get("current") or "") if working else r["error"] or f"{p.get('indexed', 0)} read, {p.get('unchanged', 0)} unchanged, {p.get('errors', 0)} with errors",
                          started_at=t - p.get("seconds", 0) if working else (r["last_indexed_at"] or 0) - p.get("seconds", 0) if r["last_indexed_at"] else None,
                          updated_at=t if working else r["last_indexed_at"], finished_at=None if working else r["last_indexed_at"],
                          progress={"done": p.get("seen", 0), "total": p["total"], "unit": "files"} if working and p.get("total") else None,
                          kept="Finished files stay in the index. The next update goes on with the rest.",
                          actions=[_action("Stop", f"{url}/stop")] if working else [_action("Go on" if stopped else "Try again", url)] if stopped or state == "failed" else []))
    return out


def _commands(ctx: AppContext, uid: str, limit: int) -> list[dict[str, Any]]:
    out = []
    # Commands and changes of the agent belong to its run and are decided there.
    for r in ctx.db.query("SELECT x.* FROM executions x JOIN projects p ON p.id=x.project_id WHERE p.owner_id=? AND x.origin NOT IN ('agent','evaluation')"
                          " ORDER BY x.status IN ('pending_approval','queued','running') DESC, x.created_at DESC LIMIT ?", (uid, limit)):
        group = _COMMAND.get(r["status"], "finished")
        url = f"/api/projects/{r['project_id']}/executions/{r['id']}"
        out.append(_entry("command", r["id"], str(loads(r["command_json"], {}).get("display", ""))[:200], group, r["status"], "#/code", project_id=r["project_id"],
                          open={"project": r["project_id"], "tab": "run"}, detail=r["error"] or (f"exit code {r['exit_code']}" if r["exit_code"] is not None else ""),
                          started_at=r["started_at"] or r["created_at"], updated_at=r["finished_at"] or r["started_at"] or r["created_at"], finished_at=r["finished_at"],
                          kept="A command is never run again by itself, also not after a restart.",
                          actions=[_action("Stop", f"{url}/cancel", danger=True)] if r["status"] in ("queued", "running") else []))
    return out


def _patches(ctx: AppContext, uid: str) -> list[dict[str, Any]]:
    rows = ctx.db.query("SELECT t.id, t.title, t.project_id, t.created_at FROM patches t JOIN projects p ON p.id=t.project_id WHERE p.owner_id=? AND t.status='proposed'"
                        " AND p.kind='user' ORDER BY t.created_at DESC LIMIT 100", (uid,))  # those of a run that still works belong to its own copy of the project
    return [_entry("patch", r["id"], r["title"], "waiting", "proposed", "#/code", project_id=r["project_id"], open={"project": r["project_id"], "tab": "patches"},
                   started_at=r["created_at"], updated_at=r["created_at"], kept="Nothing is written before you approve it.") for r in rows]


def _notebooks(ctx: AppContext, uid: str, limit: int) -> list[dict[str, Any]]:
    out = []
    for r in ctx.db.query("SELECT b.*, c.title, c.project_id FROM batch_jobs b JOIN conversations c ON c.id=b.conversation_id WHERE b.owner_id=? ORDER BY b.status='exported' DESC, b.created_at DESC LIMIT ?", (uid, limit)):
        v = batch.public_view(r)
        waits = v["status"] == "exported"
        out.append(_entry("notebook", v["id"], r["title"], "waiting" if waits else "finished", v["status"], f"#/chat/{v['conversation_id']}", project_id=r["project_id"], detail=v["model"],
                          started_at=v["created_at"], updated_at=v["imported_at"] or v["created_at"], finished_at=v["imported_at"], bad=v["status"] == "expired",
                          kept="The answer comes with the file that you bring back from the notebook.",
                          actions=[_action("Cancel", f"/api/batch/jobs/{v['id']}/cancel", ask="Cancel this request? A result for it is then no longer accepted.", danger=True)] if waits else []))
    return out


def _evaluations(ctx: AppContext, uid: str, limit: int) -> list[dict[str, Any]]:
    out, groups = [], {"queued": "active", "running": "active", "waiting": "waiting", "paused": "stopped"}
    for r in ctx.evaluations.list(uid, limit=limit, open_first=True):
        url, group = f"/api/evaluations/{r['id']}", groups.get(r["status"], "finished")
        actions = [_action("Go on", f"{url}/resume", body={"repeat_uncertain": False})] if group == "stopped" else []
        if group in ("active", "stopped"):
            actions.append(_action("Cancel", f"{url}/cancel", ask="Stop this evaluation? The answers that arrived are kept.", danger=True))
        out.append(_entry("evaluation", r["id"], r["title"], group, r["status"], f"#/evaluation/{r['id']}", detail=r["reason"], started_at=r["started_at"] or r["created_at"],
                          updated_at=r["finished_at"] or r["started_at"] or r["created_at"], finished_at=r["finished_at"], actions=actions,
                          progress={**r["progress"], "unit": "situations" if r["kind"] == "app" else "answers"}, kept="Every answer that arrived is stored and is not asked for again."))
    return out


def _operations(ctx: AppContext) -> list[dict[str, Any]]:
    running, last = ctx.operations.present()
    out = []
    for x, working in ((running, True), (last, False)):
        if x:
            title = "Backup" if x["what"] == "backup" else f"Check of the backup {x.get('name', '')}"
            out.append(_entry("backup", f"{x['what']}-{int(x['since'])}", title, "active" if working else "finished", "running" if working else "completed" if x["ok"] else "failed",
                              "#/admin/status", detail=str(x.get("error") or ("" if working else x.get("name", ""))), started_at=x["since"], updated_at=x.get("until") or x["since"], finished_at=x.get("until")))
    return out


def entries(ctx: AppContext, user: Any, *, project_id: str | None = None, kind: str | None = None, limit: int = 40) -> list[dict[str, Any]]:
    """Of each kind what works or waits, and then the newest, ``limit`` together."""
    uid = user.id
    parts = {
        "answer": lambda: _answers(ctx, uid, limit), "agent": lambda: _agent(ctx, uid, limit), "review": lambda: _reviews(ctx, uid, limit), "index": lambda: _indexes(ctx, uid),
        "command": lambda: _commands(ctx, uid, limit), "patch": lambda: _patches(ctx, uid), "notebook": lambda: _notebooks(ctx, uid, limit),
        "backup": lambda: _operations(ctx) if user.is_admin else [], "evaluation": lambda: _evaluations(ctx, uid, limit) if user.is_admin else [],
    }
    found = [e for k, read in parts.items() if kind in (None, k) for e in read() if project_id is None or e["project_id"] == project_id]
    names = {r["id"]: r["name"] for r in ctx.db.query("SELECT id, name FROM projects WHERE owner_id=?", (uid,))}
    t = now()
    for e in found:
        e["project"] = names.get(e["project_id"], "")
        e["elapsed_s"] = max(0.0, (e["finished_at"] or t) - e["started_at"]) if e["started_at"] else None
    return sorted(found, key=lambda e: (GROUPS.index(e["group"]), -(e["updated_at"] or 0)))


def waiting(ctx: AppContext, uid: str) -> dict[str, int]:
    """For the navigation: what does not go on without this person. Cheap, because every open page asks for it now and then."""
    count = lambda sql, *args: int(ctx.db.scalar(sql, (uid, *args)) or 0)  # noqa: E731
    agent = ctx.agent.waiting(uid)
    return {"agent": agent, "all": agent
            + count("SELECT COUNT(*) FROM executions x JOIN projects p ON p.id=x.project_id WHERE p.owner_id=? AND x.status='pending_approval' AND x.origin NOT IN ('agent','evaluation')")
            + count("SELECT COUNT(*) FROM patches t JOIN projects p ON p.id=t.project_id WHERE p.owner_id=? AND t.status='proposed' AND p.kind='user'")
            + count("SELECT COUNT(*) FROM evaluations WHERE owner_id=? AND status='waiting'")
            + count("SELECT COUNT(*) FROM batch_jobs WHERE owner_id=? AND status='exported' AND expires_at>?", now())}
