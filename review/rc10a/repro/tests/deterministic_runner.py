"""Deterministic verification runner: the same synthetic work, again and again under different conditions, and are the results the same?

What it does (child process, one fresh installation each): uploads 12 fixed documents, indexes them with fixed vectors from a small server on
this computer, searches in 3 modes, asks a scripted model with citations, spends a small budget at a pretended paid provider, applies and
rejects a patch, drives one scripted agent run to its end (its tests really run, by the test-only LocalRunner of tests/fixtures) and leaves a
second one waiting, then restarts the installation, then makes a backup, restores it and starts it again. Every part gives a normalized record.
The parent compares the hashes of the records between the conditions. No provider and no other computer is contacted; no model is involved.

Run:   AIRAG_SRC=/path/to/ai-rag-server python deterministic_runner.py [--quick] [--python /usr/bin/python3.11=/path/venv/bin/python ...] [--json out.json]
       python deterministic_runner.py --child        (one run, prints its normalized record)
Prints PASS or DIFFERENT for every condition and part; ends with 1 if a condition that should make no difference made one.

What is normalized, and why (everything else has to be equal byte for byte):
  random ids   ``x_`` + 32 hex digits, lease ids, tokens, container names: random by design. They become <x1>, <x2> ... in the order of their first
               appearance inside a part, so that "the same id twice" and "two different ids" stay distinguishable.
  row numbers  chunk ids are kept in the part ``rows`` only; citations name them, and they are replaced by path#ordinal.
  times        values of columns that end in _at, mtime, ts, seconds, ms: they are moments of the run. The part ``times`` checks their order instead.
  approval digests  of plans and results contain the random id of the run; they are replaced, but the digests of patch texts are compared.
  durations    "in 0.03s" of pytest, and numbers of milliseconds in reports.
  paths        the temporary directory of the run.
  scores       rounded to 9 decimals (the application stores 5 in citations): BLAS kernels may differ in the last bit between processors.
"""
import argparse
import asyncio
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SRC = pathlib.Path(os.environ.get("AIRAG_SRC") or pathlib.Path(__file__).resolve().parents[2]).resolve()
WORDS = ["ferry", "winter", "price", "boat", "crew", "harbour", "ticket", "storm", "retry", "invoice", "motor", "lamp"]
DOCS = {
    "harbour/prices.md": "# Prices\n\nA ticket for the ferry costs 9 euros.\n\n## Winter\n\nIn winter the price is 7 euros.\n",
    "harbour/crew.md": "# Crew\n\nThe Tern sails with a crew of three. The Heron needs four.\n",
    "harbour/storm.md": "# Storm\n\nThe ferry stays in the harbour if the wind is stronger than 17 metres per second.\n",
    "twin-a.md": "The spare lamp is kept in the blue box.\n",
    "twin-b.md": "The spare lamp is kept in the blue box.\n",
    "twin-c.md": "The spare lamp is kept in the blue box.\n",
    "motor.py": "def start_motor(retry_limit=3):\n    \"\"\"Starts the motor of the boat; gives up after retry_limit tries.\"\"\"\n    return retry_limit\n\n\n"
                "class InvoiceBook:\n    def total(self, lines):\n        return sum(lines)\n",
    "table.csv": "boat,seats,motor\nHeron,12,diesel\nTern,8,electric\nPlover,6,none\n",
    "turkish.md": "# INSTALLATION\n\nThe TICKET MACHINE IN IZMIR prints an INVOICE. İstanbul'da KIŞ tarifesi.\n",
    "long.md": "# Log\n\n" + "".join(f"Day {i}: the boat left the harbour with {i % 7} passengers and a storm lamp.\n" for i in range(120)),
    "secret.md": "The key is " + "AKIA" + "Q" * 16 + " and must not be found.\n",
    "empty.md": "\n",
}
QUESTIONS = ["price of a ticket in winter", "spare lamp", "crew of the Tern", "retry limit motor", "InvoiceBook", "TICKET MACHINE IN IZMIR", "storm harbour", "zeppelin"]


def vector(text):
    """Fixed: how often each of 12 words occurs, and a constant so that no vector is zero."""
    low = text.casefold()
    return [float(low.count(w)) for w in WORDS] + [0.25]


