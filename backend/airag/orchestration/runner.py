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

from .. import outcome, privacy
from ..aio import wait_for
from ..core.later import Later
from ..core.redaction import is_secret_path, redact
from ..db import Database, dumps, loads, new_id, now
from ..providers.base import (
    NOT_REPEATED,
    ChatRequest,
    CostLimit,
    ErrorCode,
    GenerationParams,
    ProviderError,
    clean_usage,
    may_repeat,
    retry_delay,
)
from ..providers.registry import ProviderRegistry, RoutingError, RoutingPolicy
from ..retrieval.chunking import estimate_tokens
from . import findings as F
from .roles import CROSS_FORMAT, FINDINGS_FORMAT, ROLE_PROMPTS, SYNTHESIS_FORMAT, UNTRUSTED_NOTE

log = logging.getLogger("airag.orchestration")

TERMINAL = {"completed", "failed", "cancelled"}
DECISIONS = ("open", "confirmed", "rejected", "fixed")
_SCHEMA_REFUSED = re.compile(r"schema|response_format|structured|grammar|json|format", re.IGNORECASE)
_INTERRUPTED = "AIRAG was restarted while a cloud provider worked on this step. It may have been answered and charged, so it is not repeated by itself"


class WorkflowError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _whole(b: dict[str, Any], key: str, default: int, least: int, most: int) -> int:
    v = b.get(key)
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, int | float) or v != v:
        raise WorkflowError(f"{key} must be a whole number")
    return int(max(least, min(v, most)))


def validate_definition(d: dict[str, Any]) -> dict[str, Any]:
    stages = d.get("stages")
    if not isinstance(stages, list) or not stages or len(stages) > 6:
        raise WorkflowError("definition needs 1-6 stages")
    keys: set[str] = set()
    names: set[str] = set()
    for i, st in enumerate(stages):
        if not isinstance(st, dict):
            raise WorkflowError("a stage must be an object")
        t = st.get("type")
        if t not in ("independent", "cross_review", "synthesize"):
            raise WorkflowError(f"unknown stage type {t!r}")
        name = str(st.setdefault("name", f"{t}_{i + 1}"))
        if not re.fullmatch(r"[a-z0-9_]{1,40}", name) or name in names:
            raise WorkflowError(f"invalid or duplicate stage name {name!r}")
        names.add(name)
        revs = st.get("reviewers", []) if t == "independent" else ([st.get("reviewer")] if t == "synthesize" else [])
        if not isinstance(revs, list) or not all(isinstance(r, dict) for r in revs):
            raise WorkflowError("a reviewer must be an object")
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
                raise WorkflowError(f"{k.replace('_', ' ')}: choose the provider that answers")
            if r.get("model") is not None and not (isinstance(r["model"], str) and len(r["model"]) <= 200):
                raise WorkflowError(f"reviewer {k}: the model must be a name")
            if not isinstance(r.get("focus", ""), str) or len(r.get("focus", "")) > 500:
                raise WorkflowError(f"reviewer {k}: focus is a text of at most 500 characters")
        st.setdefault("rounds", 1)
        if t == "cross_review" and st["rounds"] not in (1, 2, 3):
            raise WorkflowError("cross_review rounds must be 1-3")
    b = d.setdefault("budget", {})
    if not isinstance(b, dict):
        raise WorkflowError("budget must be an object")
    for key, usual, least, most in (("max_model_requests", 12, 1, 200), ("max_runtime_s", 3600, 60, 86_400), ("max_context_tokens", 24_000, 1000, 400_000),
                                    ("max_parallel", 2, 1, 8), ("max_attempts_per_step", 2, 1, 5), ("max_answer_tokens", 3000, 256, 16_000)):
        b[key] = _whole(b, key, usual, least, most)
    cost = b.get("max_cost_usd")
    if cost is not None and (isinstance(cost, bool) or not isinstance(cost, int | float) or not 0 <= cost <= 10_000):
        raise WorkflowError("max_cost_usd must be a number of US dollars, or empty for no limit of its own")
    b["max_cost_usd"] = cost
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
    answer = F.read(text)
    return None if answer is None else answer["findings"]


def reviewers_of(definition: dict[str, Any], kind: str = "") -> list[dict[str, Any]]:
    """All reviewers of a definition, or those of the stages of one type."""
    return [r for st in definition.get("stages", []) if not kind or st["type"] == kind
            for r in st.get("reviewers", []) + ([st["reviewer"]] if st.get("reviewer") else [])]


def sides_of(diff: str) -> tuple[dict[str, str], dict[str, str]]:
    """What a patch shows of the new version and of the old one, each file with its lines at their places."""
    new: dict[str, list[str]] = {}
    old: dict[str, list[str]] = {}
    here: dict[str, list[str] | None] = {"-": None, "+": None}
    left = {"-": 0, "+": 0}  # lines that the present part still has, as it says itself: a deleted line "-- x" looks like the head of a file
    lines = diff.split("\n")
    for i, line in enumerate(lines):
        head = line.startswith("--- ") and lines[i + 1:i + 2] and lines[i + 1].startswith("+++ ") and "".join(lines[i + 2:i + 3]).startswith("@@")
        if head or max(left.values()) <= 0 and line.startswith(("--- ", "+++ ", "diff ")):
            left = {"-": 0, "+": 0}
            if line.startswith("diff "):
                here = {"-": None, "+": None}
                continue
            name = line[4:].split("\t")[0].strip()
            here[line[0]] = None if name == "/dev/null" else (old if line[0] == "-" else new).setdefault(re.sub(r"^[ab]/", "", name), [])
        elif m := re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            left = {"-": int(m[2] or 1), "+": int(m[4] or 1)}
            for side, first in (("-", m[1]), ("+", m[3])):
                if (cur := here[side]) is not None:
                    cur += [""] * min(int(first) - 1 - len(cur), 1_000_000)
        elif line[:1] in ("", " ", "-", "+") and (line or max(left.values()) > 0):  # an empty line: some programs cut the blank off
            for side in "-+":
                if line[:1] in ("", " ", side):
                    left[side] -= 1
                    if (cur := here[side]) is not None:
                        cur.append(line[1:])
    return {p: "\n".join(v) for p, v in new.items() if v}, {p: "\n".join(v) for p, v in old.items() if v}


