"""Embedding backends.

* :class:`HashEmbedder` – deterministic feature-hashing vectors over word
  tokens and character trigrams. It is **not semantic**: it captures lexical
  overlap only. It exists so the vector path is exercised offline and in tests,
  and so retrieval works with zero external dependencies. Tests using it are
  labelled "simulated embeddings" and say nothing about semantic quality.
* :class:`ProviderEmbedder` – calls an embeddings endpoint on a configured
  provider (e.g. Ollama ``nomic-embed-text`` or llama.cpp ``--embedding``) and
  is subject to the same privacy routing rules as chat inference. These are the
  genuinely semantic embeddings; they are optional and never loaded in-process.

Vectors from different models, revisions, prefixes or dimensions are not comparable. Every embedder therefore carries
an :class:`EmbeddingProfile` whose fingerprint is part of the key under which vectors are stored; the retrieval service
only compares vectors stored under the key of the embedder currently in use.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import math
import re
import time
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlsplit

import numpy as np

from .. import privacy
from ..aio import wait_for
from ..providers import costs
from ..providers.base import ErrorCode, ProviderConfig, ProviderError, Withdrawn

if TYPE_CHECKING:
    from ..providers.registry import ProviderRegistry

_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")


def _split_identifier(tok: str) -> list[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", tok).replace("_", " ").lower().split()
    return parts


@functools.lru_cache(maxsize=8192)
def _token_slots(tok: str, dim: int) -> tuple[tuple[int, float], ...]:
    """(vector index, signed weight) contributions of one token, in the order they are accumulated.

    Memoised: identifiers and words repeat heavily in a corpus, and hashing/splitting them dominated indexing
    time (about 70 % of a full index). The result is a pure function of (token, dim).
    """
    low = tok.lower()
    feats: list[str] = ["w:" + low]
    sub = _split_identifier(tok)
    if len(sub) > 1:
        feats.extend("w:" + s for s in sub)
    if len(low) >= 4:
        feats.extend("g:" + low[i:i + 3] for i in range(len(low) - 2))
    out = []
    for f in feats:
        h = hashlib.blake2b(f.encode(), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if h[4] & 1 else -1.0
        out.append((idx, sign * (1.0 if f.startswith("w:") else 0.5)))
    return tuple(out)


def hash_embed(text: str, dim: int = 256) -> list[float]:
    vec = [0.0] * dim
    for t in _TOKEN.findall(text[:20000]):
        # Longer than 40 is encoded data or a checksum: it does not come again, and remembering it would cost up to 180 KB each.
        for idx, w in (_token_slots(t, dim) if len(t) <= 40 else _token_slots.__wrapped__(t, dim)):
            vec[idx] += w
    a = np.asarray(vec)
    norm = math.sqrt(float(a @ a))  # exact: every value is a multiple of 0.5
    return (a / norm).tolist() if norm else vec


# Bump when the way chunk text is composed for embedding changes ("path\nsymbol\ntext"): old vectors are then stale.
INDEX_FORMAT = 2


class EmbeddingConsistencyError(Exception):
    """Vectors that must not be mixed with the stored ones (dimension or shape changed under one key)."""


@dataclass(frozen=True)
class EmbeddingProfile:
    """Everything that makes two vectors comparable (or not).

    ``fingerprint()`` covers provider, model, revision, normalisation, prefixes, the truncation limit, the text
    composition format and the *declared* dimensions. The observed dimensions (``dim``) are recorded and enforced
    separately because they are only known after the first response.
    """

    provider: str
    model: str
    revision: str = ""
    expected_dim: int = 0       # declared by the operator (0 = unknown)
    dim: int = 0                # observed
    normalization: str = "l2"   # applied to stored vectors when they are loaded for search
    doc_prefix: str = ""
    query_prefix: str = ""
    max_chars: int = 6000
    index_format: int = INDEX_FORMAT
    semantic: bool = True
    settings: str = ""          # settings of the provider that change its vectors

    def fingerprint(self) -> str:
        raw = json.dumps([self.provider, self.model, self.revision, self.expected_dim, self.normalization,
                          self.doc_prefix, self.query_prefix, self.max_chars, self.index_format,
                          *([self.settings] if self.settings else [])], ensure_ascii=True)
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def key(self) -> str:
        return f"{f'emb:{self.provider}:{self.model}'[:187]}:{self.fingerprint()}"

    def describe(self) -> dict[str, object]:
        d: dict[str, object] = dict(asdict(self))
        d["fingerprint"] = self.fingerprint()
        return d


class Embedder(Protocol):
    key: str
    dim: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        # The key is unchanged from RC1/RC2 so an existing hash index is not rebuilt on upgrade.
        self.key = f"hash-v1-{dim}"
        self.semantic = False
        self.profile = EmbeddingProfile(provider="builtin", model="hash-v1", expected_dim=dim, dim=dim,
                                        semantic=False)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # Pure CPU work: in a thread, so indexing a large file does not freeze every other request.
        return await asyncio.to_thread(lambda: [hash_embed(t, self.dim) for t in texts])

    async def embed_query(self, text: str) -> list[float]:
        return hash_embed(text, self.dim)


def validate_vectors(vectors: list[list[float]], expected: int, dim_hint: int, provider_id: str) -> int:
    """Check a batch of provider vectors and return their dimension. Raises ``ProviderError`` on anything unusable.

    Remote systems are not trusted: ragged or empty vectors, non-finite numbers and a dimension that differs from
    the declared or previously seen one are refused instead of being stored.
    """
    if not vectors:
        return dim_hint
    dims = {len(v) for v in vectors}
    if len(dims) != 1 or 0 in dims:
        raise ProviderError(ErrorCode.INTERNAL, f"the embedder returned vectors of inconsistent sizes {sorted(dims)}",
                            provider_id=provider_id)
    dim = dims.pop()
    for v in vectors:
        if not all(abs(x) < 3e38 for x in v):  # they are stored with 32 bits; false for "not a number" as well
            raise ProviderError(ErrorCode.INTERNAL, "the embedder returned non-finite numbers", provider_id=provider_id)
    if not any(any(v) for v in vectors):
        raise ProviderError(ErrorCode.INTERNAL, "the embedder returned only zeros", provider_id=provider_id)
    if expected and dim != expected:
        raise ProviderError(ErrorCode.INTERNAL, f"the embedder returned {dim} dimensions but {expected} were"
                            " declared (retrieval.embedding_dim); refusing to store incompatible vectors",
                            provider_id=provider_id)
    if dim_hint and dim != dim_hint:
        raise ProviderError(ErrorCode.INTERNAL, f"the embedder now returns {dim} dimensions, earlier {dim_hint}; the"
                            " model behind this provider changed - rebuild the index", provider_id=provider_id)
    return dim


# A question waits this long for its vector. Then keyword search answers alone: it is there at once.
QUESTION_TIMEOUT_S = 10.0


class ProviderEmbedder:
    """Embeddings via a registered provider, evaluated against the *current* provider configuration.

    The provider and its approvals are looked up in the registry on every use, so revoking an approval,
    disabling or deleting the provider stops text from being sent immediately (no restart needed).
    """

    batch = 32  # texts per request; whoever embeds more asks before each batch whether they may still be sent

    def __init__(self, registry: ProviderRegistry, provider_id: str, model: str, dim: int = 0, *,
                 revision: str = "", doc_prefix: str = "", query_prefix: str = "", max_chars: int = 6000) -> None:
        self.registry = registry
        self.provider_id = provider_id
        self.model = model
        self.dim = dim
        self._base = EmbeddingProfile(provider=provider_id, model=model, revision=revision, expected_dim=dim,
                                      doc_prefix=doc_prefix, query_prefix=query_prefix, max_chars=max_chars)
        self.semantic = True

    @property
    def profile(self) -> EmbeddingProfile:
        cfg = self.registry.get_config(self.provider_id)
        more = {k: cfg.config[k] for k in ("embedding_dimensions", "embedding_task_type") if cfg.config.get(k)} if cfg else {}
        return replace(self._base, dim=self.dim, settings=json.dumps(more, sort_keys=True) if more else "")

    @property
    def key(self) -> str:
        return self.profile.key()

    @property
    def key_before(self) -> str:
        """The key that versions before 0.1.0rc8 gave to the same model."""
        return self._base.key()

    def _config(self) -> ProviderConfig | None:
        cfg = self.registry.get_config(self.provider_id)
        return cfg if cfg is not None and cfg.enabled else None

    def allows(self, classification: str) -> bool:
        cfg = self._config()
        return cfg is not None and privacy.provider_allows(cfg.approved_classifications, cfg.locality, classification)

    def unusable(self) -> str:
        """Why nothing can be embedded at present, whatever the text ('' if it can)."""
        cfg = self._config()
        if cfg is None:
            return f"the embedding provider {self.provider_id!r} is missing or switched off"
        if why := self.registry.no_connection(cfg):
            return why
        if costs.rule_of(cfg) == "undecided":
            return costs.UNDECIDED
        return f"it is stopped: {why}" if (why := self.registry.stopped(cfg)) else ""

    def destination(self) -> dict[str, str]:
        """Where text goes that is embedded now. ``address`` is empty for a server on this computer."""
        cfg = self.registry.get_config(self.provider_id)
        if cfg is None:
            return {"provider": self.provider_id, "name": self.provider_id, "place": "", "host": "", "address": ""}
        outside = cfg.locality != "local"
        return {"provider": cfg.id, "name": cfg.display_name or cfg.id, "place": cfg.locality,
                "host": urlsplit(cfg.base_url).hostname or "" if cfg.base_url else "",
                "address": (cfg.base_url or cfg.kind) if outside else ""}

    def _note(self, started: float, error: ProviderError | None = None) -> None:
        self.registry.record_result(self.provider_id, error is None, error=error, model=self.model, subject="embeddings",
                                    latency_ms=(time.monotonic() - started) * 1000)

    async def _embed(self, texts: list[str], prefix: str) -> list[list[float]]:
        limit = self._base.max_chars
        prepared = [prefix + t[:limit] for t in texts]
        out: list[list[float]] = []
        dim = 0  # one answer, one size; whether it is the size of the stored vectors is checked where they are stored
        for i in range(0, len(prepared), self.batch):
            part = prepared[i:i + self.batch]
            cfg = self._config()
            provider = self.registry.get(self.provider_id) if cfg else None
            if cfg is None or provider is None:
                raise ProviderError(ErrorCode.UNAVAILABLE, "embedding provider is missing or disabled",
                                    provider_id=self.provider_id)
            daily = cfg.config.get("daily_request_limit")
            if daily and self.registry.usage_today(cfg.id)["requests"] >= int(daily):
                raise ProviderError(ErrorCode.RATE_LIMITED, "the daily request limit set for this provider is reached",
                                    provider_id=self.provider_id, retryable=False)
            t0 = time.monotonic()
            try:
                batch = await provider.embed(part, self.model)
                if len(batch) != len(part):
                    raise ProviderError(ErrorCode.INTERNAL, "embedding count mismatch", provider_id=self.provider_id)
                dim = validate_vectors(batch, self._base.expected_dim, dim, self.provider_id)
            except Withdrawn:
                raise  # says nothing about the provider
            except ProviderError as exc:
                self._note(t0, exc)
                raise
            self._note(t0)
            out += batch
        self.dim = dim or self.dim
        return out

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Document-side embeddings (the document prefix, if any, is applied)."""
        return await self._embed(texts, self._base.doc_prefix)

    async def embed_query(self, text: str) -> list[float]:
        """Query-side embedding (the query prefix, if any, is applied).

        A question must not wait for a computer that has just failed several times: keyword search answers at once."""
        a = self.registry.avail(self.provider_id)
        if max(a.circuit_open_until, a.embeddings_open_until) > time.time():
            raise ProviderError(ErrorCode.UNAVAILABLE, "it failed several times in a row and is tried again in a moment",
                                provider_id=self.provider_id)
        t0 = time.monotonic()
        try:
            return (await wait_for(self._embed([text], self._base.query_prefix), timeout=QUESTION_TIMEOUT_S))[0]
        except TimeoutError:
            slow = ProviderError(ErrorCode.TIMEOUT, f"no vector for the question within {QUESTION_TIMEOUT_S:.0f} s", provider_id=self.provider_id)
            self._note(t0, slow)
            raise slow from None


def to_blob(vec: list[float]) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
