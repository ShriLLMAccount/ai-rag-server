"""What the simulated provider says in the mode ``demo``: enough to show every step of the application without a model, without a network and without costs.

It is not intelligent and never pretends to be. The questions of the sample project have prepared answers, one of them wrong on purpose. For any other question about
documents it repeats the sentence of the shown passages that shares the most words with the question. As a coding agent it plays one prepared piece of work: the known defect of the sample project (``airag/sample``). Everything else that happens is real:
the search, the check of an answer against its sources, the approvals, the sandbox, the tests, the record.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from ..sample import files, questions
from .base import ChatRequest

LABEL = "Simulated"
_SOURCE = re.compile(r'^<source number="(\d{1,3})"([^>\n]*)>\n(.*?)\n</source>', re.MULTILINE | re.DOTALL)
_ROLES = {"You plan software changes": "planner", "You write acceptance tests": "acceptance", "You check whether a finished change": "evaluator", "You are a careful programmer": "programmer",
          "You write tests": "tests", "You write documentation": "documentation"}
_TEST = """<<<FILE tests/{file}
import unittest

from ferrydesk.fares import load_fares, total


class {name}(unittest.TestCase):
{body}
FILE>>>"""
_TESTS = {
    "acceptance": _TEST.format(file="test_group_from_ten.py", name="GroupFromTen", body="    def test_r1_exactly_ten_get_the_discount(self) -> None:\n"
                               "        self.assertEqual(total([30] * 10, 0, load_fares()), 106.25)"),
    "tests": "SUMMARY: Simulated tests, prepared in advance: the size below the limit, the limit itself, and bicycles.\n" + _TEST.format(
        file="test_group_sizes.py", name="GroupSizes", body="    def test_nine_pay_the_full_price(self) -> None:\n        self.assertEqual(total([30] * 9, 0, load_fares()), 112.5)\n\n"
        "    def test_bicycles_have_no_discount(self) -> None:\n        fares = load_fares()\n"
        "        self.assertEqual(total([30] * 10, 2, fares) - total([30] * 10, 0, fares), 2 * fares[\"bicycle\"])\n\n"
        "    def test_ten_get_the_discount(self) -> None:\n        self.assertEqual(total([30] * 10, 0, load_fares()), 106.25)"),
}


def respond(req: ChatRequest, text_of: Callable[[object], str], otherwise: Callable[[], str]) -> str:
    system = text_of(req.messages[0]["content"]) if req.messages and req.messages[0].get("role") == "system" else ""
    last = next((text_of(m["content"]) for m in reversed(req.messages) if m.get("role") == "user"), "")
    role = next((r for words, r in _ROLES.items() if system.startswith(words)), "")
    if role:
        return _agent(role, system, "\n".join(text_of(m["content"]) for m in req.messages[1:]))
    if sources := _SOURCE.findall(last):
        return _from_sources(sources, last.rpartition("\n\nQuestion: ")[2], as_json='"quote"' in system + last)
    return otherwise() + "\n\nThis is the demonstration: it repeats sentences of documents and plays one prepared task. Choose a real model for everything else."


def _statements(where: str, text: str) -> list[tuple[str, str]]:
    """What a person would call a statement, with the paragraph around it: sentences, points of a list, rows of a table, settings; of a program its
    descriptions and comments."""
    if re.search(r"\.py\b", where):
        return [(x, x) for d in [*re.findall(r'"""(.+?)"""', text, re.DOTALL), *re.findall(r"#\s*(.+)", text)] if len(x := " ".join(d.split())) > 8]
    out: list[tuple[str, str]] = []
    heading = ""
    for block in re.split(r"\n\s*\n", text):
        around = f"{heading} {' '.join(block.split())}"
        for part in re.split(r"\n(?=\s*(?:[-*|#\[]|\d+\.\s|\w+\s*=))", block):
            if (flat := " ".join(part.split())).startswith("#"):
                heading = around = flat.strip("# ")
                continue
            out += [(s, around) for s in re.split(r"(?<=[.!?])\s+(?=[A-Z`*])", flat) if len(s) > 8 and not re.fullmatch(r"[|:\s-]+", s)]
    return out


def _from_sources(sources: list[tuple[str, str, str]], question: str, *, as_json: bool) -> str:
    """For a question of the sample project the prepared answer, if its source is among the passages. Else the statement that shares most with the
    question, by the same rule that can order passages; at least two of its words must stand there or around it."""
    from ..retrieval.reranking import word_hits, word_scores  # only here: the search knows the providers

    question = question.split("\n")[0]
    said = [(n, *x) for n, where, text in sources for x in _statements(where, text)]
    prepared = next((q["demo"] for q in questions()["questions"] if q.get("demo") and q["ask"] == question.strip()), "")
    quotes: list[str] = []
    for m in re.finditer(r"([^{}]*)\{(.+?)\}", prepared):  # each part of the answer with the file it comes from
        there = [(word_hits(m[1], s), n, s) for n, s, _ in said if any(n == k and m[2] in where for k, where, _ in sources)]
        if not there:
            break
        _, n, quote = max(there, key=lambda x: x[0])
        quotes.append(quote)
        prepared = prepared.replace(f"{{{m[2]}}}", f"[{n}]")
    if quotes and "{" not in prepared:
        return json.dumps({"quote": quotes[0], "answer": prepared}, ensure_ascii=False) if as_json else prepared
    own, around = word_scores(question, [s for _, s, _ in said]), word_scores(question, [a for _, _, a in said])
    found = [(own[i] + 0.5 * around[i], -i) for i, (_, s, a) in enumerate(said) if own[i] and word_hits(question, f"{s} {a}") >= min(2, word_hits(question, question))]
    if not found:
        return json.dumps({"quote": "", "answer": "The documents do not say this."}) if as_json else "The documents do not say this."
    n, sentence, _ = said[-max(found)[1]]
    plain = re.sub(r"^[*\-]\s+", "", sentence)
    if plain.startswith("|"):
        plain = ": ".join(c.strip() for c in plain.strip("| ").split("|"))
    return json.dumps({"quote": sentence, "answer": f"{plain} [{n}]"}, ensure_ascii=False) if as_json else f"{plain} [{n}]"


def _agent(role: str, system: str, asked: str) -> str:
    task = questions()["agent"]
    path, old, new = task["file"], task["find"], task["replace"]
    wanted = re.search(r"^## Task\n(.*?)(?=\n## |\Z)", asked, re.MULTILINE | re.DOTALL)  # not the files: they speak of groups as well
    if not wanted or not all(w in wanted[1].lower() for w in ("group", "discount")) or path not in asked:
        return json.dumps({"tool": "report_blocker", "arguments": {"problem": "Simulated: the demonstration knows only one task, the group discount of the sample project. "
                                                                              "Choose a real model for others."}})
    if role == "planner":
        return json.dumps({"understanding": "Simulated plan, prepared in advance. The price of a booking compares the size of the group with > instead of >=, so a group of exactly the smallest size gets no discount.",
                           "steps": [{"title": "Give the discount from the first size that counts", "description": f"In {path}, total() must reduce the tickets when the group has at least group_from people.",
                                      "kind": "code", "files": [path], "covers": ["R1"], "depends_on": []}],
                           "assumptions": ["The number in config/desk.toml is right, because docs/fares.md says the same."], "questions": []})
    line = next(x for x in files()[path].split("\n") if old in x)
    if role == "evaluator":
        return json.dumps({"points": [{"requirement": r, "verdict": "done", "file": path, "line": line.replace(old, new).strip(), "reason": "Simulated: the comparison includes the smallest group."}
                                      for r in dict.fromkeys(re.findall(r"\bR\d+\b", asked))][:10] or [{"requirement": "R1", "verdict": "unclear", "reason": "Simulated."}]})
    if role in ("acceptance", "tests"):
        return _TESTS[role]
    if role == "documentation":
        known, gone = "docs/known-issues.md", "* The desk of a group of exactly ten reported a price without discount. Not examined yet.\n"
        return f"SUMMARY: Simulated change, prepared in advance: the corrected defect is no longer a known issue.\n<<<FILE {known}\n{files()[known].replace(gone, '').rstrip()}\nFILE>>>"
    summary = "SUMMARY: Simulated change, prepared in advance: a group of exactly the smallest size gets the discount.\n"
    if "complete new text of the file" in system:
        return f"{summary}<<<FILE {path}\n{files()[path].replace(old, new).rstrip()}\nFILE>>>"
    return f"{summary}<<<EDIT {path}\n<<<<<<< SEARCH\n{line}\n=======\n{line.replace(old, new)}\n>>>>>>> REPLACE\nEDIT>>>"