def after_patch(diff: str) -> dict[str, str]:
    """The lines of the new version that a patch shows."""
    return sides_of(diff)[0]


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
        self._later = Later()
        self._cancel: dict[str, asyncio.Event] = {}
        self._loop_ref: asyncio.AbstractEventLoop | None = None
        self._clock: dict[str, float] = {}  # when each running review would have begun, had it never waited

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
    def _snapshot_input(self, project_id: str | None, target: dict[str, Any], max_tokens: int) -> dict[str, Any]:
        """The text for the reviewers, and where in it each file stands (``spans``), to look up later what they quote."""
        text, spans, files, hidden = "", [], [], 0

        def add(head: str, body: str, tail: str, name: str | None = None) -> None:
            nonlocal text, hidden
            body, n = redact(body)
            hidden += n
            text += ("\n\n" if text else "") + head
            if name is not None:
                spans.append([name, len(text), len(text) + len(body)])
            text += body + tail

        if target.get("text"):
            add("", str(target["text"]), "", F.PASTED)
        for p in list(target.get("paths") or [])[:200] if project_id else []:
            if is_secret_path(str(p)):
                add(f"<<<FILE {p}\n", "[excluded: looks like a credential file and is never sent to a model]", "\nFILE>>>")
                continue
            try:
                f = self.workspace.read(project_id, p)
            except Exception as exc:
                add(f"<<<FILE {p}\n", f"[unreadable: {exc}]", "\nFILE>>>")
                continue
            if f["binary"]:
                continue
            files.append(f["path"])
            add(f"<<<FILE {f['path']} sha256={f['sha256'][:12]}\n", f["content"], "\nFILE>>>", f["path"])
        texts: dict[str, str] = {str(p): redact(str(t))[0] for p, t in (target.get("texts") or {}).items()}
        if project_id and target.get("patch_id"):
            r = self.db.one("SELECT diff_text FROM patches WHERE id = ? AND project_id = ?", (target["patch_id"], project_id))
            if r:
                add("<<<DIFF\n", r["diff_text"], "\nDIFF>>>")
                new, old = sides_of(r["diff_text"])  # what was deleted is quoted as well
                texts = {**{p: redact(t)[0] for p, t in new.items()}, **{p + F.BEFORE: redact(t)[0] for p, t in old.items()}, **texts}
                files += [p for p in texts if p not in files and not p.endswith(F.BEFORE)]
        if hidden:
            text += f"\n\n[{hidden} secret-looking value(s) were redacted before review]"
        whole, room = len(text), max_tokens * 4
        if whole > room:
            text = text[:room] + "\n[input truncated to the configured context budget]"
        revision = _git_head(self.workspace.root(project_id)) if project_id and self.workspace is not None else ""
        digest = hashlib.sha256(text.encode()).hexdigest()
        return {"text": text, "revision": (revision + f" input-sha256:{digest[:16]}").strip(), "files": files, "cut": max(0, whole - room),
                "spans": [[n, a, min(b, room)] for n, a, b in spans if a < room], "texts": texts}

    def create_run(self, owner_id: str, workflow_id: str, *, project_id: str | None, title: str,
                   target: dict[str, Any], instructions: str = "", budget: dict[str, Any] | None = None,
                   classification: str | None = None, definition: dict[str, Any] | None = None, again_of: str | None = None) -> dict[str, Any]:
        """``definition``: stages for this run only, in place of those stored with the workflow."""
        plan = self._plan(owner_id, workflow_id, project_id=project_id, target=target, budget=budget, classification=classification, definition=definition)
        definition, cls, inp = plan["definition"], plan["classification"], plan["input"]
        if problems := {r["key"]: r["problem"] for r in plan["reviewers"] if r["problem"] and not r["optional"]}:
            raise WorkflowError(f"required reviewers cannot receive {cls} data: {problems}", 409)
        rid = new_id("run_")
        t = now()
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO workflow_runs(id, workflow_id, owner_id, project_id, title, status, classification,"
                " input_json, budget_json, usage_json, again_of, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, workflow_id, owner_id, project_id, title[:200] or "Review", "pending", cls,
                 dumps({**inp, "instructions": instructions[:5000], "definition": definition,
                        "target": {k: v for k, v in target.items() if k not in ("text", "texts")}}),
                 dumps(definition["budget"]), dumps({"model_requests": 0, "prompt_tokens": 0,
                                                     "completion_tokens": 0}), again_of, t, t))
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
                        " optional) VALUES (?,?,?,?,?,?,?,?,?)",
                        (new_id("st_"), rid, st["name"], seq, r["role"], r["key"], r["provider_id"], r.get("model"), int(bool(r.get("optional")))))
                    seq += 1
        self._wake.set()
        return self.get_run(owner_id, rid)

    def _plan(self, owner_id: str, workflow_id: str, *, project_id: str | None, target: dict[str, Any], budget: dict[str, Any] | None,
              classification: str | None, definition: dict[str, Any] | None) -> dict[str, Any]:
        """What a review would do: who gets what. Sends nothing."""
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
        inp = self._snapshot_input(project_id, target, definition["budget"]["max_context_tokens"])
        if not inp["text"].strip():
            raise WorkflowError("nothing to review: provide text, paths or a patch")
        # Pre-flight privacy check for every reviewer: never silently route to an unapproved provider.
        reviewers = []
        for r in reviewers_of(definition):
            row = {**self._describe(r["provider_id"], r.get("model")), "key": r["key"], "role": r["role"], "optional": bool(r.get("optional")), "problem": ""}
            try:
                cand = self.providers.route(cls, RoutingPolicy(provider_id=r["provider_id"], model=r.get("model")))[0]
                row["model"] = r.get("model") or cand.model
            except RoutingError as exc:
                row["problem"] = exc.reasons.get(r["provider_id"], exc.message)
            reviewers.append(row)
        return {"definition": definition, "classification": cls, "input": inp, "reviewers": reviewers}

    def _describe(self, provider_id: str | None, model: str | None) -> dict[str, Any]:
        cfg = self.providers.get_config(provider_id or "")
        return {"provider_id": provider_id, "model": model, "simulated": cfg is not None and cfg.kind == "simulated",
                "locality": cfg.locality if cfg else "", "name": cfg.display_name if cfg else provider_id}

    def check(self, owner_id: str, workflow_id: str, **kw: Any) -> dict[str, Any]:
        """The answer to "what will happen if I start this?", for the person who is about to start it."""
        plan = self._plan(owner_id, workflow_id, **kw)
        d, keys = plan["definition"], {r["key"]: r for r in plan["reviewers"]}
        size, requests = estimate_tokens(plan["input"]["text"]), 0
        for st in d["stages"]:
            who = reviewers_of(d, "independent") if st["type"] == "cross_review" else reviewers_of({"stages": [st]})
            for r in who:
                n = int(st.get("rounds", 1)) if st["type"] == "cross_review" else 1
                requests += n
                keys[r["key"]]["requests"] = keys[r["key"]].get("requests", 0) + n
        independent = {r["key"] for r in reviewers_of(d, "independent")}
        return {"classification": plan["classification"], "reviewers": plan["reviewers"], "requests": requests, "input_tokens": size,
                "files": plan["input"]["files"], "cut_chars": plan["input"]["cut"], "budget": d["budget"],
                "independence": F.independence([r for r in plan["reviewers"] if r["key"] in independent])}

    # -- queries -----------------------------------------------------------------------------------
    def get_run(self, owner_id: str, run_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM workflow_runs WHERE id = ? AND owner_id = ?", (run_id, owner_id))
        if r is None:
            raise WorkflowError("run not found", 404)
        d = dict(r)
        inp = loads(d.pop("input_json"), {})
        d["input"] = {k: v for k, v in inp.items() if k not in ("text", "texts", "spans")}
        d["input"]["chars"] = len(inp.get("text", ""))
        d["budget"] = loads(d.pop("budget_json"), {})
        d["usage"] = loads(d.pop("usage_json"), {})
        steps = []
        for s in self.db.query("SELECT * FROM workflow_steps WHERE run_id = ? ORDER BY seq, reviewer_key", (run_id,)):
            sd = dict(s)
            sd["findings"] = loads(sd.pop("findings_json"), None)
            sd["info"] = loads(sd.pop("info_json"), {})
            steps.append(sd)
        d["steps"] = steps
        return d

    def findings(self, run_id: str) -> list[dict[str, Any]]:
        """The joined findings of a review with what the user decided about each."""
        return [{**loads(r["data_json"], {}), "id": r["id"], "number": r["ordinal"], "status": r["status"], "note": r["note"], "decided_at": r["decided_at"]}
                for r in self.db.query("SELECT * FROM review_findings WHERE run_id = ? ORDER BY ordinal", (run_id,))]

    def overview(self, owner_id: str, run_id: str) -> dict[str, Any]:
        """A run as it is shown: with the joined findings, how independent its reviewers are, what it cost, and what an earlier one found."""
        d = self.get_run(owner_id, run_id)
        if not d["steps"]:
            return d
        joined = self.findings(run_id)
        if not joined and any(s["findings"] for s in d["steps"]):  # a review of an earlier version of AIRAG
            self._consolidate(run_id)
            joined = self.findings(run_id)
        d["joined"], d["cost"] = joined, self.providers.costs.of(f"review:{run_id}")
        d["independence"] = self._independence(d["steps"], loads(dumps(d["input"].get("definition", {})), {}))
        d["earlier"] = None
        if d.get("again_of") and (r := self.db.one("SELECT id, title, created_at FROM workflow_runs WHERE id = ? AND owner_id = ?", (d["again_of"], owner_id))):
            d["earlier"] = {**dict(r), **F.compare(joined, self.findings(r["id"]))}
        return d

    def _independence(self, steps: list[Any], definition: dict[str, Any]) -> dict[str, Any]:
        types = stage_types(definition)
        first = [s for s in steps if types.get(s["stage"]) == "independent"]
        answered = [s for s in first if s["status"] == "completed"]
        served = lambda s: (s["info"] if "info" in s else loads(s["info_json"], {})).get("served_model")  # noqa: E731
        return F.independence([self._describe(s["provider_id"], s["model"]) | {"served": served(s)} for s in map(dict, answered or first)])

    # -- joining -----------------------------------------------------------------------------------------
    def _material(self, inp: dict[str, Any]) -> F.Material:
        text, texts = inp.get("text", ""), inp.get("texts") or {}
        files = {n: text[a:b] for n, a, b in inp.get("spans") or [] if n != F.PASTED or not texts}
        return F.Material({**texts, **files})

    def reports(self, run_id: str, inp: dict[str, Any]) -> list[dict[str, Any]]:
        """Every finished answer in the form that ``findings.consolidate`` takes. Letters are given in a fixed order, whoever has answered."""
        types = stage_types(inp.get("definition", {}))
        out, n = [], 0
        for s in self.db.query("SELECT * FROM workflow_steps WHERE run_id=? ORDER BY seq, reviewer_key", (run_id,)):
            kind = types.get(s["stage"])
            letter = F.letter(n) if kind == "independent" else ""
            n += kind == "independent"
            if s["status"] != "completed" or kind == "synthesize":
                continue
            info, known = loads(s["info_json"], {}), self._describe(s["provider_id"], s["model"])
            out.append({"letter": letter, "cross": kind == "cross_review", "reviewer": s["reviewer_key"], "role": s["role"], "provider_id": s["provider_id"],
                        "model": s["model"], "served": info.get("served_model"), "simulated": known["simulated"], "stage": s["stage"], "output": s["output_text"] or "",
                        "readable": s["findings_json"] is not None, "verdicts": info.get("verdicts") or [],
                        "findings": [F.whole(f) for f in loads(s["findings_json"], None) or []]})
        return out

    def _consolidate(self, run_id: str) -> None:
        """Join what has been reported so far. What the user decided about a finding, and its id, stay with it. The page and the review itself can do this
        at the same time; whoever finds that an answer has arrived meanwhile joins again, so that no finding of a later answer is lost."""
        inp = loads(self.db.scalar("SELECT input_json FROM workflow_runs WHERE id=?", (run_id,)), {})
        material = self._material(inp)
        while True:
            reports = self.reports(run_id, inp)
            found = F.consolidate(loads(dumps(reports)), material)[:500]  # a copy: joining may change what it gets
            with self.db.tx() as c:
                if self.reports(run_id, inp) != reports:
                    continue
                before = self.findings(run_id)
                c.execute("DELETE FROM review_findings WHERE run_id=?", (run_id,))
                for n, f in enumerate(found, 1):
                    old = next((o for o in before if F.same(o, f)), None)
                    if old is not None:
                        before.remove(old)
                    else:
                        old = {"id": new_id("rf_"), "status": "open", "note": "", "decided_at": None}
                    c.execute("INSERT INTO review_findings(id, run_id, ordinal, data_json, status, note, decided_at) VALUES (?,?,?,?,?,?,?)",
                              (old["id"], run_id, n, dumps(f), old["status"], old["note"], old["decided_at"]))
            return

    def decide(self, owner_id: str, run_id: str, finding_id: str, status: str, note: str = "") -> dict[str, Any]:
        """What the user thinks of a finding. Nothing else ever sets this."""
        self.get_run(owner_id, run_id)
        if status not in DECISIONS:
            raise WorkflowError(f"the decision must be one of {', '.join(DECISIONS)}")
        if self.db.execute("UPDATE review_findings SET status=?, note=?, decided_at=? WHERE id=? AND run_id=?",
                           (status, note[:2000], None if status == "open" else now(), finding_id, run_id)).rowcount == 0:
            raise WorkflowError("finding not found", 404)
        self._write_handoff(run_id)
        return next(f for f in self.findings(run_id) if f["id"] == finding_id)

    def again(self, owner_id: str, run_id: str) -> dict[str, Any]:
        """The same review of the present state of the same files, to see what comes again."""
        run = self.get_run(owner_id, run_id)
        inp = loads(self.db.scalar("SELECT input_json FROM workflow_runs WHERE id=?", (run_id,)), {})
        target = dict(inp.get("target") or {})
        if target.get("origin") == "agent":
            raise WorkflowError("this review belongs to a task of the coding agent, which reviews its next result itself", 409)
        if run["status"] not in (*TERMINAL, "paused", "budget_exhausted"):
            raise WorkflowError("the review is still running", 409)
        if "spans" not in inp:
            raise WorkflowError("this review was made with a version before 0.1.0rc9, which did not keep where in the text each file and the pasted part stand. Start a new review instead", 409)
        target["text"] = next((inp["text"][a:b] for n, a, b in inp.get("spans") or [] if n == F.PASTED), "")
        return self.create_run(owner_id, run["workflow_id"], project_id=run["project_id"], title=run["title"], target=target, instructions=inp.get("instructions", ""),
                               classification=run["classification"], definition=inp["definition"], again_of=run_id)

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

    def resume(self, owner_id: str, run_id: str, budget: dict[str, Any] | None = None, without: list[str] | None = None,
               replace: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        """``without``: reviewers to go on without. ``replace``: another provider for a reviewer that has not answered yet,
        ``{key: {"provider_id": …, "model": …}}``. It is checked like the first one."""
        run = self.get_run(owner_id, run_id)
        if run["status"] not in ("paused", "budget_exhausted", "failed"):
            raise WorkflowError(f"run is {run['status']}; only paused/budget_exhausted/failed runs resume", 409)
        b = {"max_cost_usd": None, "max_answer_tokens": 3000, **run["budget"]}
        if budget:
            b.update({k: v for k, v in budget.items() if k in b})
            b = validate_definition({"stages": [{"type": "synthesize", "reviewer": {
                "key": "x", "role": "final_synthesizer", "provider_id": "x"}}], "budget": b})["budget"]
        without, replace = without or [], replace or {}
        open_ = {s["reviewer_key"] for s in run["steps"] if s["status"] in ("pending", "failed")}
        if unknown := (set(without) | set(replace)) - open_:
            raise WorkflowError(f"no open step belongs to {', '.join(sorted(unknown))}")
        types = stage_types(run["input"].get("definition", {}))
        first = [s for s in run["steps"] if types.get(s["stage"]) == "independent"]
        if first and all(s["reviewer_key"] in without or s["status"] in ("skipped", "cancelled") for s in first):
            raise WorkflowError("at least one reviewer has to stay")
        for key, r in replace.items():
            try:
                self.providers.route(run["classification"], RoutingPolicy(provider_id=str(r.get("provider_id") or ""), model=r.get("model") or None))
            except RoutingError as exc:
                raise WorkflowError(f"{key}: {exc.reasons.get(str(r.get('provider_id')), exc.message)}", 409) from exc
        with self.db.tx() as c:
            c.execute("UPDATE workflow_runs SET status='pending', error=NULL, budget_json=?, cancel_requested=0,"
                      " updated_at=? WHERE id=?", (dumps(b), now(), run_id))
            c.execute("UPDATE workflow_steps SET status='pending', error=NULL WHERE run_id=? AND status='failed'",
                      (run_id,))
            for key in without:
                c.execute("UPDATE workflow_steps SET status='skipped', error='left out by you' WHERE run_id=? AND reviewer_key=? AND status='pending'", (run_id, key))
            for key, r in replace.items():
                c.execute("UPDATE workflow_steps SET provider_id=?, model=? WHERE run_id=? AND reviewer_key=? AND status='pending'",
                          (str(r["provider_id"]), r.get("model") or None, run_id, key))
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
        await self._later.aclose()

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
        self._bump_usage(run_id, {})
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
            if run_id in self._clock:
                u["runtime_s"] = round(now() - self._clock[run_id], 1)
            c.execute("UPDATE workflow_runs SET usage_json=?, updated_at=? WHERE id=?", (dumps(u), now(), run_id))

    async def _end(self, run_id: str, status: str, error: str | None, report: str | None = None) -> None:
        """``_finish``, as soon as the storage takes it: a run that nobody works on must not stay as "running"."""
        await self._later.until(f"review {run_id}", lambda: self._finish(run_id, status, error, report))

    async def _drive(self, run_id: str) -> None:
        self._loop_ref = asyncio.get_running_loop()
        cancel = self._cancel.setdefault(run_id, asyncio.Event())
        try:
            run = self.db.one("SELECT * FROM workflow_runs WHERE id = ?", (run_id,))
            if run is None or run["status"] in TERMINAL:
                return
            if run["cancel_requested"]:  # the application ended between the wish and the end of the last request
                self.db.execute("UPDATE workflow_steps SET status='cancelled', finished_at=? WHERE run_id=? AND status IN ('pending','running')", (now(), run_id))
                await self._end(run_id, "cancelled", None)
                return
            self.db.execute("UPDATE workflow_runs SET status='running', started_at=COALESCE(started_at, ?),"
                            " updated_at=? WHERE id=?", (now(), now(), run_id))
            budget = loads(run["budget_json"], {})
            inp = loads(run["input_json"], {})
            # Only the time in which something was done counts, not the days that a paused review waited for its owner.
            started = self._clock[run_id] = now() - float(loads(run["usage_json"], {}).get("runtime_s") or 0.0)
            types = stage_types(inp.get("definition", {}))
            seqs = [r["seq"] for r in self.db.query(
                "SELECT DISTINCT seq FROM workflow_steps WHERE run_id = ? ORDER BY seq", (run_id,))]
            for seq in seqs:
                while True:
                    steps = [dict(s) for s in self.db.query(
                        "SELECT * FROM workflow_steps WHERE run_id=? AND seq=? AND status IN ('pending','running')",
                        (run_id, seq))]
                    if not steps:
                        break
                    sem = asyncio.Semaphore(budget.get("max_parallel", 2))

                    async def one(step: dict[str, Any], sem: asyncio.Semaphore = sem) -> str:
                        async with sem:
                            return await self._run_step(run_id, step, inp, run["classification"], budget, started, cancel)

                    results = await asyncio.gather(*(one(s) for s in steps))
                    await asyncio.to_thread(self._consolidate, run_id)
                    if cancel.is_set() or self.db.scalar("SELECT cancel_requested FROM workflow_runs WHERE id=?",
                                                         (run_id,)):
                        await self._end(run_id, "cancelled", None)
                        return
                    if "budget" in results and "completed" in results:
                        continue  # what the others really cost is less than what was held back for them, so it may fit now
                    if "budget" in results:
                        why = self.db.scalar("SELECT error FROM workflow_steps WHERE run_id=? AND status='pending' AND error IS NOT NULL", (run_id,))
                        await self._end(run_id, "budget_exhausted",
                                     why or "workflow budget exhausted; progress preserved, raise the budget and resume")
                        return
                    if "failed_required" in results:
                        await self._end(run_id, "paused", "a required reviewer failed; fix the provider and resume, or go on without it")
                        return
                    break
                if types.get(self.db.scalar("SELECT stage FROM workflow_steps WHERE run_id=? AND seq=?", (run_id, seq))) == "independent" and not self.db.scalar(
                        "SELECT 1 FROM workflow_steps WHERE run_id=? AND seq=? AND status='completed'", (run_id, seq)):
                    self.db.execute("UPDATE workflow_steps SET status='failed' WHERE run_id=? AND seq=? AND status='skipped'", (run_id, seq))
                    await self._end(run_id, "paused", "no reviewer gave an answer, so nothing was reviewed; fix a provider and resume")
                    return
            report = self._final_report(run_id, inp)
            await self._end(run_id, "completed", None, report)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            trouble = outcome.storage_trouble(exc)
            log.error("workflow run failed: %s", exc, exc_info=None if trouble else exc)
            await self._end(run_id, "failed", f"{type(exc).__name__}: {str(exc)[:300]}" if not trouble else
                            f"the server's storage did not take a step of this review ({str(exc)[:100]}). Answers that arrived are kept. Resume asks for the others")
        finally:
            self._running.pop(run_id, None)
            self._cancel.pop(run_id, None)
            self._clock.pop(run_id, None)

    def _prompt(self, run_id: str, step: dict[str, Any], inp: dict[str, Any]) -> list[dict[str, str]] | None:
        """None: there is nothing for this step to do, because the ones before it reported nothing."""
        role, kind = step["role"], stage_types(inp.get("definition", {})).get(step["stage"])
        material = f"<<<MATERIAL\n{inp['text']}\nMATERIAL>>>"
        instructions = inp.get("instructions") or "Review the material."
        form = FINDINGS_FORMAT
        if kind == "cross_review":
            # Show this reviewer the OTHER reviewers' independent findings, anonymized.
            form = CROSS_FORMAT
            blocks, reports = [], self.reports(run_id, inp)
            said: dict[str, list[str]] = {}
            for r in reports:  # an earlier round of the second look
                if r["cross"] and r["stage"] < step["stage"] and r["reviewer"] != step["reviewer_key"]:
                    for v in r["verdicts"]:
                        said.setdefault(v["id"], []).append(f"{v['verdict']}: {v['reason'][:600]}")
            for o in reports:
                if o["cross"] or o["reviewer"] == step["reviewer_key"]:
                    continue
                items = [{"id": f"{o['letter']}{n}", **{k: v for k, v in f.items() if v and k != "verdict"},
                          **({"others_say": said[f"{o['letter']}{n}"]} if f"{o['letter']}{n}" in said else {})} for n, f in enumerate(o["findings"], 1)]
                if items or (not o["readable"] and o["output"].strip()):
                    blocks.append(f"Reviewer {o['letter']} findings:\n" + (json.dumps(items, indent=1, ensure_ascii=False) if o["readable"] else o["output"][:6000]))
            if not blocks:
                return None
            user = (f"Instructions: {instructions}\n\nOther independent reviewers reported the findings below. For each one, look at the material and state "
                    "whether it supports the finding. They may be wrong; that several say the same proves nothing.\n\n" + "\n\n".join(blocks) + f"\n\n{material}")
        elif kind == "synthesize":
            form = SYNTHESIS_FORMAT
            joined = self.findings(run_id)
            if not joined:
                return None
            rows, room = [], loads(self.db.scalar("SELECT budget_json FROM workflow_runs WHERE id=?", (run_id,)), {}).get("max_context_tokens", 24000) * 3
            for f in joined:
                rows.append(json.dumps({
                    "number": f"F{f['number']}", "title": f["title"], "severity": f["severity"], "where": f"{f['file']}:{f['line'] or '?'}", "quoted_text_is_there": f["check"]["state"],
                    "reported_by": [m["reviewer"] for m in f["members"]], "verdicts": [f"{v['reviewer']}: {v['verdict']} {v['reason'][:300]}" for v in f["verdicts"]],
                    "reviewers_disagree_about": f["disagreement"], **{k: f[k][:500] for k in ("observed", "expected", "remediation") if f[k]}}, ensure_ascii=False))
                room -= len(rows[-1])
                if room < 0:
                    break
            more = f"\n({len(joined) - len(rows)} findings of lower severity are left out here.)" if len(rows) < len(joined) else ""
            silent = [f"{s['reviewer_key']} ({s['role']}): {s['status']}" for s in self.db.query(
                "SELECT reviewer_key, role, status FROM workflow_steps WHERE run_id=? AND status IN ('skipped','failed') ORDER BY seq", (run_id,))]
            user = (f"Instructions: {instructions}\n\nThe findings of independent reviewers, duplicates already joined, the most serious first. Agreement between "
                    "models is not proof, and a finding whose quoted text does not stand in the material is probably wrong.\n\n" + "\n".join(rows) + more
                    + (f"\n\nWithout an answer: {'; '.join(silent)}" if silent else ""))
        else:
            user = f"Instructions: {instructions}\n\n{material}"
        focus = next((r.get("focus", "") for r in reviewers_of(inp.get("definition", {})) if r["key"] == step["reviewer_key"]), "")
        parts = [ROLE_PROMPTS[role], f"Your part in this review: {focus}" if focus and kind != "cross_review" else "", UNTRUSTED_NOTE, form]
        return [{"role": "system", "content": "\n\n".join(p for p in parts if p)}, {"role": "user", "content": user}]

    async def _run_step(self, run_id: str, step: dict[str, Any], inp: dict[str, Any], classification: str,
                        budget: dict[str, Any], started: float, cancel: asyncio.Event) -> str:
        if cancel.is_set():
            return "cancelled"
        if self._usage(run_id).get("model_requests", 0) >= budget["max_model_requests"] or \
                now() - started > budget["max_runtime_s"]:
            return "budget"
        messages = self._prompt(run_id, step, inp)
        if messages is None:
            self.db.execute("UPDATE workflow_steps SET status='skipped', error=?, finished_at=? WHERE id=?",
                            ("nothing to do: the reviewers before this step reported nothing" + self._unreadable(run_id), now(), step["id"]))
            return "skipped"
        prompt_tokens = sum(estimate_tokens(m["content"]) for m in messages)
        if prompt_tokens > budget["max_context_tokens"] * 1.5:
            self.db.execute("UPDATE workflow_steps SET status=?, error=? WHERE id=?",
                            ("skipped" if step["optional"] else "failed", "prompt exceeds max_context_tokens", step["id"]))
            return "skipped" if step["optional"] else "failed_required"
        prompt_hash = hashlib.sha256(json.dumps(messages).encode()).hexdigest()
        self.db.execute("UPDATE workflow_steps SET status='running', started_at=?, attempts=attempts+1,"
                        " prompt_hash=?, error=NULL WHERE id=?", (now(), prompt_hash, step["id"]))
        req, schema = None, None
        try:
            # The project may have become stricter since the run was created; it never becomes less strict for this run.
            now_cls = self.db.scalar("SELECT p.classification FROM workflow_runs r JOIN projects p ON p.id=r.project_id"
                                     " WHERE r.id=?", (run_id,))
            classification = privacy.most_restrictive([classification, now_cls])
            cands = self.providers.route(classification, RoutingPolicy(provider_id=step["provider_id"],
                                                                      model=step["model"]))
            cand = cands[0]
            room = cand.provider.context_window(cand.model) - prompt_tokens
            if room < 300:
                raise ProviderError(ErrorCode.CONTEXT_LENGTH, f"the material has about {prompt_tokens} tokens, and the model takes {prompt_tokens + room} with its"
                                    " answer. Choose fewer files, or a model with a larger context", provider_id=cand.provider.id, retryable=False)
            if not self._reserve_request(run_id, budget["max_model_requests"]):
                self.db.execute("UPDATE workflow_steps SET status='pending', attempts=attempts-1 WHERE id=?",
                                (step["id"],))
                return "budget"
            kind = stage_types(inp.get("definition", {})).get(step["stage"])
            schema = {"cross_review": F.CROSS_SCHEMA, "synthesize": None}.get(str(kind), F.SCHEMA)
            req = ChatRequest(messages=messages, model=step["model"] or cand.model,
                              params=GenerationParams(max_tokens=min(room, budget.get("max_answer_tokens") or 3000), temperature=0.1),
                              classification=classification, request_id=step["id"], purpose="review", ref=f"review:{run_id}",
                              max_cost_usd=budget.get("max_cost_usd"),
                              response_schema=schema if cand.provider.accepts_schema(cand.model) else None)
            remaining, info = max(30.0, budget["max_runtime_s"] - (now() - started)), {}
            text, use = await wait_for(self.providers.complete(cand, req, cancel, info=info), timeout=remaining)
            await self._later.until(f"use of review step {step['id']}", lambda: self._bump_usage(run_id, use))
            if not text.strip():
                why = " (its limit was used up before any text)" if info.get("finish_reason") == "length" else ""
                raise ProviderError(ErrorCode.INTERNAL, f"the model returned an empty answer{why}", provider_id=cand.provider.id, retryable=False, maybe_processed=True)
        except CostLimit as exc:
            self.db.execute("UPDATE workflow_steps SET status='pending', attempts=attempts-1, error=? WHERE id=?", (exc.message[:500], step["id"]))
            self._give_back_request(run_id)
            return "budget"
        except (ProviderError, RoutingError, TimeoutError) as exc:
            msg = getattr(exc, "message", None) or ("no complete answer in the time that was left" if isinstance(exc, TimeoutError) else type(exc).__name__)
            attempts = int(self.db.scalar("SELECT attempts FROM workflow_steps WHERE id=?", (step["id"],), 1))
            if cancel.is_set():
                self.db.execute("UPDATE workflow_steps SET status='cancelled', error=?, finished_at=? WHERE id=?",
                                ("cancelled", now(), step["id"]))
                return "cancelled"
            if schema and req is not None and req.response_schema and isinstance(exc, ProviderError) and exc.code == ErrorCode.BAD_REQUEST and _SCHEMA_REFUSED.search(msg):
                cand.provider.schema_refused.add(cand.model)  # the server does not know structured output; the prompt asks for the same form in words
                return await self._run_step(run_id, {**step}, inp, classification, budget, started, cancel)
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
        answer = None if kind == "synthesize" else F.read(text)
        facts = {"tokens_in": use.get("prompt_tokens"), "tokens_out": use.get("completion_tokens"), "schema": bool(req.response_schema),
                 "cut": info.get("finish_reason") == "length" or bool(answer and answer["cut"]),
                 **({"served_model": info["served_model"]} if info.get("served_model") else {}),
                 "simulated": cand.provider.cfg.kind == "simulated", "verdicts": answer["verdicts"] if answer else []}
        # It may have been paid for: it waits in memory until the storage takes it, and nobody asks again meanwhile.
        row = (text[:200_000], dumps(answer["findings"]) if answer else None, now(), dumps(facts), cand.model, step["id"])
        await self._later.until(f"answer of review step {step['id']}", lambda: self.db.execute(
            "UPDATE workflow_steps SET status='completed', output_text=?, findings_json=?, finished_at=?, info_json=?, model=COALESCE(model, ?) WHERE id=?", row))
        return "completed"

    def _unreadable(self, run_id: str) -> str:
        n = self.db.scalar("SELECT COUNT(*) FROM workflow_steps WHERE run_id=? AND status='completed' AND findings_json IS NULL AND role != 'final_synthesizer'", (run_id,), 0)
        return f" in a form that can be read. {n} answered in another form: read that below" if n else ""

    def _give_back_request(self, run_id: str) -> None:
        """A request that was counted, and then not sent."""
        with self.db.tx() as c:
            u = loads(c.execute("SELECT usage_json FROM workflow_runs WHERE id=?", (run_id,)).fetchone()[0], {})
            u["model_requests"] = max(0, u.get("model_requests", 0) - 1)
            c.execute("UPDATE workflow_runs SET usage_json=? WHERE id=?", (dumps(u), run_id))

    # -- report --------------------------------------------------------------------------------------------
    def report(self, owner_id: str, run_id: str) -> str:
        """As it is now, with the user's decisions. A review that is not finished yields a report that says so."""
        run = self.get_run(owner_id, run_id)
        if not run["steps"] or not any(s["status"] == "completed" for s in run["steps"]):
            return run["final_report"] or ""
        self.overview(owner_id, run_id)  # joins the findings of a review of an earlier version
        return self._final_report(run_id, loads(self.db.scalar("SELECT input_json FROM workflow_runs WHERE id=?", (run_id,)), {}))

    def _final_report(self, run_id: str, inp: dict[str, Any]) -> str:
        run = self.db.one("SELECT * FROM workflow_runs WHERE id=?", (run_id,))
        steps = self.db.query("SELECT * FROM workflow_steps WHERE run_id=? ORDER BY seq, reviewer_key", (run_id,))
        joined, cost = self.findings(run_id), self.providers.costs.of(f"review:{run_id}")
        seen = self._independence(steps, inp.get("definition", {}))
        used = loads(run["usage_json"], {})
        lines = [f"# Review report: {run['title']}", "",
                 f"- Run: `{run_id}`", f"- Input revision: `{inp.get('revision', '')}`",
                 f"- Data classification: `{run['classification']}`",
                 f"- Files: {', '.join(inp.get('files', [])[:50]) or '(text input)'}",
                 f"- Reviewers: {seen['reviewers']}, different models: {seen['models']}",
                 f"- Requests: {used.get('model_requests', 0)}, tokens in {used.get('prompt_tokens', 0)}, out {used.get('completion_tokens', 0)}",
                 f"- Cost: {_cost_words(cost)}", "",
                 "> Findings below were produced by language models. Agreement between reviewers is **not** proof "
                 "of correctness; verify each finding against the code. \"Evidence checked\" is the only statement that AIRAG itself makes: "
                 "it looked whether the text that a reviewer quotes stands in the reviewed files.", ""]
        if run["status"] not in ("completed", "running"):
            lines += [f"> **This review is not complete** (status: {run['status'].replace('_', ' ')}{'; ' + run['error'] if run['error'] else ''}).", ""]
        lines += [f"> {w}." for w in seen["warnings"]] + ([""] if seen["warnings"] else [])
        if inp.get("cut"):
            lines += [f"> The last {inp['cut']} characters of the material did not fit and were **not** reviewed.", ""]
        lines += ["## Consolidated findings (from independent reviews)", ""]
        lines += F.markdown(joined) if joined else ["_No structured findings were reported._ That is not a proof that there are none.", ""]
        if run["again_of"]:
            c = F.compare(joined, self.findings(run["again_of"]))
            lines += ["## Compared with the earlier review", "", f"- Earlier review: `{run['again_of']}`", f"- Reported again: {len(c['again'])}, new: {len(c['new'])}"]
            lines += [f"- Not reported again (no proof that it is corrected): F{o['number']} {o['title']}" for o in c["not_again"]] + [""]
        lines += ["## Reviewer status", ""]
        for s in steps:
            info = loads(s["info_json"], {})
            notes = [s["error"] or "", "the answer was cut off at its limit" if info.get("cut") else "",
                     "simulated" if info.get("simulated") else "",
                     "the answer had no form that can be read; see the raw output" if s["status"] == "completed" and s["findings_json"] is None and s["role"] != "final_synthesizer" else ""]
            lines.append(f"- {s['stage']} / {s['reviewer_key']} ({s['role']}, {s['provider_id']}/{s['model']}):"
                         f" {s['status']}" + (f" — {'; '.join(n for n in notes if n)}" if any(notes) else ""))
        synth = [s for s in steps if s["role"] == "final_synthesizer" and s["status"] == "completed"]
        if synth:
            lines += ["", "## Synthesizer output", "", "_Written by a model from the findings above._", "", synth[-1]["output_text"] or ""]
        return "\n".join(lines)

    def _write_handoff(self, run_id: str) -> None:
        run = self.db.one("SELECT * FROM workflow_runs WHERE id=?", (run_id,))
        if run is None:
            return
        inp = loads(run["input_json"], {})
        steps = self.db.query("SELECT stage, reviewer_key, status, error FROM workflow_steps WHERE run_id=?",
                              (run_id,))
        still = [f"F{f['number']} [{f['severity']}] {f['title']} ({f['status']})" for f in self.findings(run_id) if f["status"] in ("open", "confirmed")]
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
                  dumps(inp.get("files", [])), "; ".join(done), "", "; ".join(still + pending)[:4000], next_action,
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


def _cost_words(c: dict[str, Any]) -> str:
    if not c.get("requests"):
        return "no request went to a provider that can charge"
    parts = [f"${c['usd']:.4f} known" + (f" ({c['estimated']} of {c['requests']} requests estimated)" if c["estimated"] else "")]
    if c["unknown"]:
        parts.append(f"the cost of {c['unknown']} request(s) is unknown")
    return ", ".join(parts)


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