class Fake(BaseHTTPRequestHandler):
    """Embeddings from ``vector`` and answers of a pretended paid model: 1000 tokens in, 1000 out."""

    def log_message(self, *a):
        pass

    def _send(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(json.dumps({"data": [{"id": "m"}]}).encode())

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/embeddings"):
            return self._send(json.dumps({"data": [{"index": i, "embedding": vector(t)} for i, t in enumerate(asked["input"])]}).encode())
        parts = [{"id": "gen-1", "choices": [{"index": 0, "delta": {"content": "seven euros"}}]}, {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                 {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 1000, "total_tokens": 2000}}]
        self._send(b"".join(b"data: " + json.dumps(p).encode() + b"\n\n" for p in parts) + b"data: [DONE]\n\n", "text/event-stream")


class Moved:
    """time.time with a start of our choice; it runs on like the real one and can be moved forward."""

    def __init__(self, start):
        self.real = time.time
        self.off = start - self.real() if start else 0.0

    def __call__(self):
        return self.real() + self.off


class Norm:
    ID = re.compile(r"\b([a-z]{1,3})_([0-9a-f]{32})\b")

    def __init__(self, root, chunks):
        self.root, self.chunks, self.names = str(root), chunks, {}

    def text(self, s):
        s = s.replace(self.root, "<root>")
        s = self.ID.sub(lambda m: self.names.setdefault(m.group(0), f"<{m.group(1)}{len(self.names) + 1}>"), s)
        s = re.sub(r"\bin \d+\.\d+s\b", "in <t>s", s)
        s = re.sub(r"airag-backup-\d{8}T\d{6}Z(-\d+)?", "airag-backup-<time>", s)
        return re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d UTC", "<time>", s)

    def __call__(self, v, key=""):
        if key.endswith(("_at", "_ms", "_s")) or key in ("mtime", "ts", "seconds", "duration", "took", "at", "elapsed"):
            return None if v is None else "<time>"
        if key in ("chunk_id",):
            return self.chunks.get(v, v)
        if key in ("digest", "tested_content", "seal", "fingerprint"):
            return "<digest>" if v else v
        if isinstance(v, dict):
            return {self.text(str(k)): self(x, str(k)) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [self(x) for x in v]
        if isinstance(v, float):
            return round(v, 9)
        if isinstance(v, str):
            if v[:1] in "{[" and key.endswith("json"):
                return self(json.loads(v))
            return self.text(v)
        return v


def child(order, start, jump):
    sys.path[:0] = [str(SRC / "backend"), str(SRC / "workers" / "common"), str(SRC / "tests")]
    clock = Moved(start)
    if start:
        time.time = clock
    from fastapi.testclient import TestClient

    from airag.api.app import create_app
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.evaluation.scripted import citing, install
    from airag.ops.backup import create_backup, restore_backup
    from airag.providers.base import ProviderConfig
    from fixtures.agent_harness import FIX, PLAN, Harness

    fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{fake.server_port}/v1"
    out, password = {}, "synthetic-password-for-a-test"
    with tempfile.TemporaryDirectory(prefix="airag-det-") as tmp:
        root = pathlib.Path(tmp)

        def open_(name):
            return build_context(load_settings(env={"AIRAG_DATA_DIR": str(root / name), "AIRAG_LOG_JSON": "false", "AIRAG_ALLOWED_HOSTS": "testserver"}))

        def rows(ctx, sql, *a):
            return [dict(r) for r in ctx.db.query(sql, a)]

        def norm(ctx):
            return Norm(root, {r["id"]: f"{r['path']}#{r['ordinal']}" for r in rows(ctx, "SELECT id, path, ordinal FROM chunks")})

        def client(ctx):
            c = TestClient(create_app(ctx, background=False), base_url="http://testserver")
            c.__enter__()
            r = c.post("/api/auth/login", json={"username": "owner", "password": password})
            assert r.status_code == 200, r.text
            c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            return c

        def searches(c, ctx, pid):
            n, found = norm(ctx), {}
            for mode in ("keyword", "vector", "hybrid"):
                for q in QUESTIONS:
                    r = c.post(f"/api/projects/{pid}/search", json={"query": q, "mode": mode, "top_k": 6}).json()
                    found[f"{mode}: {q}"] = [[x["path"], x["start_line"], x["end_line"], x["symbol"], x["score"], x["retrievers"]] for x in r["results"]]
                    found[f"{mode}: {q} info"] = n({k: v for k, v in r["info"].items() if k != "embedder"})
            return found

        def state(ctx):
            """Everything that has to survive a restart and a restore."""
            n = norm(ctx)
            return {
                "documents": n(rows(ctx, "SELECT path, title, source, mime, language, size, sha256, classification, status, error, chunk_count, redactions, chunk_format"
                                         " FROM documents ORDER BY path")),
                "passages": n(rows(ctx, "SELECT c.path, c.ordinal, c.start_line, c.end_line, c.symbol, c.kind, c.token_estimate, c.metadata_json, c.text, hex(e.vector) AS vector"
                                        " FROM chunks c LEFT JOIN embeddings e ON e.chunk_id = c.id ORDER BY c.path, c.ordinal")),
                "messages": n(rows(ctx, "SELECT role, status, content, citations_json FROM messages ORDER BY rowid")),
                "money": n(rows(ctx, "SELECT provider_id, model, purpose, state, cost_kind, cost_usd, reserved_usd, prompt_tokens, completion_tokens, detail"
                                     " FROM provider_requests ORDER BY id")),
                "patches": n(rows(ctx, "SELECT title, status, files_json, diff_text, origin, error FROM patches ORDER BY rowid")),
                "runs": n(rows(ctx, "SELECT state, reason, reason_code, title, plan_json FROM agent_runs ORDER BY rowid")),
                "steps": n(rows(ctx, "SELECT run_id, type, from_state, to_state, actor, message FROM agent_events ORDER BY id")),
                "approvals": n(rows(ctx, "SELECT run_id, kind, status, subject_id, note FROM agent_approvals ORDER BY rowid")),
                "files": n([[p.relative_to(ctx.settings.workspaces_dir).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest()]
                            for r in rows(ctx, "SELECT id FROM projects ORDER BY rowid") for p in sorted((ctx.settings.workspaces_dir / r["id"]).rglob("*.py"))]),
            }

        ctx = open_("data")
        ctx.auth.create_user("owner", password, is_admin=True)
        c = client(ctx)
        ctx.providers.upsert(ProviderConfig(id="emb", kind="openai_compatible", display_name="Emb", locality="local", base_url=url,
                                            approved_classifications=["public", "private"], config={"trust_env_proxy": False, "max_retries": 0}))
        assert c.put("/api/admin/embedding", json={"kind": "provider", "provider": "emb", "model": "v"}).status_code == 200
        pid = c.post("/api/projects", json={"name": "Harbour", "classification": "private"}).json()["id"]
        for name, text in (sorted(DOCS.items(), reverse=order == "reversed")):
            r = c.post("/api/files", files={"file": (name.replace("/", "-"), text.encode(), "text/plain")}, data={"project_id": pid, "kind": "document"})
            assert r.status_code == 200, r.text
        r = c.post(f"/api/projects/{pid}/index").json()
        out["index"] = {k: r[k] for k in ("status", "seen", "indexed", "skipped", "errors", "chunks", "redactions")}
        out["search"] = searches(c, ctx, pid)
        out["rows"] = [f"{r['path']}#{r['ordinal']}" for r in rows(ctx, "SELECT path, ordinal FROM chunks ORDER BY id")]

        install(ctx, "coder", [citing("The ticket costs 7 euros in winter [{winter the price}].")])
        conv = c.post("/api/conversations", json={"project_id": pid, "provider_id": "coder", "title": "t"}).json()["id"]
        for grounding in ("assisted", "strict"):
            c.post(f"/api/conversations/{conv}/messages", json={"content": "What does a ticket cost in winter?", "stream": False, "grounding": grounding})
        got = c.get(f"/api/conversations/{conv}").json()["messages"]
        n = norm(ctx)
        out["answers"] = [[m["role"], m["content"], m["status"], n(m.get("citations"))] for m in got]

        # Money: 1000 + 1000 tokens cost 0.003; the budget of the day allows a few of them. A second budget day begins at 00:00 UTC.
        from airag.providers.costs import CostLedger, Price
        cfg = ProviderConfig(id="paid", kind="openai_compatible", display_name="Paid", locality="cloud", base_url="https://paid.example.invalid/v1",
                             approved_classifications=["public"], config={"may_cost": True, "daily_budget_usd": 0.01, "monthly_budget_usd": 1.0})
        ledger, price = CostLedger(ctx.db), Price(1e-6, 2e-6, 0.0, "owner")

        async def spend():
            said = []
            for i in range(5):
                try:
                    t = await ledger.reserve(cfg, "m", "chat", price=price, prompt_tokens=1000, max_tokens=1000)
                except Exception as exc:
                    said.append(f"{type(exc).__name__}: {exc}")
                    continue
                t.saw({"prompt_tokens": 1000, "completion_tokens": 1000, "total_tokens": 2000})
                t.end("complete" if i != 1 else "broken")
                said.append(ledger.spent(cfg))
            return said
        out["budget"] = asyncio.run(spend())
        if start and jump:
            clock.off += jump
            out["budget after the jump of the clock"] = ledger.spent(cfg)

        made = c.post("/api/projects", json={"name": "Patches"}).json()["id"]
        for name, text in (("a.py", "x = 1\ny = 2\n"), ("b.py", "z = 3\n")):
            c.put(f"/api/projects/{made}/files/content", json={"path": name, "content": text})
        uid = ctx.db.scalar("SELECT id FROM users")
        for title, edits, how in (("one", {"b.py": "z = 4\n", "a.py": "x = 1\ny = 5\n", "new.py": "n = 0\n"}, "apply"), ("two", {"a.py": None}, "reject")):
            p = ctx.patches.propose(made, edits, title=title, created_by=uid)
            getattr(ctx.patches, how)(made, p["id"], uid)

        h = Harness(ctx)
        h.user = uid
        h.model(PLAN, FIX, PLAN)

        async def agent():
            run = await h.settle(h.create(h.project()))
            seen = [run["state"]]
            for kw in ({}, {"run_tests": True, "command": "python -m pytest -q -p no:cacheprovider -p no:randomly"}, {}):
                run = await h.go(run, **kw)
                seen.append(run["state"])
            waiting = await h.settle(h.create(h.project()))
            return [*seen, waiting["state"]], h.states(run)
        h_states, events = asyncio.run(agent())
        out["agent"] = {"states": h_states, "events": events}
        times = rows(ctx, "SELECT created_at AS t FROM messages ORDER BY rowid")
        out["times"] = {"messages in order": all(a["t"] <= b["t"] for a, b in zip(times, times[1:]))}
        before = state(ctx)
        out.update(before)
        search_before = out["search"]
        c.__exit__(None, None, None)
        ctx.db.close()

        # The same installation again
        again = open_("data")
        c = client(again)
        after = state(again)
        out["same after a restart"] = {k: before[k] == after[k] for k in before} | {"search": searches(c, again, pid) == search_before}
        c.__exit__(None, None, None)
        again.db.close()

        # Backup, then another directory
        s = load_settings(env={"AIRAG_DATA_DIR": str(root / "data"), "AIRAG_LOG_JSON": "false"})
        archive = create_backup(s, root / "b.tar.gz")
        restore_backup(archive, root / "restored")
        moved = open_("restored")
        c = client(moved)
        after = state(moved)
        out["same after a restore"] = {k: before[k] == after[k] for k in before} | {"search": searches(c, moved, pid) == search_before}
        out["changed by a restore"] = {k: [[a, b] for a, b in zip(before[k], after[k]) if a != b][:4] for k in ("runs", "approvals", "money", "patches") if before[k] != after[k]}
        c.__exit__(None, None, None)
        moved.db.close()
    fake.shutdown()
    print("@@@" + json.dumps(out, sort_keys=True, ensure_ascii=True))


def launch(python, env, args):
    r = subprocess.run([python, "-X", "faulthandler", __file__, "--child", *args], capture_output=True, text=True, timeout=180,
                       env={**{k: v for k, v in os.environ.items() if k not in ("TZ", "LC_ALL", "LANG", "PYTHONHASHSEED")}, "AIRAG_SRC": str(SRC), "PYTHONDONTWRITEBYTECODE": "1", **env})
    line = next((ln for ln in r.stdout.split("\n") if ln.startswith("@@@")), None)
    if line is None:
        raise SystemExit(f"a run failed ({env} {args}):\n{r.stdout[-1500:]}\n{r.stderr[-3000:]}")
    return json.loads(line[3:])


def differences(a, b, path=""):
    if type(a) is not type(b) or not isinstance(a, (dict, list)):
        return [] if a == b else [f"{path}: {str(a)[:160]!r} / {str(b)[:160]!r}"]
    if isinstance(a, dict):
        return [d for k in sorted({*a, *b}) for d in (differences(a[k], b[k], f"{path}/{k}") if k in a and k in b else [f"{path}/{k}: only once"])]
    if len(a) != len(b):
        return [f"{path}: {len(a)} / {len(b)} entries"]
    return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{path}[{i}]")]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--child", action="store_true")
    a.add_argument("--order", default="")
    a.add_argument("--start", type=float, default=0)
    a.add_argument("--jump", type=float, default=0)
    a.add_argument("--quick", action="store_true")
    a.add_argument("--python", action="append", default=[], help="NAME=PATH of another interpreter with the same packages")
    a.add_argument("--locale", action="append", default=[])
    a.add_argument("--json", default="")
    a = a.parse_args()
    if a.child:
        return child(a.order, a.start, a.jump)
    me = sys.executable
    noon = 1781092800.0  # 2026-06-10 12:00 UTC
    todo = [(f"repeated {i}", me, {}, []) for i in range(2, 6)]
    todo += [(f"PYTHONHASHSEED={s}", me, {"PYTHONHASHSEED": s}, []) for s in ("0", "1", "random")]
    todo += [(f"TZ={z}", me, {"TZ": z}, []) for z in ("UTC", "America/New_York", "Asia/Kolkata")]
    todo += [(f"LC_ALL={z}", me, {"LC_ALL": z}, []) for z in ("C", "C.UTF-8", *a.locale)]
    todo += [(p.split("=")[0], p.split("=")[1], {}, []) for p in a.python]
    todo += [("clock: noon", me, {}, ["--start", str(noon)]),
             ("clock: 5 s before 00:00 UTC", me, {}, ["--start", str(noon + 43200 - 5)]),
             ("clock: summer time begins in New York", me, {"TZ": "America/New_York"}, ["--start", "1772953195"]),   # 2026-03-08 06:59:55 UTC
             ("clock: summer time ends in New York", me, {"TZ": "America/New_York"}, ["--start", "1793512795"])]    # 2026-11-01 05:59:55 UTC
    todo += [("documents uploaded in reversed order", me, {}, ["--order", "reversed"])]
    if a.quick:
        todo = todo[:1] + todo[4:5]
    t = time.time()
    base = launch(me, {}, [])
    print(f"baseline: {sys.version.split()[0]}, {time.time() - t:.1f} s, parts: " + ", ".join(f"{k} {hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()[:8]}" for k, v in base.items()))
    result, bad = {"baseline": base, "conditions": {}}, 0
    for name, python, env, args in todo:
        got = launch(python, env, args)
        diff = {k: differences(base.get(k), got.get(k), k) for k in base if base[k] != got.get(k)}
        result["conditions"][name] = diff
        expected = name.startswith("documents uploaded")
        bad += bool(diff) and not expected
        print(f"{'PASS' if not diff else 'DIFFERENT' + (' (examined, see notes)' if expected else '')}  {name}" + (f": {len(base) - len(diff)} of {len(base)} parts equal" if diff else f": all {len(base)} parts equal"))
        for k, v in diff.items():
            for d in v[:3]:
                print(f"      {d[:330]}")
            if len(v) > 3:
                print(f"      ... {len(v)} differences in {k}")
    # The day of a budget ends at 00:00 UTC, whatever the time zone of the computer says.
    for zone in ("UTC", "America/New_York", "Asia/Kolkata"):
        got = launch(me, {"TZ": zone}, ["--start", str(noon), "--jump", "43201"])
        ok = got["budget after the jump of the clock"]["daily"] == 0 and got["budget after the jump of the clock"]["monthly"] > 0
        bad += not ok
        print(f"{'PASS' if ok else 'DEFECT'}  budget of the day begins again at 00:00 UTC with TZ={zone}: {got['budget after the jump of the clock']}")
    for part in ("same after a restart", "same after a restore"):
        print(f"{part}: {base[part]}")
    print("changed by a restore:", json.dumps(base["changed by a restore"])[:1500])
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(result, indent=1, sort_keys=True))
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
