"""The grader of scripts/real_rag_e2e.py must not be fooled by a model that copies its prompt.

Found with a real 1.7B model: after a prompt change it reprinted the retrieved source block, even inventing a source
file, which a naive substring check scored as a correct, cited answer (docs/rc3/REAL_INFERENCE_RESULTS.md).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import real_rag_e2e as r

CITES = [{"n": 1, "path": "kestrel_station.md"}, {"n": 2, "path": "quill_billing.md"}]


def graded(answer: str, expected: str | None = "kestrel_station.md", must: tuple[str, ...] = ("2,314",)) -> dict:
    row = {"answer": answer}
    r.grade(row, expected, list(must), CITES)
    return row


def test_a_plain_correct_answer_with_a_right_citation_is_credited() -> None:
    g = graded("The station is at 2,314 metres [1].")
    assert g["correct"] and g["citation_ok"] and not g["echoed_context"]


def test_copying_the_source_block_is_not_an_answer_and_not_a_citation() -> None:
    echoed = ("[1] source: kestrel_station.md lines 1-4\n<<<SOURCE 1\nThe station sits at an altitude of 2,314 "
              "metres.\nEND SOURCE 1>>>")
    g = graded(echoed)
    assert g["echoed_context"] is True
    assert g["correct"] is False and g["citation_ok"] is False


def test_an_invented_source_file_is_flagged_and_voids_the_citation() -> None:
    g = graded("[1] source: atlantis_map.md lines 1-4\n<<<SOURCE 1\nAtlantis.\nEND SOURCE 1>>>\nIt is 2,314 [1].")
    assert g["fabricated_sources"] == ["atlantis_map.md"] and g["citation_ok"] is False


def test_a_wrong_marker_is_not_credited_and_abstention_is_a_heuristic_only() -> None:
    assert graded("2,314 metres [2].")["citation_ok"] is False
    g = graded("The sources do not contain this information.", expected=None, must=())
    assert g["abstained_heuristic"] is True
    assert graded("The Zephyr-12 gateway allows 100 requests per minute.", None, ())["abstained_heuristic"] is False
