"""Question 6: the eight tasks with a real model at an OpenAI-compatible address, with the assistant and with one plain request, judged by the same
acceptance tests, which no model sees.

    AIRAG_REVIEW_BASE_URL=http://127.0.0.1:PORT/v1 AIRAG_REVIEW_MODEL=NAME python real_model_tasks.py --run-model-code [--minutes 30] [--out real.jsonl]
    python real_model_tasks.py --table real.jsonl

Ways (--ways): assistant (settings of a person who changes nothing in the form, and approves everything), single (one request with all files of the
project in the application's own format, no second try), single_retry (the same, but asked once more if the answer cannot be used, with the reason),
markdown (one request, files as a heading with a code block, read leniently: what a person gets who uses a plain chat). **markdown is the fair
comparison**: small models copy the marks around the files in "single", and such answers cannot be used.
One JSON line for each task and way. Start it again and it goes on: finished pairs are left out, pairs that ended with an error of this script or of the
connection are tried again. A pair that reaches the time limit counts as finished ("time").

WARNING: programs that the model writes are run on this machine, as the present user and WITHOUT a container (the test runner of the project's own
tests, a temporary directory, no variables except PATH). Start this script inside of a throw-away container or virtual machine only. It does nothing without
--run-model-code. Files that a model names outside of the project are refused by the check of the application.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

from lab import fresh, open_lab, options, says
from tasks import TASKS, accepted, run_tests

from airag.agent import proposal
from airag.agent.protocol import parse_answer
from airag.providers.base import ChatRequest, GenerationParams, ProviderConfig
from airag.providers.registry import RoutingPolicy

PLAIN = """You are a careful programmer. You get a task and all files of a small Python project. Make the change that the task asks for.

Write each file that you change or add completely, in exactly this form, without a Markdown fence:
<<<FILE path/of/the/file.py
the complete new text of the file
FILE>>>

For a file with more than 160 lines give only the places that change:
<<<EDIT path/of/the/file.py
<<<<<<< SEARCH
some lines exactly as they are in the file
=======
the new lines
>>>>>>> REPLACE
EDIT>>>

Do everything that the task asks for and nothing else. Do not change existing tests."""
MARKDOWN = """You are a careful programmer. You get a task and all files of a small Python project. Make the change that the task asks for.

For each file that you change or add, write its path as a heading and then the complete new text of the file in a code block, like this:

### path/of/the/file.py
```python
the complete new text of the file
```

