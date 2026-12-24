"""How much work a task gets. Chosen from what can be counted, changed by a person at any time, never beyond the limits of the run.

A strategy saves or spends requests to a model. It changes no approval, no privacy rule and no limit, and it never changes what is
called verified: a quick run simply ends with more points that nobody has verified, and says so.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

NAMES = {
    "auto": "chosen for the task",
    "quick": "quick: one step, tests only from examples in the task",
    "standard": "standard: tests are written from the task before the change",
    "thorough": "thorough: also a plan, and a last look at everything that no test shows",
}
SWITCH = ("auto", "always", "never")
QUICK_REPAIRS = 1


@dataclass(frozen=True)
class Facts:
    """Counted before the first request to a model."""

    kind: str
    behaviour: int  # requirements that a test can show
    others: int  # documentation, tests, restrictions, compatibility
    chars: int  # of the task and the specification
    files_named: int  # existing files that the task names
    examples: int  # literal examples that can be turned into tests
    python: bool  # tests can be written before the change


def recommend(f: Facts) -> tuple[str, list[str]]:
    """The strategy and why, in words for the page."""
    if f.kind in ("docs", "review"):
        return "quick", ["no behaviour changes, so there is nothing a test could show"]
    if f.kind == "tests":
        return "quick", ["the task is to write tests; tests about them would show little"]
    why = []
    if f.behaviour > 12:
        why.append(f"{f.behaviour} requirements about behaviour")
    if f.chars > 5000:
        why.append("a long description")
    if f.files_named > 4:
        why.append(f"{f.files_named} files are named")
    if why:
        return "thorough", why
    if f.behaviour <= 1 and f.examples and f.chars < 500:
        return "quick", ["one requirement with an example that can be tested as it is"]
    if not f.behaviour:
        return "quick", ["no requirement about behaviour was found"]
    return "standard", [f"{f.behaviour} requirement(s) about behaviour"]


def decide(asked: str, plan: str, tests: str, f: Facts) -> dict[str, Any]:
    """Everything that is stored with the run. ``plan`` and ``tests``: auto, always or never."""
    name, why = recommend(f)
    chosen = {"asked": asked, "recommended": name, "why": why, "name": name if asked == "auto" else asked, "changes": []}
    return {**chosen, **effects(chosen["name"], plan, tests, f)}


def effects(name: str, plan: str, tests: str, f: Facts) -> dict[str, Any]:
    several = f.behaviour > 12 or f.files_named > 4 or f.chars > 5000
    code = f.kind not in ("docs", "tests", "review")
    return {
        "plan": plan == "always" or plan == "auto" and (name == "thorough" or name == "standard" and several),
        # "examples": only what the application can take from the task word for word, without a request to a model
        "tests": "none"
        if tests == "never" or not code or not f.python
        else "examples"
        if name == "quick" and tests != "always"
        else "written",
        "inspect": name == "thorough",
        "second_try": name == "thorough",  # ask once more for requirements without a test
        "repairs": QUICK_REPAIRS if name == "quick" else None,  # None: the limit of the run
    }


def describe(strategy: dict[str, Any], *, author: bool | None = None) -> str:
    """What this run really does, not what the name stands for. ``author``: whether the plan has a step for tests from the task, None if the
    steps are not decided yet."""
    tests = strategy.get("tests", "none") if author is not False else "none"
    parts = [
        *(["a model plans the steps"] if strategy.get("plan") else []),
        {
            "written": "tests are written from the task before the change",
            "examples": "examples in the task become tests; no model is asked for others",
            "none": "no tests are written from the task",
        }[tests],
        *(["a last look at what no test shows"] if strategy.get("inspect") else []),
        *([f"at most {n} correction(s) for each step"] if (n := strategy.get("repairs")) is not None else []),
    ]
    return f"{strategy.get('name', '')}: {'; '.join(parts)}"


def raise_to(strategy: dict[str, Any], why: str, at: float) -> dict[str, Any] | None:
    """More work after a failure, if a person did not choose the strategy. The caller has checked the limits. The name stays, because what
    a name promises for the beginning (a plan, tests written before the change) is not made up for."""
    if strategy.get("asked") != "auto" or strategy.get("name") not in ("quick", "standard"):
        return None
    if strategy.get("repairs") is not None:
        to, new = "more corrections are allowed", {"repairs": None}
    elif not strategy.get("inspect"):
        to, new = "a last look at what no test shows is added", {"inspect": True}
    else:
        return None
    return {**strategy, **new, "changes": [*strategy.get("changes", []), {"to": to, "why": why, "at": at}]}
