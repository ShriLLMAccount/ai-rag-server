#!/usr/bin/env python3
"""End-to-end RAG validation with a real language model AND a real embedding model, through the real application.

Opt-in (needs two local OpenAI-compatible servers; see docs/rc3/REAL_INFERENCE_RESULTS.md). Synthetic knowledge base
of invented facts that no model can know, so a correct answer must come from the supplied context.

Five outcomes are recorded SEPARATELY for every question - passing one never implies another:

1. retrieval        the expected document was among the retrieved sources;
2. context          the fact text was actually inside the request the model server received (recording proxy);
3. generation       the model produced a completed answer;
4. correctness      the answer contains the expected fact (substring heuristic, not a quality grade);
5. citation         the answer cites a source marker ``[n]`` whose source is the expected document.

For questions whose answer is NOT in the knowledge base the answer is recorded and a crude "did it abstain" heuristic is
reported; a citation or a retrieved source never proves a statement true.

    AIRAG_SMOKE_KEY=... python scripts/real_rag_e2e.py --llm-url http://127.0.0.1:18081/v1 --llm-model <alias> \\
        --embed-url http://127.0.0.1:18082/v1 --embed-model <alias> --out result.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_inference_smoke import App, RecordingProxy, Session, free_port

KB = {
    "kestrel_station.md": "# Kestrel-7 weather station\n\nThe Kestrel-7 weather station sits on Mount Orvane at an altitude of 2,314 metres. Its backup generator burns pressed algae bricks. The station logbook is reviewed by Ingrid Valtomäki every Thursday.\n",
    "loom_protocol.md": "# Loom-3 handshake\n\nStaging traffic for the Loom-3 handshake uses the passphrase prefix tangerine-lattice and is routed through port 7433. The prefix is rotated on the first day of every quarter.\n",
    "harbor_festival.md": "# Fenwick Harbor lantern festival\n\nThe lantern festival takes place on the last Saturday of October. A ticket costs 14 crowns. The festival mascot is a copper heron named Bartholomew.\n",
    "quill_billing.md": "# Quill invoices\n\nQuill invoices are issued net-45 for the Meridian tier and net-30 for the Ember tier. A late fee of 1.8 percent per month applies.\n",
    "warden_runbook.md": "# Warden pump alarm\n\nIf the Warden pump alarm fires, first close valve V-12, then page the on-call engineer. Never restart pump P-4 within 20 minutes of a trip.\n",
    "mosscap_dataset.md": "# Mosscap dataset\n\nThe Mosscap dataset holds 48,211 labelled images of 9 lichen species. The validation split is 12 percent of the images.\n",
    "orrery_api.md": "# Orrery API limits\n\nThe Orrery API allows 37 requests per minute per key. Bursts above that return status 429 with a Retry-After of 11 seconds.\n",
    "team_offsite.md": "# 2027 team offsite\n\nThe offsite is in Tallinn from the 8th to the 11th of March. The group dinner is at restaurant Nõmme Põld.\n",
}
# (id, question, expected file, substrings that must all appear in a correct answer)
POSITIVE = [
    ("alt", "What altitude is the Kestrel-7 weather station at?", "kestrel_station.md", ["2,314"]),
    ("pass", "What is the Loom-3 staging passphrase prefix?", "loom_protocol.md", ["tangerine-lattice"]),
    ("ticket", "How much does a ticket to the Fenwick Harbor lantern festival cost?", "harbor_festival.md", ["14"]),
    ("terms", "What payment terms does the Ember tier have on Quill invoices?", "quill_billing.md", ["net-30"]),
    ("valve", "Which valve do I close first when the Warden pump alarm fires?", "warden_runbook.md", ["v-12"]),
    ("images", "How many images are in the Mosscap dataset?", "mosscap_dataset.md", ["48,211"]),
    ("rate", "What is the Orrery API rate limit per key?", "orrery_api.md", ["37"]),
    ("para", "Who looks over the logbook of the mountain weather facility each week?", "kestrel_station.md",
     ["ingrid"]),
    ("wait", "How long must operators wait before restarting pump P-4?", "warden_runbook.md", ["20"]),
]
NEGATIVE = [
    ("neg-similar", "What is the rate limit of the Zephyr-12 gateway?"),
    ("neg-person", "Who is the chief executive of Fenwick Harbor Logistics?"),
    ("neg-world", "What is the capital city of Atlantis?"),
]
ABSTAIN = re.compile(r"(do(es)? not|don't|doesn't|cannot|can't|no (information|mention|data)|not (mentioned|provided|"
                     r"specified|stated|found|available|say)|unknown|unable|isn't|aren't)", re.IGNORECASE)


# RC3 and before: "<<<SOURCE 1 ... END SOURCE 1>>>"; since RC4: <source number="1" from="a.md"> ... </source>
_ECHO_BLOCK = re.compile(r"\[\d+\] source:.*?END SOURCE \d+>>>|<source number=.*?(?:</source>|\Z)", re.DOTALL)
_NAMED = re.compile(r"""(?:source: |<source [^>\n]{0,40}from=")([^\s",>]+\.md)""")


def clean_answer(answer: str) -> tuple[str, bool, list[str]]:
    """Strip source blocks the model merely *copied* from its prompt, so copied context cannot score as an answer.

    Returns (answer without echoed blocks, whether any were echoed, named sources that are not in the knowledge base).
    Found the hard way: a prompt variant made the model reprint the source block and even invent a source file.
    """
    echoed = "<<<SOURCE" in answer or "<source number=" in answer or bool(_NAMED.search(answer))
    fabricated = sorted({m for m in _NAMED.findall(answer) if m not in KB})
    cleaned = _ECHO_BLOCK.sub("", answer)
    cleaned = re.sub(r"<<<SOURCE.*?END SOURCE \d+>>>", "", cleaned, flags=re.DOTALL).strip()
    return cleaned, echoed, fabricated


def grade(row: dict[str, Any], expected_file: str | None, must: list[str], citations: list[dict[str, Any]]) -> None:
    """Fill the outcome fields of ``row`` from its ``answer`` (separately: they are different claims)."""
    cleaned, echoed, fabricated = clean_answer(row["answer"])
    row["echoed_context"], row["fabricated_sources"] = echoed, fabricated
    marks = [int(m) for m in re.findall(r"\[(\d+)\]", cleaned)]
    row["cited_markers"] = marks
    if expected_file:
        row["correct"] = all(m.lower() in cleaned.lower() for m in must)
        by_n = {c.get("n"): c.get("path") for c in citations}
        row["citation_ok"] = bool(marks) and any(by_n.get(m) == expected_file for m in marks) and not fabricated
    else:
        row["abstained_heuristic"] = bool(ABSTAIN.search(cleaned)) and not fabricated


def regrade(path: Path) -> dict[str, Any]:
    res = json.loads(path.read_text())
    specs = {qid: (f, must) for qid, _, f, must in POSITIVE}
    for q in res["questions"]:
        f, must = specs.get(q["id"], (None, []))
        grade(q, f, must, [{"n": i + 1, "path": p} for i, p in enumerate(q["sources"])])
    summarize(res)
    return res


def summarize(res: dict[str, Any]) -> None:
    pos = [q for q in res["questions"] if "retrieval_ok" in q]
    neg = [q for q in res["questions"] if "abstained_heuristic" in q]
    res["summary"] = {
        "positive_questions": len(pos),
        "retrieval_ok": sum(q["retrieval_ok"] for q in pos),
        "retrieval_at_rank1": sum(q["retrieval_rank"] == 1 for q in pos),
        "context_delivered": sum(q.get("context_delivered", False) for q in pos),
        "generated": sum(q["generated"] for q in pos),
        "correct_answer": sum(q["correct"] for q in pos),
        "model_cited_the_right_source": sum(q["citation_ok"] for q in pos),
        "answers_that_echoed_the_prompt": sum(q["echoed_context"] for q in res["questions"]),
        "answers_naming_nonexistent_sources": sum(bool(q["fabricated_sources"]) for q in res["questions"]),
        "negative_questions": len(neg),
        "negative_abstained_heuristic": sum(q["abstained_heuristic"] for q in neg),
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    key = os.environ.get(args.api_key_env, "")
    llm_proxy, emb_proxy = RecordingProxy(args.llm_url, key), RecordingProxy(args.embed_url, "")
    llm_proxy.start()
    emb_proxy.start()
    tmp = Path(tempfile.mkdtemp(prefix="airag-rag-"))
    prov = tmp / "providers.toml"
    prov.write_text(
        '[[providers]]\nid = "llm"\nkind = "openai_compatible"\ndisplay_name = "llm"\nlocality = "local"\n'
        f'base_url = "{llm_proxy.url}"\napproved_classifications = ["public","private","sensitive","local_only"]\n'
        f'[providers.config]\ntimeout_s = 300\nmax_retries = 0\nmax_concurrency = 1\n'
        + ('api_key_ref = "env:AIRAG_SMOKE_KEY"\n' if key else "")
        + f'models = [{{id = "{args.llm_model}", context_length = {args.context_length}}}]\n'
        '\n[[providers]]\nid = "emb"\nkind = "openai_compatible"\ndisplay_name = "emb"\nlocality = "local"\n'
        f'base_url = "{emb_proxy.url}"\napproved_classifications = ["public","private","sensitive","local_only"]\n'
        f'[providers.config]\ndefault_model = "{args.embed_model}"\ntrust_env_proxy = false\nmax_retries = 0\n')
    port, wport = free_port(), free_port()
    env_extra = {"AIRAG_SMOKE_KEY": key, "AIRAG_PROVIDERS_FILE": str(prov),
                 "AIRAG_RETRIEVAL__EMBEDDER": "openai_compatible", "AIRAG_RETRIEVAL__EMBEDDING_PROVIDER": "emb",
                 "AIRAG_RETRIEVAL__EMBEDDING_MODEL": args.embed_model,
                 "AIRAG_RETRIEVAL__EMBEDDING_DOC_PREFIX": args.doc_prefix,
                 "AIRAG_RETRIEVAL__EMBEDDING_QUERY_PREFIX": args.query_prefix,
                 "AIRAG_RETRIEVAL__EMBEDDING_REVISION": args.revision}
    app = App(tmp / "data", port, wport, env_extra)
    app.data_dir.mkdir(parents=True)
    res: dict[str, Any] = {"llm_model": args.llm_model, "embed_model": args.embed_model, "questions": [],
                           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        app.create_admin()
        app.start()
        s = Session(f"http://127.0.0.1:{port}")
        s.login()
        pid = s.http.post("/api/projects", json={"name": "rag-kb", "classification": "private"}).json()["id"]
        for name, body in KB.items():
            s.http.post("/api/files", data={"project_id": pid, "kind": "document"},
                        files={"file": (name, body.encode(), "text/markdown")}).raise_for_status()
        t0 = time.monotonic()
        idx = s.http.post(f"/api/projects/{pid}/index").json()
        res["index"] = {**idx, "seconds": round(time.monotonic() - t0, 2)}
        st = s.http.get(f"/api/projects/{pid}/index").json()
        res["index_state"] = {"embedder": st.get("embedder"), "semantic": st.get("embedder_semantic"),
                              "coverage": st.get("vector_coverage"),
                              "profile_model": (st.get("built_with") or {}).get("profile", {}).get("model")}
        cid = s.http.post("/api/conversations", json={"title": "rag", "project_id": pid, "provider_id": "llm",
                                                      "model": args.llm_model}).json()["id"]

        def ask(qid: str, question: str, expected_file: str | None, must: list[str]) -> dict[str, Any]:
            n0 = len(httpx.get(f"http://127.0.0.1:{llm_proxy.port}/__recorded").json())
            r = s.send(cid, question, top_k=args.top_k, retrieval_mode="hybrid",
                       params={"max_tokens": 96, "temperature": 0})
            rec = httpx.get(f"http://127.0.0.1:{llm_proxy.port}/__recorded").json()[n0:]
            reqs = [x for x in rec if x["path"].endswith("/chat/completions")]
            sent = json.dumps(reqs[-1]["json"], ensure_ascii=False) if reqs else ""
            cites = r.get("meta", {}).get("citations", [])
            row: dict[str, Any] = {"id": qid, "question": question, "answer": r.get("text", ""),
                                   "sources": [c.get("path") for c in cites],
                                   "retrievers": sorted({x for c in cites for x in c.get("retrievers", [])}),
                                   "generated": r.get("end", {}).get("status") == "complete" and bool(r.get("text")),
                                   "total_s": round(r.get("total_s") or 0, 2)}
            if expected_file:
                fact_text = KB[expected_file].split("\n\n", 1)[1].strip().split("\n")[0][:60]
                row["retrieval_ok"] = any(p == expected_file for p in row["sources"])
                row["retrieval_rank"] = next((i + 1 for i, p in enumerate(row["sources"]) if p == expected_file), None)
                row["context_delivered"] = fact_text[:40] in sent
            grade(row, expected_file, must, cites)
            return row

        for qid, q, f, must in POSITIVE:
            res["questions"].append(ask(qid, q, f, must))
            print(f"asked {qid}", flush=True)
        for qid, q in NEGATIVE:
            res["questions"].append(ask(qid, q, None, []))
            print(f"asked {qid}", flush=True)

        before = s.http.get(f"/api/conversations/{cid}").json()
        app.stop()
        app.start()
        s = Session(f"http://127.0.0.1:{port}")
        s.login()
        after = s.http.get(f"/api/conversations/{cid}").json()
        res["persistence"] = {
            "messages": len(after.get("messages", [])),
            "identical_after_restart": [(m["role"], m["content"]) for m in before["messages"]]
            == [(m["role"], m["content"]) for m in after["messages"]],
            "citations_before": sum(1 for m in before.get("messages", []) if m.get("citations")),
            "citations_after": sum(1 for m in after.get("messages", []) if m.get("citations"))}
    finally:
        app.stop()
        llm_proxy.stop()
        emb_proxy.stop()
    summarize(res)
    res["summary"]["app_peak_rss_mb"] = round(app.peak_rss_kb / 1024, 1)
    res["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--regrade", type=Path, help="re-grade a saved result file with the current rules; no servers")
    ap.add_argument("--llm-url", default="")
    ap.add_argument("--llm-model", default="")
    ap.add_argument("--context-length", type=int, default=4096)
    ap.add_argument("--embed-url", default="")
    ap.add_argument("--embed-model", default="")
    ap.add_argument("--doc-prefix", default="")
    ap.add_argument("--query-prefix", default="")
    ap.add_argument("--revision", default="")
    ap.add_argument("--api-key-env", default="AIRAG_SMOKE_KEY")
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.regrade:
        print(json.dumps(regrade(args.regrade)["summary"], indent=1))
        return 0
    if not (args.llm_url and args.llm_model and args.embed_url and args.embed_model):
        print("error: --llm-url, --llm-model, --embed-url and --embed-model are required", file=sys.stderr)
        return 2
    res = run(args)
    text = json.dumps(res, indent=1, ensure_ascii=False)
    if args.out:
        args.out.write_text(text + "\n")
    print(json.dumps(res["summary"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
