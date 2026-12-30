"""A long specification, carried out milestone by milestone in several runs of the agent, over days.

One run of the agent carries out one task. A document of forty pages is not one task: it is divided here into milestones, by its own headings
and without a model. Each milestone becomes the task of a run when the owner starts it. The page of the specification then adds up what the
runs have *shown*. Three things are kept apart everywhere:

* what tests or the owner have shown for a requirement (the evidence of the run that was applied),
* what the owner decided about a milestone (done, left out),
* what is merely changed. A model that says it is finished counts as nothing.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from ..core.audit import audit
from ..core.redaction import is_secret_path
from ..db import Database, loads, new_id, now
from ..providers.costs import CostLedger
from ..retrieval.chunking import estimate_tokens
from . import evidence, report, strategy
from . import spec as specs
from .requirements import TESTABLE, asks, extract
from .states import ACTIVE, STOPPED, WAITING, State

MAX_PARTS = 60
DECISIONS = ("open", "done", "skipped")
# In the task of a run the milestone comes first and the rest of the document below this line. The points of the rest are not points of the run.
GENERAL = "# The rest of the specification, which holds for every milestone"

_MILESTONE = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?\s+)?(?:milestone|phase|stage|sprint|iteration|step|part|work ?package|meilenstein|etappe|schritt|teil|arbeitspaket)"
    r"\s*[-–#:]?\s*(?:\d+(?:\.\d+)*|[ivx]+|[a-z])\b", re.I)


class RoadmapError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


@dataclass
class Division:
    parts: list[dict[str, Any]] = field(default_factory=list)  # title, line, end, text
    general: str = ""
    how: str = "none"  # names | sections | chosen | none
    sections: list[dict[str, Any]] = field(default_factory=list)


def divide(text: str, starts: list[int] | None = None) -> Division:
    """``starts``: the lines of the headings that begin a milestone, as the owner chose them. Without it: headings like "Milestone 2" or
    "Phase 3", and if there are none, the sections of one level that ask for something."""
    sections = specs.parse(text).sections
    lines = text.splitlines(keepends=True)
    titled = [s for s in sections if s.title]
    how = "chosen"
    if starts is None:
        named = [s for s in titled if _MILESTONE.match(s.title)]
        level = min((s.level for s in named), default=0)
        chosen = [s for s in named if s.level == level]
        how = "names"
        if len(chosen) < 2:
            how, chosen = "sections", _asking(titled)
        if len(chosen) < 2:
            how, chosen = "none", []
    else:
        wanted = set(starts)
        chosen = [s for s in titled if s.start in wanted]
        if len(chosen) != len(wanted):
            raise RoadmapError("a milestone has to begin at a heading of the document")
    if len(chosen) > MAX_PARTS:
        raise RoadmapError(f"more than {MAX_PARTS} milestones; choose headings of a higher level")
    first = {s.start for s in chosen}
    parts, used = [], [False] * len(lines)
    for s in chosen:
        end = next((t.start - 1 for t in titled if t.start > s.start and (t.start in first or t.level <= s.level)), len(lines))
        for i in range(s.start - 1, end):
            used[i] = True
        parts.append({"title": " ".join(s.title.split())[:200], "line": s.start, "end": end, "text": "".join(lines[s.start - 1:end]).strip()})
    general = "".join(ln for i, ln in enumerate(lines) if not used[i]).strip() if parts else ""
    return Division(parts, general, how, [{"title": s.title, "level": s.level, "line": s.start, "chosen": s.start in first} for s in titled])


def _asking(sections: list[specs.Section]) -> list[specs.Section]:
    """The sections of the highest level on which at least two ask for behaviour of their own."""
    for level in sorted({s.level for s in sections}):
        same = [s for s in sections if s.level == level]
        asking = []
        for s in same:
            if specs.is_restriction(s.title) or specs.is_criteria(s.title):
                continue
            below = "\n".join([s.text, *(t.text for t in sections if s.start < t.start and t.level > level and not any(s.start < o.start <= t.start for o in same))])
            if any(f.type in TESTABLE for f in asks(below)):
                asking.append(s)
        if len(asking) >= 2:
            return asking
    return []


def look(text: str, existing: set[str] | None = None) -> dict[str, Any]:
    """What can be said about a milestone before it is started, by counting: how much it asks for, what is missing or unclear, which files
    it names. None of it is an estimate of time."""
    points = [f for f in extract("", text, [], [], "feature") if f.type not in ("context", "excluded")]
    testable = [f for f in asks(text) if f.type in TESTABLE]
    spec = specs.parse(text)
    named = [p for p in spec.paths if not is_secret_path(p)]
    there = [p for p in named if existing is not None and p in existing]
    missing = []
    if not testable:
        missing.append("No requirement about behaviour was recognised, so no test can show that this milestone is finished.")
    size, why = strategy.recommend(strategy.Facts("feature", len(testable), len(points) - len(testable), len(text), len(there), 0, True))
    return {"requirements": len(points), "testable": len(testable), "criteria": spec.criteria, "tokens": estimate_tokens(text),
            "unclear": [{"text": f.quote[:300], "why": f.question} for f in points if f.question][:20], "missing": missing,
            "files": there, "new_files": [p for p in named if existing is not None and p not in existing],
            "size": {"quick": "small", "standard": "medium", "thorough": "large"}[size], "why": why}


class Roadmaps:
    def __init__(self, db: Database, agent: Any, ledger: CostLedger) -> None:
        self.db, self.agent, self.ledger = db, agent, ledger

    # ---- before anything is stored ----------------------------------------------------------------------------------------------
    def preview(self, text: str, starts: list[int] | None, existing: set[str] | None) -> dict[str, Any]:
        d = divide(text, starts)
        common = specs.parse(d.general or text)
        missing = [] if d.parts else ["No milestones were recognised. Choose the headings at which one begins, or give the whole document to one run of the agent."]
        if not specs.parse(text).test_commands:
            missing.append("The document names no command that runs the tests. You can enter one when you start a milestone.")
        return {"how": d.how, "sections": d.sections, "restrictions": common.restrictions, "general_tokens": estimate_tokens(d.general), "missing": missing,
                "parts": [{k: p[k] for k in ("title", "line", "end")} | look(p["text"], existing) for p in d.parts]}

    # ---- stored -----------------------------------------------------------------------------------------------------------------
    def create(self, user_id: str, project_id: str, title: str, text: str, starts: list[int] | None) -> dict[str, Any]:
        d = divide(text, starts)
        if not d.parts:
            raise RoadmapError("choose at least one heading at which a milestone begins")
        title = " ".join((title or next((s["title"] for s in d.sections if not s["chosen"]), "") or "Specification").split())[:200]
        rid, t = new_id("rm_"), now()
        with self.db.tx() as c:
            c.execute("INSERT INTO roadmaps(id, owner_id, project_id, title, text, sha256, general, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      (rid, user_id, project_id, title, text, hashlib.sha256(text.encode()).hexdigest(), d.general, t, t))
            for i, p in enumerate(d.parts, 1):
                c.execute("INSERT INTO roadmap_parts(id, roadmap_id, seq, title, text, line) VALUES (?,?,?,?,?,?)",
                          (new_id("rp_"), rid, i, p["title"], p["text"], p["line"]))
        audit(self.db, user_id, "roadmap_created", "roadmap", rid, project_id=project_id, parts=len(d.parts))
        return self.get(user_id, rid)

    def _row(self, user_id: str, rid: str) -> dict[str, Any]:
        r = self.db.one("SELECT m.*, p.name AS project_name FROM roadmaps m JOIN projects p ON p.id=m.project_id WHERE m.id=? AND m.owner_id=?", (rid, user_id))
        if r is None:
            raise RoadmapError("specification not found", 404)
        return dict(r)

    def _part(self, user_id: str, rid: str, part_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        m = self._row(user_id, rid)
        p = self.db.one("SELECT * FROM roadmap_parts WHERE id=? AND roadmap_id=?", (part_id, rid))
        if p is None:
            raise RoadmapError("milestone not found", 404)
        return m, dict(p)

    def has_part(self, user_id: str, project_id: str, part_id: str) -> bool:
        return self.db.one("SELECT 1 FROM roadmap_parts p JOIN roadmaps m ON m.id=p.roadmap_id WHERE p.id=? AND m.owner_id=? AND m.project_id=?",
                           (part_id, user_id, project_id)) is not None

    def list(self, user_id: str, project_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id FROM roadmaps WHERE owner_id=? AND (?2 IS NULL OR project_id=?2) ORDER BY created_at DESC LIMIT 100", (user_id, project_id))
        return [{k: v for k, v in self.get(user_id, r["id"]).items() if k != "parts"} for r in rows]

    def get(self, user_id: str, rid: str) -> dict[str, Any]:
        m = self._row(user_id, rid)
        parts = [self._progress(user_id, dict(p)) for p in self.db.query("SELECT * FROM roadmap_parts WHERE roadmap_id=? ORDER BY seq", (rid,))]
        runs = [r for p in parts for r in p["runs"]]
        spent = [self.ledger.of(f"agent:{r['id']}") for r in runs]
        count = {s: sum(p["state"] == s for p in parts) for s in ("shown", "done", "skipped", "applied")}
        # What moves or waits comes first, then what has not been applied yet, then what is applied but not shown completely.
        count["applied"] += sum(p["state"] == "changed" for p in parts)
        order = (("waiting", "working", "stopped"), ("open", "tried", "undone"), ("applied", "changed"))
        now_at = next((p for states in order for p in parts if p["state"] in states), None)
        last = max(runs, key=lambda r: r["updated_at"], default=None)
        return {
            **{k: m[k] for k in ("id", "project_id", "project_name", "title", "sha256", "created_at", "updated_at")},
            "chars": len(m["text"]), "restrictions": specs.parse(m["general"]).restrictions, "parts": parts, "total": len(parts), **count,
            "current": now_at and {k: now_at[k] for k in ("id", "seq", "title", "state")},
            "waiting": [{"run_id": r["id"], "title": r["title"], "next": r["next"]} for r in runs if r["group"] == "waiting" or r["state"] == "BLOCKED"],
            "usage": {"requests": sum(r["usage"]["requests"] for r in runs), "tokens": sum(r["usage"]["input_tokens"] + r["usage"]["output_tokens"] for r in runs),
                      "usd": round(sum(s["usd"] for s in spent), 6), "unknown": sum(s["unknown"] for s in spent), "paid_requests": sum(s["requests"] for s in spent)},
            "checkpoint": last and {"run_id": last["id"], "title": last["title"], "state": last["state"], "at": last["updated_at"]},
        }

    def _progress(self, user_id: str, p: dict[str, Any]) -> dict[str, Any]:
        rows = self.db.query("SELECT * FROM agent_runs WHERE part_id=? AND owner_id=? ORDER BY created_at DESC, id DESC", (p["id"], user_id))
        runs = [self._run(dict(r)) for r in rows]
        applied = next((r for r in runs if r["applied"]), None)
        moving = next((r for r in runs if r["group"] != "finished"), None)
        shown = applied["evidence"] if applied else None
        later = self._changed_later(applied) if applied else []
        undone, now_other = self._present(applied, p["roadmap_id"]) if applied else (False, [])
        changed_after = bool(applied and p["changed_at"] and p["changed_at"] > applied["created_at"])
        if p["status"] != "open":
            state = p["status"]
        elif moving:
            state = {"waiting": "waiting", "active": "working", "stopped": "stopped"}[moving["group"]]
        elif undone:
            state = "undone"
        elif now_other and shown and shown["level"] == "verified":
            state = "changed"  # what was shown was shown for other files than those that are there
        elif applied:
            state = "shown" if shown and shown["level"] == "verified" and not changed_after else "applied"
        else:
            state = "tried" if runs else "open"
        return {**{k: p[k] for k in ("id", "seq", "title", "text", "line", "status", "note", "decided_at")}, "state": state, "runs": runs, "evidence": shown,
                "changed_later": later, "changed_by_hand": now_other, "text_changed_after": changed_after, "look": look(p["text"])}

    def _run(self, r: dict[str, Any]) -> dict[str, Any]:
        state, result = State(r["state"]), loads(r["result_json"], {})
        brief = self.agent.describe(r)
        out = {k: brief[k] for k in ("id", "title", "state", "group", "next", "reason", "usage", "created_at", "updated_at", "finished_at")}
        out |= {"applied": state is State.COMPLETED and bool(result.get("applied")), "result": report.outcome(result), "completion": None, "evidence": None}
        if state in ACTIVE | WAITING | STOPPED or out["applied"]:
            table = self.agent.requirements(r)
            must = [x for x in table["requirements"] if x["state"] not in evidence.ASIDE and x["priority"] == "must"]
            done = table["completion"]
            out["completion"] = done and evidence.short(done)
            out["evidence"] = done and {
                **evidence.short(done), "total": len(must),
                "verified": sum(x["state"] == "verified" for x in must),
                "failed": [x["key"] for x in must if x["state"] == "failed"],
                "not_shown": [{"key": x["key"], "text": x["text"][:300], "state": evidence.STATES[x["state"]]} for x in must if x["state"] not in evidence.SHOWN]}
        return out

    def _present(self, run: dict[str, Any], rid: str) -> tuple[bool, list[str]]:
        """Is the change of this run still in the project? (it was taken back, files that are neither as this run nor as a later one has left them)"""
        project = self.db.scalar("SELECT project_id FROM roadmaps WHERE id=?", (rid,))
        of = "SELECT p.status, p.files_json FROM agent_runs r JOIN patches p ON p.id=json_extract(r.result_json,'$.patch_id') WHERE "
        mine = self.db.one(of + "r.id=?", (run["id"],))
        if mine is None:
            return False, []
        if mine["status"] != "applied":
            return True, []
        want = {f["path"]: f["new_content"] for f in loads(mine["files_json"], [])}
        for r in self.db.query(of + "r.project_id=? AND r.state='COMPLETED' AND p.status='applied' AND r.finished_at>? ORDER BY r.finished_at",
                               (project, run["finished_at"])):
            want.update({f["path"]: f["new_content"] for f in loads(r["files_json"], []) if f["path"] in want})
        return False, sorted(p for p, text in want.items() if self.agent.ws.current_hash(project, p) != (None if text is None else hashlib.sha256(text.encode()).hexdigest()))[:20]

    def _changed_later(self, run: dict[str, Any]) -> list[str]:
        """Files of this milestone that a later run changed. What was shown then was shown for the earlier text of these files."""
        return [r["path"] for r in self.db.query(
            "SELECT DISTINCT b.path FROM agent_base_files a JOIN agent_runs mine ON mine.id=a.run_id JOIN agent_base_files b ON b.path=a.path"
            " JOIN agent_runs o ON o.id=b.run_id WHERE a.run_id=? AND a.content IS NOT NULL AND b.content IS NOT NULL AND o.id<>mine.id"
            " AND o.project_id=mine.project_id AND o.state='COMPLETED' AND json_extract(o.result_json,'$.applied') AND o.finished_at>mine.finished_at"
            " ORDER BY b.path LIMIT 20", (run["id"],))]

    # ---- changes by the owner ---------------------------------------------------------------------------------------------------
    def change(self, user_id: str, rid: str, part_id: str, *, title: str | None = None, text: str | None = None, status: str | None = None,
               note: str | None = None) -> dict[str, Any]:
        _, p = self._part(user_id, rid, part_id)
        t = now()
        if status is not None and status not in DECISIONS:
            raise RoadmapError("a milestone is open, done or skipped")
        if text is not None and not text.strip():
            raise RoadmapError("the text of a milestone cannot be empty; leave the milestone out instead")
        new_text = text is not None and text.strip() != p["text"]
        self.db.execute(
            "UPDATE roadmap_parts SET title=?, text=?, changed_at=?, status=?, decided_at=?, note=? WHERE id=?",
            (" ".join(title.split())[:200] if title and title.strip() else p["title"], text.strip() if new_text and text else p["text"], t if new_text else p["changed_at"],
             status or p["status"], t if status and status != p["status"] else p["decided_at"], p["note"] if note is None else note.strip()[:2000], part_id))
        self.db.execute("UPDATE roadmaps SET updated_at=? WHERE id=?", (t, rid))
        if status and status != p["status"]:
            audit(self.db, user_id, "roadmap_part_decided", "roadmap", rid, part=p["seq"], status=status)
        return self.get(user_id, rid)

    def delete(self, user_id: str, rid: str) -> None:
        self._row(user_id, rid)
        with self.db.tx() as c:  # the runs stay, they are a history of their own
            c.execute("UPDATE agent_runs SET part_id=NULL WHERE part_id IN (SELECT id FROM roadmap_parts WHERE roadmap_id=?)", (rid,))
            c.execute("DELETE FROM roadmaps WHERE id=?", (rid,))
        audit(self.db, user_id, "roadmap_deleted", "roadmap", rid)

    def task(self, user_id: str, rid: str, part_id: str, existing: set[str], ranked: list[str]) -> dict[str, Any]:
        """The form of a new run, filled in for this milestone. Nothing is started."""
        m, p = self._part(user_id, rid, part_id)
        whole = self.get(user_id, rid)
        seen = look(p["text"], existing)
        text = p["text"] + (f"\n\n{GENERAL}\n\n{m['general']}\n" if m["general"] else "\n")
        commands = specs.parse(p["text"]).test_commands or specs.parse(m["text"]).test_commands
        return {"part_id": part_id, "project_id": m["project_id"], "request": "Implement this specification.", "title": f"{p['title']} ({m['title']})"[:200], "spec": text,
                "command": commands[0] if commands else "", "relevant": list(dict.fromkeys([*seen["files"], *ranked]))[:8],
                "earlier_open": [f"{x['seq']}. {x['title']}" for x in whole["parts"] if x["seq"] < p["seq"] and x["state"] not in ("shown", "done", "skipped", "applied", "changed")], "look": seen}

    def report(self, user_id: str, rid: str) -> str:
        return markdown(self.get(user_id, rid))


STATE_WORDS = {"shown": "every requirement is shown by a test or confirmed", "applied": "applied, not everything is shown", "done": "declared done by the owner", "skipped": "left out by the owner",
               "waiting": "waits for the owner", "working": "in progress", "stopped": "stopped", "tried": "tried, nothing applied", "open": "not started",
               "undone": "its change was taken back", "changed": "shown for an earlier state of its files"}


def markdown(m: dict[str, Any]) -> str:
    """For the next person or the next agent: what is finished, on what grounds, and what is not."""
    one = lambda s: " ".join(str(s).split()).replace("|", "\\|")  # noqa: E731
    u = m["usage"]
    cost = f"${u['usd']:.4f} known" + (f", {u['unknown']} requests of unknown cost" if u["unknown"] else "") if u["paid_requests"] else "no request that can cost money"
    out = [f"# {one(m['title'])}", "", f"Project: {one(m['project_name'])}. Specification: SHA-256 `{m['sha256'][:16]}…`, {m['chars']} characters.", "",
           f"{m['shown']} of {m['total']} milestones are shown to be finished, {m['done']} were declared done by the owner, {m['skipped']} were left out,"
           f" {m['applied']} are applied, but not everything in them is shown.",
           f"Models: {u['requests']} requests, {u['tokens']} tokens, cost: {cost}.", "",
           "| # | Milestone | State | Requirements shown | Tests of the last run |", "|---|---|---|---|---|"]
    for p in m["parts"]:
        e, last = p["evidence"], next(iter(p["runs"]), None)
        out.append(f"| {p['seq']} | {one(p['title'])} | {STATE_WORDS[p['state']]} | {str(e['verified'] + e['confirmed']) + ' of ' + str(e['total']) if e else '–'} | {one(last['result']['tests_text']) if last else '–'} |")
    for p in m["parts"]:
        notes = [f"Note of the owner: {one(p['note'])}"] if p["note"] else []
        if p["evidence"]:
            notes += [f"Not shown: {x['key']} {one(x['text'])} ({x['state']})" for x in p["evidence"]["not_shown"]]
        if p["changed_later"]:
            notes.append("Later runs changed " + ", ".join(f"`{x}`" for x in p["changed_later"]) + ". What was shown was shown for the earlier text of these files.")
        if p["changed_by_hand"]:
            notes.append("Changed since, outside of a run: " + ", ".join(f"`{x}`" for x in p["changed_by_hand"]) + ". What was shown was shown for the earlier text of these files.")
        if p["text_changed_after"]:
            notes.append("The text of this milestone was changed after its last run.")
        if p["state"] in ("open", "tried", "stopped") and p["look"]["unclear"]:
            notes += [f"Unclear: {one(x['why'])}" for x in p["look"]["unclear"][:5]]
        if notes:
            out += ["", f"## {p['seq']}. {one(p['title'])}", "", *[f"* {n}" for n in notes]]
    if m["restrictions"]:
        out += ["", "## Holds for every milestone", "", *[f"* {one(r)}" for r in m["restrictions"]]]
    return "\n".join([*out, "", "*Shown* means: a test ran on exactly the version that was applied, or the owner confirmed the requirement. Statements of models are not counted."]) + "\n"
