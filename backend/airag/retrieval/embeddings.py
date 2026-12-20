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

import hashlib
import math
import re
from typing import Protocol

import numpy as np

_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")


def _split_identifier(tok: str) -> list[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", tok).replace("_", " ").lower().split()
    return parts


def hash_embed(text: str, dim: int = 256) -> list[float]:
    vec = [0.0] * dim
    tokens = _TOKEN.findall(text[:20000])
    feats: list[str] = []
    for t in tokens:
        low = t.lower()
        feats.append("w:" + low)
        sub = _split_identifier(t)
        if len(sub) > 1:
            feats.extend("w:" + s for s in sub)
        if len(low) >= 4:
            feats.extend("g:" + low[i:i + 3] for i in range(len(low) - 2))
    for f in feats:
        h = hashlib.blake2b(f.encode(), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if h[4] & 1 else -1.0
        weight = 1.0 if f.startswith("w:") else 0.5
        vec[idx] += sign * weight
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
    """Embeddings via a provider; the caller enforces privacy routing first."""

    def __init__(self, provider: object, model: str, dim: int = 0) -> None:
        self.provider = provider
        self.model = model
        self.dim = dim
        self.key = f"provider:{getattr(provider, 'id', '?')}:{model}"
        self.semantic = True

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 32):
            out += await self.provider.embed(texts[i:i + 32], self.model)  # type: ignore[attr-defined]
        if out and not self.dim:
            self.dim = len(out[0])
        return out


def to_blob(vec: list[float]) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
