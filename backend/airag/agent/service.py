"""What people do with agent runs: create, look at, decide, stop, continue, delete.

Every decision names an approval and the digest of what was shown. If either is no longer current, nothing happens. All
decisions of a process go through one lock, so that two browser tabs cannot decide the same thing in different ways.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Callable
from typing import Any

from ..config import AgentSettings
from ..core.audit import audit
from ..core.redaction import contains_secret, redact
from ..db import Database, dumps, loads, new_id, now
from ..providers.registry import ProviderRegistry, RoutingError, RoutingPolicy
from ..sandbox.service import ExecutionService
from ..workers import batch
from ..workspace import safefs
from ..workspace.patches import (
    MAX_EDIT_BYTES,
    PatchError,
    PatchService,
    apply_hunks,
    parse_unified_diff,
    unified_diff,
)
from ..workspace.service import WorkspaceError, WorkspaceService
from . import acceptance, evidence, proposal, report, roadmap, testing
from . import budget as budgets
from . import spec as specs
from . import strategy as strategies
from .briefing import Briefing
from .budget import BudgetError, Meter
from .engine import Engine
from .memory import MAX_TEXT, TESTS_RUN_WITH, ProjectMemory
from .prompts import ROLE_FALLBACK, ROLE_NAMES
from .repomap import RepoMap, language_of, role_of
from .requirements import MAX_POINTS, PRIORITIES, TESTABLE, TYPES, extract
from .review import AgentReview
from .states import ACTIVE, STOPPED, TERMINAL, WAITING, State, StateConflict, event, transition
from .workcopy import NO_FILE, CopyError, WorkCopies

log = logging.getLogger("airag.agent")
S = State

MUST_CONFIRM = {"weakened_test", "secret", "removed", "deletes", "changes_acceptance"}
# Stops in the middle of a step after which the user may also keep the change as it is, or leave the step out.
LEAVE_STEP = {
    "repair_limit", "no_progress", "no_change", "unusable_answers", "no_result", "execution_failed", "question",
    "context_too_small", "environment",
}
MAX_REQUEST = 40_000
MAX_SPEC = 1_000_000


class AgentError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class AgentService:
    def __init__(
        self,
        db: Database,
        settings: AgentSettings,
        *,
        providers: ProviderRegistry,
        workspace: WorkspaceService,
        patches: PatchService,
        executions: ExecutionService,
        retrieval: Any = None,
        orchestrator: Any = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.providers = providers
        self.ws = workspace
        self.patches = patches
        self.executions = executions
        self.memory = ProjectMemory(db)
        self.repo = RepoMap(db, workspace)
        self.meter = Meter(db)
        self.copies = WorkCopies(db, workspace, max_files=settings.max_project_files, max_mb=settings.max_project_mb)
        self.briefing = Briefing(db, workspace, self.repo, self.memory)
        self.engine = Engine(
            db,
            providers=providers,
            workspace=workspace,
            patches=patches,
            executions=executions,
            copies=self.copies,
            repo=self.repo,
            briefing=self.briefing,
            meter=self.meter,
            retrieval=retrieval,
            max_concurrent=settings.max_concurrent,
        )
        if orchestrator is not None:
            self.engine.review = AgentReview(orchestrator, settings.review_timeout_minutes)
        self.roadmaps = roadmap.Roadmaps(db, self, providers.costs)
        self._lock = threading.RLock()

    # -- life cycle ---------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self.settings.enabled:
            self.engine.start()

    async def aclose(self) -> None:
        await self.engine.aclose()

    def recover_on_startup(self) -> int:
        """After patches and executions were recovered: finish or undo decisions that a restart interrupted.

        One run that cannot be brought in order must not keep the server from starting.
        """
        n = self.engine.recover_on_startup()

        def each(sql: str, args: tuple[Any, ...], what: Callable[[dict[str, Any]], Any]) -> int:
            rows = self.db.query(sql, args)
            for r in rows:
                try:
                    what(dict(r))
                except Exception:
                    log.exception("agent run %s could not be brought in order after the restart", r["id"])
            return len(rows)

        each(
            "SELECT * FROM agent_runs WHERE state IN ('COMPLETED','CANCELLED','FAILED') AND work_json NOT LIKE '%\"closed\"%'",
            (),
            lambda r: self.engine.close(r["id"]),
        )
        states = tuple(sorted(WAITING | STOPPED))
        n += each(
            f"SELECT * FROM agent_runs WHERE state IN ({','.join('?' * len(states))})"  # noqa: S608
            " AND (work_json LIKE '%\"applying\"%' OR work_json LIKE '%\"merging\"%')",
            states,
            self._reconcile,
        )
        states = tuple(sorted(WAITING))
        n += each(
            f"SELECT * FROM agent_runs r WHERE state IN ({','.join('?' * len(states))})"  # noqa: S608
            " AND NOT EXISTS (SELECT 1 FROM agent_approvals a WHERE a.run_id=r.id AND a.status='pending')",
            states,
            self._ask_anew,
        )
        return n

    def _current(self, user_id: str, run_id: str, *, ending: bool = False) -> dict[str, Any]:
        """The run as it is, after a decision that broke off half way was finished or undone. Call it with the lock held:
        what is still marked as being applied then is left over. If the storage does not let it be brought in order, nothing
        is done with the run, except (``ending``) to end it: its files are PatchService's business in any case."""
        run = self.row(user_id, run_id)
        if loads(run["work_json"], {}).keys() & {"applying", "merging"} and run["state"] in WAITING | STOPPED:
            self._reconcile(run)
            run = self.row(user_id, run_id)
            if not ending and "applying" in loads(run["work_json"], {}):
                raise AgentError("the files of the last decision are not in order yet, because the server's storage did not allow it. Nothing else is done with"
                                 " this run until they are. Free disk space, then try again", 507)
        return run

    def _reconcile(self, run: dict[str, Any]) -> None:
        """Bring a run in order whose decision was recorded, but not carried out to the end."""
        work = loads(run["work_json"], {})
        if "merging" in work:
            self._finish_take_over(run, work)
            return
        if "applying" not in work:
            return
        where = run["project_id"] if work.get("final") else run["copy_id"]
        try:
            patch = self.patches.get(where, work["applying"])
            if patch["status"] == "applying":
                self.patches.recover(patch["id"])
                patch = self.patches.get(where, work["applying"])
            if patch["status"] == "applying":
                return  # some files could not be put back: a new decision must not be based on them
        except PatchError:
            patch = {"status": "missing"}
        if patch["status"] == "applied":
            self._after_final(run, work) if work.get("final") else self._after_patch(run, work)
        else:
            # Nothing was changed, or PatchService has undone it: the decision is asked for again.
            self._ask_again(run, work, patch["status"])

    def _ask_again(self, run: dict[str, Any], work: dict[str, Any], status: str) -> None:
        a = self.db.one("SELECT * FROM agent_approvals WHERE id=?", (work["approval_id"],))
        if a is None:
            self._ask_anew(run)
            return
        subject, digest = a["subject_id"], a["digest"]
        if not work.get("final"):
            try:
                if status == "proposed":
                    patch = self.patches.get(run["copy_id"], work["applying"])
                else:
                    files = self._patch_files(run["copy_id"], work["applying"])
                    patch = self.patches.propose(
                        run["copy_id"],
                        {f["path"]: f["new_content"] for f in files},
                        title="Proposed again after an interruption",
                        origin="agent",
                        created_by="agent",
                    )
            except PatchError:
                self._ask_anew(run)
                return
            subject, digest = patch["id"], self.engine.seal(run["id"], _digest(patch["diff_text"]))  # of what is shown now
        with self.db.tx() as c:
            c.execute("UPDATE agent_approvals SET status='superseded' WHERE id=?", (a["id"],))
            c.execute(
                "INSERT INTO agent_approvals(id, run_id, item_id, kind, subject_id, digest, data_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (new_id("aa_"), run["id"], a["item_id"], a["kind"], subject, digest, a["data_json"], now()),
            )
            c.execute("UPDATE agent_runs SET work_json='{}' WHERE id=?", (run["id"],))
            event(
                c,
                run["id"],
                "interrupted",
                "your decision could not be carried out completely and nothing of it was kept; please decide again",
            )

    def _ask_anew(self, run: dict[str, Any]) -> None:
        """A run waits for a decision, but the question is gone: go back to where it was made."""
        state = State(run["return_state"] if run["state"] in STOPPED else run["state"])
        to = {S.AWAITING_PLAN_APPROVAL: S.PLANNING, S.AWAITING_PATCH_APPROVAL: S.GENERATING}.get(state, S.READY)
        with self.db.tx() as c:
            c.execute("UPDATE agent_runs SET work_json='{}' WHERE id=?", (run["id"],))
            if run["state"] in STOPPED:
                c.execute("UPDATE agent_runs SET return_state=? WHERE id=?", (str(to), run["id"]))
            else:
                transition(self.db, run, to, reason="what you were asked was lost in an interruption; it is prepared again")

    # -- reading ------------------------------------------------------------------------------------------------------
    def config(self) -> dict[str, Any]:
        return {
            "enabled": self.settings.enabled,
            "can_execute": self.executions.enabled,
            "kinds": specs.KINDS,
            "limits": {k: {"min": lo, "max": hi, "what": what} for k, (lo, hi, what) in budgets.LIMITS.items()},
            "defaults": budgets.defaults(self.settings),
            "max_concurrent": self.settings.max_concurrent,
            "roles": {k: {"name": v, "falls_back_to": ROLE_FALLBACK.get(k, "")} for k, v in ROLE_NAMES.items()},
            "strategies": strategies.NAMES,
            "requirement_types": TYPES,
            "requirement_states": evidence.STATES,
        }

    def row(self, user_id: str, run_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM agent_runs WHERE id=? AND owner_id=?", (run_id, user_id))
        if r is None:
            raise AgentError("run not found", 404)
        return dict(r)

    def describe(self, row: dict[str, Any]) -> dict[str, Any]:
        """The run without its contents, for lists."""
        return self._short(row)

    def _short(self, r: dict[str, Any]) -> dict[str, Any]:
        state = State(r["state"])
        out = {
            k: r[k]
            for k in (
                "id",
                "project_id",
                "title",
                "kind",
                "classification",
                "state",
                "reason",
                "reason_code",
                "return_state",
                "created_at",
                "updated_at",
                "started_at",
                "finished_at",
                "rev",
                "item_id",
            )
        }
        out["pause_requested"] = bool(r["pause_requested"])
        out["group"] = (
            "active"
            if state in ACTIVE
            else "waiting"
            if state in WAITING
            else "stopped"
            if state in STOPPED
            else "finished"
        )
        out["queued"] = state in ACTIVE and r["id"] not in self.engine._running
        out["usage"] = {**budgets.EMPTY, **loads(r["usage_json"], {})}
        out["budget"] = loads(r["budget_json"], {})
        out["live"] = self.engine.live.get(r["id"])
        out["next"] = report.next_action(out)
        out["can_leave_step"] = out["state"] in STOPPED and bool(r["item_id"]) and r["reason_code"] in LEAVE_STEP
        return out

    def waiting(self, user_id: str) -> int:
        """Runs that cannot go on without the user (paused ones were stopped on purpose and do not count)."""
        states = (*WAITING, S.BLOCKED)
        return self.db.scalar(
            f"SELECT COUNT(*) FROM agent_runs WHERE owner_id=? AND state IN ({','.join('?' * len(states))})",  # noqa: S608
            (user_id, *states),
        )

    def brief(self, user_id: str, run_id: str) -> dict[str, Any]:
        return self._short(self.row(user_id, run_id))

    def list_runs(
        self, user_id: str, project_id: str | None = None, *, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT r.*, p.name AS project_name FROM agent_runs r JOIN projects p ON p.id=r.project_id WHERE r.owner_id=? AND (? IS NULL OR"
            " r.project_id=?) ORDER BY r.updated_at DESC LIMIT ? OFFSET ?",
            (user_id, project_id, project_id, limit, offset),
        )
        out = []
        for r in rows:
            d = self._short(dict(r))
            d["project_name"] = r["project_name"]
            d["result"] = report.outcome(loads(r["result_json"], {}))
            counts = self.db.one(
                "SELECT COUNT(*) AS n, SUM(status IN ('verified','unverified','skipped')) AS done, SUM(status='verified') AS verified"
                " FROM agent_items WHERE run_id=?",
                (r["id"],),
            )
            d["steps"] = {"total": counts["n"], "done": counts["done"] or 0, "verified": counts["verified"] or 0}
            d["files"] = self.db.scalar(
                "SELECT COUNT(*) FROM agent_base_files WHERE run_id=? AND content IS NOT NULL", (r["id"],)
            )
            done = loads(r["result_json"], {}).get("completion") or self.requirements(dict(r))["completion"]
            d["completion"] = evidence.short(done) if done else None
            main = loads(r["options_json"], {}).get("roles", {}).get("default", {})
            d["model"] = " / ".join(x for x in (main.get("provider_id"), main.get("model")) if x)
            out.append(d)
        return out

    def get(self, user_id: str, run_id: str) -> dict[str, Any]:
        r = self.row(user_id, run_id)
        d = self._short(r)
        d["project_name"] = self.db.scalar("SELECT name FROM projects WHERE id=?", (r["project_id"],))
        d["request_text"] = r["request_text"]
        d["spec"] = {"sha256": r["spec_sha256"], "chars": len(r["spec_text"])} if r["spec_text"] else None
        d["options"] = loads(r["options_json"], {})
        d["plan"] = loads(r["plan_json"], {})
        d["baseline"] = loads(r["baseline_json"], {}) or None
        d["result"] = {**loads(r["result_json"], {}), **report.outcome(loads(r["result_json"], {}))}
        d["items"] = [
            _loads(x, "files_json", "depends_json", "evidence_json", "covers_json")
            for x in self.db.query("SELECT * FROM agent_items WHERE run_id=? ORDER BY seq", (run_id,))
        ]
        d["criteria"] = [
            dict(x) for x in self.db.query("SELECT * FROM agent_criteria WHERE run_id=? ORDER BY seq", (run_id,))
        ]
        d["notes"] = [
            _loads(x, "data_json")
            for x in self.db.query("SELECT * FROM agent_notes WHERE run_id=? ORDER BY created_at", (run_id,))
        ]
        how = loads(r["strategy_json"], {})
        author = next((i for i in d["items"] if i["role"] == "acceptance_author"), None)
        d["strategy"] = {**how, "does": strategies.describe(how, author=author is not None and author["status"] != "skipped" if d["items"] else None)} if how else {}
        d["content"] = self.engine.content(r)  # which files the states of the points are about
        d.update(self.requirements(r))
        a = self.db.one("SELECT * FROM agent_approvals WHERE run_id=? AND status='pending'", (run_id,))
        d["approval"] = self._approval(r, dict(a)) if a else None
        if a and a["kind"] == "final" and (d["completion"] or {}).get("level") == "failed":
            d["approval"]["needs_confirmation"] = ["not_fulfilled"]
        job = self.db.one(
            "SELECT j.* FROM agent_steps s JOIN batch_jobs j ON j.id=s.subject_id WHERE s.run_id=? AND s.status='waiting'"
            " ORDER BY s.seq DESC LIMIT 1",
            (run_id,),
        )
        d["notebook"] = batch.public_view(job) if job else None
        d["left_out"] = [
            dict(x)
            for x in self.db.query(
                "SELECT path, note FROM agent_base_files WHERE run_id=? AND copied=0 AND note!='' LIMIT 100",
                (run_id,),
            )
        ]
        return d

    def requirements(self, run: dict[str, Any]) -> dict[str, Any]:
        """The points of the task with their state, and what may be said about the whole. ``None`` for runs of earlier versions."""
        table = self.engine.evidence.table(run, self.engine.content(run))
        if not table:
            return {"requirements": [], "completion": None}
        result = loads(run["result_json"], {})
        final = self.db.one("SELECT status FROM agent_approvals WHERE run_id=? AND kind='final' ORDER BY created_at DESC LIMIT 1", (run["id"],))
        named = [loads(i["files_json"], []) for i in self.db.query("SELECT files_json FROM agent_items WHERE run_id=? AND role!='acceptance_author'", (run["id"],))]
        planned = [p for files in named for p in files] if all(named) else []  # a step that names no file may change any
        completion = evidence.completion(
            table,
            changed=self.engine.changed_paths(run),
            planned=planned,
            tests=report.outcome(result),
            result=result,
            applied=bool(result.get("applied")),
            approved=final is not None and final["status"] == "approved",
        )
        completion["authors"] = evidence.authorship(self.db, run["id"]) if completion["level"] != "empty" else ""
        return {"requirements": table, "completion": completion}

    def _open_run(self, user_id: str, run_id: str) -> dict[str, Any]:
        run = self._current(user_id, run_id)
        if run["state"] not in WAITING | STOPPED:
            raise AgentError("the points of a task can be changed while the run waits for you or is stopped", 409)
        return run

    def add_requirement(self, user_id: str, run_id: str, *, text: str, type: str = "functional", priority: str = "must") -> dict[str, Any]:
        if type not in TYPES or priority not in PRIORITIES or not text.strip():
            raise AgentError("say what is required, of which type, and whether it is a must")
        with self._lock:
            run = self._open_run(user_id, run_id)
            if len(self.engine.req.rows(run_id)) >= MAX_POINTS:
                raise AgentError(f"a run has room for {MAX_POINTS} points; put the rest into a task of its own", 409)
            with self.db.tx():
                r = self.engine.req.add(run_id, text, type_=type, priority=priority)
                event(self.db, run_id, "requirement", f"{r['key']} added: {r['text'][:200]}", actor="user")
                self._reassign(run)
        return self.get(user_id, run_id)

    def change_requirement(self, user_id: str, run_id: str, key: str, *, rev: int | None = None, content: str | None = None, **new: Any) -> dict[str, Any]:
        """Correct a point, answer its question, confirm that it is fulfilled, or waive it. The words of the task stay stored. ``rev`` and
        ``content``: the wording and the files that the person had before them. A confirmation needs both."""
        new = {k: v for k, v in new.items() if v is not None}
        if new.get("type", "functional") not in TYPES or new.get("priority", "must") not in PRIORITIES or "text" in new and not new["text"].strip():
            raise AgentError("unknown type or priority, or an empty text")
        if new.get("decision", "") not in ("", "confirmed", "waived", "not_applicable"):
            raise AgentError("unknown decision")
        if new.get("decision") in ("waived", "not_applicable") and not str(new.get("decision_note") or "").strip():
            raise AgentError("say why, so that the report can explain it")
        with self._lock:
            run = self._open_run(user_id, run_id)
            present, confirms = "", new.get("decision") == "confirmed"
            row = next((r for r in self.engine.evidence.table(run, self.engine.content(run)) if r["key"] == key), None)
            if row is None:
                raise AgentError("there is no such point", 404)
            if rev is not None and rev != row["rev"] or confirms and rev is None:
                raise AgentError(f"{key} was changed since it was shown to you; reload the run and look again", 409)
            if confirms:
                present = self.copies.fingerprint(run) if run["copy_id"] else ""
                if not present:
                    raise AgentError("there is nothing yet that could be confirmed", 409)
                if content != present:
                    raise AgentError("the files were changed since they were shown to you; reload the run and look again", 409)
                if row["state"] == "failed":
                    raise AgentError(f"{key} cannot be confirmed: {row['why']} Correct the wording, or say that the point is not needed", 409)
            try:
                with self.db.tx():
                    r = self.engine.req.change(run_id, key, user_id=user_id, content=present, **new)
                    what = {"confirmed": "confirmed", "waived": "waived", "not_applicable": "does not apply"}.get(new.get("decision", ""), "changed")
                    event(self.db, run_id, "requirement", f"{key} {what}: {r['decision_note'] or r['text'][:200]}", actor="user")
                    self._reassign(run)
            except KeyError as exc:
                raise AgentError("there is no such point", 404) from exc
        return self.get(user_id, run_id)

    def name_test(self, user_id: str, run_id: str, key: str, *, path: str, name: str) -> dict[str, Any]:
        """A person says which test of the project shows a point. It then counts like one that was written from the task."""
        with self._lock:
            run = self._open_run(user_id, run_id)
            path = self._paths([path])[0]
            text = self.briefing.text_of(run["copy_id"], path) if run["copy_id"] else None
            result, content = loads(run["result_json"], {}), self.copies.fingerprint(run) if run["copy_id"] else ""
            last = testing.Result.from_dict(result.get("last_result")) if result.get("tested_content") == content else None
            try:
                with self.db.tx():
                    self.engine.evidence.own(run, key, path, name.strip(), text, content=content, last=last, before=testing.Result.from_dict(loads(run["baseline_json"], {})))
                    self._reassign(run)
            except (KeyError, ValueError) as exc:
                raise AgentError(str(exc).strip("'") if isinstance(exc, ValueError) else "there is no such point", 404) from exc
            event(self.db, run_id, "requirement", f"{key} is shown by {path}::{name}", actor="user")
        return self.get(user_id, run_id)

    def _reassign(self, run: dict[str, Any]) -> None:
        """After a change of the points: every one of them belongs to a step, and a pending decision is for this list. Whoever still sees the
        old one (in another window) is asked to look again."""
        self.db.execute("UPDATE agent_runs SET rev=rev+1 WHERE id=?", (run["id"],))
        run["rev"] += 1
        a = self.db.one("SELECT * FROM agent_approvals WHERE run_id=? AND status='pending'", (run["id"],))
        plan = loads(run["plan_json"], {})
        if a is not None and a["kind"] in ("patch", "final"):
            shown = _digest(self.patches.get(run["copy_id"], a["subject_id"])["diff_text"]) if a["kind"] == "patch" else self.engine.digest_of(self.engine.total_changes(run))
            self.db.execute("UPDATE agent_approvals SET digest=? WHERE id=?", (self.engine.seal(run["id"], shown), a["id"]))
        if a is not None and a["kind"] == "plan":
            plan = self.engine._assign(run, plan)
            self.db.execute("UPDATE agent_runs SET plan_json=? WHERE id=?", (dumps(plan), run["id"]))
            self.db.execute("UPDATE agent_approvals SET digest=? WHERE id=?", (self.engine.plan_digest(run["id"], plan), a["id"]))
            return
        items = [dict(i) for i in self.db.query("SELECT * FROM agent_items WHERE run_id=? ORDER BY seq", (run["id"],))]
        left = [i for i in items if i["status"] in ("pending", "active", "failed") and i["role"] != "acceptance_author"]
        have = {k for i in items if i["role"] != "acceptance_author" for k in loads(i["covers_json"], [])}
        lost = [r["key"] for r in self.engine.req.active(run["id"]) if r["key"] not in have]
        if left and lost:  # otherwise nothing is planned for it any more, and the table says so
            covers = [*loads(left[-1]["covers_json"], []), *lost]
            self.db.execute("UPDATE agent_items SET covers_json=? WHERE id=?", (dumps(covers), left[-1]["id"]))

    def _approval(self, run: dict[str, Any], a: dict[str, Any]) -> dict[str, Any]:
        d = {k: a[k] for k in ("id", "kind", "digest", "item_id", "subject_id", "created_at")} | {
            "data": loads(a["data_json"], {})
        }
        if a["kind"] == "patch":
            p = self.patches.get(run["copy_id"], a["subject_id"])
            d["patch"] = {k: p[k] for k in ("id", "title", "description", "files", "diff_text", "status")}
            new = {f["path"]: f["new_content"] for f in self._patch_files(run["copy_id"], p["id"])}
            for f in d["patch"]["files"]:
                old = self.briefing.text_of(run["copy_id"], f["path"])
                f["diff"] = unified_diff(f["path"], old, new.get(f["path"]))
                f["lines"] = proposal.changed_lines(old, new.get(f["path"]))
            if d["data"].get("role") == "acceptance_author":  # what each test is for, and its text next to the words of the task
                words = {r["key"]: r["text"] for r in self.engine.req.rows(run["id"])}
                task = f"{run['request_text']}\n{run['spec_text']}\n" + "\n".join(words.values())
                ours = self.engine.evidence.from_task(run["id"])
                revs = {r["key"]: r["rev"] for r in self.engine.req.rows(run["id"])}
                old = d["data"].get("revs") or revs
                if changed := [k for k, v in revs.items() if v != old.get(k, v)]:
                    text = f"{', '.join(changed)} was changed after these tests were written. They say nothing about the new wording: ask for other tests, or correct them yourself"
                    d["data"]["warnings"] = [*d["data"].get("warnings", []), {"code": "outdated", "text": text}]
                d["tests"] = [
                    {"path": path, "name": t.name, "keys": t.keys, "source": t.source, "own_values": t.values}
                    for path, text in new.items()
                    if text and path in ours
                    for t in acceptance.read_tests(text, task)
                ]
            d["needs_confirmation"] = sorted({w["code"] for w in d["data"].get("warnings", [])} & MUST_CONFIRM)
        if a["kind"] == "final":
            d["drift"] = self.copies.drift(run, [f["path"] for f in d["data"].get("files", [])])
        return d

    def events(
        self, user_id: str, run_id: str, after: int = 0, limit: int = 300, before: int = 0
    ) -> list[dict[str, Any]]:
        """In the order in which they happened: those that follow ``after``, otherwise the newest (or the newest ``before`` one)."""
        self.row(user_id, run_id)
        if after:
            rows = self.db.query(
                "SELECT * FROM agent_events WHERE run_id=? AND id>? ORDER BY id LIMIT ?", (run_id, after, limit)
            )
        else:
            rows = self.db.query(
                "SELECT * FROM agent_events WHERE run_id=? AND (?=0 OR id<?) ORDER BY id DESC LIMIT ?",
                (run_id, before, before, limit),
            )[::-1]
        return [_loads(x, "data_json") for x in rows]

    def steps(self, user_id: str, run_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        self.row(user_id, run_id)
        return [
            _loads(x, "context_json", "detail_json")
            for x in self.db.query(
                "SELECT id, item_id, seq, phase, kind, status, role, provider_id, model, routing, subject_id, est_prompt_tokens, prompt_tokens, completion_tokens,"
                " context_json, detail_json, error, started_at, finished_at, length(output_text) AS output_chars FROM agent_steps WHERE run_id=? ORDER BY seq DESC"
                " LIMIT ?",
                (run_id, limit),
            )
        ]

    def step(self, user_id: str, run_id: str, step_id: str) -> dict[str, Any]:
        self.row(user_id, run_id)
        r = self.db.one("SELECT * FROM agent_steps WHERE id=? AND run_id=?", (step_id, run_id))
        if r is None:
            raise AgentError("step not found", 404)
        d = _loads(r, "context_json", "detail_json")
        if r["kind"] == "execute" and r["subject_id"]:
            e = self.db.one(
                "SELECT output, output_truncated, exit_code, status, error FROM executions WHERE id=?",
                (r["subject_id"],),
            )
            d["execution"] = dict(e) if e else None
        return d

    def proposed_text(self, user_id: str, run_id: str, path: str) -> dict[str, Any]:
        """The complete text of one file in the change that waits for a decision, so that the user can edit it."""
        run = self.row(user_id, run_id)
        a = self.db.one(
            "SELECT subject_id FROM agent_approvals WHERE run_id=? AND status='pending' AND kind='patch'", (run_id,)
        )
        for f in self._patch_files(run["copy_id"], a["subject_id"]) if a else []:
            if f["path"] == path and f["new_content"] is not None:
                return {"path": path, "content": f["new_content"]}
        raise AgentError("this file is not part of a change that waits for a decision", 404)

    def output(self, user_id: str, run_id: str) -> dict[str, Any]:
        """What the present or last test run printed, also while it still runs."""
        self.row(user_id, run_id)
        s = self.db.one(
            "SELECT s.id, s.status, s.started_at, s.finished_at, e.id AS exec_id, e.output, e.exit_code, e.status AS result"
            " FROM agent_steps s JOIN executions e ON e.id=s.subject_id WHERE s.run_id=? AND s.kind='execute' ORDER BY s.seq DESC LIMIT 1",
            (run_id,),
        )
        if s is None:
            return {"step_id": None, "output": "", "running": False}
        live = self.executions.live_output(s["exec_id"])
        return {
            "step_id": s["id"],
            "running": s["finished_at"] is None,
            "output": s["output"] if live is None else live,
            "exit_code": s["exit_code"],
            "status": s["result"],
            "started_at": s["started_at"],
            "finished_at": s["finished_at"],
        }

    def diff(self, user_id: str, run_id: str) -> dict[str, Any]:
        """All approved changes of a run against the project as it was when the run began."""
        run = self.row(user_id, run_id)
        if not run["copy_id"]:
            return {"files": [], "diff_text": ""}
        try:
            changes = self.engine.total_changes(run)
        except CopyError as exc:
            raise AgentError(exc.message, 409) from exc
        return {
            "files": [
                {
                    "path": c["path"],
                    "op": _op(c),
                    "lines": proposal.changed_lines(c["old"], c["new"]),
                    "diff": unified_diff(c["path"], c["old"], c["new"]),
                }
                for c in changes
            ],
            "diff_text": "".join(unified_diff(c["path"], c["old"], c["new"]) for c in changes),
            "drift": self.copies.drift(run, [c["path"] for c in changes]),
        }

    def report(self, user_id: str, run_id: str) -> str:
        run = self.get(user_id, run_id)
        try:
            changes = self.diff(user_id, run_id)
        except AgentError as exc:
            changes = {"files": [], "diff_text": "", "missing": exc.message}
        return report.markdown(
            run,
            self.steps(user_id, run_id, limit=2000),
            self.events(user_id, run_id, limit=2000),
            changes,
            [
                dict(x)
                for x in self.db.query("SELECT * FROM agent_approvals WHERE run_id=? ORDER BY created_at", (run_id,))
            ],
            spec_text=self.row(user_id, run_id)["spec_text"],
        )

    # -- creating -----------------------------------------------------------------------------------------------------
    def create(
        self,
        user_id: str,
        project: dict[str, Any],
        *,
        request: str,
        kind: str = "feature",
        title: str = "",
        spec: str = "",
        criteria: list[str] | None = None,
        restrictions: list[str] | None = None,
        files: list[str] | None = None,
        allowed_paths: list[str] | None = None,
        protected_paths: list[str] | None = None,
        test_command: str = "",
        roles: dict[str, dict[str, str]] | None = None,
        budget: dict[str, Any] | None = None,
        edit_format: str = "auto",
        skip_planning: bool = False,
        add_tests: bool = True,
        review: dict[str, Any] | None = None,
        strategy: str = "auto",
        plan: str = "auto",
        acceptance_tests: str = "auto",
        key: str = "",
        part_id: str = "",
    ) -> dict[str, Any]:
        """``key``: chosen by the caller for this one task. The same task with the same key (a repeated request) returns the run that exists.
        ``add_tests``: a plan of the model that has no tests gets a step that writes some. ``strategy``: auto, quick, standard or thorough;
        ``plan`` and ``acceptance_tests`` (tests from the task, before the change): auto, always or never.
        ``part_id``: the milestone of a longer specification that this run carries out (``roadmap.py``)."""
        if not self.settings.enabled:
            raise AgentError("coding agents are disabled on this server (agent.enabled = false)", 503)
        request = request.strip()
        if not request and not spec.strip():
            raise AgentError("describe the task or import a specification")
        if len(request) > MAX_REQUEST:
            raise AgentError(
                f"the task is longer than {MAX_REQUEST} characters; import it as a specification instead"
            )
        if len(spec) > MAX_SPEC:
            raise AgentError(f"the specification is longer than {MAX_SPEC} characters")
        if kind not in specs.KINDS or edit_format not in ("auto", "whole", "blocks"):
            raise AgentError("unknown kind of task or edit format")
        if strategy not in strategies.NAMES or plan not in strategies.SWITCH or acceptance_tests not in strategies.SWITCH:
            raise AgentError("unknown strategy, or a choice other than auto, always and never")
        roles = self.check_roles(project["classification"], roles or {}, need_default=True)
        try:
            limits = budgets.validate(budget, budgets.defaults(self.settings))
        except BudgetError as exc:
            raise AgentError(str(exc)) from exc
        if kind == "review":
            review = {**(review or {}), "enabled": True}
        opts = {
            "roles": roles,
            "restrictions": _texts(restrictions),
            "files": self._paths(files),
            "allowed_paths": self._patterns(allowed_paths),
            "protected_paths": self._patterns(protected_paths),
            "test_command": test_command.strip()[:2000],
            "edit_format": edit_format,
            "skip_planning": bool(skip_planning),
            "add_tests": bool(add_tests),
            "plan": "never" if skip_planning else plan,
            "acceptance_tests": acceptance_tests if add_tests else "never",
            "review": self._review_options(project["classification"], review, roles),
            **({"key": key} if key else {}),
        }
        if contains_secret("\n".join([request, spec, *_texts(criteria), *opts["restrictions"]])):
            opts["hidden_values"] = True  # shown to the user: models get the task without them
        if not request:
            request = f"Carry out the imported specification{f': {title}' if title else ''}."
        title = " ".join((title or request.splitlines()[0]).split())
        title = title if len(title) <= 120 else title[:118].rsplit(" ", 1)[0] + " …"  # ends with a whole word
        rid, t = new_id("ar_"), now()
        sha = hashlib.sha256(spec.encode()).hexdigest() if spec else ""
        points = extract(request, spec, _texts(criteria), opts["restrictions"], kind) if kind != "review" else []
        if part_id:
            if not self.roadmaps.has_part(user_id, project["id"], part_id):
                raise AgentError("milestone not found in this project", 404)
            rest = spec.find(roadmap.GENERAL)
            for f in points:  # what the document says elsewhere is not a point of this milestone, but its restrictions hold
                if 0 <= rest <= f.pos and f.source == "spec" and f.type not in ("restriction", "compatibility", "excluded"):
                    f.type, f.question = "context", ""
        with self._lock, self.db.tx() as c:
            known = key and c.execute(
                "SELECT id FROM agent_runs WHERE owner_id=? AND project_id=? AND request_text=? AND spec_sha256=?"
                " AND json_extract(options_json, '$.key')=?",
                (user_id, project["id"], request, sha, key),
            ).fetchone()
            if known:
                return self.get(user_id, known["id"])
            c.execute(
                "INSERT INTO agent_runs(id, owner_id, project_id, title, kind, classification, state, request_text, spec_text, spec_sha256, options_json,"
                " budget_json, created_at, updated_at, part_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    user_id,
                    project["id"],
                    title,
                    kind,
                    project["classification"],
                    S.CREATED,
                    request,
                    spec,
                    sha,
                    dumps(opts),
                    dumps(limits),
                    t,
                    t,
                    part_id or None,
                ),
            )
            for i, text in enumerate(_texts(criteria), 1):
                c.execute(
                    "INSERT INTO agent_criteria(id, run_id, seq, text, source) VALUES (?,?,?,?,'user')",
                    (new_id("ac_"), rid, i, text),
                )
            c.execute("UPDATE agent_runs SET strategy_json=? WHERE id=?", (dumps({"asked": strategy}), rid))
            self.engine.req.create({"id": rid}, points)
            event(c, rid, "created", title, actor="user", to_state=S.CREATED)
        audit(self.db, user_id, "agent_run_created", "agent_run", rid, project_id=project["id"], kind=kind)
        self.engine.wake()
        return self.get(user_id, rid)

    def check_roles(
        self, classification: str, roles: dict[str, dict[str, str]], *, need_default: bool
    ) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for role, want in roles.items():
            if role != "default" and role not in ROLE_NAMES:
                raise AgentError(f"unknown role {role!r}")
            if not want or not want.get("provider_id"):
                continue
            try:
                cand = self.providers.route(
                    classification, RoutingPolicy(provider_id=want["provider_id"], model=want.get("model") or None)
                )[0]
            except RoutingError as exc:
                raise AgentError(
                    f"{want['provider_id']} cannot be used for {classification} data: {exc.reasons.get(want['provider_id'], exc.message)}",
                    409,
                ) from exc
            if role == "reviewer" and cand.provider.deferred:
                raise AgentError(f"{want['provider_id']} is served by hand and cannot be used for a review")
            out[role] = {"provider_id": want["provider_id"], "model": cand.model}
        if need_default and "default" not in out:
            raise AgentError("choose a model for the run")
        return out

    def _review_options(
        self, classification: str, review: dict[str, Any] | None, roles: dict[str, Any]
    ) -> dict[str, Any]:
        if not review or not review.get("enabled"):
            return {"enabled": False}
        reviewers = []
        default = roles.get("reviewer") or roles["default"]
        for r in (review.get("reviewers") or [default])[:4]:
            reviewers.append(
                self.check_roles(
                    classification, {"reviewer": r if r.get("provider_id") else default}, need_default=False
                )["reviewer"]
            )
        return {"enabled": True, "reviewers": reviewers}

    @staticmethod
    def _paths(paths: list[str] | None) -> list[str]:
        out = []
        for p in _texts(paths, 200):
            try:
                out.append(safefs.normalize_rel(p))
            except safefs.PathError as exc:
                raise AgentError(f"invalid path {p!r}: {exc}") from exc
        return out

    @staticmethod
    def _patterns(patterns: list[str] | None) -> list[str]:
        given = _texts(patterns, 200)
        for p in given:
            if p.startswith("/") or ".." in p.split("/") or len(p) > 400 or p.count("*") > 6:
                raise AgentError(
                    f"invalid path pattern {p!r}: use paths inside the project, for example src/ or src/*.py"
                )
        return [t for p in given if (t := proposal.tidy_pattern(p))]

    # -- decisions ------------------------------------------------------------------------------------------------------
    def decide(
        self, user_id: str, run_id: str, approval_id: str, *, decision: str, digest: str, note: str = "", **opt: Any
    ) -> dict[str, Any]:
        with self._lock:
            run = self._current(user_id, run_id)
            a = self.db.one("SELECT * FROM agent_approvals WHERE id=? AND run_id=?", (approval_id, run_id))
            if a is None:
                raise AgentError("there is no such request", 404)
            if a["status"] != "pending":
                raise AgentError(f"this was already decided ({a['status']})", 409)
            if digest != a["digest"]:
                raise AgentError("what you saw is no longer current; reload the run and look again", 409)
            if run["state"] not in WAITING:
                raise AgentError(
                    "the run is paused; continue it first"
                    if run["state"] in STOPPED
                    else "the run is not waiting for a decision",
                    409,
                )
            if decision not in ("approve", "reject"):
                raise AgentError("decision must be approve or reject")
            note = redact(note.strip())[0][:4000]
            handler = {
                "plan": self._decide_plan,
                "patch": self._decide_patch,
                "execution": self._decide_execution,
                "final": self._decide_final,
            }[a["kind"]]
            try:
                try:
                    handler(run, dict(a), decision == "approve", user_id, note, opt)
                except Exception:
                    try:  # whatever went wrong: the decision is carried out completely, or asked for again
                        self._current(user_id, run_id)
                    except Exception:
                        log.exception("run %s will be brought in order later", run_id)
                    raise
            except StateConflict as exc:
                raise AgentError(exc.message, 409) from exc
            except (PatchError, WorkspaceError) as exc:
                raise AgentError(exc.message, exc.status) from exc
            except CopyError as exc:
                raise AgentError(exc.message, 409) from exc
        self.engine.wake()
        return self.get(user_id, run_id)

    def _close(self, a: dict[str, Any], approved: bool, user_id: str, note: str, **data: Any) -> None:
        cur = self.db.execute(
            "UPDATE agent_approvals SET status=?, decided_by=?, decided_at=?, note=?, data_json=? WHERE id=? AND status='pending'",
            (
                "approved" if approved else "rejected",
                user_id,
                now(),
                note,
                dumps({**loads(a["data_json"], {}), **data}),
                a["id"],
            ),
        )
        if cur.rowcount != 1:
            raise StateConflict("this was already decided")
        audit(
            self.db,
            user_id,
            f"agent_{a['kind']}_{'approved' if approved else 'rejected'}",
            "agent_run",
            a["run_id"],
            approval=a["id"],
            digest=a["digest"][:16],
        )

    def _say(self, run: dict[str, Any], text: str, *, item_id: str | None = None, status: str = "open") -> None:
        if text:
            self.engine.note(run, "decision", "user", text, item_id=item_id, status=status)

    def _decide_plan(
        self, run: dict[str, Any], a: dict[str, Any], ok: bool, user_id: str, note: str, opt: dict[str, Any]
    ) -> None:
        opts = loads(run["options_json"], {})
        for nid, text in (opt.get("answers") or {}).items():
            self._answer(run, nid, str(text))
        if not ok:
            other = opt.get("strategy") or ""
            if other and other not in strategies.NAMES:
                raise AgentError("unknown strategy")
            if not note and not opt.get("answers") and not other:
                raise AgentError("say what should be different, or cancel the run")
            with self.db.tx():
                self._close(a, False, user_id, note)
                self._say(run, note, status="plan")
                if other:  # the facts are counted again; what was switched off for this run stays off
                    self.engine.set_strategy(run, {"asked": other})
                if note or opt.get("answers"):
                    opts["skip_planning"], opts["plan"] = False, "always"
                    how = loads(run["strategy_json"], {})
                    if "plan" in how:
                        self.engine.set_strategy(run, {**how, "plan": True})
                self.db.execute("UPDATE agent_runs SET options_json=? WHERE id=?", (dumps(opts), run["id"]))
                transition(self.db, run, S.PLANNING, actor="user", reason="a different plan was asked for" if note or not other else f"{other} instead")
            return
        plan = loads(run["plan_json"], {})
        if opt.get("steps") is not None:
            plan = self.engine._assign(run, {**plan, "steps": self._own_steps(opt["steps"], plan.get("steps", [])), "edited_by_user": True})
        open_questions = self.db.query(
            "SELECT text FROM agent_notes WHERE run_id=? AND kind='question' AND answer='' AND status='open'",
            (run["id"],),
        )
        if open_questions and not opt.get("ignore_questions"):
            raise AgentError(
                f"answer the open question first, or approve without an answer: {open_questions[0]['text'][:300]}",
                409,
            )
        command = (
            str(opt["command"]).strip()[:2000]
            if opt.get("command") is not None
            else loads(a["data_json"], {}).get("command", "")
        )
        baseline = bool(opt.get("run_baseline"))
        if baseline and not command:
            raise AgentError("enter the command that runs the tests")
        if baseline and not self.executions.enabled:
            raise AgentError("running commands is disabled on this server", 409)
        accepted = _texts(opt["criteria"]) if opt.get("criteria") is not None else plan.get("acceptance", [])
        content = self.copies.fingerprint(run) if baseline else ""
        with self.db.tx() as c:
            self._close(a, True, user_id, note, command=command, run_baseline=baseline)
            self._say(run, note)
            # An offered command that was cleared stays away; where none was offered, a later step may bring the first tests.
            opts["test_command"], opts["no_command"] = command, not command and bool(loads(a["data_json"], {}).get("command"))
            c.execute(
                "UPDATE agent_runs SET options_json=?, plan_json=? WHERE id=?", (dumps(opts), dumps(plan), run["id"])
            )
            c.execute("DELETE FROM agent_items WHERE run_id=?", (run["id"],))
            if (how := loads(run["strategy_json"], {})).get("tests", "none") != "none" and not any(s["kind"] == "acceptance" for s in plan["steps"]):
                self.engine.set_strategy(run, {**how, "tests": "none"})  # the user took this step out
            t = now()
            for i, s in enumerate(plan["steps"], 1):
                role = {"tests": "test_author", "docs": "documenter", "acceptance": "acceptance_author"}.get(s["kind"], "implementer")
                c.execute(
                    "INSERT INTO agent_items(id, run_id, seq, key, title, description, role, files_json, covers_json, depends_json, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        new_id("ai_"),
                        run["id"],
                        i,
                        str(i),
                        s["title"],
                        s["description"],
                        role,
                        dumps(s["files"]),
                        dumps(s.get("covers", [])),
                        dumps([str(d) for d in s["depends_on"]]),
                        t,
                        t,
                    ),
                )
            n = c.execute("SELECT COALESCE(MAX(seq),0) FROM agent_criteria WHERE run_id=?", (run["id"],)).fetchone()[
                0
            ]
            have = {r[0] for r in c.execute("SELECT text FROM agent_criteria WHERE run_id=?", (run["id"],))}
            for text in accepted:
                if text not in have:
                    n += 1
                    c.execute(
                        "INSERT INTO agent_criteria(id, run_id, seq, text, source) VALUES (?,?,?,?,'model')",
                        (new_id("ac_"), run["id"], n, text),
                    )
            if baseline:
                self._start_command(run, a, command, "baseline", user_id, content)
            else:
                transition(self.db, run, S.READY, actor="user", reason="plan approved")

    @staticmethod
    def _own_steps(steps: list[dict[str, Any]], proposed: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Steps as a person edited them. The step for tests from the task belongs to the application: it can only stay or go."""
        out = []
        first = next((s for s in proposed or [] if s["kind"] == "acceptance"), None)
        for i, s in enumerate(steps[:20], 1):
            title, text = str(s.get("title", "")).strip()[:200], str(s.get("description", "")).strip()[:6000]
            deps = [d for d in s.get("depends_on", []) if isinstance(d, int) and 0 < d < i]
            if not title:
                raise AgentError(f"step {i} needs a title")
            if s.get("kind") == "acceptance" and first is not None and i == 1:
                out.append(first)
                continue
            if s.get("kind", "code") not in ("code", "tests", "docs"):
                raise AgentError(f"step {i}: unknown kind")
            out.append(
                {
                    "title": title,
                    "description": text,
                    "kind": s.get("kind", "code"),
                    "files": AgentService._paths(s.get("files")),
                    "covers": _texts(s.get("covers")),
                    "depends_on": deps,
                }
            )
        if not [s for s in out if s["kind"] != "acceptance"]:
            raise AgentError("a plan needs at least one step")
        return out

    def _answer(self, run: dict[str, Any], note_id: str, text: str) -> None:
        if text.strip():
            self.db.execute(
                "UPDATE agent_notes SET answer=?, status='answered', updated_at=? WHERE id=? AND run_id=? AND kind='question'",
                (redact(text.strip())[0][:4000], now(), note_id, run["id"]),
            )

    def _start_command(
        self, run: dict[str, Any], a: dict[str, Any], command: str, purpose: str, user_id: str, fp: str
    ) -> None:
        """The person approved this command for the present content of the working copy. ``fp``: its fingerprint, worked out
        before the transaction because all files are read for it."""
        if a["kind"] != "execution":
            self.db.execute(
                "INSERT INTO agent_approvals(id, run_id, item_id, kind, digest, status, data_json, decided_by, decided_at, created_at)"
                " VALUES (?,?,?,'execution',?,'approved',?,?,?,?)",
                (
                    new_id("aa_"),
                    run["id"],
                    run["item_id"],
                    _digest(f"{command}\0{fp}"),
                    dumps({"command": command, "purpose": purpose, "with": a["id"], "also_without": bool(loads(a["data_json"], {}).get("also_without"))}),
                    user_id,
                    now(),
                    now(),
                ),
            )
        more = {"without": True} if loads(a["data_json"], {}).get("also_without") and purpose in ("step", "final") else {}
        self.engine.set_work(
            run, command=command, purpose=purpose, fingerprint=fp, approved_by=user_id, item_id=run["item_id"], **more
        )
        transition(self.db, run, S.TESTING, actor="user", reason=f"running: {command}"[:300])

    def _patch_files(self, project_id: str, patch_id: str) -> list[dict[str, Any]]:
        return loads(
            self.db.scalar("SELECT files_json FROM patches WHERE id=? AND project_id=?", (patch_id, project_id)), []
        )

    def _decide_patch(
        self, run: dict[str, Any], a: dict[str, Any], ok: bool, user_id: str, note: str, opt: dict[str, Any]
    ) -> None:
        copy, data, pid = run["copy_id"], loads(a["data_json"], {}), a["subject_id"]
        patch = self.patches.get(copy, pid)
        if self.engine.seal(run["id"], _digest(patch["diff_text"])) != a["digest"] or patch["status"] != "proposed":
            raise AgentError("the proposed change is no longer current; reload the run", 409)
        item = self.engine._item(run)
        if not ok and opt.get("leave_out") and item["role"] == "acceptance_author":
            with self.db.tx() as c:
                self._close(a, False, user_id, note)
                self.patches.reject(copy, pid, user_id)
                self._say(run, note or "Goes on without tests from the task.", item_id=item["id"])
                self._undo_step(run, item["id"], user_id)  # an earlier version may be in the working copy already
                c.execute("UPDATE agent_items SET status='skipped', updated_at=? WHERE id=?", (now(), item["id"]))
                transition(self.db, run, S.READY, actor="user", reason="without tests from the task", item_id=None)
            return
        if not ok and data.get("aside"):  # a yes or no question: there is nothing to do better
            with self.db.tx() as c:
                self._close(a, False, user_id, note)
                self.patches.reject(copy, pid, user_id)
                if note:  # said about a test before the change, it is meant for whoever writes the change
                    self._say(run, note, item_id=None if item["role"] == "acceptance_author" else item["id"])
                for f in self._patch_files(copy, pid):  # a person has looked at them: they count as right
                    self.engine.evidence.mark_given(run["id"], f["path"], set(data.get("renewed") or []), "person")
                if item["role"] != "acceptance_author":  # there is a change already, and it has to make them pass
                    if self.engine.may_correct(run, item, "the tests stay as they are"):
                        c.execute("UPDATE agent_items SET repairs=repairs+1, status='active', updated_at=? WHERE id=?", (now(), item["id"]))
                        transition(self.db, run, S.REPAIRING, actor="user", reason="the tests stay, so the program has to change")
                    return
                c.execute("UPDATE agent_items SET status='verified', updated_at=? WHERE id=?", (now(), item["id"]))
                transition(self.db, run, S.READY, actor="user", reason="the tests stay as they are", item_id=None)
            return
        if not ok:
            if not note:
                raise AgentError("say what should be different, so that the next proposal can be better")
            with self.db.tx():
                self._close(a, False, user_id, note)
                self.patches.reject(copy, pid, user_id)
                self._say(run, note, item_id=item["id"])
                verdict = loads(item["evidence_json"], {}).get("verdict")
                if data.get("recheck") and verdict:  # the test stays, so the program has to change: that is one more correction
                    if not self.engine.may_correct(run, item, "the corrected test was not accepted"):
                        return
                    self.db.execute("UPDATE agent_items SET repairs=repairs+1, status='active', updated_at=? WHERE id=?", (now(), item["id"]))
                transition(
                    self.db,
                    run,
                    S.REPAIRING if verdict and not verdict.get("passed") else S.GENERATING,
                    actor="user",
                    reason="a different change was asked for",
                )
            return
        must = {w["code"] for w in data.get("warnings", [])} & MUST_CONFIRM
        if must and not opt.get("acknowledge"):
            raise AgentError("confirm that you have seen the warnings", 409)
        run_tests, command = bool(opt.get("run_tests")), str(opt.get("command") or "").strip()
        if run_tests:
            if not self.executions.enabled:
                raise AgentError("running commands is disabled on this server", 409)
            if not command:
                raise AgentError("enter the command that runs the tests")
        shown, said = pid, []
        files = {f["path"]: f["new_content"] for f in self._patch_files(copy, pid)}
        chosen, own = opt.get("paths"), opt.get("edits") or {}
        if chosen is not None or own:
            keep = {p: files[p] for p in (chosen if chosen is not None else files) if p in files}
            if unknown := (set(chosen or []) | set(own)) - set(files):
                raise AgentError(f"not part of this change: {', '.join(sorted(unknown))}")
            # A text field of a browser has no Windows line ends; the file keeps those it has.
            keep.update({p: proposal.line_ends(files[p] or "", str(t)) for p, t in own.items() if p in keep})
            if not keep:
                raise AgentError("choose at least one file, or reject the change")
            for p, text in keep.items():
                if text is not None and len(text.encode()) > MAX_EDIT_BYTES:
                    raise AgentError(f"{p} is too large")
            left = sorted(set(files) - set(keep))
            new = self.patches.propose(
                copy,
                keep,
                title=patch["title"],
                description=patch["description"],
                origin="agent" if not own else "user",
                created_by=user_id,
            )
            pid = new["id"]
            if left:
                said.append(f"Of the last change, {', '.join(left)} was not accepted.")
            if own:
                said.append(f"The user edited {', '.join(sorted(own))} before accepting the change.")
        self.engine.remember_original(run, [f["path"] for f in self._patch_files(copy, pid)])
        work = {
            "applying": pid,
            "approval_id": a["id"],
            "run_tests": run_tests,
            "command": command,
            "user_id": user_id,
        }
        with self.db.tx() as c:
            if pid != shown:
                self.patches.reject(copy, shown, user_id)
                c.execute(
                    "UPDATE agent_approvals SET subject_id=?, digest=? WHERE id=?",
                    (pid, self.engine.seal(run["id"], _digest(self.patches.get(copy, pid)["diff_text"])), a["id"]),
                )
            for text in (*said, note):
                self._say(run, text, item_id=item["id"])
            self._close(a, True, user_id, note, run_tests=run_tests, command=command, own=sorted(own), own_tests={p: acceptance.changed(files[p] or "", str(t)) for p, t in own.items() if p.endswith(".py")})
            self.engine.set_work(run, **work)
        step = self.engine.begin(run, "apply", subject_id=pid)
        try:
            self.patches.apply(copy, pid, user_id)
        except PatchError as exc:
            self.engine.end(step, "failed", error=exc.message)
            raise
        self.engine.end(step, "done")
        self._after_patch(run, work)

    def _after_patch(self, run: dict[str, Any], work: dict[str, Any]) -> None:
        """The change is in the working copy: test it now, or leave that to the user."""
        a = self.db.one("SELECT * FROM agent_approvals WHERE id=?", (work["approval_id"],))
        opts, result = loads(run["options_json"], {}), self.engine.forget_tests(run, loads(run["result_json"], {}))
        if work["command"]:
            opts["test_command"], opts["no_command"] = work["command"], False
        content = self.copies.fingerprint(run) if work["run_tests"] else ""
        data = loads(a["data_json"], {})
        with self.db.tx() as c:
            self._register_tests(run, a["subject_id"], data)
            c.execute(
                "UPDATE agent_runs SET result_json=?, options_json=?, work_json='{}' WHERE id=?",
                (dumps(result), dumps(opts), run["id"]),
            )
            run["result_json"], run["options_json"] = dumps(result), dumps(opts)
            if run["state"] in STOPPED:
                transition(self.db, run, S.READY, reason="the approved change was applied")
            elif work["run_tests"]:
                purpose = "acceptance" if data.get("role") == "acceptance_author" else "step"
                self._start_command(run, dict(a), work["command"], purpose, work["user_id"], content)
            else:
                c.execute(
                    "UPDATE agent_items SET status='unverified', updated_at=? WHERE id=?", (now(), run["item_id"])
                )
                transition(
                    self.db, run, S.READY, actor="user", reason="change accepted without running tests", item_id=None
                )

    def _register_tests(self, run: dict[str, Any], patch_id: str, data: dict[str, Any], files: list[dict[str, Any]] | None = None) -> None:
        """Tests that name a point of the task (test_r2_...) are remembered with where they come from."""
        if not self.engine.req.rows(run["id"]):
            return
        approved = self.engine.evidence.protected(run["id"])
        revs, now_ = data.get("revs"), {r["key"]: r["rev"] for r in self.engine.req.rows(run["id"])}
        for f in files if files is not None else self._patch_files(run["copy_id"], patch_id):
            p = f["path"]
            if role_of(p, language_of(p)) != "test" and p not in approved:
                continue
            author = data.get("role") == "acceptance_author"
            text = self.briefing.text_of(run["copy_id"], p)
            renewed = set(data["renewed"]) if data.get("renewed") else {"*"} if author else set()
            self.engine.evidence.register(
                run,
                p,
                text,
                origin="acceptance" if author or data.get("recheck") else "change",
                provider_id=data.get("provider_id"),
                model=data.get("model"),
                revs=now_ if p in data.get("own", []) else revs,  # what a person wrote now is for the wording of now
                renewed=renewed,
            )
            self.engine.evidence.mark_given(run["id"], p, set(data.get("examples") or []), "example")
            self.engine.evidence.mark_given(run["id"], p, set(data.get("own_tests", {}).get(p, [])), "person")
        self.engine.evidence.refresh_named(run["id"], lambda path: self.briefing.text_of(run["copy_id"], path))

    def _decide_execution(
        self, run: dict[str, Any], a: dict[str, Any], ok: bool, user_id: str, note: str, opt: dict[str, Any]
    ) -> None:
        data = loads(a["data_json"], {})
        if not ok:
            content = self.copies.fingerprint(run)
            with self.db.tx() as c:
                self._close(a, False, user_id, note)
                result = loads(run["result_json"], {})
                if data["purpose"] == "final" and result.get("tested_content") != content:
                    result["tests_skipped"] = True
                    c.execute("UPDATE agent_runs SET result_json=? WHERE id=?", (dumps(result), run["id"]))
                elif run["item_id"] and data["purpose"] != "counter":
                    c.execute(
                        "UPDATE agent_items SET status='unverified', updated_at=? WHERE id=?", (now(), run["item_id"])
                    )
                transition(self.db, run, S.READY, actor="user", reason="not run, as you decided", item_id=None)
            return
        if not self.executions.enabled:
            raise AgentError("running commands is disabled on this server", 409)
        command = str(opt.get("command") or data["command"]).strip()
        content = self.copies.fingerprint(run)
        if _digest(f"{data['command']}\0{content}") != a["digest"]:
            raise AgentError("the files changed since this was asked; reload the run", 409)
        with self.db.tx():
            self._close(a, True, user_id, note, command=command)
            opts = loads(run["options_json"], {})
            opts["test_command"], opts["no_command"] = command, False
            self.db.execute("UPDATE agent_runs SET options_json=? WHERE id=?", (dumps(opts), run["id"]))
            self._start_command(run, a, command, data["purpose"], user_id, content)

    def _decide_final(
        self, run: dict[str, Any], a: dict[str, Any], ok: bool, user_id: str, note: str, opt: dict[str, Any]
    ) -> None:
        if not ok and opt.get("run_tests"):  # nothing is decided yet: the person wants to see the tests of exactly these files
            if not self.executions.enabled:
                raise AgentError("running commands is disabled on this server", 409)
            command = str(opt.get("command") or "").strip() or self.engine.command_of(loads(run["options_json"], {}))
            if not command:
                raise AgentError("enter the command that runs the tests")
            self.engine.ask_to_run(run, command, "final", reason="you asked for another run of the tests")
            return
        if not ok:  # one more step with what is still missing
            if not note:
                raise AgentError("say what is still missing or wrong")
            table = self.requirements(run)["requirements"]
            missing = [r["key"] for r in table if r["state"] not in (*evidence.SHOWN, *evidence.ASIDE)]
            with self.db.tx() as c:
                self._close(a, False, user_id, note)
                n = c.execute(
                    "SELECT COALESCE(MAX(seq),0)+1 FROM agent_items WHERE run_id=?", (run["id"],)
                ).fetchone()[0]
                files = [f["path"] for f in loads(a["data_json"], {}).get("files", [])]
                from_task = self.engine.evidence.from_task(run["id"])
                c.execute(
                    "INSERT INTO agent_items(id, run_id, seq, key, title, description, role, files_json, covers_json, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        new_id("ai_"),
                        run["id"],
                        n,
                        str(n),
                        " ".join(note.split())[:100],
                        note,
                        "implementer",
                        dumps([p for p in files if p not in from_task]),
                        dumps(missing),
                        now(),
                        now(),
                    ),
                )
                transition(self.db, run, S.READY, actor="user", reason="more changes were asked for", item_id=None)
            return
        changes = self.engine.total_changes(run)
        if self.engine.seal(run["id"], self.engine.digest_of(changes)) != a["digest"]:
            raise AgentError("the result changed since it was shown; reload the run", 409)
        completion = self.requirements(run)["completion"] or {}
        if completion.get("level") == "failed" and not opt.get("acknowledge"):
            raise AgentError(f"confirm that you want to accept it although: {completion['text']}", 409)

        def changed_by_you(paths: list[str]) -> AgentError:
            return AgentError(
                f"you changed these files in the project since the run began: {', '.join(paths[:10])}. Take over your changes into the run first;"
                " nothing was overwritten",
                409,
            )

        if changes and not opt.get("propose_only") and self.ws.read_only(run["project_id"]):
            raise AgentError("this project is set to read only. Switch that off, or keep the result as a proposal", 409)
        if drift := self.copies.drift(run, [c["path"] for c in changes]):
            raise changed_by_you(drift)
        for cid in opt.get("criteria_met") or []:
            self.db.execute(
                "UPDATE agent_criteria SET status='confirmed', evidence='confirmed by the user' WHERE id=? AND run_id=?",
                (cid, run["id"]),
            )
        work: dict[str, Any] = {
            "final": True,
            "approval_id": a["id"],
            "applying": "",
            "user_id": user_id,
            "note": note,
        }
        if not changes:
            self._after_final(run, work, closing=lambda: self._close(a, True, user_id, note))
            return
        patch = self.patches.propose(
            run["project_id"],
            {c["path"]: c["new"] for c in changes},
            title=run["title"],
            description=f"Result of agent run {run['id']}.",
            origin="agent",
            created_by=user_id,
        )
        # The patch was made from the files as they were a moment ago. One that was saved after the comparison above shows here.
        base = {c["path"]: c["base_sha256"] for c in changes}
        if late := [f["path"] for f in patch["files"] if f["base_sha256"] != base[f["path"]]]:
            self.patches.reject(run["project_id"], patch["id"], user_id)
            raise changed_by_you(late)
        work["applying"] = patch["id"]
        if opt.get("propose_only"):
            self._after_final(
                run,
                {**work, "propose_only": True},
                closing=lambda: self._close(a, True, user_id, note, patch_id=patch["id"], propose_only=True),
            )
            return
        with self.db.tx():
            self._close(a, True, user_id, note, patch_id=patch["id"])
            self.engine.set_work(run, **work)
        try:
            self.patches.apply(run["project_id"], patch["id"], user_id)
        except PatchError as exc:
            # If files could not be put back, the message names them.
            raise AgentError(exc.message + (". The project was not changed" if exc.whole else ""), exc.status) from exc
        self._after_final(run, work)

    def _after_final(
        self, run: dict[str, Any], work: dict[str, Any], closing: Callable[[], None] | None = None
    ) -> None:
        result = loads(run["result_json"], {})
        result["patch_id"] = work["applying"]
        result["applied"] = bool(work["applying"]) and not work.get("propose_only")
        said, changed = self.requirements(run), self.engine.changed_paths(run)
        if completion := said["completion"]:
            result["completion"] = evidence.short(completion)
        if run["state"] in STOPPED:
            run = self.engine.load(run["id"]) or run
        with self.db.tx() as c:
            if closing is not None:
                closing()
            c.execute("UPDATE agent_runs SET result_json=?, work_json='{}' WHERE id=?", (dumps(result), run["id"]))
            why = (
                "no files were changed"
                if not work["applying"]
                else "proposed as a patch in the project"
                if work.get("propose_only")
                else "applied to the project"
            )
            if run["state"] in STOPPED:
                transition(self.db, run, State(run["return_state"]), reason="continued after a restart")
            transition(self.db, run, S.COMPLETED, actor="user", reason=why)
        self.engine.close(run["id"])
        try:
            self._remember(run, result, said["requirements"], changed)
        except Exception:  # memory is a convenience; it must never undo a finished run
            log.exception("could not write the project memory of run %s", run["id"])

    def _remember(self, run: dict[str, Any], result: dict[str, Any], table: list[dict[str, Any]], changed: list[str]) -> None:
        pid = run["project_id"]
        tests = report.outcome(result)
        self.memory.add(
            pid, "history", f"{run['title']} ({tests['tests_text']})", "observed", run_id=run["id"], created_by="app"
        )
        last = testing.Result.from_dict(result.get("last_result"))
        if last is not None and last.ok:
            # Valid until the file that sets up the tests changes.
            setup = next(
                (p for p in ("pyproject.toml", "pytest.ini", "setup.cfg", "package.json", "Makefile", "go.mod", "Cargo.toml")
                 if self.briefing.text_of(pid, p) is not None), "",
            )
            self.memory.add(
                pid,
                "command",
                TESTS_RUN_WITH + last.command,
                "verified",
                run_id=run["id"],
                created_by="app",
                source_path=setup,
                source_sha256=(self.ws.current_hash(pid, setup) or "") if setup else "",
            )
        for r in self.db.query(
            "SELECT text FROM agent_notes WHERE run_id=? AND kind='failed_attempt' ORDER BY created_at LIMIT 5",
            (run["id"],),
        ):
            self.memory.add(pid, "failed", r["text"][:600], "observed", run_id=run["id"], created_by="app")
        if result.get("applied"):
            self._remember_requirements(run, table, [p for p in changed if role_of(p, language_of(p)) == "source"])

    def _remember_requirements(self, run: dict[str, Any], table: list[dict[str, Any]], changed: list[str]) -> None:
        """What a person decided about the task, and what the tests showed: the latter only as long as the file that does it is the same."""
        pid = run["project_id"]
        steps = {i["seq"]: loads(i["files_json"], []) for i in self.db.query("SELECT seq, files_json FROM agent_items WHERE run_id=?", (run["id"],))}
        for r in table:
            if r["answer"]:
                self.memory.add(pid, "decision", f"{r['question']} {r['answer']}"[:MAX_TEXT], "user", run_id=run["id"], created_by="app")
            elif r["source"] == "user" and r["type"] != "restriction":
                self.memory.add(pid, "decision", r["text"][:MAX_TEXT], "user", run_id=run["id"], created_by="app")
        shown = [r for r in table if r["state"] == "verified" and r["type"] in TESTABLE and r["source"] != "user" and not r["answer"]]
        for r in shown[:8]:
            of = {p for n in r["steps"] for p in steps.get(n, []) if p in changed} or set(changed)
            if len(of) == 1 and (sha := self.ws.current_hash(pid, path := next(iter(of)))):
                self.memory.add(
                    pid, "requirement", f"{path}: {r['text']}"[:600], "verified", run_id=run["id"], created_by="app", source_path=path, source_sha256=sha
                )

    # -- stopping and continuing ------------------------------------------------------------------------------------------
    def pause(self, user_id: str, run_id: str, *, immediately: bool = False) -> dict[str, Any]:
        with self._lock:
            run = self._current(user_id, run_id)
            if run["state"] in TERMINAL:
                raise AgentError("the run is finished", 409)
            if run["state"] in WAITING or (run["state"] in ACTIVE and run_id not in self.engine._running):
                try:
                    transition(self.db, run, S.PAUSED, actor="user", code="paused", reason="paused as you asked")
                except StateConflict as exc:
                    raise AgentError(exc.message, 409) from exc
            elif run["state"] in ACTIVE:
                self.db.execute("UPDATE agent_runs SET pause_requested=1 WHERE id=?", (run_id,))
                event(
                    self.db,
                    run_id,
                    "pause_requested",
                    "stops now" if immediately else "stops after the current operation",
                    actor="user",
                )
                if immediately:
                    self.engine.interrupt(run_id)
        self.engine.wake()
        return self.get(user_id, run_id)

    def cancel(self, user_id: str, run_id: str) -> dict[str, Any]:
        with self._lock:
            for _ in range(5):  # the engine may change the state at the same moment
                run = self._current(user_id, run_id, ending=True)
                if run["state"] in TERMINAL:
                    break
                try:
                    with self.db.tx() as c:
                        transition(self.db, run, S.CANCELLED, actor="user", reason="cancelled by you")
                        c.execute(
                            "UPDATE agent_approvals SET status='superseded' WHERE run_id=? AND status='pending'",
                            (run_id,),
                        )
                    audit(self.db, user_id, "agent_run_cancelled", "agent_run", run_id)
                    break
                except StateConflict:
                    continue
            else:
                raise AgentError("the run is changing too quickly; try again", 409)
        self.engine.interrupt(run_id)
        if self.engine.review is not None:
            self.engine.review.cancel(run)
        self.engine.close(run_id)
        self.engine.wake()
        return self.get(user_id, run_id)

    def resume(
        self,
        user_id: str,
        run_id: str,
        *,
        action: str = "continue",
        budget: dict[str, Any] | None = None,
        roles: dict[str, dict[str, str]] | None = None,
        note: str = "",
        answers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Continue a stopped run. ``action``: continue | accept (keep a step although its tests fail) | skip (leave the step out)."""
        if action not in ("continue", "accept", "skip"):
            raise AgentError("unknown action")
        with self._lock:
            run = self._current(user_id, run_id)
            if run["state"] in ACTIVE and run["pause_requested"]:
                self.db.execute("UPDATE agent_runs SET pause_requested=0 WHERE id=?", (run_id,))
                return self.get(user_id, run_id)
            if run["state"] not in STOPPED:
                raise AgentError("the run is not stopped", 409)
            code, back = run["reason_code"], State(run["return_state"] or S.READY)
            if action != "continue" and not (run["item_id"] and code in LEAVE_STEP):
                raise AgentError(f"there is no step to {action} at the moment; continue the run or decide what it asks", 409)
            try:
                limits = budgets.validate(budget, loads(run["budget_json"], {}))
            except BudgetError as exc:
                raise AgentError(str(exc)) from exc
            opts = loads(run["options_json"], {})
            if roles:
                cls = self.db.scalar("SELECT classification FROM projects WHERE id=?", (run["project_id"],))
                # A role that is sent without a provider is given back to the model for everything.
                kept = {k: v for k, v in opts["roles"].items() if k == "default" or k not in roles}
                opts["roles"] = {**kept, **self.check_roles(cls, roles, need_default=False)}
            if code == "budget" and (why := self.meter.exhausted(limits, self.meter.usage(run_id))):
                raise AgentError(f"{why}; raise it to continue", 409)
            for nid, text in (answers or {}).items():
                self._answer(run, nid, text)
            item = self.db.one("SELECT * FROM agent_items WHERE id=?", (run["item_id"],)) if run["item_id"] else None
            if code == "question" and action == "continue":
                unanswered = self.db.one(
                    "SELECT id FROM agent_notes WHERE run_id=? AND item_id IS ? AND kind='question' AND answer='' AND status='open' ORDER BY created_at DESC",
                    (run_id, run["item_id"]),
                )
                if unanswered and note:
                    self._answer(run, unanswered["id"], note)
                    note = ""
                elif unanswered:
                    raise AgentError("answer the question to continue, or skip this step", 409)
            to = back
            if action == "skip" and item is not None:
                self._undo_step(run, item["id"], user_id)
            with self.db.tx() as c:
                if note:
                    self._say(run, note.strip()[:4000], item_id=run["item_id"])
                if action != "continue":
                    if item is None:
                        raise AgentError("there is no step to " + action, 409)
                    ev = loads(item["evidence_json"], {})
                    if action == "accept":
                        ev["accepted_by_user"] = True
                    c.execute(
                        "UPDATE agent_items SET status=?, evidence_json=?, updated_at=? WHERE id=?",
                        ("unverified" if action == "accept" else "skipped", dumps(ev), now(), item["id"]),
                    )
                    to = S.READY
                elif code in ("repair_limit", "no_progress", "no_change") and item is not None and back != S.GENERATING:
                    limits["max_repairs"] = max(limits["max_repairs"], item["repairs"] + 1)
                    c.execute(
                        "UPDATE agent_items SET repairs=repairs+1, status='active', updated_at=? WHERE id=?",
                        (now(), item["id"]),
                    )
                    to = S.REPAIRING
                c.execute(
                    "UPDATE agent_runs SET budget_json=?, options_json=? WHERE id=?",
                    (dumps(limits), dumps(opts), run_id),
                )
                run.update(budget_json=dumps(limits), options_json=dumps(opts))
                if code in ("execution_failed", "environment") and action == "continue":
                    last = self.db.one(
                        "SELECT data_json FROM agent_approvals WHERE run_id=? AND kind='execution' AND status='approved' ORDER BY created_at DESC LIMIT 1",
                        (run_id,),
                    )
                    d = loads(last["data_json"], {}) if last else {}
                    self.engine.ask_to_run(
                        run,
                        d.get("command") or self.engine.command_of(opts),
                        d.get("purpose", "step"),
                        reason="the last attempt gave no result",
                    )
                else:
                    transition(
                        self.db,
                        run,
                        to,
                        actor="user",
                        reason={"accept": "kept although the tests fail", "skip": "this step is left out"}.get(
                            action, "continued"
                        ),
                        item_id=None if to == S.READY else "",
                    )
        self.engine.wake()
        return self.get(user_id, run_id)

    def _undo_step(self, run: dict[str, Any], item_id: str, user_id: str) -> None:
        """A step that is left out leaves nothing behind: its accepted changes are taken back in the working copy, last one first."""
        for r in self.db.query(
            "SELECT p.id FROM patches p JOIN agent_approvals a ON a.subject_id=p.id WHERE a.item_id=? AND a.kind='patch'"
            " AND p.project_id=? AND p.status='applied' ORDER BY p.decided_at DESC, p.rowid DESC",
            (item_id, run["copy_id"]),
        ):
            files = self._patch_files(run["copy_id"], r["id"])
            try:
                self.patches.revert(run["copy_id"], r["id"], user_id)
            except PatchError as exc:
                raise AgentError(f"the changes of this step cannot be taken back: {exc.message}", exc.status) from exc
            self._register_tests(run, r["id"], {}, files)
        item = self.db.one("SELECT role, files_json FROM agent_items WHERE id=?", (item_id,))
        before = testing.Result.from_dict(loads(run["baseline_json"], {}))
        if item is not None and item["role"] == "acceptance_author" and before is not None:
            before = testing.without_files(before, set(loads(item["files_json"], [])))
            run["baseline_json"] = dumps(before.to_dict())
            self.db.execute("UPDATE agent_runs SET baseline_json=? WHERE id=?", (run["baseline_json"], run["id"]))
        self.engine.set_result(run, self.engine.forget_tests(run, loads(run["result_json"], {})))

    def notebook_answered(self, user_id: str, job_id: str) -> str | None:
        """The result of a job was imported. If a run waits for exactly this, it goes on. Returns the run's id."""
        r = self.db.one(
            "SELECT r.id FROM agent_steps s JOIN agent_runs r ON r.id=s.run_id WHERE s.subject_id=? AND s.status='waiting'"
            " AND r.owner_id=? AND r.state='BLOCKED' AND r.reason_code='notebook'",
            (job_id, user_id),
        )
        if r is None:
            return None
        self.resume(user_id, r["id"])
        return str(r["id"])

    def take_over(self, user_id: str, run_id: str) -> dict[str, Any]:
        """Bring files that the user changed in the project since the run began into the working copy, keeping both sides."""
        with self._lock:
            run = self._current(user_id, run_id)
            a = self.db.one("SELECT kind, data_json FROM agent_approvals WHERE run_id=? AND status='pending'", (run_id,))
            last = a is not None and (a["kind"] == "final" or loads(a["data_json"], {}).get("purpose") == "final")
            if run["state"] not in (S.AWAITING_FINAL_APPROVAL, S.AWAITING_EXECUTION_APPROVAL) or not last:
                raise AgentError("this is possible when the run is waiting for the final decision", 409)
            try:
                mine = {c["path"]: c for c in self.engine.total_changes(run)}
            except CopyError as exc:
                raise AgentError(exc.message, 409) from exc
            merging: dict[str, dict[str, Any]] = {}
            conflicts, odd = [], []
            for p in sorted({*self.copies.drift(run), *self.copies.drift(run, list(mine))}):
                sha, data = self.copies.read(run, p)
                merging[p] = {"sha256": sha, "size": len(data or b"")}
                c = mine.get(p)
                if c is None:
                    continue  # the agent did not touch it: the project's file is simply copied
                if sha == NO_FILE:
                    odd.append(p)
                    continue
                try:
                    theirs = data.decode() if data is not None else None
                    if theirs != c["new"]:
                        if theirs is None or c["new"] is None or c["old"] is None:
                            raise PatchError("both sides changed it")
                        hunks = parse_unified_diff(unified_diff(p, c["old"], c["new"]))[0]["hunks"]
                        merging[p]["text"] = apply_hunks(theirs, hunks)
                    else:
                        merging[p]["text"] = theirs
                    merging[p]["base"] = theirs or ""
                except (PatchError, UnicodeDecodeError):
                    conflicts.append(p)
            if odd:
                raise AgentError(
                    f"{', '.join(odd[:10])}: the agent changed this file, but in the project there is no longer a regular file (of an allowed size)"
                    " at this place. Restore it, or reject the result",
                    409,
                )
            if conflicts:
                raise AgentError(
                    f"you and the agent changed the same lines of {', '.join(conflicts[:10])}. Undo one of the two changes, or reject the result and"
                    " describe what should happen",
                    409,
                )
            work = {"merging": merging}
            self.engine.set_work(run, **work)  # from here on an interruption is made good by ``_current``
            self._finish_take_over(run, work)
        self.engine.wake()
        return self.get(user_id, run_id)

    def _finish_take_over(self, run: dict[str, Any], work: dict[str, Any]) -> None:
        """Write what was worked out. Can be repeated."""
        root = self.copies.root(run)
        for p, m in work["merging"].items():
            if "text" in m:
                data = m["text"].encode() if m["text"] is not None else None
            else:
                m["sha256"], data = self.copies.read(run, p)
                m["size"] = len(data or b"")
            if data is not None:
                there = self.ws.ensure(run["project_id"])
                safefs.write_file(root, p, data, mode=safefs.mode_of(there, p) if safefs.exists(there, p) else None)
            elif safefs.exists(root, p):
                safefs.delete(root, p)
        with self.db.tx() as c:
            c.executemany(
                "INSERT INTO agent_base_files(run_id, path, sha256, size, copied, content) VALUES (?,?,?,?,1,?) ON CONFLICT(run_id, path)"
                " DO UPDATE SET sha256=excluded.sha256, size=excluded.size, copied=1, content=excluded.content",
                [(run["id"], p, m["sha256"], m["size"], m.get("base")) for p, m in work["merging"].items()],
            )
            c.execute("UPDATE agent_approvals SET status='superseded' WHERE run_id=? AND status='pending'", (run["id"],))
            c.execute("UPDATE agent_items SET status='unverified' WHERE run_id=? AND status='verified'", (run["id"],))
            c.execute("UPDATE agent_tests SET before='' WHERE run_id=?", (run["id"],))  # that was with other files of the project
            result = self.engine.forget_tests(run, loads(run["result_json"], {}))
            c.execute("UPDATE agent_runs SET work_json='{}', result_json=? WHERE id=?", (dumps(result), run["id"]))
            text = f"{len(work['merging'])} file(s) that you changed were taken over"
            if run["state"] in STOPPED:
                c.execute("UPDATE agent_runs SET return_state=? WHERE id=?", (str(S.READY), run["id"]))
                event(c, run["id"], "taken_over", text, actor="user")
            else:
                transition(self.db, run, S.READY, actor="user", reason=text, item_id=None)

    def delete(self, user_id: str, run_id: str) -> None:
        run = self.row(user_id, run_id)
        if run["state"] not in TERMINAL:
            raise AgentError("cancel the run before deleting it", 409)
        if run_id in self.engine._running:
            raise AgentError("the run is still stopping; try again in a moment", 409)
        self._remove(run)
        audit(self.db, user_id, "agent_run_deleted", "agent_run", run_id)

    def _remove(self, run: dict[str, Any]) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM conversations WHERE mode='agent' AND title=?", (run["id"],))
            c.execute("DELETE FROM agent_runs WHERE id=?", (run["id"],))
        self.copies.remove(run)

    def remove_project_runs(self, project_id: str) -> None:
        """Before a project is deleted."""
        for r in self.db.query("SELECT * FROM agent_runs WHERE project_id=?", (project_id,)):
            self.engine.interrupt(r["id"])
            self._remove(dict(r))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _op(c: dict[str, Any]) -> str:
    return "create" if c["old"] is None else "delete" if c["new"] is None else "modify"


def _texts(values: Any, limit: int = 100) -> list[str]:
    return [str(v).strip()[:2000] for v in (values or [])[:limit] if str(v).strip()]


def _loads(row: Any, *names: str) -> dict[str, Any]:
    d = dict(row)
    for n in names:
        d[n.removesuffix("_json")] = loads(d.pop(n), {})
    return d
