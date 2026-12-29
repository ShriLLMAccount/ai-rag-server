"""Regression tests for defects confirmed by the RC4 engineering review (docs/rc4/INDEPENDENT_REVIEW.md).

Each test drives public behaviour only, so it can be run against the exact RC3 tree: every one of them failed there
(``scripts/failfirst_rc4.sh``).
"""

from __future__ import annotations

import asyncio
import io
import time
import zipfile

import pytest

from airag.providers.base import ErrorCode, ProviderError
from fixtures.scripted_provider import install


def _project(client, classification="private") -> str:
    return client.post("/api/projects", json={"name": "p", "classification": classification}).json()["id"]


def _doc(client, pid, name, data, classification=None, mime="application/octet-stream") -> dict:
    form = {"project_id": pid, "kind": "document"}
    if classification:
        form["classification"] = classification
    r = client.post("/api/files", files={"file": (name, data if isinstance(data, bytes) else data.encode(), mime)},
                    data=form)
    assert r.status_code == 200, r.text
    return r.json()


def _conv(client, provider, pid=None, **kw) -> str:
    return client.post("/api/conversations", json={"title": "t", "provider_id": provider, "project_id": pid,
                                                   **kw}).json()["id"]


def _send(client, cid, text, **kw):
    return client.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, **kw})


# -- privacy -------------------------------------------------------------------------------------------------------
def test_answers_derived_from_sensitive_documents_do_not_leak_to_a_less_trusted_provider_later(app_ctx) -> None:
    """R4-01: turn 1 is routed as `sensitive` because of a retrieved document; its answer is part of the history of
    turn 2, which therefore must not go to a provider that is only approved for `private` data."""
    client, ctx = app_ctx
    pid = _project(client)
    _doc(client, pid, "payroll.md", "# Payroll\n\nThe walrus bonus pool holds 88,412 crowns.\n", "sensitive")
    client.post(f"/api/projects/{pid}/index")
    install(ctx, "trusted", ["The walrus bonus pool holds 88,412 crowns [1]."])
    cloud = install(ctx, "cloud", ["Hello."], locality="cloud", approved=["public", "private"])
    cid = _conv(client, "trusted", pid)
    assert _send(client, cid, "How large is the walrus bonus pool?").json()["classification"] == "sensitive"
    r = _send(client, cid, "Thanks, tell me a joke.", provider_id="cloud", use_retrieval=False)
    assert r.status_code == 409, "history with sensitive content was routed to a provider without approval"
    assert cloud.requests == []


def test_local_providers_only_is_enforced_by_the_server_on_retry(app_ctx) -> None:
    """R4-02: the browser's Retry request does not repeat `local_only`; the stored conversation setting must hold."""
    client, ctx = app_ctx
    cloud = install(ctx, "cloud", ["hi"], locality="cloud", approved=["public", "private"])
    install(ctx, "loc", ["hi"])
    cid = _conv(client, "loc", settings={"local_only": True})
    assert _send(client, cid, "hello", local_only=True).status_code == 200
    client.patch(f"/api/conversations/{cid}", json={"provider_id": "cloud"})
    r = client.post(f"/api/conversations/{cid}/regenerate", json={"stream": False})
    assert r.status_code == 409 and cloud.requests == []


def test_private_key_longer_than_one_chunk_is_redacted(app_ctx) -> None:
    """R4-03: redaction ran per chunk, so a key block split over two chunks matched in neither."""
    client, ctx = app_ctx
    pid = _project(client)
    body = "\n".join("MIIzebra" + "Q" * 56 for _ in range(60))
    kind = "PRIVATE KEY"
    text = f"# Notes\n\nintro\n\n-----BEGIN RSA {kind}-----\n{body}\n-----END RSA {kind}-----\n\nafter the key\n"
    _doc(client, pid, "notes.md", text)
    client.post(f"/api/projects/{pid}/index")
    stored = "\n".join(r["text"] for r in ctx.db.query("SELECT text FROM chunks WHERE project_id = ?", (pid,)))
    assert "MIIzebra" not in stored
    assert "after the key" in stored
    row = ctx.db.one("SELECT start_line, end_line FROM chunks WHERE project_id = ? AND text LIKE '%after the key%'",
                     (pid,))
    line = text.split("\n").index("after the key") + 1
    assert row["start_line"] <= line <= row["end_line"], "redaction must not shift line numbers"


