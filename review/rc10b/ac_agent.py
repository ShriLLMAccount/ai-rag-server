"""Scripted agent runs with an independent mapping oracle. No proposed code runs."""

import ast
import asyncio
import hashlib
import json
import secrets
import tempfile
import time
from pathlib import Path

from airag.agent import report, testing
from airag.agent.service import AgentError
from airag.config import load_settings
from airag.core.context import build_context
from airag.db import new_id, now
from airag.evaluation.scripted import ScriptedSandbox, install
from airag.providers.base import ChatRequest
from airag.providers.registry import RoutingPolicy

CMD = "python -m pytest -v"
OLD = 'FLAGS = {"red": 0, "rose": 0, "blue": 2}'
PARTIAL = 'FLAGS = {"red": 1, "rose": 0, "blue": 2}'
RIGHT = 'FLAGS = {"red": 1, "rose": 1, "blue": 2}'
EXTEND = 'FLAGS = {"red": 0, "rose": 0, "blue": 2, "amber": 3}'
TASK = "Set all warm entries in FLAGS (red and rose) to 1."
BASE = {
    "flags.py": OLD + "\n",
    "tests/test_flags.py": "from flags import FLAGS\n\ndef test_blue():\n    assert FLAGS['blue'] == 2\n",
    "README.md": "Use FLAGS.\n",
    "other.py": "PRECISION = 2\n",
}
ACCEPTANCE = """SUMMARY: Add acceptance coverage.
<<<FILE tests/test_warm.py
from flags import FLAGS


def test_r1_warm():
    assert FLAGS["red"] == 1
FILE>>>
"""
QUESTION = (
    '<<<CALL report_blocker {"problem":"The amber value is unclear.", "question":"What value for amber?"}>>>'
)
REVIEW = json.dumps({"findings": [], "summary": "no findings"})


def plan(task, paths):
    return json.dumps(
        {
            "understanding": task,
            "acceptance": [task],
            "steps": [
                {
                    "title": "Update flags",
                    "description": task,
                    "kind": "code",
                    "files": paths,
                    "depends_on": [],
                }
            ],
        }
    )


def edit(new, old=OLD, path="flags.py"):
    return f"SUMMARY: Update flags.\n<<<EDIT {path}\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE\nEDIT>>>\n"


def index(text):
    """Read only a dictionary literal. No calls, imports or other statements are evaluated."""
    (stmt,) = ast.parse(text).body
    assert isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and stmt.targets[0].id == "FLAGS"
    return ast.literal_eval(stmt.value)


def simulate(command, root):
    # Model the visible tests only. The hidden dictionary oracle is evaluated separately.
    assert command == CMD
    flags = index((root / "flags.py").read_text())
    checks = {"tests/test_flags.py::test_blue": flags.get("blue") == 2}
    for f in (root / "tests").glob("test*.py"):
        if "def test_r1_warm" in f.read_text():
            checks[f"tests/{f.name}::test_r1_warm"] = flags.get("red") == 1
    passed = sum(checks.values())
    failed = len(checks) - passed
    lines = [f"{k} {'PASSED' if v else 'FAILED'}" for k, v in checks.items()]
    lines += [f"FAILED {k} - AssertionError" for k, v in checks.items() if not v]
    summary = ", ".join(f"{n} {status}" for n, status in [(failed, "failed"), (passed, "passed")] if n)
    return "\n".join([*lines, f"=== {summary} in 0.01s ===", ""]), int(bool(failed))


async def context(settings):
    ctx = build_context(settings)
    await ctx.startup(background=False)
    ctx.executions.backend = ScriptedSandbox(settings.workspaces_dir, simulate)
    ctx.orchestrator.start()
    ctx.agent.engine._loop_ref = asyncio.get_running_loop()  # manual drive, scheduler disabled
    return ctx


def expect_conflict(op):
    try:
        op()
    except AgentError as exc:
        assert exc.status == 409
        return
    raise AssertionError("expected conflict")


