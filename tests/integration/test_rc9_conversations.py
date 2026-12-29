"""RC9: conversations. Nothing that was asked or answered disappears by asking again, and nothing old misleads what comes after.

EVIDENCE LEVEL: the application in this process with the simulated provider, which answers from the request alone.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from airag.providers.base import ProviderConfig
from airag.workers import batch

PROJECT = {"name": "Kiln", "classification": "private"}


def new(client: Any, **kw: Any) -> str:
    r = client.post("/api/conversations", json={"title": "t", "provider_id": "simulated", **kw})
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def say(client: Any, cid: str, text: str, **kw: Any) -> dict[str, Any]:
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": text, "stream": False, **kw})
    assert r.status_code == 200, r.text
    return dict(r.json())


def conv(client: Any, cid: str) -> dict[str, Any]:
    return dict(client.get(f"/api/conversations/{cid}").json())


def texts(client: Any, cid: str) -> list[str]:
    return [m["content"] if m["role"] == "user" else "A" for m in conv(client, cid)["messages"]]


def heard(ctx: Any, monkeypatch: Any) -> list[list[dict[str, Any]]]:
    """The messages of every request that a provider gets from now on."""
    out: list[list[dict[str, Any]]] = []
    p = ctx.providers.get("simulated")
    real = p.stream_chat

    def listen(req: Any, cancel: Any) -> Any:
        out.append(req.messages)
        return real(req, cancel)

    monkeypatch.setattr(p, "stream_chat", listen)
    return out


# --- changing a question, asking again -------------------------------------------------------------------------------------------
def test_a_changed_question_takes_the_place_of_the_old_one_and_of_all_that_followed(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    cid = new(client)
    for q in ("first", "How hot is the RED kiln?", "and the next?"):
        say(client, cid, q)
    second = conv(client, cid)["messages"][2]
    got = heard(ctx, monkeypatch)
    r = client.post(f"/api/messages/{second['id']}/edit", json={"content": "How hot is the BLUE kiln?", "stream": False})
    assert r.status_code == 200, r.text
    assert texts(client, cid) == ["first", "A", "How hot is the BLUE kiln?", "A"]
    assert "RED" not in json.dumps(got) and "and the next" not in json.dumps(got) and "first" in json.dumps(got)
    now = conv(client, cid)["messages"]
    assert [m["versions"] for m in now] == [0, 0, 1, 0]
    [old] = client.get(f"/api/messages/{now[2]['id']}/versions").json()
    assert [m["content"] for m in old["messages"] if m["role"] == "user"] == ["How hot is the RED kiln?", "and the next?"]


def test_asking_again_keeps_the_old_answers(client: Any) -> None:
    cid = new(client)
    say(client, cid, "q")
    for _ in range(2):
        assert client.post(f"/api/conversations/{cid}/regenerate", json={"stream": False}).status_code == 200
    [question, _] = conv(client, cid)["messages"]
    assert question["versions"] == 2
    old = client.get(f"/api/messages/{question['id']}/versions").json()
    assert [[m["role"] for m in v["messages"]] for v in old] == [["user", "assistant"]] * 2
    assert old[0]["replaced_at"] > old[1]["replaced_at"], "the newest first"


def test_a_change_that_no_provider_may_get_changes_nothing(client: Any) -> None:
    cid = new(client)
    say(client, cid, "q")
    before = conv(client, cid)["messages"]
    client.patch(f"/api/conversations/{cid}", json={"provider_id": None})
    r = client.post(f"/api/messages/{before[0]['id']}/edit", json={"content": "other", "stream": False})
    assert r.status_code == 409
    assert [m["id"] for m in conv(client, cid)["messages"]] == [m["id"] for m in before]


def test_only_a_question_that_is_part_of_the_conversation_can_be_changed(client: Any) -> None:
    cid = new(client)
    say(client, cid, "q")
    [question, answer] = conv(client, cid)["messages"]
    assert client.post(f"/api/messages/{answer['id']}/edit", json={"content": "x"}).status_code == 400
    client.post(f"/api/messages/{question['id']}/edit", json={"content": "q2", "stream": False})
    assert client.post(f"/api/messages/{question['id']}/edit", json={"content": "q3"}).status_code == 400, "that one is no longer part of it"


async def test_two_windows_cannot_both_replace_the_same_turn(ctx: Any) -> None:
    from airag.core.chat import ChatError, SendOptions

    uid = ctx.auth.create_user("alice", "correct-horse-battery-staple").id
    ctx.db.execute("INSERT INTO conversations(id, owner_id, provider_id, created_at, updated_at) VALUES ('c', ?, 'simulated', 1, 1)", (uid,))
    first = await ctx.chat.send(uid, "c", "q", SendOptions())
    await ctx.generations.get(first["message_id"]).task
    both = await asyncio.gather(*(ctx.chat.regenerate(uid, "c", SendOptions()) for _ in range(2)), return_exceptions=True)
    refused = [r for r in both if isinstance(r, ChatError)]
    assert len(refused) == 1 and refused[0].status == 409
    done = next(r for r in both if not isinstance(r, BaseException))
    await ctx.generations.get(done["message_id"]).task
    assert [m["role"] for m in ctx.chat.history("c")] == ["user", "assistant"]


def test_a_changed_question_keeps_its_attachment_unless_told_otherwise(client: Any) -> None:
    cid = new(client)
    f = client.post("/api/files", files={"file": ("n.txt", b"cone 6", "text/plain")}, data={"conversation_id": cid}).json()
    say(client, cid, "read it", attachment_ids=[f["id"]])
    q = conv(client, cid)["messages"][0]
    client.post(f"/api/messages/{q['id']}/edit", json={"content": "read it well", "stream": False})
    q = conv(client, cid)["messages"][0]
    assert [a["id"] for a in q["attachments"]] == [f["id"]]
    client.post(f"/api/messages/{q['id']}/edit", json={"content": "never mind", "stream": False, "attachment_ids": []})
    assert conv(client, cid)["messages"][0]["attachments"] == []


def test_what_was_replaced_no_longer_raises_the_protection(client: Any) -> None:
    """The answer to the changed question was not made from the sensitive file, so it does not need its protection."""
    cid = new(client, classification="public")
    f = client.post("/api/files", files={"file": ("n.txt", b"secret glaze", "text/plain")},
                    data={"conversation_id": cid, "classification": "sensitive"}).json()
    assert say(client, cid, "read it", attachment_ids=[f["id"]])["classification"] == "sensitive"
    assert say(client, cid, "and?")["classification"] == "sensitive"
    q = conv(client, cid)["messages"][0]
    r = client.post(f"/api/messages/{q['id']}/edit", json={"content": "what is clay?", "stream": False, "attachment_ids": []})
    assert r.json()["classification"] == "public"


def test_a_notebook_job_of_a_replaced_answer_can_no_longer_be_imported(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="nb", locality="worker_pool",
                                        approved_classifications=["public", "private"], config={"model": "example"}))
    cid = new(client, provider_id="nb", model="example")
    say(client, cid, "q")
    [job] = ctx.db.query("SELECT id, status FROM batch_jobs")
    assert job["status"] == "exported"
    client.post(f"/api/conversations/{cid}/regenerate", json={"stream": False, "provider_id": "simulated"})
    assert ctx.db.scalar("SELECT status FROM batch_jobs WHERE id = ?", (job["id"],)) == "cancelled"
    uid = ctx.db.scalar("SELECT id FROM users")
    with pytest.raises(batch.BatchError, match="cancelled"):
        batch.import_result(ctx.db, uid, job["id"], b"{}")


# --- deleting, going on ------------------------------------------------------------------------------------------------------------
def test_a_deleted_question_takes_its_answer_and_its_earlier_versions_along(app_ctx: Any) -> None:
    client, ctx = app_ctx
    cid = new(client)
    for q in ("one", "two", "three"):
        say(client, cid, q)
    two = conv(client, cid)["messages"][2]
    client.post(f"/api/messages/{two['id']}/edit", json={"content": "two, better", "stream": False})
    better = conv(client, cid)["messages"][2]
    assert len(client.delete(f"/api/messages/{better['id']}").json()["deleted"]) == 2
    assert texts(client, cid) == ["one", "A"]
    assert ctx.db.scalar("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (cid,)) == 2, "no text stays behind that nobody can see"


def test_a_conversation_goes_on_from_an_earlier_answer_and_the_old_one_stays(client: Any) -> None:
    cid = new(client)
    for q in ("one", "two", "three"):
        say(client, cid, q)
    before = conv(client, cid)["messages"]
    fork = client.post(f"/api/messages/{before[3]['id']}/fork").json()
    say(client, fork["id"], "another way")
    assert texts(client, fork["id"]) == ["one", "A", "two", "A", "another way", "A"]
    assert conv(client, fork["id"])["forked_from_title"] == conv(client, cid)["title"]
    assert [m["id"] for m in conv(client, cid)["messages"]] == [m["id"] for m in before]


def test_a_conversation_can_go_on_from_a_version_that_was_replaced(client: Any) -> None:
    cid = new(client)
    for q in ("one", "two", "three"):
        say(client, cid, q)
    three = conv(client, cid)["messages"][4]
    one = conv(client, cid)["messages"][0]
    client.post(f"/api/messages/{one['id']}/edit", json={"content": "one, better", "stream": False})
    say(client, cid, "later")
    fork = client.post(f"/api/messages/{three['id']}/fork").json()
    assert texts(client, fork["id"]) == ["one", "A", "two", "A", "three"], "as it was when that message was written"


def test_a_continued_conversation_keeps_the_protection_of_what_it_is_based_on(client: Any) -> None:
    cid = new(client, classification="public")
    f = client.post("/api/files", files={"file": ("n.txt", b"secret glaze", "text/plain")},
                    data={"conversation_id": cid, "classification": "sensitive"}).json()
    say(client, cid, "read it", attachment_ids=[f["id"]])
    fork = client.post(f"/api/messages/{conv(client, cid)['messages'][1]['id']}/fork").json()
    assert say(client, fork["id"], "and?")["classification"] == "sensitive"


# --- finding, sorting --------------------------------------------------------------------------------------------------------------
def test_conversations_are_found_by_what_was_said(client: Any) -> None:
    a, b = new(client, title="Glaze"), new(client, title="Other")
    say(client, a, "Which cobalt share gives a deep blue at cone 6?")
    say(client, b, "What is 100% of nothing?")
    def found(q: str) -> list[str]:
        return [c["id"] for c in client.get("/api/conversations", params={"q": q}).json()]

    assert found("cobalt BLUE") == [a] and found("glaze cobalt") == [a] and found("cobalt nothing") == []
    assert found("100%") == [b] and found("_") == [], "signs of the search language are ordinary characters"
    [hit] = client.get("/api/conversations", params={"q": "cobalt"}).json()
    assert "cobalt share" in hit["found"]["text"]
    q = conv(client, a)["messages"][0]
    client.post(f"/api/messages/{q['id']}/edit", json={"content": "Which iron share?", "stream": False})
    assert found("cobalt") == [], "what was replaced is not part of the conversation"


def test_pinned_conversations_stand_first_and_pinning_is_no_use(client: Any) -> None:
    ids = [new(client, title=str(i)) for i in range(3)]
    before = conv(client, ids[0])["updated_at"]
    client.patch(f"/api/conversations/{ids[0]}", json={"pinned": True})
    assert client.get("/api/conversations").json()[0]["id"] == ids[0]
    assert conv(client, ids[0])["updated_at"] == before
    client.patch(f"/api/conversations/{ids[0]}", json={"pinned": False})
    assert client.get("/api/conversations").json()[-1]["id"] == ids[0]


def test_a_conversation_moves_to_a_project_and_loses_no_protection_on_the_way_out(client: Any) -> None:
    p = client.post("/api/projects", json={"name": "S", "classification": "sensitive"}).json()["id"]
    cid = new(client, classification="public")
    f = client.post("/api/files", files={"file": ("n.txt", b"x", "text/plain")}, data={"conversation_id": cid}).json()
    say(client, cid, "read", attachment_ids=[f["id"]])
    assert client.patch(f"/api/conversations/{cid}", json={"project_id": p}).json()["project_id"] == p
    assert say(client, cid, "again", attachment_ids=[f["id"]])["classification"] == "sensitive", "the file came along"
    out = client.patch(f"/api/conversations/{cid}", json={"project_id": None}).json()
    assert out["project_id"] is None and out["classification"] == "sensitive"
    code = new(client, project_id=p, mode="code")
    assert client.patch(f"/api/conversations/{code}", json={"project_id": None}).status_code == 400


def test_a_conversation_cannot_be_moved_to_the_project_of_someone_else(app_ctx: Any) -> None:
    client, ctx = app_ctx
    other = ctx.auth.create_user("bob", "correct-horse-battery-staple").id
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_bob', ?, 'x', 1, 1)", (other,))
    assert client.patch(f"/api/conversations/{new(client)}", json={"project_id": "p_bob"}).status_code == 404


def test_a_new_conversation_begins_with_the_provider_of_the_project_or_the_last_one(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.providers.upsert(ProviderConfig(id="paid", kind="openai_compatible", display_name="paid", locality="cloud", base_url="https://x.example.invalid/v1",
                                        approved_classifications=["public", "private"], config={"may_cost": True, "keyless": True}))
    ctx.providers.upsert(ProviderConfig(id="sim2", kind="simulated", display_name="sim2", locality="local", approved_classifications=["public", "private"]))

    def begins(**kw: Any) -> Any:
        return client.post("/api/conversations", json={"choose_provider": True, **kw}).json()["provider_id"]

    assert begins() in ("simulated", "sim2"), "a service that costs money is not chosen for anybody"
    new(client, provider_id="sim2")
    assert begins() == "sim2"
    p = client.post("/api/projects", json={**PROJECT, "settings": {"default_provider": "paid"}}).json()["id"]
    assert begins(project_id=p) == "paid", "the project names it"
    s = client.post("/api/projects", json={"name": "S", "classification": "sensitive", "settings": {"default_provider": "paid"}}).json()["id"]
    assert begins(project_id=s) not in ("paid", "sim2"), "it is not approved for this data"


# --- what an answer is based on ------------------------------------------------------------------------------------------------------
def files(ctx: Any, pid: str, **named: str) -> None:
    for name, text in named.items():
        ctx.workspace.write(pid, name.replace("__", "."), text)


async def _index(ctx: Any, pid: str) -> None:
    await ctx.retrieval.index_project(pid)


def test_an_answer_says_what_the_model_was_shown(app_ctx: Any) -> None:
    client, ctx = app_ctx
    p = client.post("/api/projects", json=PROJECT).json()["id"]
    files(ctx, p, manual__md="# Firing\n\nThe cobalt kiln fires at 1220 degrees.\n", kiln__py="def cobalt_kiln():\n    return 1220\n")
    asyncio.run(_index(ctx, p))
    client.post(f"/api/projects/{p}/memory", json={"kind": "convention", "text": "Temperatures are in Celsius."})
    cid = new(client, project_id=p)
    say(client, cid, "How hot is the cobalt kiln?")
    b = conv(client, cid)["messages"][1]["basis"]
    assert b == {"by": "simulation", "simulated": True, "own_knowledge": False, "shown": {"documents": 1, "source_code": 1, "memory": 1}}
    general = new(client)
    say(client, general, "hello")
    assert conv(client, general)["messages"][1]["basis"]["shown"] == {}
    client.patch(f"/api/conversations/{cid}", json={"settings": {"grounding": "strict"}})
    say(client, cid, "Which ZX-81 is used?")
    assert conv(client, cid)["messages"][-1]["basis"]["by"] == "application"
    text = client.get(f"/api/conversations/{cid}/export").text
    assert "Simulated: no real model was asked. It was given" in text and "Written by the application" in text


def test_the_project_memory_goes_along_unless_it_is_switched_off_or_not_confirmed(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p = client.post("/api/projects", json=PROJECT).json()["id"]
    client.post(f"/api/projects/{p}/memory", json={"kind": "convention", "text": "Temperatures are in Celsius."})
    ctx.agent.memory.add(p, "convention", "Everything is in Fahrenheit.", "suggested")
    got = heard(ctx, monkeypatch)
    cid = new(client, project_id=p)
    say(client, cid, "hello")
    assert "in Celsius" in got[-1][0]["content"] and "Fahrenheit" not in json.dumps(got), "what only a model has said is no fact"
    [used] = [e for e in client.get(f"/api/projects/{p}/memory").json()["items"] if e["provenance"] == "user"]
    assert used["used"] == 1
    client.patch(f"/api/conversations/{cid}", json={"settings": {"use_memory": False}})
    say(client, cid, "hello")
    assert "Celsius" not in got[-1][0]["content"]
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    say(client, new(client, project_id=other), "hello Celsius")
    assert "in Celsius" not in json.dumps(got[-1]), "the memory of one project does not reach another"


# --- preview, summary ------------------------------------------------------------------------------------------------------------
def test_a_preview_shows_every_word_and_sends_none(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    p = client.post("/api/projects", json=PROJECT).json()["id"]
    files(ctx, p, manual__md="# Firing\n\nThe cobalt kiln fires at 1220 degrees.\n")
    asyncio.run(_index(ctx, p))
    got = heard(ctx, monkeypatch)
    cid = new(client, project_id=p)
    r = client.post(f"/api/conversations/{cid}/preview", json={"content": "How hot is the cobalt kiln?"}).json()
    assert got == [] and conv(client, cid)["messages"] == []
    say(client, cid, "How hot is the cobalt kiln?")
    assert [m["content"] for m in r["messages"]] == [m["content"] for m in got[0]]
    parts = r["info"]["parts"]
    assert parts["sources"] > 0 and sum(parts.values()) <= r["info"]["window"]


def long_talk(client: Any, n: int = 5) -> str:
    cid = new(client)
    for i in range(n):
        say(client, cid, f"question {i} about glaze")
    return cid


def test_a_summary_stands_in_for_the_first_messages_and_says_who_wrote_it(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    cid = long_talk(client)
    r = client.post(f"/api/conversations/{cid}/summary").json()
    assert r["provider_id"] == "simulated" and r["simulated"] == 1 and len(r["message_ids"]) == 6 and r["left_out"] == 0
    client.put(f"/api/conversations/{cid}/summary", json={"text": "They spoke about glazes 0 to 2."})
    got = heard(ctx, monkeypatch)
    say(client, cid, "go on")
    sent = json.dumps(got[-1])
    assert "They spoke about glazes 0 to 2." in sent and "question 1 " not in sent and "question 4 " in sent
    assert "They spoke" not in got[-1][0]["content"], "a model wrote it: it does not get the authority of the system message"
    assert len(conv(client, cid)["messages"]) == 12, "the messages themselves stay"
    assert conv(client, cid)["messages"][-1]["basis"]["shown"] == {"summary": 1}
    client.delete(f"/api/conversations/{cid}/summary")
    say(client, cid, "go on")
    assert "question 1 " in json.dumps(got[-1])


def test_a_summary_of_messages_that_were_changed_is_not_used_any_more(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    cid = long_talk(client)
    client.post(f"/api/conversations/{cid}/summary")
    client.put(f"/api/conversations/{cid}/summary", json={"text": "OLD SUMMARY"})
    client.delete(f"/api/messages/{conv(client, cid)['messages'][2]['id']}")
    assert conv(client, cid)["summary"] is None
    got = heard(ctx, monkeypatch)
    say(client, cid, "go on")
    assert "OLD SUMMARY" not in json.dumps(got)


def test_a_summary_has_the_protection_of_what_it_summarizes(client: Any) -> None:
    cid = new(client, classification="public")
    f = client.post("/api/files", files={"file": ("n.txt", b"secret glaze", "text/plain")},
                    data={"conversation_id": cid, "classification": "sensitive"}).json()
    say(client, cid, "read it", attachment_ids=[f["id"]])
    for i in range(3):
        say(client, cid, f"q{i}")
    assert client.post(f"/api/conversations/{cid}/summary").status_code == 200
    assert say(client, cid, "go on")["classification"] == "sensitive"


def test_a_summary_that_nobody_may_write_is_refused_and_changes_nothing(app_ctx: Any) -> None:
    client, ctx = app_ctx
    cid = long_talk(client)
    ctx.providers.upsert(ProviderConfig(id="pub", kind="simulated", display_name="pub", locality="cloud", approved_classifications=["public"]))
    client.patch(f"/api/conversations/{cid}", json={"provider_id": "pub"})
    assert client.post(f"/api/conversations/{cid}/summary").status_code == 409
    assert conv(client, cid)["summary"] is None and len(conv(client, cid)["messages"]) == 10
    assert client.post(f"/api/conversations/{new(client)}/summary").status_code == 400, "nothing to summarize"
