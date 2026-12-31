"""CLAUDE-002, -004 and -005. Demonstrates EXISTING FAILURES of RC9; exit 1 means that they are present.

    PYTHONPATH=backend python review/rc10a/repro/delta/names_and_provider.py
"""
import json
import sys

from airag.grounding.evidence import build_sources
from airag.grounding.verify import Verifier
from airag.providers.openai_compatible import _map_status

QUAY = "The quay stops when the wind is stronger than 17 metres per second. Tickets cost 9 euros. The ferry is called Marlin."
DAIRY = "The dairy sells gouda, brie and feta. It opens at 9:00."
RESTAURANT = "The restaurant at the quay stops when the wind is stronger than 17 metres per second"
bad = 0


def supported(source: str, question: str, answer: str) -> bool:
    got = Verifier(question, build_sources([{"n": 1, "text": source, "path": "a.md", "title": "", "symbol": ""}])).check(answer + " [1].")
    return all(c.status == "supported" for c in got.claims)


def expect(finding: str, text: str, got: object, wanted: object) -> None:
    global bad
    bad += got != wanted
    print("ok    " if got == wanted else "DEFECT", finding, text, "->", got)


print("No source mentions a restaurant, so nothing about one may be called supported:")
for q in ("What is the name of the restaurant at the quay?", "What's the restaurant at the quay's name?", "Which name does the restaurant at the quay have?",
          "What name does the restaurant at the quay have?", "Tell me the restaurant's name", "Who runs the restaurant at the quay?"):
    expect("CLAUDE-002", q, supported(QUAY, q, RESTAURANT), False)
print("Right answers:")
for s, q, a in ((DAIRY, "What are the names of the cheeses?", "The dairy sells the cheeses gouda, brie and feta"), (DAIRY, "What are the names of the cheeses?", "The dairy sells the cheeses gouda and brie"),
                ("The dairy sells gouda. It opens at 9:00.", "What is the name of the cheese?", "Cheese: gouda, sold by the dairy")):
    expect("CLAUDE-004", a, supported(s, q, a), True)
print("A request that is too long is no spending limit:")
for body in ({"message": "Invalid tool call", "code": "tool_use_failed", "failed_generation": "return 'blocked_api_access'"}, {"message": "blocked", "code": "blocked_api_access"}):
    e = _map_status(400, json.dumps({"error": body}), "p")
    expect("CLAUDE-005", body["code"], "spending limit" in e.message, body["code"] == "blocked_api_access")
sys.exit(bool(bad))