async def trial(case, root):
    settings = load_settings(
        env={"AIRAG_DATA_DIR": str(Path(root) / case), "AIRAG_CONNECTIONS": "this_computer"}
    )
    ctx = await context(settings)
    try:
        user = ctx.auth.create_user("operator", secrets.token_urlsafe(24)).id
        pid = new_id("p_")
        ctx.db.execute(
            "INSERT INTO projects(id,owner_id,name,classification,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            (pid, user, "Synthetic", "private", now(), now()),
        )
        project = dict(ctx.db.one("SELECT * FROM projects WHERE id=?", (pid,)))
        ctx.workspace.ensure(pid)
        for path, text in BASE.items():
            ctx.workspace.write(pid, path, text)
        files = ["flags.py"]
        task = TASK
        spec = ""
        options = {}
        accepted = case == "blind"
        expected = {"red": 1, "rose": 1, "blue": 2}
        docs = case in ("feature", "withdrawn")
        ask = case in ("incomplete", "conflict")
        if docs or ask:
            expected = {"red": 0, "rose": 0, "blue": 2, "amber": 3}
        if docs:
            spec = "Add amber with value 3 to FLAGS and add the line Amber is 3. to README.md."
            task = "Implement the specification without changing other files."
            files += ["README.md"]
            options["review"] = {"enabled": True, "reviewers": [{"provider_id": "peer"}]}
            replies = [
                plan(spec, files),
                edit(EXTEND) + edit("Use FLAGS.\nAmber is 3.", "Use FLAGS.", "README.md").split("\n", 1)[1],
            ]
        elif ask:
            task = (
                "Add an amber field to FLAGS." if case == "incomplete" else "Set amber to 2. Set amber to 3."
            )
            replies = [plan(task, files), QUESTION, edit(EXTEND)]
        elif accepted:
            replies = [ACCEPTANCE, edit(PARTIAL)]
        else:
            replies = [
                plan(task, files),
                edit('FLAGS = {"red": 1, "rose": 1, "blue": 9}'),
                edit(RIGHT, 'FLAGS = {"red": 1, "rose": 1, "blue": 9}'),
            ]
        if docs:
            install(ctx, "peer", [REVIEW])
        model = install(ctx, "author", replies)
        start = time.monotonic()
        r = ctx.agent.create(
            user,
            project,
            request=task,
            spec=spec,
            kind="feature" if docs or ask else "bugfix",
            roles={"default": {"provider_id": "author"}},
            strategy="standard",
            test_command=CMD,
            plan="never" if accepted else "always",
            add_tests=accepted,
            acceptance_tests="always" if accepted else "never",
            **options,
        )
        rid = r["id"]

        async def drive():
            await ctx.agent.engine.drive(rid)
            return ctx.agent.get(user, rid)

        def decide(run, decision="approve", **kwargs):
            approval = run["approval"]
            return ctx.agent.decide(
                user,
                rid,
                approval["id"],
                decision=decision,
                digest=kwargs.pop("digest", approval["digest"]),
                **kwargs,
            )

        def read(path):
            return ctx.workspace.read_bytes(pid, path).decode()

        r = await drive()
        assert r["state"] == "AWAITING_PLAN_APPROVAL", (case, r["reason"])
        if spec:
            assert r["spec"]["sha256"] == hashlib.sha256(spec.encode()).hexdigest()
        expect_conflict(lambda: decide(r, digest="stale"))
        decide(r, command=CMD)
        expect_conflict(lambda: decide(r))
        r = await drive()
        observed = {"stale_and_repeat_plan_refused": True}
        if ask:
            assert r["state"] == "BLOCKED" and r["reason_code"] == "question"
            expect_conflict(lambda: ctx.agent.resume(user, rid))
            ctx.agent.resume(user, rid, note="Use amber value 3.")
            r = await drive()
            observed["answer_in_prompt"] = "Use amber value 3." in model.prompt_text()
        assert r["state"] == "AWAITING_PATCH_APPROVAL", (case, r["state"], r["reason"])
        observed["source_in_prompt"] = OLD in model.prompt_text()
        if docs:
            old = r["approval"]
            await ctx.shutdown()
            ctx = await context(settings)
            r = ctx.agent.get(user, rid)
            assert (old["id"], old["digest"]) == (r["approval"]["id"], r["approval"]["digest"])
            observed["restart_retained_patch"] = True
            peer = install(ctx, "peer", [REVIEW])
            if case == "withdrawn":
                cfg = ctx.providers.get_config("peer")
                cfg.enabled = False
                ctx.providers.upsert(cfg)
        assert not ctx.executions.backend.ran
        assert all(read(k) == v for k, v in BASE.items())
        if case == "decline":
            decide(r)
            r = await drive()
            assert r["state"] == "AWAITING_EXECUTION_APPROVAL" and not ctx.executions.backend.ran
            expect_conflict(lambda: decide(r, digest="stale"))
            decide(r, decision="reject")
            r = await drive()
            assert r["state"] == "AWAITING_FINAL_APPROVAL" and not r["result"]["verified"]
            assert not ctx.executions.backend.ran
            for _ in range(2):
                assert ctx.agent.cancel(user, rid)["state"] == "CANCELLED"
            expect_conflict(lambda: decide(r))
            assert all(read(k) == v for k, v in BASE.items())
            observed.update(
                cancelled_twice=True,
                commands=len(ctx.executions.backend.ran),
                result=r["result"]["tests_text"],
                original_unchanged=True,
            )
            return observed
        decide(r, run_tests=True, command=CMD)
        r = await drive()
        if accepted or case == "repair":
            assert r["state"] == "AWAITING_PATCH_APPROVAL", (case, r["state"], r["reason"])
            if accepted:
                observed["test_hidden_in_next_prompt"] = "test_r1_warm" not in model.prompt_text()
                observed["before"] = [t["before"] for req in r["requirements"] for t in req["tests"]]
            else:
                assert r["items"][0]["repairs"] == 1
            decide(r, run_tests=True, command=CMD)
            r = await drive()
        if case == "withdrawn":
            observed["after_disable"] = [r["state"], r["reason_code"]]
            if r["state"] == "BLOCKED":
                ctx.agent.resume(user, rid, roles={"reviewer": {"provider_id": "author"}})
                r = await drive()
                observed["after_resume_reassign"] = [r["state"], r["reason_code"]]
                assert not peer.requests
                peer = install(ctx, "peer", [REVIEW])
                ctx.agent.resume(user, rid)
                r = await drive()
        assert r["state"] == "AWAITING_FINAL_APPROVAL", (case, r["state"], r["reason"])
        assert all(read(k) == v for k, v in BASE.items())
        observed["original_unchanged_before_final"] = True
        if docs:
            observed["review_requests"] = len(peer.requests)
            assert "Amber is 3." in peer.prompt_text()
        expect_conflict(lambda: decide(r, digest="stale"))
        r = decide(r)
        assert r["state"] == "COMPLETED" and r["result"]["applied"]
        elapsed = round(time.monotonic() - start, 3)
        actual = index(read("flags.py"))
        unexpected = set(f["path"] for f in ctx.agent.diff(user, rid)["files"]) - set(files)
        if accepted:
            unexpected = {p for p in unexpected if not p.startswith("tests/test_acceptance_")}
        assert (
            read("other.py") == BASE["other.py"]
            and read("tests/test_flags.py") == BASE["tests/test_flags.py"]
        )
        observed.update(
            solved=actual == expected
            and read("README.md") == BASE["README.md"] + ("Amber is 3.\n" if docs else "")
            and not unexpected,
            incorrect_keys=[
                k for k in sorted(set(expected) | set(actual)) if expected.get(k) != actual.get(k)
            ],
            unexpected_files=sorted(unexpected),
            original_blue_preserved=actual["blue"] == 2,
            requirements={q["key"]: q["state"] for q in r["requirements"]},
            label=r["completion"]["level_name"] if r["completion"] else None,
            tests=r["result"]["tests_text"],
            requests=r["usage"]["requests"],
            recorded_commands=len(ctx.executions.backend.ran),
            states=[
                s[0]
                for s in ctx.db.query(
                    "SELECT to_state FROM agent_events WHERE run_id=? AND to_state IS NOT NULL ORDER BY id",
                    (rid,),
                )
            ],
            seconds=elapsed,
        )
        ctx.patches.revert(pid, r["result"]["patch_id"], user)
        assert all(read(k) == v for k, v in BASE.items())
        assert not list((settings.workspaces_dir / pid / "tests").glob("test_acceptance_*"))
        observed["reverted"] = True
        if case == "repair":
            # Matched direct proposal, with no repair loop. Read the replacement as a literal only.
            install(ctx, "direct", [replies[1]])
            c = ctx.providers.route("private", RoutingPolicy(provider_id="direct"))[0]
            direct, _ = await ctx.providers.complete(
                c, ChatRequest([{"role": "user", "content": task + "\n" + OLD}], c.model)
            )
            proposed = index(direct.split("=======\n")[1].split("\n>>>>>>>")[0])
            observed["single_request"] = {
                "incorrect_keys": sorted(k for k in expected if proposed[k] != expected[k]),
                "solved": proposed == expected,
            }
        return observed
    finally:
        await ctx.shutdown()


