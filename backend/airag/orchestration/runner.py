"""Multi-model review orchestration with checkpoints, budgets and handoff.

Run lifecycle: ``pending -> running -> completed`` with ``paused``,
``budget_exhausted``, ``failed`` and ``cancelled`` as resumable/terminal
states. Every step result is persisted before the next step is scheduled, so
a restart resumes from the last completed step (steps left ``running`` are
re-queued; inference steps have no side effects).

Stopping conditions are explicit: each stage runs once (cross-review rounds are
bounded), every model request is counted against ``max_model_requests``, and
wall-clock runtime against ``max_runtime_s``. There is no open-ended loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import time
from typing import Any

from .. import privacy
from ..aio import wait_for
from ..core.redaction import is_secret_path, redact
from ..db import Database, dumps, loads, new_id, now
from ..providers.base import (
    NOT_REPEATED,
    ChatRequest,
    GenerationParams,
    ProviderError,
    clean_usage,
    may_repeat,
    retry_delay,
)
from ..providers.registry import ProviderRegistry, RoutingError, RoutingPolicy
from ..retrieval.chunking import estimate_tokens
from .roles import FINDINGS_FORMAT, ROLE_PROMPTS, UNTRUSTED_NOTE

log = logging.getLogger("airag.orchestration")

SEVERITIES = ["critical", "high", "medium", "low", "info"]
TERMINAL = {"completed", "failed", "cancelled"}
_INTERRUPTED = "AIRAG was restarted while a cloud provider worked on this step. It may have been answered and charged, so it is not repeated by itself"


class WorkflowError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def validate_definition(d: dict[str, Any]) -> dict[str, Any]:
    stages = d.get("stages")
    if not isinstance(stages, list) or not stages or len(stages) > 6:
        raise WorkflowError("definition needs 1-6 stages")
    keys: set[str] = set()
    names: set[str] = set()
    for i, st in enumerate(stages):
        t = st.get("type")
        if t not in ("independent", "cross_review", "synthesize"):
            raise WorkflowError(f"unknown stage type {t!r}")
        name = str(st.setdefault("name", f"{t}_{i + 1}"))
        if not re.fullmatch(r"[a-z0-9_]{1,40}", name) or name in names:
            raise WorkflowError(f"invalid or duplicate stage name {name!r}")
        names.add(name)
        revs = st.get("reviewers", []) if t == "independent" else ([st["reviewer"]] if t == "synthesize" else [])
        if t == "independent" and not (1 <= len(revs) <= 8):
            raise WorkflowError("independent stage needs 1-8 reviewers")
        for r in revs:
            k = str(r.get("key", ""))
            if not re.fullmatch(r"[a-z0-9_]{1,40}", k) or k in keys:
                raise WorkflowError(f"invalid or duplicate reviewer key {k!r}")
            keys.add(k)
            if r.get("role") not in ROLE_PROMPTS:
                raise WorkflowError(f"unknown role {r.get('role')!r}")
            if not r.get("provider_id"):
                raise WorkflowError(f"reviewer {k} needs a provider_id")
        st.setdefault("rounds", 1)
        if t == "cross_review" and not (1 <= int(st["rounds"]) <= 3):
            raise WorkflowError("cross_review rounds must be 1-3")
    b = d.setdefault("budget", {})
    b["max_model_requests"] = max(1, min(int(b.get("max_model_requests", 12)), 200))
    b["max_runtime_s"] = max(60, min(int(b.get("max_runtime_s", 3600)), 86400))
    b["max_context_tokens"] = max(1000, min(int(b.get("max_context_tokens", 24000)), 400_000))
    b["max_parallel"] = max(1, min(int(b.get("max_parallel", 2)), 8))
    b["max_attempts_per_step"] = max(1, min(int(b.get("max_attempts_per_step", 2)), 5))
    return d


def stage_types(definition: dict[str, Any]) -> dict[str, str]:
    """Map step stage labels (cross-review rounds are ``<name>_<round>``) to stage types."""
    out: dict[str, str] = {}
    for st in definition.get("stages", []):
        if st["type"] == "cross_review":
            for rnd in range(int(st.get("rounds", 1))):
                out[f"{st['name']}_{rnd + 1}"] = "cross_review"
        else:
            out[st["name"]] = st["type"]
    return out


def parse_findings(text: str) -> list[dict[str, Any]] | None:
    blocks = re.findall(r"```json\s*\n(.*?)```", text, re.S) or [text]
    for b in blocks:
        try:
            data = json.loads(b.strip())
        except (json.JSONDecodeError, ValueError):
            continue
        items = data.get("findings") if isinstance(data, dict) else data if isinstance(data, list) else None
        if not isinstance(items, list):
            continue
        out = []
        for f in items[:200]:
            if not isinstance(f, dict):
                continue
            sev = str(f.get("severity", "info")).lower()
            out.append({
                "title": str(f.get("title", ""))[:300],
                "severity": sev if sev in SEVERITIES else "info",
                "file": str(f.get("file", "") or "")[:300],
                "line": f.get("line") if isinstance(f.get("line"), int) else None,
                "evidence": str(f.get("evidence", ""))[:4000],
                "remediation": str(f.get("remediation", ""))[:4000],
                "verdict": str(f.get("verdict", ""))[:40],
            })
        return out
    return None


def _git_head(root: str) -> str:
    """Resolve the workspace's HEAD commit by reading files only (never runs git on untrusted repos)."""
    gd = os.path.join(root, ".git")
    if os.path.islink(gd) or not os.path.isdir(gd):
        return ""
    try:
        with open(os.path.join(gd, "HEAD"), encoding="utf-8") as fh:
            head = fh.read(256).strip()
        if not head.startswith("ref: "):
            return head if re.fullmatch(r"[0-9a-f]{40,64}", head) else ""
        ref = head[5:].strip()
        if not re.fullmatch(r"refs/[A-Za-z0-9._/-]{1,200}", ref) or ".." in ref:
            return ""
        ref_file = os.path.join(gd, ref)
        if os.path.isfile(ref_file) and not os.path.islink(ref_file):
            with open(ref_file, encoding="utf-8") as fh:
                sha = fh.read(128).strip()
                return f"{ref}@{sha}" if re.fullmatch(r"[0-9a-f]{40,64}", sha) else ref
        packed = os.path.join(gd, "packed-refs")
        if os.path.isfile(packed):
            with open(packed, encoding="utf-8") as fh:
                for line in fh:
                    parts = line.split()
                    if len(parts) == 2 and parts[1] == ref:
                        return f"{ref}@{parts[0]}"
        return f"{ref} (no commits)"
    except OSError:
        return ""


