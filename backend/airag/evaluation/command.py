"""``airag eval ...``: the same evaluations as on the page, for a terminal."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

Context = Callable[[argparse.Namespace], Any]
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _say(text: str) -> None:
    """A report can come from somebody else, and a terminal obeys control characters."""
    print(_CONTROL.sub("", text))


def add(sub: Any, ctx: Context) -> None:
    ev = sub.add_parser("eval", help="test the application, or measure the answers of a model").add_subparsers(dest="action", required=True)
    a = ev.add_parser("app", help="fixed situations with scripted answers; needs no installation, no model and no network")
    a.add_argument("only", nargs="*", help="scenarios to run (default: all)")
    a.add_argument("--report", metavar="FILE", help="write the results as JSON")
    a.set_defaults(func=app)
    ev.add_parser("datasets", help="show the questions and tasks that can be asked, and check them").set_defaults(func=sets)
    r = ev.add_parser("run", help="ask a model all questions of a data set and grade the answers")
    r.add_argument("dataset")
    r.add_argument("provider_id")
    r.add_argument("--model", default="")
    r.add_argument("--times", type=int, default=1, help="how often every question is asked (1 to 5)")
    r.add_argument("--temperature", type=float, default=0.0)
    r.add_argument("--max-tokens", type=int)
    r.add_argument("--seed", type=int)
    r.add_argument("--grounding", choices=["strict", "assisted"], default="strict")
    r.add_argument("--retrieval", choices=["hybrid", "keyword", "vector"], default="hybrid")
    r.add_argument("--rerank", dest="reranker", action="store_true", help="order the passages again, as it was chosen under Admin, Embeddings")
    r.add_argument("--embedder", choices=["words", "installation"], default="words", help="words: built-in; installation: the embedding model that was chosen under Admin")
    r.add_argument("--max-cost", type=float, dest="max_cost_usd", help="pause before a request could exceed this amount in US dollars")
    r.add_argument("--user", help="whose evaluation it is (default: the first administrator)")
    r.add_argument("--yes", action="store_true", help="needed for a provider outside: send the requests. Without it, the command only says how many that would be")
    r.add_argument("--report", metavar="FILE", help="write the result without names and addresses (.json or .csv)")
    r.set_defaults(func=lambda args: run(args, ctx))
    ls = ev.add_parser("list", help="the evaluations of this installation")
    ls.add_argument("--user")
    ls.set_defaults(func=lambda args: show(args, ctx))
    c = ev.add_parser("compare", help="two evaluations beside each other: their ids, or files that --report wrote")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--user")
    c.set_defaults(func=lambda args: compare(args, ctx))


def app(args: argparse.Namespace) -> int:
    from . import apptest

    def say(r: dict[str, Any]) -> None:
        print(f"{'ok' if r['outcome'] == 'passed' else r['outcome'].upper():6} {r['id']}: {r['title']}", flush=True)
        for c in r["checks"]:
            if not c["ok"]:
                print(f"         {c['what']}: {c['got']!r}, expected {c['expected']!r}")
        if r["error"]:
            print(f"         {r['error']}")

    try:
        report = asyncio.run(apptest.run(args.only, say))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    n = report["counts"]
    print(f"\n{n['passed']} passed, {n['failed']} failed, {n['error']} broke off. {report['what']}")
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0 if n["passed"] == len(report["scenarios"]) else 1


def sets(args: argparse.Namespace) -> int:
    from .datasets import built_in

    faulty: list[str] = []
    for d in built_in(faulty).values():
        print(f"{d.id:24} {d.split:12} {len(d.cases):3} {'tasks    ' if d.kind == 'coding' else 'questions'}  {d.title}. {d.description}")
    return 1 if faulty else 0


def _user(ctx: Any, name: str | None) -> str:
    row = ctx.db.one("SELECT id FROM users WHERE username = ?", (name,)) if name else ctx.db.one("SELECT id FROM users WHERE is_admin = 1 ORDER BY created_at LIMIT 1")
    if row is None:
        raise SystemExit("error: no such user" if name else "error: there is no administrator yet")
    return str(row["id"])


def run(args: argparse.Namespace, ctx: Context) -> int:
    from .service import EvaluationError

    body = {k: getattr(args, k) for k in ("dataset", "provider_id", "model", "temperature", "max_tokens", "seed", "grounding", "retrieval", "embedder", "reranker", "max_cost_usd")} | {"repetitions": args.times}
    with ctx(args) as c:
        user = _user(c, args.user)
        try:
            p = c.evaluations.preview(body)
        except EvaluationError as exc:
            print(f"error: {exc.message}", file=sys.stderr)
            return 2
        print(f"{p['dataset']['title']} ({p['dataset']['split']}): {p['requests']} requests to {p['provider']}, model {p['config']['model']}"
              + (f", and {p['embedding_requests']} texts to embed" if p["embedding_requests"] else "")
              + f".\nAbout {p['prompt_tokens']} tokens to the model and at most {p['completion_tokens']} back. {p['cost']['text']}")
        for n in p["notes"]:
            print(f"  * {n}")
        if p["refused"]:
            print(f"error: nothing can be sent there: {p['refused']}", file=sys.stderr)
            return 2
        if p["outside"] and not args.yes:
            print(f"Text is sent to {' and '.join(p['outside'])}. Run this again with --yes to do it.")
            return 3

        async def work() -> dict[str, Any]:
            e = c.evaluations.create(user, {**body, "token": p["token"]})
            waiting = asyncio.create_task(c.evaluations.wait(e["id"]))
            try:
                while not waiting.done():
                    await asyncio.wait([waiting], timeout=5)
                    g = c.evaluations.get(user, e["id"], items=False)
                    print(f"  {g['progress']['done']} of {g['progress']['total']}", flush=True)
            except asyncio.CancelledError:  # Ctrl+C: what arrived is kept, and it can go on later
                await c.evaluations.aclose()
                raise
            return dict(c.evaluations.get(user, e["id"]))

        try:
            e = asyncio.run(work())
        except KeyboardInterrupt:
            print("\nStopped. It is kept as paused and can go on under Evaluation", file=sys.stderr)
            return 1
        if e["closed"]:
            print("This set is held out: the questions and answers are not in the report. They can be read on the page, which remembers it")
        print(f"\n{e['id']}: {e['status']}{'. ' + e['reason'] if e['reason'] else ''}")
        _numbers(e["summary"] or {})
        if args.report:
            text = c.evaluations.table(user, e["id"]) if args.report.endswith(".csv") else json.dumps(c.evaluations.report(user, e["id"]), indent=2) + "\n"
            Path(args.report).write_text(text, encoding="utf-8")
            print(f"Without names and addresses: {args.report}")
    return 0 if e["status"] in ("completed", "waiting") else 1


def _numbers(s: dict[str, Any]) -> None:
    for k in ("handled_well", "accuracy", "correct_refusal", "false_refusal", "unsupported_claims", "citation_validity", "citation_accuracy", "attribution_right"):
        r = s.get(k)
        if r and r["n"]:
            print(f"  {k.replace('_', ' '):20} {100 * r['rate']:5.1f} %  ({r['k']} of {r['n']}, 95 % interval {100 * r['ci95'][0]:.0f} to {100 * r['ci95'][1]:.0f} %)")
    if (x := s.get("retrieval")) and x["questions"]:
        print(f"  search: recall {x['recall_at_1']} / {x['recall_at_3']} / {x['recall_at_5']} at 1, 3, 5; mean reciprocal rank {x['mrr']} ({x['questions']} questions)")
    if (p := s.get("performance")) and p["requests"]:
        print(f"  first word after {p['first_token_ms']['p50']} ms, answer after {p['ms']['p50']} ms (middle values), {p['tokens_per_second']} tokens per second")


def show(args: argparse.Namespace, ctx: Context) -> int:
    with ctx(args) as c:
        for e in c.evaluations.list(_user(c, args.user)):
            s = e["summary"] or {}
            score = f"{s.get('passed')} of {s.get('answers')} passed" if e["kind"] == "app" else f"{100 * s['handled_well']['rate']:.0f} % handled well" if (s.get("handled_well") or {}).get("n") else ""
            _say(f"{e['id']}  {e['status']:10} {e['evidence']:10} {e['progress']['done']}/{e['progress']['total']}  {e['title']}  {score}")
    return 0


def _file(name: str) -> dict[str, Any] | None:
    p = Path(name)
    if not p.is_file():
        return None
    try:
        r: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
        if "scenarios" in r:  # from ``airag eval app``
            r |= {"evidence": "app", "items": [{"case_id": s["id"], "repetition": 1, "status": "done", "outcome": s["outcome"], "result": {"fingerprint": s["fingerprint"]}} for s in r["scenarios"]]}
        if r["kind"] not in ("app", "quality") or not all(isinstance(i["case_id"], str) and isinstance(i["result"], dict) and i["status"] and i["repetition"] for i in r["items"]):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise SystemExit(f"error: {name} is not a report of an evaluation") from exc
    return r


def compare(args: argparse.Namespace, ctx: Context) -> int:
    from . import measures
    from .service import EvaluationError

    a, b = _file(args.a), _file(args.b)
    if a is None or b is None:
        with ctx(args) as c:
            user = _user(c, args.user)
            try:
                a, b = a or c.evaluations.report(user, args.a), b or c.evaluations.report(user, args.b)
            except EvaluationError as exc:
                print(f"error: {exc.message}", file=sys.stderr)
                return 2
    try:
        d = measures.compare(a, b)
    except (KeyError, TypeError, AttributeError, ValueError):
        print("error: one of the reports is damaged, or was written by another version", file=sys.stderr)
        return 2
    for n in d["notes"]:
        _say(f"* {n}")
    for k, v in (d.get("numbers") or {}).items():
        word = "the same" if v["good"] is None else "better" if v["good"] else "WORSE"
        print(f"  {k.replace('_', ' '):20} {100 * v['a']['rate']:5.1f} %  ->  {100 * v['b']['rate']:5.1f} %  {word}")
    for title, key in (("worse", "worse"), ("better", "better"), ("observed differently", "observed_differently")):
        if d.get(key):
            _say(f"{title}: {', '.join(d[key])}")
    if d.get("missing"):
        _say(f"no result in the second: {', '.join(d['missing'])}")
    for k, (x, y) in (d.get("settings") or {}).items():
        _say(f"  setting {k}: {x} -> {y}")
    good = d["comparable"] and not d.get("worse") and not d.get("missing")
    print("Nothing got worse." if good else "Something got worse." if d.get("worse") else "Nobody can say from this whether something got worse.")
    return 0 if good else 1
