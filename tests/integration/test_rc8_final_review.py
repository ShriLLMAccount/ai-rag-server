"""RC8: what the last two internal reviews found (docs/rc8/WORK_LOG.md): one of the server, one against the version before.

EVIDENCE LEVEL: prepared servers on this computer, the real application. No model is involved. What concerns the interface is in
tests/e2e/provider_walk.cjs. Every test but those marked "stays" failed on commit 06f17d5.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from airag import cli
from airag.api.app import create_app
from airag.config import ConfigError
from airag.core import netpolicy
from airag.core.context import build_context
from airag.providers.base import ProviderConfig
from airag.providers.registry import ProviderRegistry
from airag.retrieval.embeddings import HashEmbedder
from conftest import make_settings
from integration.test_rc8_embeddings import LiveServer, World, world  # noqa: F401
from integration.test_rc8_provider_protocols import DONE, _ask, _chat, chunk, make, prices, run, stream, text
from integration.test_rc8_review_retrieval import far

FREE = {"prompt": "0", "completion": "0"}
COST = {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.42}}


def posts(seen: list[httpx.Request]) -> int:
    return sum(r.method == "POST" for r in seen)


# --- a key that may answer but not list -------------------------------------------------------------------------------------------
def no_list(r: httpx.Request) -> httpx.Response:
    if r.method == "GET":
        return httpx.Response(403, json={"error": {"message": "Missing scopes: api.model.read"}})
    return stream(chunk("hello", "stop"), DONE)(r)


def test_a_key_that_may_not_list_models_can_still_be_used(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMITED_KEY", "abcdefghijk123")
    client, _ = _chat(app_ctx, no_list, "cloud", api_key_ref="env:LIMITED_KEY")

    def state() -> dict[str, Any]:
        return next(p for p in client.get("/api/providers").json() if p["id"] == "srv")["status"]

    client.post("/api/providers/srv/health")
    s = state()
    assert s["state"] == "auth_failed" and "may answer but not list" in s["last_error"]  # it is said, but it is not in the way
    assert _ask(client)["status"] == "complete"
    client.post("/api/providers/srv/health")
    assert state()["state"] == "verified"  # known by now, and no news at the next check
    assert _ask(client)["status"] == "complete"


def test_a_key_that_is_refused_for_answers_too_is_shown_as_refused(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMITED_KEY", "abcdefghijk123")
    revoked: list[int] = []
    client, _ = _chat(app_ctx, lambda r: httpx.Response(401, json={"error": {"message": "no"}}) if revoked else no_list(r), "cloud", api_key_ref="env:LIMITED_KEY")
    client.post("/api/providers/srv/health")
    assert _ask(client)["status"] == "complete"
    revoked.append(1)
    assert _ask(client)["status"] == "error"
    client.post("/api/providers/srv/health")
    assert next(p for p in client.get("/api/providers").json() if p["id"] == "srv")["status"]["state"] == "auth_failed"


def test_without_a_key_nothing_is_tried(app_ctx: Any) -> None:
    """Stays."""
    client, seen = _chat(app_ctx, no_list, "cloud", api_key_ref="env:NO_SUCH_KEY_HERE")
    client.post("/api/providers/srv/health")
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False})
    assert r.status_code == 409 and "Nothing was sent" in r.text and seen == []


# --- the stop after a cost ----------------------------------------------------------------------------------------------------------
def test_a_cost_that_another_process_noticed_stops_the_server_too(app_ctx: Any) -> None:
    listed = prices(m=FREE)
    client, seen = _chat(app_ctx, listed, "cloud", free_only=True)
    assert _ask(client)["status"] == "complete"
    ProviderRegistry(app_ctx[1].db).get("srv")._charge({"cost": 0.42}, "m")  # type: ignore[union-attr]
    n = posts(seen)
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "public"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False})
    assert r.status_code == 409 and "0.42" in r.text and posts(seen) == n


def test_a_cost_counts_although_the_entry_was_saved_while_the_answer_came(app_ctx: Any) -> None:
    ctx, listed = app_ctx[1], prices(m=FREE)

    def server(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return listed(r)
        cfg = ctx.providers.get_config("srv")
        cfg.config["models"] = [{"id": "m"}, {"id": "n"}]
        ctx.providers.upsert(cfg)
        ctx.providers.get("srv")
        return stream(chunk("hi"), {**chunk("", "stop"), **COST}, DONE)(r)

    client, _ = _chat(app_ctx, server, "cloud", free_only=True)
    _ask(client)
    assert "0.42" in ctx.providers.get("srv").charged and "0.42" in ctx.providers.stopped(ctx.providers.get_config("srv"))
    ctx.providers.forgive("srv")  # stays: the owner has looked, and saved the entry again
    assert ctx.providers.get("srv").charged == ""


def test_a_failed_answer_can_have_cost_something(app_ctx: Any) -> None:
    listed = prices(m=FREE)
    bad = {**chunk("", "error"), "error": {"code": 502, "message": "upstream broke"}, **COST}
    client, _ = _chat(app_ctx, lambda r: listed(r) if r.method == "GET" else stream(chunk("hi"), bad, DONE)(r), "cloud", free_only=True)
    assert _ask(client)["status"] == "interrupted"
    assert "0.42" in app_ctx[1].providers.get("srv").charged


def paid_server() -> FastAPI:
    app = FastAPI()
    app.state.posts = 0

    @app.get("/v1/models")
    def models() -> Any:
        return {"data": [{"id": "m", "pricing": FREE}]}

    @app.post("/v1/chat/completions")
    async def chat() -> Any:
        app.state.posts += 1
        lines = [json.dumps(chunk("one two three")), json.dumps({**chunk("", "stop"), **COST}), "[DONE]"]
        return StreamingResponse(iter(f"data: {x}\n\n" for x in lines), media_type="text/event-stream")

    return app


@pytest.mark.parametrize("stopped", [True, False])
def test_the_trial_respects_the_stop_and_reports_a_cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, stopped: bool) -> None:
    settings = make_settings(tmp_path)
    ctx = build_context(settings)
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: settings)
    app = paid_server()
    with LiveServer(app) as srv:
        ctx.providers.upsert(ProviderConfig(id="s", kind="openai_compatible", display_name="s", locality="local", base_url=f"{srv.url}/v1",
                                            approved_classifications=["public"], config={"trust_env_proxy": False, "default_model": "m", "free_only": True}))
        cfg = ctx.providers.get_config("s")
        assert cfg is not None
        if stopped:
            ctx.providers.checks.note_charge(cfg, "the provider reported a cost of 0.42")
        code = cli.main(["try", "s"])
    err = capsys.readouterr().err
    assert "0.42" in err and code == (2 if stopped else 1)
    assert app.state.posts == (0 if stopped else 1) and "0.42" in ctx.providers.stopped(cfg)
    ctx.db.close()


# --- calls in pieces --------------------------------------------------------------------------------------------------------------------
TOOLS = [{"type": "function", "function": {"name": "read"}}]


@pytest.mark.parametrize("numbered", [True, False])
async def test_a_new_id_on_every_piece_does_not_tear_a_call_apart(numbered: bool) -> None:
    def piece(n: int, **f: Any) -> dict[str, Any]:
        return {**({"index": 0} if numbered else {}), "id": f"call-{n}", "type": "function", "function": f}

    if numbered:
        pieces = [piece(1, name="read"), piece(2, arguments='{"path": '), piece(3, arguments='"a.py"}')]
        want = [{"tool": "read", "arguments": {"path": "a.py"}}]
    else:  # stays: whole calls, not numbered
        pieces = [piece(1, name="read", arguments='{"path": "a.py"}'), piece(2, name="read", arguments='{"path": "b.py"}')]
        want = [{"tool": "read", "arguments": {"path": p}} for p in ("a.py", "b.py")]
    out = text(await run(make("openai_compatible", stream(*(chunk(None, None, tool_calls=[p]) for p in pieces), chunk("", "tool_calls"), DONE)), tools=TOOLS))
    assert [json.loads(line) for line in out.splitlines() if line.strip().startswith("{")] == want, out


# --- files and entries of earlier versions ------------------------------------------------------------------------------------------------
def start_with(tmp_path: Path, extra: str) -> Any:
    f = tmp_path / "providers.toml"
    f.write_text(f'''
[[providers]]
id = "a"
kind = "openai_compatible"
locality = "cloud"
base_url = "https://a.example.invalid/v1"
[providers.config]
{extra}
[[providers]]
id = "b"
kind = "simulated"
locality = "local"
''')
    return build_context(make_settings(tmp_path, providers_file=str(f)))


@pytest.mark.parametrize("extra", ["max_retries = 8", "max_concurrency = 100", "embedding_dimensions = 0", "max_context = 0", "daily_request_limit = 0",
                                   'models = [{id = "m", context_length = 0}]'])
def test_values_that_the_version_before_accepted_still_work(tmp_path: Path, extra: str) -> None:
    ctx = start_with(tmp_path, extra)
    p = ctx.providers.get("a")
    assert p is not None and p.cfg.enabled and ctx.providers.unusable == {} and p.cfg.max_retries <= 5
    ctx.db.close()


@pytest.mark.parametrize("extra", ['max_concurrency = "many"', 'api_key_ref = "' + "sk-" + 'live-0123456789abcdefghijkl"', 'models = "m"', "timeout_s = -1"])
def test_a_wrong_value_switches_off_one_provider_and_not_the_server(tmp_path: Path, extra: str) -> None:
    ctx = start_with(tmp_path, extra)
    a, b = ctx.providers.get_config("a"), ctx.providers.get_config("b")
    assert a is not None and not a.enabled and a.config == {} and b is not None and b.enabled
    assert "providers.toml" in ctx.providers.unusable["a"] and "sk-live" not in ctx.providers.unusable["a"] + json.dumps(a.config)
    ctx.db.close()
    ctx = start_with(tmp_path, "timeout_s = 10")  # corrected
    assert ctx.providers.get("a").cfg.enabled and ctx.providers.unusable == {}
    ctx.db.close()
    ctx = start_with(tmp_path, extra)             # what was stored stays, but off
    a = ctx.providers.get_config("a")
    assert not a.enabled and a.config == {"timeout_s": 10} and "a" in ctx.providers.unusable
    ctx.db.close()


@pytest.mark.parametrize("content", ["[[providers]]\nid = ", '[[providers]]\nkind = "simulated"\n', "providers = 3\n"])
def test_a_file_that_cannot_be_read_ends_with_a_sentence(tmp_path: Path, content: str) -> None:
    f = tmp_path / "providers.toml"
    f.write_text(content)
    with pytest.raises(ConfigError, match=r"providers\.toml"):
        build_context(make_settings(tmp_path, providers_file=str(f)))


def test_the_reason_why_the_file_switched_a_provider_off_stays(app_ctx: Any, tmp_path: Path) -> None:
    client, _ = _chat(app_ctx, no_list, "cloud")
    f = tmp_path / "providers.toml"
    f.write_text('[[providers]]\nid = "orf"\nkind = "openai_compatible"\nlocality = "cloud"\nbase_url = "https://a.example.invalid/v1"\nfree_only = true\n')
    app_ctx[1].providers.load_file(str(f))
    for _ in range(2):
        s = next(p for p in client.get("/api/providers").json() if p["id"] == "orf")["status"]
        assert s["state"] == "unusable" and "free_only" in s["last_error"]
        client.post("/api/providers/orf/health")


def test_a_daily_limit_of_zero_is_no_limit(app_ctx: Any) -> None:
    client, _ = _chat(app_ctx, stream(chunk("hi", "stop"), DONE), "cloud")
    ctx = app_ctx[1]
    ctx.db.execute("UPDATE providers SET config_json = json_set(config_json, '$.daily_request_limit', 0) WHERE id = 'srv'")  # as the version before stored it
    transport = ctx.providers._providers["srv"]._transport
    ctx.providers.get("srv")._transport = transport
    assert _ask(client)["status"] == "complete"


# --- withdrawn while a question is on its way ------------------------------------------------------------------------------------------------
def withdraw(ctx: Any, provider: str, **change: Any) -> None:
    cfg = ctx.providers.get_config(provider)
    for k, v in change.items():
        setattr(cfg, k, v)
    ctx.providers.upsert(cfg)


@pytest.mark.parametrize("change", [{"enabled": False}, {"approved_classifications": ["public"]}])
def test_a_fallback_that_lost_its_approval_meanwhile_gets_nothing(app_ctx: Any, change: dict[str, Any]) -> None:
    ctx, sent = app_ctx[1], []

    def first(r: httpx.Request) -> httpx.Response:
        withdraw(ctx, "cloud", **change)
        return httpx.Response(500, json={"error": {"message": "broken"}})

    client, _ = _chat(app_ctx, first, "local", max_retries=0)
    ctx.providers.upsert(ProviderConfig(id="cloud", kind="openai_compatible", display_name="cloud", locality="cloud", base_url="https://c.example.invalid/v1",
                                        approved_classifications=["public", "private"], config={"models": ["x"], "trust_env_proxy": False, "keyless": True, "may_cost": True}))
    ctx.providers.get("cloud")._transport = httpx.MockTransport(lambda r: sent.append(r) or stream(chunk("cloud", "stop"), DONE)(r))
    conv = client.post("/api/conversations", json={"provider_id": "srv", "model": "m", "classification": "private", "settings": {"fallbacks": ["cloud"]}}).json()
    m = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "a private question", "stream": False}).json()
    assert sent == [] and m["status"] == "error" and "Nothing was sent" in m["error"]
    assert ctx.providers.avail("cloud").last_error == ""  # that is no fault of the provider


def test_a_repeated_request_asks_again_whether_it_may(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("airag.providers.base.DEFAULT_RETRY_PAUSE_S", 0.01)
    ctx = app_ctx[1]

    def server(r: httpx.Request) -> httpx.Response:
        withdraw(ctx, "srv", approved_classifications=[])
        return httpx.Response(429, json={"error": {"message": "slow down"}})

    client, seen = _chat(app_ctx, server, "cloud")
    m = _ask(client)
    assert m["status"] == "error" and "no longer approved" in m["error"] and posts(seen) == 1


async def test_reviews_and_the_agent_ask_again_too(app_ctx: Any) -> None:
    from airag.providers.base import ChatRequest, ProviderError
    from airag.providers.registry import RoutingPolicy

    ctx = app_ctx[1]
    _, seen = _chat(app_ctx, stream(chunk("hi", "stop"), DONE), "cloud")
    cand = ctx.providers.route("private", RoutingPolicy(provider_id="srv"))[0]
    withdraw(ctx, "srv", approved_classifications=["public"])
    with pytest.raises(ProviderError, match="no longer approved for private"):
        await ctx.providers.complete(cand, ChatRequest(messages=[{"role": "user", "content": "x"}], model="m", classification="private"))
    assert posts(seen) == 0


def test_a_question_does_not_go_to_a_model_that_was_replaced_meanwhile(world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    pid = world.project()
    world.index(pid)
    world.provider("far", "private_remote")
    assert world.choose("far").status_code == 200
    service, n = world.ctx.retrieval, len(world.sent)
    real = service._comparable

    def slow(*a: Any) -> bool:  # the administrator goes back to the built-in one while a thread looks for vectors
        service.embedder = HashEmbedder(256)
        service.settle_consent()
        real(*a)
        return True

    monkeypatch.setattr(service, "_comparable", slow)
    info = world.search(pid, "a secret question")["info"]
    assert len(world.sent) == n and "changed" in info["vector_skipped"]


# --- consent -----------------------------------------------------------------------------------------------------------------------------
def consent(w: World, pid: str) -> str:
    return str(w.ctx.db.scalar("SELECT embedding_consent FROM index_state WHERE project_id = ?", (pid,)))


def test_a_command_without_the_settings_of_the_server_does_not_end_agreements(world: World, tmp_path: Path) -> None:  # noqa: F811
    pid = far(world)
    before = consent(world, pid)
    world.ctx.db.execute("DELETE FROM settings WHERE key = 'embedding'")  # as if it were chosen in the environment of the service
    build_context(make_settings(tmp_path)).db.close()
    assert before and consent(world, pid) == before
    with TestClient(create_app(build_context(make_settings(tmp_path)), background=False)):  # stays: a start of the server without it does
        pass
    assert consent(world, pid) == ""


def test_an_agreement_of_the_version_before_holds_with_a_chosen_number_of_dimensions(world: World) -> None:  # noqa: F811
    world.provider("far", "private_remote", embedding_dimensions=256)
    world.choose("far")
    pid = world.project()
    world.index(pid)
    e = world.ctx.retrieval.embedder
    assert e.key != e.key_before
    world.ctx.db.execute("UPDATE index_state SET embedding_consent = 'earlier', embedding_model_key = ? WHERE project_id = ?", (e.key_before, pid))
    world.ctx.retrieval.settle_consent()
    assert consent(world, pid).startswith(e.key)


# --- which address is this computer ---------------------------------------------------------------------------------------------------------
def test_an_address_that_can_be_bound_is_not_this_computer_for_that_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """With ``ip_nonlocal_bind``, as for a shared address of two servers, every address can be bound."""
    monkeypatch.setattr(socket.socket, "bind", lambda self, address: None)
    read = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: "1\n" if self.name == "ip_nonlocal_bind" else read(self, *a, **k))
    assert netpolicy.is_this_computer("203.0.113.7") is False and netpolicy.is_this_computer("127.0.0.1") is True


@pytest.mark.parametrize(("numbers", "uevent", "pair"), [
    (("2", "7"), "INTERFACE=eth0\nIFINDEX=2\n", True),                       # a bridge of Docker or Podman
    (("2", "2"), "INTERFACE=eth0\nIFINDEX=2\n", False),                      # the card of the computer: network_mode: host
    (("2", "7"), "DEVTYPE=macvlan\nINTERFACE=eth0\nIFINDEX=2\n", False),     # its own address in the network of the house
])
def test_the_gateway_is_this_computer_only_behind_a_bridge_of_it(tmp_path: Path, numbers: tuple[str, str], uevent: str, pair: bool) -> None:
    for name, value in zip(("ifindex", "iflink", "uevent"), (*numbers, uevent), strict=True):
        (tmp_path / name).write_text(value)
    assert netpolicy._is_pair(tmp_path) is pair


def test_podman_has_its_own_name_for_the_computer() -> None:
    assert netpolicy.is_this_computer("host.containers.internal")


# --- compared with the version before ---------------------------------------------------------------------------------------------------------
def test_a_question_that_nobody_may_answer_is_not_sent_to_the_embedding_model(world: World) -> None:  # noqa: F811
    pid = far(world)
    world.ctx.providers.upsert(ProviderConfig(id="talk", kind="openai_compatible", display_name="Talk", locality="cloud", approved_classifications=["public"],
                                              base_url="https://a.example.invalid/v1", config={"default_model": "m"}))
    n = len(world.sent)
    conv = world.c.post("/api/conversations", json={"provider_id": "talk", "model": "m", "project_id": pid, "classification": "private"}).json()
    r = world.c.post(f"/api/conversations/{conv['id']}/messages", json={"content": "a secret about turbines", "stream": False})
    assert r.status_code == 409 and "not approved for private" in r.text and len(world.sent) == n
    [kept] = world.c.get(f"/api/conversations/{conv['id']}").json()["messages"]  # stays: what was typed is not lost
    assert kept["content"] == "a secret about turbines"


def test_if_the_passages_found_are_the_reason_it_is_said_where_the_question_went(world: World) -> None:  # noqa: F811
    pid = far(world)
    world.ctx.db.execute("UPDATE documents SET classification = 'sensitive' WHERE project_id = ?", (pid,))
    world.ctx.providers.upsert(ProviderConfig(id="talk", kind="openai_compatible", display_name="Talk", locality="private_remote",
                                              approved_classifications=["public", "private"], base_url=world.url + "/v1", config={"default_model": "m"}))
    conv = world.c.post("/api/conversations", json={"provider_id": "talk", "model": "m", "project_id": pid, "classification": "private"}).json()
    r = world.c.post(f"/api/conversations/{conv['id']}/messages", json={"content": "turbines and rotors", "stream": False})
    assert r.status_code == 409 and "sensitive" in r.text and "has gone to the embedding model of Far" in r.text
    assert len(world.c.get(f"/api/conversations/{conv['id']}").json()["messages"]) == 1


def old_entry(ctx: Any, pid: str, **config: Any) -> None:
    """As a version before stored it, which did not look at the values."""
    ctx.db.execute("INSERT INTO providers(id, kind, display_name, locality, base_url, approved_classifications_json, config_json, enabled, priority,"
                   " managed_by, created_at, updated_at) VALUES (?, 'openai_compatible', ?, 'local', 'http://127.0.0.1:9/v1', '[\"public\"]', ?, 1, 100, 'ui', 0, 0)",
                   (pid, pid, json.dumps(config)))


@pytest.mark.parametrize("config", [{"export_ttl_hours": 0.5}, {"max_retries": 6}, {"max_concurrency": 100}, {"max_concurrency": "2"},
                                    {"daily_request_limit": "20"}, {"models": [{"id": "m", "context_length": "8192"}]}, {"num_ctx": None}])
def test_what_the_version_before_stored_still_works(app_ctx: Any, config: dict[str, Any]) -> None:
    old_entry(app_ctx[1], "old", **config)
    p = app_ctx[1].providers.get("old")
    assert p is not None and app_ctx[1].providers.unusable == {}
    assert p.cfg.max_concurrency in (2, 100) and p.cfg.config.get("daily_request_limit") in (None, 20)
    assert p.cfg.model_settings("m").get("context_length") in (None, 8192)


def test_the_checks_before_a_start_say_what_will_be_different(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    ctx = start_with(tmp_path, "timeout_s = 10")
    settings = ctx.settings
    old_entry(ctx, "attic", max_concurrency="many")
    old_entry(ctx, "garage")
    ctx.db.execute("UPDATE providers SET base_url = 'http://192.0.2.7:9/v1', approved_classifications_json = '[\"private\", \"local_only\"]' WHERE id = 'garage'")
    assert "192.0.2.7 is not this computer" in ctx.providers.moved("garage") and "local_only" in ctx.providers.moved("garage") and ctx.providers.moved("a") == ""
    ctx.db.close()
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: settings)
    cli.main(["preflight"])
    out = capsys.readouterr().out
    assert "warn  providers: attic: its settings cannot be used: max_concurrency" in out and "warn  providers: garage: 192.0.2.7 is not this computer" in out
    (tmp_path / "providers.toml").write_text((tmp_path / "providers.toml").read_text().replace("timeout_s = 10", "timeout_s = -1"))
    assert cli.main(["check-config"]) == 0
    assert "WARNING: provider a: timeout_s must be in (0, 3600] (in providers.toml)" in capsys.readouterr().out
    (tmp_path / "providers.toml").write_text("[[providers]")
    assert cli.main(["check-config"]) == 2 and "providers.toml cannot be read" in capsys.readouterr().err


@pytest.mark.parametrize(("status", "reachable"), [(503, "yes"), (429, "yes"), (None, "no")])
def test_a_server_that_answers_with_an_error_can_be_reached(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, status: int | None, reachable: str) -> None:
    monkeypatch.setattr("airag.providers.base.DEFAULT_RETRY_PAUSE_S", 0.0)

    def server(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "m"}]})
        if status is None:
            raise httpx.ConnectError("refused")
        return httpx.Response(status, json={"error": {"message": "not now"}})

    client, _ = _chat(app_ctx, server, "local", max_retries=0)
    client.post("/api/providers/srv/health")
    for _ in range(3):
        assert _ask(client)["status"] == "error"
    s = next(p for p in client.get("/api/providers").json() if p["id"] == "srv")
    assert s["availability"]["circuit_open"] and s["status"]["levels"]["reachable"]["state"] == reachable


def test_a_cancelled_job_does_not_promise_a_check(app_ctx: Any) -> None:
    client, _ = _chat(app_ctx, no_list, "cloud")
    app_ctx[1].providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="Notebook", locality="worker_pool",
                                               approved_classifications=["public"], config={"models": ["m"]}))
    conv = client.post("/api/conversations", json={"provider_id": "nb", "model": "m", "classification": "public"}).json()
    client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False}).raise_for_status()
    [_, m] = client.get(f"/api/conversations/{conv['id']}").json()["messages"]
    assert m["grounding"]["outcome"] == "pending"
    client.post(f"/api/batch/jobs/{m['grounding']['job_id']}/cancel", json={}).raise_for_status()
    [_, after] = client.get(f"/api/conversations/{conv['id']}").json()["messages"]
    assert after["status"] == "cancelled" and after["grounding"]["outcome"] == "not_checked"
