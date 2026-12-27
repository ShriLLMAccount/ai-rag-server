#!/usr/bin/env python3
"""Does the agent still find the right files when a project grows? Synthetic Python projects of 10 to 500 (retrieval: 2,000) files.

Every project is generated from a fixed seed: one package per subject (orders, vouchers ...), each with layers that import each other
(api -> service -> rules and store). For each project there are tasks whose files are known by construction:

* named: the task names a function
* described: the task repeats what the documentation of a function says, in another form
* outer: the task tells what a user of the interface sees; the mistake is two imports further in
* callers: a changed signature, so every file that calls the function belongs to it
* other words: the task uses none of the words of the code. A search by words cannot find these; they show the limit

No model is involved: this measures what a request to a model would contain, not what a model does with it.

    python scripts/repo_scale.py --out result.json            # --app-root PATH for another version
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SUBJECTS = (
    "order invoice customer product shipment payment refund voucher warehouse supplier employee ticket subscription contract campaign report booking vehicle"
    " tour meter sensor alarm recipe course exam patient ward prescription library loan member parcel driver garage tenant lease auction bid festival stage"
    " museum exhibit greenhouse harvest reactor turbine glacier volcano orchestra concert"
).split()
OTHER = {  # words for a subject that do not occur in the code
    "order": "purchases", "invoice": "bills", "customer": "clients", "product": "articles", "shipment": "consignments", "payment": "money received", "voucher": "coupons",
    "employee": "staff", "vehicle": "cars", "subscription": "memberships", "supplier": "vendors", "warehouse": "depots",
}
RULES = [  # function, documentation, task that describes it in another form
    ("may_cancel_{s}", "A {s} can be cancelled until {n} days before it begins.", "Cancelling a {s} has to be possible up to {m} days before the beginning, not {n}."),
    ("late_fee_for_{s}", "Fee in cents for a late {s}: {n} per started week, at most ten weeks.", "The late fee of a {s} should be capped at twenty started weeks."),
    ("priority_of_{s}", "Priority of a {s}: urgent ones first, then by age in hours.", "Two urgent {s} entries of the same age should be sorted by their number."),
    ("round_{s}_weight", "Weight of a {s} in kilograms, rounded up to {n} grams.", "The weight of a {s} is rounded up to {n} grams; it has to be rounded to the nearest {n} grams."),
]


def generate(files: int, seed: int) -> tuple[dict[str, str], list[dict[str, Any]]]:
    rng = random.Random(seed)  # noqa: S311 - reproducible projects, no secrets
    more = ["export", "notify", "jobs", "forms", "stats", "archive", "limits", "labels", "events", "audit", "sync", "cache", "search", "history", "access", "texts"]
    subjects: list[str] = []
    out: dict[str, str] = {"README.md": "# Shop\n\nOne package for each subject. `api` calls `service`, `service` calls `rules` and `store`.\n"}
    tasks: list[dict[str, Any]] = []
    depth = 2 + max(0, files - 200) // 60  # large projects also have more modules for each subject
    pool = [*SUBJECTS, *(f"{a}_{b}" for a in SUBJECTS for b in ("group", "plan", "note"))]
    for s in pool:
        if len(out) >= files - 5 and subjects:
            break
        subjects.append(s)
        n = {k: rng.choice([5, 10, 15, 20, 30, 45]) for k in range(len(RULES))}
        rules = [f'"""What is allowed and what it costs, for one {s}."""\n\nimport math\n']
        for k, (name, doc, _) in enumerate(RULES):
            f, d = name.format(s=s), doc.format(s=s, n=n[k])
            body = [f"    return item['days_left'] >= {n[0]}", f"    return min(10, math.ceil(item['days_late'] / 7)) * {n[1]}",
                    "    return (0 if item['urgent'] else 1, -item['age_hours'])", f"    return math.ceil(item['grams'] / {n[3]}) * {n[3]} / 1000"][k]
            rules.append(f'\ndef {f}(item):\n    """{d}"""\n{body}\n')
        out[f"shop/{s}/__init__.py"] = ""
        out[f"shop/{s}/rules.py"] = "\n".join(rules)
        out[f"shop/{s}/store.py"] = (
            f'"""Keeps every {s} in memory."""\n\n_ITEMS = {{}}\n\n\ndef save_{s}(item):\n    """Store or replace one {s}."""\n    _ITEMS[item["id"]] = item\n\n\n'
            f'def find_{s}(number):\n    """One {s}, or None."""\n    return _ITEMS.get(number)\n\n\ndef all_{s}_entries():\n    return list(_ITEMS.values())\n')
        out[f"shop/{s}/service.py"] = (
            f'"""Work with a {s}."""\n\nfrom shop.{s}.rules import late_fee_for_{s}, may_cancel_{s}, priority_of_{s}\nfrom shop.{s}.store import all_{s}_entries, find_{s}, save_{s}\n\n\n'
            f'def cancel_{s}(number):\n    """Cancel one {s} if the rules allow it."""\n    item = find_{s}(number)\n    if item is None or not may_cancel_{s}(item):\n        return False\n    item["cancelled"] = True\n    save_{s}(item)\n    return True\n\n\n'
            f'def queue_of_{s}():\n    """All open entries, the most important one first."""\n    return sorted((x for x in all_{s}_entries() if not x.get("cancelled")), key=priority_of_{s})\n\n\n'
            f'def amount_due_{s}(number):\n    item = find_{s}(number)\n    return item["price"] + late_fee_for_{s}(item) + late_fee_for_{s}(item)\n')
        out[f"shop/{s}/api.py"] = (
            f'"""Interface for a {s}: the functions that the web server calls."""\n\nfrom shop.{s} import service\n\n\ndef get_due(number):\n    """GET /{s}/<number>/due"""\n    return {{"due": service.amount_due_{s}(number)}}\n\n\n'
            f'def delete(number):\n    """DELETE /{s}/<number>"""\n    return {{"ok": service.cancel_{s}(number)}}\n')
        callers = []
        for m in more[:depth]:
            uses = rng.random() < 0.6
            line = f"from shop.{s}.rules import round_{s}_weight\n" if uses else ""
            out[f"shop/{s}/{m}.py"] = f'"""{m.capitalize()} of one {s}."""\n\n{line}\n\ndef {m}_{s}(item):\n    """{m.capitalize()} for a {s}."""\n    return {{"id": item["id"], "weight": {f"round_{s}_weight(item)" if uses else "None"}}}\n'
            callers += [f"shop/{s}/{m}.py"] if uses else []
        out[f"tests/test_{s}_rules.py"] = f"from shop.{s}.rules import may_cancel_{s}\n\n\ndef test_cancel():\n    assert may_cancel_{s}({{'days_left': 99}})\n"
        rule = f"shop/{s}/rules.py"
        k = rng.randrange(4)
        say = s.replace("_", " ")
        tasks += [
            {"kind": "named", "text": f"`late_fee_for_{s}` has to accept items without `days_late` and return 0 for them.", "files": [rule]},
            {"kind": "described", "text": RULES[k][2].format(s=say, n=n[k], m=n[k] + 3), "files": [rule]},
            {"kind": "outer", "text": f"GET /{s}/<number>/due answers with an amount that is too high: the late fee is counted twice.", "files": [f"shop/{s}/service.py"]},
        ]
        if callers:
            tasks.append({"kind": "callers", "text": f"`round_{s}_weight` gets a second parameter `unit`. Pass \"kg\" at every place that calls it.", "files": [rule, *callers]})
        if s in OTHER:
            tasks.append({"kind": "other words", "text": f"People want to withdraw {OTHER[s]} at the last moment as well.", "files": [rule]})
    out = dict(list(out.items())[: max(files, 8)]) if len(out) > files + 12 else out
    tasks = [t for t in tasks if all(f in out for f in t["files"])]
    picked = []
    for kind in dict.fromkeys(t["kind"] for t in tasks):
        same = [t for t in tasks if t["kind"] == kind]
        picked += rng.sample(same, min(12, len(same)))
    return out, picked


def requests(agent: Any, pid: str, task: dict[str, Any], window: int) -> dict[str, Any]:
    """What the first request for the change contains if no plan was made, and how large it is."""
    from airag.agent import prompts
    from airag.agent.context import build, room_for_input
    from airag.db import dumps
    from airag.retrieval.chunking import estimate_tokens

    room, _ = room_for_input(window, 3000)
    run = {"id": "none", "title": task["text"][:120], "request_text": task["text"], "spec_text": "", "spec_sha256": "", "kind": "feature", "project_id": pid,
           "copy_id": pid, "strategy_json": "{}", "work_json": "{}", "options_json": "{}", "result_json": "{}", "baseline_json": "{}"}
    item = {"id": "none", "seq": 1, "key": "1", "title": task["text"][:120], "description": "", "files_json": "[]", "depends_json": "[]", "covers_json": "[]", "role": "implementer", "repairs": 0}
    b = agent.briefing
    system = prompts.system("implementer", tools=[*prompts.READ_TOOLS, *prompts.END_TOOLS], rules=b.rules(run, {}, repair=False))
    left = room - estimate_tokens(system) - 20
    built = build(b.for_work(run, {}, item, left, result=None, verdict=None)[0], left)
    shown = {p.ref: p.mode for p in built.included if p.kind == "file"}
    assert dumps(shown)
    return {"tokens": built.used + estimate_tokens(system), "whole": sum(shown.get(f) == "complete" for f in task["files"]), "any": sum(f in shown for f in task["files"]),
            "named": sum(f in built.text or bool(re.search(rf"[{{, /]{re.escape(f.split('/')[-2])}[,}}/].*?[ ]{re.escape(f.split('/')[-1])}", built.text)) for f in task["files"])}


def measure(size: int, seed: int, window: int) -> dict[str, Any]:
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.db import now
    from airag.retrieval.chunking import estimate_tokens

    project, tasks = generate(size, seed)
    tmp = Path(tempfile.mkdtemp(prefix="repo-scale-"))
    try:
        ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_LOG_JSON": "false", "AIRAG_LOG_LEVEL": "ERROR"}))
        uid, pid = ctx.auth.create_user("evaluser", "synthetic-password-1234").id, "p_" + "7" * 32
        ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)", (pid, uid, "eval", now(), now()))
        ws = Path(ctx.workspace.ensure(pid))
        for p, text in project.items():
            (ws / p).parent.mkdir(parents=True, exist_ok=True)
            (ws / p).write_text(text)
        repo, t0 = ctx.agent.repo, time.perf_counter()
        repo.update(pid)
        t1 = time.perf_counter()
        repo.update(pid)
        t2 = time.perf_counter()
        out: dict[str, Any] = {"files": len(project), "tokens of all files": estimate_tokens("\n".join(project.values())), "map first s": round(t1 - t0, 2), "map again s": round(t2 - t1, 3),
                               "database MB": round(sum(f.stat().st_size for f in (tmp / "data").rglob("*.db*")) / 1e6, 1), "kinds": {}}
        took, made, tokens = [], [], []
        for t in tasks:
            a = time.perf_counter()
            ranked = [p for p, _, _ in repo.graph(pid).rank(t["text"], 10)]
            b = time.perf_counter()
            r = requests(ctx.agent, pid, t, window) if size <= 500 else None
            took.append(b - a)
            made.append(time.perf_counter() - b)
            k = out["kinds"].setdefault(t["kind"], {"tasks": 0, "all come first": 0, "all in the first 10": 0, "in request": 0, "complete in request": 0, "path can be read off": 0, "missed": []})
            k["tasks"] += 1
            k["all come first"] += set(t["files"]) <= set(ranked[: max(3, len(t["files"]))])
            k["all in the first 10"] += set(t["files"]) <= set(ranked)
            if r:
                k["in request"] += r["any"] == len(t["files"])
                k["complete in request"] += r["whole"] == len(t["files"])
                k["path can be read off"] += r["named"] == len(t["files"])
                tokens.append(r["tokens"])
                if r["any"] < len(t["files"]) and len(k["missed"]) < 3:
                    k["missed"].append({"task": t["text"], "files": t["files"], "first": ranked[:5]})
        out |= {"rank ms": round(1000 * statistics.median(took), 1), "request ms": round(1000 * statistics.median(made), 1),
                "request tokens (median)": round(statistics.median(tokens)) if tokens else None, "request tokens (largest)": max(tokens, default=None)}
        ctx.db.close()
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", default="10,50,100,500,2000")
    ap.add_argument("--seed", type=int, default=6)
    ap.add_argument("--window", type=int, default=12000)
    ap.add_argument("--app-root", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    sys.path.insert(0, str((Path(a.app_root).resolve() if a.app_root else ROOT) / "backend"))
    rows = [measure(int(s), a.seed, a.window) for s in a.sizes.split(",")]
    keys = [k for k in rows[0] if k != "kinds"]
    print("| | " + " | ".join(str(r["files"]) for r in rows) + " |\n|---|" + "---|" * len(rows))
    for k in keys[1:]:
        print(f"| {k} | " + " | ".join("–" if r[k] is None else str(r[k]) for r in rows) + " |")
    for kind in dict.fromkeys(k for r in rows for k in r["kinds"]):
        for what in ("all come first", "all in the first 10", "in request", "complete in request", "path can be read off"):
            print(f"| {kind}: {what} | " + " | ".join(f"{r['kinds'][kind][what]} of {r['kinds'][kind]['tasks']}" if kind in r["kinds"] and (what.startswith("all") or r["request tokens (median)"]) else "–" for r in rows) + " |")
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
