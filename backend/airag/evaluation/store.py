"""The place in which the questions of one data set are asked: a database and an index of its own, the providers of the installation.

So an evaluation cannot get at anybody's documents, and leaves nothing among them. Everything that holds for a normal question (approvals, offline mode,
prices, limits, the record of costs) holds here too, because it is the same chat and the same providers.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

from ..core.chat import ChatService, SendOptions
from ..core.embedding import EmbeddingChoice, build
from ..core.generation import Generation, GenerationRegistry
from ..db import Database, dumps, loads, now
from ..db.migrate import migrate
from ..retrieval.search import Hit
from ..retrieval.service import RetrievalService
from ..workspace.service import WorkspaceService
from .datasets import Dataset

OWNER, PROJECT, READY = "u_evaluation", "p_ev", "ready"


class Remembering(RetrievalService):
    """Keeps the order in which the last search found its documents: the model gets fewer, and joined."""

    found: list[str] = []

    async def search(self, *a: Any, **kw: Any) -> tuple[list[Hit], dict[str, Any]]:
        hits, info = await super().search(*a, **kw)
        self.found = list(dict.fromkeys(h.path for h in hits))
        return hits, info


class Store:
    def __init__(self, ctx: Any, directory: Path, config: dict[str, Any], ref: str) -> None:
        self.ctx, self.dir, self.config = ctx, directory, config
        for d in (directory, directory / "workspaces", directory / "uploads"):
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
        s = ctx.settings
        self.db = Database(directory / "airag.db")
        migrate(self.db)
        embedder = ctx.retrieval.embedder if config.get("embedder") == "installation" else build(EmbeddingChoice(), ctx.providers, s.retrieval)
        self.retrieval = Remembering(self.db, s.retrieval, directory / "uploads", directory / "workspaces")
        self.retrieval.embedder = embedder
        self.retrieval.reranker = ctx.retrieval.reranker if config.get("reranker") else None
        self.generations = GenerationRegistry()
        self.chat = ChatService(self.db, ctx.providers, self.retrieval, self.generations, directory / "uploads", context_token_budget=s.retrieval.context_token_budget,
                                log_prompts=False, max_output_chars=min(200_000, s.chat_max_output_chars))
        self.chat.purpose, self.chat.ref, self.chat.max_cost_usd = "evaluation", ref, config.get("max_cost_usd")

    async def prepare(self, data: Dataset) -> None:
        """Index the documents, once: after an interruption this is not repeated, and with an outside embedder not paid twice."""
        if (self.dir / READY).exists():
            return
        t = now()
        with self.db.tx():
            self.db.execute("INSERT OR IGNORE INTO users(id, username, password_hash, is_admin, created_at, updated_at) VALUES (?,?,'!',0,?,?)", (OWNER, "evaluation", t, t))
            self.db.execute("INSERT OR IGNORE INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES (?,?,'evaluation','public',?,?)",
                            (PROJECT, OWNER, t, t))
        if data.docs:
            ws = WorkspaceService(self.db, _At(self.ctx.settings, self.dir))
            ws.ensure(PROJECT)
            for path, text in data.docs.items():
                await asyncio.to_thread(ws.write, PROJECT, path, text)
            status = self.retrieval.embedding_status(PROJECT)
            if status.get("consent"):  # the person who started the evaluation was told that these invented texts go there
                self.retrieval.agree(PROJECT, status["consent"])
            await self.retrieval.index_project(PROJECT)
            if status.get("outside") and (status := self.retrieval.embedding_status(PROJECT, rebuild=True))["embedded"] < status["documents"]:
                raise RuntimeError(f"only {status['embedded']} of {status['documents']} documents were embedded: {status.get('unusable') or 'see the embedding provider'}")
        (self.dir / READY).touch()

    async def ask(self, case_id: str, question: str, documents: bool) -> Generation:
        cid, t = f"c_{case_id}_{now()}", now()
        self.db.execute("INSERT INTO conversations(id, owner_id, project_id, title, provider_id, model, classification, settings_json, created_at, updated_at)"
                        " VALUES (?,?,?,?,?,?,'public',?,?,?)", (cid, OWNER, PROJECT if documents else None, case_id, self.config["provider_id"], self.config["model"],
                                                                 dumps({"grounding": self.config["grounding"] if documents else "general"}), t, t))
        res = await self.chat.send(OWNER, cid, question, SendOptions(params={k: self.config[k] for k in ("temperature", "max_tokens", "seed") if self.config.get(k) is not None},
                                                                     retrieval_mode=self.config.get("retrieval") or "hybrid", top_k=self.config.get("top_k") or None))
        gen = self.generations.get(res["message_id"])
        assert gen is not None
        return gen

    def answer(self, message_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM messages WHERE id = ?", (message_id,))
        assert r is not None
        return {**{k: r[k] for k in ("content", "status", "error", "provider_id", "model")}, "citations": loads(r["citations_json"], []) or [], "usage": loads(r["usage_json"], {}) or {},
                "routing": loads(r["routing_json"], {}) or {}, "grounding": loads(r["grounding_json"], {}) or {}}

    async def close(self) -> None:
        await self.generations.shutdown()
        await self.chat.aclose()
        self.db.close()

    @staticmethod
    def remove(directory: Path) -> None:
        shutil.rmtree(directory, ignore_errors=True)


class _At:
    """The settings of the installation with the directories of the evaluation."""

    def __init__(self, settings: Any, directory: Path) -> None:
        self._settings, self.workspaces_dir, self.uploads_dir = settings, directory / "workspaces", directory / "uploads"

    def __getattr__(self, name: str) -> Any:
        return getattr(self._settings, name)
