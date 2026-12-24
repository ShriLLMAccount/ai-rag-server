"""Examples that a task gives word for word, as tests: ``slug("A b")`` is ``"a-b"`` needs no model to become an assertion.

Only what is certain is taken: a call of one function with literal arguments and a literal result (or an exception of Python), for
a name that the project defines once or that does not exist yet and whose module the task names.
"""

from __future__ import annotations

import ast
import builtins
import re
from collections.abc import Callable
from dataclasses import dataclass

_SPAN = r"(`[^`\n]{1,200}`)"
_IS = re.compile(
    rf"{_SPAN}\s*(?:,?\s*(?:which|it)\s+)?(?:must |should |has to |will |shall )?(?:now |then |still |also )?(?:returns?|gives?|is|be|equals?|results? in|becomes?|yields?|evaluates? to|->|→|=>|==?)\s+(?:be\s+|exactly\s+|now\s+|then\s+)?{_SPAN}"
)
_PLAIN = re.compile(
    r"(?<![\w`.])([A-Za-z_][\w.]*\([^()`\n]{0,120}\))\s*(?:(?:must |should |has to )?(?:now |then |still )?(?:returns?|gives?|is|be|equals?|->|→|=>|==?))\s+(?:be\s+|exactly\s+|now\s+|then\s+)?(-?\d+(?:\.\d+)?(?![\w%])|\"[^\"\n]*\"|'[^'\n]*'|\[[^\]\n]*\]|True|False|None)"
)
_RAISES = re.compile(rf"{_SPAN}\s*(?:must |should |has to |now |then |still )*(?:raises?|throws?)\s+(?:an?\s+)?`?([A-Z]\w*(?:Error|Exception|Interrupt|Iteration))`?")
_DOCTEST = re.compile(r"^\s*>>> (.+)\n(?!\s*>>>)\s*(\S.*)$", re.M)


@dataclass(frozen=True)
class Example:
    call: str
    result: str  # source text of a literal; empty if it raises
    raises: str
    name: str  # of the function


# Two values for one call: one of them is what the program does wrongly at the moment, and code cannot tell which.
_CONTRAST = re.compile(
    r"\b(?:but|instead of|rather than|although|even though|until now|up to now|so far|at the moment|currently|right now|at present|wrong(?:ly)?|incorrect(?:ly)?|expected|only until|must not|should not|shouldn['’]t|not"
    r"|(?:and|it|this|that) (?:must|should|shall|has to|have to|needs? to|ought to))\b",
    re.I,
)


def find(text: str) -> list[Example]:
    """Examples in one requirement, in their order."""
    out: list[Example] = []
    if _CONTRAST.search(re.sub(r"`[^`\n]*`|\"[^\"\n]*\"|'[^'\n]*'", " ", text)):
        return out
    for a, b in [*_IS.findall(text), *_PLAIN.findall(text), *_DOCTEST.findall(text)]:
        call, result = a.strip("` "), b.strip("` ")
        if (name := _called(call)) and _literal(result):
            out.append(Example(call, result, "", name))
    calls = [e.call for e in out]
    out = [e for e in out if len({x.result for x in out if x.call == e.call}) == 1]  # "`f(1)` is `2` and must be `3`"
    for a, exc in _RAISES.findall(text):
        call = a.strip("` ")
        if (name := _called(call)) and isinstance(getattr(builtins, exc, None), type):
            if call in calls:
                return []
            out.append(Example(call, "", exc, name))
    return list(dict.fromkeys(out))


def _called(call: str) -> str:
    """The name of the function if this is one call with literal arguments."""
    try:
        node = ast.parse(call, mode="eval").body
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name | ast.Attribute):
            return ""
        for x in [*node.args, *(k.value for k in node.keywords)]:
            ast.literal_eval(x)
        if any(k.arg is None for k in node.keywords):
            return ""
        return ast.unparse(node.func)
    except (SyntaxError, ValueError, TypeError, MemoryError, RecursionError):
        return ""


def _literal(text: str) -> bool:
    try:
        ast.literal_eval(text)
        return True
    except (SyntaxError, ValueError, TypeError, MemoryError, RecursionError):
        return False


def tests(rows: list[tuple[str, str]], module_of: Callable[[str], str]) -> str:
    """Test functions for ``(key, text)`` of requirements. ``module_of(name)``: the module of a function (or of the class of a
    dotted name), empty if it is not certain. The imports stand inside, so one missing name fails one test, not the file."""
    out = []
    for key, text in rows:
        for n, e in enumerate(find(text), 1):
            first, _, rest = e.name.partition(".")
            module = module_of(e.name)
            if not module:
                continue
            last = module.rsplit(".", 1)[-1]
            if first == last and rest:  # prices.discounted(...)
                where = f"from {module.rpartition('.')[0]} import {last}" if "." in module else f"import {last}"
            else:
                where = f"from {module} import {first}"
            body = (
                f"    try:\n        {e.call}\n    except {e.raises}:\n        return\n    raise AssertionError({f'{e.raises} was not raised'!r})"
                if e.raises
                else f"    assert {e.call} == {e.result}"
                if e.result not in ("True", "False", "None")
                else f"    assert {e.call} is {e.result}"
            )
            out.append(f"def test_{key.lower()}_example_{n}():\n    {where}\n\n{body}\n")
    return "\n\n".join(out)
