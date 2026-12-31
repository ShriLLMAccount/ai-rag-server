"""Regression tests for the application, provider and privacy defects found by the second RC4 review.

See docs/rc4/INDEPENDENT_REVIEW.md, second review, B1 to B12 (B1, the marks in the browser, is in tests/e2e).
"""

from __future__ import annotations

import base64
import json
import random
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.core.context import build_context
from airag.core.redaction import redact_key_parts
from airag.providers.base import (
    ChatRequest,
    ErrorCode,
    GenerationParams,
    ProviderConfig,
    ProviderError,
)
from airag.providers.ollama import OllamaProvider
from airag.providers.openai_compatible import OpenAICompatibleProvider
from airag.retrieval.embeddings import ProviderEmbedder
from airag.workers import batch
from conftest import TEST_PASSWORD, make_settings
from fixtures.scripted_provider import ScriptedProvider, install
from integration.test_grounding_modes import DOCS, ask, conversation, events, project

Q = "How heavy is the Skerry 14?"
INVENTED = "The Skerry 14 was built in Reykjavik in 1931 by Olafur."


def tables_with(ctx: Any, needle: str) -> set[str]:
    """Every column of the database that holds this text."""
    out = set()
    for t in [r["name"] for r in ctx.db.query("SELECT name FROM sqlite_master WHERE type='table' AND sql NOT LIKE '%VIRTUAL%'")]:
        for r in ctx.db.query(f"SELECT * FROM {t}"):  # noqa: S608
            out |= {f"{t}.{k}" for k in r.keys() if isinstance(r[k], str) and needle in r[k]}
    return out


# -- B2: attachments of earlier turns ------------------------------------------------------------------------------
LOG_LINE = "2026-01-02 INFO request handled path=/api/items status=200 duration=13ms key: value\n"


def test_large_earlier_attachments_neither_slow_down_nor_block_a_follow_up(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["ok"], config={"models": [{"id": "scripted"}], "max_context": 8192})
    cid = client.post("/api/conversations", json={"provider_id": "llm"}).json()["id"]
    ids = [client.post("/api/files", files={"file": (f"log{i}.txt", (LOG_LINE * 40_000 + str(i)).encode(), "text/plain")},
                       data={"conversation_id": cid}).json()["id"] for i in range(3)]
    ask(client, cid, "look at these", attachment_ids=ids)
    slow = threading.Thread(target=lambda: ask(client, cid, "thanks"))
    t0 = time.monotonic()
    slow.start()
    time.sleep(0.02)
    client.get("/api/projects")
    other = time.monotonic() - t0
    slow.join()
    follow_up = time.monotonic() - t0
    assert other < 1.0 and follow_up < 2.0, (other, follow_up)


def test_a_long_attachment_says_how_much_of_it_was_left_out(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["ok"], config={"models": [{"id": "scripted"}], "max_context": 4096})
    cid = client.post("/api/conversations", json={"provider_id": "llm"}).json()["id"]
    text = LOG_LINE * 5000
    f = client.post("/api/files", files={"file": ("log.txt", text.encode(), "text/plain")},
                    data={"conversation_id": cid}).json()
    ask(client, cid, "look", attachment_ids=[f["id"]])
    notes = client.get(f"/api/conversations/{cid}").json()["messages"][-1]["routing"]["prompt"]["notes"]
    assert any(f"of {len(text)} characters" in n for n in notes), notes
    assert "more characters did not fit" in p.prompt_text()


def test_a_private_key_at_the_cut_of_a_long_attachment_is_still_redacted(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["ok"], config={"models": [{"id": "scripted"}], "max_context": 4096})
    cid = client.post("/api/conversations", json={"provider_id": "llm"}).json()["id"]
    f = client.post("/api/files", files={"file": ("n.txt", ("x\n" * 1500 + key() + "\n" + "y\n" * 9000).encode(), "text/plain")},
                    data={"conversation_id": cid}).json()
    ask(client, cid, "look", attachment_ids=[f["id"]])
    ask(client, cid, "and?")
    assert not any(line in p.prompt_text(i) for i in range(2) for line in key().split("\n")[1:-1])


# -- B3: local providers only --------------------------------------------------------------------------------------
class Embedder(ScriptedProvider):
    """A cloud embedding provider that records what it is sent and can stop working after some requests."""

    def __init__(self, cfg: ProviderConfig) -> None:
        super().__init__(cfg, ["x"])
        self.sent: list[str] = []
        self.limit: int | None = None

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        if self.limit is not None:
            if self.limit == 0:
                raise ProviderError(ErrorCode.RATE_LIMITED, "quota", provider_id=self.id)
            self.limit -= 1
        self.sent += texts
        return [[1.0, float(len(t) % 7), 0.5] for t in texts]


