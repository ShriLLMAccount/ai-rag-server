"""Texts about a run that are made from stored facts only: the next action, the outcome and the report."""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..core.redaction import redact
from .testing import Result

NEXT = {
    "AWAITING_PLAN_APPROVAL": "Look at the plan and approve it, or say what should be different.",
    "AWAITING_PATCH_APPROVAL": "Look at the proposed change and accept or reject it.",
    "AWAITING_EXECUTION_APPROVAL": "Decide whether the tests may run.",
    "AWAITING_FINAL_APPROVAL": "Look at the complete change and decide whether to apply it to the project.",
    "COMPLETED": "Nothing. The run is finished.",
    "CANCELLED": "Nothing. The run was cancelled; the project was not changed.",
    "FAILED": "Start a new run.",
}
BLOCKED = {
    "budget": "Raise the limit that was reached, or cancel.",
    "question": "Answer the question.",
    "provider": "Check the provider or choose another one, then continue.",
    "provider_timeout": "Continue to try again, choose another provider, or allow more time for a request.",
    "rate_limited": "Wait and continue, or choose another provider.",
    "no_provider": "Choose a model.",
    "repair_limit": "Give a hint and continue, keep the change as it is, or leave the step out.",
    "no_progress": "Give a hint and continue, keep the change as it is, or leave the step out.",
    "no_change": "Give a hint and continue, keep the change as it is, or leave the step out.",
    "unusable_answers": "Continue to try again, choose another model, or leave the step out.",
    "no_result": "Name the files that matter, choose another model, or leave the step out.",
    "context_too_small": "Choose a model with a larger context window, or shorten the task.",
    "execution_failed": "Check the sandbox, then continue; or keep the change untested.",
    "copy_failed": "Correct the problem, then continue.",
    "environment": "Provide what is missing in the sandbox image, then continue; or keep the change, or leave the step out.",
    "restarted": "Continue.",
    "notebook": "Run the prepared job in your notebook, then import its result here.",
    "paused": "Continue when you are ready.",
}


def next_action(run: dict[str, Any]) -> str:
    if run["group"] == "stopped":
        return BLOCKED.get(run["reason_code"], "Continue, or cancel the run.")
    if run["group"] == "active":
        return "Nothing. The run is waiting for its turn." if run["queued"] else "Nothing. The agent is working."
    return NEXT[run["state"]]


def outcome(result: dict[str, Any]) -> dict[str, Any]:
    """``verified``: tests ran on exactly this content and passed. Nothing a model says has an influence.

    What was measured is deleted when the content changes (``Engine.forget_tests``); ``strict`` and ``unsure`` say whether it
    is enough."""
    last, verdict = Result.from_dict(result.get("last_result")), result.get("last_verdict") or {}
    if last is None:
        return {"verified": False, "tests_text": "not tested"}
    if verdict.get("nothing"):
        return {"verified": False, "tests_text": "there are no tests", "tests_show": ""}
    counts = (
        f"{last.passed} passed, {last.failed + last.errors} failed"
        + (f", {last.skipped} skipped" if last.skipped else "")
        if last.counts_known
        else f"exit code {last.exit_code}"
    )
    verified = bool(verdict.get("passed") and verdict.get("strict") and not verdict.get("unsure"))
    what = (
        "tests passed: "
        if verified
        else "tests did not pass: "
        if not verdict.get("passed")
        else "nothing failed, but the result proves too little: "
        if verdict.get("unsure")
        else "some tests fail as they did before: "
    )
    return {"verified": verified, "tests_text": what + counts, "tests_show": _shows(verdict) if verified else ""}


def _shows(verdict: dict[str, Any]) -> str:
    """What passed tests say about the task. A wrong change passes as well if no test looks at the mistake."""
    if not verdict.get("compared"):
        return "There was no comparable run before the change, so it is not known whether any test looks at what is new."
    fixed, new = verdict.get("now_right") or 0, verdict.get("new") or 0
    if not fixed and not new:
        return "No test is new and none failed before. This shows that nothing else broke, not that the task is done."
    return " ".join(
        [f"{fixed} test(s) that failed before the change pass now."] * bool(fixed)
        + [f"{new} test(s) are new in this run. If a model misunderstood the task, its tests contain the same mistake: compare them with the task."] * bool(new)
    )


def _time(t: float | None) -> str:
    return dt.datetime.fromtimestamp(t, dt.UTC).strftime("%Y-%m-%d %H:%M UTC") if t else "-"


