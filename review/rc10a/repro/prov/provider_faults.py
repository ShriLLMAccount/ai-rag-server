"""Faulty and hostile answers of a provider: is every one either a complete answer or a typed error, and is an unknown cost ever written as zero?

Runs every case against the OpenAI-compatible and the Gemini adapter (cloud, may_cost, price 1 and 3 US dollars per million tokens entered by the owner)
and lists what was recorded. Simulated transports inside this process. Expected on RC9: PASS lines only, except the ones that say DEFECT.
Run:  python provider_faults.py      (AIRAG_SRC=<source root> if needed)
"""
import asyncio
import json
import logging

import httpx
from _common import add, ask, new_ctx, piece, rows, say, sse

from airag.providers.base import ProviderError

logging.disable(logging.CRITICAL)
OK = [piece("answer"), piece("", "stop")]
PRICES = {"m": {"prompt": 1.0, "completion": 3.0}}


def u(**kw):
    return {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 1000, **kw}}


def raw(b, ct="text/event-stream", status=200, **h):
    return lambda r: httpx.Response(status, headers={"content-type": ct, **h}, content=b)


def boom(exc):
    def f(r):
        raise exc
    return f


async def dribble():
    yield b"data: " + json.dumps(OK[0]).encode() + b"\n\n"
    raise httpx.ReadTimeout("no more")


REAL = 0.004  # what 1000 + 1000 tokens cost at the owner's price
CASES = {  # name: (answer, expected kinds, expected to be a complete answer)
    "good, usage": (lambda r: sse(*OK, u()), {"estimated"}, True),
    "good, provider names the cost": (lambda r: sse(*OK, u(cost=0.01)), {"reported"}, True),
    "good, cost as a string": (lambda r: sse(*OK, u(cost="0.01")), {"reported"}, True),
    "no usage at all": (lambda r: sse(*OK), {"unknown"}, True),
    "usage null": (lambda r: sse(*OK, {"choices": [], "usage": None}), {"unknown"}, True),
    "usage is a list": (lambda r: sse(*OK, {"choices": [], "usage": [1]}), {"unknown"}, True),
    "negative tokens": (lambda r: sse(*OK, u(prompt_tokens=-5)), {"unknown"}, True),
    "tokens as strings": (lambda r: sse(*OK, u(prompt_tokens="1000", completion_tokens="1000")), {"unknown"}, True),
    "tokens true/false": (lambda r: sse(*OK, u(prompt_tokens=True, completion_tokens=False)), {"unknown"}, True),
    "negative cost": (lambda r: sse(*OK, u(cost=-1)), {"unknown"}, True),
    "cost NaN": (raw(b"".join(f"data: {json.dumps(x)}\n\n".encode() for x in [*OK, u(cost=float("nan"))]) + b"data: [DONE]\n\n"), {"unknown"}, None),
    "cost 1e999": (raw(b"".join(f"data: {json.dumps(x)}\n\n".encode() for x in OK) + b'data: {"choices":[],"usage":{"prompt_tokens":1,"completion_tokens":1,"cost":1e999}}\n\ndata: [DONE]\n\n'), {"unknown"}, None),
    "[DONE] missing, finish_reason there": (lambda r: sse(*OK, u(), done=False), {"estimated"}, True),
    "stream ends without an end": (lambda r: sse(OK[0], done=False), {"unknown"}, False),
    "[DONE] without finish_reason": (lambda r: sse(OK[0]), {"unknown"}, None),
    "read timeout in the middle": (lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=dribble()), {"unknown"}, False),
    "read timeout before anything": (boom(httpx.ReadTimeout("x")), {"unknown"}, False),
    "connection broken after sending": (boom(httpx.RemoteProtocolError("x")), {"unknown"}, False),
    "cannot connect": (boom(httpx.ConnectError("x")), set(), False),
    "connect timeout": (boom(httpx.ConnectTimeout("x")), set(), False),
    "broken JSON in the stream": (raw(b"data: " + json.dumps(OK[0]).encode() + b"\n\ndata: {oops\n\ndata: [DONE]\n\n"), {"unknown"}, False),
    "HTML with status 200": (raw(b"<html>login</html>", "text/html"), {"unknown"}, False),
    "empty 200": (raw(b""), {"unknown"}, False),
    "one endless line (6 MB)": (raw(b"data: " + b"x" * 6_000_000), {"unknown"}, False),
    "error inside the stream": (lambda r: sse(OK[0], {"error": {"code": 502, "message": "upstream"}}), {"unknown"}, False),
    "redirect to another host": (raw(b"", status=307, location="https://elsewhere.example.invalid/v1/chat/completions"), {"refused"}, False),
    "400": (raw(b'{"error":{"message":"no such model"}}', "application/json", 400), {"refused"}, False),
    "401": (raw(b'{"error":{"message":"bad key"}}', "application/json", 401), {"refused"}, False),
    "402": (raw(b'{"error":{"message":"credits"}}', "application/json", 402), {"refused"}, False),
    "429 with Retry-After": (raw(b'{"error":{"message":"slow down"}}', "application/json", 429, **{"retry-after": "7"}), {"refused"}, False),
    "429 without": (raw(b"", "text/plain", 429), {"refused"}, False),
    "500": (raw(b"", status=500), {"unknown"}, False),
    "502": (raw(b"", status=502), {"unknown"}, False),
    "503": (raw(b"", status=503), {"refused"}, False),
    "504": (raw(b"", status=504), {"unknown"}, False),
    "content filter": (lambda r: sse(OK[0], piece("", "content_filter"), u()), {"estimated", "unknown"}, False),
}