def cloud_embedder(ctx: Any) -> Embedder:
    ctx.providers.upsert(ProviderConfig(id="emb", kind="simulated", display_name="emb", locality="cloud",
                                        approved_classifications=["public", "private"], config={"models": [{"id": "e"}]}))
    ctx.providers.get("emb")
    p = ctx.providers._providers["emb"] = Embedder(ctx.providers.get_config("emb"))
    ctx.retrieval.embedder = ProviderEmbedder(ctx.providers, "emb", "e")
    return p


@pytest.mark.parametrize("stored", [True, False])
def test_local_providers_only_also_holds_for_the_embedding_of_the_question(app_ctx: Any, stored: bool) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg."])
    emb = cloud_embedder(ctx)
    pid = project(client)
    emb.sent.clear()
    cid = conversation(client, pid, **({"local_only": True} if stored else {}))
    m = ask(client, cid, Q, **({} if stored else {"local_only": True}))
    assert emb.sent == []
    assert "not local" in m["routing"]["retrieval"]["vector_skipped"] and m["citations"], "keyword search still works"
    ask(client, conversation(client, pid), Q)
    assert emb.sent, "without the setting the question is embedded"


# -- B4, B8: an index from an older version -------------------------------------------------------------------------
def key() -> str:
    body = base64.b64encode(random.Random(4).randbytes(1600)).decode()
    lines = "\n".join(body[i:i + 64] for i in range(0, len(body), 64))
    return f"-----BEGIN RSA {'PRIVATE'} KEY-----\n{lines}\n-----END RSA {'PRIVATE'} KEY-----"


def as_built_by_rc3(ctx: Any, pid: str) -> None:
    ctx.db.execute("UPDATE documents SET chunk_format = '' WHERE project_id = ?", (pid,))


def test_an_index_from_an_older_version_is_reported_and_its_keys_stay_hidden(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["ok"])
    pid = project(client, {"ops.md": "# Deploy key\n\nThe deploy key of the marmot server is below.\n"})
    assert client.get(f"/api/projects/{pid}/index").json()["outdated_documents"] == 0
    doc = ctx.db.scalar("SELECT id FROM documents WHERE project_id = ?", (pid,))
    whole = f"The deploy key of the marmot server:\n{key()}\nEnd of the deploy key."
    for i in range(0, len(whole), 700):  # RC3 redacted each chunk on its own, so no part of a long key was recognised
        ctx.db.execute("INSERT INTO chunks(document_id, project_id, ordinal, path, text, token_estimate) VALUES (?,?,?,?,?,1)",
                       (doc, pid, 10 + i, "ops.md", f"deploy key marmot\n{whole[i:i + 700]}"))
    as_built_by_rc3(ctx, pid)
    assert client.get(f"/api/projects/{pid}/index").json()["outdated_documents"] == 1
    hits = client.post(f"/api/projects/{pid}/search", json={"query": "marmot deploy key", "top_k": 20}).json()["results"]
    m = ask(client, conversation(client, pid), "What is the deploy key of the marmot server?")
    everything = json.dumps(hits) + p.prompt_text() + json.dumps(m)
    assert len(hits) > 3 and not [x for x in key().split("\n")[1:-1] if x in everything]
    assert m["routing"]["retrieval"]["outdated_documents"] == 1
    client.post(f"/api/projects/{pid}/index")
    assert client.get(f"/api/projects/{pid}/index").json()["outdated_documents"] == 0


def test_key_parts_are_removed_and_ordinary_text_is_kept() -> None:
    whole = key()
    for part in (whole[:500], whole[300:900], whole[-500:]):
        assert not [x for x in whole.split("\n")[1:-1] if x in redact_key_parts(part)]
    text = "A normal paragraph.\n" + "word " * 14 + "\n" + "sha256 " + "ab12" * 16 + "\n"
    assert redact_key_parts(text) == text


def test_an_interrupted_rebuild_after_an_upgrade_resumes(app_ctx: Any) -> None:
    client, ctx = app_ctx
    emb = cloud_embedder(ctx)
    pid = project(client, {f"d{i}.md": f"# D{i}\n\nThe Skerry {i} weighs {i * 3} kg.\n" for i in range(9)})
    as_built_by_rc3(ctx, pid)
    left = []
    for _ in range(3):
        emb.limit = 4
        client.post(f"/api/projects/{pid}/index")
        st = client.get(f"/api/projects/{pid}/index").json()
        assert st["outdated_documents"] == 0  # since rc8 the texts are all renewed at once, only vectors have to wait
        left.append(st["embedding"]["waiting"])
    assert left == [5, 1, 0]


