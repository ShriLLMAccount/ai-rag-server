"""Offline guard on the RC3 "Tideline" retrieval dataset (hash embeddings only; no model, no network).

Floors sit below the measured offline values (docs/rc3/SEMANTIC_RETRIEVAL_EVALUATION.md). Semantic quality is NOT
asserted here: it needs a real embedding model and is measured by running scripts/eval_retrieval_semantic.py with
``--embed-url`` (results archived under docs/rc3/results/). The dynamic scenarios (edit, delete, other project) are
asserted for the offline configuration because they test the index lifecycle, not embedding quality.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import eval_retrieval_semantic as ev


@pytest.fixture(scope="module")
def result() -> dict:
    args = argparse.Namespace(datasets=["tideline"], embed_url="", embed_model="", embed_key_env="", doc_prefix="",
                              query_prefix="", revision="", embed_pid=0, out=None)
    return asyncio.run(ev.run(args))["datasets"]["tideline"]


def test_dataset_covers_every_required_query_category(result: dict) -> None:
    cats = set(result["configs"]["keyword (FTS5/BM25)"]["by_category_success@3"])
    assert {"exact keyword", "synonyms / paraphrase", "conceptual terminology", "natural-language description",
            "configuration lookup", "cross-file relationship", "code symbol identification", "citation accuracy",
            "unrelated documents"} <= cats
    assert result["queries"] >= 30


def test_offline_ranking_floors(result: dict) -> None:
    kw = result["configs"]["keyword (FTS5/BM25)"]
    hy = result["configs"]["hash-hybrid (RC2 default)"]
    assert kw["success@3"] >= 0.90 and kw["mrr"] >= 0.85, kw["misses@5"]
    assert hy["success@3"] >= 0.90 and hy["mrr"] >= 0.85, hy["misses@5"]


def test_keyword_search_returns_nothing_for_unanswerable_queries(result: dict) -> None:
    assert result["configs"]["keyword (FTS5/BM25)"]["empty_on_irrelevant"] == 1.0
    assert result["configs"]["keyword (FTS5/BM25)"]["exclusion@3"] == 1.0


def test_modified_and_deleted_files_and_project_isolation(result: dict) -> None:
    d = result["dynamic_hash"]
    assert d["modified_file_found_by_new_content"] is True
    assert d["old_content_gone_after_edit"] is True
    assert d["deleted_file_no_longer_returned"] is True
    assert d["project_isolation_leaks"] == 0
    assert d["other_project_finds_its_own_document"] is True


def test_index_footprint_is_small(result: dict) -> None:
    assert result["index_hash"]["chunks"] >= 20 and result["index_hash"]["vector_bytes"] < 200_000
