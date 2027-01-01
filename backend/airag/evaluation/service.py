"""Evaluations as pieces of work that take long: prepared, started with an approval, stopped, continued, compared.

* Nothing is sent before a person has seen how many requests go to which provider, and started exactly that (``token``).
* One evaluation works at a time, one question after the other, so that the times mean something.
* A question that was on its way to a cloud provider when the server stopped is not repeated by itself.
* Code that a model wrote runs only in the sandbox, and only after a person has approved exactly this code.
* Whoever works on an evaluation, the server or a command beside it, says so every few seconds (``holder``). The others leave it alone and can only ask it to stop.
"""

from __future__ import annotations

import asyncio
import contextlib
import csv
import hashlib
import io
import json
import logging
import os
import platform
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__
from ..core.audit import audit
from ..core.chat import ChatError
from ..db import dumps, loads, new_id, now
from ..ops.checks import without_private_things
from ..providers import costs
from ..providers.base import NOT_REPEATED, ChatRequest, GenerationParams, ProviderError, in_words
from ..providers.registry import RoutingError, RoutingPolicy
from ..retrieval.chunking import estimate_tokens
from ..workspace.safefs import remove_tree
from . import datasets, measures
from .grading import grade
from .grading import ok as handled_well
from .scenarios import SCENARIOS
from .store import Store

if TYPE_CHECKING:
    from ..core.context import AppContext

log = logging.getLogger("airag.evaluation")
FORMAT = "airag-evaluation/1"
PACKAGE = str(Path(__file__).resolve().parents[2])
GRADER = "rules/4"
MAX_REPETITIONS, MAX_REQUESTS = 5, 1000
OPEN = ("queued", "running")
ALIVE_S, SAY_S, LOOK_S = 60.0, 10.0, 2.0  # somebody works on it, as long as the last word is not older; how often that is said, and how often the wish to stop is looked for
CODE_SYSTEM = "You are a careful Python programmer. Change only what the task asks for. Answer with the complete new content of the file in one code block and nothing else."
_BLOCK = re.compile(r"```[a-zA-Z0-9_+-]*[ \t]*\n(.*?)(?:\n```|\Z)", re.DOTALL)


class EvaluationError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def commit_of(root: Path) -> str:
    """The commit that is checked out there, read from Git's own files, or nothing."""
    with contextlib.suppress(OSError, ValueError):
        git = root / ".git"
        if git.is_file():  # a further working copy of the same repository (git worktree)
            git = (root / git.read_text(encoding="utf-8").removeprefix("gitdir:").strip()).resolve()
        shared = (git / (git / "commondir").read_text(encoding="utf-8").strip()).resolve() if (git / "commondir").exists() else git
        text = (git / "HEAD").read_text(encoding="utf-8").strip()
        if text.startswith("ref: "):
            name, packed = text[5:], shared / "packed-refs"
            if (shared / name).exists():
                text = (shared / name).read_text(encoding="utf-8").strip()
            else:
                text = next((x.split(" ")[0] for x in packed.read_text(encoding="utf-8").splitlines() if x.endswith(f" {name}")), "")
        if re.fullmatch(r"[0-9a-f]{40}", text):
            return text
    return ""


def sources(ctx: Any) -> list[str]:
    """The commit of the source code, if it can be told without running anything."""
    if found := commit_of(Path(__file__).resolve().parents[3]):
        return [found]
    return [os.environ["AIRAG_COMMIT"][:40]] if os.environ.get("AIRAG_COMMIT") else []


def environment(ctx: Any) -> dict[str, Any]:
    """What a result depends on besides its settings. No names of computers, people and paths."""
    try:
        memory = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (ValueError, OSError):
        memory = None
    return {"version": __version__, "commit": next(iter(sources(ctx)), "unknown"), "python": platform.python_version(), "system": platform.system(), "machine": platform.machine(),
            "processors": os.cpu_count(), "memory_gb": memory, "grader": GRADER}


_DEFINES = re.compile(r"^(?:async\s+)?(?:def|class)\s+(\w+)|^([A-Za-z_]\w*)\s*(?::[^=\n]+)?=(?!=)", re.MULTILINE)


def code_in(text: str, given: str = "") -> str:
    """The content of the file in an answer: the last code block that defines what the file that was ``given`` defines (the old version may be quoted before it,
    an example of its use may follow); without such a block the longest one; or everything if there is none and it looks like code."""
    if blocks := _BLOCK.findall(text):
        # The old file, quoted before a new one that gives something another name. (A new indentation is a new file.)
        old = [x.rstrip() for x in given.strip("\n").splitlines()]
        blocks = [b for b in blocks if [x.rstrip() for x in b.strip("\n").splitlines()] != old] or blocks

        def defined(code: str) -> int:
            return len(names & {a or b for a, b in _DEFINES.findall(code)})
        names = {a or b for a, b in _DEFINES.findall(given)}
        best = max(map(defined, blocks))
        fitting = [b for b in blocks if defined(b) == best]
        most = max(map(len, fitting))  # a part of the file, shown again to explain it, is not the file
        return str(next(b for b in reversed(fitting) if len(b) * 2 >= most) if best else max(blocks, key=len)).strip("\n") + "\n"
    return text.strip("\n") + "\n" if re.search(r"^(?:def|class|import|from) ", text, re.MULTILINE) else ""


OTHERWISE = ("what holds for the provider has changed since you started this: its address, its key, its price, or whether requests may cost money. Start a new evaluation: its preview"
             " says what holds now")


def file_name(model: str) -> str:
    """Servers of one's own name a model by the path of its file, and a path can hold the name of a person. ``maker/model`` is a name and stays."""
    return re.split(r"[/\\]", model)[-1] if re.match(r"(?:[/~\\]|\.\.?[/\\]|[A-Za-z]:[/\\])", model) or model.lower().endswith((".gguf", ".bin", ".safetensors")) else model