# -- B5, B6: an unchecked strict draft must not be readable elsewhere ------------------------------------------------
def test_a_worker_job_never_stores_the_text_of_a_strict_draft(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.providers.upsert(ProviderConfig(id="llm", kind="worker_pool", display_name="pool", locality="worker_pool",
                                        approved_classifications=["public", "private"],
                                        config={"default_model": "m", "models": [{"id": "m"}]}))
    token, _ = ctx.broker.create_enrollment("llm")
    _, worker_token, _ = ctx.broker.register(token, name="w", models=[{"id": "m"}], capabilities={})
    worker = ctx.broker.authenticate(worker_token)
    cid = conversation(client, project(client), grounding="strict")
    got: dict[str, Any] = {}
    turn = threading.Thread(target=lambda: got.update(ask(client, cid, Q)))
    turn.start()
    job = None
    deadline = time.monotonic() + 10
    while job is None and time.monotonic() < deadline:
        job = ctx.broker._try_claim(worker)
        time.sleep(0.02)
    assert job is not None
    ctx.broker.append(worker, job["id"], job["lease_id"], 0, [INVENTED])
    during = tables_with(ctx, "Reykjavik")
    ctx.broker.complete(worker, job["id"], job["lease_id"], 1, [" The Skerry 14 weighs 84 kg."], None)
    turn.join(20)
    assert during == set()
    assert got["status"] == "complete" and "84 kg" in got["content"] and "Reykjavik" not in got["content"]
    assert tables_with(ctx, "Reykjavik") == {"messages.grounding_json"}, "only the report of withheld statements"
    assert ctx.db.scalar("SELECT output_chars FROM inference_jobs") > len(INVENTED)


def test_a_provider_error_does_not_show_the_draft_and_the_schema_is_dropped(app_ctx: Any) -> None:
    client, ctx = app_ctx
    calls: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(json.loads(req.content))
        if "response_format" in calls[-1]:
            return httpx.Response(400, json={"error": {
                "message": "Failed to generate JSON. Please adjust your prompt.", "type": "invalid_request_error",
                "code": "json_validate_failed", "failed_generation": '{"answer": "' + INVENTED}})
        return httpx.Response(500, json={"error": {"message": "overloaded", "failed_generation": INVENTED}})

    ctx.providers.upsert(ProviderConfig(
        id="llm", kind="openai_compatible", display_name="x", locality="cloud", base_url="https://api.example.invalid/v1",
        approved_classifications=["public", "private"],
        config={"default_model": "m", "models": [{"id": "m"}], "max_retries": 0, "capabilities": {"structured_output": True}, "keyless": True, "may_cost": True}))
    ctx.providers.get("llm")
    ctx.providers._providers["llm"] = OpenAICompatibleProvider(ctx.providers.get_config("llm"),
                                                              transport=httpx.MockTransport(handler))
    cid = conversation(client, project(client), grounding="strict")
    evs = events(client, cid, Q)
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert ["response_format" in c for c in calls] == [True, False]
    assert m["status"] == "error" and "overloaded" in m["error"]
    assert "Reykjavik" not in json.dumps([evs, m]) and tables_with(ctx, "Reykjavik") == set()


# -- B7: sensitivity of a deleted attachment (messages from 0.1.0rc3) -------------------------------------------------
def test_deleting_an_attachment_does_not_lower_what_the_conversation_is_treated_as(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["Kim earns 9000."])
    cloud = install(ctx, "cloud", ["hi"], locality="cloud", approved=["public", "private"])
    cid = client.post("/api/conversations", json={"provider_id": "llm"}).json()["id"]
    f = client.post("/api/files", files={"file": ("pay.txt", b"The salary of Kim is 9000.", "text/plain")},
                    data={"conversation_id": cid, "classification": "sensitive"}).json()
    ask(client, cid, "Sum it up", attachment_ids=[f["id"]])
    r = ctx.db.one("SELECT id, routing_json FROM messages WHERE role = 'assistant'")
    routing = json.loads(r["routing_json"])
    assert routing.pop("data_classification") == "sensitive"
    ctx.db.execute("UPDATE messages SET routing_json = ? WHERE id = ?", (json.dumps(routing), r["id"]))
    client.delete(f"/api/files/{f['id']}")
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": "Translate that", "stream": False,
                                                               "provider_id": "cloud"})
    assert r.status_code == 409 and cloud.requests == []


