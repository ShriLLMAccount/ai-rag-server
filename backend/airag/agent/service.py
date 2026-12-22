"""What people do with agent runs: create, look at, decide, stop, continue, delete.

Every decision names an approval and the digest of what was shown. If either is no longer current, nothing happens. All
decisions of a process go through one lock, so that two browser tabs cannot decide the same thing in different ways.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from typing import Any

from ..config import AgentSettings
from ..core.audit import audit
from ..core.redaction import redact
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
from ..workspace.service import WorkspaceError, WorkspaceService, sha256
from . import budget as budgets
from . import proposal, report
from . import spec as specs
from .briefing import Briefing
from .budget import BudgetError, Meter
from .engine import Engine
from .memory import TESTS_RUN_WITH, ProjectMemory
from .prompts import ROLE_FALLBACK, ROLE_NAMES
from .repomap import RepoMap
from .review import AgentReview
from .states import ACTIVE, STOPPED, TERMINAL, WAITING, State, StateConflict, event, transition
from .testing import Result
from .workcopy import CopyError, WorkCopies

log = logging.getLogger("airag.agent")
S = State

MUST_CONFIRM = {"weakened_test", "secret", "removed", "deletes"}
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
        self._lock = threading.RLock()

    # -- life cycle ---------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self.settings.enabled:
            self.engine.start()

    async def aclose(self) -> None:
        await self.engine.aclose()

    def recover_on_startup(self) -> int:
        """After patches and executions were recovered: finish or undo decisions that a restart interrupted."""
        n = self.engine.recover_on_startup()
        for r in self.db.query(
            "SELECT id FROM agent_runs WHERE state IN ('COMPLETED','CANCELLED','FAILED') AND work_json NOT LIKE '%\"closed\"%'"
        ):
            self.engine.close(r["id"])
        marks = ",".join("?" * len(WAITING | STOPPED))
        for r in self.db.query(
            f"SELECT * FROM agent_runs WHERE state IN ({marks}) AND work_json LIKE '%\"applying\"%'",  # noqa: S608
            tuple(sorted(WAITING | STOPPED)),
        ):
            run, work = dict(r), loads(r["work_json"], {})
            where = run["project_id"] if work.get("final") else run["copy_id"]
            try:
                patch = self.patches.get(where, work["applying"])
            except PatchError:
                patch = {"status": "missing"}
            if patch["status"] == "applied":
                self._after_final(run, work) if work.get("final") else self._after_patch(run, work)
            else:
                # Nothing was changed, or PatchService has undone it: the decision is asked for again.
                self._ask_again(run, work, patch["status"])
            n += 1
        return n

    def _ask_again(self, run: dict[str, Any], work: dict[str, Any], status: str) -> None:
        a = self.db.one("SELECT * FROM agent_approvals WHERE id=?", (work["approval_id"],))
        if a is None:
            return
        subject, digest = a["subject_id"], a["digest"]
        if not work.get("final") and status != "proposed":
            files = self._patch_files(run["copy_id"], work["applying"])
            patch = self.patches.propose(
                run["copy_id"],
                {f["path"]: f["new_content"] for f in files},
                title="Proposed again after a restart",
                origin="agent",
                created_by="agent",
            )
            subject, digest = patch["id"], _digest(patch["diff_text"])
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
                "the application was restarted before your decision was carried out; please decide again",
            )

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
        }

    def row(self, user_id: str, run_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM agent_runs WHERE id=? AND owner_id=?", (run_id, user_id))
        if r is None:
            raise AgentError("run not found", 404)
        return dict(r)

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
            _loads(x, "files_json", "depends_json", "evidence_json")
            for x in self.db.query("SELECT * FROM agent_items WHERE run_id=? ORDER BY seq", (run_id,))
        ]
        d["criteria"] = [
            dict(x) for x in self.db.query("SELECT * FROM agent_criteria WHERE run_id=? ORDER BY seq", (run_id,))
        ]
        d["notes"] = [
            _loads(x, "data_json")
            for x in self.db.query("SELECT * FROM agent_notes WHERE run_id=? ORDER BY created_at", (run_id,))
        ]
        a = self.db.one("SELECT * FROM agent_approvals WHERE run_id=? AND status='pending'", (run_id,))
        d["approval"] = self._approval(r, dict(a)) if a else None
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
            d["needs_confirmation"] = sorted({w["code"] for w in d["data"].get("warnings", [])} & MUST_CONFIRM)
        if a["kind"] == "final":
            d["drift"] = self.copies.drift(run, [f["path"] for f in d["data"].get("files", [])])
        return d

    def events(self, user_id: str, run_id: str, after: int = 0, limit: int = 300) -> list[dict[str, Any]]:
        self.row(user_id, run_id)
        return [
            _loads(x, "data_json")
            for x in self.db.query(
                "SELECT * FROM agent_events WHERE run_id=? AND id>? ORDER BY id LIMIT ?", (run_id, after, limit)
            )
        ]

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
        changes = self.engine.total_changes(run)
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
        return report.markdown(
            run,
            self.steps(user_id, run_id, limit=2000),
            self.events(user_id, run_id, limit=2000),
            self.diff(user_id, run_id),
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
        review: dict[str, Any] | None = None,
        key: str = "",
    ) -> dict[str, Any]:
        """``key``: chosen by the caller for this one task. The same task with the same key (a repeated request) returns the run that exists."""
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
            "review": self._review_options(project["classification"], review, roles),
            **({"key": key} if key else {}),
        }
        if not request:
            request = f"Carry out the imported specification{f': {title}' if title else ''}."
        title = " ".join((title or request.splitlines()[0]).split())[:120]
        rid, t = new_id("ar_"), now()
        sha = hashlib.sha256(spec.encode()).hexdigest() if spec else ""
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
                " budget_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                ),
            )
            for i, text in enumerate(_texts(criteria), 1):
                c.execute(
                    "INSERT INTO agent_criteria(id, run_id, seq, text, source) VALUES (?,?,?,?,'user')",
                    (new_id("ac_"), rid, i, text),
                )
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
        out = _texts(patterns, 200)
        for p in out:
            if p.startswith("/") or ".." in p.split("/") or len(p) > 400 or p.count("*") > 6:
                raise AgentError(
                    f"invalid path pattern {p!r}: use paths inside the project, for example src/ or src/*.py"
                )
        return out

    # -- decisions ------------------------------------------------------------------------------------------------------
    def decide(
        self, user_id: str, run_id: str, approval_id: str, *, decision: str, digest: str, note: str = "", **opt: Any
    ) -> dict[str, Any]:
        with self._lock:
            run = self.row(user_id, run_id)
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
                handler(run, dict(a), decision == "approve", user_id, note, opt)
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
            if not note and not opt.get("answers"):
                raise AgentError("say what should be different, or cancel the run")
            with self.db.tx():
                self._close(a, False, user_id, note)
                self._say(run, note, status="plan")
                opts["skip_planning"] = False
                self.db.execute("UPDATE agent_runs SET options_json=? WHERE id=?", (dumps(opts), run["id"]))
                transition(self.db, run, S.PLANNING, actor="user", reason="a different plan was asked for")
            return
        plan = loads(run["plan_json"], {})
        if opt.get("steps") is not None:
            plan = {**plan, "steps": self._own_steps(opt["steps"]), "edited_by_user": True}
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
        with self.db.tx() as c:
            self._close(a, True, user_id, note, command=command, run_baseline=baseline)
            self._say(run, note)
            opts["test_command"] = command
            c.execute(
                "UPDATE agent_runs SET options_json=?, plan_json=? WHERE id=?", (dumps(opts), dumps(plan), run["id"])
            )
            c.execute("DELETE FROM agent_items WHERE run_id=?", (run["id"],))
            t = now()
            for i, s in enumerate(plan["steps"], 1):
                role = {"tests": "test_author", "docs": "documenter"}.get(s["kind"], "implementer")
                c.execute(
                    "INSERT INTO agent_items(id, run_id, seq, key, title, description, role, files_json, depends_json, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        new_id("ai_"),
                        run["id"],
                        i,
                        str(i),
                        s["title"],
                        s["description"],
                        role,
                        dumps(s["files"]),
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
                self._start_command(run, a, command, "baseline", user_id)
            else:
                transition(self.db, run, S.READY, actor="user", reason="plan approved")

    @staticmethod
    def _own_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for i, s in enumerate(steps[:20], 1):
            title, text = str(s.get("title", "")).strip()[:200], str(s.get("description", "")).strip()[:6000]
            deps = [d for d in s.get("depends_on", []) if isinstance(d, int) and 0 < d < i]
            if not title:
                raise AgentError(f"step {i} needs a title")
            if s.get("kind", "code") not in ("code", "tests", "docs"):
                raise AgentError(f"step {i}: unknown kind")
            out.append(
                {
                    "title": title,
                    "description": text,
                    "kind": s.get("kind", "code"),
                    "files": AgentService._paths(s.get("files")),
                    "depends_on": deps,
                }
            )
        if not out:
            raise AgentError("a plan needs at least one step")
        return out

    def _answer(self, run: dict[str, Any], note_id: str, text: str) -> None:
        if text.strip():
            self.db.execute(
                "UPDATE agent_notes SET answer=?, status='answered', updated_at=? WHERE id=? AND run_id=? AND kind='question'",
                (redact(text.strip())[0][:4000], now(), note_id, run["id"]),
            )

    def _start_command(
        self, run: dict[str, Any], a: dict[str, Any], command: str, purpose: str, user_id: str
    ) -> None:
        """The person approved this command for the present content of the working copy."""
        fp = self.copies.fingerprint(run)
        if a["kind"] != "execution":
            self.db.execute(
                "INSERT INTO agent_approvals(id, run_id, item_id, kind, digest, status, data_json, decided_by, decided_at, created_at)"
                " VALUES (?,?,?,'execution',?,'approved',?,?,?,?)",
                (
                    new_id("aa_"),
                    run["id"],
                    run["item_id"],
                    _digest(f"{command}\0{fp}"),
                    dumps({"command": command, "purpose": purpose, "with": a["id"]}),
                    user_id,
                    now(),
                    now(),
                ),
            )
        self.engine.set_work(
            run, command=command, purpose=purpose, fingerprint=fp, approved_by=user_id, item_id=run["item_id"]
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
        if _digest(patch["diff_text"]) != a["digest"] or patch["status"] != "proposed":
            raise AgentError("the proposed change is no longer current; reload the run", 409)
        item = self.engine._item(run)
        if not ok:
            if not note:
                raise AgentError("say what should be different, so that the next proposal can be better")
            with self.db.tx():
                self._close(a, False, user_id, note)
                self.patches.reject(copy, pid, user_id)
                self._say(run, note, item_id=item["id"])
                verdict = loads(item["evidence_json"], {}).get("verdict")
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
        files = {f["path"]: f["new_content"] for f in self._patch_files(copy, pid)}
        chosen, own = opt.get("paths"), opt.get("edits") or {}
        if chosen is not None or own:
            keep = {p: files[p] for p in (chosen if chosen is not None else files) if p in files}
            if unknown := (set(chosen or []) | set(own)) - set(files):
                raise AgentError(f"not part of this change: {', '.join(sorted(unknown))}")
            keep.update({p: str(t) for p, t in own.items() if p in keep})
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
            self.patches.reject(copy, pid, user_id)
            pid = new["id"]
            if left:
                self._say(run, f"Of the last change, {', '.join(left)} was not accepted.", item_id=item["id"])
            if own:
                self._say(
                    run, f"The user edited {', '.join(sorted(own))} before accepting the change.", item_id=item["id"]
                )
            self.db.execute("UPDATE agent_approvals SET subject_id=? WHERE id=?", (pid, a["id"]))
        self._say(run, note, item_id=item["id"])
        self.engine.remember_original(run, [f["path"] for f in self._patch_files(copy, pid)])
        work = {
            "applying": pid,
            "approval_id": a["id"],
            "run_tests": run_tests,
            "command": command,
            "user_id": user_id,
        }
        with self.db.tx():
            self._close(a, True, user_id, note, run_tests=run_tests, command=command)
            self.engine.set_work(run, **work)
        step = self.engine.begin(run, "apply", subject_id=pid)
        try:
            self.patches.apply(copy, pid, user_id)
        except PatchError as exc:
            self.engine.end(step, "failed", error=exc.message)
            self._ask_again(run, work, "failed")
            raise
        self.engine.end(step, "done")
        self._after_patch(run, work)

    def _after_patch(self, run: dict[str, Any], work: dict[str, Any]) -> None:
        """The change is in the working copy: test it now, or leave that to the user."""
        a = self.db.one("SELECT * FROM agent_approvals WHERE id=?", (work["approval_id"],))
        opts, result = loads(run["options_json"], {}), loads(run["result_json"], {})
        for k in ("tests_skipped", "review", "last_verdict", "last_result", "tested_digest"):
            result.pop(k, None)
        if work["command"]:
            opts["test_command"] = work["command"]
        with self.db.tx() as c:
            c.execute(
                "UPDATE agent_runs SET result_json=?, options_json=?, work_json='{}' WHERE id=?",
                (dumps(result), dumps(opts), run["id"]),
            )
            run["result_json"], run["options_json"] = dumps(result), dumps(opts)
            if run["state"] in STOPPED:
                transition(self.db, run, S.READY, reason="the approved change was applied")
            elif work["run_tests"]:
                self._start_command(run, dict(a), work["command"], "step", work["user_id"])
            else:
                c.execute(
                    "UPDATE agent_items SET status='unverified', updated_at=? WHERE id=?", (now(), run["item_id"])
                )
                transition(
                    self.db, run, S.READY, actor="user", reason="change accepted without running tests", item_id=None
                )

    def _decide_execution(
        self, run: dict[str, Any], a: dict[str, Any], ok: bool, user_id: str, note: str, opt: dict[str, Any]
    ) -> None:
        data = loads(a["data_json"], {})
        if not ok:
            with self.db.tx() as c:
                self._close(a, False, user_id, note)
                result = loads(run["result_json"], {})
                if data["purpose"] == "final":
                    result["tests_skipped"] = True
                    c.execute("UPDATE agent_runs SET result_json=? WHERE id=?", (dumps(result), run["id"]))
                elif run["item_id"]:
                    c.execute(
                        "UPDATE agent_items SET status='unverified', updated_at=? WHERE id=?", (now(), run["item_id"])
                    )
                transition(self.db, run, S.READY, actor="user", reason="not run, as you decided", item_id=None)
            return
        if not self.executions.enabled:
            raise AgentError("running commands is disabled on this server", 409)
        command = str(opt.get("command") or data["command"]).strip()
        if _digest(f"{data['command']}\0{self.copies.fingerprint(run)}") != a["digest"]:
            raise AgentError("the files changed since this was asked; reload the run", 409)
        with self.db.tx():
            self._close(a, True, user_id, note, command=command)
            opts = loads(run["options_json"], {})
            opts["test_command"] = command
            self.db.execute("UPDATE agent_runs SET options_json=? WHERE id=?", (dumps(opts), run["id"]))
            self._start_command(run, a, command, data["purpose"], user_id)

    def _decide_final(
        self, run: dict[str, Any], a: dict[str, Any], ok: bool, user_id: str, note: str, opt: dict[str, Any]
    ) -> None:
        if not ok:  # one more step with what is still missing
            if not note:
                raise AgentError("say what is still missing or wrong")
            with self.db.tx() as c:
                self._close(a, False, user_id, note)
                n = c.execute(
                    "SELECT COALESCE(MAX(seq),0)+1 FROM agent_items WHERE run_id=?", (run["id"],)
                ).fetchone()[0]
                files = [f["path"] for f in loads(a["data_json"], {}).get("files", [])]
                c.execute(
                    "INSERT INTO agent_items(id, run_id, seq, key, title, description, role, files_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        new_id("ai_"),
                        run["id"],
                        n,
                        str(n),
                        " ".join(note.split())[:100],
                        note,
                        "implementer",
                        dumps(files),
                        now(),
                        now(),
                    ),
                )
                transition(self.db, run, S.READY, actor="user", reason="more changes were asked for", item_id=None)
            return
        changes = self.engine.total_changes(run)
        if self.engine.digest_of(changes) != a["digest"]:
            raise AgentError("the result changed since it was shown; reload the run", 409)
        drift = self.copies.drift(run, [c["path"] for c in changes])
        if drift:
            raise AgentError(
                f"you changed these files in the project since the run began: {', '.join(drift[:10])}. Take over your changes into the run first;"
                " nothing was overwritten",
                409,
            )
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
            self._close(a, True, user_id, note)
            self._after_final(run, work)
            return
        patch = self.patches.propose(
            run["project_id"],
            {c["path"]: c["new"] for c in changes},
            title=run["title"],
            description=f"Result of agent run {run['id']}.",
            origin="agent",
            created_by=user_id,
        )
        work["applying"] = patch["id"]
        if opt.get("propose_only"):
            self._close(a, True, user_id, note, patch_id=patch["id"], propose_only=True)
            self._after_final(run, {**work, "propose_only": True})
            return
        with self.db.tx():
            self._close(a, True, user_id, note, patch_id=patch["id"])
            self.engine.set_work(run, **work)
        try:
            self.patches.apply(run["project_id"], patch["id"], user_id)
        except PatchError as exc:
            self._ask_again(run, work, "failed")
            raise AgentError(f"{exc.message}. The project was not changed", exc.status) from exc
        self._after_final(run, work)

    def _after_final(self, run: dict[str, Any], work: dict[str, Any]) -> None:
        result = loads(run["result_json"], {})
        result["patch_id"] = work["applying"]
        result["applied"] = bool(work["applying"]) and not work.get("propose_only")
        if run["state"] in STOPPED:
            run = self.engine.load(run["id"]) or run
        with self.db.tx() as c:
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
            self._remember(run, result)
        except Exception:  # memory is a convenience; it must never undo a finished run
            log.exception("could not write the project memory of run %s", run["id"])

    def _remember(self, run: dict[str, Any], result: dict[str, Any]) -> None:
        pid = run["project_id"]
        tests = report.outcome(result)
        self.memory.add(
            pid, "history", f"{run['title']} ({tests['tests_text']})", "observed", run_id=run["id"], created_by="app"
        )
        last = Result.from_dict(result.get("last_result"))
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

    # -- stopping and continuing ------------------------------------------------------------------------------------------
    def pause(self, user_id: str, run_id: str, *, immediately: bool = False) -> dict[str, Any]:
        with self._lock:
            run = self.row(user_id, run_id)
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
                run = self.row(user_id, run_id)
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
            run = self.row(user_id, run_id)
            if run["state"] in ACTIVE and run["pause_requested"]:
                self.db.execute("UPDATE agent_runs SET pause_requested=0 WHERE id=?", (run_id,))
                return self.get(user_id, run_id)
            if run["state"] not in STOPPED:
                raise AgentError("the run is not stopped", 409)
            code, back = run["reason_code"], State(run["return_state"] or S.READY)
            try:
                limits = budgets.validate(budget, loads(run["budget_json"], {}))
            except BudgetError as exc:
                raise AgentError(str(exc)) from exc
            opts = loads(run["options_json"], {})
            if roles:
                cls = self.db.scalar("SELECT classification FROM projects WHERE id=?", (run["project_id"],))
                opts["roles"] = {**opts["roles"], **self.check_roles(cls, roles, need_default=False)}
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
                elif code in ("repair_limit", "no_progress", "no_change") and item is not None:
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
                if code == "execution_failed" and action == "continue":
                    last = self.db.one(
                        "SELECT data_json FROM agent_approvals WHERE run_id=? AND kind='execution' AND status='approved' ORDER BY created_at DESC LIMIT 1",
                        (run_id,),
                    )
                    d = loads(last["data_json"], {}) if last else {}
                    self.engine.ask_to_run(
                        run,
                        d.get("command") or opts.get("test_command", ""),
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
            try:
                self.patches.revert(run["copy_id"], r["id"], user_id)
            except PatchError as exc:
                raise AgentError(f"the changes of this step cannot be taken back: {exc.message}", exc.status) from exc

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
            run = self.row(user_id, run_id)
            if run["state"] not in (S.AWAITING_FINAL_APPROVAL, S.AWAITING_EXECUTION_APPROVAL):
                raise AgentError("this is possible when the run is waiting for the final decision", 409)
            root, copy_root = self.ws.ensure(run["project_id"]), self.ws.ensure(run["copy_id"])
            merged: dict[str, bytes | None] = {}
            conflicts, contents = [], {}
            mine = {c["path"]: c for c in self.engine.total_changes(run)}
            for p in self.copies.drift(run):
                try:
                    data = safefs.read_file(root, p, MAX_EDIT_BYTES * 4)
                except FileNotFoundError:
                    data = None
                contents[p] = data
                c = mine.get(p)
                if c is None:
                    merged[p] = data
                    continue
                try:
                    theirs = data.decode() if data is not None else None
                    if theirs == c["new"]:
                        merged[p] = data
                    elif theirs is None or c["new"] is None or c["old"] is None:
                        raise PatchError("both sides changed it")
                    else:
                        merged[p] = apply_hunks(
                            theirs, parse_unified_diff(unified_diff(p, c["old"], c["new"]))[0]["hunks"]
                        ).encode()
                except (PatchError, UnicodeDecodeError):
                    conflicts.append(p)
            if conflicts:
                raise AgentError(
                    f"you and the agent changed the same lines of {', '.join(conflicts[:10])}. Undo one of the two changes, or reject the result and"
                    " describe what should happen",
                    409,
                )
            for p, data in merged.items():
                if data is None:
                    if safefs.exists(copy_root, p):
                        safefs.delete(copy_root, p)
                else:
                    safefs.write_file(copy_root, p, data)
                old = contents[p]
                keep = p in mine
                self.db.execute(
                    "INSERT INTO agent_base_files(run_id, path, sha256, size, copied, content) VALUES (?,?,?,?,1,?) ON CONFLICT(run_id, path) DO UPDATE SET"
                    " sha256=excluded.sha256, size=excluded.size, copied=1, content=excluded.content",
                    (
                        run_id,
                        p,
                        sha256(old) if old is not None else "",
                        len(old or b""),
                        (old or b"").decode("utf-8", "replace") if keep else None,
                    ),
                )
            with self.db.tx() as c:
                c.execute(
                    "UPDATE agent_approvals SET status='superseded' WHERE run_id=? AND status='pending'", (run_id,)
                )
                transition(
                    self.db,
                    run,
                    S.READY,
                    actor="user",
                    reason=f"{len(merged)} file(s) that you changed were taken over",
                    item_id=None,
                )
        self.engine.wake()
        return self.get(user_id, run_id)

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
