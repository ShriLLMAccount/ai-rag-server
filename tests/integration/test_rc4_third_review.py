"""Regression tests for the defects the third RC4 review found outside the grounding rules.

See docs/rc4/INDEPENDENT_REVIEW.md, third review. The grounding rules have tests/unit/test_grounding_facts.py, the browser
tests/e2e/grounding_walk.cjs.
"""

from __future__ import annotations

import base64
import random
import time

import pytest

from airag.core.chat import _TextCache
from airag.core.redaction import redact_key_parts, redact_start


def key(lines: int, rnd: random.Random) -> list[str]:
    body = [base64.b64encode(rnd.randbytes(48)).decode() for _ in range(lines)]
    begin, end = (f"-----{x} PRIVATE KEY-----" for x in ("BEGIN", "END"))  # in parts: the secret scan reads this file, too
    return [begin, *body, end]


@pytest.mark.parametrize("lines", [26, 50])
@pytest.mark.parametrize("keys", [1, 8, 20])
def test_the_visible_start_of_a_file_with_keys_never_shows_one(lines: int, keys: int) -> None:
    """Redaction shortens the text. What moved up from behind the cut could be a key without its end, which was shown."""
    rnd = random.Random(1)
    blocks = [key(lines, rnd) for _ in range(keys)]
    text = "Hosts\n" + "".join(f"host{i}\n" + "\n".join(b) + "\n" for i, b in enumerate(blocks)) + "The window is Sunday.\n" * 400
    secret = [x for b in blocks for x in b]
    for wanted in range(500, 40_000, 1700):
        shown, complete = redact_start(text, wanted)
        assert not [x for x in secret if x in shown]
        assert len(shown) == wanted or (complete and shown.endswith("The window is Sunday.\n"))


def test_reading_only_the_start_stays_fast() -> None:
    text = "An ordinary line of a log file with words 1234.\n" * 100_000
    t0 = time.monotonic()
    shown, complete = redact_start(text, 20_000)
    assert (shown, complete) == (text[:20_000], False)
    assert time.monotonic() - t0 < 0.5


def test_a_cached_attachment_is_read_again_for_a_larger_window() -> None:
    cache = _TextCache()
    cache.put("a", "short because the keys are gone", False, 50_000)
    assert cache.get("a", 60_000) is None
    cache.put("a", "all of it", True, 9)
    assert cache.get("a", 60_000) == ("all of it", 9)
    assert cache.get("a", 3) == ("all", 9)
    assert cache.get("b", 1) is None


@pytest.mark.parametrize(("before", "after"), [("", ""), ("# ", ""), ('    "', '\\n"'), ("// ", ""), ("> ", ""), (" * ", ""),
                                               ("'", "' +"), ('  "', '",')])
def test_pieces_of_a_key_in_an_old_index_are_removed_in_any_notation(before: str, after: str) -> None:
    lines = [before + x + after for x in key(50, random.Random(2))]
    text = "\n".join(lines)
    for start in range(0, len(text) - 1800, 700):
        shown = redact_key_parts(text[start:start + 1800])
        assert sum(x[len(before):len(before) + 64] in shown for x in lines[1:-1]) == 0


def test_a_key_on_one_line_and_ordinary_long_words_next_to_it() -> None:
    joined = "\\n".join(key(50, random.Random(3)))
    assert not [x for x in joined.split("\\n")[1:-1] if x in redact_key_parts('{"private_key": "' + joined[:1700])]
    text = "sha256 of the files:\n" + "\n".join(f"{'ab12' * 16}  file{i}.txt" for i in range(5)) + "\nSee https://example.invalid/" + "a" * 70
    assert redact_key_parts(text) == text