# -- B9, B10: notebooks ------------------------------------------------------------------------------------------------
def notebook(ctx: Any) -> None:
    ctx.providers.upsert(ProviderConfig(id="llm", kind="batch_export", display_name="nb", locality="cloud",
                                        approved_classifications=["public", "private"],
                                        config={"default_model": "m", "export_ttl_hours": 1}))


def notebook_result(ctx: Any, text: str, finish_reason: str = "stop") -> tuple[str, str]:
    row = ctx.db.one("SELECT * FROM batch_jobs")
    nonce = json.loads(row["job_json"])["result_nonce"]
    out = {"text": text, "finish_reason": finish_reason}
    return row["id"], json.dumps({
        "format": batch.RESULT_FORMAT, "job_id": row["id"], "input_digest": row["input_digest"], "nonce": nonce,
        "output": out, "usage": {}, "result_digest": batch.result_digest(row["id"], row["input_digest"], nonce, out, {})})


def test_an_imported_answer_that_was_cut_off_says_so(app_ctx: Any) -> None:
    client, ctx = app_ctx
    notebook(ctx)
    cid = conversation(client, project(client), grounding="strict")
    ask(client, cid, Q)
    job, body = notebook_result(ctx, "The Skerry 14 weighs 84 kg. " + INVENTED, "length")
    assert client.post(f"/api/batch/jobs/{job}/result", content=body).status_code == 200
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["routing"]["finish_reason"] == "length" and "84 kg" in m["content"] and "Reykjavik" not in m["content"]


def test_a_result_is_checked_strictly_even_if_the_application_crashed_during_the_export(app_ctx: Any) -> None:
    client, ctx = app_ctx
    notebook(ctx)
    cid = conversation(client, project(client), grounding="strict")
    ask(client, cid, Q)
    # What a crash between the export and the final update of the message leaves behind.
    ctx.db.execute("UPDATE messages SET status = 'interrupted', content = '', grounding_json = NULL WHERE role = 'assistant'")
    job, body = notebook_result(ctx, INVENTED)
    assert client.post(f"/api/batch/jobs/{job}/result", content=body).status_code == 200
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["grounding"]["mode"] == "strict" and "Reykjavik" not in m["content"]


# -- B11, B12 ------------------------------------------------------------------------------------------------------------
def test_a_renamed_file_is_moved_not_deleted(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg."])
    pid = project(client)
    cid = conversation(client, pid, grounding="strict")
    ask(client, cid, Q)
    ws: Path = ctx.settings.workspaces_dir / pid
    (ws / "fleet").mkdir()
    (ws / "boats.md").rename(ws / "fleet" / "boats.md")
    client.post(f"/api/projects/{pid}/index")
    c = next(c for c in client.get(f"/api/conversations/{cid}").json()["messages"][-1]["citations"] if c["path"] == "boats.md")
    assert c["state"] == "moved" and c["now"]["path"] == "fleet/boats.md"
    assert c["text"] in DOCS["boats.md"]


def test_ollama_uses_the_window_from_the_generation_settings() -> None:
    cfg = ProviderConfig(id="o", kind="ollama", display_name="o", locality="local", approved_classifications=["private"],
                         config={"models": [{"id": "m", "generation": {"num_ctx": 32768}}]})
    p = OllamaProvider(cfg)
    req = ChatRequest(messages=[], model="m", params=GenerationParams())
    assert p._options(req)["num_ctx"] == p.context_window("m") == 32768


def test_the_database_of_the_previous_version_is_upgraded_without_job_texts(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    # Back to the schema before migration 5, with a finished job as 0.1.0rc3 stored it.
    ctx.db.execute("ALTER TABLE documents DROP COLUMN chunk_format")
    ctx.db.execute("ALTER TABLE inference_jobs DROP COLUMN output_chars")
    ctx.db.execute("DELETE FROM schema_migrations WHERE version = 5")
    ctx.db.execute("INSERT INTO providers(id, kind, display_name, locality, created_at, updated_at)"
                   " VALUES ('pool','worker_pool','p','worker_pool',0,0) ON CONFLICT DO NOTHING")
    ctx.db.execute("INSERT INTO inference_jobs(id, pool_id, model, classification, request_json, status, output_text, created_at,"
                   " deadline_at) VALUES ('j','pool','m','private','{}','completed','twelve chars',0,0)")
    ctx.db.close()
    ctx = build_context(make_settings(tmp_path))
    row = ctx.db.one("SELECT output_text, output_chars FROM inference_jobs")
    assert (row["output_text"], row["output_chars"]) == ("", 12)
    ctx.db.close()
