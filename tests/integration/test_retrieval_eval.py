"""Retrieval quality guard on the synthetic FleetDesk corpus (offline: hash embeddings, i.e. lexical only).

The floors sit just below the measured values (docs/audit/RETRIEVAL_EVALUATION.md) so a regression in chunking,
query building, ranking or citation lines is caught. They do NOT assert semantic quality: the "conceptual" category
(queries sharing no words with the answer) needs a real embedding model and is deliberately not asserted.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import eval_retrieval

from airag.retrieval.search import fts_query


@pytest.fixture(scope="module")
def result() -> dict:
    return eval_retrieval.evaluate()


def test_keyword_and_hybrid_ranking_floors(result: dict) -> None:
    kw, hy = result["modes"]["keyword"], result["modes"]["hybrid"]
    assert kw["success@1"] >= 0.80 and kw["mrr"] >= 0.84, kw
    assert hy["success@1"] >= 0.80 and hy["mrr"] >= 0.84, hy
    assert hy["success@3"] >= 0.88


def test_citations_point_at_the_chunk_containing_the_named_line(result: dict) -> None:
    for mode in ("keyword", "vector", "hybrid"):
        assert result["modes"][mode]["line_accuracy"] >= 0.95, mode


def test_unrelated_documents_are_not_returned_for_topical_queries(result: dict) -> None:
    for mode in ("keyword", "vector", "hybrid"):
        assert result["modes"][mode]["exclusion"] == 1.0, mode


def test_keyword_search_returns_nothing_for_an_irrelevant_query(result: dict) -> None:
    assert result["modes"]["keyword"]["empty_on_irrelevant"] == 1.0


def test_query_builder_adds_identifier_joins_and_stays_quoted() -> None:
    q = fts_query("smtp host setting")
    assert '"smtp_host"' in q and '"smtphost"' in q and '"host_setting"' in q
    q = fts_query("send with retry")
    assert '"send_with_retry"' in q and '"sendwithretry"' in q  # across a stop word
    q = fts_query('x" OR NEAR(a b) *')
    assert all(re.fullmatch(r'"[^"]+"\*?', part.strip()) for part in q.split(" OR "))  # "word" or "beginning"*
    assert fts_query("   ") == "" and fts_query("a") == ""


def test_query_builder_is_bounded() -> None:
    q = fts_query(" ".join(f"word{i}" for i in range(200)))
    assert len(q.split(" OR ")) <= 24 + 16
