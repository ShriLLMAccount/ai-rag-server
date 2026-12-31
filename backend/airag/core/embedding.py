"""Which embedder the application uses: the one of the configuration file, or one that an administrator chose in the interface.

Changing it sends nothing. Every project needs new vectors afterwards, and the owner of a project agrees before its text goes to an
embedder outside this computer (``RetrievalService.agree``). Until then its documents are found by keyword.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from ..aio import wait_for
from ..config import RetrievalSettings
from ..db import Database, dumps, loads, now
from ..providers import costs
from ..providers.base import ProviderError, in_words
from ..retrieval.embeddings import Embedder, HashEmbedder, ProviderEmbedder

if TYPE_CHECKING:
    from ..providers.registry import ProviderRegistry

log = logging.getLogger("airag.embedding")
KEY = "embedding"
# Two sentences about one thing and one about another: a model that captures meaning puts the first two closer together.
SAMPLES = ["The cat sleeps on the sofa.", "A kitten is napping on the couch.", "Quarterly revenue rose by four percent."]


@dataclass(frozen=True)
class EmbeddingChoice:
    kind: str = "hash"      # hash: compares words, inside the application | provider | none
    provider: str = ""
    model: str = ""
    revision: str = ""
    doc_prefix: str = ""
    query_prefix: str = ""
    dim: int = 0
    max_chars: int = 6000

    def problem(self) -> str:
        if self.kind not in ("hash", "provider", "none"):
            return "kind must be hash, provider or none"
        if self.kind != "provider":
            return ""
        if not self.provider or not self.model:
            return "choose a provider and enter the name of an embedding model"
        if max(len(self.doc_prefix), len(self.query_prefix), len(self.revision), len(self.model)) > 200:
            return "model, revision and prefixes are limited to 200 characters"
        return "" if self.dim >= 0 and self.max_chars >= 200 else "dim must not be negative, max_chars at least 200"


def configured(r: RetrievalSettings) -> EmbeddingChoice:
    if r.embedder != "openai_compatible":
        return EmbeddingChoice(kind=r.embedder)
    return EmbeddingChoice("provider", r.embedding_provider, r.embedding_model, r.embedding_revision, r.embedding_doc_prefix,
                           r.embedding_query_prefix, r.embedding_dim, r.embedding_max_chars)


def chosen(db: Database) -> EmbeddingChoice | None:
    d = loads(db.scalar("SELECT value_json FROM settings WHERE key = ?", (KEY,)), None)
    if not isinstance(d, dict):
        return None
    try:
        c = EmbeddingChoice(**d)
        return None if c.problem() else c
    except TypeError:  # written by a version with other fields
        log.warning("the stored choice of an embedder cannot be read; the configuration file applies")
        return None


def store(db: Database, choice: EmbeddingChoice | None) -> None:
    if choice is None:
        db.execute("DELETE FROM settings WHERE key = ?", (KEY,))
        return
    db.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET"
               " value_json = excluded.value_json, updated_at = excluded.updated_at", (KEY, dumps(asdict(choice)), now()))


def build(choice: EmbeddingChoice, providers: ProviderRegistry, r: RetrievalSettings) -> Embedder | None:
    if choice.kind == "none":
        return None
    if choice.kind == "hash":
        return HashEmbedder(r.hash_dim)
    if providers.get_config(choice.provider) is None:
        log.warning("embedding provider %s not found; vector search stays off until it exists", choice.provider)
    # The provider and its approvals are looked up at every use.
    return ProviderEmbedder(providers, choice.provider, choice.model, choice.dim, revision=choice.revision,
                            doc_prefix=choice.doc_prefix, query_prefix=choice.query_prefix, max_chars=choice.max_chars)


async def try_out(embedder: Embedder, timeout_s: float = 60.0) -> dict[str, Any]:
    """Embed three sentences of our own (never text of a user) and say what came back."""
    t0 = time.monotonic()
    try:
        with costs.purpose("test"):
            a, b, c = await wait_for(embedder.embed(SAMPLES), timeout=timeout_s)
    except ProviderError as exc:
        return {"ok": False, "error": in_words(exc.code, exc.message[:300])}
    except TimeoutError:
        return {"ok": False, "error": f"no answer within {timeout_s:.0f} s"}
    out: dict[str, Any] = {"ok": True, "dimensions": len(a), "ms": round((time.monotonic() - t0) * 1000)}
    if getattr(embedder, "semantic", False):
        out["related"], out["unrelated"] = round(_cosine(a, b), 3), round(_cosine(a, c), 3)
        if out["related"] <= out["unrelated"]:
            out["warning"] = ("Two sentences about the same thing are not closer to each other than to one about something else. This may not"
                              " be an embedding model, or it needs other prefixes.")
    return out


def _cosine(a: list[float], b: list[float]) -> float:
    n = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / n if n else 0.0