Do everything that the task asks for and nothing else. Do not change existing tests."""
ANSWER = "Decide this yourself from the words of the task. There is nobody who can say more."


def connect(h, a):
    cfg = {"timeout_s": a.request_seconds, "models": [{"id": a.model, "context_length": a.context, "max_output_tokens": a.answer}], "default_model": a.model, "max_retries": 0}
    h.ctx.providers.upsert(ProviderConfig(id="coder", kind="openai_compatible", display_name="coder", locality="local", base_url=a.url, approved_classifications=["public", "private"], config=cfg))


def judged(t, h, pid):
    """Reads the bytes itself: a model can write anything."""
    root = h.ctx.settings.workspaces_dir / pid
    files = {p.relative_to(root).as_posix(): p.read_bytes().decode("utf-8", "replace") for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts}
    original = {**files, **{k: v for k, v in t.project.items() if k.startswith("tests/")}}  # nobody helps a program by changing the given tests
    return {"hidden": accepted(files, t), "visible": run_tests(original, " ".join(k for k in t.project if k.startswith("tests/")))[0] == 0,
            "changed": sorted(k for k in files.keys() | t.project.keys() if files.get(k) != t.project.get(k))}


async def assistant(t, h, a, note):
    p = h.project(t.project)
    note["pid"] = p["id"]
    limits = {"request_timeout_s": a.request_seconds, "context_tokens": a.context, "answer_tokens": a.answer}
    r = h.create(p, t.request, kind=t.kind, strategy="auto", plan="auto", acceptance_tests="auto", add_tests=True, budget=limits)
    note["rid"], asked, stops = r["id"], 0, []
    r = await h.agent_settle(r)
    for _ in range(60):
        if r["state"] in ("BLOCKED", "PAUSED"):
            stops.append(r["reason_code"])
            if r["reason_code"] != "question" or asked >= 2:
                break
            asked += 1
            r = h.agent.resume(h.user, r["id"], note=ANSWER)
        elif r["approval"] is None:
            break
        else:
            r = h.decide(r, **options(r))
        r = await h.agent_settle(r)
    s = says(r)
    return {"state": s["state"], "reason_code": s["code"], "reason": s["reason"], "applied": s["applied"], "says_tests_pass": s["verified"], "tests_text": s["tests_text"], "level": s["level"], "level_text": s["level_text"],
            "points": s["points"], "strategy": r["strategy"]["name"], "repairs": s["repairs"], "stops": stops, "questions": asked, **{k: r["usage"][k] for k in ("requests", "input_tokens", "output_tokens")}}


async def single(t, h, a, note, *, retry=False):
    p = h.project(t.project)
    note["pid"] = p["id"]
    cand = h.ctx.providers.route("private", RoutingPolicy(provider_id="coder", model=a.model))[0]
    files = "\n".join(f"<<<DATA {k}\n{v}DATA>>>" for k, v in t.project.items())
    talk = [{"role": "system", "content": PLAIN}, {"role": "user", "content": f"# Task\n{t.request}\n\n# Files of the project\n{files}"}]
    used, n, errors = Counter(), 0, []
    while True:
        n += 1
        info: dict = {}
        text, usage = await h.ctx.providers.complete(cand, ChatRequest(messages=talk, model=cand.model, params=GenerationParams(max_tokens=a.answer, temperature=0.1), timeout_s=float(a.request_seconds)), info=info)
        used.update({"input_tokens": usage.get("prompt_tokens") or 0, "output_tokens": usage.get("completion_tokens") or 0})
        ans = parse_answer(text, known_paths=set(t.project), finish_reason=info.get("finish_reason", "stop"))
        checked = proposal.check(ans.changes, lambda q: h.ctx.patches.current_text(p["id"], q), proposal.Boundaries()) if ans.changes else None
        errors = [*ans.errors, *(checked.errors if checked else ["no change in the answer"]), *(["the answer was cut off"] if ans.truncated else [])]
        if not errors or not retry or n > 1:
            break
        talk += [{"role": "assistant", "content": text}, {"role": "user", "content": "This answer cannot be used: " + "; ".join(errors)[:1500] + "\nSend the complete change again."}]
    if not errors:
        for path, new in checked.edits.items():
            if new is None:
                h.ctx.workspace.delete(p["id"], path)
            else:
                h.ctx.workspace.write(p["id"], path, new)
    return {"state": "UNUSABLE" if errors else "APPLIED", "reason": "; ".join(errors)[:400], "applied": not errors, "requests": n, **used}


async def markdown(t, h, a, note):
    p = h.project(t.project)
    note["pid"] = p["id"]
    cand = h.ctx.providers.route("private", RoutingPolicy(provider_id="coder", model=a.model))[0]
    files = "\n\n".join(f"### {k}\n```\n{v}```" for k, v in t.project.items())
    text, usage = await h.ctx.providers.complete(cand, ChatRequest(messages=[{"role": "system", "content": MARKDOWN}, {"role": "user", "content": f"# Task\n{t.request}\n\n# Files of the project\n\n{files}"}],
                                                                   model=cand.model, params=GenerationParams(max_tokens=a.answer, temperature=0.1), timeout_s=float(a.request_seconds)))
    new = {}
    for m in re.finditer(r"(?:^|\n)[#*\s]*`?([\w./-]+\.\w+)`?[*:]*[ \t]*\n+```[\w+-]*\n(.*?)\n?```", text, re.DOTALL):
        path = m[1].removeprefix("./")
        if not path.startswith("/") and ".." not in path.split("/"):
            new[path] = m[2] + "\n"
    for path, body in new.items():
        h.ctx.workspace.write(p["id"], path, body)
    return {"state": "APPLIED" if new else "UNUSABLE", "reason": "" if new else "no file with a heading and a code block in the answer", "applied": bool(new), "requests": 1,
            "input_tokens": usage.get("prompt_tokens") or 0, "output_tokens": usage.get("completion_tokens") or 0, "text": text[:6000]}


WAYS = {"markdown": markdown, "assistant": assistant, "single": single, "single_retry": lambda *x: single(*x, retry=True)}


async def one(t, way, a):
    t0, note = time.monotonic(), {}
    row = {"task": t.id, "way": way, "model": a.model, "context": a.context, "answer": a.answer, "minutes": a.minutes}
    with fresh() as tmp:
        h = await open_lab(tmp)
        connect(h, a)

        async def settle(run):  # without the limit of 60 seconds that the harness of the tests has
            await h.agent.engine.drive(run["id"])
            return h.agent.get(h.user, run["id"])

        h.agent_settle = settle
        try:
            async with asyncio.timeout(a.minutes * 60):
                row |= await WAYS[way](t, h, a, note)
        except TimeoutError:
            row |= {"state": "TIME", "applied": False, "reason": f"not finished within {a.minutes} minutes"}
            if note.get("rid"):
                r = h.agent.get(h.user, note["rid"])
                row |= {"stopped in": r["state"], **{k: r["usage"][k] for k in ("requests", "input_tokens", "output_tokens")}}
        except Exception as exc:  # noqa: BLE001 - written into the result, and tried again at the next start
            row |= {"state": "ERROR", "applied": False, "reason": f"{type(exc).__name__}: {exc}"[:400], "where": traceback.format_exc()[-600:]}
        try:
            row |= judged(t, h, note["pid"]) if "pid" in note else {"hidden": False, "visible": False, "changed": []}
        finally:
            await h.ctx.agent.aclose()
            h.ctx.db.close()
    if row.get("reason_code") in ("provider", "rate_limited"):
        row["state"] = "ERROR"
    row["seconds"] = round(time.monotonic() - t0, 1)
    row["outcome"] = {"ERROR": "error", "TIME": "time", "UNUSABLE": "unusable"}.get(row["state"]) or ("solved" if row["applied"] and row["hidden"] and row["visible"] else "wrong" if row["applied"] else "gave up")
    return row


def read(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def table(path):
    by = defaultdict(dict)
    for r in read(path):
        by[(r["model"], r["way"])][r["task"]] = r  # the last line of a pair counts
    for (model, way), rows in sorted(by.items()):
        rs = [r for r in rows.values() if r["outcome"] != "error"]
        claims = [r for r in rs if r.get("says_tests_pass") and r["applied"]]
        full = [r for r in rs if r.get("level") == "verified" and r["applied"]]
        print(json.dumps({"model": model, "way": way, "tasks": len(rs), "outcomes": Counter(r["outcome"] for r in rs), "says tests pass": len(claims), "of them wrong": sum(r["outcome"] != "solved" for r in claims),
                          "says all verified": len(full), "of them wrong ": sum(r["outcome"] != "solved" for r in full), "mean input tokens": round(sum(r.get("input_tokens", 0) for r in rs) / max(1, len(rs))),
                          "mean requests": round(sum(r.get("requests", 0) for r in rs) / max(1, len(rs)), 1), "mean seconds": round(sum(r["seconds"] for r in rs) / max(1, len(rs)), 1), "errors, to be repeated": len(rows) - len(rs)}))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path("real.jsonl"))
    p.add_argument("--table", type=Path)
    p.add_argument("--ways", default="assistant,single")
    p.add_argument("--tasks", default="", help="beginnings of names, for example t1,t4")
    p.add_argument("--minutes", type=float, default=30, help="for one task and way")
    p.add_argument("--request-seconds", type=int, default=1200)
    p.add_argument("--context", type=int, default=8192, help="must not be more than what the server was started with")
    p.add_argument("--answer", type=int, default=3000)
    p.add_argument("--run-model-code", action="store_true")
    a = p.parse_args()
    if a.table:
        return table(a.table)
    a.url, a.model = os.environ.get("AIRAG_REVIEW_BASE_URL", ""), os.environ.get("AIRAG_REVIEW_MODEL", "")
    if not a.url or not a.model:
        sys.exit("set AIRAG_REVIEW_BASE_URL and AIRAG_REVIEW_MODEL")
    if not a.run_model_code:
        sys.exit("programs of the model would be run here without a container. Read the warning at the top, then add --run-model-code")
    ways = [w.strip() for w in a.ways.split(",") if w.strip()]
    if unknown := set(ways) - set(WAYS):
        sys.exit(f"unknown: {unknown}")
    tasks = [t for t in TASKS if not a.tasks or t.id.startswith(tuple(a.tasks.split(",")))]
    done = {(r["task"], r["way"], r["model"]) for r in read(a.out) if r["outcome"] != "error"}
    for t in tasks:  # task by task, so that an early end leaves complete pairs
        for way in ways:
            if (t.id, way, a.model) in done:
                print(f"{t.id} {way}: there already", flush=True)
                continue
            row = asyncio.run(one(t, way, a))
            with a.out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"{t.id} {way}: {row['outcome']} hidden={row['hidden']} requests={row.get('requests')} {row['seconds']} s {row.get('reason', '')[:160]}", flush=True)
    table(a.out)


if __name__ == "__main__":
    main()
