"""RC9: nothing outside is contacted unless somebody decided so, and one switch ends all of it.

EVIDENCE LEVEL: simulated HTTP, and real sockets on this computer. ``tests/netguard`` refuses every other connection, and a test that tries one fails.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.config import ConfigError, load_settings, validate_settings
from airag.core import connections
from airag.core.context import build_context
from airag.gitops.service import GitError
from airag.providers.base import ProviderConfig, ProviderError
from airag.providers.registry import RoutingPolicy
from airag.sandbox.service import ExecutionError
from conftest import ROOT, login, make_settings
from integration.test_rc8_provider_protocols import _ask
from integration.test_rc9_costs import Server, ask

OUT = {"cloud": "https://inference.example.invalid/v1", "private_remote": "http://192.168.7.7:9931/v1", "local": "http://127.0.0.1:9/v1"}


def add(ctx: Any, locality: str = "cloud", pid: str = "", kind: str = "openai_compatible", **cfg: Any) -> Server:
    server, pid = Server(), pid or locality
    ctx.providers.upsert(ProviderConfig(id=pid, kind=kind, display_name=pid, locality=locality, base_url=OUT[locality] if kind != "gemini" else "",
                                        approved_classifications=["public"], config={"trust_env_proxy": False, "max_retries": 0, "models": ["m"], **cfg}))
    ctx.providers.get(pid)._transport = httpx.MockTransport(server)
    return server


def contacts(s: Server) -> int:
    return s.lists + len(s.asked)


# --- the two connections that nobody wanted (pull request 8) ----------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["openai_compatible", "gemini", "ollama"])
async def test_an_entry_without_a_key_is_never_asked_for_its_list(ctx: Any, kind: str) -> None:
    """Both of them were questions for a list of models that the application asked by itself, of an entry that somebody had only just saved."""
    s = add(ctx, kind=kind)
    await ctx.providers.check_all()
    await ctx.providers.check_health("cloud")  # also not when somebody asks for it
    with pytest.raises(ProviderError, match="names no key"):
        await ctx.providers.get("cloud").discover_models()
    with pytest.raises(ProviderError):
        await ask(ctx.providers.get("cloud"))
    assert contacts(s) == 0
    assert "names no key" in ctx.providers.eligibility(ctx.providers.get_config("cloud"), "public", RoutingPolicy())


async def test_a_provider_outside_is_not_asked_by_itself_although_it_could_be(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_KEY", "x" * 12)
    s = add(ctx, api_key_ref="env:SOME_KEY", may_cost=True)
    await ctx.providers.check_all()
    assert contacts(s) == 0
    await ctx.providers.check_health("cloud")  # an administrator pressed the button
    assert s.lists == 1


async def test_a_background_check_outside_needs_a_decision_and_your_own_models_do_not(ctx: Any) -> None:
    wanted, mine, box = add(ctx, keyless=True, background_checks=True), add(ctx, "local"), add(ctx, "private_remote")
    silent = add(ctx, "local", "silent", background_checks=False)
    await ctx.providers.check_all()
    assert (wanted.lists, mine.lists, box.lists, silent.lists) == (1, 1, 1, 0)


async def test_a_local_server_needs_no_key_and_no_decision(ctx: Any) -> None:
    for locality in ("local", "private_remote"):
        add(ctx, locality)
        assert await ask(ctx.providers.get(locality)) == "answer"


async def test_the_list_of_models_survives_a_restart_without_another_question(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    add(ctx, keyless=True, may_cost=True)
    await ctx.providers.check_health("cloud")
    ctx.db.close()
    again = build_context(make_settings(tmp_path))
    assert [m["id"] for m in again.providers.avail("cloud").models] == ["m"] and again.providers.avail("cloud").healthy is None
    again.db.close()


def test_checking_the_configuration_contacts_nobody(tmp_path: Path) -> None:
    """In a process of its own, where every attempt outside is written down."""
    providers = tmp_path / "providers.toml"
    providers.write_text('[[providers]]\nid = "g"\nkind = "gemini"\ndisplay_name = "G"\nlocality = "cloud"\n'
                         '[[providers]]\nid = "o"\nkind = "openai_compatible"\ndisplay_name = "O"\nlocality = "cloud"\nbase_url = "https://openrouter.ai/api/v1"\n')
    log = tmp_path / "attempts"
    env = {**os.environ, "PYTHONPATH": f"{ROOT / 'backend'}{os.pathsep}{os.environ['PYTHONPATH']}", "AIRAG_DATA_DIR": str(tmp_path / "data"),
           "AIRAG_PROVIDERS_FILE": str(providers), "AIRAG_TEST_NETGUARD_LOG": str(log)}
    for command in (["check-config"], ["migrate"], ["preflight"], ["status"], ["diagnostics"]):
        subprocess.run([sys.executable, "-m", "airag.cli", *command], env=env, cwd=tmp_path, capture_output=True, timeout=60)
    assert (tmp_path / "data").is_dir() and not log.exists()


# --- offline mode ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("mode", "reached"), [("normal", {"cloud", "private_remote", "local"}), ("own_network", {"private_remote", "local"}), ("this_computer", {"local"})])
async def test_what_each_mode_lets_through(ctx: Any, mode: str, reached: set[str]) -> None:
    servers = {k: add(ctx, k, **({"keyless": True, "may_cost": True} if k == "cloud" else {})) for k in OUT}
    ctx.connections.choose(mode)
    for k in servers:
        p = ctx.providers.get(k)
        for job in (p.discover_models(), ask(p), p.embed(["x"], "m")):
            if k in reached:
                await job
            else:
                with pytest.raises(ProviderError, match="offline mode is on"):
                    await job
    assert {k for k, s in servers.items() if contacts(s)} == reached
    assert {c.id for c in ctx.providers.list_configs() if ctx.providers.eligibility(c, "public", RoutingPolicy()) is None} == reached | {"simulated"}


@pytest.mark.parametrize("host", ["8.8.8.8", "box.example.org"])
async def test_a_public_address_is_not_the_own_network_whatever_its_entry_says(ctx: Any, monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    s = Server()
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.168.1.4", 0)), (2, 1, 6, "", ("93.184.216.34", 0))])
    ctx.providers.upsert(ProviderConfig(id="far", kind="openai_compatible", display_name="far", locality="private_remote", base_url=f"https://{host}/v1",
                                        config={"models": ["m"], "max_retries": 0}))
    ctx.providers.get("far")._transport = httpx.MockTransport(s)
    ctx.connections.choose("own_network")
    with pytest.raises(ProviderError, match="public address"):
        await ask(ctx.providers.get("far"))
    assert contacts(s) == 0


@pytest.mark.parametrize("url", ["https://openrouter.ai/api/v1", "https://generativelanguage.googleapis.com/v1beta", "https://API.OPENAI.com./v1"])
def test_a_known_service_is_no_computer_of_yours(ctx: Any, url: str) -> None:
    with pytest.raises(ValueError, match="service on the Internet"):
        ctx.providers.upsert(ProviderConfig(id="far", kind="openai_compatible", display_name="far", locality="private_remote", base_url=url))


def test_offline_mode_ends_and_begins_in_the_interface_and_local_models_go_on(app_ctx: Any) -> None:
    client, ctx = app_ctx
    out, mine = add(ctx, keyless=True, may_cost=True), add(ctx, "local", "srv")
    assert client.put("/api/connections", json={"mode": "own_network"}).json()["offline"] is True
    assert _ask(client)["content"] == "answer" and len(mine.asked) == 1
    conv = client.post("/api/conversations", json={"provider_id": "cloud", "model": "m", "classification": "public"}).json()
    r = client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False})
    assert "offline mode is on" in r.text and contacts(out) == 0
    assert client.post("/api/providers/cloud/diagnose", json={"generate": True}).status_code == 409
    state = next(p for p in client.get("/api/providers").json() if p["id"] == "cloud")["status"]
    assert state["state"] == "blocked" and "offline mode" in state["last_error"]
    client.put("/api/connections", json={"mode": "normal"})
    assert client.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False}).json()["content"] == "answer"
    assert ctx.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'connections_changed'") == 2


def test_the_configuration_can_only_be_made_stricter(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path, connections="own_network"))
    ctx.connections.choose("normal")
    assert ctx.connections.mode() == "own_network"
    ctx.connections.choose("this_computer")
    assert ctx.connections.mode() == "this_computer"
    ctx.db.execute("UPDATE settings SET value_json = '\"open_everything\"' WHERE key = 'connections'")
    assert ctx.connections.mode() == "this_computer", "a value that nobody understands opens nothing"
    ctx.db.close()
    with pytest.raises(ConfigError):
        s = load_settings(env={"AIRAG_DATA_DIR": str(tmp_path), "AIRAG_CONNECTIONS": "offline"})
        if errors := validate_settings(s):
            raise ConfigError("; ".join(errors))


def test_only_an_administrator_changes_the_mode(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.auth.create_user("carol", "correct-horse-battery-staple")
    login(client, "carol")
    assert client.get("/api/connections").status_code == 200
    assert client.put("/api/connections", json={"mode": "own_network"}).status_code == 403 and client.get("/api/costs").status_code == 403


def test_git_is_stopped_before_a_name_is_looked_up(ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: asked.append(a) or [])
    ctx.connections.choose("own_network")
    with pytest.raises(GitError, match="offline mode is on"):
        ctx.git.remote_pin("https://github.com/some/repo.git")
    assert asked == []


async def test_waiting_jobs_are_not_handed_to_a_notebook(ctx: Any) -> None:
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool", approved_classifications=["public"]))
    await ctx.broker.submit("pool", {"messages": []}, classification="public", model="", message_id=None, deadline_s=60)
    ctx.connections.choose("own_network")
    worker = type("W", (), {"id": "w", "name": "w", "pool_id": "pool", "models": ["*"]})()
    assert ctx.broker._try_claim(worker) is None
    assert ctx.db.scalar("SELECT status FROM inference_jobs") == "queued"
    with pytest.raises(ProviderError, match="offline mode is on"):
        await ask(ctx.providers.get("pool"))


def test_no_command_gets_network_access(ctx: Any) -> None:
    ctx.connections.choose("own_network")
    with pytest.raises(ExecutionError, match="offline mode is on"):
        ctx.executions._offline(True)
    ctx.executions._offline(False)


def test_the_command_line_shows_and_changes_it(tmp_path: Path) -> None:
    env = {**os.environ, "PYTHONPATH": f"{ROOT / 'backend'}{os.pathsep}{os.environ['PYTHONPATH']}", "AIRAG_DATA_DIR": str(tmp_path / "data")}
    run = lambda *a: subprocess.run([sys.executable, "-m", "airag.cli", *a], env=env, capture_output=True, text=True, timeout=60)  # noqa: E731
    assert run("migrate").returncode == 0
    assert run("connections").stdout.startswith("normal:")
    assert run("connections", "this_computer").stdout.startswith("this_computer:")
    assert json.loads(run("status").stdout)["connections"] == "this_computer"


def test_the_list_of_operations_is_what_the_modes_do() -> None:
    """The table in the interface and in the documentation comes from here."""
    text = (ROOT / "docs" / "rc9" / "COST_CONTROLS.md").read_text(encoding="utf-8")
    for o in connections.OPERATIONS:
        assert o["what"] in text, o


# --- the tests themselves -----------------------------------------------------------------------------------------------------------------
@pytest.mark.tries_outside
def test_the_guard_of_the_tests_stops_and_reports(tmp_path: Path) -> None:
    log = Path(os.environ["AIRAG_TEST_NETGUARD_LOG"])
    for attempt in (lambda: socket.getaddrinfo("openrouter.ai", 443), lambda: socket.create_connection(("1.1.1.1", 443), 1), lambda: httpx.get("https://openrouter.ai")):
        with pytest.raises((OSError, httpx.ConnectError)):
            attempt()
    assert len(log.read_text().splitlines()) == 3
    r = subprocess.run([sys.executable, "-c", "import socket; socket.create_connection(('8.8.8.8', 53), 1)"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and "tests/netguard" in r.stderr and len(log.read_text().splitlines()) == 4
    assert not any(os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "ALL_PROXY"))


async def test_the_guard_leaves_this_computer_alone() -> None:
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    _, w = await asyncio.open_connection("localhost", server.sockets[0].getsockname()[1])
    w.close()
    server.close()
