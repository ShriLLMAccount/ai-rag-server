"""Independent review of a run's complete change, carried out by the existing review workflows.

Every reviewer sees the task and the change, not the other reviewers. If at least two different models take part, each then
judges the findings of the others. The application sorts the result by what it can establish itself: whether the text a reviewer
quotes really stands in the code, and whether another *model* confirmed or disputed the finding. Findings are never decided by a
vote, and a review never decides a run: it is shown to the user before the final decision. A reviewer that does not answer, or
is too slow, is reported as missing.
"""

from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any

from ..core.redaction import redact
from ..db import loads, now
from ..orchestration.runner import SEVERITIES, Orchestrator, WorkflowError, stage_types
from ..providers.registry import RoutingPolicy
from ..workspace.patches import unified_diff
from .context import ContextTooSmall, Part, build, room_for_input
from .testing import Result

if TYPE_CHECKING:
    from .engine import Engine

ROLES = ("code_reviewer", "adversarial_reviewer", "security_auditor", "test_generator")
CATEGORIES = {
    "confirmed": "confirmed by another model",
    "defect": "possible defect",
    "assumption": "wrong assumption",
    "tests": "missing test",
    "performance": "performance",
    "maintainability": "maintainability",
    "suggestion": "suggestion",
    "disputed": "disputed by another model",
    "no_evidence": "without evidence in the code",
}
_KIND = (
    ("tests", re.compile(r"\b(?:un)?test(?:s|ed|ing)?\b|\bcoverage\b", re.I)),
    ("performance", re.compile(r"\bperforman|\bslow|\bquadratic|\bineffic|\bO\(n", re.I)),
    ("assumption", re.compile(r"\bassum", re.I)),
    ("maintainability", re.compile(r"\breadab|\bnaming\b|\bduplicat|\bmaintain|\bstyle\b|\bdocstring|\bcomment", re.I)),
)
_WORD = re.compile(r"[a-z0-9_]{3,}")


