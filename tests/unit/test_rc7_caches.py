"""Caches of functions of a text have a limit in memory, not only in entries. Before, 16,384 whole passages were kept: 645 MB."""

from __future__ import annotations

import gc
import random
import tracemalloc
from collections.abc import Callable
from typing import Any

import pytest

from airag.grounding import quantities as q
from airag.grounding import text as t
from airag.retrieval import embeddings as e

OF_TEXTS: dict[str, Callable[[str], Any]] = {
    "terms": t.terms, "plain_numbers": t.plain_numbers, "numbers": t.numbers, "identifiers": t.identifiers, "names": t.names,
    "clauses": t.clauses, "weekdays": q.weekdays, "quantities": q.quantities, "quantities with a header": lambda x: q.quantities("5", x)}


def kept_after(call: Callable[[int], Any], times: int) -> float:
    """Megabytes that stay when the results have been dropped."""
    gc.collect()
    tracemalloc.start()
    try:
        for i in range(times):
            call(i)
        gc.collect()
        return tracemalloc.get_traced_memory()[0] / 1e6
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("name", OF_TEXTS)
def test_defect_whole_passages_do_not_fill_the_memory(name: str) -> None:
    rnd = random.Random(1)
    words = ["".join(rnd.choices("abcdefghijklmnopqrstuvwxyz", k=7)) for _ in range(2_000)]
    kept = kept_after(lambda i: OF_TEXTS[name](f"{i} " + " ".join(rnd.choices(words, k=500))), 1_000)  # 4 MB of text
    assert kept < (10 if name == "terms" else 2)  # it was 56 and 4 to 5


@pytest.mark.parametrize("name", OF_TEXTS)
def test_defect_very_long_texts_are_let_go(name: str) -> None:
    kept = kept_after(lambda i: OF_TEXTS[name](f"{i} " + "abcdefgh " * 30_000), 12)  # 270 KB each
    assert kept < 3 * 0.27 + 1


def test_defect_long_words_are_not_remembered() -> None:
    """Checksums and encoded data: each is seen once, and one of 2,000 letters took 200 KB."""
    rnd = random.Random(2)
    def word(n: int) -> str:
        return "".join(rnd.choices("abcdefghijklmnopqrstuvwxyz", k=n))
    assert kept_after(lambda _: e.hash_embed(word(2_000)), 60) < 1
    assert kept_after(lambda _: t.stem(word(20_000)), 200) < 1


def test_what_is_asked_again_is_remembered() -> None:
    for text in ("The drain interval is 45 seconds.", "The drain interval is 45 seconds. " * 60, "The drain interval is 45 seconds. " * 1_000):
        assert t.terms(text) is t.terms(text[:5] + text[5:])
    first = [t.terms(f"sentence number {i} of an answer") for i in range(4_000)]
    assert all(t.terms(f"sentence number {i} of an answer") is x for i, x in enumerate(first))


def test_remembering_changes_no_result() -> None:
    for text in ("From Monday to Friday, 9:30 to 17:00, twenty-five MB of drain_interval", "Paid on 3 May 2024. " * 40, "The Pump costs 1,480 pounds. " * 700, ""):
        for f in (t.terms, t.plain_numbers, t.numbers, t.identifiers, t.names, t.clauses, q.weekdays, q.quantities):
            assert f(text) == f(text) == f.__wrapped__(text), f.__name__  # type: ignore[attr-defined]
    assert q.quantities("5", "Length (m)") == q.quantities.__wrapped__("5", "Length (m)") != q.quantities("5")
