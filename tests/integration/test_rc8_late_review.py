"""RC8: what a third internal review found in the corrections of the two before (docs/rc8/WORK_LOG.md).

EVIDENCE LEVEL: prepared servers on this computer, the real application. No model is involved. What concerns the interface is in
tests/e2e/provider_walk.cjs. Every test but those marked "stays" failed on commit e340919.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag import cli
from airag.core.context import build_context
from airag.providers.base import ProviderConfig
from airag.providers.openai_compatible import _ToolCalls
from conftest import make_settings
from integration.test_rc3_embedding_consistency import write_docs
from integration.test_rc8_embeddings import World, world  # noqa: F401
from integration.test_rc8_provider_protocols import DONE, _ask, _chat, chunk, prices, stream
from integration.test_rc8_review_retrieval import far

FREE = {"prompt": "0", "completion": "0"}


def change(ctx: Any, provider: str, **values: Any) -> None:
    cfg = ctx.providers.get_config(provider)
    for k, v in values.items():
        setattr(cfg, k, v)
    ctx.providers.upsert(cfg)


# --- which address is this computer -------------------------------------------------------------------------------------------------
NETWORK = shutil.which("unshare") is not None and subprocess.run(["unshare", "-rn", "true"], capture_output=True, check=False).returncode == 0
TWO_ADDRESSES = textwrap.dedent("""
    import fcntl, os, socket, struct, sys
    def attr(t, data): return struct.pack("HH", 4 + len(data), t) + data + bytes(-len(data) % 4)
    nl = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 0); nl.bind((0, 0))
    def ask(kind, body):
        nl.send(struct.pack("IHHII", 16 + len(body), kind, 0x605, 1, 0) + body)
        if err := struct.unpack("i", nl.recv(65536)[16:20])[0]: sys.exit(77)
    ask(16, struct.pack("BBHiII", 0, 0, 0, 0, 0, 0) + attr(3, b"two0\\0") + attr(18, attr(1, b"veth")))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for card in ("lo", "two0"): fcntl.ioctl(s, 0x8914, struct.pack("16sh", card.encode(), 0x41))
    for ip in ("10.9.0.5", "10.9.0.6"):
        ask(20, struct.pack("BBBBi", 2, 24, 0, 0, socket.if_nametoindex("two0")) + attr(1, socket.inet_aton(ip)) + attr(2, socket.inet_aton(ip)))
    from airag.core.netpolicy import is_this_computer
    print(*(is_this_computer(f"10.9.0.{n}") for n in (5, 6, 7, 255, 0)))
    try: open("/proc/sys/net/ipv4/ip_nonlocal_bind", "w").write("1")
    except OSError: sys.exit(0)
    print(*(is_this_computer(f"10.9.0.{n}") for n in (5, 7, 255, 0)))  # now every address can be listened at