class Evaluations:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx, self.db = ctx, ctx.db
        self.dir = Path(ctx.settings.data_dir) / "evaluation"
        self._cancel: dict[str, asyncio.Event] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._turn = asyncio.Lock()

    @property
    def holder(self) -> str:
        """server, or cli:<process>. The record of costs tells them apart in the same way."""
        return self.ctx.providers.costs.holder

    # -- what can be chosen ----------------------------------------------------------------------------------------------------------------------
    def options(self) -> dict[str, Any]:
        out = []
        for cfg in self.ctx.providers.list_configs(include_disabled=False):
            why = self.ctx.providers.eligibility(cfg, "public", RoutingPolicy(), cfg.default_model)
            if cfg.kind in ("batch_export", "worker_pool"):
                why = "an evaluation needs a provider that answers at once"
            out.append({"id": cfg.id, "name": cfg.display_name or cfg.id, "evidence": self.evidence(cfg), "models": self._models(cfg), "refused": why or ""})
        faulty: list[str] = []
        sets = [d.about() | {"read_at": self._read_at(d.sha256)} for d in datasets.built_in(faulty).values()]
        return {"datasets": sets, "faulty": faulty, "providers": out, "sandbox": bool(self.ctx.executions and self.ctx.executions.enabled),
                "scenarios": [{"id": s.id, "area": s.area, "title": s.title} for s in SCENARIOS], "limits": {"repetitions": MAX_REPETITIONS, "requests": MAX_REQUESTS},
                "embedder": self._embedder(), "reranker": self.ctx.retrieval.reranker.name if self.ctx.retrieval.reranker else ""}

    def _models(self, cfg: Any) -> list[str]:
        listed = [m if isinstance(m, str) else m.get("id", "") for m in cfg.config.get("models", [])]
        found = [str(m.get("id") if isinstance(m, dict) else getattr(m, "id", m)) for m in (self.ctx.providers.avail(cfg.id).models or [])]
        return [m for m in dict.fromkeys([cfg.default_model, *listed, *found]) if m][:300]

    def _embedder(self) -> dict[str, Any]:
        """The embedding model of the installation: evaluating with it is only worth offering if it is another one than the built-in words."""
        e = self.ctx.retrieval.embedder
        prof = self.ctx.retrieval.embedding_profile() if e is not None else {}
        where = getattr(e, "destination", None)
        return {"semantic": bool(getattr(e, "semantic", False)), "model": prof.get("model", ""), "outside": bool(self.ctx.retrieval._target()),
                "provider": (where() or {}).get("name", "") if callable(where) else ""}

    @staticmethod
    def evidence(cfg: Any) -> str:
        """A machine of one's own in one's own network is no outside provider: ``private_remote`` cannot be a known service, see the registry."""
        return "simulated" if cfg.kind == "simulated" else "local" if cfg.locality in ("local", "private_remote") else "external"

    def _places(self, config: dict[str, Any]) -> list[dict[str, Any]]:
        """Everything that an evaluation sends text to: the model that answers, and the embedding model if it has a provider. Reranking stays on this computer."""
        asked = [("answers", config["provider_id"], config["model"])]
        if config.get("embedder") == "installation" and (pid := getattr(self.ctx.retrieval.embedder, "provider_id", "")):
            asked.append(("embeddings", pid, self.ctx.retrieval.embedder.model))
        found = []
        for what, pid, model in asked:
            cfg = self.ctx.providers.get_config(pid)
            found.append({"what": what, "provider": pid, "model": model, "name": (cfg.display_name or cfg.id) if cfg else pid, "evidence": self.evidence(cfg) if cfg else "missing",
                          "kind": cfg.kind if cfg else "", "locality": cfg.locality if cfg else "",
                          "address": cfg.base_url if cfg else "", "key": str(cfg.config.get("api_key_ref") or "") if cfg else "", "rule": costs.rule_of(cfg) if cfg else "",
                          "price": repr(costs.owner_price(cfg, model)) if cfg else ""})
        return found

    def _agreed(self, config: dict[str, Any]) -> str:
        """What the person who started it agreed to: where the text goes, and what holds for the costs there. How the entry is called there changes nothing."""
        return hashlib.sha256(dumps([{k: v for k, v in p.items() if k != "name"} for p in self._places(config)]).encode()).hexdigest()[:16]

    def _cost(self, place: dict[str, Any], prompt: int, out: int, limit: float | None) -> dict[str, Any]:
        cfg, model = self.ctx.providers.get_config(place["provider"]), place["model"]
        if cfg is None or place["evidence"] != "external" or place["rule"] == "none":
            return {"kind": "none", "text": ""}
        if place["rule"] == "free_only":
            return {"kind": "free_only", "text": "Only requests are sent whose listed price is zero. A price list is no guarantee; limits of a free plan still count."}
        p = self.ctx.providers.get(cfg.id)
        known = p.listed(model) if p is not None else None
        price = costs.owner_price(cfg, model) or (known.price if known else None)
        if price is not None:
            usd = price.of(prompt, out)
            return {"kind": "estimated", "usd": round(usd, 4), "text": f"About ${usd:.4f}, if every answer is as long as allowed, at the price that is entered or listed. It is an estimate."}
        return {"kind": "unknown", "text": "Nobody can say what this costs: no price is entered for this model. " + (
            "Because you set a limit, nothing is sent unless the provider lists a price." if limit is not None else "Set a limit at the provider.")}

    # -- before anything is sent -----------------------------------------------------------------------------------------------------------------
    def _config(self, body: dict[str, Any]) -> tuple[dict[str, Any], datasets.Dataset, list[dict[str, Any]], Any]:
        data = datasets.built_in().get(str(body.get("dataset") or ""))
        if data is None:
            raise EvaluationError("choose a data set")
        cfg = self.ctx.providers.get_config(str(body.get("provider_id") or ""))
        if cfg is None:
            raise EvaluationError("choose a provider")
        if cfg.kind in ("batch_export", "worker_pool"):
            raise EvaluationError("an evaluation needs a provider that answers at once, not a notebook")
        model = str(body.get("model") or cfg.default_model or "").strip()
        if not model:
            raise EvaluationError("enter the name of a model")
        try:
            params = GenerationParams.from_dict({k: body[k] for k in ("temperature", "max_tokens", "seed") if body.get(k) is not None})
        except ValueError as exc:
            raise EvaluationError(str(exc)) from exc
        times = int(body.get("repetitions") or 1)
        if not 1 <= times <= MAX_REPETITIONS:
            raise EvaluationError(f"repetitions must be between 1 and {MAX_REPETITIONS}")
        grounding, retrieval = str(body.get("grounding") or "strict"), str(body.get("retrieval") or "hybrid")
        if grounding not in ("strict", "assisted") or retrieval not in ("hybrid", "keyword", "vector"):
            raise EvaluationError("grounding is strict or assisted, retrieval is hybrid, keyword or vector")
        limit = body.get("max_cost_usd")
        if limit is not None and not (isinstance(limit, int | float) and 0 <= limit <= 1000):
            raise EvaluationError("the cost limit is an amount in US dollars")
        only = set(body.get("categories") or [])
        cases = [c for c in data.cases if not only or c["category"] in only]
        if not cases:
            raise EvaluationError("no question belongs to this choice")
        config = {"provider_id": cfg.id, "model": model, "repetitions": times, "temperature": params.temperature if body.get("temperature") is not None else 0.0,
                  "max_tokens": params.max_tokens if body.get("max_tokens") else 700, "seed": params.seed, "max_cost_usd": limit, "categories": sorted(only)}
        if data.kind == "documents":
            r = self.ctx.settings.retrieval
            if body.get("embedder") == "installation" and self.ctx.retrieval.embedder is not None:
                config["embedding_model"] = self._embedder()["model"]  # two results with different ones are results of different settings
            config |= {"grounding": grounding, "retrieval": retrieval, "top_k": int(body.get("top_k") or r.top_k), "chunk_chars": r.chunk_chars,
                       "embedder": "installation" if body.get("embedder") == "installation" and self.ctx.retrieval.embedder is not None else "words"}
            if body.get("reranker"):
                if self.ctx.retrieval.reranker is None:
                    raise EvaluationError("no reranking is chosen under Admin, Embeddings")
                config["reranker"] = {"by": self.ctx.retrieval.reranker.name, "passages": self.ctx.retrieval.reranker.choice.passages}
        if len(cases) * times > MAX_REQUESTS:
            raise EvaluationError(f"that would be more than {MAX_REQUESTS} requests")
        return config, data, cases, cfg

    def preview(self, body: dict[str, Any]) -> dict[str, Any]:
        """What would be sent where, at most. Sends nothing."""
        config, data, cases, cfg = self._config(body)
        n, budget = len(cases) * config["repetitions"], self.ctx.settings.retrieval.context_token_budget
        size = sum(estimate_tokens(d) for d in data.docs.values())
        per = {"documents": min(budget, size) + 400, "general": 120, "coding": 500}[data.kind]
        questions = sum(estimate_tokens(str(c.get("question") or c.get("task"))) + sum(estimate_tokens(t) for t in c.get("files", {}).values()) for c in cases) * config["repetitions"]
        prompt, most_out = n * per + questions, n * config["max_tokens"]
        evidence, places = self.evidence(cfg), self._places(config)
        refused, notes = "", []
        try:
            self.ctx.providers.route("public", RoutingPolicy(provider_id=cfg.id, model=config["model"]))
        except RoutingError as exc:
            refused = str(exc.reasons.get(cfg.id, exc.message))
        if evidence == "simulated":
            notes.append("This provider is simulated. The result shows that an evaluation works, and nothing about the quality of any model.")
        if data.split == "held-out" and (read := self._read_at(data.sha256)):
            notes.append(f"Somebody read single answers of this set on {time.strftime('%Y-%m-%d', time.localtime(read))}. It is not unseen any more: a result shows what the application does with questions that were known.")
        elif data.split == "held-out":
            notes.append("This set is held out: measure with it at the end, and do not change anything because of single answers, or it cannot be used any more.")
        if data.kind == "coding":
            notes.append("The code that the model writes is shown to you before it runs. It runs only in the sandbox, without network, after your approval."
                         if self.ctx.executions and self.ctx.executions.enabled else "The sandbox is switched off, so the code can be collected and read, but not be tested.")
        if evidence == "external" and (again := cfg.max_retries):
            notes.append(f"If the provider refuses a question because it is overloaded or a limit is reached, the same question is asked again up to {again} time(s). In the worst case that makes {n * (1 + again)} requests.")
        embedding = 0
        if config.get("embedder") == "installation" and (e := self._embedder())["semantic"]:
            embedding = len(data.docs) + n
            notes.append(f"The {len(data.docs)} documents and every question also go to the embedding model {e['model']}{' of ' + e['provider'] if e['provider'] else ''}.")
        if config.get("reranker"):
            notes.append(f"The passages are put into order by {config['reranker']['by']}. If it does not answer in time, the order of the search is used; the result says how often.")
        for x in places[1:]:
            e = self.ctx.providers.get_config(x["provider"])
            why = self.ctx.retrieval.embedder.unusable() or (self.ctx.providers.eligibility(e, "public", RoutingPolicy(), x["model"]) if e else "")
            refused = refused or (f"the embedding model cannot be used: {why}" if why else "")
        used, daily = int(self.ctx.providers.usage_today(cfg.id)["requests"]), cfg.config.get("daily_request_limit")
        if daily and used + n > int(daily):
            notes.append(f"Your daily limit for this provider is {daily} requests, and {used} are used. The evaluation pauses when it is reached and can go on tomorrow.")
        found = [self._cost(x, *((prompt, most_out) if x["what"] == "answers" else (size + questions + n, 0)), config["max_cost_usd"]) for x in places]
        paid = [(x, c) for x, c in zip(places, found, strict=True) if c["kind"] != "none"]
        cost: dict[str, Any] = {"kind": next((k for k in ("unknown", "estimated", "free_only") if any(c["kind"] == k for _, c in paid)), "none"),
                                "text": " ".join((f"{x['name']} ({x['what']}): " if len(places) > 1 else "") + c["text"] for x, c in paid) or "No request costs money, except electricity."}
        if cost["kind"] == "estimated":
            cost["usd"] = round(sum(c.get("usd", 0) for _, c in paid), 4)
        if len(paid) == 1 < len(places):
            cost["text"] += " The other requests cost nothing, except electricity."
        outside = [x["name"] for x in places if x["evidence"] == "external"]
        shown = {"config": config, "dataset": data.sha256, "places": places, "cost": cost}
        return {"dataset": data.about(), "config": config, "evidence": evidence, "provider": cfg.display_name or cfg.id, "cases": len(cases), "requests": n, "embedding_requests": embedding,
                "prompt_tokens": prompt, "completion_tokens": most_out, "cost": cost, "notes": notes, "refused": refused, "outside": outside,
                "token": hashlib.sha256(dumps(shown).encode()).hexdigest()[:24]}

    # -- starting and stopping -------------------------------------------------------------------------------------------------------------------
    def create(self, user_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Start what :meth:`preview` has shown. ``token`` proves that it was seen and is still the same."""
        p = self.preview(body)
        if body.get("token") != p["token"]:
            raise EvaluationError("look at the preview first: it says what will be sent, and it may have changed since you saw it", 409)
        if p["refused"]:
            raise EvaluationError(f"nothing can be sent to this provider: {p['refused']}", 409)
        config, data, cases, cfg = self._config(body)
        config |= {"agreed": self._agreed(config), "outside": bool(p["outside"]), "provider_name": p["provider"], "provider_kind": cfg.kind, "provider_locality": cfg.locality,
                   "context_window": self._window(cfg, config["model"])}
        eid = self._insert(user_id, "quality", str(body.get("title") or f"{data.title}: {config['model']}")[:200], p["evidence"], data.about() | {"read_at": self._read_at(data.sha256)}, config,
                           [(c["id"], c["category"], c.get("difficulty", "medium")) for c in cases], config["repetitions"])
        audit(self.db, user_id, "evaluation_started", "evaluation", eid, dataset=data.id, provider=config["provider_id"], requests=p["requests"], evidence=p["evidence"])
        self.start(eid)
        return self.get(user_id, eid)

    def create_app(self, user_id: str, *, only: list[str] | None = None, repetitions: int = 1) -> dict[str, Any]:
        chosen = [s for s in SCENARIOS if not only or s.id in only]
        if not chosen or not 1 <= repetitions <= MAX_REPETITIONS:
            raise EvaluationError(f"choose at least one scenario and 1 to {MAX_REPETITIONS} repetitions")
        eid = self._insert(user_id, "app", "Test of the application", "app", {"id": "scenarios", "title": "Fixed situations", "cases": len(chosen), "sha256": ""}, {"repetitions": repetitions},
                           [(s.id, s.area, "") for s in chosen], repetitions)
        self.start(eid)
        return self.get(user_id, eid)

    def _insert(self, user_id: str, kind: str, title: str, evidence: str, data: dict[str, Any], config: dict[str, Any], cases: list[tuple[str, str, str]], times: int) -> str:
        eid = new_id("ev_")
        with self.db.tx() as c:
            c.execute("INSERT INTO evaluations(id, owner_id, kind, title, evidence, dataset_json, config_json, environment_json, status, created_at, holder, alive_until)"
                      " VALUES (?,?,?,?,?,?,?,?,'queued',?,?,?)",
                      (eid, user_id, kind, title, evidence, dumps(data), dumps(config), dumps(environment(self.ctx)), now(), self.holder, now() + ALIVE_S))
            for rep in range(1, times + 1):  # all questions once, then all again: what an interruption leaves is still a whole set
                c.executemany("INSERT INTO evaluation_items(evaluation_id, case_id, repetition, category, difficulty) VALUES (?,?,?,?,?)", [(eid, i, rep, cat, d) for i, cat, d in cases])
        return eid

    def start(self, eid: str) -> None:
        if eid not in self._tasks or self._tasks[eid].done():
            self._cancel[eid] = asyncio.Event()
            self._tasks[eid] = asyncio.get_running_loop().create_task(self._work(eid))

    async def wait(self, eid: str) -> None:
        if t := self._tasks.get(eid):
            await asyncio.shield(t)

    def _set(self, eid: str, status: str, reason: str = "") -> None:
        self.db.execute("UPDATE evaluations SET status = ?1, reason = ?2, started_at = COALESCE(started_at, CASE WHEN ?1 = 'running' THEN ?3 END),"
                        " finished_at = CASE WHEN ?1 IN ('cancelled','completed') THEN ?3 END, holder = CASE WHEN ?5 THEN ?6 ELSE holder END, alive_until = CASE WHEN ?5 THEN ?7 END,"
                        " stop_requested = CASE WHEN ?5 THEN stop_requested ELSE 0 END WHERE id = ?4", (status, reason[:500], now(), eid, status in OPEN, self.holder, now() + ALIVE_S))

    # -- who works on it -----------------------------------------------------------------------------------------------------------------------------
    def _mine(self, eid: str) -> bool:
        return self.db.one("SELECT 1 FROM evaluations WHERE id = ? AND status IN ('queued','running') AND holder = ?", (eid, self.holder)) is not None

    def _works(self, eid: str) -> bool:
        return (t := self._tasks.get(eid)) is not None and not t.done()

    async def _alive(self, eid: str) -> None:
        """Say that somebody works on it, and look whether it is to stop: that wish can come from another process."""
        said = 0.0
        while True:
            with contextlib.suppress(sqlite3.Error):
                r = self.db.one("SELECT stop_requested FROM evaluations WHERE id = ? AND status IN ('queued','running') AND holder = ?", (eid, self.holder))
                if r is None or r["stop_requested"]:
                    self._cancel[eid].set()
                elif now() - said >= SAY_S:
                    said = now()
                    self.db.execute("UPDATE evaluations SET alive_until = ? WHERE id = ? AND holder = ?", (said + ALIVE_S, eid, self.holder))
            await asyncio.sleep(LOOK_S)

    def _unfinished(self, eid: str) -> None:
        """Questions that were on their way when the work ended. If an outside provider may have one, it may have answered it, and charged: then only a person has it repeated."""
        self.db.execute("UPDATE evaluation_items SET status = CASE WHEN (SELECT evidence = 'external' OR COALESCE(json_extract(config_json, '$.outside'), 0) FROM evaluations WHERE id = ?1)"
                        " THEN 'uncertain' ELSE 'pending' END WHERE evaluation_id = ?1 AND status = 'running'", (eid,))

    def _settle(self, ids: list[str], reason: str) -> int:
        for eid in ids:
            self._unfinished(eid)
            self._sum_up(eid)
            stop = self.db.one("SELECT stop_requested FROM evaluations WHERE id = ?", (eid,))
            self._set(eid, *(("cancelled", "") if stop and stop["stop_requested"] else ("paused", reason)))  # nobody was left to hear the wish to stop
        return len(ids)

    def _orphans(self) -> None:
        """What nobody works on any more, because its process was killed or could not write the end: without this it would be running for ever."""
        self._settle([r["id"] for r in self.db.query("SELECT id FROM evaluations WHERE status IN ('queued','running') AND COALESCE(alive_until, 0) < ?", (now(),)) if not self._works(r["id"])],
                     "the program that worked on it ended without a word")

    async def _work(self, eid: str) -> None:
        status, reason = "paused", ""
        beat = asyncio.create_task(self._alive(eid))
        try:
            async with self._turn:
                if self._cancel[eid].is_set():
                    status = "cancelled"
                    return
                self._set(eid, "running")
                r = self._row(eid)
                status, reason = await (self._app(r) if r["kind"] == "app" else self._quality(r))
        except asyncio.CancelledError:
            reason = "the server was stopped"
            raise
        except Exception as exc:
            log.exception("evaluation %s broke off", eid)
            reason = f"it broke off: {type(exc).__name__}: {exc}"
        finally:
            beat.cancel()
            try:
                if self._mine(eid):  # otherwise somebody else has brought it in order meanwhile
                    self._unfinished(eid)
                    self._summarise(eid)
                    self._set(eid, status, reason)
                    if status in ("completed", "cancelled"):
                        Store.remove(self.dir / eid)
            except sqlite3.Error as exc:  # closed already, or the disk is full: the next start brings it in order, or the next look after a minute
                log.warning("the end of evaluation %s could not be written: %s", eid, exc)

    def cancel(self, user_id: str, eid: str) -> dict[str, Any]:
        r = self.get(user_id, eid, items=False)
        if r["status"] in ("completed", "cancelled"):
            raise EvaluationError(f"this evaluation is {r['status']}", 409)
        if r["status"] in OPEN and self._works(eid):
            self.db.execute("UPDATE evaluations SET stop_requested = 1 WHERE id = ?", (eid,))
            self._cancel[eid].set()
        elif r["status"] in OPEN and not self._mine(eid):  # a command beside the server works on it; it looks every few seconds
            self.db.execute("UPDATE evaluations SET stop_requested = 1 WHERE id = ?", (eid,))
        else:
            self._unfinished(eid)
            self._sum_up(eid)
            self._set(eid, "cancelled")
            Store.remove(self.dir / eid)
        audit(self.db, user_id, "evaluation_cancelled", "evaluation", eid)
        return self.get(user_id, eid, items=False)

    def resume(self, user_id: str, eid: str, *, repeat_uncertain: bool = False) -> dict[str, Any]:
        r = self.get(user_id, eid, items=False)
        if r["status"] not in ("paused", "cancelled"):
            raise EvaluationError(f"this evaluation is {r['status']} and cannot go on", 409)
        if r["kind"] == "quality" and (data := datasets.built_in().get(r["dataset"]["id"])) is None or (r["kind"] == "quality" and data.sha256 != r["dataset"]["sha256"]):
            raise EvaluationError("the data set is another one than at the start, so the answers would not belong together. Start a new evaluation", 409)
        if r["kind"] == "quality" and r["config"].get("agreed") != self._agreed(r["config"]):
            raise EvaluationError(OTHERWISE, 409)
        here = environment(self.ctx)
        if r["kind"] == "quality" and r["environment"].get("grader") != GRADER:
            raise EvaluationError("the rules of grading are others than at the start, so the grades would not belong together. End it as it is, or start a new evaluation", 409)
        if any(r["environment"].get(k) != here[k] for k in ("version", "commit")):  # an upgrade came between: the result says so
            also = [*r["environment"].get("continued_with", []), f"{here['version']} ({here['commit'][:12]})"]
            self.db.execute("UPDATE evaluations SET environment_json = ? WHERE id = ?", (dumps({**r["environment"], "continued_with": list(dict.fromkeys(also))}), eid))
        self.db.execute("UPDATE evaluation_items SET status = 'pending', outcome = '', result_json = '{}' WHERE evaluation_id = ? AND (status = 'error' OR ? AND status = 'uncertain')",
                        (eid, repeat_uncertain))
        self._set(eid, "queued")
        self.start(eid)
        return self.get(user_id, eid, items=False)

    def recover_on_startup(self) -> int:
        """What the server had begun when it stopped. What a command beside it works on goes on."""
        n = self._settle([r["id"] for r in self.db.query("SELECT id FROM evaluations WHERE status IN ('queued','running') AND (holder IN ('', ?) OR COALESCE(alive_until, 0) < ?)",
                                                         (self.holder, now()))], "the server was stopped")
        known = {r["id"] for r in self.db.query("SELECT id FROM evaluations WHERE status NOT IN ('completed','cancelled')")}
        for d in self.dir.glob("*") if self.dir.is_dir() else ():
            if d.name not in known:
                Store.remove(d)
        for r in self.db.query("SELECT id FROM projects WHERE kind = 'evaluation'"):
            self._drop_project(r["id"])
        return n

    async def aclose(self) -> None:
        open_ = [t for t in self._tasks.values() if not t.done()]
        for t in open_:
            t.cancel()
        await asyncio.gather(*open_, return_exceptions=True)

    # -- the application -----------------------------------------------------------------------------------------------------------------------------
    async def _app(self, r: dict[str, Any]) -> tuple[str, str]:
        """As a process of its own: the clock of the scenarios holds for the whole process, and what is configured here must not matter."""
        cancel = self._cancel[r["id"]]
        for rep in range(1, r["config"]["repetitions"] + 1):
            todo = [i["case_id"] for i in self._items(r["id"], "pending") if i["repetition"] == rep]
            if not todo:
                continue
            tmp = await asyncio.to_thread(tempfile.mkdtemp, prefix="airag-apptest-")  # of its own: if the process is stopped, nothing of it stays
            p = await asyncio.create_subprocess_exec(sys.executable, "-P", "-m", "airag.evaluation.apptest", "--events", *todo, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                                                     cwd="/", env={"PATH": os.environ.get("PATH", os.defpath), "PYTHONPATH": PACKAGE, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": tmp},
                                                     limit=4_000_000)
            assert p.stdout is not None
            stop = asyncio.create_task(cancel.wait())
            try:
                while True:
                    line = asyncio.create_task(p.stdout.readline())
                    await asyncio.wait([line, stop], return_when=asyncio.FIRST_COMPLETED, timeout=120)
                    if not line.done():
                        line.cancel()
                        if cancel.is_set():
                            return "cancelled", ""
                        return "paused", "a scenario did not end within two minutes"
                    if not (raw := line.result()):
                        break
                    ev = json.loads(raw)
                    if "id" in ev:
                        self.db.execute("UPDATE evaluation_items SET status = 'done', outcome = ?, result_json = ?, finished_at = ? WHERE evaluation_id = ? AND case_id = ? AND repetition = ?",
                                        (ev["outcome"], dumps({k: ev[k] for k in ("title", "checks", "error", "fingerprint", "ms")}), now(), r["id"], ev["id"], rep))
            finally:
                stop.cancel()
                if p.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        p.kill()
                    await p.wait()
                await asyncio.to_thread(shutil.rmtree, tmp, True)
        left = len(self._items(r["id"], "pending"))
        return ("paused", f"the process ended before {left} scenario(s) were done") if left else ("completed", "")

    # -- a model ----------------------------------------------------------------------------------------------------------------------------------------
    async def _quality(self, r: dict[str, Any]) -> tuple[str, str]:
        eid, config, cancel = r["id"], r["config"], self._cancel[r["id"]]
        data = datasets.built_in()[r["dataset"]["id"]]
        cases = {c["id"]: c for c in data.cases}
        store = Store(self.ctx, self.dir / eid, config, f"eval:{eid}")
        errors = 0
        try:
            if data.kind != "coding":
                with costs.purpose("evaluation", store.chat.ref, config.get("max_cost_usd")):
                    await store.prepare(data)
            for item in self._items(eid, "pending"):
                if cancel.is_set():
                    return "cancelled", ""
                if config.get("agreed") != self._agreed(config):
                    return "paused", OTHERWISE
                self.db.execute("UPDATE evaluation_items SET status = 'running', started_at = ? WHERE id = ?", (now(), item["id"]))
                try:
                    with costs.purpose("evaluation", store.chat.ref, config.get("max_cost_usd")):
                        status, outcome, result = await (self._code if data.kind == "coding" else self._question)(store, data, cases[item["case_id"]], config, cancel)
                except (ChatError, RoutingError) as exc:  # refused before anything was sent
                    reasons = (exc.details.get("reasons") if isinstance(exc, ChatError) else exc.reasons) or {}
                    self.db.execute("UPDATE evaluation_items SET status = 'pending' WHERE id = ?", (item["id"],))
                    return "paused", " ".join([exc.message, *map(str, reasons.values())])
                if cancel.is_set() and status != "done":
                    return "cancelled", ""
                self.db.execute("UPDATE evaluation_items SET status = ?, outcome = ?, result_json = ?, finished_at = ? WHERE id = ?",
                                (status, outcome, dumps(result), now(), item["id"]))
                errors = errors + 1 if status != "done" else 0
                if errors >= 3:
                    return "paused", f"three questions in a row were not answered. The last error: {result.get('error', '')}"
        finally:
            await store.close()
        if self._items(eid, "error") or self._items(eid, "uncertain"):
            return "paused", "some questions were not answered. Go on to ask them again, or end the evaluation as it is"
        if self._items(eid, "pending") or self._items(eid, "running"):
            return "paused", "some questions were not asked. Go on to ask them, or end the evaluation as it is"
        if data.kind == "coding" and self._to_run(eid):
            return "waiting", "The code of the model waits for your approval to be tested in the sandbox."
        return "completed", ""

    async def _question(self, store: Store, data: datasets.Dataset, case: dict[str, Any], config: dict[str, Any], cancel: asyncio.Event) -> tuple[str, str, dict[str, Any]]:
        documents = data.kind == "documents"
        store.retrieval.found = []
        gen = await store.ask(case["id"], case["question"], documents)
        found = store.retrieval.found
        stop = asyncio.create_task(cancel.wait())
        try:
            assert gen.task is not None
            await asyncio.wait([gen.task, stop], return_when=asyncio.FIRST_COMPLETED)
            if not gen.task.done():
                gen.cancel.set()
                await gen.task
        finally:
            stop.cancel()
        a = store.answer(gen.message_id)
        attempts = a["routing"].get("attempts", [])
        last = attempts[-1] if attempts else {}
        result = {"answer": a["content"][:20_000], "requests": sum(x.get("requests", 1) for x in attempts), "prompt_tokens": a["usage"].get("prompt_tokens"), "completion_tokens": a["usage"].get("completion_tokens"),
                  "ms": last.get("ms"), "first_token_ms": last.get("first_token_ms"), "finish_reason": a["routing"].get("finish_reason"), "served_model": a["routing"].get("served_model"),
                  "said": {k: a["grounding"].get(k) for k in ("outcome", "reason")}, "error": a["error"] or "",
                  "citations": [{"n": c["n"], "path": c.get("path"), "start_line": c.get("start_line"), "end_line": c.get("end_line"), "text": str(c.get("text") or c.get("snippet") or "")[:1500]}
                                for c in a["citations"]]}
        if a["status"] != "complete":
            unsure = bool((last.get("error") or {}).get("maybe_processed")) or NOT_REPEATED in (a["error"] or "") or a["status"] == "interrupted"
            external = self.evidence(self.ctx.providers.get_config(config["provider_id"])) == "external" if self.ctx.providers.get_config(config["provider_id"]) else False
            return ("uncertain" if unsure and external else "error"), "", result
        docs = "\n".join(data.docs.values())
        from .grading import norm, values

        q = {**case, "_values": values(docs) | values(case["question"]) | {v for g in case["must"] for x in g for v in values(x)}, "_docs": norm(docs)}
        g = grade({"answer": a["content"], "status": a["status"], "citations": a["citations"], "finish_reason": result["finish_reason"],
                   "sources_text": {str(c["n"]): c.get("text") or c.get("snippet") or "" for c in a["citations"]}}, q, version=2)
        result["grade"] = {k: g[k] for k in ("outcome", "answerability", "hedged", "abstain_ok", "must_not", "invented", "markers", "markers_valid", "cited_docs", "cited_evidence",
                                             "value_attributions", "value_attributions_wrong", "evidence_retrieved", "truncated")}
        result["grade"]["handled_well"] = handled_well(g)
        result["ranking"] = measures.ranking(found, case["expected_docs"]) if documents else None
        result["found"] = found[:10]
        if documents and config.get("retrieval") != "keyword" and (why := (a["routing"].get("retrieval") or {}).get("vector_skipped")):
            result["without_vectors"] = str(why)[:300]  # the answer came from a search by words alone, which is not what was chosen
        if config.get("reranker"):
            result["reranked"] = "reranked" in (a["routing"].get("retrieval") or {})
        return "done", g["outcome"], result

    async def _code(self, store: Store, data: datasets.Dataset, case: dict[str, Any], config: dict[str, Any], cancel: asyncio.Event) -> tuple[str, str, dict[str, Any]]:
        files = "\n\n".join(f"File `{p}`:\n```python\n{t}```" for p, t in case["files"].items())
        cand = self.ctx.providers.route("public", RoutingPolicy(provider_id=config["provider_id"], model=config["model"]))[0]
        req = ChatRequest(messages=[{"role": "system", "content": CODE_SYSTEM}, {"role": "user", "content": f"{files}\n\nTask: {case['task']}\n\nWrite the new content of `{case['answer_file']}`."}],
                          model=cand.model, params=GenerationParams(max_tokens=config["max_tokens"], temperature=config["temperature"], seed=config["seed"]), classification="public",
                          purpose="evaluation", ref=store.chat.ref, max_cost_usd=config.get("max_cost_usd"))
        loop, info, first = asyncio.get_running_loop(), dict[str, Any](), [0.0]
        t0 = loop.time()

        def heard(_: str) -> None:
            first[0] = first[0] or loop.time()

        try:
            text, usage = await self.ctx.providers.complete(cand, req, cancel, heard, info)
        except ProviderError as exc:
            unsure = exc.maybe_processed and cand.provider.cfg.locality == "cloud"
            return ("uncertain" if unsure else "error"), "", {"error": in_words(exc.code, exc.message), "requests": 1}
        code = code_in(text, case["files"].get(case["answer_file"], ""))
        result = {"answer": text[:20_000], "code": code[:100_000], "requests": 1, "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                  "ms": round((loop.time() - t0) * 1000), "first_token_ms": round((first[0] - t0) * 1000) if first[0] else None, "finish_reason": info.get("finish_reason"), "error": "",
                  "grade": {"passed": None if code else False}}
        return "done", "to_run" if code else "no_code", result

    # -- code of a model -------------------------------------------------------------------------------------------------------------------------------
    def _to_run(self, eid: str) -> list[dict[str, Any]]:
        return [i for i in self._items(eid, "done") if i["outcome"] == "to_run"]

    def code(self, user_id: str, eid: str) -> dict[str, Any]:
        """Everything that would run, for a person to read, and the digest that an approval has to name."""
        r = self.get(user_id, eid, items=False)
        if r["status"] != "waiting":
            raise EvaluationError("no code waits for an approval", 409)
        data = datasets.built_in().get(r["dataset"]["id"])
        if data is None or data.sha256 != r["dataset"]["sha256"]:
            raise EvaluationError("the data set is another one than at the start, so the code cannot be tested", 409)
        cases = {c["id"]: c for c in data.cases}
        out = [{"item": i["id"], "case_id": i["case_id"], "repetition": i["repetition"], "title": cases[i["case_id"]]["title"], "path": cases[i["case_id"]]["answer_file"], "code": i["result"]["code"],
                "files": cases[i["case_id"]]["files"], "tests": cases[i["case_id"]]["tests"], "command": cases[i["case_id"]]["command"]} for i in self._to_run(eid)]
        return {"runs": out, "digest": hashlib.sha256(dumps([eid, out]).encode()).hexdigest(), "possible": bool(self.ctx.executions and self.ctx.executions.enabled)}

    def run_code(self, user_id: str, eid: str, digest: str) -> dict[str, Any]:
        seen = self.code(user_id, eid)
        if not seen["possible"]:
            raise EvaluationError("the sandbox is switched off on this server", 409)
        if digest != seen["digest"]:
            raise EvaluationError("this is not the code that waits; look at it again", 409)
        audit(self.db, user_id, "evaluation_code_approved", "evaluation", eid, digest=digest, runs=len(seen["runs"]))
        self._cancel[eid] = asyncio.Event()
        self._set(eid, "running")
        self._tasks[eid] = asyncio.get_running_loop().create_task(self._run_all(user_id, eid, seen["runs"]))
        return self.get(user_id, eid, items=False)

    async def _run_all(self, user_id: str, eid: str, runs: list[dict[str, Any]]) -> None:
        status, reason = "waiting", "The tests were interrupted. What is left waits for your approval."
        beat = asyncio.create_task(self._alive(eid))
        try:
            async with self._turn:
                for x in runs:
                    if self._cancel[eid].is_set():
                        status, reason = "cancelled", ""
                        return
                    item = next(i for i in self._to_run(eid) if i["id"] == x["item"])
                    out = await self._run_one(user_id, x)
                    result = {**item["result"], "grade": {"passed": out["passed"]}, "tests": out}
                    self.db.execute("UPDATE evaluation_items SET outcome = ?, result_json = ? WHERE id = ?", ("passed" if out["passed"] else "failed", dumps(result), x["item"]))
                status, reason = "completed", ""
        except Exception as exc:
            log.exception("the code of evaluation %s could not be tested", eid)
            reason = f"The tests broke off ({type(exc).__name__}: {exc}). What is left waits for your approval."
        finally:
            beat.cancel()
            with contextlib.suppress(sqlite3.Error):
                self._summarise(eid)
                self._set(eid, status, reason)
                if status != "waiting":
                    Store.remove(self.dir / eid)

    async def _run_one(self, user_id: str, x: dict[str, Any]) -> dict[str, Any]:
        """In a hidden project of its own, which is deleted afterwards. The same sandbox and the same limits as for every other command."""
        from ..agent.testing import read

        pid, t = new_id("p_"), now()
        self.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at, kind) VALUES (?,?,'evaluation','public',?,?,'evaluation')", (pid, user_id, t, t))
        try:
            self.ctx.workspace.ensure(pid)
            for path, text in {**x["files"], x["path"]: x["code"], **x["tests"]}.items():
                await asyncio.to_thread(self.ctx.workspace.write, pid, path, text)
            e = self.ctx.executions.request(pid, command=x["command"], origin="evaluation", user_id=user_id, timeout_s=60)
            e = self.ctx.executions.approve(pid, e["id"], user_id)
            await self.ctx.executions.wait(e["id"], 180)
            e = self.ctx.executions.get(pid, e["id"])
            text = (e.get("output") or "")[-6000:]
            r = read(text, command=x["command"], status=e["status"], exit_code=e.get("exit_code"))
            return {"passed": bool(e["status"] == "completed" and e.get("exit_code") == 0 and r.passed > 0 and not r.failed and not r.errors), "counts": {"passed": r.passed, "failed": r.failed, "errors": r.errors},
                    "status": e["status"], "exit_code": e.get("exit_code"), "output": text}
        finally:
            self._drop_project(pid)

    def _drop_project(self, pid: str) -> None:
        if remove_tree(Path(self.ctx.workspace.root(pid))):  # otherwise the record stays, and the next start tries again
            self.db.execute("DELETE FROM projects WHERE id = ? AND kind = 'evaluation'", (pid,))

    def finish(self, user_id: str, eid: str) -> dict[str, Any]:
        """End it as it is: what was not answered or not tested stays so, and is counted as that."""
        r = self.get(user_id, eid, items=False)
        if r["status"] not in ("paused", "waiting"):
            raise EvaluationError(f"this evaluation is {r['status']}", 409)
        self._summarise(eid)
        self._set(eid, "completed", "ended by you before everything was done")
        Store.remove(self.dir / eid)
        return self.get(user_id, eid, items=False)

    # -- results ----------------------------------------------------------------------------------------------------------------------------------------
    def _row(self, eid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM evaluations WHERE id = ?", (eid,))
        if r is None:
            raise EvaluationError("evaluation not found", 404)
        return {**{k: r[k] for k in ("id", "owner_id", "kind", "title", "evidence", "status", "reason", "created_at", "started_at", "finished_at")}, "dataset": loads(r["dataset_json"], {}),
                "config": loads(r["config_json"], {}), "environment": loads(r["environment_json"], {}), "summary": loads(r["summary_json"], None), "stopping": bool(r["stop_requested"]), "answers_read_at": r["answers_read_at"]}

    def _items(self, eid: str, status: str = "") -> list[dict[str, Any]]:
        return [{**{k: r[k] for k in ("id", "case_id", "repetition", "category", "difficulty", "status", "outcome", "human_outcome", "human_note", "started_at", "finished_at")},
                 "result": loads(r["result_json"], {})}
                for r in self.db.query("SELECT * FROM evaluation_items WHERE evaluation_id = ?1 AND (?2 = '' OR status = ?2) ORDER BY id", (eid, status))]

    def _sum_up(self, eid: str) -> None:
        """At an end that must come: a damaged row has no numbers then, but it does not go on running, and does not keep others from being listed."""
        try:
            self._summarise(eid)
        except Exception as exc:
            log.warning("no summary of evaluation %s: %s", eid, type(exc).__name__)

    def _summarise(self, eid: str, *, cost: dict[str, Any] | None = None) -> None:
        r, items = self._row(eid), self._items(eid)
        if r["kind"] == "app":
            done = [i for i in items if i["status"] == "done"]
            prints: dict[str, set[str]] = {}
            for i in done:
                prints.setdefault(i["case_id"], set()).add(i["result"].get("fingerprint", ""))
            s: dict[str, Any] = {"cases": len(prints), "answers": len(done), **{k: sum(i["outcome"] == k for i in done) for k in ("passed", "failed", "error")}, "pending": len(items) - len(done),
                                 "by_category": {c: {"k": sum(i["outcome"] == "passed" for i in done if i["category"] == c), "n": sum(i["category"] == c for i in done)} for c in sorted({i["category"] for i in done})},
                                 "same_every_time": all(len(v) == 1 for v in prints.values()) if r["config"]["repetitions"] > 1 and prints else None}
        else:
            s = {**measures.summary(items, r["dataset"]["kind"]), "cost": cost or self.ctx.providers.costs.of(f"eval:{eid}"), "graded_by": "rules"}
        self.db.execute("UPDATE evaluations SET summary_json = ? WHERE id = ?", (dumps(s), eid))

    def list(self, user_id: str, *, kind: str = "", dataset: str = "", limit: int = 100, open_first: bool = False) -> list[dict[str, Any]]:
        self._orphans()
        out = []
        for r in self.db.query("SELECT e.id, (SELECT COUNT(*) FROM evaluation_items i WHERE i.evaluation_id = e.id) AS total, (SELECT COUNT(*) FROM evaluation_items i WHERE i.evaluation_id = e.id AND"
                               " i.status = 'done') AS done FROM evaluations e WHERE e.owner_id = ? AND (?2 = '' OR e.kind = ?2) ORDER BY ?4 AND e.status IN ('completed','cancelled'), e.created_at DESC LIMIT ?3", (user_id, kind, limit, open_first)):
            row = self._row(r["id"])
            if not dataset or row["dataset"].get("id") == dataset:
                out.append({**{k: v for k, v in row.items() if k not in ("environment", "owner_id")}, "progress": {"done": r["done"], "total": r["total"]}})
        return out

    def _read_at(self, sha256: str) -> float | None:
        """When somebody first read single answers of this set, in any evaluation of this installation."""
        t = self.db.scalar("SELECT MIN(answers_read_at) FROM evaluations WHERE json_extract(dataset_json, '$.sha256') = ?", (sha256,))
        return float(t) if t else None

    def read_answers(self, user_id: str, eid: str) -> dict[str, Any]:
        """Show the single answers of a held-out set. From then on, the set is not unseen any more, and that is remembered."""
        r = self.get(user_id, eid, items=False)
        if r["dataset"].get("split") == "held-out" and not r["answers_read_at"]:
            self.db.execute("UPDATE evaluations SET answers_read_at = ? WHERE id = ?", (now(), eid))
            audit(self.db, user_id, "evaluation_answers_read", "evaluation", eid, dataset=r["dataset"]["id"])
        return self.get(user_id, eid)

    def get(self, user_id: str, eid: str, *, items: bool = True) -> dict[str, Any]:
        self._orphans()
        r = self._row(eid)
        if r.pop("owner_id") != user_id:
            raise EvaluationError("evaluation not found", 404)
        rows = self._items(eid) if items else []
        r["closed"] = r["dataset"].get("split") == "held-out" and not r["answers_read_at"]
        if r["closed"]:
            for i in rows:  # the grades are enough for every number; the questions, answers and solutions stay closed
                g = i["result"].get("grade") or {}
                i["result"] = {k: v for k, v in i["result"].items() if k in OPEN_PARTS} | ({"grade": {k: v for k, v in g.items() if k not in ("must_not", "invented", "cited_docs")} | {"invented": bool(g.get("invented"))}} if g else {})
        elif items and r["kind"] == "quality" and (data := datasets.built_in().get(r["dataset"]["id"])) is not None:
            cases = {c["id"]: c for c in data.cases}
            for i in rows:  # what was asked, and what a right answer contains
                c = cases.get(i["case_id"], {})
                i["case"] = {k: c.get(k) for k in ("question", "title", "task", "must", "must_not", "expected_docs", "evidence", "answerability", "notes") if c.get(k)}
        n = self.db.one("SELECT COUNT(*) AS total, SUM(status = 'done') AS done FROM evaluation_items WHERE evaluation_id = ?", (eid,))
        return {**r, "progress": {"done": int((n and n["done"]) or 0), "total": int((n and n["total"]) or 0)}, **({"items": rows} if items else {})}

    def judge(self, user_id: str, eid: str, item_id: int, outcome: str, note: str = "") -> dict[str, Any]:
        """What a person says about one answer. The grade of the rules stays beside it."""
        r = self.get(user_id, eid, items=False)
        if r["kind"] != "quality" or outcome not in ("", "right", "wrong"):
            raise EvaluationError("an answer of a model is right or wrong, or not judged")
        if self.db.execute("UPDATE evaluation_items SET human_outcome = ?, human_note = ? WHERE id = ? AND evaluation_id = ? AND status = 'done'", (outcome, note[:1000], item_id, eid)).rowcount != 1:
            raise EvaluationError("there is no such answer", 404)
        self._summarise(eid, cost=(r["summary"] or {}).get("cost"))  # the record of single requests may be gone after a year; the sum stays
        return self.get(user_id, eid, items=False)

    def delete(self, user_id: str, eid: str) -> None:
        if self.get(user_id, eid, items=False)["status"] in OPEN:
            raise EvaluationError("stop the evaluation first", 409)
        self.db.execute("DELETE FROM evaluations WHERE id = ?", (eid,))
        Store.remove(self.dir / eid)

    def compare(self, user_id: str, a: str, b: str) -> dict[str, Any]:
        one, two = self.get(user_id, a), self.get(user_id, b)
        return {**measures.compare({**one, "summary": one["summary"] or {}}, {**two, "summary": two["summary"] or {}}),
                "a": {k: one[k] for k in ("id", "title", "evidence", "created_at")}, "b": {k: two[k] for k in ("id", "title", "evidence", "created_at")}}

    def report(self, user_id: str, eid: str) -> dict[str, Any]:
        """For keeping and passing on: without the name and address of the provider, which may be private, and without anything of the users."""
        r = self.get(user_id, eid)
        cfg = self.ctx.providers.get_config(r["config"].get("provider_id", ""))
        names = [x for c in self.ctx.providers.list_configs() for x in (c.id, c.display_name) if x] + [str(r["config"][k]) for k in ("provider_id", "provider_name") if r["config"].get(k)]
        paths = {str(m): file_name(str(m)) for m in (r["config"].get("model"), r["config"].get("embedding_model"), (r["config"].get("reranker") or {}).get("by"),
                                                     *(i["result"].get("served_model") for i in r["items"])) if m and file_name(str(m)) != str(m)}

        def clean(t: str) -> str:
            for long, short in paths.items():
                t = t.replace(long, short)
            return without_private_things(t, names)

        config = {k: v for k, v in r["config"].items() if k not in ("provider_id", "provider_name", "agreed", "outside")}
        for k in ("model", "embedding_model"):
            if config.get(k):
                config[k] = file_name(config[k])
        if config.get("reranker"):
            config["reranker"] = {**config["reranker"], "by": clean(str(config["reranker"].get("by") or ""))}
        if cfg is not None and "provider_kind" not in config:  # begun before that was stored
            config |= {"provider_kind": cfg.kind, "provider_locality": cfg.locality, "context_window": self._window(cfg, r["config"].get("model", ""))}
        for i in r["items"]:
            i["result"] = {**i["result"], "error": clean(i["result"].get("error") or "")} | ({"served_model": file_name(str(i["result"]["served_model"]))} if i["result"].get("served_model") else {})
        return {"format": FORMAT, "what": LABELS[r["evidence"]], **{k: r[k] for k in ("kind", "evidence", "dataset", "environment", "status", "summary", "created_at", "finished_at")},
                "title": clean(r["title"]), "reason": clean(r["reason"]), "config": config, "items": [{k: v for k, v in i.items() if k not in ("id", "human_note")} for i in r["items"]]}

    def _window(self, cfg: Any, model: str) -> int | None:
        p = self.ctx.providers.get(cfg.id)
        return p.context_window(model) if p is not None else None

    def table(self, user_id: str, eid: str) -> str:
        """One line per answer, for a spreadsheet."""
        r = self.report(user_id, eid)
        f = io.StringIO()
        w = csv.writer(f)
        columns = ["prompt_tokens", "completion_tokens", "first_token_ms", "ms", "error"]
        w.writerow(["evidence", "dataset", "case", "repetition", "category", "difficulty", "status", "outcome", "handled_well", "human", *columns, "answer"])
        for i in r["items"]:
            x = i["result"]
            well = measures.handled(i) if i["status"] == "done" and r["kind"] == "quality" else i["outcome"] == "passed" if r["kind"] == "app" else ""
            row = [r["evidence"], r["dataset"].get("id"), i["case_id"], i["repetition"], i["category"], i["difficulty"], i["status"], i["outcome"], well, i["human_outcome"], *(x.get(c) for c in columns), x.get("answer", "")]
            w.writerow(["'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v for v in row])  # a spreadsheet would run such a text as a formula
        return f.getvalue()


# What is shown of an answer to a held-out question before somebody decides to read the answers.
OPEN_PARTS = frozenset({"requests", "prompt_tokens", "completion_tokens", "ms", "first_token_ms", "finish_reason", "served_model", "ranking", "reranked", "without_vectors", "error"})
LABELS = {"app": "Deterministic test of the application. No model was involved.", "simulated": "Simulated: the answers come from fixed rules. Says nothing about the quality of any model.",
          "local": "Answers of a real model on the owner's own machines, graded by rules.", "external": "Answers of a real model of an external provider, graded by rules."}
