"""Embedding backends.

* :class:`HashEmbedder` – deterministic feature-hashing vectors over word
  tokens and character trigrams. It is **not semantic**: it captures lexical
  overlap only. It exists so the vector path is exercised offline and in tests,
  and so retrieval works with zero external dependencies. Tests using it are
  labelled "simulated embeddings" and say nothing about semantic quality.
* :class:`ProviderEmbedder` – calls an embeddings endpoint on a configured
  provider (e.g. Ollama ``nomic-embed-text`` or llama.cpp ``--embedding``) and
  is subject to the same privacy routing rules as chat inference.
"""

from __future__ import annotations

import functools
import hashlib
import math
import re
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
        for idx, w in _token_slots(t, dim):
            vec[idx] += w
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else vec


class Embedder(Protocol):
    key: str
    dim: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbedder:
    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self.key = f"hash-v1-{dim}"
        self.semantic = False

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [hash_embed(t, self.dim) for t in texts]


class ProviderEmbedder:
    """Embeddings via a registered provider, evaluated against the *current* provider configuration.

    The provider and its approvals are looked up in the registry on every use, so revoking an approval,
    disabling or deleting the provider stops text from being sent immediately (no restart needed).
    """

    def __init__(self, registry: ProviderRegistry, provider_id: str, model: str, dim: int = 0) -> None:
        self.registry = registry
        self.provider_id = provider_id
        self.model = model
        self.dim = dim
        self.key = f"provider:{provider_id}:{model}"
        self.semantic = True

    def allows(self, classification: str) -> bool:
        cfg = self.registry.get_config(self.provider_id)
        if cfg is None or not cfg.enabled:
            return False
        return privacy.provider_allows(cfg.approved_classifications, cfg.locality, classification)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        cfg = self.registry.get_config(self.provider_id)
        provider = self.registry.get(self.provider_id)
        if cfg is None or provider is None or not cfg.enabled:
            raise ProviderError(ErrorCode.UNAVAILABLE, "embedding provider is missing or disabled",
                                provider_id=self.provider_id)
        out: list[list[float]] = []
        for i in range(0, len(texts), 32):
            out += await provider.embed(texts[i:i + 32], self.model)
        if out and not self.dim:
            self.dim = len(out[0])
        return out


def to_blob(vec: list[float]) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
