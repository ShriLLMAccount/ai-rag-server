"""Prompt assembly, citation markers, cancellation helper and block-wise redaction (RC4)."""

from __future__ import annotations

import asyncio
import time

import pytest

from airag.core.prompt import Attachment, build_prompt
from airag.core.redaction import redact
from airag.grounding.markers import find_markers, strip_markers
from airag.providers.base import (
    ErrorCode,
    GenerationParams,
    ProviderError,
    StreamEvent,
    or_cancelled,
    stream_until_cancelled,
)
from airag.retrieval.search import Hit


def _hit(i: int, text: str = "The heron count is 12. " * 20) -> Hit:
    return Hit(i, f"d{i}", "p", f"doc{i}.md", f"{i} {text}", 1, 9, "", "text", "private", 1.0)


def _build(**kw):
    args = {"system": "Be brief.", "history": [], "question": "How many herons?", "attachments": [], "hits": [],
            "window": 4096, "params": GenerationParams(max_tokens=256), "vision": False, "context_budget": 3000,
            "load": lambda files, vision, max_chars: [Attachment(f["filename"], text=f["text"]) for f in files]}
    return build_prompt(**{**args, **kw})


def _msg(role: str, content: str, **kw) -> dict:
    return {"role": role, "content": content, "citations": [], "attachments": [], **kw}


def test_roles_alternate_and_start_with_the_user_even_after_failed_or_trimmed_turns() -> None:
    hist = [_msg("assistant", "orphan answer"), _msg("user", "first"), _msg("user", "second (first one failed)"),
            _msg("assistant", "reply"), _msg("user", "unanswered")]
    roles = [m["role"] for m in _build(history=hist).messages]
    assert roles == ["system", "user", "assistant", "user"]
    last = _build(history=hist).messages[-1]["content"]
    assert "unanswered" in last and last.endswith("How many herons?")


def test_sources_leave_room_for_history_and_history_keeps_the_newest_messages() -> None:
    hist = [_msg("user" if i % 2 == 0 else "assistant", f"turn {i} " + "x" * 600) for i in range(40)]
    p = _build(history=hist, hits=[_hit(i, "word " * 300) for i in range(12)])
    text = "\n".join(m["content"] for m in p.messages)
    assert p.citations and "turn 39" in text and "turn 0 " not in text
    assert p.info["history_omitted"] > 0
    assert sum(len(m["content"]) for m in p.messages) / 4 + 256 < 4096


def test_no_room_for_sources_is_said_instead_of_passed_over() -> None:
    p = _build(window=512, hits=[_hit(1)], question="q " * 300)
    assert p.citations == [] and any("sources were left out" in n for n in p.info["notes"])


def test_an_assisted_question_with_sources_ends_with_what_to_do_not_with_the_sources() -> None:
    """Small models continue what stands last: without this line they began by copying a source block."""
    last = _build(grounding="assisted", hits=[_hit(1)]).messages[-1]["content"]
    assert last.index("</source>") < last.index("Question: How many herons?") < last.index("Do not repeat the sources.")
    assert "sentence" not in last[last.index("How many herons?"):]  # no limit on the length: code is asked for as well
    with_file = _build(grounding="assisted", attachments=[{"filename": "a.txt", "text": "Twelve herons."}]).messages[-1]["content"]
    assert "Do not repeat the sources." in str(with_file)
    # Nothing to copy, nothing to say.
    assert _build(grounding="assisted").messages[-1]["content"] == "How many herons?"
    assert "Do not repeat" not in _build(grounding="general", hits=[_hit(1)]).messages[-1]["content"]


def test_attachment_budget_is_shared_and_shortening_is_visible_to_model_and_user() -> None:
    files = [{"filename": "small.txt", "text": "tiny"}, {"filename": "big.txt", "text": "B" * 60_000}]
    p = _build(attachments=files)
    text = p.messages[-1]["content"][1]["text"]
    assert "tiny" in text and "[truncated:" in text and "small.txt" in text
    assert any("big.txt was truncated" in n for n in p.info["notes"])
    assert "big.txt was truncated" in p.messages[-1]["content"][0]["text"]


@pytest.mark.parametrize(("text", "numbers"), [
    ("Noon [1].", [(1,)]), ("Both [1, 2] and [3][4].", [(1, 2), (3,), (4,)]), ("Range [1-3].", [(1, 2, 3)]),
    ("[Source 2] says", [(2,)]), ("`a[1]` and x[2] and ```\nq[3] [4]\n```", []), ("[link](http://x)", []),
    ("[1](http://example.invalid)", []), ("bad [n] and [citation needed]", [(), ()]), ("[2024]", [()]),
])
def test_marker_parsing(text, numbers) -> None:
    assert [m.numbers for m in find_markers(text)] == numbers


def test_strip_markers_keeps_code_and_punctuation() -> None:
    assert strip_markers("It is 12 [1], maybe [2][3]. Use `row[1]`.") == "It is 12, maybe. Use `row[1]`."


@pytest.mark.parametrize("bad", [{"max_tokens": "x"}, {"max_tokens": None}, {"temperature": True},
                                 {"temperature": float("nan")}, {"top_p": "1"}, {"seed": []}])
def test_parameters_that_are_not_numbers_are_refused(bad) -> None:
    with pytest.raises(ValueError):
        GenerationParams.from_dict(bad)


def test_long_texts_are_redacted_like_short_ones() -> None:
    lines = [f"row {i} is harmless" for i in range(30_000)]
    lines[12_000] = "password:"
    lines[12_001] = "  hunter2hunter2"
    lines[25_000] = "token = " + "ghp_" + "a1B2" * 10
    text = "\n".join(lines)
    out, n = redact(text)
    assert n == 2 and "hunter2" not in out and "ghp_" not in out
    assert out.count("\n") == text.count("\n") and out.split("\n")[29_999] == lines[29_999]


async def test_cancel_closes_a_stream_that_is_still_waiting_for_its_first_token() -> None:
    closed = asyncio.Event()

    async def slow():
        try:
            await asyncio.sleep(30)
            yield StreamEvent("delta", "late")
        finally:
            closed.set()

    cancel = asyncio.Event()
    asyncio.get_running_loop().call_later(0.05, cancel.set)
    t0 = time.monotonic()
    with pytest.raises(ProviderError) as e:
        async for _ in stream_until_cancelled(slow(), cancel):
            pass
    assert e.value.code == ErrorCode.CANCELLED and closed.is_set() and time.monotonic() - t0 < 2


async def test_relay_passes_events_and_provider_errors_through() -> None:
    async def events():
        yield StreamEvent("delta", "a")
        yield StreamEvent("delta", "b")
        raise ProviderError(ErrorCode.UNAVAILABLE, "gone", started_output=True)

    got = []
    with pytest.raises(ProviderError, match="gone"):
        async for ev in stream_until_cancelled(events(), asyncio.Event()):
            got.append(ev.text)
    assert got == ["a", "b"]


async def test_or_cancelled_returns_results_and_stops_on_outer_cancellation() -> None:
    async def value():
        return 7

    assert await or_cancelled(value(), asyncio.Event()) == 7
    inner_stopped = asyncio.Event()

    async def forever():
        try:
            await asyncio.sleep(60)
        finally:
            inner_stopped.set()

    task = asyncio.create_task(or_cancelled(forever(), asyncio.Event()))
    await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert inner_stopped.is_set()