# -- context construction ----------------------------------------------------------------------------------------
def test_retrieved_context_fits_the_models_window(app_ctx) -> None:
    """R4-04: the 3000-token context budget ignored the window of the selected model."""
    client, ctx = app_ctx
    pid = _project(client)
    for i in range(12):
        _doc(client, pid, f"d{i}.md", f"# Quokka {i}\n\n" + f"The quokka ledger row {i} lists item {i}. " * 40)
    client.post(f"/api/projects/{pid}/index")
    p = install(ctx, "small", ["ok"], config={"models": [{"id": "scripted", "context_length": 2048}]})
    cid = _conv(client, "small", pid)
    assert _send(client, cid, "quokka ledger", params={"max_tokens": 256}).json()["status"] == "complete"
    assert len(p.prompt_text()) / 4 + 256 <= 2048
    assert '<source number="1"' in p.prompt_text()


def test_fallback_prompt_leaves_room_for_the_retrieved_context(app_ctx) -> None:
    """R4-05: for a fallback provider the history budget was computed as if there were no retrieved context."""
    client, ctx = app_ctx
    pid = _project(client)
    for i in range(6):
        _doc(client, pid, f"d{i}.md", f"# Quokka {i}\n\n" + f"The quokka ledger row {i} lists item {i}. " * 40)
    client.post(f"/api/projects/{pid}/index")
    install(ctx, "first", ["x" * 1500] * 8 + [ProviderError(ErrorCode.UNAVAILABLE, "down")])
    second = install(ctx, "second", ["ok"], config={"models": [{"id": "scripted", "context_length": 4096}]})
    cid = _conv(client, "first", pid)
    for i in range(8):
        _send(client, cid, f"filler {i} " + "y" * 1000, use_retrieval=False)
    r = _send(client, cid, "quokka ledger", fallbacks=["second"], params={"max_tokens": 256}).json()
    assert r["status"] == "complete" and second.requests
    assert len(second.prompt_text()) / 4 + 256 <= 4096


def test_old_citation_markers_are_not_replayed_as_if_they_named_the_current_sources(app_ctx) -> None:
    """R4-06: `[1]` in an earlier answer meant another turn's source, but the prompt numbered the new sources 1..n."""
    client, ctx = app_ctx
    pid = _project(client)
    _doc(client, pid, "a.md", "# Alpha\n\nThe alpha marmot sleeps at noon.\n")
    _doc(client, pid, "b.md", "# Beta\n\nThe beta falcon eats plums.\n")
    client.post(f"/api/projects/{pid}/index")
    p = install(ctx, "s", ["The alpha marmot sleeps at noon [1]."])
    cid = _conv(client, "s", pid)
    _send(client, cid, "alpha marmot")
    _send(client, cid, "beta falcon plums")
    earlier = [m for m in p.requests[-1].messages if m["role"] == "assistant"]
    assert earlier and "sleeps at noon" in earlier[0]["content"] and "[1]" not in earlier[0]["content"]


# -- generation lifecycle ------------------------------------------------------------------------------------------
def test_truncated_answer_is_not_presented_as_complete_without_notice(app_ctx) -> None:
    """R4-07: `finish_reason = length` was dropped; the UI showed a cut-off answer as a finished one."""
    client, ctx = app_ctx
    install(ctx, "s", ["The three steps are: first, open the"], finish_reason="length")
    cid = _conv(client, "s")
    _send(client, cid, "steps?")
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["routing"].get("finish_reason") == "length"


