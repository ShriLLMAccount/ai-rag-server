"""Native tool calls of an OpenAI-compatible server. Real HTTP parsing against a scripted server; no inference."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from airag.agent.protocol import TOOLS, parse_answer
from airag.providers.base import ChatRequest, ProviderConfig
from airag.providers.ollama import OllamaProvider
from airag.providers.openai_compatible import OpenAICompatibleProvider
from fixtures.agent_harness import PLAN, TEST_COMMAND, Harness


def server(replies: list[Any], seen: list[dict[str, Any]]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "m"}]})
        seen.append(json.loads(request.content))
        reply = replies[len(seen) - 1]
        if isinstance(reply, httpx.Response):
            return reply
        deltas = [{"content": reply}] if isinstance(reply, str) else reply
        lines = [json.dumps({"choices": [{"index": 0, "delta": d}]}) for d in deltas]
        lines.append(json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}))
        return httpx.Response(200, text="".join(f"data: {x}\n\n" for x in lines) + "data: [DONE]\n\n")

    return httpx.MockTransport(handle)


def call(name: str, args: Any, index: int = 0) -> list[dict[str, Any]]:
    text = args if isinstance(args, str) else json.dumps(args)
    cut = len(text) // 2
    return [
        {"tool_calls": [{"index": index, "id": "c1", "type": "function", "function": {"name": name, "arguments": ""}}]},
        {"tool_calls": [{"index": index, "function": {"arguments": text[:cut]}}]},
        {"tool_calls": [{"index": index, "function": {"arguments": text[cut:]}}]},
    ]


def provider(ctx: Any, replies: list[Any], **config: Any) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []
    cfg = ProviderConfig(
        id="srv",
        kind="openai_compatible",
        display_name="srv",
        base_url="http://127.0.0.1:9",
        locality="local",
        approved_classifications=["public", "private"],
        config={"models": [{"id": "m", "context_length": 32000}], "max_retries": 0, **config},
    )
    ctx.providers.upsert(cfg)
    assert ctx.providers.get("srv") is not None  # built and remembered; from here on with the scripted server
    ctx.providers._providers["srv"] = OpenAICompatibleProvider(cfg, transport=server(replies, seen))
    return seen


CHANGE = {
    "summary": "a percentage",
    "changes": [
        {
            "path": "calc/prices.py",
            "action": "edit",
            "edits": [{"find": "    return price - percent", "replace": "    return price - price * percent / 100"}],
        }
    ],
}


async def test_a_run_with_native_tool_calls(ctx: Any) -> None:
    h = Harness(ctx)
    seen = provider(ctx, [PLAN, call("find_symbol", {"name": "discounted"}), call("propose_changes", CHANGE)], native_tools=True)
    run = await h.settle(h.create(h.project(), provider="srv"))
    assert run["state"] == "AWAITING_PLAN_APPROVAL", run["reason"]
    run = await h.go(run, command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL", run["reason"]
    assert "tools" not in seen[0] and {t["function"]["name"] for t in seen[1]["tools"]} == {n for n in TOOLS if f"<<<CALL {n} " in seen[1]["messages"][0]["content"]} | {"propose_changes"}
    assert "calc/prices.py lines 4 to 6" in seen[2]["messages"][-1]["content"]
    run = await h.go(run, run_tests=True, command=TEST_COMMAND)
    assert run["result"]["verified"]


async def test_tools_are_only_sent_if_the_operator_allows_it(ctx: Any) -> None:
    h = Harness(ctx)
    seen = provider(ctx, [PLAN, '{"tool": "propose_changes", "arguments": ' + json.dumps(CHANGE) + "}"])
    run = await h.go(await h.settle(h.create(h.project(), provider="srv")), command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and all("tools" not in s for s in seen)


async def test_a_call_that_the_server_takes_out_of_the_text_is_not_lost(ctx: Any) -> None:
    """The tools are only described in words, but the server delivers what the model asks for as a call of its own (gpt-oss with llama.cpp)."""
    h = Harness(ctx)
    seen = provider(ctx, [PLAN, call("find_symbol", {"name": "discounted"}), '{"tool": "propose_changes", "arguments": ' + json.dumps(CHANGE) + "}"])
    run = await h.go(await h.settle(h.create(h.project(), provider="srv")), command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL" and all("tools" not in s for s in seen), run["reason"]
    assert "calc/prices.py lines 4 to 6" in seen[2]["messages"][-1]["content"]


def swallowed(tokens: int = 45, finish: str = "stop") -> httpx.Response:
    """What llama.cpp sends if gpt-oss writes a call and the request declared no tools."""
    lines = [{"choices": [{"index": 0, "delta": {"reasoning_content": "We need to read files."}}]}, {"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}]
    lines.append({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": tokens, "total_tokens": 100 + tokens}})
    return httpx.Response(200, text="".join(f"data: {json.dumps(x)}\n\n" for x in lines) + "data: [DONE]\n\n")


async def test_a_call_that_the_server_throws_away_is_noticed(ctx: Any) -> None:
    h = Harness(ctx)
    seen = provider(ctx, [PLAN, swallowed(), call("find_symbol", {"name": "discounted"}), call("propose_changes", CHANGE)])
    run = await h.go(await h.settle(h.create(h.project(), provider="srv")), command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL", run["reason"]
    assert ["tools" in s for s in seen] == [False, False, True, True], "from then on they are declared"
    assert seen[1]["messages"] == seen[2]["messages"] and "calc/prices.py lines 4 to 6" in seen[3]["messages"][-1]["content"]
    assert "tools_declared" in [e["type"] for e in h.agent.events(h.user, run["id"])]


@pytest.mark.parametrize(
    ("config", "answers", "declared"),
    [
        ({"native_tools": False}, [swallowed()], [False, False]),  # the operator decided
        ({}, [swallowed(finish="length")], [False, False]),  # thinking took all the room
        ({}, [swallowed(), swallowed()], [False, True, False]),  # it does not help, so it was something else
    ],
)
async def test_tools_are_not_declared_without_need(ctx: Any, config: dict[str, Any], answers: list[Any], declared: list[bool]) -> None:
    h = Harness(ctx)
    seen = provider(ctx, [PLAN, *answers, '{"tool": "propose_changes", "arguments": ' + json.dumps(CHANGE) + "}"], **config)
    run = await h.go(await h.settle(h.create(h.project(), provider="srv")), command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL", run["reason"]
    assert ["tools" in s for s in seen[1:]] == declared


@pytest.mark.parametrize("described", [True, False])
async def test_calls_that_nobody_offered_are_only_passed_on_for_the_agent(described: bool) -> None:
    import asyncio

    lines = [
        {"message": {"content": "", "tool_calls": [{"function": {"name": "read_file", "arguments": {"path": "a.py"}}}]}},
        {"message": {"content": ""}, "done": True, "done_reason": "stop"},
    ]
    said = httpx.Response(200, text="".join(json.dumps(x) + "\n" for x in lines))
    ollama = OllamaProvider(
        ProviderConfig(id="o", kind="ollama", display_name="o", base_url="http://127.0.0.1:11434", locality="local", config={"trust_env_proxy": False}),
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"models": [{"name": "m:latest"}]}) if r.url.path == "/api/tags" else said),
    )
    other = OpenAICompatibleProvider(
        ProviderConfig(id="p", kind="openai_compatible", display_name="p", base_url="http://127.0.0.1:9", locality="local"),
        transport=server([call("read_file", {"path": "a.py"})], []),
    )
    for p in (ollama, other):
        req = ChatRequest([{"role": "user", "content": "x"}], "m", described_tools=described)
        ans = parse_answer("".join([ev.text async for ev in p.stream_chat(req, asyncio.Event())]))
        assert [(c.tool, c.args) for c in ans.calls] == ([("read_file", {"path": "a.py"})] if described else [])


async def test_a_server_that_refuses_tools_is_asked_without(ctx: Any) -> None:
    h = Harness(ctx)
    no = httpx.Response(400, json={"error": {"message": "this model does not support tools"}})
    seen = provider(ctx, [PLAN, no, '{"tool": "propose_changes", "arguments": ' + json.dumps(CHANGE) + "}"], native_tools=True)
    run = await h.go(await h.settle(h.create(h.project(), provider="srv")), command=TEST_COMMAND)
    assert run["state"] == "AWAITING_PATCH_APPROVAL", run["reason"]
    assert ["tools" in s for s in seen] == [False, True, False]


@pytest.mark.parametrize(
    ("deltas", "problem"),
    [
        (call("read_file", '{"path": "a.p'), "read_file"),  # cut off in the middle
        (call("run_shell", {"command": "rm -rf /"}), "run_shell"),
        ([{"tool_calls": "nonsense"}, {"tool_calls": [None, {"function": 3}, {"index": "x", "function": {}}]}], "neither"),
    ],
)
async def test_malformed_and_unknown_calls_have_no_effect(ctx: Any, deltas: Any, problem: str) -> None:
    provider(ctx, [deltas], native_tools=True)
    p = ctx.providers._providers["srv"]
    import asyncio

    req = ChatRequest([{"role": "user", "content": "x"}], "m", tools=[{"type": "function"}])
    text = "".join([ev.text async for ev in p.stream_chat(req, asyncio.Event())])
    ans = parse_answer(text)
    assert not ans.calls and not ans.changes and problem in "; ".join(ans.errors)