def markdown(
    run: dict[str, Any],
    steps: list[dict[str, Any]],
    events: list[dict[str, Any]],
    diff: dict[str, Any],
    approvals: list[dict[str, Any]],
    *,
    spec_text: str = "",
) -> str:
    """A hand-over that somebody without access to this server can read and continue from."""
    u, out = run["usage"], outcome(run["result"])
    lines = [
        f"# {run['title']}",
        "",
        f"Agent run `{run['id']}`, {run['kind']}, created {_time(run['created_at'])}.",
        "",
        "## Where it stands",
        "",
        f"* State: **{run['state']}**" + (f" ({run['reason']})" if run["reason"] else ""),
        f"* Next: {run['next']}",
        f"* Tests: **{'passed on exactly this content' if out['verified'] else 'not verified'}** ({out['tests_text']})"
        + (f". {out['tests_show']}" if out.get("tests_show") else ""),
        f"* Applied to the project: {'yes' if run['result'].get('applied') else 'no'}",
        *([f"* Requirements: **{run['completion']['level_name']}** {run['completion']['text']}"] if run.get("requirements") else []),
        "",
        "## Task, as given",
        "",
        _quote(run["request_text"]),
        "",
    ]
    if run["spec"]:
        lines += [
            f"A specification of {run['spec']['chars']} characters was imported (SHA-256 `{run['spec']['sha256']}`). It is at the end of this report.",
            "",
        ]
    if run["criteria"]:
        lines += ["## Acceptance criteria", ""]
        names = {"open": "not confirmed", "confirmed": "confirmed by the user"}
        lines += [
            f"* [{'x' if c['status'] == 'confirmed' else ' '}] {c['text']} ({names.get(c['status'], c['status'])}"
            f"{'; suggested by the model' if c['source'] == 'model' else ''})"
            for c in run["criteria"]
        ] + [""]
    lines += _requirements(run)
    if run["items"]:
        lines += ["## Steps", "", "| | Step | Status | Corrections |", "| - | - | - | - |"]
        words = {
            "verified": "done, tests passed",
            "unverified": "done, not verified",
            "skipped": "left out",
            "failed": "tests fail",
            "active": "in progress",
            "pending": "not started",
        }
        lines += [
            f"| {i['seq']} | {_cell(i['title'])} | {words.get(i['status'], i['status'])}"
            f"{', kept although tests fail' if i['evidence'].get('accepted_by_user') else ''} | {i['repairs']} |"
            for i in run["items"]
        ] + [""]
    if diff["files"]:
        lines += (
            ["## Changed files", ""]
            + [f"* `{f['path']}`: {f['op']}, +{f['lines'][0]} -{f['lines'][1]}" for f in diff["files"]]
            + [""]
        )
    last, base = Result.from_dict(run["result"].get("last_result")), Result.from_dict(run["baseline"])
    if last or base:
        lines += ["## Tests", ""]
        for name, r in (("Before any change", base), ("Last run", last)):
            if r:
                lines += [
                    f"* {name}: `{r.command}`: {r.status}, exit code {r.exit_code}, {r.passed} passed, {r.failed} failed, {r.errors} errors, {r.skipped} skipped"
                    + ("" if r.counts_known else " (the output has no readable counts)")
                ]
                lines += [f"  * failed: `{f.test}`: {_cell(f.message)[:200]}" for f in r.failures[:10]]
        verdict = run["result"].get("last_verdict") or {}
        lines += [f"* {x}" for k in ("reasons", "unsure", "notes") for x in verdict.get(k, [])] + [""]
    groups = (
        ("question", "Questions"),
        ("assumption", "Assumptions (not checked)"),
        ("decision", "Decisions"),
        ("failed_attempt", "What did not work"),
        ("finding", "Review findings"),
        ("claim", "Statements of the model (not checked)"),
    )
    for kind, title in groups:
        rows = [n for n in run["notes"] if n["kind"] == kind]
        if rows:
            lines += (
                [f"## {title}", ""]
                + [
                    f"* {_cell(n['text'])}"
                    + (f" Answer: {_cell(n['answer'])}" if n["answer"] else "")
                    + (f" ({n['source']})" if kind == "decision" else "")
                    for n in rows
                ]
                + [""]
            )
    if approvals:
        lines += ["## Decisions of the user", ""]
        lines += [
            f"* {_time(a['decided_at'])}: {a['kind']} {a['status']}" + (f": {_cell(a['note'])}" if a["note"] else "")
            for a in approvals
            if a["status"] in ("approved", "rejected")
        ] + [""]
    models = sorted({f"{s['provider_id']} / {s['model']}" for s in steps if s["kind"] == "model"})
    how = run.get("strategy") or {}
    lines += [
        "## Effort",
        "",
        *([f"* Strategy: {how['name']} ({'chosen by the user' if how.get('asked') != 'auto' else 'chosen by the application'})" + "".join(f"; {c['to']} later, because {_cell(c['why'])}" for c in how.get("changes", []))] if how.get("name") else []),
        f"* Models: {', '.join(models) or 'none'}",
        f"* Requests: {u['requests']}; tokens in {u['input_tokens']}, out {u['output_tokens']}"
        + (
            f" ({u['unmeasured_requests']} request(s) without numbers from the provider were estimated)"
            if u["unmeasured_requests"]
            else " (as reported by the provider)"
        ),
        f"* Working time: {u['active_s'] / 60:.1f} min; test runs: {u['executions']}; requests for information: {u['tool_calls']}",
        "",
        "## History",
        "",
    ]
    lines += [
        f"* {_time(e['at'])}: "
        + (f"{e['from_state'] or 'new'} → {e['to_state']}" if e["to_state"] else e["type"].replace("_", " "))
        + (f": {_cell(e['message'])}" if e["message"] else "")
        for e in events
    ]
    if diff.get("missing"):
        lines += ["", "## Complete change", "", diff["missing"]]
    if diff["diff_text"]:
        lines += ["", "## Complete change", "", *_fenced(diff["diff_text"], "diff")]
    if spec_text:
        lines += ["", "## Specification, as imported", "", *_fenced(spec_text, "markdown")]
    return redact("\n".join(lines) + "\n")[0]


