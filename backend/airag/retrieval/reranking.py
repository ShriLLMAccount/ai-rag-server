"""Optional second look at the passages that a search has found: put them into a better order before the first ones are kept.

Off by default. It is a slot of its own, independent of the model that answers and of the embedding model. Two ways:

* ``words``: built in. How many of the important words of the question a passage contains, and how close together. No model, no request.
* ``provider``: a reranking model of a server on this computer (``POST /v1/rerank``, as llama.cpp, vLLM and others offer it). Only providers on this computer can be
  chosen: the question and the best passages of a project go there for every question, and nobody has agreed that they leave it for that.

A search never fails because of it. If the order cannot be improved (switched off, not approved, too slow, broken), the order of the search stays, and the answer says why.
What it brings was measured in docs/rc9/EMBEDDING_AND_RERANKING.md; it is not always better.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Protocol

from .. import privacy
from ..aio import wait_for
from ..db import Database, dumps, loads, now
from ..providers import costs
from ..providers.base import ErrorCode, ProviderError, in_words
from .search import _FTS_TOKEN, _STOP, Hit, _forms

if TYPE_CHECKING:
    from ..providers.registry import ProviderRegistry

log = logging.getLogger(__name__)
KEY = "reranking"
FAILURES, PAUSE_S = 3, 60.0


@dataclass(frozen=True)
class RerankChoice:
    kind: str = "none"  # none | words | provider
    provider: str = ""
    model: str = ""
    passages: int = 12       # how many are looked at again
    max_chars: int = 2000    # of each passage
    timeout_s: float = 20.0  # then the order of the search is used

    def problem(self) -> str:
        if self.kind not in ("none", "words", "provider"):
            return "kind must be none, words or provider"
        if not 2 <= self.passages <= 40 or not 200 <= self.max_chars <= 20_000 or not 1 <= self.timeout_s <= 120:
            return "between 2 and 40 passages, 200 to 20000 characters of each, 1 to 120 seconds"
        if self.kind == "provider" and not (self.provider and self.model):
            return "choose a provider and enter the name of a reranking model"
        return ""


class Reranker(Protocol):
    choice: RerankChoice
    name: str

    def forbidden(self, classification: str) -> str: ...
    async def score(self, question: str, passages: list[str]) -> list[float]: ...


class WordReranker:
    """Coverage and closeness of the words of a question. The weights were chosen before anything was measured, and not changed afterwards."""

    def __init__(self, choice: RerankChoice) -> None:
        self.choice, self.name = choice, "built-in (words and their distance)"

    def forbidden(self, classification: str) -> str:
        return ""

    async def score(self, question: str, passages: list[str]) -> list[float]:
        return word_scores(question, passages)


def _wanted(question: str) -> dict[str, set[str]]:
    return {w: set(_forms(w)) for w in _FTS_TOKEN.findall(question.lower()) if len(w) > 1 and w not in _STOP}


def word_hits(question: str, text: str) -> int:
    """How many different important words of the question the text contains."""
    there = set(_FTS_TOKEN.findall(text.lower()))
    return sum(not forms.isdisjoint(there) for forms in _wanted(question).values())


def word_scores(question: str, passages: list[str]) -> list[float]:
    wanted = _wanted(question)
    if not wanted:
        return [0.0] * len(passages)
    places: list[dict[str, list[int]]] = []
    for text in passages:
        tokens = [part for t in _FTS_TOKEN.findall(text.lower()) for part in dict.fromkeys((t, *t.split("_"))) if part]
        at: dict[str, list[int]] = {}
        for i, t in enumerate(tokens):
            for w, forms in wanted.items():
                if t in forms:
                    at.setdefault(w, []).append(i)
        places.append(at)
    n = len(passages)
    weight = {w: math.log(1 + n / (1 + sum(w in p for p in places))) for w in wanted}  # a word that is everywhere says little
    total = sum(weight.values())
    return [sum(weight[w] for w in p) / total + 0.5 * _closeness(p) * len(p) / len(wanted) for p in places]


def _closeness(at: dict[str, list[int]]) -> float:
    """1 if the words that occur stand next to each other somewhere, less the further apart they are."""
    if len(at) < 2:
        return 0.0
    line = sorted((i, w) for w, found in at.items() for i in found)
    best, left, count = math.inf, 0, dict.fromkeys(at, 0)
    missing = len(at)
    for i, w in line:
        count[w] += 1
        missing -= count[w] == 1
        while not missing:
            j, first = line[left]
            best = min(best, i - j + 1)
            count[first] -= 1
            missing += count[first] == 0
            left += 1
    return float(len(at) / max(best, len(at)))


class ProviderReranker:
    """A reranking model. The provider, its approvals and offline mode are looked up at every use."""

    def __init__(self, registry: ProviderRegistry, choice: RerankChoice) -> None:
        self.registry, self.choice = registry, choice
        self.failures, self.pause_until = 0, 0.0

    @property
    def name(self) -> str:
        cfg = self.registry.get_config(self.choice.provider)
        return f"{self.choice.model} ({cfg.display_name or cfg.id if cfg else self.choice.provider})"

    def unusable(self) -> str:
        """Why it cannot be used at present, whatever the text is."""
        cfg = self.registry.get_config(self.choice.provider)
        if cfg is None or not cfg.enabled:
            return "its provider is missing or switched off"
        if cfg.locality != "local":
            return "its provider is not on this computer any more"
        return self.registry.no_connection(cfg)

    def forbidden(self, classification: str) -> str:
        if why := self.unusable():
            return why
        cfg = self.registry.get_config(self.choice.provider)
        assert cfg is not None
        if not privacy.provider_allows(cfg.approved_classifications, cfg.locality, classification):
            return f"its provider is not approved for {classification} data"
        return "it failed several times in a row and is tried again in a moment" if self.pause_until > time.monotonic() else ""

    async def score(self, question: str, passages: list[str]) -> list[float]:
        p, c = self.registry.get(self.choice.provider), self.choice
        rerank = getattr(p, "rerank", None)
        if rerank is None:
            raise ProviderError(ErrorCode.BAD_REQUEST, "this kind of provider offers no reranking", provider_id=c.provider)
        t0, error = time.monotonic(), None
        try:
            with costs.purpose("reranking"):
                scores: list[float] = await wait_for(rerank(question, passages, c.model), timeout=c.timeout_s)
        except TimeoutError:
            error = ProviderError(ErrorCode.TIMEOUT, f"no order within {c.timeout_s:.0f} s", provider_id=c.provider)
        except ProviderError as exc:
            error = exc
        self.registry.record_result(c.provider, error is None, error=error, model=c.model, subject="reranking", latency_ms=(time.monotonic() - t0) * 1000)
        if error is not None:
            self.failures += 1
            if self.failures >= FAILURES:
                self.failures, self.pause_until = 0, time.monotonic() + PAUSE_S
            raise error
        self.failures = 0
        return scores


async def reorder(reranker: Reranker, question: str, hits: list[Hit], classification: str) -> tuple[list[Hit], dict[str, Any]]:
    """The same passages in the order of the reranker, and what is to be said about it. Whatever goes wrong, nothing is lost."""
    c = reranker.choice
    if len(hits) < 2:
        return hits, {}
    first, rest = hits[:c.passages], hits[c.passages:]
    strictest = privacy.most_restrictive([classification, *(h.classification for h in first)])
    if why := reranker.forbidden(strictest):
        return hits, {"rerank_skipped": why}
    t0 = time.monotonic()
    try:
        scores = await reranker.score(question[:4000], [(f"{h.title}\n" if h.title and h.title not in h.text[:200] else "") + h.text[:c.max_chars] for h in first])
    except ProviderError as exc:
        return hits, {"rerank_skipped": in_words(exc.code, exc.message[:200])}
    if len(scores) != len(first) or not all(math.isfinite(s) for s in scores):
        return hits, {"rerank_skipped": "its answer did not fit the passages"}
    order = sorted(range(len(first)), key=lambda i: -scores[i])  # equal ones keep their place
    for i in order:
        first[i].sources["reranking"] = round(scores[i], 5)
    return [first[i] for i in order] + rest, {"reranked": {"by": reranker.name, "passages": len(first), "moved": sum(i != j for i, j in enumerate(order)),
                                                          "ms": round((time.monotonic() - t0) * 1000, 1)}}


# -- the choice of the administrator -------------------------------------------------------------------------------------------------------
def chosen(db: Database) -> RerankChoice:
    d = loads(db.scalar("SELECT value_json FROM settings WHERE key = ?", (KEY,)), None)
    try:
        c = RerankChoice(**d) if isinstance(d, dict) else RerankChoice()
    except TypeError:  # written by a version with other fields
        log.warning("the stored choice of a reranker cannot be read; none is used")
        return RerankChoice()
    return RerankChoice() if c.problem() else c


def store(db: Database, choice: RerankChoice) -> None:
    db.execute("INSERT INTO settings(key, value_json, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,"
               " updated_at = excluded.updated_at", (KEY, dumps(asdict(choice)), now()))


def build(choice: RerankChoice, providers: ProviderRegistry) -> Reranker | None:
    if choice.kind == "words":
        return WordReranker(choice)
    return ProviderReranker(providers, choice) if choice.kind == "provider" else None


SAMPLE = ("Who leads the night shift?", ["The main pump runs at 1450 revolutions per minute.", "The night shift begins at 22:00 and is led by Ilse Varga.",
                                         "Tomatoes and beans grow behind the workshop."])


async def try_out(reranker: Reranker) -> dict[str, Any]:
    """Three invented sentences, never text of a user."""
    t0 = time.monotonic()
    try:
        if isinstance(reranker, ProviderReranker) and (why := reranker.unusable()):
            return {"ok": False, "error": why}
        scores = await reranker.score(*SAMPLE)
    except ProviderError as exc:
        return {"ok": False, "error": in_words(exc.code, exc.message[:300])}
    ms = round((time.monotonic() - t0) * 1000)
    out: dict[str, Any] = {"ok": True, "ms": ms, "scores": [round(s, 4) for s in scores]}
    if max(scores) != scores[1]:
        out["warning"] = "The sentence with the answer did not come first. This may not be a reranking model, or the server was not started for it."
    return out
