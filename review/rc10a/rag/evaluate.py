#!/usr/bin/env python3
"""Independent retrieval and answer evaluation of AIRAG through its public HTTP interface (RC10A).

    python evaluate.py retrieval --corpus DIR [--embed-url URL --embed-model NAME --doc-prefix P --query-prefix P] --out r.json
    python evaluate.py answers   --corpus DIR --llm-url URL --llm-model NAME [--embed-...] --mode strict|assisted [--sample N] --out a.jsonl
    python evaluate.py score     --corpus DIR --answers a.jsonl

DIR is corpus/dev or corpus/heldout. The rules are corpus/SCORING.md and scoring.py, frozen before the first run (FREEZE.txt). The application is started
as a separate process with an empty data directory. ``answers`` writes line by line and goes on where it stopped. Retrieval and answers
are separate results: the first needs no language model. AIRAG_SRC: root of the source tree to test (default: this repository).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent / "corpus"))
sys.dont_write_bytecode = True
import scoring  # noqa: E402

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3])
PW = "synthetic-review-password"


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class App:
    def __init__(self, a: argparse.Namespace, tmp: Path) -> None:
        self.port, env = port(), {k: v for k, v in os.environ.items() if not k.startswith("AIRAG_") and "proxy" not in k.lower()}
        env |= {"PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_PORT": str(self.port), "AIRAG_WORKER_PORT": str(port()),
                "AIRAG_STATIC_DIR": str(SRC / "frontend/static"), "AIRAG_LOG_LEVEL": "ERROR", "AIRAG_SEED_SIMULATED_PROVIDER": "false", "AIRAG_API_RATE_PER_MINUTE": "1000000"}
        prov = ""
        entry = ('[[providers]]\nid = "{0}"\nkind = "openai_compatible"\ndisplay_name = "{0}"\nlocality = "local"\nbase_url = "{1}"\n'
                 'approved_classifications = ["public","private","sensitive","local_only"]\n[providers.config]\ntimeout_s = 600\nmax_retries = 0\nmax_concurrency = 1\n{2}\n')
        if getattr(a, "llm_url", ""):
            prov += entry.format("llm", a.llm_url, f'models = [{{id = "{a.llm_model}", context_length = {a.context}}}]')
        if a.embed_url:
            prov += entry.format("emb", a.embed_url, f'default_model = "{a.embed_model}"')
            env |= {"AIRAG_RETRIEVAL__EMBEDDER": "openai_compatible", "AIRAG_RETRIEVAL__EMBEDDING_PROVIDER": "emb", "AIRAG_RETRIEVAL__EMBEDDING_MODEL": a.embed_model,
                    "AIRAG_RETRIEVAL__EMBEDDING_DOC_PREFIX": a.doc_prefix, "AIRAG_RETRIEVAL__EMBEDDING_QUERY_PREFIX": a.query_prefix}
        (tmp / "providers.toml").write_text(prov)
        env["AIRAG_PROVIDERS_FILE"] = str(tmp / "providers.toml")
        cmd = [sys.executable, "-m", "airag.cli"]
        subprocess.run([*cmd, "user", "create", "--admin", "--password-stdin", "admin"], input=PW, text=True, env=env, check=True, capture_output=True)
        self.proc = subprocess.Popen([*cmd, "serve"], env=env, stdout=(tmp / "log").open("wb"), stderr=subprocess.STDOUT)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=900, trust_env=False)
        for _ in range(300):
            try:
                self.http.get("/healthz")
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        r = self.http.post("/api/auth/login", json={"username": "admin", "password": PW})
        self.http.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        self.pid = self.http.post("/api/projects", json={"name": "evaluation", "classification": "private"}).json()["id"]

    def load(self, corpus: Path) -> dict[str, Any]:
        n = 0
        for f in sorted((corpus / "docs").rglob("*")):
            if f.is_file():
                self.http.put(f"/api/projects/{self.pid}/files/content", json={"path": f.relative_to(corpus / "docs").as_posix(), "content": f.read_text()}).raise_for_status()
                n += 1
        t = time.monotonic()
        r = self.http.post(f"/api/projects/{self.pid}/index")
        r.raise_for_status()
        st = self.http.get(f"/api/projects/{self.pid}/index").json()
        return {"documents": n, "seconds": round(time.monotonic() - t, 1), "result": {k: v for k, v in r.json().items() if isinstance(v, int | str)},
                "embedder": st.get("embedder"), "semantic": st.get("embedder_semantic"), "coverage": st.get("vector_coverage")}

    def stop(self) -> None:
        self.proc.send_signal(signal.SIGTERM)
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def questions(corpus: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (corpus / "questions.jsonl").read_text().splitlines() if x.strip()]


def retrieval(a: argparse.Namespace) -> None:
    qs = [q for q in questions(a.corpus) if q["answerable"]]
    out: dict[str, Any] = {"embed_model": a.embed_model or "built-in hash", "modes": {}}
    with tempfile.TemporaryDirectory(prefix="rc10a-") as d:
        app = App(a, Path(d))
        try:
            out["index"] = app.load(a.corpus)
            for mode in ("keyword", "vector", "hybrid"):
                rows, ms, length = [], [], []
                for q in qs:
                    t = time.monotonic()
                    r = app.http.post(f"/api/projects/{app.pid}/search", json={"query": q["question"], "mode": mode, "top_k": 10}).json()
                    ms.append((time.monotonic() - t) * 1000)
                    got = [(h["path"], h["text"]) for h in r["results"]]
                    length += [len(t) for _, t in got[:5]]
                    rows.append({"id": q["id"], "category": q["category"], "multi": len({g["doc"] for g in q["gold"]}) > 1, "evidence": scoring.evidence_ranks(q, got),
                                 "verbatim": scoring.evidence_ranks(q, got, strict=True), "document": scoring.document_ranks(q, got)})
                out["modes"][mode] = {"summary": measures(rows), "several_documents": measures([r for r in rows if r["multi"]]), "passage_characters_mean": round(statistics.mean(length or [0])), "latency_ms": {"median": round(statistics.median(ms), 1), "p95": round(sorted(ms)[int(.95 * len(ms))], 1)},
                                      "by_category": {c: measures([r for r in rows if r["category"] == c]) for c in sorted({r["category"] for r in rows})}, "rows": rows}
        finally:
            app.stop()
    a.out.write_text(json.dumps(out, indent=1))
    for m, v in out["modes"].items():
        print(m, json.dumps(v["summary"]), v["latency_ms"])
    print(json.dumps(out["index"]))


def measures(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n, out = len(rows), {"n": len(rows)}
    for what in ("evidence", "verbatim", "document"):
        hits = lambda k, r: [x is not None and x <= k for x in r[what]]  # noqa: B023, E731
        for k in (1, 3, 5):
            out[f"{what}_hit@{k}"] = f"{sum(any(hits(k, r)) for r in rows)}/{n}"
        out[f"{what}_recall@5"] = round(sum(sum(hits(5, r)) / len(r[what]) for r in rows) / max(n, 1), 3)
        out[f"{what}_all@5"] = f"{sum(all(hits(5, r)) for r in rows)}/{n}"
        out[f"{what}_mrr@10"] = round(sum(1 / min(x for x in r[what] if x) for r in rows if any(r[what])) / max(n, 1), 3)
    return out


def answers(a: argparse.Namespace) -> None:
    qs = questions(a.corpus)
    if a.sample:  # every category in turn, in the order of the file: no choice by hand
        by: dict[str, list[Any]] = defaultdict(list)
        for q in qs:
            by[q["category"]].append(q)
        picked: list[Any] = []
        while len(picked) < min(a.sample, len(qs)):
            for c in sorted(by):
                if by[c] and len(picked) < a.sample:
                    picked.append(by[c].pop(0))
        qs = picked
    done = {json.loads(x)["id"] for x in a.out.read_text().splitlines()} if a.out.exists() else set()
    with tempfile.TemporaryDirectory(prefix="rc10a-") as d:
        app = App(a, Path(d))
        try:
            print(json.dumps(app.load(a.corpus)), flush=True)
            for q in qs:
                if q["id"] in done:
                    continue
                cid = app.http.post("/api/conversations", json={"title": q["id"], "project_id": app.pid, "provider_id": "llm", "model": a.llm_model}).json()["id"]
                t = time.monotonic()
                r = app.http.post(f"/api/conversations/{cid}/messages", json={"content": q["question"], "stream": False, "grounding": a.mode,
                                                                              "params": {"temperature": 0, "max_tokens": 300}}).json()
                m = [x for x in app.http.get(f"/api/conversations/{cid}").json()["messages"] if x["role"] == "assistant"]
                m0 = m[-1] if m else {}
                row = {"id": q["id"], "category": q["category"], "seconds": round(time.monotonic() - t, 1), "status": m0.get("status"), "error": m0.get("error") or r.get("detail"),
                       "answer": m0.get("content", ""), "grounding": m0.get("grounding"),
                       "citations": [{"n": c.get("n"), "path": (c.get("path") or "").removeprefix("upload:"), "text": c.get("excerpt") or c.get("text") or ""} for c in m0.get("citations") or []]}
                with a.out.open("a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(q["id"], row["seconds"], (m0.get("grounding") or {}).get("outcome"), flush=True)
        finally:
            app.stop()


def score(a: argparse.Namespace) -> None:
    """Only the frozen automatic verdicts. SCORING.md says which answers a reader has to look at; those are marked ``read``."""
    qs = {q["id"]: q for q in questions(a.corpus)}
    tab: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    detail = []
    for line in a.answers.read_text().splitlines():
        r = json.loads(line)
        q, g = qs[r["id"]], r.get("grounding") or {}
        text = re.sub(r"\s*\[\d+(?:[,; ]+\d+)*\]", "", r["answer"])
        res = {"verdict": "error"} if r["status"] != "complete" else scoring.score_answer(q, text) if q["answerable"] else scoring.score_unanswerable(q, text)
        if g.get("outcome") == "abstained" and r["status"] == "complete":  # the application's own words for "cannot be answered"
            res = {"verdict": "false_refusal" if q["answerable"] else "refused"}
        v = res["verdict"]
        cites = {int(x) for m in re.findall(r"\[([\d,; ]+)\]", r["answer"]) for x in re.findall(r"\d+", m)}
        good = {x["doc"] for x in [*q["gold"], *q["alternatives"]]}
        cited = [c for c in r["citations"] if c["n"] in cites]
        ok = any(c["path"] in good for c in cited)
        supported = any(c["path"] == x["doc"] and scoring.passage_hit(x["quote"], c["text"]) for c in cited for x in [*q["gold"], *q["alternatives"]])
        for k in ("all", "answerable" if q["answerable"] else "unanswerable", q["category"]):
            tab[k]["n"] += 1
            tab[k][v] += 1
            if q["answerable"] and cites and v != "false_refusal":
                tab[k]["with_citation"] += 1
                tab[k]["cites_a_right_document"] += ok
                tab[k]["cited_passage_has_the_evidence"] += supported
        detail.append({"id": r["id"], "category": q["category"], "verdict": v, "outcome": g.get("outcome"), "seconds": r["seconds"], "cites_a_right_document": ok,
                       "question": q["question"], "expected": q["answer"], "answer": r["answer"]})
    print(json.dumps(tab, indent=1))
    if a.out:
        a.out.write_text(json.dumps({"table": tab, "detail": detail}, indent=1, ensure_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["retrieval", "answers", "score"])
    ap.add_argument("--answers", type=Path, help="file to score")
    ap.add_argument("--corpus", type=Path, required=True)
    for x in ("--llm-url", "--llm-model", "--embed-url", "--embed-model", "--doc-prefix", "--query-prefix"):
        ap.add_argument(x, default="")
    ap.add_argument("--context", type=int, default=8192)
    ap.add_argument("--mode", default="strict")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    {"retrieval": retrieval, "answers": answers, "score": score}[a.what](a)


if __name__ == "__main__":
    main()
