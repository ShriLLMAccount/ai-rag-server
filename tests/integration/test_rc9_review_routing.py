"""RC9: what the internal review of routing, provider compatibility and reviews by several models found, each as the test that would have found it.

EVIDENCE LEVEL: the application over HTTP with its test client. Providers are answered inside the process, in the form that their documentation describes.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from airag.core.chat import SendOptions
from airag.orchestration import findings as F
from airag.orchestration.runner import sides_of
from airag.providers import limits
from airag.providers.base import ErrorCode, ProviderConfig, ProviderError, may_repeat
from airag.providers.http_common import bounded_lines, parse_retry_after
from airag.providers.registry import RoutingPolicy
from fixtures.scripted_provider import install
from integration.test_rc8_provider_protocols import DONE, chunk
from integration.test_rc9_reviews import DIVISION, World, answer, definition, world  # noqa: F401


def sse(*objs: Any) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"".join(b"data: " + json.dumps(o).encode() + b"\n\n" for o in objs) + DONE)


class Server:
    def __init__(self, reply: Any, models: list[dict[str, Any]] | None = None) -> None:
        self.reply, self.models, self.asked = reply, models or [{"id": "m"}], []

    def __call__(self, r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"data": self.models})
        self.asked.append(json.loads(r.content))
        return self.reply(self) if callable(self.reply) else self.reply


def hello(_: Any = None) -> httpx.Response:
    return sse(chunk("hello", "stop"))


def silent(_: Any = None) -> httpx.Response:
    """What a model gives that used up its limit with thinking: no text, and a bill."""
    return sse({**chunk(""), "model": "tiny-1b"}, {**chunk("", "length"), "model": "tiny-1b"}, {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 3000, "total_tokens": 4000}})


def add(ctx: Any, pid: str, server: Server, where: str = "cloud", **cfg: Any) -> Server:
    url = {"cloud": f"https://{pid}.example.invalid/v1", "local": "http://127.0.0.1:9/v1"}[where]
    ctx.providers.upsert(ProviderConfig(id=pid, kind="openai_compatible", display_name=pid, locality=where, base_url=url, approved_classifications=["public"],
                                        config={"models": ["m"], "default_model": "m", "max_retries": 0, "trust_env_proxy": False, **({"keyless": True, "may_cost": True} if where == "cloud" else {}), **cfg}))
    ctx.providers.get(pid)._transport = httpx.MockTransport(server)
    return server


def talk(client: Any, text: str = "q", **kw: Any) -> dict[str, Any]:
    c = client.post("/api/conversations", json={"provider_id": "a", "model": "m", "classification": "public", "settings": {"fallbacks": ["b"]}, **kw}).json()
    r = client.post(f"/api/conversations/{c['id']}/messages", json={"content": text, "stream": False, "params": {"max_tokens": 500}})
    m = client.get(f"/api/conversations/{c['id']}").json()["messages"]
    return {"code": r.status_code, "reply": r.json(), "last": m[-1] if m else None, "count": len(m)}


# -- one provider after another ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["cloud", "local"])
def test_an_empty_answer_was_worked_on_so_nobody_else_is_asked_by_itself(app_ctx: Any, where: str) -> None:
    client, ctx = app_ctx
    a, b = add(ctx, "a", Server(silent), where), add(ctx, "b", Server(hello))
    m = talk(client)["last"]
    used = {r["provider_id"]: r["completion_tokens"] for r in ctx.db.query("SELECT provider_id, completion_tokens FROM provider_usage")}
    if where == "cloud":
        assert (len(a.asked), len(b.asked), m["status"]) == (1, 0, "error") and "empty answer" in m["error"] and "no other provider was asked by itself" in m["error"]
        assert m["routing"]["not_asked"] == ["b"] and used["a"] == 3000
    else:  # what this computer did costs nothing; then the named fallback is asked, and nothing of the first one is shown for it
        assert (len(a.asked), len(b.asked), m["status"], m["provider_id"]) == (1, 1, "complete", "b")
        assert "served_model" not in m["routing"] and not (m["usage"] or {}).get("completion_tokens")
        assert used["a"] == 3000 and used["b"] == 0


def test_a_question_that_fits_no_window_is_refused_and_a_larger_one_is_used(app_ctx: Any) -> None:
    client, ctx = app_ctx
    a = add(ctx, "a", Server(hello, [{"id": "m", "context_length": 2000}]))
    b = add(ctx, "b", Server(hello, [{"id": "m", "context_length": 3000}]))
    for pid in "ab":
        client.portal.call(ctx.providers.get(pid).discover_models)
    long = "word " * 6000
    got = talk(client, long)
    assert got["code"] == 413 and "Nothing was sent" in got["reply"]["detail"]["message"] and got["count"] == 0 and a.asked == b.asked == []
    b.models[0]["context_length"] = 100_000
    client.portal.call(ctx.providers.get("b").discover_models)
    m = talk(client, long)["last"]
    assert m["status"] == "complete" and m["provider_id"] == "b" and len(b.asked) == 1 and a.asked == [] and "tokens" in m["routing"]["passed_over"]["a"]


def test_a_fallback_with_a_smaller_window_is_not_asked_and_the_answer_room_is_what_is_left(app_ctx: Any) -> None:
    client, ctx = app_ctx
    a = add(ctx, "a", Server(httpx.Response(503, json={}), [{"id": "m", "context_length": 100_000}]))
    b = add(ctx, "b", Server(hello, [{"id": "m", "context_length": 2000}]))
    for pid in "ab":
        client.portal.call(ctx.providers.get(pid).discover_models)
    m = talk(client, "word " * 3000)["last"]
    assert (len(a.asked), len(b.asked), m["status"]) == (1, 0, "error") and "b was not asked" in m["error"]
    assert talk(client, "word " * 1200)["last"]["status"] == "complete"
    assert 300 <= b.asked[0]["max_tokens"] < 500, "prompt and answer together stay within the window"


def test_a_cloud_model_is_never_asked_without_its_name(app_ctx: Any) -> None:
    client, ctx = app_ctx
    add(ctx, "a", Server(httpx.Response(503, json={})))
    b = add(ctx, "b", Server(hello), models=[], default_model="")
    m = talk(client)["last"]
    assert m["status"] == "error" and b.asked == []
    places = client.get("/api/routing", params={"classification": "public", "provider_id": "a", "fallbacks": "b"}).json()["providers"]
    assert {p["provider_id"]: p["reason"] for p in places}["b"] == "no model is chosen for it"


def test_an_error_about_the_context_after_the_work_began_is_not_followed_by_a_second_request(app_ctx: Any) -> None:
    client, ctx = app_ctx
    a = add(ctx, "a", Server(lambda _: sse({"error": {"message": "maximum context length exceeded", "code": 400}})))
    assert talk(client, "word " * 1000, settings={})["last"]["status"] == "error" and len(a.asked) == 1


def test_a_free_choice_stays_free_when_the_fallback_is_changed_meanwhile(app_ctx: Any) -> None:
    client, ctx = app_ctx
    price = {"id": "m", "pricing": {"prompt": "0", "completion": "0", "request": "0"}}

    def dearer(_: Any) -> httpx.Response:
        b = ctx.providers.get_config("b")
        b.config = {**{k: v for k, v in b.config.items() if k != "free_only"}, "may_cost": True}
        ctx.providers.upsert(b)
        ctx.providers.get("b")._transport = httpx.MockTransport(second)
        return httpx.Response(503, json={})

    add(ctx, "a", Server(dearer, [price]), may_cost=False, free_only=True)
    second = add(ctx, "b", Server(hello, [price]), may_cost=False, free_only=True)
    m = talk(client)["last"]
    assert m["status"] == "error" and second.asked == [] and "may cost money" in m["error"]


# -- workers and notebooks ------------------------------------------------------------------------------------------------
def pool(client: Any, ctx: Any, act: Any, before: Any = None, **cfg: Any) -> tuple[list[str], Any]:
    """A conversation with a worker as the first provider and a server on this computer as the fallback."""
    ctx.providers.upsert(ProviderConfig(id="a", kind="worker_pool", display_name="a", locality="worker_pool", approved_classifications=["public"], config={"models": ["m"], "default_model": "m", **cfg}))
    c = client.post("/api/conversations", json={"provider_id": "a", "classification": "public", "settings": {"fallbacks": ["b"]}}).json()
    owner = ctx.db.scalar("SELECT owner_id FROM conversations WHERE id=?", (c["id"],))
    seen: list[str] = []

    async def worker() -> None:
        b = ctx.broker
        token = b.register(b.create_enrollment("a", max_uses=5)[0], name="w", models=[{"id": "m"}], capabilities={})[1]
        if before is not None:
            await before()
        while True:
            if job := await b.claim(b.authenticate(token), 0.2):
                seen.append(job["messages"][-1]["content"])
                await act(b, b.authenticate(token), job)

    async def go() -> dict[str, Any]:
        task = asyncio.create_task(worker())
        r = await ctx.chat.send(owner, c["id"], "the question", SendOptions())
        for _ in range(150):
            await asyncio.sleep(0.05)
            if ctx.db.scalar("SELECT status FROM messages WHERE id=?", (r["message_id"],)) != "streaming":
                break
        task.cancel()
        return dict(ctx.db.one("SELECT * FROM messages WHERE id=?", (r["message_id"],)))

    return seen, go


def test_a_worker_that_took_the_question_and_said_nothing_is_not_asked_again(app_ctx: Any) -> None:
    client, ctx = app_ctx
    b = add(ctx, "b", Server(hello), "local")

    async def nothing(*_: Any) -> None:
        return None

    seen, go = pool(client, ctx, nothing, job_deadline_s=1, queue_timeout_s=1, max_retries=1)
    m = client.portal.call(go)
    assert (len(seen), len(b.asked), m["status"]) == (1, 0, "error") and "no other provider was asked by itself" in m["error"]
    e = ProviderError(ErrorCode.TIMEOUT, "x", maybe_processed=True)
    assert may_repeat(e, "local") and may_repeat(e, "private_remote") and not may_repeat(e, "worker_pool") and not may_repeat(e, "cloud")


def test_a_question_that_waits_is_not_given_away_after_the_approval_was_withdrawn(app_ctx: Any) -> None:
    client, ctx = app_ctx

    async def withdraw() -> None:
        await asyncio.sleep(0.3)
        ctx.db.execute("UPDATE providers SET approved_classifications_json='[]' WHERE id='a'")

    async def reply(b: Any, w: Any, job: Any) -> None:
        b.complete(w, job["id"], job["lease_id"], 0, ["answer"], usage={}, finish_reason="stop")

    seen, go = pool(client, ctx, reply, withdraw)
    m = client.portal.call(go)
    assert seen == [] and m["status"] == "error" and "withdrawn the approval" in m["error"]


# -- what is said about providers -------------------------------------------------------------------------------------------
def test_limits_of_a_key_and_of_a_model_are_said_only_as_long_and_as_far_as_they_hold(ctx: Any) -> None:
    add(ctx, "a", Server(hello))
    noon = 1_800_000_000 // 86400 * 86400 + 43200
    k = {**limits.of_key({"data": {"limit": 5, "limit_remaining": 0.0, "limit_reset": "daily", "usage_daily": 5}}), "seen_at": noon}
    assert limits.key_still_true(k, noon + 3500) is k and limits.key_still_true(k, noon + 3700) is None and limits.key_still_true({**k, "seen_at": noon + 43190}, noon + 43210) is None
    for model, left in (("big", "5"), ("small", "900")):
        ctx.providers._heard("a", {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": left}, model)
    said = [(x["model"], x["remaining"]) for x in ctx.providers.known_limits(ctx.providers.get_config("a")) if x["source"] == "provider"]
    assert sorted(said) == [("big", 5), ("small", 900)]


def test_a_context_that_the_owner_has_set_counts_and_is_called_that(app_ctx: Any) -> None:
    client, ctx = app_ctx
    add(ctx, "a", Server(hello), "local", capabilities={"max_context": 16384})
    add(ctx, "b", Server(hello), "local", max_context=4096)
    add(ctx, "c", Server(hello), "local")
    ctx.providers.upsert(ProviderConfig(id="o", kind="ollama", display_name="o", locality="local", base_url="http://127.0.0.1:9", approved_classifications=["public"], config={"models": ["m"], "num_ctx": 12288}))
    r = client.get("/api/routing", params={"classification": "public"}).json()["providers"]
    assert {x["provider_id"]: (x["window"], x["window_source"]) for x in r if x["provider_id"] in "abco"} == {
        "a": (16384, "you"), "b": (4096, "you"), "c": (8192, "assumed"), "o": (12288, "you")}


async def test_a_mark_before_the_first_event_and_a_very_long_pause_are_understood() -> None:
    for cut in (1, 2, 3, 5, 99):
        body = b"\xef\xbb\xbfdata: a\n\ndata: b\n"
        r = httpx.Response(200, content=_pieces(body, cut))
        assert [x async for x in bounded_lines(r, "p")] == ["data: a", "", "data: b"]
    assert [x async for x in bounded_lines(httpx.Response(200, content=_pieces(b"a\n", 1)), "p")] == ["a"]
    assert parse_retry_after("99999999999") == parse_retry_after("9" * 400) == 86400.0 and parse_retry_after("7") == 7.0


async def _pieces(body: bytes, n: int) -> Any:
    for i in range(0, len(body), n):
        yield body[i:i + n]


# -- findings ----------------------------------------------------------------------------------------------------------------
LINE = "return db.execute(\"SELECT * FROM users WHERE name = '\" + name + \"'\")"
CODE = {"app.py": f"import sqlite3\n\ndef find(db, name):\n    {LINE}\n"}


def f(**k: Any) -> dict[str, Any]:
    return F.whole({"title": "t", "severity": "high", "file": "app.py", "line": 4, "quote": LINE, **k})


def report(letter: str, who: str, *found: dict[str, Any], cross: bool = False, verdicts: Any = (), **kw: Any) -> dict[str, Any]:
    return {"letter": letter, "cross": cross, "reviewer": who, "role": "code_reviewer", "provider_id": who, "model": who, "simulated": False, "verdicts": list(verdicts), "findings": list(found), **kw}


SQL = f(title="SQL injection in find", observed="The name becomes a part of the statement", remediation="Use a parameter")
LEAK = f(title="Cursor is never closed", observed="The cursor leaks", remediation="Close it in a finally block")


def test_two_defects_of_one_line_stay_two_and_the_same_one_in_other_words_is_one() -> None:
    m = F.Material(CODE)
    out = F.consolidate([report("A", "r1", SQL), report("B", "r2", LEAK)], m)
    assert len(out) == 2 and {x["models"] for x in out} == {1}
    words = f(title="User input reaches the database", observed="Whoever controls the name can change the statement", remediation="Pass a parameter instead")
    (one,) = F.consolidate([report("A", "r1", SQL), report("B", "r2", words)], m)
    assert one["models"] == 2 and one["observed"] == SQL["observed"] and one["members"][1]["says"]["observed"] == words["observed"]
    assert words["observed"] in "\n".join(F.markdown([{**one, "number": 1}]))


def test_a_finding_of_the_second_look_is_no_verdict_about_another_one() -> None:
    m = F.Material(CODE)
    out = F.consolidate([report("A", "r1", SQL), report("", "r2", LEAK, cross=True, verdicts=[{"id": "A1", "verdict": "disputed", "reason": "no"}])], m)
    assert [(x["title"], x["confirmed_by"], x["disputed_by"]) for x in out] == [(SQL["title"], 0, 1), (LEAK["title"], 0, 0)]
    (one,) = F.consolidate([report("A", "r1", SQL), report("", "r2", SQL, cross=True)], m)
    assert one["confirmed_by"] == 0 and [v["verdict"] for v in one["verdicts"]] == ["repeated"], "said again after it was shown, without a word on it"
    (one,) = F.consolidate([report("A", "r1", SQL), report("", "r2", SQL, cross=True, verdicts=[{"id": "A1", "verdict": "confirmed", "reason": "yes"}])], m)
    assert one["confirmed_by"] == 1 and len(one["verdicts"]) == 1


def test_an_invented_quotation_is_not_saved_by_a_real_line_in_another_field() -> None:
    m = F.Material(CODE)
    assert m.look_up(f(quote="logging.info(password)", evidence="def find(db, name):"))["state"] == "not_found"
    assert m.look_up(f(quote="", evidence="def find(db, name):"))["state"] == "found"


def test_deleted_lines_can_be_quoted_and_do_not_hide_what_follows() -> None:
    diff = ("--- a/q.sql\n+++ b/q.sql\n@@ -1,4 +1,4 @@\n select 1;\n--- the old comment\n+select secret_column from users;\n select 3;\n \n@@ -10,2 +10,3 @@\n begin;\n"
            "+delete from accounts;\n commit;\ndiff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,1 @@\n def delete(user):\n-    if not user.is_admin: raise Forbidden\n-    log(user)\n")
    new, old = sides_of(diff)
    assert new["q.sql"].split("\n")[1] == "select secret_column from users;" and new["q.sql"].split("\n")[10] == "delete from accounts;"
    assert old["q.sql"].split("\n")[1] == "-- the old comment" and list(new) == list(old) == ["q.sql", "x.py"]
    m = F.Material({**new, **{p + F.BEFORE: t for p, t in old.items()}})
    got = m.look_up(f(file="x.py", line=2, quote="-    if not user.is_admin: raise Forbidden"))
    assert got == {"state": "found", "file": "x.py", "line": 2, "before": True}
    assert m.look_up(f(file="q.sql", quote="delete from accounts;")) == {"state": "found", "file": "q.sql", "line": 11}


def test_two_sizes_of_a_model_are_two_models() -> None:
    def said(*rows: tuple[str, str]) -> list[str]:
        return F.independence([{"provider_id": p, "model": m, "simulated": False} for p, m in rows])["warnings"]

    assert said(("a", "llama3.1:8b"), ("b", "llama3.1:70b")) == [] and not any("under different" in w for w in said(("a", "llama3.1:8b"), ("a", "llama3.1:70b")))
    assert any("under different" in w for w in said(("a", "org/x:free"), ("b", "x")))


# -- reviews -------------------------------------------------------------------------------------------------------------------
def test_a_review_without_any_answer_is_not_completed(world: World) -> None:  # noqa: F811
    for pid in "ab":
        add(world.ctx, pid, Server(silent))
    run = world.review(definition("a", "b", cross=True, synth="a"))
    assert run["status"] == "paused" and {s["status"] for s in run["steps"] if s["stage"] == "independent"} == {"failed"}
    assert all("empty answer (its limit was used up" in s["error"] for s in run["steps"] if s["stage"] == "independent")


def test_a_review_names_the_model_that_really_answered(world: World) -> None:  # noqa: F811
    add(world.ctx, "a", Server(lambda _: sse({**chunk(answer(DIVISION), "stop"), "model": "tiny-1b"})), models=["big-1", "big-2"])
    run = world.review(definition({"provider_id": "a", "model": "big-1"}, {"provider_id": "a", "model": "big-2"}))
    assert run["joined"][0]["models"] == 1 and run["independence"]["models"] == 1
    assert "answered by tiny-1b" in world.client.get(f"/api/workflow-runs/{run['id']}/report").text


def test_a_review_that_was_cancelled_sends_nothing_after_a_restart(world: World) -> None:  # noqa: F811
    a, b = install(world.ctx, "a", [answer(DIVISION)]), install(world.ctx, "b", [answer(DIVISION)])
    rid = world.client.post("/api/workflow-runs", json=world.body(definition("a", "b"))).json()["id"]
    # What stands in the database if the application ends between the user's Cancel and the end of the running request.
    world.ctx.db.execute("UPDATE workflow_runs SET status='running' WHERE id=?", (rid,))
    world.ctx.db.execute("UPDATE workflow_steps SET status='running' WHERE run_id=? AND reviewer_key='r1'", (rid,))
    world.client.post(f"/api/workflow-runs/{rid}/cancel")
    world.ctx.orchestrator.recover_on_startup()
    run = world.go(rid)
    assert run["status"] == "cancelled" and a.requests == b.requests == [] and {s["status"] for s in run["steps"]} == {"cancelled"}


def test_deleted_lines_of_a_patch_are_found_in_its_review(world: World) -> None:  # noqa: F811
    world.write("adm.py", "def delete(user, db):\n    if not user.is_admin:\n        raise Forbidden(user)\n    db.drop(user)\n")
    diff = "--- a/adm.py\n+++ b/adm.py\n@@ -1,4 +1,2 @@\n def delete(user, db):\n-    if not user.is_admin:\n-        raise Forbidden(user)\n     db.drop(user)\n"
    patch = world.client.post(f"/api/projects/{world.project}/patches", json={"title": "x", "diff": diff, "diff_text": diff}).json()["id"]
    install(world.ctx, "a", [answer({**DIVISION, "title": "The check is removed", "file": "adm.py", "line": 2, "quote": "-    if not user.is_admin:\n-        raise Forbidden(user)"})])
    run = world.review(definition("a"), patch_id=patch, paths=[])
    assert run["joined"][0]["check"] == {"state": "found", "file": "adm.py", "line": 2, "before": True} and run["input"]["files"] == ["adm.py"]
    assert "in the version before the change" in world.client.get(f"/api/workflow-runs/{run['id']}/report").text


def test_the_routing_policy_still_names_every_reason(ctx: Any) -> None:
    """A control: a provider with a model, an approval and a rule for costs is eligible."""
    add(ctx, "a", Server(hello))
    assert ctx.providers.eligibility(ctx.providers.get_config("a"), "public", RoutingPolicy()) is None
