"""Shared pieces of the provider/cost reproductions (synthetic data, nothing leaves this process).

Not a test by itself. The source root is taken from AIRAG_SRC, else from the first parent folder that has backend/airag.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


def source_root() -> Path:
    if os.environ.get("AIRAG_SRC"):
        return Path(os.environ["AIRAG_SRC"]).resolve()
    for p in Path(__file__).resolve().parents:
        if (p / "backend" / "airag").is_dir():
            return p
    raise SystemExit("set AIRAG_SRC to the root of the source tree")


ROOT = source_root()
sys.path.insert(0, str(ROOT / "backend"))
for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy", "NO_PROXY", "no_proxy"):
    os.environ.pop(k, None)

import httpx  # noqa: E402

from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.providers.base import ChatRequest, GenerationParams, ProviderConfig  # noqa: E402


def new_ctx(**env: str) -> Any:
    base = {"AIRAG_DATA_DIR": tempfile.mkdtemp(prefix="airag-repro-") + "/data", "AIRAG_LOG_JSON": "false"}
    return build_context(load_settings(env={**base, **{f"AIRAG_{k.upper()}": v for k, v in env.items()}}))


def add(ctx: Any, handler: Any, pid: str = "srv", *, kind: str = "openai_compatible", locality: str = "cloud", url: str = "https://inference.example.invalid/v1",
        approved: tuple[str, ...] = ("public",), **config: Any) -> Any:
    if locality == "cloud":
        config = {"keyless": True, **config}
    ctx.providers.upsert(ProviderConfig(id=pid, kind=kind, display_name=pid, locality=locality, base_url=url, approved_classifications=list(approved),
                                        config={"trust_env_proxy": False, "max_retries": 0, "models": ["m"], **config}))
    p = ctx.providers.get(pid)
    p._transport = httpx.MockTransport(handler)
    return p


def sse(*chunks: Any, done: bool = True) -> httpx.Response:
    body = b"".join(c if isinstance(c, bytes) else f"data: {json.dumps(c)}\n\n".encode() for c in chunks)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body + (b"data: [DONE]\n\n" if done else b""))


def piece(text: str = "", finish: str | None = None, **more: Any) -> dict[str, Any]:
    return {"id": "gen-1", "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}], **more}


def req(model: str = "m", text: Any = "hello", max_tokens: int = 100, **kw: Any) -> ChatRequest:
    return ChatRequest(messages=[{"role": "user", "content": text}], model=model, params=GenerationParams(max_tokens=max_tokens), **kw)


async def ask(p: Any, r: ChatRequest | None = None) -> str:
    return "".join([e.text async for e in p.stream_chat(r or req(), asyncio.Event()) if e.type == "delta"])


def rows(ctx: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in ctx.db.query("SELECT * FROM provider_requests ORDER BY id")]


def say(defect: bool, text: str) -> None:
    print(("DEFECT " if defect else "PASS   ") + text)
