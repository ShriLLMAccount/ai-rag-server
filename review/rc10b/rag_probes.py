"""Independent RC9 retrieval probes. Run from checkout with PYTHONPATH=backend.

Only disposable synthetic projects. The JSON records observations, including known
bad outcomes. Assertions protect controls. --require-correct checks desired outcomes.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import secrets
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from airag.api.app import create_app
from airag.config import RetrievalSettings, Settings
from airag.core.context import build_context
from airag.core.prompt import build_prompt
from airag.db import Database
from airag.db.migrate import migrate
from airag.grounding.answer import ground
from airag.providers.base import GenerationParams
from airag.retrieval.chunking import chunk_document
from airag.retrieval.embeddings import EmbeddingProfile, ProviderEmbedder
from airag.retrieval.service import RetrievalService, assemble_context


@contextmanager
def project(documents, embedder=None):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        ws = root / "ws" / "p"
        ws.mkdir(parents=True)
        for name, body in documents.items():
            path = ws / name
            assert path.resolve().is_relative_to(ws)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body if isinstance(body, bytes) else body.encode())
        db = Database(root / "synthetic.db")
        try:
            migrate(db)
            db.execute("INSERT INTO users(id,username,password_hash,created_at,updated_at) VALUES('u','u','',1,1)")
            db.execute("INSERT INTO projects(id,owner_id,name,created_at,updated_at) VALUES('p','u','p',1,1)")
            yield RetrievalService(db, RetrievalSettings(), root / "uploads", ws.parent, embedder), ws
        finally:
            db.close()


class Axes:
    """A fixed two-axis embedding and its reversed counterpart. No network."""
    semantic = True
    dim = 2

    def __init__(self, revision="a", reversed_axes=False, model="axes"):
        self.profile = EmbeddingProfile("fixture", model, revision, expected_dim=2, dim=2)
        self.key = self.profile.key()
        self.reversed_axes = reversed_axes
        self.hold = False
        self.reached = asyncio.Event()
        self.resume = asyncio.Event()

    async def embed(self, texts):
        if self.hold and any(t.startswith("b.txt\n") for t in texts):
            self.reached.set()
            await self.resume.wait()
        return [[1.0, 0.0] if ("maple" in t) != self.reversed_axes else [0.0, 1.0] for t in texts]


async def paths(svc, q, mode="vector", k=5):
    hits, _ = await svc.search(["p"], q, mode=mode, top_k=k)
    return [h.path for h in hits]


async def profile_and_cache():
    axes = Axes()
    with project({"a.txt": "maple syrup", "b.txt": "pine cone"}, axes) as (svc, ws):
        svc.settings.min_vector_score = 0.5
        assert (await svc.index_project("p"))["indexed"] == 2
        before = await paths(svc, "maple")
        assert before == ["a.txt"]
        axes.hold = True
        (ws / "a.txt").write_text("maple syrup edition two")
        (ws / "b.txt").write_text("pine cone edition two")
        job = asyncio.create_task(svc.index_project("p"))
        try:
            await asyncio.wait_for(axes.reached.wait(), 10)
            kw = await paths(svc, "maple", "keyword")
            hits, info = await svc.search(["p"], "maple", mode="vector")
            in_progress = [h.path for h in hits]
            state = svc.state("p")
            cold = RetrievalService(svc.db, svc.settings, svc.uploads_dir, ws.parent, axes)
            uncached = await paths(cold, "maple")
        finally:
            axes.resume.set()
            done = await job
        assert done["indexed"] == 2
        after = await paths(svc, "maple")
        assert before == kw == uncached == after
        cache = dict(before=before, during_keyword=kw, during_warm=in_progress,
                     during_cold=uncached, during_vector=info["vector"],
                     during_complete=state["vector_coverage"]["complete"], after=after)
        svc.embedder = Axes(reversed_axes=True)
        alias = await paths(svc, "maple")
        svc.embedder = Axes("b", reversed_axes=True)
        hits, desc = await svc.search(["p"], "maple", mode="hybrid")
        assert not desc["vector"] and desc["vector_skipped"] and [h.path for h in hits] == before
        n = (await svc.index_project("p"))["indexed"]
        assert n == 2 and await paths(svc, "maple") == before
        profile = dict(before=before, same_identity_new_axes=alias, revision_changed=desc["vector_skipped"],
                       rebuilt=n, after=await paths(svc, "maple"))
        svc.embedder = Axes("b", model="different")
        assert not await paths(svc, "maple")
        profile["renamed_model_rebuilt"] = (await svc.index_project("p"))["indexed"]
        svc.settings.min_vector_score = 1.0
        profile["at_score_one"] = await paths(svc, "maple")
        assert profile["at_score_one"] == before
        svc.settings.min_vector_score = 0
        profile["floor_disabled"] = await paths(svc, "maple")
        assert len(profile["floor_disabled"]) == 2
        return dict(cache=cache, profile=profile)


async def incremental():
    with project({"a.txt": "maple syrup", "b.txt": "maple syrup"}) as (svc, ws):
        await svc.index_project("p")
        a = ws / "a.txt"
        st = a.stat()
        hits, _ = await svc.search(["p"], "maple", mode="keyword")
        _, citations = assemble_context(hits, 3000)
        assert len(citations) == 1 and citations[0]["path"] in ("a.txt", "b.txt")
        initial = [h.path for h in hits]
        a.write_text("maple honey")
        os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns))
        updated = await svc.index_project("p")
        honey = await paths(svc, "honey", "keyword")
        citation = next(h.citation() for h in hits if h.path == "a.txt")
        svc.citation_states([citation])
        stale = citation["state"]
        await svc.reindex("p")
        forced = await paths(svc, "honey", "keyword")
        assert forced == ["a.txt"]
        svc.citation_states([citation])
        a.write_text("maple syrup")
        os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        await svc.index_project("p")
        reranked = await paths(svc, "maple", "keyword")
        return dict(incremental=dict(unchanged=updated["unchanged"], honey=honey, forced=forced,
                                     citation=stale, forced_citation=citation["state"]),
                    tie=dict(initial=initial, after_roundtrip=reranked, sources_after_dedup=len(citations)))


def two_pages():
    writer = PdfWriter()
    font = DictionaryObject({NameObject("/" + k): NameObject("/" + v)
                             for k, v in {"Type": "Font", "Subtype": "Type1", "BaseFont": "Helvetica"}.items()})
    for phrase in ["Cover sheet for Park Gardens.", "The heliotrope gate opens at noon."]:
        page = writer.add_blank_page(600, 700)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 40 640 Td ({phrase}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    fp = io.BytesIO()
    writer.write(fp)
    return fp.getvalue()


async def passages():
    with project({"garden.pdf": two_pages(), "far.txt": "春夏秋冬" * 440}) as (svc, _):
        indexed = await svc.index_project("p")
        assert indexed["indexed"] == 2
        hits, _ = await svc.search(["p"], "heliotrope", mode="keyword")
        assert len(hits) == 1
        _, cite = assemble_context(hits, 3000)
        assert "heliotrope" in cite[0]["text"].split("[page 2]")[1]
        pdf = dict(metadata=hits[0].metadata, citation_page=cite[0]["page"],
                   citation_end=cite[0].get("page_end"), evidence_page=2)
        hits, _ = await svc.search(["p"], "春夏秋冬春夏秋冬", mode="keyword")
        assert len(hits) == 1
        prompt = build_prompt(system="Respond.", history=[], question="春夏秋冬", attachments=[], hits=hits,
                              window=1024, params=GenerationParams(max_tokens=256), vision=False,
                              context_budget=400, load=None, grounding="assisted")
        info = prompt.info
        budget = dict(window=info["window"], context_budget=400, sources=info["parts"]["sources"],
                      estimated_prompt=info["estimated_tokens"], answer_room=info["answer_room"],
                      cut=bool(prompt.citations[0].get("cut")))
        return dict(pdf=pdf, budget=budget)


def history(client):
    pid = client.post("/api/projects", json={"name": "Market"}).json()["id"]
    project_api = "/api/projects/" + pid
    upload = client.post("/api/files", files={"file": ("orchard.txt", b"Plum season lasts 30 days.", "text/plain")},
                         data={"project_id": pid, "kind": "document"}).json()
    assert client.post(project_api + "/index").json()["indexed"] == 1
    cid = client.post("/api/conversations", json={"provider_id": "simulated", "project_id": pid}).json()["id"]
    url = "/api/conversations/" + cid
    opts = {"stream": False, "retrieval_mode": "keyword", "grounding": "assisted", "local_only": True}
    first = client.post(url + "/messages", json={**opts, "content": "Plum season?"}).json()
    following = {**opts, "content": "And how long?"}
    alone = client.post(project_api + "/search", json={"mode": "keyword", "query": following["content"]}).json()
    check = client.post(url + "/preview", json=following).json()
    second = client.post(url + "/messages", json=following).json()
    assert first["status"] == second["status"] == "complete"
    assert "[1]" in first["content"]
    assert not alone["results"] and second["citations"][0]["path"] == "orchard.txt"
    assert "[1]" not in check["messages"][-2]["content"]
    assert "UNTRUSTED DATA" in check["messages"][-1]["content"]
    assert "Plum season lasts 30 days." in check["messages"][-1]["content"]
    assert client.delete("/api/files/" + upload["id"]).status_code == 200
    saved = client.get(url).json()["messages"][-1]["citations"][0]
    return dict(hits_without_history=len(alone["results"]), followup=second["citations"][0]["path"],
                stripped_old_marker=True, context_in_preview=True, after_deletion=saved["state"],
                stored_excerpt_remains="Plum season" in saved["text"])


def chunks():
    lines = ["item " + str(i).zfill(3) for i in range(22)]
    normal = chunk_document("\n".join(lines), "text", max_chars=90, overlap=16)
    long = chunk_document("a" * 86 + "boundaryphrase" + "b" * 80, "text", max_chars=90, overlap=16)
    assert all(c.text == "\n".join(lines[c.start_line - 1:c.end_line]) for c in normal)
    assert normal[0].end_line - normal[1].start_line + 1 == 2
    return dict(lines=[[c.start_line, c.end_line] for c in normal],
                hard_split_sizes=[len(c.text) for c in long],
                boundary_term_preserved=any("boundaryphrase" in c.text for c in long))


def preview():
    with TemporaryDirectory() as tmp:
        ctx = build_context(Settings(data_dir=Path(tmp), connections="this_computer"))
        transient = secrets.token_hex(20)
        ctx.auth.create_user("reviewer", transient, is_admin=True)
        with TestClient(create_app(ctx, background=False), base_url="http://localhost",
                        raise_server_exceptions=False) as client:
            auth = client.post("/api/auth/login", json={"username": "reviewer", "password": transient})
            client.headers["X-CSRF-Token"] = auth.json()["csrf_token"]
            conversation = client.post("/api/conversations", json={"provider_id": "simulated"}).json()
            url = "/api/conversations/" + conversation["id"]
            body = {"content": "Hello", "retrieval_mode": "keyword", "stream": False}
            result = {}
            for kind in ("hash", "none", "hash"):
                chosen = client.put("/api/admin/embedding", json={"kind": kind})
                assert chosen.status_code == 200 and chosen.json()["choice"]["kind"] == kind
                check = client.post(url + "/preview", json=body)
                result.setdefault(kind, []).append(check.status_code)
                if kind == "none":
                    message = client.post(url + "/messages", json=body)
                    result["send"] = [message.status_code, message.json()["status"]]
            assert result["hash"] == [200, 200] and result["send"] == [200, "complete"]
            return result, history(client)


async def local_policy():
    with TemporaryDirectory() as tmp:
        ctx = build_context(Settings(data_dir=Path(tmp), connections="this_computer"))
        try:
            cfg = ctx.providers.get_config("simulated")
            cfg.approved_classifications = ["private"]
            ctx.providers.upsert(cfg)
            ctx.retrieval.embedder = ProviderEmbedder(ctx.providers, "simulated", "fixture")
            _, info = await ctx.retrieval.search(["p"], "sample", mode="vector", local_only=True)
            return dict(locality=cfg.locality, approved=cfg.approved_classifications, reason=info["vector_skipped"])
        finally:
            await ctx.shutdown()


def verifier():
    # Both directions of an intentionally asymmetric relation, plus amount and polarity tests.
    cases = [
        ("The narrow ramp is 7 m wide and the wide ramp three times that.",
         "How wide is the wide ramp?", "The wide ramp is 7 m wide.", False),
        ("The short ribbon is 8 cm long and the long ribbon twice that.",
         "How long is the long ribbon?", "The long ribbon is 8 cm long.", False),
        ("Plain tiles cost 6 euros, glazed tiles three times as much.",
         "What do glazed tiles cost?", "Glazed tiles cost three times as much as plain tiles.", True),
        ("The orange van tows the silver trailer.", "What tows the silver trailer?",
         "The silver trailer tows the orange van.", False),
        ("The orange van tows the silver trailer.", "What tows the silver trailer?",
         "The orange van tows the silver trailer.", True),
        ("Nina pays Idris 25 euros.", "Who pays Idris?", "Idris pays Nina 25 euros.", False),
        ("The desk does not accept cash.", "Does the desk accept cash?", "The desk accepts cash.", False),
        ("The meter reads 13 kg.", "What does the meter read?", "The meter reads 13 g.", False),
        ("The meter reads 13 kg.", "What does the meter read?", "The meter reads 13 kg.", True),
    ]
    observations = []
    for evidence, q, draft, correct in cases:
        answer, report = ground("strict", q, draft, [{"n": 1, "document_id": "d", "path": "facts.txt",
                                                     "title": "", "text": evidence, "start_line": 1}])
        observations.append(dict(evidence=evidence, query=q, draft=draft, supported=correct,
                                 outcome=report["outcome"], output=answer,
                                 markers=[x[:2] for x in report.get("markers", {}).get("states", [])]))
    return observations


async def run():
    return {**await profile_and_cache(), **await incremental(), **await passages(), "local_policy": await local_policy()}


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--require-correct", action="store_true")
    args = cli.parse_args()
    response, turns = preview()
    data = {**asyncio.run(run()), "preview": response, "history": turns, "chunks": chunks(), "verifier": verifier()}
    checks = {"accurate_reason": "not local" not in data["local_policy"]["reason"],
              "warm_cache": data["cache"]["during_warm"] == data["cache"]["during_cold"],
              "keyword_preview": data["preview"]["none"] == [200],
              "budget": data["budget"]["estimated_prompt"] + data["budget"]["answer_room"] <= data["budget"]["window"],
              "page_range": data["pdf"]["citation_end"] == 2 or data["pdf"]["citation_page"] == 2,
              "fresh_content": data["incremental"]["honey"] == ["a.txt"],
              "valid_claims": all((x["outcome"] in {"answered", "partial"}) == x["supported"] for x in data["verifier"])}
    print(json.dumps({**data, "checks": checks}, indent=2))
    if args.require_correct:
        assert all(checks.values()), [key for key, ok in checks.items() if not ok]