def test_invalid_parameters_are_refused_before_a_message_is_created(app_ctx) -> None:
    """R4-08: a non-numeric parameter raised after the assistant row was inserted; it stayed `streaming` forever
    and could not be deleted."""
    client, ctx = app_ctx
    cid = _conv(client, "simulated")
    try:
        r = _send(client, cid, "x", params={"max_tokens": None})
        assert r.status_code in (400, 422)
    except TypeError:
        pass  # RC3: the test client re-raises the unhandled server error
    assert ctx.db.scalar("SELECT COUNT(*) FROM messages WHERE status = 'streaming'") == 0


async def test_stop_takes_effect_while_the_model_is_still_reading_the_prompt(ctx) -> None:
    """R4-09: cancellation was only noticed when the next token arrived (tens of seconds on a CPU server)."""
    from airag.core.chat import SendOptions
    from airag.db import new_id, now

    ctx.auth.create_user("bob", "correct-horse-battery-staple", is_admin=True)
    uid = ctx.db.scalar("SELECT id FROM users WHERE username = 'bob'")
    install(ctx, "slow", ["late"], first_token_delay_s=6.0)
    cid = new_id("c_")
    ctx.db.execute("INSERT INTO conversations(id, owner_id, created_at, updated_at) VALUES (?,?,?,?)",
                   (cid, uid, now(), now()))
    res = await ctx.chat.send(uid, cid, "hello", SendOptions(provider_id="slow"))
    gen = ctx.generations.get(res["message_id"])
    await asyncio.sleep(0.2)
    t0 = time.monotonic()
    ctx.generations.cancel(res["message_id"])
    await asyncio.wait_for(gen.task, timeout=20)
    assert time.monotonic() - t0 < 2.0
    assert ctx.db.scalar("SELECT status FROM messages WHERE id = ?", (res["message_id"],)) == "cancelled"


def test_question_is_stored_before_its_answer_even_when_the_database_is_busy(app_ctx) -> None:
    """R4-20: the answer's timestamp was taken before waiting for the write lock and the question's after it, so a
    turn sent while another writer was active (indexing) was stored, shown and replayed answer first."""
    import threading

    client, ctx = app_ctx
    install(ctx, "s", ["hello back"])
    cid = _conv(client, "s")
    held, release = threading.Event(), threading.Event()

    def writer() -> None:
        with ctx.db.tx() as c:
            c.execute("UPDATE index_state SET status = status")
            held.set()
            release.wait(5)

    th = threading.Thread(target=writer)
    th.start()
    held.wait(5)
    threading.Timer(0.3, release.set).start()
    _send(client, cid, "hello")
    th.join()
    assert [m["role"] for m in client.get(f"/api/conversations/{cid}").json()["messages"]] == ["user", "assistant"]


