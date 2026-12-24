"""Native tool calls of an OpenAI-compatible server. Real HTTP parsing against a scripted server; no inference."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from airag.agent.protocol import TOOLS, parse_answer
from airag.providers.base import ChatRequest, ProviderConfig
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
