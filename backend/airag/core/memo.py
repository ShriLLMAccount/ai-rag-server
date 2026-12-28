"""Remember the results of functions of a text, within a limit of memory.

``functools.lru_cache`` counts entries, whatever their size: 16,384 sentences and what was found in them are 23 MB, as many
passages are 645 MB. Here the number of entries depends on the length of the text.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any, TypeVar

R = TypeVar("R")

TEXTS = ((400, 4096), (16_000, 128), (None, 2))  # sentences; the passages of a few questions; a file or a long message in hand
WORDS = ((40, 16_384),)  # what is longer is encoded data or a checksum, and does not come again


def remembered(*tiers: tuple[int | None, int]) -> Callable[[Callable[..., R]], Callable[..., R]]:
    """``tiers``: (longest text, entries), from short to long. What is longer than the last one is worked out each time.

    The first argument is the text; a second text counts too. The results are shared, so they must not be changed."""
    def wrap(f: Callable[..., R]) -> Callable[..., R]:
        (short, brief), *others = [(float("inf") if limit is None else limit, functools.lru_cache(maxsize=entries)(f)) for limit, entries in tiers]

        @functools.wraps(f)
        def call(text: str, *more: Any) -> R:
            n = len(text)
            if more:
                n += sum(len(x) for x in more if isinstance(x, str))
            if n <= short:  # by far the most calls: thousands for one answer
                return brief(text, *more)
            for limit, cache in others:
                if n <= limit:
                    return cache(text, *more)
            return f(text, *more)
        return call
    return wrap
