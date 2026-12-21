"""The memoised hash embedder must stay bit-identical to the original algorithm.

Indexes store vectors under the key ``hash-v1-<dim>``; if the function ever changed its output, old vectors and new
query vectors would silently disagree. ``_reference_hash_embed`` is the unoptimised baseline implementation.
"""

from __future__ import annotations

import hashlib
import math
import random
import re
from pathlib import Path

import pytest

from airag.retrieval.embeddings import hash_embed

_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")


def _split(tok: str) -> list[str]:
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", tok).replace("_", " ").lower().split()


def _reference_hash_embed(text: str, dim: int = 256) -> list[float]:
    vec = [0.0] * dim
    feats: list[str] = []
    for t in _TOKEN.findall(text[:20000]):
        low = t.lower()
        feats.append("w:" + low)
        sub = _split(t)
        if len(sub) > 1:
            feats.extend("w:" + s for s in sub)
        if len(low) >= 4:
            feats.extend("g:" + low[i:i + 3] for i in range(len(low) - 2))
    for f in feats:
        h = hashlib.blake2b(f.encode(), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if h[4] & 1 else -1.0
        vec[idx] += sign * (1.0 if f.startswith("w:") else 0.5)
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else vec


def _corpus() -> list[str]:
    root = Path(__file__).resolve().parents[2]
    texts = [p.read_text(errors="ignore")[:6000] for p in sorted((root / "backend").rglob("*.py"))[:40]]
    rnd = random.Random(11)
    texts += ["".join(rnd.choice("abcXYZ_ 09\n\tÉé-") for _ in range(rnd.randint(0, 500))) for _ in range(60)]
    texts += ["", "   ", "camelCaseIdentifier snake_case_name HTTPServer2Go x", "é" * 50]
    return texts


@pytest.mark.parametrize("dim", [16, 256])
def test_memoised_embedding_equals_the_reference_algorithm(dim: int) -> None:
    for t in _corpus():
        assert hash_embed(t, dim) == _reference_hash_embed(t, dim)


def test_repeated_calls_are_stable_across_cache_hits() -> None:
    t = "def parse_config(self): return parseConfigValue(x)"
    first = hash_embed(t)
    assert hash_embed(t) == first == _reference_hash_embed(t)
