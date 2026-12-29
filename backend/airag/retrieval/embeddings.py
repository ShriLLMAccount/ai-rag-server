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
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Protocol

import numpy as np

from .. import privacy
from ..providers.base import ErrorCode, ProviderError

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

    def fingerprint(self) -> str:
        raw = json.dumps([self.provider, self.model, self.revision, self.expected_dim, self.normalization,
                          self.doc_prefix, self.query_prefix, self.max_chars, self.index_format], ensure_ascii=True)
        return hashlib.sha256(raw.encode()).hexdigest()[:12]

    def key(self) -> str:
        return f"emb:{self.provider}:{self.model}:{self.fingerprint()}"[:200]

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
        if not all(math.isfinite(x) for x in v):
            raise ProviderError(ErrorCode.INTERNAL, "the embedder returned non-finite numbers", provider_id=provider_id)
    if expected and dim != expected:
        raise ProviderError(ErrorCode.INTERNAL, f"the embedder returned {dim} dimensions but {expected} were"
                            " declared (retrieval.embedding_dim); refusing to store incompatible vectors",
                            provider_id=provider_id)
    if dim_hint and dim != dim_hint:
        raise ProviderError(ErrorCode.INTERNAL, f"the embedder now returns {dim} dimensions, earlier {dim_hint}; the"
                            " model behind this provider changed - rebuild the index", provider_id=provider_id)
    return dim


class ProviderEmbedder:
    """Embeddings via a registered provider, evaluated against the *current* provider configuration.

    The provider and its approvals are looked up in the registry on every use, so revoking an approval,
    disabling or deleting the provider stops text from being sent immediately (no restart needed).
    """

    def __init__(self, registry: ProviderRegistry, provider_id: str, model: str, dim: int = 0, *,
                 revision: str = "", doc_prefix: str = "", query_prefix: str = "", max_chars: int = 6000) -> None:
        self.registry = registry
        self.provider_id = provider_id
        self.model = model
        self.dim = dim
        self._base = EmbeddingProfile(provider=provider_id, model=model, revision=revision, expected_dim=dim,
                                      doc_prefix=doc_prefix, query_prefix=query_prefix, max_chars=max_chars)
        self.key = self._base.key()
        self.semantic = True

    @property
    def profile(self) -> EmbeddingProfile:
        return EmbeddingProfile(**{**asdict(self._base), "dim": self.dim})

    def allows(self, classification: str) -> bool:
        cfg = self.registry.get_config(self.provider_id)
        if cfg is None or not cfg.enabled:
            return False
        return privacy.provider_allows(cfg.approved_classifications, cfg.locality, classification)

    async def _embed(self, texts: list[str], prefix: str) -> list[list[float]]:
        cfg = self.registry.get_config(self.provider_id)
        provider = self.registry.get(self.provider_id)
        if cfg is None or provider is None or not cfg.enabled:
            raise ProviderError(ErrorCode.UNAVAILABLE, "embedding provider is missing or disabled",
                                provider_id=self.provider_id)
        limit = self._base.max_chars
        prepared = [prefix + t[:limit] for t in texts]
        out: list[list[float]] = []
        for i in range(0, len(prepared), 32):
            part = prepared[i:i + 32]
            batch = await provider.embed(part, self.model)
            if len(batch) != len(part):
                raise ProviderError(ErrorCode.INTERNAL, "embedding count mismatch", provider_id=self.provider_id)
            self.dim = validate_vectors(batch, self._base.expected_dim, self.dim, self.provider_id)
            out += batch
        return out

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Document-side embeddings (the document prefix, if any, is applied)."""
        return await self._embed(texts, self._base.doc_prefix)

    async def embed_query(self, text: str) -> list[float]:
        """Query-side embedding (the query prefix, if any, is applied)."""
        return (await self._embed([text], self._base.query_prefix))[0]


def to_blob(vec: list[float]) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