class AgentReview:
    def __init__(self, orchestrator: Orchestrator, timeout_minutes: int) -> None:
        self.orch = orchestrator
        self.timeout_s = timeout_minutes * 60

    async def run(self, engine: Engine, run: dict[str, Any], changes: list[dict[str, Any]]) -> None:
        """Start the review (or find the one that was started before a restart), wait for it, and store what it found."""
        opts, work = loads(run["options_json"], {}), loads(run["work_json"], {})
        rid = work.get("review_id")
        if rid is None or engine.db.scalar("SELECT 1 FROM workflow_runs WHERE id=?", (rid,)) is None:
            limits = loads(run["budget_json"], {})
            used = engine.meter.usage(run["id"])
            left = limits["max_requests"] - used["requests"]
            if why := engine.meter.exhausted(limits, used):
                self._store(engine, run, None, f"not reviewed: {why}", [], changes)
                return
            try:
                rid = await asyncio.to_thread(self._start, engine, run, opts, changes, left)
            except (WorkflowError, ContextTooSmall) as exc:
                self._store(engine, run, None, f"not reviewed: {exc.message}", [], changes)
                return
            step = engine.begin(run, "review", subject_id=rid)
            with engine.db.tx():
                fresh = engine.load(run["id"])
                if fresh is not None and fresh["state"] == run["state"]:
                    engine.set_work(run, review_id=rid, step_id=step)
                else:  # cancelled while the review was prepared
                    fresh = None
            if fresh is None:
                self.orch.cancel(run["owner_id"], rid)
                engine.end(step, "cancelled")
                return
        else:
            step = work.get("step_id")
        stop = engine._stop[run["id"]]
        done = asyncio.ensure_future(self._finished(rid))
        halted = asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait({done, halted}, timeout=self.timeout_s, return_when=asyncio.FIRST_COMPLETED)
        finally:
            done.cancel()
            halted.cancel()
        w = self.orch.db.one("SELECT * FROM workflow_runs WHERE id=?", (rid,))
        if stop.is_set() and w["status"] in ("pending", "running"):
            return  # the review goes on or is found again when the run continues; a cancelled run stops it
        late = w["status"] in ("pending", "running")
        if late:
            self.orch.cancel(run["owner_id"], rid)
        used = loads(w["usage_json"], {})
        engine.meter.add(
            run["id"],
            requests=used.get("model_requests", 0),
            input_tokens=used.get("prompt_tokens", 0),
            output_tokens=used.get("completion_tokens", 0),
            measured_input_tokens=used.get("prompt_tokens", 0),
            measured_output_tokens=used.get("completion_tokens", 0),
        )
        steps = [
            dict(s) for s in self.orch.db.query("SELECT * FROM workflow_steps WHERE run_id=? ORDER BY seq", (rid,))
        ]
        text = self._summary(steps, late)
        if step:
            engine.end(step, "failed" if late else "done", detail_json={"review_id": rid, "summary": text})
        self._store(engine, run, rid, text, self.sort(steps, w, self._texts(engine, run, changes)), changes)

    async def _finished(self, rid: str) -> None:
        while self.orch.db.scalar("SELECT status FROM workflow_runs WHERE id=?", (rid,)) in ("pending", "running"):  # noqa: ASYNC110
            await asyncio.sleep(0.2)

    def cancel(self, run: dict[str, Any]) -> None:
        """Called for every run that is cancelled; ends a review that is still going on."""
        rid = loads(run["work_json"], {}).get("review_id")
        if rid and self.orch.db.scalar("SELECT status FROM workflow_runs WHERE id=?", (rid,)) in ("pending", "running"):
            self.orch.cancel(run["owner_id"], rid)

    # -- the request ---------------------------------------------------------------------------------------------------
    def _start(
        self, engine: Engine, run: dict[str, Any], opts: dict[str, Any], changes: list[dict[str, Any]], left: int
    ) -> str:
        reviewers, sizes = [], []
        limits = loads(run["budget_json"], {})
        for i, r in enumerate(opts["review"]["reviewers"]):
            cand = engine.providers.route(
                run["classification"], RoutingPolicy(provider_id=r["provider_id"], model=r.get("model"))
            )[0]
            window = cand.provider.context_window(cand.model)
            sizes.append(min(window, limits["context_tokens"]) if limits["context_tokens"] else window)
            reviewers.append(
                {
                    "key": f"reviewer_{i + 1}",
                    "role": ROLES[i % len(ROLES)],
                    "provider_id": r["provider_id"],
                    "model": cand.model,
                    "optional": i > 0,
                }
            )
        models = {(r["provider_id"], r["model"]) for r in reviewers}
        stages: list[dict[str, Any]] = [{"name": "independent", "type": "independent", "reviewers": reviewers}]
        if len(models) > 1 and left >= 2 * len(reviewers):
            stages.append({"name": "cross_review", "type": "cross_review", "rounds": 1})
        room, _ = room_for_input(min(sizes), 2048)
        room -= 900 + (1500 if len(stages) > 1 else 0)  # the reviewers' instructions, and the others' findings
        built = build(self._material(engine, run, opts, changes, room), room)
        definition = {
            "stages": stages,
            "budget": {
                "max_model_requests": min(left, len(stages) * len(reviewers) * 2),
                "max_runtime_s": max(60, self.timeout_s),
                "max_context_tokens": max(1000, room + 900),
                "max_parallel": 2,
                "max_attempts_per_step": 2,
                "max_cost_usd": None,
            },
        }
        what = (
            "Review the change below. Does it do what the task asks, completely and without side effects?"
            if changes
            else "Review the files below with the task in mind. Nothing was changed."
        )
        left_out = "".join(f" {x['ref'] or x['title']} is not complete here." for x in built.left_out[:5])
        r = self.orch.create_run(
            run["owner_id"],
            self.orch.ensure_builtin(),
            project_id=run["project_id"],
            title=f"Agent: {run['title']}"[:200],
            target={"text": built.text},
            classification=run["classification"],
            definition=definition,
            instructions=f"{what} Quote the exact line of code as evidence for every finding. Report only what you can show.{left_out}",
        )
        return str(r["id"])

    def _material(
        self, engine: Engine, run: dict[str, Any], opts: dict[str, Any], changes: list[dict[str, Any]], room: int
    ) -> list[Part]:
        b = engine.briefing
        parts = [p for p in b.task(run, opts, about=run["request_text"], spec_tokens=room // 4)]
        result = Result.from_dict(loads(run["result_json"], {}).get("last_result"))
        if result:
            parts.append(
                Part(
                    "test_result",
                    "Test run of this change",
                    f"{result.command}: {result.passed} passed, {result.failed} failed, {result.errors} errors, {result.skipped} skipped",
                    rank=0,
                )
            )
        for c in changes:
            old, new = (None if x is None else redact(x)[0] for x in (c["old"], c["new"]))
            diff = unified_diff(c["path"], old, new) or f"--- a/{c['path']}\n+++ b/{c['path']}\n(only hidden values changed)\n"
            parts.append(Part("diff", "The change", diff, rank=0))
        graph = engine.repo.graph(run["copy_id"])
        paths = [c["path"] for c in changes if c["new"] is not None]
        near = [t for p in paths for t in graph.tests_for(p)] + [
            i for p in paths for i in sorted(graph.imports.get(p, ()))
        ]
        if not changes:
            paths = opts.get("files", [])
        for rank, title, group in ((1, "Files after the change" if changes else "Files", paths), (4, "Related", near)):
            for p in dict.fromkeys(group):
                part = b.file_part(run, p, title=title, why="", rank=rank, about=run["request_text"])
                if part is not None:
                    parts.append(part)
        return parts

    @staticmethod
    def _texts(engine: Engine, run: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, str]:
        """The present text of all files of the working copy that a finding may quote."""
        out = {}
        for f in engine.repo.files(run["copy_id"]):
            text = engine.briefing.text_of(run["copy_id"], f["path"])
            if text is not None:
                out[f["path"]] = text
        for c in changes:
            out[f"{c['path']} (before)"] = c["old"] or ""
        return out

    # -- the answer ----------------------------------------------------------------------------------------------------
    @staticmethod
    def _summary(steps: list[dict[str, Any]], late: bool) -> str:
        parts = []
        for s in steps:
            how = {
                "completed": "answered" if s["findings_json"] else "answered, but not in a form that can be read"
            }.get(s["status"], f"gave no answer ({s['error'] or s['status']})")
            parts.append(
                f"{s['provider_id']} / {s['model'] or 'default'} ({s['role'].replace('_', ' ')}{', second look' if s['stage'] != 'independent' else ''}) {how}"
            )
        models = {(s["provider_id"], s["model"]) for s in steps if s["status"] == "completed"}
        end = ". The review was stopped because it took too long" if late else ""
        if len(models) == 1:
            end += ". Only one model took part, so this is not an independent confirmation"
        return "; ".join(parts) + end + "."

    @staticmethod
    def sort(steps: list[dict[str, Any]], review: Any, texts: dict[str, str]) -> list[dict[str, Any]]:
        """Merge the same finding of several reviewers, and place each by what is established about it."""
        types = stage_types(loads(review["input_json"], {}).get("definition", {}))
        flat = {p: re.sub(r"\s+", "", t) for p, t in texts.items()}
        merged: list[dict[str, Any]] = []
        for s in steps:
            cross = types.get(s["stage"]) == "cross_review"
            model = f"{s['provider_id']} / {s['model'] or 'default'}"
            for f in loads(s["findings_json"], None) or []:
                if not f["title"].strip():
                    continue
                verdict = f["verdict"].lower()
                same = next((m for m in merged if _same(m, f)), None)
                if same is None:
                    same = {**f, "by": [], "confirmed_by": [], "disputed_by": []}
                    merged.append(same)
                if cross and verdict.startswith(("confirm", "disput", "reject")):
                    key = "confirmed_by" if verdict.startswith("confirm") else "disputed_by"
                    if model not in same["by"] and model not in same[key]:  # a model cannot confirm itself
                        same[key].append(model)
                elif model not in same["by"]:
                    same["by"].append(model)
                if SEVERITIES.index(f["severity"]) < SEVERITIES.index(same["severity"]):
                    same["severity"] = f["severity"]
        for m in merged:
            quotes = [q for q in re.split(r"[\n`]", m["evidence"]) if len(re.sub(r"\s+", "", q)) >= 8]
            m["quoted"] = any(re.sub(r"\s+", "", q.lstrip("+- ")) in t for q in quotes for t in flat.values())
            if m["disputed_by"]:
                cat = "disputed"
            elif not m["quoted"] and m["severity"] not in ("info", "low"):
                cat = "no_evidence"
            elif m["confirmed_by"] and m["quoted"]:
                cat = "confirmed"
            else:
                about = f"{m['title']} {m['remediation'][:200]}"
                cat = next((k for k, rx in _KIND if rx.search(m["title"]) or k == "tests" and rx.search(about)), "")
                cat = cat or ("defect" if m["severity"] in ("critical", "high", "medium") else "suggestion")
            m["category"] = cat
        order = list(CATEGORIES)
        return sorted(merged, key=lambda m: (order.index(m["category"]), SEVERITIES.index(m["severity"])))

    def _store(
        self,
        engine: Engine,
        run: dict[str, Any],
        rid: str | None,
        text: str,
        found: list[dict[str, Any]],
        changes: list[dict[str, Any]],
    ) -> None:
        with engine.db.tx() as c:
            fresh = engine.load(run["id"]) or run
            result = loads(fresh["result_json"], {})
            c.execute("DELETE FROM agent_notes WHERE run_id=? AND kind='finding'", (run["id"],))
            for f in found[:100]:
                where = f"{f['file']}{':' + str(f['line']) if f['line'] else ''}: " if f["file"] else ""
                engine.note(
                    run,
                    "finding",
                    "model",
                    f"{where}{f['title']}" + (f". {f['remediation']}" if f["remediation"] else ""),
                    category=f["category"],
                    label=CATEGORIES[f["category"]],
                    severity=f["severity"],
                    evidence=redact(f["evidence"])[0][:1000],
                    quoted=f["quoted"],
                    by=f["by"],
                    confirmed_by=f["confirmed_by"],
                    disputed_by=f["disputed_by"],
                )
            result["review"] = {
                "id": rid,
                "text": redact(text)[0][:2000],
                "findings": len(found),
                "digest": engine.digest_of(changes),
                "at": now(),
            }
            engine.set_result(run, result)
            engine.set_work(run)


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Two findings about the same place in similar words (or with the same quotation)."""
    if a["file"] and b["file"] and a["file"].split("/")[-1] != b["file"].split("/")[-1]:
        return False
    ea, eb = (re.sub(r"\s+", "", x["evidence"]) for x in (a, b))
    if len(ea) >= 12 and len(eb) >= 12 and (ea in eb or eb in ea):
        return True
    wa, wb = (set(_WORD.findall(x["title"].lower())) for x in (a, b))
    near = not (a["line"] and b["line"]) or abs(a["line"] - b["line"]) <= 3
    return near and bool(wa) and len(wa & wb) / len(wa | wb) >= 0.6
