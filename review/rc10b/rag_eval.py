"""Disposable RC9 document retrieval and strict chat test. Run from the repository root.

Default is offline. --semantic directs only synthetic embedding requests to a
local OpenAI-compatible server listening on 127.0.0.1:18761 with alias embedding.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
from collections import Counter
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from airag.config import Settings
from airag.core.chat import SendOptions
from airag.core.context import build_context
from airag.providers.base import ProviderConfig
from airag.retrieval.embeddings import ProviderEmbedder

FROZEN = "0df76fd0f03dda87a7c8e7775cfded78752901a10994cf03a076b2c1ff4c7df4"
MODES = ("keyword", "vector", "hybrid")


def extractor(request):
    """Only the prompt is available to this simulated answerer."""
    text = request.messages[-1]["content"]
    found = re.search(r'<source number="1"[^>]*>\n(.*?)\n</source>', text, re.S)
    if not found:
        return "I cannot answer."
    return found[1] + " [1]"


def canon(path):
    return "gate.txt" if path == "gate-copy.txt" else path


def grade(q, text, citations, refused):
    numbers = [int(n) for n in re.findall(r"\[(\d+)\]", text)]
    resolved = [citations[n] for n in numbers if n in citations]
    relevant = [c for c in resolved if canon(c["path"]) in q["evidence"]]
    matching = [c for c in relevant if any(
        a.casefold() in text.casefold() and a.casefold() in c["text"].casefold() for a in q["answers"])]
    credited = {a for a in q["answers"] if a.casefold() in text.casefold()
                and any(a.casefold() in c["text"].casefold() for c in relevant)}
    if not q["evidence"]:
        label = "correct_refusal" if refused else "not_refused"
    elif refused:
        label = "false_refusal"
    elif credited == set(q["answers"]) and set(q["evidence"]) <= {canon(c["path"]) for c in matching}:
        label = "full"
    elif credited and len(credited) < len(q["answers"]):
        label = "partial"
    else:
        label = "miss"
    return label, Counter(markers=len(numbers), resolved=len(resolved), answer_evidence=len(matching))


def summarize(items, key):
    labels = Counter(i[key][0] for i in items)
    counts = sum((i[key][1] for i in items), Counter())
    return {**labels, **counts}


def metrics(pairs):
    scored = [(set(q["evidence"]), [canon(p) for p in paths]) for q, paths in pairs if q["evidence"]]
    n = len(scored)
    out = {"answerable": n}
    for k in (1, 3, 5):
        total = sum(Fraction(len(need.intersection(paths[:k])), len(need)) for need, paths in scored)
        out[f"recall@{k}"] = str(total / n)
        out[f"complete@{k}"] = sum(need.issubset(paths[:k]) for need, paths in scored)
    rr = sum((next((Fraction(1, i) for i, path in enumerate(paths, 1) if path in need), 0)
              for need, paths in scored), Fraction())
    out["mrr@5"] = str(rr / n)
    return out


def initialize(root, documents, semantic):
    ctx = build_context(Settings(data_dir=root, connections="this_computer"))
    ctx.db.execute("INSERT INTO users(id,username,password_hash,created_at,updated_at) VALUES('u','u','',1,1)")
    ctx.db.execute("INSERT INTO projects(id,owner_id,name,created_at,updated_at) VALUES('p','u','p',1,1)")
    ws = ctx.settings.workspaces_dir / "p"
    for name, body in documents.items():
        path = ws / name
        assert path.resolve().is_relative_to(ws)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    simulated = ctx.providers.get_config("simulated")
    simulated.config["token_delay_ms"] = 0
    ctx.providers.upsert(simulated)
    ctx.providers.get("simulated")._build_response = extractor
    if semantic:
        ctx.providers.upsert(ProviderConfig(
            id="local-vectors", kind="openai_compatible", display_name="Local vectors",
            locality="local", base_url="http://127.0.0.1:18761/v1",
            approved_classifications=["private", "local_only"],
            config={"max_retries": 0, "models": ["embedding"]},
        ))
        ctx.retrieval.embedder = ProviderEmbedder(ctx.providers, "local-vectors", "embedding",
                                                  doc_prefix="search_document: ", query_prefix="search_query: ")
    return ctx


async def ask(ctx, question, mode, cid):
    hits, info = await ctx.retrieval.search(["p"], question, top_k=5, mode=mode, local_only=True)
    assert mode == "keyword" or info["vector"], info
    ctx.db.execute("INSERT INTO conversations(id,owner_id,project_id,title,provider_id,created_at,updated_at)"
                   " VALUES(?,'u','p','probe','simulated',1,1)", (cid,))
    opts = SendOptions(provider_id="simulated", grounding="strict", retrieval_mode=mode, top_k=5, local_only=True)
    sent = await ctx.chat.send("u", cid, question, opts)
    generation = ctx.generations.get(sent["message_id"])
    if generation and generation.task:
        await generation.task
    row = ctx.db.one("SELECT * FROM messages WHERE id=?", (sent["message_id"],))
    assert row["status"] == "complete", row["error"]
    if mode != "keyword":
        assert json.loads(row["routing_json"])["retrieval"]["vector"]
    citations = {c["n"]: c for c in json.loads(row["citations_json"])}
    report = json.loads(row["grounding_json"])
    assert not hits or (citations and citations[1]["path"] == hits[0].path)
    assert all(c["text"] in next(h.text for h in hits if h.chunk_id == c["chunk_id"]) for c in citations.values())
    return hits, citations, report, row["content"]


async def evaluate(ctx, questions, mode):
    pairs, grades, rows = [], [], {}
    for q in questions:
        hits, citations, report, text = await ask(ctx, q["query"], mode, mode + q["id"])
        paths = [h.path for h in hits]
        pairs.append((q, paths))
        baseline = citations[1]["text"] + " [1]" if citations else ""
        copy = grade(q, baseline, citations, not citations)
        strict = grade(q, text, citations, report["outcome"] == "abstained")
        grades.append({"copy": copy, "strict": strict})
        rows[q["id"]] = {"ranks": paths, "sources": [c["path"] for c in citations.values()],
                         "copy": copy[0], "strict": strict[0], "outcome": report["outcome"],
                         "visible": text if report["outcome"] != "abstained" else report["reason"]}
    return {"retrieval": metrics(pairs), "copy": summarize(grades, "copy"),
            "strict": summarize(grades, "strict"), "rows": rows}


async def run(ctx, data, modes):
    try:
        await ctx.startup(background=False)
        stats = await ctx.retrieval.index_project("p")
        assert stats["indexed"] == len(data["documents"]) == stats["embedding"]["embedded"], stats
        results = {m: await evaluate(ctx, data["questions"], m) for m in modes}
        return {"documents": stats["indexed"], "chunks": stats["chunks"],
                "dimension": ctx.retrieval.embedder.dim, "modes": results}
    finally:
        await ctx.shutdown()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--dev", action="store_true")
    cli.add_argument("--semantic", action="store_true")
    cli.add_argument("--reverse", action="store_true", help="reverse mode and question order for reproducibility")
    args = cli.parse_args()
    path = Path(__file__).with_name("rag_dev.json" if args.dev else "rag_holdout.json")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert args.dev or digest == FROZEN
    data = json.loads(path.read_text(encoding="utf-8"))
    if args.reverse:
        data["questions"].reverse()
    with TemporaryDirectory() as directory:
        ctx = initialize(Path(directory), data["documents"], args.semantic)
        output = asyncio.run(run(ctx, data, MODES[::-1] if args.reverse else MODES))
    print(json.dumps({"corpus_sha256": digest, **output}, ensure_ascii=False, sort_keys=True))