def g(text="", finish=None, usage=None):
    c = {"content": {"parts": [{"text": text}]}, **({"finishReason": finish} if finish else {})}
    return {"candidates": [c], **({"usageMetadata": usage} if usage is not None else {})}


GU = {"promptTokenCount": 1000, "candidatesTokenCount": 1000, "totalTokenCount": 2000}
GEMINI = {
    "good": (lambda r: sse(g("answer"), g("", "STOP", GU), done=False), {"estimated"}, True),
    "thinking tokens": (lambda r: sse(g("answer"), g("", "STOP", {**GU, "candidatesTokenCount": 400, "thoughtsTokenCount": 600}), done=False), {"estimated"}, True),
    "no usage": (lambda r: sse(g("answer", "STOP"), done=False), {"unknown"}, True),
    "usage as strings": (lambda r: sse(g("answer", "STOP", {k: str(v) for k, v in GU.items()}), done=False), {"unknown"}, True),
    "no finishReason": (lambda r: sse(g("answer", None, GU), done=False), {"unknown"}, False),
    "SAFETY": (lambda r: sse(g("part"), g("", "SAFETY", GU), done=False), {"unknown", "estimated"}, False),
    "prompt blocked": (lambda r: sse({"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {"promptTokenCount": 9}}, done=False), {"unknown", "estimated"}, False),
    "candidates is a string": (lambda r: sse({"candidates": "x"}, done=False), {"unknown"}, False),
    "error 429 RetryInfo": (raw(json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota", "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "17s"}]}}).encode(), "application/json", 429), {"refused"}, False),
    "error 400 API_KEY_INVALID": (raw(b'{"error":{"code":400,"status":"INVALID_ARGUMENT","message":"API key not valid.","details":[{"reason":"API_KEY_INVALID"}]}}', "application/json", 400), {"refused"}, False),
}


async def run(kind, cases):
    for name, (answer, want, whole) in cases.items():
        ctx = new_ctx()
        hosts = []

        def handler(r, answer=answer, hosts=hosts):
            hosts.append(r.url.host)
            return answer(r)

        p = add(ctx, handler, kind=kind, may_cost=True, prices=PRICES, **({"url": "https://inference.example.invalid/v1beta"} if kind == "gemini" else {}))
        try:
            err = None
            await ask(p)
        except ProviderError as e:
            err = e
        except Exception as e:  # noqa: BLE001 - that is what is looked for
            say(True, f"{kind:18} {name}: not a typed error but {type(e).__name__}: {e}")
            continue
        r = rows(ctx)
        got = {x["cost_kind"] for x in r}
        zero = any(x["cost_kind"] not in ("refused",) and x["cost_usd"] == 0 for x in r)
        wrong = got != want and not (got <= want and got) or zero or len(hosts) != 1 or whole is not None and whole != (err is None)
        say(wrong, f"{kind:18} {name:36} {'answer' if err is None else err.code.value + (' processed?' if err.maybe_processed else '') + (f' retry_after={err.retry_after_s}' if err.retry_after_s else '')}"
                   f" -> {[(x['cost_kind'], x['cost_usd']) for x in r]}{'  hosts ' + str(hosts) if len(hosts) != 1 else ''}")
        await p.aclose()


async def lists():
    """Lists of models that are not what the documentation says."""
    for kind, bodies in {"gemini": [{"models": "x"}, {"models": 5}, {"models": {"a": 1}}, {"models": [None, 3, {"name": 7}]}, [], {"models": [{"name": "models/a", "inputTokenLimit": "many"}]}],
                         "openai_compatible": [{"data": 5}, {"data": {"a": 1}}, {"data": [None, 3, {"id": 7}]}, [], "x", {"data": [{"id": "a", "pricing": [], "context_length": "x", "architecture": 3}]}],
                         "ollama": [{"models": 5}, {"models": [None, {"name": 3}, {"name": "a", "details": 4, "capabilities": 9}]}, []]}.items():
        for b in bodies:
            ctx = new_ctx()
            p = add(ctx, lambda r, b=b: httpx.Response(200, json=b), kind=kind, may_cost=True, url="https://inference.example.invalid/v1")
            try:
                await p.discover_models()
                got = "a list"
            except ProviderError as e:
                got = f"typed error {e.code.value}"
            except Exception as e:  # noqa: BLE001
                got = f"UNTYPED {type(e).__name__}: {e}"
            say(got.startswith("UNTYPED"), f"list of models, {kind}: {json.dumps(b)[:70]} -> {got}")


async def main():
    await run("openai_compatible", CASES)
    await run("gemini", GEMINI)
    await lists()

asyncio.run(main())