""")


@pytest.mark.skipif(not NETWORK, reason="needs unshare with a network of its own")
def test_a_second_address_of_the_same_card_is_this_computer_too() -> None:
    env = {**os.environ, "PYTHONPATH": f"{Path(cli.__file__).parents[1]}{os.pathsep}{os.environ['PYTHONPATH']}"}
    r = subprocess.run(["unshare", "-rn", sys.executable, "-c", TWO_ADDRESSES], env=env, capture_output=True, text=True, check=False)
    if r.returncode == 77:
        pytest.skip("no card can be added here")
    lines = r.stdout.splitlines()
    assert lines[0] == "True True False False False" and lines[1:] in ([], ["True False False False"]), r.stdout + r.stderr


# --- what is said about a question ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("how", ["limit", "key", "pause"])
def test_a_question_that_was_not_sent_is_not_said_to_have_gone(world: World, how: str) -> None:  # noqa: F811
    pid = far(world)
    ctx = world.ctx
    ctx.db.execute("UPDATE documents SET classification = 'sensitive' WHERE project_id = ?", (pid,))
    ctx.providers.upsert(ProviderConfig(id="talk", kind="openai_compatible", display_name="Talk", locality="private_remote", base_url=world.url + "/v1",
                                        approved_classifications=["public", "private"], config={"default_model": "m"}))
    config = ctx.providers.get_config("far").config
    if how == "pause":
        ctx.providers.avail("far").embeddings_open_until = time.time() + 100
    elif how == "limit":
        change(ctx, "far", config={**config, "daily_request_limit": 1})
    else:
        change(ctx, "far", config={**config, "api_key_ref": "env:NOT_SET_ANYWHERE"})
    n = len(world.sent)
    conv = world.c.post("/api/conversations", json={"provider_id": "talk", "model": "m", "project_id": pid, "classification": "private"}).json()
    r = world.c.post(f"/api/conversations/{conv['id']}/messages", json={"content": "turbines and rotors", "stream": False})
    assert r.status_code == 409 and len(world.sent) == n and "has gone to" not in r.text, r.text


# --- directly before a request leaves -------------------------------------------------------------------------------------------------
def test_an_approval_that_is_withdrawn_during_the_look_at_the_index_counts(world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    pid = far(world)
    service, n = world.ctx.retrieval, len(world.sent)
    real = service._comparable

    def slow(*a: Any) -> bool:
        change(world.ctx, "far", approved_classifications=["public"])
        return real(*a)

    monkeypatch.setattr(service, "_comparable", slow)
    assert "not approved for private" in world.search(pid, "a private question")["info"]["vector_skipped"]
    assert len(world.sent) == n


def during_the_check(world: World, act: Any) -> None:  # noqa: F811
    """The list of models can take seconds, and it is fetched when everything else has been asked."""
    p = world.ctx.providers.get("far")
    real = p._check_model

    async def check(model: str) -> None:
        act()
        await real(model)

    p._check_model = check


@pytest.mark.parametrize("what", ["approval", "agreement", "address"])
def test_what_changes_while_the_list_of_models_is_fetched_counts_for_a_question(world: World, what: str) -> None:  # noqa: F811
    pid = far(world)
    ctx, n = world.ctx, len(world.sent)
    during_the_check(world, {"approval": lambda: change(ctx, "far", approved_classifications=["public"]),
                             "agreement": lambda: ctx.retrieval.withdraw(pid),
                             "address": lambda: change(ctx, "far", base_url="http://other.example.invalid/v1")}[what])
    info = world.search(pid, "a private question")["info"]
    assert len(world.sent) == n and "Nothing was sent" in info["vector_skipped"] and "sent_to" not in info
    assert not ctx.providers.avail("far").last_error  # that was no failure of the provider


def test_and_for_the_documents_of_an_index_run(world: World) -> None:  # noqa: F811
    pid = far(world)
    write_docs(world.c, pid, {"new.md": "a new document about turbines"})
    n = len(world.sent)
    during_the_check(world, lambda: change(world.ctx, "far", approved_classifications=["public"]))
    e = world.index(pid)["embedding"]
    assert len(world.sent) == n and e["not_approved"] >= 1 and not e["error"]


@pytest.mark.parametrize("what", ["approval", "address"])
def test_and_for_an_answer(app_ctx: Any, what: str) -> None:
    ctx, listed = app_ctx[1], prices(m=FREE)

    def server(r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            change(ctx, "srv", **({"approved_classifications": []} if what == "approval" else {"base_url": "https://other.example.invalid/v1"}))
            return listed(r)
        return stream(chunk("hi", "stop"), DONE)(r)

    client, seen = _chat(app_ctx, server, "cloud", free_only=True)
    m = _ask(client)
    assert sum(r.method == "POST" for r in seen) == 0 and m["status"] == "error" and "Nothing was sent" in m["error"]
    assert ctx.providers.usage_today("srv")["requests"] == 0


# --- costs ------------------------------------------------------------------------------------------------------------------------------
def test_a_cost_stops_the_provider_also_while_the_database_cannot_be_written(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, listed = app_ctx[1], prices(m=FREE)
    cost = {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.42}}
    client, seen = _chat(app_ctx, lambda r: listed(r) if r.method == "GET" else stream(chunk("hi"), {**chunk("", "stop"), **cost}, DONE)(r),
                         "cloud", free_only=True)
    real, full = ctx.providers.checks.note_charge, True

    def note(*a: Any) -> None:
        if full:
            raise sqlite3.OperationalError("database or disk is full")
        real(*a)

    monkeypatch.setattr(ctx.providers.checks, "note_charge", note)
    assert _ask(client)["status"] == "complete"  # the answer was given and is kept
    cfg = ctx.providers.get_config("srv")
    assert "0.42" in ctx.providers.get("srv").charged and not ctx.providers.checks.charged(cfg)
    full = False
    assert "0.42" in ctx.providers.stopped(cfg) and "0.42" in ctx.providers.checks.charged(cfg)  # and it is made up for
    ctx.providers.forgive("srv")
    assert not ctx.providers.stopped(cfg)


# --- tool calls -------------------------------------------------------------------------------------------------------------------------
def pieces(*ps: dict[str, Any]) -> list[str]:
    t = _ToolCalls()
    for p in ps:
        t.add([p])
    return t.text().split("\n")[1:]


A = {"index": 0, "id": "a", "function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}
FIRST, SECOND = '{"tool": "read_file", "arguments": {"path": "a.py"}}', '{"tool": "read_file", "arguments": {"path": "b.py"}}'


def test_two_calls_with_the_same_number_whose_second_name_comes_later() -> None:
    assert pieces(A, {"index": 0, "id": "b", "function": {"arguments": ""}},
                  {"index": 0, "function": {"name": "read_file", "arguments": '{"path": "b.py"}'}}) == [FIRST, SECOND]


def test_stays_a_new_id_on_every_piece_is_one_call() -> None:
    assert pieces({"index": 0, "id": "a", "function": {"name": "read_file", "arguments": ""}}, {"index": 0, "id": "b", "function": {"arguments": '{"path": '}},
                  {"index": 0, "id": "c", "function": {"arguments": '"a.py"}'}}, {"index": 0, "id": "d", "function": {"arguments": ""}}) == [FIRST]


# --- commands and files ---------------------------------------------------------------------------------------------------------------
def test_reindex_before_the_first_start_after_an_upgrade_keeps_the_agreement(world: World, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                                                          capsys: pytest.CaptureFixture[str]) -> None:
    pid = far(world)
    ctx = world.ctx
    ctx.db.execute("UPDATE index_state SET embedding_consent = 'earlier' WHERE project_id = ?", (pid,))
    write_docs(world.c, pid, {"new.md": "a new document about turbines"})
    settings = ctx.settings
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: settings)
    assert cli.main(["reindex", "--project", pid]) == 0
    assert "--send-outside" not in capsys.readouterr().out
    assert ctx.retrieval.embedding_status(pid)["waiting"] == 0


def test_stays_a_command_ends_no_agreement(world: World) -> None:  # noqa: F811
    pid = far(world)
    before = world.ctx.db.scalar("SELECT embedding_consent FROM index_state WHERE project_id = ?", (pid,))
    world.ctx.retrieval.embedder = None  # as in a shell without the settings of the server
    world.ctx.retrieval.settle_consent(end=False)
    assert before and world.ctx.db.scalar("SELECT embedding_consent FROM index_state WHERE project_id = ?", (pid,)) == before


@pytest.mark.parametrize("line", ["priority = inf", "priority = 99999999999999999999", 'enabled = "false"'])
def test_a_wrong_priority_or_switch_in_the_file_concerns_one_provider(tmp_path: Path, line: str) -> None:
    f = tmp_path / "providers.toml"
    f.write_text(f'[[providers]]\nid = "a"\nkind = "openai_compatible"\nlocality = "cloud"\nbase_url = "https://a.example.invalid/v1"\n{line}\n'
                 '[[providers]]\nid = "b"\nkind = "simulated"\nlocality = "local"\n')
    ctx = build_context(make_settings(tmp_path, providers_file=str(f)))
    a, b = ctx.providers.get_config("a"), ctx.providers.get_config("b")
    assert a is not None and not a.enabled and b is not None and b.enabled
    assert ("a" in ctx.providers.unusable) is line.startswith("priority")
    ctx.db.close()