def _attach(client, cid, name, text) -> str:
    r = client.post("/api/files", files={"file": (name, text.encode(), "text/plain")},
                    data={"conversation_id": cid, "kind": "attachment"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_a_large_attachment_is_shortened_visibly_instead_of_overflowing_the_window(app_ctx) -> None:
    """R4-16: attachments were not part of the prompt budget at all."""
    client, ctx = app_ctx
    p = install(ctx, "small", ["ok"], config={"models": [{"id": "scripted", "context_length": 4096}]})
    cid = _conv(client, "small")
    fid = _attach(client, cid, "log.txt", "\n".join(f"line {i} of the osprey log" for i in range(2400)))
    r = _send(client, cid, "Summarise the log.", attachment_ids=[fid], params={"max_tokens": 256}).json()
    assert r["status"] == "complete"
    assert len(p.prompt_text()) / 4 + 256 <= 4096
    assert "line 0 of the osprey log" in p.prompt_text() and "truncated" in p.prompt_text()


def test_an_attachment_is_still_available_to_the_model_on_the_next_turn(app_ctx) -> None:
    """R4-17: attachments were only sent with the message they were attached to; follow-up questions were answered
    without them and without any notice."""
    client, ctx = app_ctx
    p = install(ctx, "s", ["ok"])
    cid = _conv(client, "s")
    fid = _attach(client, cid, "notes.txt", "The osprey nests on pier nine.")
    _send(client, cid, "Read this.", attachment_ids=[fid])
    _send(client, cid, "Where does it nest?")
    assert "pier nine" in p.prompt_text()


async def test_ollama_is_told_the_context_window_the_prompt_was_built_for(ctx) -> None:
    """R4-18: with no configured context length the application filled 8192 tokens but sent no ``num_ctx``, so Ollama
    applied its own smaller default and silently dropped the start of the prompt (the sources)."""
    import httpx

    from airag.core.chat import SendOptions
    from airag.db import new_id, now
    from airag.providers.base import ProviderConfig
    from airag.providers.ollama import OllamaProvider

    sent: list[dict] = []

    def handler(r: httpx.Request) -> httpx.Response:
        import json

        if r.method == "GET":  # the list of models, which is asked for before a request
            return httpx.Response(200, json={"models": [{"name": "m:1b"}]})
        sent.append(json.loads(r.content))
        done = {"message": {"role": "assistant", "content": "ok"}, "done": True, "done_reason": "stop"}
        return httpx.Response(200, content=json.dumps(done) + "\n")

    ctx.auth.create_user("bob", "correct-horse-battery-staple", is_admin=True)
    uid = ctx.db.scalar("SELECT id FROM users WHERE username = 'bob'")
    ctx.providers.upsert(ProviderConfig(id="oll", kind="ollama", display_name="o", locality="local",
                                        base_url="http://127.0.0.1:11434", config={"models": [{"id": "m:1b"}]},
                                        approved_classifications=["public", "private"]))
    ctx.providers.get("oll")
    ctx.providers._providers["oll"] = OllamaProvider(ctx.providers.get_config("oll"),
                                                     transport=httpx.MockTransport(handler))
    cid = new_id("c_")
    ctx.db.execute("INSERT INTO conversations(id, owner_id, provider_id, created_at, updated_at) VALUES (?,?,?,?,?)",
                   (cid, uid, "oll", now(), now()))
    for i in range(12):
        res = await ctx.chat.send(uid, cid, f"turn {i} " + "word " * 700, SendOptions(params={"max_tokens": 128}))
        await ctx.generations.get(res["message_id"]).task
    chars = sum(len(m["content"]) for m in sent[-1]["messages"])
    assert sent[-1]["options"].get("num_ctx"), "the server default window applies silently"
    assert chars / 4 + 128 <= sent[-1]["options"]["num_ctx"]


def test_an_empty_answer_is_reported_as_a_failure(app_ctx) -> None:
    """R4-19: a model that returned nothing (for example only hidden reasoning until the token limit) produced a blank
    message marked ``complete``."""
    client, ctx = app_ctx
    install(ctx, "s", [""], finish_reason="length")
    cid = _conv(client, "s")
    r = _send(client, cid, "hello").json()
    assert r["status"] == "error" and "empty" in r["error"]


# -- citations: locations that exist --------------------------------------------------------------------------------
def _docx(paras: list[str]) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<?xml version="1.0"?><w:document xmlns:w="{ns}"><w:body>'
           + "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paras) + "</w:body></w:document>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


@pytest.mark.parametrize("name", ["page.html", "report.docx"])
def test_no_line_numbers_are_claimed_for_formats_without_source_lines(app_ctx, name) -> None:
    """R4-10: line numbers of the *extracted text* were shown as if they were lines of the HTML/DOCX file."""
    client, _ = app_ctx
    pid = _project(client)
    data = (b"<html><head><style>\nbody{}\n</style></head>\n<body>\n\n\n<p>The ocelot timetable is monthly.</p></body>"
            b"</html>") if name.endswith("html") else _docx(["Intro", "The ocelot timetable is monthly."])
    _doc(client, pid, name, data)
    client.post(f"/api/projects/{pid}/index")
    hit = client.post(f"/api/projects/{pid}/search", json={"query": "ocelot timetable"}).json()["results"][0]
    assert hit["start_line"] is None and hit["end_line"] is None


def test_pdf_chunk_is_attributed_to_the_page_its_text_is_on() -> None:
    """R4-11: a chunk that began with the end of page 1 was labelled with the first marker inside it (page 2), and a
    chunk without a marker had no page at all."""
    from airag.retrieval.chunking import chunk_document

    p1 = "\n".join(f"alpha line {i} on the first page" for i in range(40))
    p2 = "\n".join(f"beta line {i} on the second page" for i in range(120))
    text = f"\n\n[page 1]\n{p1}\n\n[page 2]\n{p2}"
    chunks = chunk_document(text, "pdf", 1800, 200)
    for c in chunks:
        first = next(ln for ln in c.text.split("\n") if ln.startswith(("alpha", "beta")))
        assert c.metadata.get("page") == (1 if first.startswith("alpha") else 2), c.text[:60]


# -- index lifecycle -----------------------------------------------------------------------------------------------
class _FlakyEmbedder:
    key = "flaky-v1"
    dim = 64
    semantic = False

    def __init__(self) -> None:
        self.fail_on = ""

    async def embed(self, texts):
        from airag.retrieval.embeddings import hash_embed

        if self.fail_on and any(self.fail_on in t for t in texts):
            raise ProviderError(ErrorCode.UNAVAILABLE, "embedding server is down")
        return [hash_embed(t, 64) for t in texts]


def test_a_failed_forced_reindex_keeps_the_existing_index(app_ctx) -> None:
    """R4-12: `force` deleted every document first, so an unreachable embedder destroyed keyword search as well."""
    client, ctx = app_ctx
    emb = ctx.retrieval.embedder = _FlakyEmbedder()
    pid = _project(client)
    _doc(client, pid, "a.md", "# Alpha\n\nThe alpha marmot sleeps at noon.\n")
    assert client.post(f"/api/projects/{pid}/index").status_code == 200
    emb.fail_on = "marmot"
    assert "is down" in client.post(f"/api/projects/{pid}/index?force=true").json()["embedding"]["error"]
    hits = client.post(f"/api/projects/{pid}/search", json={"query": "alpha marmot", "mode": "keyword"}).json()
    assert hits["results"], "keyword search must survive a failed re-index"


def test_vector_search_sees_documents_updated_before_an_indexing_run_failed(app_ctx) -> None:
    """R4-13: the cached matrix was only invalidated by a successful run, so updated documents vanished from vector
    results after a run that failed on a later document."""
    client, ctx = app_ctx
    emb = ctx.retrieval.embedder = _FlakyEmbedder()
    pid = _project(client)
    ws = ctx.settings.workspaces_dir / pid
    (ws / "a.md").write_text("# Alpha\n\nThe alpha marmot sleeps at noon.\n")
    (ws / "z.md").write_text("# Zeta\n\nThe zeta falcon eats plums.\n")
    client.post(f"/api/projects/{pid}/index")
    search = {"query": "alpha marmot sleeps", "mode": "vector"}
    assert client.post(f"/api/projects/{pid}/search", json=search).json()["results"][0]["path"] == "a.md"
    (ws / "a.md").write_text("# Alpha\n\nThe alpha marmot sleeps at midnight now.\n")
    (ws / "z.md").write_text("# Zeta\n\nThe zeta falcon is broken.\n")
    emb.fail_on = "broken"
    assert "is down" in client.post(f"/api/projects/{pid}/index").json()["embedding"]["error"]
    # Since rc8 both new texts are found by keyword at once, and vector search says that it is incomplete instead of leaving one out.
    assert "incomplete (1 of 2" in client.post(f"/api/projects/{pid}/search", json=search).json()["info"]["vector_skipped"]
    for word, path in (("midnight", "a.md"), ("broken", "z.md")):
        found = client.post(f"/api/projects/{pid}/search", json={"query": word, "mode": "keyword"}).json()["results"]
        assert [r["path"] for r in found] == [path]
    emb.fail_on = ""
    client.post(f"/api/projects/{pid}/index")
    res = client.post(f"/api/projects/{pid}/search", json=search).json()["results"]
    assert res[0]["path"] == "a.md" and "midnight" in res[0]["text"]


def test_forced_reindex_keeps_document_identity(app_ctx) -> None:
    """R4-14: re-indexing gave every document a new id, orphaning the document ids stored in old citations."""
    client, ctx = app_ctx
    pid = _project(client)
    _doc(client, pid, "a.md", "# Alpha\n\nThe alpha marmot sleeps at noon.\n")
    client.post(f"/api/projects/{pid}/index")
    before = ctx.db.scalar("SELECT id FROM documents WHERE project_id = ?", (pid,))
    client.post(f"/api/projects/{pid}/index?force=true")
    assert ctx.db.scalar("SELECT id FROM documents WHERE project_id = ?", (pid,)) == before


async def test_indexing_a_large_file_does_not_freeze_other_requests(ctx) -> None:
    """R4-15: hash embedding and the chunk writes of a whole document ran on the event loop."""
    from airag.db import new_id, now

    ctx.auth.create_user("bob", "correct-horse-battery-staple", is_admin=True)
    uid = ctx.db.scalar("SELECT id FROM users WHERE username = 'bob'")
    pid = new_id("p_")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                   (pid, uid, "big", now(), now()))
    ws = ctx.settings.workspaces_dir / pid
    ws.mkdir(parents=True)
    (ws / "big.txt").write_text("\n".join(f"row {i} value{i * 7919 % 99991} token{i % 977}" for i in range(110_000)))
    gaps: list[float] = []

    async def heartbeat() -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.01)
            t = time.monotonic()
            gaps.append(t - last)
            last = t

    hb = asyncio.create_task(heartbeat())
    await ctx.retrieval.index_project(pid)
    await asyncio.sleep(0.05)  # let the heartbeat observe a gap that ended together with the indexing
    hb.cancel()
    assert ctx.db.scalar("SELECT COUNT(*) FROM chunks WHERE project_id = ?", (pid,)) > 1000
    assert max(gaps) < 0.5, f"the event loop was blocked for {max(gaps):.2f}s"


def test_prompt_that_the_provider_finds_too_long_is_rebuilt_smaller_once(app_ctx) -> None:
    """Token counts are estimates (4 characters per token); dense text can exceed the window although it "fitted"."""
    client, ctx = app_ctx
    pid = _project(client)
    for i in range(8):
        _doc(client, pid, f"d{i}.md", f"# Quokka {i}\n\n" + f"The quokka ledger row {i} lists item {i}. " * 40)
    client.post(f"/api/projects/{pid}/index")
    over = ProviderError(ErrorCode.CONTEXT_LENGTH, "context length exceeded")
    p = install(ctx, "s", [over, "Row 1 [1]."])
    cid = _conv(client, "s", pid)
    r = _send(client, cid, "quokka ledger").json()
    assert r["status"] == "complete" and len(p.requests) == 2
    assert len(p.prompt_text(1)) < 0.8 * len(p.prompt_text(0))
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["routing"]["prompt"]["reduced"] is True
    assert len(m["citations"]) == p.prompt_text(1).count('<source number="')
    never = install(ctx, "never", [over])
    assert _send(client, cid, "quokka ledger", provider_id="never").json()["status"] == "error"
    assert len(never.requests) == 2
