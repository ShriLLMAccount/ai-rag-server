"""Try a provider with the sample project, from the connection to an answer with sources.

It runs the real application on a loopback port with a new, temporary data directory, copies the configuration of the chosen
provider into it, and deletes everything afterwards. Nothing of the installation is changed and none of its texts are used: only the
invented sample project and questions about it are sent to the provider.

Three things are reported apart from each other, because one does not follow from another:

* ``works``    the parts work together: requests, streaming, indexing, stored conversations, cancelling;
* ``sources``  retrieval found the right file;
* ``answers``  the text says what the project says. A weak model fails here although everything else is right.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import secrets
import socket
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from .. import __version__, sample
from ..config import RetrievalSettings, SandboxSettings, Settings
from ..providers.base import NOT_SENT, ErrorCode, ProviderConfig, ProviderError
from ..providers.costs import CostLedger, rule_of
from ..providers.diagnostics import diagnose
from ..providers.registry import ProviderRegistry
from .checks import without_private_things

USER = "sample"
ADMITS = re.compile(r"\b(not (?:mentioned|stated|specified|provided|contain|say|found|include|given|available|listed|know|in the)|no (?:information|mention|"
                    r"source|details?|data|price|name)|(?:do|does|did|is|are|was|were|could|can|has|have)(?:n['’]t| not)|can['’]t|cannot|unknown|unable)\b", re.I)


class TrialError(Exception):
    pass


def amount(embedding: bool, agent: bool) -> dict[str, int]:
    """About how much a trial sends, at most. For providers that count or charge requests."""
    size = sum(map(len, sample.files().values()))
    asked = len(sample.questions()["questions"]) + 2
    return {"requests": 3 + asked + (6 if agent else 0) + (len(sample.files()) + asked + 2 if embedding else 0),
            "characters": asked * 12_000 + (30_000 if agent else 0) + (2 * size if embedding else 0)}


def _loopback() -> socket.socket:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    return s


@contextlib.asynccontextmanager
async def _application(settings: Settings, configs: list[ProviderConfig], used: dict[str, int],
                       made: dict[str, int], charged: dict[str, str], ledger: CostLedger | None = None) -> AsyncIterator[tuple[Any, httpx.AsyncClient]]:
    from ..api.app import create_app
    from ..core.context import build_context

    ctx = build_context(settings)
    if ledger is not None:
        ctx.providers.costs = ledger  # the records of the installation: it is the same account, and the trial may be killed
        ctx.connections.db = ledger.db  # and its switches: whoever turns the outside off means this command, too
        _still_allowed(ctx.providers, ProviderRegistry(ledger.db), {c.id for c in configs if c.enabled})
    sock = _loopback()
    for cfg in configs:
        # It is a test with invented text, so the classification of that text is approved here whatever the installation says.
        ctx.providers.upsert(replace(cfg, enabled=True, managed_by="ui", approved_classifications=["public"]))
        ctx.providers.add_requests(cfg.id, used.get(cfg.id, 0))  # a daily limit holds for both together
    password = secrets.token_urlsafe(32)  # other users of this computer can reach the port
    ctx.auth.create_user(USER, password, is_admin=True)
    await ctx.startup(background=False)
    if ctx.agent is not None:
        ctx.agent.start()
    server = uvicorn.Server(uvicorn.Config(create_app(ctx, manage_lifecycle=False), log_config=None, timeout_graceful_shutdown=5))
    server.capture_signals = contextlib.nullcontext  # type: ignore[method-assign,assignment]  # Ctrl+C ends the trial, not only its server
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        async with httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(900, connect=10), trust_env=False) as http:
            while not server.started:
                await asyncio.sleep(0.02)
                if task.done():
                    raise TrialError("the temporary application did not start")
            r = await http.post("/api/auth/login", json={"username": USER, "password": password})
            r.raise_for_status()
            http.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            yield ctx, http
    finally:
        server.should_exit = True
        await task
        made.update({c.id: int(ctx.providers.usage_today(c.id)["requests"]) - used.get(c.id, 0) for c in configs})
        charged.update({c.id: why for c in configs if (cfg := ctx.providers.get_config(c.id)) and (why := ctx.providers.stopped(cfg))})
        await ctx.shutdown()


def _still_allowed(mine: ProviderRegistry, installed: ProviderRegistry, enabled: set[str]) -> None:
    """The trial has its own copy of the entries. What the owner changes in the real ones while it works has to hold for it as well."""
    before = mine._may_connect

    async def may_connect(cfg: ProviderConfig, host: str = "") -> None:
        real = installed.get_config(cfg.id)
        if cfg.id in enabled and (real is None or not real.enabled) or real is not None and rule_of(real) != rule_of(cfg):
            raise ProviderError(ErrorCode.POLICY, f"the provider was switched off, or its rule about costs was changed, while the trial was running. {NOT_SENT}",
                                provider_id=cfg.id, retryable=False)
        await before(cfg, host)

    mine._may_connect = may_connect  # type: ignore[method-assign]


async def _ask(http: httpx.AsyncClient, cid: str, question: str, cancel_after: int = 0, **body: Any) -> dict[str, Any]:
    """Send a message, read the stream as the browser does, then read what was stored."""
    t0, first, events, text = time.monotonic(), None, 0, ""
    async with http.stream("POST", f"/api/conversations/{cid}/messages", json={"content": question, **body}) as r:
        if r.status_code != 200:
            return {"status": "error", "error": (await r.aread()).decode()[:300], "content": "", "citations": [], "pieces": 0}
        message = ""
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            ev = json.loads(line[6:])
            message = ev.get("message_id") or message
            if ev.get("type") == "delta":
                events += 1
                first = first if first is not None else time.monotonic() - t0
                text += ev.get("text", "")
                if cancel_after and events == cancel_after:
                    await http.post(f"/api/messages/{message}/cancel")
    m = (await http.get(f"/api/conversations/{cid}")).json()["messages"][-1]
    return {**m, "pieces": events, "first_s": first, "seconds": round(time.monotonic() - t0, 2), "streamed": text}


def judge(q: dict[str, Any], m: dict[str, Any]) -> dict[str, Any]:
    text = m.get("content") or ""
    out: dict[str, Any] = {"id": q["id"], "completed": m.get("status") == "complete" and bool(text.strip()), "seconds": m.get("seconds"),
                           "error": (m.get("error") or "")[:300], "outcome": (m.get("grounding") or {}).get("outcome"), "asked": q["ask"], "answer": text[:1500]}
    if q.get("unanswerable"):
        # Saying "I do not know" cannot be recognised with certainty. This looks for the usual words of it.
        # A model may say so and then guess all the same: "not stated, which implies that it is the duty manager".
        admitted = out["outcome"] in ("abstained", "no_sources") or bool(ADMITS.search(text))
        out |= {"source": None, "right": out["completed"] and admitted and not any(g.lower() in text.lower() for g in q.get("guess", []))}
        return out
    paths = {c.get("path") for c in m.get("citations") or []}
    plain = text.replace(",", ".").lower()
    out["source"] = any(s in paths for s in q["sources"])
    out["right"] = out["completed"] and all(any(x.lower() in plain for x in (e if isinstance(e, list) else [e])) for e in q["expect"])
    return out


async def run(installed: Settings, chat: ProviderConfig, model: str, embedder: ProviderConfig | None = None, embed_model: str = "",
              *, prefixes: tuple[str, str] = ("", ""), grounding: str = "assisted", agent: bool = False, used: dict[str, int] | None = None,
              made: dict[str, int] | None = None, charged: dict[str, str] | None = None, ledger: CostLedger | None = None,
              say: Callable[[str], None] = print) -> dict[str, Any]:
    """``used``: requests of today, by provider. ``made`` receives those of the trial, also when it ends with an error;
    ``charged`` the reason why a provider that may only be used for free was stopped. ``ledger``: where the cost of requests is recorded."""
    q = sample.questions()
    model = model or chat.default_model or ""
    report: dict[str, Any] = {"format": "airag-trial/1", "version": __version__, "made_at": time.strftime("%Y-%m-%d", time.gmtime()),
                              "simulated": chat.kind == "simulated", "provider": _public(chat, model), "grounding": grounding,
                              "embedding": _public(embedder, embed_model) if embedder else None, "steps": [], "questions": []}

    def step(name: str, ok: bool | None, detail: str = "") -> bool:
        report["steps"].append({"name": name, "ok": ok, "detail": detail})
        say(f"  {'ok     ' if ok else 'FAILED ' if ok is not None else 'note   '} {name}{': ' + detail if detail else ''}")
        return bool(ok)

    with tempfile.TemporaryDirectory(prefix="airag-try-") as tmp:
        settings = replace(installed, data_dir=Path(tmp) / "data", providers_file="", seed_simulated_provider=False, log_file="",
                           sandbox=SandboxSettings(), public_base_url="", secure_cookies=False, trusted_proxies=[],
                           retrieval=RetrievalSettings(vector_cache_mb=64))
        configs = [c for c in (chat, embedder) if c is not None and (c is chat or c.id != chat.id)]
        async with _application(settings, configs, used or {}, made if made is not None else {},
                                charged if charged is not None else {}, ledger) as (ctx, http):
            say("Provider")
            for s in await diagnose(ctx.providers.get(chat.id), model=model, generate=True):
                if s.status != "skipped":
                    step(s.name.replace("_", " "), {"ok": True, "fail": False}.get(s.status), s.detail)
            if not any(s["name"] == "generation" and s["ok"] is not False for s in report["steps"]):
                return _finish(report)
            if embedder is not None:
                choice = {"kind": "provider", "provider": embedder.id, "model": embed_model, "doc_prefix": prefixes[0], "query_prefix": prefixes[1]}
                r = await http.put("/api/admin/embedding", json=choice)
                step("embedding model", r.status_code == 200, "" if r.status_code == 200 else str(r.json().get("detail"))[:300])

            say("Sample project")
            r = await http.post("/api/projects/sample")
            pid = r.json()["id"]
            ix = (await http.post(f"/api/projects/{pid}/index")).json()
            if ix["embedding"].get("consent"):
                ix = (await http.post(f"/api/projects/{pid}/index", params={"agree": ix["embedding"]["consent"]})).json()
            e = ix["embedding"]
            step("documents indexed", ix["errors"] == 0 and ix["chunks"] > 0, f"{ix['seen']} files, {ix['chunks']} passages")
            if embedder is not None:
                step("vectors", e["waiting"] == 0 and e["embedded"] > 0, e["error"] or f"{e['embedded']} documents")

            say("Questions                      completed  source  answer  seconds")
            follow, kept = q["follow_up"], ""
            for item in [*q["questions"], {**follow, "id": "follow-up", "cid": True}]:
                if item.get("cid"):
                    cid = kept
                else:
                    cid = await _conversation(http, pid, chat.id, model, grounding)
                    kept = cid if item["id"] == follow["first"] else kept
                got = judge(item, await _ask(http, cid, item["ask"]))
                if report["simulated"]:
                    got["right"] = None
                report["questions"].append(got)
                marks = [{True: "yes", False: "NO", None: "-"}[got[k]] for k in ("completed", "source", "right")]
                say(f"  {got['id']:<28} {marks[0]:<10} {marks[1]:<7} {marks[2]:<7} {got['seconds']}" + (f"  {got['error']}" if got["error"] else ""))

            say("Behaviour")
            cid = await _conversation(http, None, chat.id, model, "general")
            m = await _ask(http, cid, "Write the numbers from 1 to 300 in words, one per line.", cancel_after=3)
            if m["pieces"] < 3:
                step("cancelling", None, "not tried: the answer did not arrive in pieces")
            elif m["status"] == "complete":
                step("cancelling", None, "not tried: the answer was finished before that")
            else:
                step("cancelling", m["status"] == "cancelled" and bool(m["content"]), f"{m['status']} after {m['seconds']} s, the partial text is kept")
            if agent:
                await _agent(http, step, pid, chat.id, model, q["agent"])
            if embedder is not None:
                await _without_embedder(ctx, http, step, pid, embedder.id)
    return _finish(report)


async def _conversation(http: httpx.AsyncClient, pid: str | None, provider: str, model: str, grounding: str) -> str:
    r = await http.post("/api/conversations", json={"project_id": pid, "provider_id": provider, "model": model or None, "classification": "public",
                                                    "settings": {"grounding": grounding, "params": {"temperature": 0.0}}})
    r.raise_for_status()
    return str(r.json()["id"])


async def _agent(http: httpx.AsyncClient, step: Callable[..., bool], pid: str, provider: str, model: str, task: dict[str, Any]) -> None:
    """The coding agent makes a plan. It is not approved: nothing is changed and nothing is executed."""
    r = await http.post(f"/api/projects/{pid}/agent/runs", json={"request": task["request"], "roles": {"default": {"provider_id": provider, "model": model or None}},
                                                                "test_command": " ".join(task["test"]), "plan": "always"})
    if r.status_code != 200:
        step("coding agent: plan", False, r.text[:200])
        return
    rid, t0, run = r.json()["id"], time.monotonic(), r.json()
    while run["state"] not in ("AWAITING_PLAN_APPROVAL", "BLOCKED", "FAILED", "COMPLETED", "CANCELLED", "PAUSED") and time.monotonic() - t0 < 900:
        await asyncio.sleep(0.5)
        run = (await http.get(f"/api/agent/runs/{rid}")).json()
    plan = run.get("plan") or {}
    named = task["file"] in json.dumps(plan)
    by_model = plan.get("source") == "model"
    step("coding agent: waits for approval of a plan", run["state"] == "AWAITING_PLAN_APPROVAL", f"{run['state']}, {time.monotonic() - t0:.0f} s")
    step("coding agent: the plan is the model's and names the right file", by_model and named or None,
         "" if by_model and named else "no: the model gave no usable plan" if not by_model else "no: it names other files")
    if run["state"] not in ("FAILED", "COMPLETED", "CANCELLED"):
        await http.post(f"/api/agent/runs/{rid}/cancel")


async def _without_embedder(ctx: Any, http: httpx.AsyncClient, step: Callable[..., bool], pid: str, embedder: str) -> None:
    """The computer with the embedding model is off: documents are still found."""
    cfg = ctx.providers.get_config(embedder)
    ctx.providers.upsert(replace(cfg, enabled=False))
    try:
        r = (await http.post(f"/api/projects/{pid}/search", json={"query": "Petrel wind", "mode": "hybrid"})).json()
        step("search without the embedding model", bool(r["results"]) and r["info"]["vector"] is False, r["info"].get("vector_skipped", ""))
    finally:
        ctx.providers.upsert(cfg)


def _public(cfg: ProviderConfig, model: str) -> dict[str, Any]:
    """What may be passed on: no name, no address, no reference to a credential."""
    return {"kind": cfg.kind, "preset": cfg.config.get("preset") or "", "locality": cfg.locality, "model": Path(model).name if model.startswith("/") else model,
            "free_only": bool(cfg.config.get("free_only"))}


def _finish(report: dict[str, Any]) -> dict[str, Any]:
    qs = report["questions"]
    with_source = [x for x in qs if x["source"] is not None]
    report["verdict"] = {
        "works": bool(qs) and all(s["ok"] is not False for s in report["steps"]) and all(x["completed"] for x in qs),
        "sources": f"{sum(x['source'] for x in with_source)} of {len(with_source)}",
        "answers": "no model was asked" if report["simulated"] else f"{sum(x['right'] for x in qs)} of {len(qs)}"}
    return report


def private_free(report: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """The report for passing on. Messages of servers may contain names and addresses."""
    clean = json.loads(json.dumps(report))
    for s in clean["steps"]:
        s["detail"] = without_private_things(s["detail"], names)
    for x in clean["questions"]:
        x["error"] = without_private_things(x["error"], names)
    return dict(clean)


def to_markdown(r: dict[str, Any]) -> str:
    def word(v: Any) -> str:
        return {True: "yes", False: "**no**", None: "–"}[v]

    p, e, v = r["provider"], r["embedding"], r["verdict"]
    lines = ["# Trial with the sample project", "",
             "**Simulated: no model was involved.**\n" if r["simulated"] else "Made by `airag try` with a real server. Only the invented sample project was sent.\n",
             "| | |", "|---|---|", f"| Version | {r['version']} |", f"| Date | {r['made_at']} |",
             f"| Answers | {p['kind']} {p['preset']}, {p['locality']}, `{p['model']}`{', free only' if p['free_only'] else ''} |",
             f"| Embeddings | {e['kind'] + ' ' + e['preset'] + ', ' + e['locality'] + ', `' + e['model'] + '`' if e else 'none'} |",
             f"| Grounding | {r['grounding']} |", f"| **Everything works together** | {word(v['works'])} |",
             f"| **Right file among the sources** | {v['sources']} |", f"| **Right answers** | {v['answers']} |", "",
             "| Step | Works | Detail |", "|---|---|---|",
             *(f"| {s['name']} | {word(s['ok'])} | {s['detail'].replace('|', '/')} |" for s in r["steps"]), "",
             "| Question | Completed | Right source | Right answer | Seconds |", "|---|---|---|---|---|",
             *(f"| {x['id']} | {word(x['completed'])} | {word(x['source'])} | {word(x['right'])} | {x['seconds']} |" for x in r["questions"]), "",
             *(f"**{x['asked']}**\n\n> " + x["answer"].strip().replace("\n", "\n> ") + "\n" for x in r["questions"]),
             "Hardware, version of the inference server and remarks:", ""]
    return "\n".join(lines)