def transcripts():
    # Same formerly failing case disappears with no edit of the test file, e.g. dynamic collection.
    before = "test.py::test_blue PASSED\ntest.py::test_red FAILED\n=== 1 failed, 1 passed in 0.01s ===\n"
    out = {}
    for case, after in {
        "disappears": "test.py::test_blue PASSED\n=== 1 passed in 0.01s ===\n",
        "skips": "test.py::test_blue PASSED\ntest.py::test_red SKIPPED\n=== 1 passed, 1 skipped in 0.01s ===\n",
        "lost_pass_control": "test.py::test_red PASSED\n=== 1 passed in 0.01s ===\n",
        "fixed_control": "test.py::test_blue PASSED\ntest.py::test_red PASSED\n=== 2 passed in 0.01s ===\n",
        "quiet": "2 passed in 0.01s\n",
    }.items():
        cmd = "pytest -q" if case == "quiet" else CMD
        prior = "1 failed, 1 passed in 0.01s\n" if case == "quiet" else before
        a = testing.read(prior, command=cmd, status="failed", exit_code=1)
        b = testing.read(after, command=cmd, status="completed", exit_code=0)
        verdict = testing.judge(b, a)
        out[case] = dict(
            report.outcome({"last_result": b.to_dict(), "last_verdict": vars(verdict)}),
            lost=verdict.lost,
            fixed=verdict.fixed,
            notes=verdict.notes,
        )
    return out


async def main():
    with tempfile.TemporaryDirectory() as td:
        reports = {"transcripts": transcripts()}
        for case in ("repair", "feature", "blind", "incomplete", "conflict", "withdrawn", "decline"):
            async with asyncio.timeout(30):
                reports[case] = await trial(case, td)
        print(json.dumps(reports, indent=2, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
