"""Grounding modes through the HTTP API and the real chat pipeline, with a scripted model (no inference)."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from airag.core.context import build_context
from airag.providers.base import ErrorCode, ProviderError
from conftest import make_settings
from fixtures.scripted_provider import install

DOCS = {
    "boats.md": "# Boats\n\nThe Skerry 14 weighs 84 kg and takes five people.\n\nThe Skerry 11 weighs 58 kg.\n",
    "opening.md": "# Opening hours\n\nThe workshop opens at 08:30 and closes at 17:00.\n",
}


def project(client: Any, docs: dict[str, str] | None = None, **settings: Any) -> str:
    pid = client.post("/api/projects", json={"name": "p", "settings": settings}).json()["id"]
    for path, text in (DOCS if docs is None else docs).items():
        r = client.put(f"/api/projects/{pid}/files/content", json={"path": path, "content": text})
        assert r.status_code == 200, r.text
    out = client.post(f"/api/projects/{pid}/index").json()
    if token := out["embedding"].get("consent"):  # an embedder outside this computer: the owner of the project agrees
        client.post(f"/api/projects/{pid}/index", params={"agree": token})
    return str(pid)


def conversation(client: Any, pid: str | None, **settings: Any) -> str:
    r = client.post("/api/conversations", json={"project_id": pid, "provider_id": "llm", "settings": settings})
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def ask(client: Any, cid: str, content: str, **kw: Any) -> dict[str, Any]:
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": content, "stream": False, **kw})
    assert r.status_code == 200, r.text
    m: dict[str, Any] = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    return m


def events(client: Any, cid: str, content: str) -> list[dict[str, Any]]:
    with client.stream("POST", f"/api/conversations/{cid}/messages", json={"content": content}) as r:
        return [json.loads(ln[6:]) for ln in r.iter_lines() if ln.startswith("data: ")]


# --- strict: nothing unverified becomes visible -----------------------------------------------------------------
def test_strict_streams_no_draft_text_and_stores_none(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg. It was built in Reykjavik in 1931 by Olafur."])
    cid = conversation(client, project(client), grounding="strict")
    evs = events(client, cid, "How heavy is the Skerry 14?")
    kinds = [e["type"] for e in evs]
    assert kinds[0] == "meta" and kinds[-1] == "end" and "status" in kinds
    shown = "".join(e["text"] for e in evs if e["type"] == "delta")
    n = shown.count("[")
    assert shown.startswith("The Skerry 14 weighs 84 kg [") and n == 1
    outside_report = json.dumps([{k: v for k, v in e.items() if k != "grounding"} for e in evs])
    assert "Reykjavik" not in outside_report
    assert not re.search(r"\b1931\b", outside_report), "as a number; the same digits inside of an identifier mean nothing"
    assert evs[-1]["grounding"]["outcome"] == "partial"
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["content"] == shown
    assert [w["status"] for w in m["grounding"]["withheld"]] == ["unsupported"]


def test_strict_draft_is_never_in_the_database_while_it_is_written(app_ctx: Any) -> None:
    client, ctx = app_ctx
    seen: list[str] = []
    p = install(ctx, "llm", ["The Skerry 14 weighs 84 kg. It is made of titanium." * 30])
    original = p.stream_chat

    async def spy(req: Any, cancel: Any) -> Any:
        async for ev in original(req, cancel):
            seen.append(ctx.db.scalar("SELECT content FROM messages WHERE role = 'assistant'", (), ""))
            yield ev

    p.stream_chat = spy  # type: ignore[method-assign]
    ask(client, conversation(client, project(client), grounding="strict"), "How heavy is the Skerry 14?")
    assert seen and set(seen) == {""}


@pytest.mark.parametrize("started", [False, True])
def test_strict_failure_shows_the_error_and_no_draft(app_ctx: Any, started: bool) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["The Skerry 14 weighs 85 kg and more"])
    original = p.stream_chat

    async def breaks(req: Any, cancel: Any) -> Any:
        if started:
            async for ev in original(req, cancel):
                if ev.type == "delta":
                    yield ev
        raise ProviderError(ErrorCode.UNAVAILABLE, "gone", provider_id="llm", started_output=started)

    p.stream_chat = breaks  # type: ignore[method-assign]
    m = ask(client, conversation(client, project(client), grounding="strict"), "How heavy is the Skerry 14?")
    assert m["status"] == "error" and m["content"] == "" and "gone" in m["error"]
    assert m["grounding"] == {"mode": "strict", "outcome": "not_checked"}


def test_strict_uses_a_configured_fallback_even_after_a_hidden_partial_draft(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["x"])

    async def breaks(req: Any, cancel: Any) -> Any:
        yield __import__("airag.providers.base", fromlist=["x"]).StreamEvent(type="delta", text="The Skerry 14 weighs")
        raise ProviderError(ErrorCode.UNAVAILABLE, "gone", provider_id="llm", started_output=True)

    p.stream_chat = breaks  # type: ignore[method-assign]
    install(ctx, "second", ["It weighs 84 kg."])
    cid = conversation(client, project(client), grounding="strict", fallbacks=["second"])
    m = ask(client, cid, "How heavy is the Skerry 14?")
    assert m["provider_id"] == "second" and m["content"].startswith("It weighs 84 kg [")


def test_a_failing_verification_withholds_the_strict_answer(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg."])
    cid = conversation(client, project(client), grounding="strict")
    monkeypatch.setattr("airag.grounding.answer.Verifier", None)
    m = ask(client, cid, "How heavy is the Skerry 14?")
    assert m["status"] == "complete" and "84" not in m["content"]
    assert m["grounding"]["reason"] == "verification_failed"


# --- strict: refusals that need no model ------------------------------------------------------------------------
@pytest.mark.parametrize(("docs", "question", "reason"), [
    ({}, "How heavy is the Skerry 14?", "no_documents"),
    (DOCS, "zzqy vvkx?", "no_results"),
    (DOCS, "What is the weight for item HL-4711?", "not_mentioned"),
])
def test_strict_refuses_without_asking_the_model(app_ctx: Any, docs: dict[str, str], question: str, reason: str) -> None:
    client, ctx = app_ctx
    ctx.retrieval.embedder = None  # vector search always returns something; keyword search does not
    p = install(ctx, "llm", ["never used"])
    m = ask(client, conversation(client, project(client, docs), grounding="strict"), question)
    assert p.requests == []
    assert m["status"] == "complete" and m["provider_id"] is None
    assert m["routing"]["answered_by"] == "application"
    assert m["grounding"]["reason"] == reason and m["content"].startswith("I can't answer this")


def test_strict_without_a_project_says_why(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["never used"])
    assert ask(client, conversation(client, None, grounding="strict"), "Hello?")["grounding"]["reason"] == "no_project"


# --- assisted and general ----------------------------------------------------------------------------------------
def test_assisted_streams_the_model_text_unchanged_and_marks_statements(app_ctx: Any) -> None:
    client, ctx = app_ctx
    text = "The Skerry 14 weighs 84 kg. Rowing also trains the back."
    p = install(ctx, "llm", [text])
    cid = conversation(client, project(client))
    assert client.get(f"/api/conversations/{cid}").json()["grounding"] == "assisted"
    evs = events(client, cid, "How heavy is the Skerry 14?")
    assert "".join(e["text"] for e in evs if e["type"] == "delta") == text
    assert [c["status"] for c in evs[-1]["grounding"]["claims"]] == ["supported", "unsupported"]
    assert "Skerry 14 weighs 84 kg" in p.prompt_text() and "general knowledge" in p.prompt_text()


def test_general_mode_neither_searches_nor_cites(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["Hello."])
    m = ask(client, conversation(client, project(client), grounding="general"), "How heavy is the Skerry 14?")
    assert m["citations"] == [] and "84 kg" not in p.prompt_text() and "<source" not in p.prompt_text()
    assert m["grounding"] == {"mode": "general", "outcome": "not_checked"}


def test_request_overrides_conversation_which_overrides_project(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg."])
    pid = project(client, default_grounding="strict")
    cid = conversation(client, pid)
    q = "How heavy is the Skerry 14?"
    assert ask(client, cid, q)["grounding"]["mode"] == "strict"
    client.patch(f"/api/conversations/{cid}", json={"settings": {"grounding": "assisted"}})
    assert ask(client, cid, q)["grounding"]["mode"] == "assisted"
    assert ask(client, cid, q, grounding="general")["grounding"]["mode"] == "general"
    assert ask(client, cid, q, use_retrieval=False)["grounding"]["mode"] == "general"


def test_invalid_modes_are_refused(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["x"])
    pid = project(client)
    assert client.post("/api/projects", json={"name": "q", "settings": {"default_grounding": "x"}}).status_code == 400
    assert client.post("/api/conversations", json={"settings": {"grounding": "loose"}}).status_code == 400
    cid = conversation(client, pid)
    assert client.post(f"/api/conversations/{cid}/messages", json={"content": "x", "grounding": "x"}).status_code == 422
    code = {"project_id": pid, "mode": "code", "provider_id": "llm"}
    assert client.post("/api/conversations", json={**code, "settings": {"grounding": "strict"}}).status_code == 400
    cid = client.post("/api/conversations", json=code).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": "x", "grounding": "strict", "stream": False})
    assert r.status_code == 400


# --- questions in context ---------------------------------------------------------------------------------------
def test_a_follow_up_is_searched_together_with_the_previous_question(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.retrieval.embedder = None
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg.", "It takes five people."])
    cid = conversation(client, project(client), grounding="strict")
    ask(client, cid, "How heavy is the Skerry 14?")
    m = ask(client, cid, "And how many does it take?")
    assert m["routing"]["retrieval"]["with_previous_question"] is True
    assert m["content"].startswith("It takes five people [")


def test_names_that_no_document_mentions_are_pointed_out_to_the_model(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["The sources do not say this."])
    ask(client, conversation(client, project(client), grounding="strict"), "Does Marguerite know when the workshop opens?")
    assert "never mention \"Marguerite\"" in p.prompt_text()


def test_attached_files_are_sources_too(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", ["The lantern has 12 volts."])
    cid = conversation(client, project(client), grounding="strict")
    f = client.post("/api/files", files={"file": ("lamp.txt", b"The lantern needs 12 volts.", "text/plain")},
                    data={"conversation_id": cid}).json()
    m = ask(client, cid, "How many volts for the lantern?", attachment_ids=[f["id"]])
    assert m["content"] == "The lantern has 12 volts [1]."
    assert m["citations"][0]["kind"] == "attachment" and m["citations"][0]["file_id"] == f["id"]
    assert p.prompt_text().count('<source number="1"') == 1


# --- citations over time ----------------------------------------------------------------------------------------
def test_stored_citations_show_what_became_of_the_document(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg [1]."])
    pid = project(client)
    cid = conversation(client, pid)
    m = ask(client, cid, "How heavy is the Skerry 14?")

    def boat() -> dict[str, Any]:
        cites = client.get(f"/api/conversations/{cid}").json()["messages"][-1]["citations"]
        return next(c for c in cites if c["path"] == "boats.md")

    def write(text: str) -> None:
        old = client.get(f"/api/projects/{pid}/files/content", params={"path": "boats.md"}).json()
        r = client.put(f"/api/projects/{pid}/files/content",
                       json={"path": "boats.md", "content": text, "base_sha256": old.get("sha256")})
        assert r.status_code == 200, r.text
        client.post(f"/api/projects/{pid}/index")

    first = boat()
    assert first["state"] == "current" and "84 kg" in first["text"] and len(first["document_sha256"]) == 64
    write("# Intro\n\n" + "Something new. " * 200 + "\n\n" + DOCS["boats.md"])
    assert boat()["state"] == "moved" and boat()["now"]["start_line"] > first["start_line"]
    write("# Boats\n\nThe Skerry 14 weighs 90 kg.\n")
    changed = boat()
    assert changed["state"] == "changed" and "84 kg" in changed["text"]  # the evidence of then is kept
    ctx.db.execute("DELETE FROM documents WHERE project_id = ? AND path = 'boats.md'", (pid,))
    assert boat()["state"] == "deleted"
    assert m["content"] == client.get(f"/api/conversations/{cid}").json()["messages"][-1]["content"]


def test_report_and_evidence_survive_a_restart(tmp_path: Any) -> None:
    from fastapi.testclient import TestClient

    from airag.api.app import create_app
    from conftest import TEST_PASSWORD, login

    settings = make_settings(tmp_path)
    ctx = build_context(settings)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as client:
        login(client)
        install(ctx, "llm", ["The Skerry 14 weighs 84 kg."])
        cid = conversation(client, project(client), grounding="strict")
        before = ask(client, cid, "How heavy is the Skerry 14?")
        ctx.db.execute("UPDATE messages SET status = 'streaming', content = '', grounding_json = NULL"
                       " WHERE role = 'assistant' AND id != ?", (before["id"],))
    ctx.db.close()
    ctx = build_context(settings)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as client:
        login(client)
        after = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    ctx.db.close()
    assert after == before


def test_messages_from_before_this_version_still_open(app_ctx: Any) -> None:
    client, ctx = app_ctx
    install(ctx, "llm", ["The Skerry 14 weighs 84 kg."])
    cid = conversation(client, project(client), use_retrieval=False)
    ask(client, cid, "hello")
    old = {"n": 1, "chunk_id": 5, "document_id": "d_gone", "path": "x.md", "start_line": 1, "end_line": 2, "snippet": "s"}
    ctx.db.execute("UPDATE messages SET grounding_json = NULL, citations_json = ? WHERE role = 'assistant'",
                   (json.dumps([old]),))
    conv = client.get(f"/api/conversations/{cid}").json()
    assert conv["grounding"] == "general"  # the switch stored by 0.1.0rc3
    assert conv["messages"][-1]["grounding"] is None and conv["messages"][-1]["citations"][0]["state"] == "deleted"


# --- structured output -------------------------------------------------------------------------------------------
STRICT_JSON = json.dumps({"evidence": [{"source": 1, "quote": "The Skerry 14 weighs 84 kg"}], "answer": "The Skerry 14 weighs 84 kg."})


def test_only_strict_mode_asks_for_the_schema(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", [STRICT_JSON], structured=True)
    cid = conversation(client, project(client))
    m = ask(client, cid, "How heavy is the Skerry 14?", grounding="strict")
    assert m["content"] == "The Skerry 14 weighs 84 kg [1]." and p.requests[-1].response_schema
    ask(client, cid, "How heavy is the Skerry 14?", grounding="assisted")
    assert p.requests[-1].response_schema is None


def test_a_server_that_refuses_the_schema_is_asked_again_without_it_and_remembered(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", [ProviderError(ErrorCode.BAD_REQUEST, "bad request (400): 'response_format' is not supported"),
                             STRICT_JSON], structured=True)
    cid = conversation(client, project(client), grounding="strict")
    assert ask(client, cid, "How heavy is the Skerry 14?")["content"] == "The Skerry 14 weighs 84 kg [1]."
    assert [bool(r.response_schema) for r in p.requests] == [True, False]
    ask(client, cid, "How heavy is the Skerry 14?")
    assert [bool(r.response_schema) for r in p.requests] == [True, False, False]


def test_other_bad_requests_are_not_repeated(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = install(ctx, "llm", [ProviderError(ErrorCode.BAD_REQUEST, "bad request (400): unknown model")], structured=True)
    m = ask(client, conversation(client, project(client), grounding="strict"), "How heavy is the Skerry 14?")
    assert m["status"] == "error" and len(p.requests) == 1


# --- upgrade ------------------------------------------------------------------------------------------------------
def test_upgrade_keeps_old_conversations_readable_and_their_choice(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A database written by 0.1.0rc3 (schema 3): old answers have no report, "no project knowledge" stays off."""
    from airag.db import migrate as mig

    every = mig.available_migrations()
    monkeypatch.setattr(mig, "available_migrations", lambda: every[:3])
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("u", "correct-horse-battery-staple")
    uid = ctx.db.scalar("SELECT id FROM users")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p',?,'n',0,0)", (uid,))
    for cid, settings in (("c_off", '{"use_retrieval": false}'), ("c_on", '{"use_retrieval": true}'), ("c_new", "{}")):
        ctx.db.execute("INSERT INTO conversations(id, owner_id, project_id, title, settings_json, created_at, updated_at)"
                       " VALUES (?,?,'p','t',?,0,0)", (cid, uid, settings))
    ctx.db.execute("INSERT INTO messages(id, conversation_id, role, content, status, citations_json, created_at, updated_at)"
                   " VALUES ('m','c_on','assistant','It is 5 [1].','complete',"
                   " '[{\"n\": 1, \"path\": \"a.md\", \"document_id\": \"gone\"}]', 0, 0)")
    ctx.db.close()
    monkeypatch.setattr(mig, "available_migrations", lambda: every)
    ctx = build_context(make_settings(tmp_path))
    try:
        modes = {c: ctx.chat.mode_of(ctx.chat.get_conversation(uid, c)) for c in ("c_off", "c_on", "c_new")}
        assert modes == {"c_off": "general", "c_on": "assisted", "c_new": "assisted"}
        [m] = ctx.chat.history("c_on")
        assert m["content"] == "It is 5 [1]." and m["grounding"] is None
        ctx.retrieval.citation_states(m["citations"])
        assert m["citations"][0]["state"] in ("deleted", "unknown")
    finally:
        ctx.db.close()