class Orchestrator:
    def __init__(self, db: Database, providers: ProviderRegistry, workspace: Any, retrieval: Any) -> None:
        self.db = db
        self.providers = providers
        self.workspace = workspace
        self.retrieval = retrieval
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._running: dict[str, asyncio.Task[None]] = {}
        self._cancel: dict[str, asyncio.Event] = {}
        self._loop_ref: asyncio.AbstractEventLoop | None = None

    # -- workflows -----------------------------------------------------------------------------
    def ensure_builtin(self, owner_id: str | None = None) -> str:
        from .roles import default_review_workflow

        r = self.db.one("SELECT id FROM workflows WHERE builtin = 1 AND name = 'independent-review'")
        if r:
            return r["id"]
        wid = new_id("wf_")
        t = now()
        self.db.execute(
            "INSERT INTO workflows(id, owner_id, name, description, definition_json, builtin, created_at, updated_at)"
            " VALUES (?,?,?,?,?,1,?,?)",
            (wid, owner_id, "independent-review",
             "Independent reviewers (no shared context) -> optional adversarial cross-review -> synthesis",
             dumps(default_review_workflow()), t, t))
        return wid

    # -- run creation ------------------------------------------------------------------------------
    def _snapshot_input(self, project_id: str | None, target: dict[str, Any], max_tokens: int) -> tuple[str, str, list[str]]:
        parts: list[str] = []
        files: list[str] = []
        revision = ""
        if target.get("text"):
            parts.append(str(target["text"]))
        if project_id and target.get("paths"):
            for p in list(target["paths"])[:200]:
                if is_secret_path(str(p)):
                    parts.append(f"<<<FILE {p}\n[excluded: looks like a credential file and is never sent to a model]\nFILE>>>")
                    continue
                try:
                    f = self.workspace.read(project_id, p)
                except Exception as exc:
                    parts.append(f"<<<FILE {p}\n[unreadable: {exc}]\nFILE>>>")
                    continue
                if f["binary"]:
                    continue
                files.append(f["path"])
                parts.append(f"<<<FILE {f['path']} sha256={f['sha256'][:12]}\n{f['content']}\nFILE>>>")
        if project_id and target.get("patch_id"):
            r = self.db.one("SELECT diff_text FROM patches WHERE id = ? AND project_id = ?",
                            (target["patch_id"], project_id))
            if r:
                parts.append(f"<<<DIFF\n{r['diff_text']}\nDIFF>>>")
        text, redactions = redact("\n\n".join(parts))
        if redactions:
            text += f"\n\n[{redactions} secret-looking value(s) were redacted before review]"
        budget_chars = max_tokens * 4
        if len(text) > budget_chars:
            text = text[:budget_chars] + "\n[input truncated to the configured context budget]"
        if project_id and self.workspace is not None:
            revision = _git_head(self.workspace.root(project_id))
        digest = hashlib.sha256(text.encode()).hexdigest()
        return text, (revision + f" input-sha256:{digest[:16]}").strip(), files

    def create_run(self, owner_id: str, workflow_id: str, *, project_id: str | None, title: str,
                   target: dict[str, Any], instructions: str = "", budget: dict[str, Any] | None = None,
                   classification: str | None = None, definition: dict[str, Any] | None = None) -> dict[str, Any]:
        """``definition``: stages for this run only, in place of those stored with the workflow."""
        wf = self.db.one("SELECT * FROM workflows WHERE id = ? AND (owner_id = ? OR builtin = 1)",
                         (workflow_id, owner_id))
        if wf is None:
            raise WorkflowError("workflow not found", 404)
        definition = validate_definition(definition or loads(wf["definition_json"], {}))
        if budget:
            definition["budget"].update({k: v for k, v in budget.items() if k in definition["budget"]})
            definition = validate_definition(definition)
        cls = classification or "private"
        if project_id:
            p = self.db.one("SELECT classification FROM projects WHERE id = ? AND owner_id = ? AND kind = 'user'",
                            (project_id, owner_id))
            if p is None:
                raise WorkflowError("project not found", 404)
            cls = privacy.most_restrictive([cls, p["classification"]])
        text, revision, files = self._snapshot_input(project_id, target, definition["budget"]["max_context_tokens"])
        if not text.strip():
            raise WorkflowError("nothing to review: provide text, paths or a patch")
        # Pre-flight privacy check for every reviewer: never silently route to an unapproved provider.
        problems = {}
        for st in definition["stages"]:
            revs = st.get("reviewers", []) + ([st["reviewer"]] if st.get("reviewer") else [])
            for r in revs:
                try:
                    self.providers.route(cls, RoutingPolicy(provider_id=r["provider_id"], model=r.get("model")))
                except RoutingError as exc:
                    if not r.get("optional"):
                        problems[r["key"]] = exc.reasons.get(r["provider_id"], exc.message)
        if problems:
            raise WorkflowError(f"required reviewers cannot receive {cls} data: {problems}", 409)
        rid = new_id("run_")
        t = now()
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO workflow_runs(id, workflow_id, owner_id, project_id, title, status, classification,"
                " input_json, budget_json, usage_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, workflow_id, owner_id, project_id, title[:200] or "Review", "pending", cls,
                 dumps({"text": text, "revision": revision, "files": files, "instructions": instructions[:5000],
                        "target": {k: v for k, v in target.items() if k != "text"}, "definition": definition}),
                 dumps(definition["budget"]), dumps({"model_requests": 0, "prompt_tokens": 0,
                                                     "completion_tokens": 0}), t, t))
            seq = 0
            for st in definition["stages"]:
                if st["type"] == "independent":
                    for r in st["reviewers"]:
                        c.execute(
                            "INSERT INTO workflow_steps(id, run_id, stage, seq, role, reviewer_key, provider_id, model,"
                            " optional) VALUES (?,?,?,?,?,?,?,?,?)",
                            (new_id("st_"), rid, st["name"], seq, r["role"], r["key"], r["provider_id"],
                             r.get("model"), int(bool(r.get("optional")))))
                    seq += 1
                elif st["type"] == "cross_review":
                    indep = [r for s2 in definition["stages"] if s2["type"] == "independent" for r in s2["reviewers"]]
                    for rnd in range(int(st.get("rounds", 1))):
                        for r in indep:
                            c.execute(
                                "INSERT INTO workflow_steps(id, run_id, stage, seq, role, reviewer_key, provider_id,"
                                " model, optional) VALUES (?,?,?,?,?,?,?,?,1)",
                                (new_id("st_"), rid, f"{st['name']}_{rnd + 1}", seq, "adversarial_reviewer", r["key"],
                                 r["provider_id"], r.get("model")))
                        seq += 1
                else:
                    r = st["reviewer"]
                    c.execute(
                        "INSERT INTO workflow_steps(id, run_id, stage, seq, role, reviewer_key, provider_id, model,"
                        " optional) VALUES (?,?,?,?,?,?,?,?,0)",
                        (new_id("st_"), rid, st["name"], seq, r["role"], r["key"], r["provider_id"], r.get("model")))
                    seq += 1
        self._wake.set()
        return self.get_run(owner_id, rid)

    # -- queries -----------------------------------------------------------------------------------
    def get_run(self, owner_id: str, run_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM workflow_runs WHERE id = ? AND owner_id = ?", (run_id, owner_id))
        if r is None:
            raise WorkflowError("run not found", 404)
        d = dict(r)
        inp = loads(d.pop("input_json"), {})
        d["input"] = {k: v for k, v in inp.items() if k != "text"}
        d["input"]["chars"] = len(inp.get("text", ""))
        d["budget"] = loads(d.pop("budget_json"), {})
        d["usage"] = loads(d.pop("usage_json"), {})
        steps = []
        for s in self.db.query("SELECT * FROM workflow_steps WHERE run_id = ? ORDER BY seq, reviewer_key", (run_id,)):
            sd = dict(s)
            sd["findings"] = loads(sd.pop("findings_json"), None)
            steps.append(sd)
        d["steps"] = steps
        return d

    # -- control ---------------------------------------------------------------------------------------
    def cancel(self, owner_id: str, run_id: str) -> dict[str, Any]:
        self.get_run(owner_id, run_id)
        self.db.execute("UPDATE workflow_runs SET cancel_requested = 1, updated_at = ? WHERE id = ?", (now(), run_id))
        ev = self._cancel.get(run_id)
        if ev and self._loop_ref is not None:  # called in a worker thread; the event belongs to the loop
            with contextlib.suppress(RuntimeError):  # the loop has ended, and the review with it
                self._loop_ref.call_soon_threadsafe(ev.set)
        r = self.db.one("SELECT status FROM workflow_runs WHERE id = ?", (run_id,))
        if r and r["status"] in ("pending", "paused", "budget_exhausted"):
            self._finish(run_id, "cancelled", None)
        return self.get_run(owner_id, run_id)

    def resume(self, owner_id: str, run_id: str, budget: dict[str, Any] | None = None) -> dict[str, Any]:
        run = self.get_run(owner_id, run_id)
        if run["status"] not in ("paused", "budget_exhausted", "failed"):
            raise WorkflowError(f"run is {run['status']}; only paused/budget_exhausted/failed runs resume", 409)
        b = run["budget"]
        if budget:
            b.update({k: v for k, v in budget.items() if k in b})
            b = validate_definition({"stages": [{"type": "synthesize", "reviewer": {
                "key": "x", "role": "final_synthesizer", "provider_id": "x"}}], "budget": b})["budget"]
        with self.db.tx() as c:
            c.execute("UPDATE workflow_runs SET status='pending', error=NULL, budget_json=?, cancel_requested=0,"
                      " updated_at=? WHERE id=?", (dumps(b), now(), run_id))
            c.execute("UPDATE workflow_steps SET status='pending', error=NULL WHERE run_id=? AND status='failed'",
                      (run_id,))
        self._wake.set()
        return self.get_run(owner_id, run_id)

    def recover_on_startup(self) -> None:
        """Go on with what was interrupted. A cloud provider may have finished, and charged for, the request that was running, so such a
        step waits until its owner resumes the run."""
        for s in self.db.query("SELECT id, run_id, provider_id FROM workflow_steps WHERE status='running'"):
            cfg = self.providers.get_config(s["provider_id"])
            if cfg is None or cfg.locality == "cloud":
                self.db.execute("UPDATE workflow_steps SET status='failed', error=? WHERE id=?", (_INTERRUPTED, s["id"]))
                self.db.execute("UPDATE workflow_runs SET status='paused', error=? WHERE id=? AND status='running'", (_INTERRUPTED + "; resume to ask again", s["run_id"]))
        self.db.execute("UPDATE workflow_steps SET status='pending' WHERE status='running'")
        self.db.execute("UPDATE workflow_runs SET status='pending' WHERE status='running'")

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    async def aclose(self) -> None:
        for ev in self._cancel.values():
            ev.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        for t in list(self._running.values()):
            t.cancel()

    async def _loop(self) -> None:
        while True:
            try:
                for r in self.db.query("SELECT id FROM workflow_runs WHERE status = 'pending' ORDER BY created_at"):
                    if r["id"] not in self._running:
                        self._running[r["id"]] = asyncio.get_running_loop().create_task(self._drive(r["id"]))
            except Exception:
                log.exception("orchestrator loop error")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await wait_for(self._wake.wait(), timeout=5)

    async def run_to_completion(self, run_id: str) -> None:
        """Drive a run in the foreground (tests / CLI)."""
        await self._drive(run_id)

    # -- execution ------------------------------------------------------------------------------------------
    def _finish(self, run_id: str, status: str, error: str | None, report: str | None = None) -> None:
        t = now()
        self.db.execute(
            "UPDATE workflow_runs SET status=?, error=?, final_report=COALESCE(?, final_report), updated_at=?,"
            " finished_at=CASE WHEN ? IN ('completed','failed','cancelled') THEN ? ELSE finished_at END WHERE id=?",
            (status, error, report, t, status, t, run_id))
        self._write_handoff(run_id)

    def _usage(self, run_id: str) -> dict[str, Any]:
        return loads(self.db.scalar("SELECT usage_json FROM workflow_runs WHERE id = ?", (run_id,)), {})

    def _reserve_request(self, run_id: str, max_requests: int) -> bool:
        """Count one model request against the budget *before* it is made (atomic, so parallel steps cannot
        all pass the check and overshoot)."""
        with self.db.tx() as c:
            u = loads(c.execute("SELECT usage_json FROM workflow_runs WHERE id=?", (run_id,)).fetchone()[0], {})
            if u.get("model_requests", 0) >= max_requests:
                return False
            u["model_requests"] = u.get("model_requests", 0) + 1
            c.execute("UPDATE workflow_runs SET usage_json=?, updated_at=? WHERE id=?", (dumps(u), now(), run_id))
        return True

    def _bump_usage(self, run_id: str, usage: dict[str, Any]) -> None:
        with self.db.tx() as c:
            u = loads(c.execute("SELECT usage_json FROM workflow_runs WHERE id=?", (run_id,)).fetchone()[0], {})
            usage = clean_usage(usage)
            u["prompt_tokens"] = u.get("prompt_tokens", 0) + usage.get("prompt_tokens", 0)
            u["completion_tokens"] = u.get("completion_tokens", 0) + usage.get("completion_tokens", 0)
            c.execute("UPDATE workflow_runs SET usage_json=?, updated_at=? WHERE id=?", (dumps(u), now(), run_id))

    async def _drive(self, run_id: str) -> None:
        self._loop_ref = asyncio.get_running_loop()
        cancel = self._cancel.setdefault(run_id, asyncio.Event())
        try:
            run = self.db.one("SELECT * FROM workflow_runs WHERE id = ?", (run_id,))
            if run is None or run["status"] in TERMINAL:
                return
            self.db.execute("UPDATE workflow_runs SET status='running', started_at=COALESCE(started_at, ?),"
                            " updated_at=? WHERE id=?", (now(), now(), run_id))
            budget = loads(run["budget_json"], {})
            inp = loads(run["input_json"], {})
            started = run["started_at"] or now()
            seqs = [r["seq"] for r in self.db.query(
                "SELECT DISTINCT seq FROM workflow_steps WHERE run_id = ? ORDER BY seq", (run_id,))]
            for seq in seqs:
                steps = [dict(s) for s in self.db.query(
                    "SELECT * FROM workflow_steps WHERE run_id=? AND seq=? AND status IN ('pending','running')",
                    (run_id, seq))]
                if not steps:
                    continue
                sem = asyncio.Semaphore(budget.get("max_parallel", 2))

                async def one(step: dict[str, Any], sem: asyncio.Semaphore = sem) -> str:
                    async with sem:
                        return await self._run_step(run_id, step, inp, run["classification"], budget, started, cancel)

                results = await asyncio.gather(*(one(s) for s in steps))
                if cancel.is_set() or self.db.scalar("SELECT cancel_requested FROM workflow_runs WHERE id=?",
                                                     (run_id,)):
                    self._finish(run_id, "cancelled", None)
                    return
                if "budget" in results:
                    self._finish(run_id, "budget_exhausted",
                                 "workflow budget exhausted; progress preserved, raise the budget and resume")
                    return
                if "failed_required" in results:
                    self._finish(run_id, "paused", "a required reviewer failed; fix the provider and resume")
                    return
            report = self._final_report(run_id, inp)
            self._finish(run_id, "completed", None, report)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("workflow run failed")
            self._finish(run_id, "failed", f"{type(exc).__name__}: {str(exc)[:300]}")
        finally:
            self._running.pop(run_id, None)
            self._cancel.pop(run_id, None)

    def _prompt(self, run_id: str, step: dict[str, Any], inp: dict[str, Any]) -> list[dict[str, str]]:
        role = step["role"]
        system = f"{ROLE_PROMPTS[role]}\n\n{UNTRUSTED_NOTE}\n\n{FINDINGS_FORMAT}"
        material = inp["text"]
        instructions = inp.get("instructions") or "Review the material."
        types = stage_types(inp.get("definition", {}))
        indep_stages = [n for n, t in types.items() if t == "independent"]
        if types.get(step["stage"]) == "cross_review":
            # Show this reviewer the OTHER reviewers' independent findings, anonymized.
            others = [o for o in self.db.query(
                "SELECT stage, reviewer_key, findings_json, output_text FROM workflow_steps WHERE run_id=? AND"
                " status='completed' AND reviewer_key != ? ORDER BY seq, reviewer_key", (run_id, step["reviewer_key"]))
                if o["stage"] in indep_stages]
            blocks = []
            for i, o in enumerate(others):
                f = loads(o["findings_json"], None)
                body = json.dumps(f, indent=1) if f is not None else (o["output_text"] or "")[:6000]
                blocks.append(f"Reviewer {chr(65 + i)} findings:\n{body}")
            user = (f"Instructions: {instructions}\n\nOther independent reviewers reported the findings below. "
                    "For each finding, state whether the evidence in the material supports it (verdict: "
                    "confirmed / disputed / unclear) and add any issue they missed. Use the same JSON format and "
                    "include a 'verdict' field per finding.\n\n" + "\n\n".join(blocks)
                    + f"\n\n<<<MATERIAL\n{material}\nMATERIAL>>>")
        elif role == "final_synthesizer":
            rows = self.db.query("SELECT stage, reviewer_key, provider_id, model, findings_json, output_text, status"
                                 " FROM workflow_steps WHERE run_id=? AND role != 'final_synthesizer' ORDER BY seq",
                                 (run_id,))
            blocks = []
            for o in rows:
                if o["status"] != "completed":
                    blocks.append(f"[{o['stage']}/{o['reviewer_key']}] status={o['status']} (no output)")
                    continue
                f = loads(o["findings_json"], None)
                body = json.dumps(f, indent=1) if f is not None else (o["output_text"] or "")[:6000]
                blocks.append(f"[{o['stage']}/{o['reviewer_key']} via {o['provider_id']}/{o['model']}]\n{body}")
            user = (f"Instructions: {instructions}\n\nConsolidate these review results. Merge duplicates, keep "
                    "disagreements visible, and note that agreement between models is not proof.\n\n"
                    + "\n\n".join(blocks))
        else:
            user = f"Instructions: {instructions}\n\n<<<MATERIAL\n{material}\nMATERIAL>>>"
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    async def _run_step(self, run_id: str, step: dict[str, Any], inp: dict[str, Any], classification: str,
                        budget: dict[str, Any], started: float, cancel: asyncio.Event) -> str:
        if cancel.is_set():
            return "cancelled"
        if self._usage(run_id).get("model_requests", 0) >= budget["max_model_requests"] or \
                now() - started > budget["max_runtime_s"]:
            return "budget"
        messages = self._prompt(run_id, step, inp)
        prompt_tokens = sum(estimate_tokens(m["content"]) for m in messages)
        if prompt_tokens > budget["max_context_tokens"] * 1.5:
            self.db.execute("UPDATE workflow_steps SET status='failed', error=? WHERE id=?",
                            ("prompt exceeds max_context_tokens", step["id"]))
            return "skipped" if step["optional"] else "failed_required"
        prompt_hash = hashlib.sha256(json.dumps(messages).encode()).hexdigest()
        self.db.execute("UPDATE workflow_steps SET status='running', started_at=?, attempts=attempts+1,"
                        " prompt_hash=? WHERE id=?", (now(), prompt_hash, step["id"]))
        try:
            # The project may have become stricter since the run was created; it never becomes less strict for this run.
            now_cls = self.db.scalar("SELECT p.classification FROM workflow_runs r JOIN projects p ON p.id=r.project_id"
                                     " WHERE r.id=?", (run_id,))
            classification = privacy.most_restrictive([classification, now_cls])
            cands = self.providers.route(classification, RoutingPolicy(provider_id=step["provider_id"],
                                                                      model=step["model"]))
            cand = cands[0]
            if not self._reserve_request(run_id, budget["max_model_requests"]):
                self.db.execute("UPDATE workflow_steps SET status='pending', attempts=attempts-1 WHERE id=?",
                                (step["id"],))
                return "budget"
            req = ChatRequest(messages=messages, model=step["model"] or cand.model,
                              params=GenerationParams(max_tokens=2048, temperature=0.1),
                              classification=classification, request_id=step["id"], purpose="review")
            remaining = max(30.0, budget["max_runtime_s"] - (now() - started))
            text, use = await wait_for(self.providers.complete(cand, req, cancel), timeout=remaining)
            self._bump_usage(run_id, use)
        except (ProviderError, RoutingError, TimeoutError) as exc:
            msg = getattr(exc, "message", None) or type(exc).__name__
            attempts = int(self.db.scalar("SELECT attempts FROM workflow_steps WHERE id=?", (step["id"],), 1))
            if cancel.is_set():
                self.db.execute("UPDATE workflow_steps SET status='cancelled', error=?, finished_at=? WHERE id=?",
                                ("cancelled", now(), step["id"]))
                return "cancelled"
            if step["optional"]:
                self.db.execute("UPDATE workflow_steps SET status='skipped', error=?, finished_at=? WHERE id=?",
                                (f"optional reviewer unavailable: {msg}"[:500], now(), step["id"]))
                return "skipped"
            again = isinstance(exc, ProviderError) and may_repeat(exc, cand.provider.cfg.locality)
            if isinstance(exc, ProviderError) and exc.retryable and not again:
                msg += f" ({NOT_REPEATED})"
            if attempts < budget["max_attempts_per_step"] and isinstance(exc, ProviderError) and again:
                delay = retry_delay(exc)
                if delay is not None:  # a provider that asked for a very long wait fails the step instead
                    self.db.execute("UPDATE workflow_steps SET status='pending', error=? WHERE id=?",
                                    (msg[:500], step["id"]))
                    with contextlib.suppress(TimeoutError):
                        await wait_for(cancel.wait(), timeout=delay)
                    if not cancel.is_set():
                        return await self._run_step(run_id, {**step}, inp, classification, budget, started, cancel)
            self.db.execute("UPDATE workflow_steps SET status='failed', error=?, finished_at=? WHERE id=?",
                            (msg[:500], now(), step["id"]))
            return "failed_required"
        findings = parse_findings(text)
        self.db.execute("UPDATE workflow_steps SET status='completed', output_text=?, findings_json=?, finished_at=?,"
                        " model=COALESCE(model, ?) WHERE id=?",
                        (text[:200_000], dumps(findings) if findings is not None else None, now(), cand.model,
                         step["id"]))
        return "completed"

    def _final_report(self, run_id: str, inp: dict[str, Any]) -> str:
        run = self.db.one("SELECT * FROM workflow_runs WHERE id=?", (run_id,))
        steps = self.db.query("SELECT * FROM workflow_steps WHERE run_id=? ORDER BY seq, reviewer_key", (run_id,))
        lines = [f"# Review report: {run['title']}", "",
                 f"- Run: `{run_id}`", f"- Input revision: `{inp.get('revision', '')}`",
                 f"- Data classification: `{run['classification']}`",
                 f"- Files: {', '.join(inp.get('files', [])[:50]) or '(text input)'}", "",
                 "> Findings below were produced by language models. Agreement between reviewers is **not** proof "
                 "of correctness; verify each finding against the code.", ""]
        types = stage_types(inp.get("definition", {}))
        indep = [s for s in steps if types.get(s["stage"]) == "independent"]
        agg: dict[str, dict[str, Any]] = {}
        for s in indep:
            for f in loads(s["findings_json"], None) or []:
                key = re.sub(r"\W+", " ", f"{f['file']} {f['title']}".lower()).strip()
                e = agg.setdefault(key, {**f, "reporters": []})
                e["reporters"].append(f"{s['reviewer_key']} ({s['provider_id']}/{s['model']})")
                if SEVERITIES.index(f["severity"]) < SEVERITIES.index(e["severity"]):
                    e["severity"] = f["severity"]
        lines += ["## Consolidated findings (from independent reviews)", ""]
        if not agg:
            lines.append("_No structured findings were reported._")
        for f in sorted(agg.values(), key=lambda x: SEVERITIES.index(x["severity"])):
            loc = f"{f['file']}:{f['line']}" if f["file"] and f["line"] else (f["file"] or "-")
            lines += [f"### [{f['severity'].upper()}] {f['title']}", f"- Location: {loc}",
                      f"- Reported independently by: {', '.join(f['reporters'])}",
                      f"- Evidence: {f['evidence']}", f"- Remediation: {f['remediation']}", ""]
        lines += ["## Reviewer status", ""]
        for s in steps:
            lines.append(f"- {s['stage']} / {s['reviewer_key']} ({s['role']}, {s['provider_id']}/{s['model']}):"
                         f" {s['status']}" + (f" — {s['error']}" if s["error"] else ""))
        synth = [s for s in steps if s["role"] == "final_synthesizer" and s["status"] == "completed"]
        if synth:
            lines += ["", "## Synthesizer output", "", synth[-1]["output_text"] or ""]
        return "\n".join(lines)

    def _write_handoff(self, run_id: str) -> None:
        run = self.db.one("SELECT * FROM workflow_runs WHERE id=?", (run_id,))
        if run is None:
            return
        inp = loads(run["input_json"], {})
        steps = self.db.query("SELECT stage, reviewer_key, status, error FROM workflow_steps WHERE run_id=?",
                              (run_id,))
        done = [f"{s['stage']}/{s['reviewer_key']}" for s in steps if s["status"] == "completed"]
        pending = [f"{s['stage']}/{s['reviewer_key']} ({s['status']}{': ' + s['error'] if s['error'] else ''})"
                   for s in steps if s["status"] not in ("completed",)]
        next_action = {
            "completed": "Verify the consolidated findings against the code and create patches for confirmed issues.",
            "budget_exhausted": "Increase the workflow budget and resume the run.",
            "paused": "Restore the failed provider (or edit the workflow) and resume the run.",
            "failed": "Inspect the error, then resume or recreate the run.",
            "cancelled": "No action; the run was cancelled.",
        }.get(run["status"], "Wait for the run to progress.")
        t = now()
        existing = self.db.one("SELECT id FROM task_records WHERE run_id = ?", (run_id,))
        fields = (f"Review: {run['title']}", inp.get("revision", ""), "Independent multi-model review",
                  dumps(inp.get("files", [])), "; ".join(done), "", "; ".join(pending)[:4000], next_action,
                  "orchestrator", "closed" if run["status"] in TERMINAL else "open", t)
        if existing:
            self.db.execute("UPDATE task_records SET objective=?, revision=?, planned_changes=?, files_json=?,"
                            " work_completed=?, tests_executed=?, remaining_issues=?, next_action=?, last_agent=?,"
                            " status=?, updated_at=? WHERE id=?", (*fields, existing["id"]))
        else:
            self.db.execute("INSERT INTO task_records(id, owner_id, project_id, run_id, objective, revision,"
                            " planned_changes, files_json, work_completed, tests_executed, remaining_issues,"
                            " next_action, last_agent, status, updated_at, created_at)"
                            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (new_id("tr_"), run["owner_id"], run["project_id"], run_id, *fields, t))


def handoff_markdown(rec: dict[str, Any]) -> str:
    files = rec.get("files") or loads(rec.get("files_json"), [])
    return "\n".join([
        f"# Task handoff: {rec['objective']}", "",
        f"- Status: {rec['status']}", f"- Repository revision: {('`' + rec['revision'] + '`') if rec['revision'] else '(not recorded)'}",
        f"- Last agent/model: {rec['last_agent'] or '(not recorded)'}", f"- Updated: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(rec['updated_at']))}",
        "", "## Planned changes", rec["planned_changes"] or "-", "", "## Files involved",
        "\n".join(f"- {f}" for f in files) or "-", "", "## Work completed", rec["work_completed"] or "-", "",
        "## Tests executed", rec["tests_executed"] or "-", "", "## Remaining issues", rec["remaining_issues"] or "-",
        "", "## Recommended next action", rec["next_action"] or "-", ""])