def _requirements(run: dict[str, Any]) -> list[str]:
    """Each point of the task with what shows it, and how to repeat that."""
    rows = [r for r in run.get("requirements") or [] if r["type"] != "context"]
    if not rows:
        return []
    done = run["completion"]
    lines = ["## Requirements", "", "| | Requirement | Type | State | Shown by | Still to do |", "| - | - | - | - | - | - |"]
    for r in rows:
        shown = [e for e in r["evidence"] if e["current"]][:3]
        by = "; ".join(f"{e['subject']}: {e['outcome']}" for e in shown) or r["why"]
        lines.append(f"| {r['key']} | {_cell(r['text'])[:300]} | {r['type_name']} | **{r['state_name']}** | {_cell(by)[:300]} | {_cell(r['todo'])[:200]} |")
    lines.append("")
    if talk := [r for r in run["requirements"] if r["type"] == "context"]:
        lines += ["Read as an explanation, so not counted and not checked. If one of them is a requirement, the result does not say whether it is met:", ""]
        lines += [f"* {r['key']}: {_cell(r['text'])[:300]}" for r in talk] + [""]
    if asked := [r for r in rows if r["question"]]:
        lines += ["Not clear in the task:", ""] + [f"* {r['key']}: {_cell(r['question'])}" + (f" Answer: {_cell(r['answer'])}" if r["answer"] else " Not answered.") for r in asked] + [""]
    if decided := [r for r in rows if r["decision"]]:
        lines += ["Decided by the user:", ""] + [f"* {r['key']}: {r['decision']}" + (f" ({_cell(r['decision_note'])})" if r["decision_note"] else "") for r in decided] + [""]
    names = {t["path"]: t["origin_name"] for r in rows for t in r["tests"]}
    if names:
        lines += ["Tests that belong to requirements:", ""] + [f"* `{p}`: {o}" for p, o in sorted(names.items())] + [""]
    if done.get("authors"):
        lines += [done["authors"], ""]
    if done["unexpected"]:
        lines += ["Changed although no step names it: " + ", ".join(f"`{p}`" for p in done["unexpected"]), ""]
    lines += ["How far it is:", ""] + [f"* [{'x' if s['done'] else ' '}] {s['name']}" for s in done["stages"]] + [""]
    return lines


def _fenced(text: str, lang: str) -> list[str]:
    fence = "```"
    while fence in text:
        fence += "`"
    return [fence + lang, text.rstrip("\n"), fence]


def _quote(text: str) -> str:
    return "\n".join("> " + ln for ln in text.splitlines())


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")[:600]
