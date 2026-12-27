"""What a model may ask for, and how its answer is read.

A model answers with text. It can contain requests for one of the ``TOOLS`` and proposed changes; nothing else has an effect.
Three spellings are understood, because models differ in what they manage:

* ``<<<CALL read_file {"path": "src/a.py"}>>>``
* a JSON object ``{"tool": "read_file", "arguments": {"path": "src/a.py"}}`` (also what native tool calls are turned into)
* change blocks: ``<<<FILE path … FILE>>>``, ``<<<EDIT path … EDIT>>>`` with search/replace parts, ``<<<DELETE path>>>``

Reading is tolerant, checking is not: every call is validated against its schema, and what is wrong is returned as a sentence
that can be sent back to the model. No answer is ever evaluated as code.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..workspace.patches import Edit, EditBlock, change_blocks

MAX_ANSWER_CHARS = 600_000
MAX_CALLS = 12


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: dict[str, dict[str, Any]]
    required: tuple[str, ...] = ()
    kind: str = "read"  # read: answered by the application; propose, command, end: decided elsewhere

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": self.args,
            "required": list(self.required),
            "additionalProperties": False,
        }


def _s(description: str, maximum: int = 400) -> dict[str, Any]:
    return {"type": "string", "description": description, "maxLength": maximum}


_LINE = {"type": "integer", "minimum": 1, "maximum": 10_000_000}
_CHANGE = {
    "type": "object",
    "properties": {
        "path": _s("file, relative to the project", 500),
        "action": {"type": "string", "enum": ["create", "replace", "edit", "delete"]},
        "content": {
            "type": "string",
            "description": "complete new text (create, replace)",
            "maxLength": MAX_ANSWER_CHARS,
        },
        "edits": {
            "type": "array",
            "maxItems": 60,
            "items": {
                "type": "object",
                "properties": {
                    "find": {"type": "string", "maxLength": 60_000},
                    "replace": {"type": "string", "maxLength": 60_000},
                },
                "required": ["find", "replace"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["path", "action"],
    "additionalProperties": False,
}

TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool("list_files", "List the files below a directory.", {"path": _s("directory, empty for all")}),
        Tool(
            "read_file",
            "Read a file or a range of its lines.",
            {"path": _s("file"), "start_line": _LINE, "end_line": _LINE},
            ("path",),
        ),
        Tool(
            "search_text",
            "Find lines that contain a text, in all files or below a path.",
            {"query": _s("text to find, not a pattern"), "path": _s("file or directory")},
            ("query",),
        ),
        Tool(
            "find_symbol", "Find where a function, class or constant is defined.", {"name": _s("its name")}, ("name",)
        ),
        Tool("find_references", "Find where a name is used.", {"name": _s("the name")}, ("name",)),
        Tool("read_docs", "Search the project's documentation.", {"query": _s("what you want to know")}, ("query",)),
        Tool(
            "read_spec",
            "Read a section of the specification.",
            {"section": _s("its title"), "part": {"type": "integer", "minimum": 1, "description": "of a long section"}},
            ("section",),
        ),
        Tool(
            "read_test_result",
            "Read more of the last test output.",
            {"test": _s("part of a test name; empty for the end")},
        ),
        Tool(
            "propose_changes",
            "Propose changes to files. A person reviews them before anything is written.",
            {
                "summary": _s("what you changed and why", 2000),
                "changes": {"type": "array", "minItems": 1, "maxItems": 60, "items": _CHANGE},
            },
            ("changes",),
            "propose",
        ),
        Tool(
            "request_command",
            "Ask for a command to be run in the sandbox. A person decides.",
            {"command": _s("the command", 2000), "reason": _s("why it is needed", 1000)},
            ("command",),
            "command",
        ),
        Tool(
            "report_blocker",
            "Say that you cannot continue, and what you need. Use this instead of guessing.",
            {
                "problem": _s("what is missing or contradictory", 2000),
                "question": _s("your question to the user", 1000),
            },
            ("problem",),
            "end",
        ),
        Tool(
            "report_done",
            "Say that this step needs no change to any file.",
            {"summary": _s("why nothing has to be changed", 2000)},
            ("summary",),
            "end",
        ),
        Tool(
            "report_wrong_test",
            "Say that a test demands something that contradicts the task. The test is then compared with the task again.",
            {"test": _s("name of the test"), "reason": _s("which words of the task it contradicts", 1000)},
            ("test", "reason"),
            "end",
        ),
    )
}


@dataclass
class Call:
    tool: str
    args: dict[str, Any]


@dataclass
class Answer:
    calls: list[Call] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    text: str = ""  # what is left: explanations, never acted on
    errors: list[str] = field(default_factory=list)
    truncated: bool = False
    unfinished: bool = False  # the text ends inside of a file that was not given completely before
    recovered: list[str] = field(default_factory=list)  # deviations from the format that were understood anyway

    @property
    def usable(self) -> bool:
        return bool(self.calls or self.changes) and not self.truncated


# ---- checking a value against a schema -----------------------------------------------------------------------------
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def check(value: Any, schema: dict[str, Any], where: str = "") -> list[str]:
    """Problems of ``value``; empty if it follows ``schema``. Supports what the schemas in this package use."""
    kind = schema.get("type")
    label = where or "the value"
    if kind and (not isinstance(value, _TYPES[kind]) or (kind in ("integer", "number") and isinstance(value, bool))):
        return [f"{label} must be {'an' if kind[0] in 'aeio' else 'a'} {kind}"]
    out: list[str] = []
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{label} must be one of {', '.join(map(str, schema['enum']))}")
    if isinstance(value, str) and len(value) > schema.get("maxLength", 10**9):
        out.append(f"{label} is longer than {schema['maxLength']} characters")
    if isinstance(value, int | float) and not isinstance(value, bool):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            out.append(f"{label} is out of range")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 10**6):
            out.append(
                f"{label} has {len(value)} entries; allowed are {schema.get('minItems', 0)} to {schema.get('maxItems')}"
            )
        for i, v in enumerate(value[: schema.get("maxItems", 1000)]):
            out += check(v, schema.get("items", {}), f"{label}[{i}]")
            if len(out) > 8:
                break
    if isinstance(value, dict) and "properties" in schema:
        props = schema["properties"]
        out += [f"{where + '.' if where else ''}{k} is missing" for k in schema.get("required", []) if k not in value]
        if schema.get("additionalProperties") is False:
            out += [
                f"{where + '.' if where else ''}{k} is not a known field" for k in list(value)[:20] if k not in props
            ]
        for k, v in value.items():
            if k in props:
                out += check(v, props[k], f"{where + '.' if where else ''}{k}")
    return out[:10]


# ---- reading JSON out of text --------------------------------------------------------------------------------------
_THINK = re.compile(r"^\s*(?:<think>.*?</think>|<\|channel>thought.*?<channel\|>)\s*", re.S)
# A comma before a closing bracket, but not inside a string: strings are matched first and stay as they are.
_TRAILING_COMMA = re.compile(r'"(?:[^"\\]|\\.)*+(?:"|\Z)|,(\s*+[}\]])', re.S)
_ASKS = re.compile(r"<<<[ \t]*(?:FILE|EDIT|DELETE|CALL)\b|<{5,9}[ \t]*SEARCH\b")


REPEATED = 1500  # characters at the end of an answer that are looked at for a loop


def repeats(text: str) -> bool:
    """Does an answer end in a loop: the same lines six times or more, over a length that no useful text has? Small and strongly
    compressed models do that until the limit of the answer is reached."""
    tail = text[-REPEATED:]
    if len(tail) < REPEATED or not re.search(r"\w", tail):
        return False
    fail, k = [0] * len(tail), 0  # length of the longest beginning that is also an end
    for i in range(1, len(tail)):
        while k and tail[i] != tail[k]:
            k = fail[k - 1]
        k += tail[i] == tail[k]
        fail[i] = k
    return len(tail) - fail[-1] <= REPEATED // 6


def strip_thinking(text: str) -> str:
    """Without the reasoning part that some models put before the answer. An unfinished one leaves nothing."""
    t = _THINK.sub("", text, count=1)
    if t.lstrip().startswith("<think>"):
        return ""
    head, sep, rest = t.partition("</think>")  # servers that swallow the opening tag
    if not sep or change_blocks(head)[2]:  # the second: the tag stands inside a file that is being written
        return t
    return rest if not _ASKS.search(head) or _ASKS.search(rest) else t  # a draft does not count if an answer follows


# Somebody says that they cannot do it. "The value cannot exceed 100" is part of a description.
_CANNOT = re.compile(
    r"\b(?:I|we)(?: am|[’']m)? (?:\w+ ){0,2}(?:can(?:not|[’']t| not)|could(?: not|n[’']t)|unable|not able)\b|(?:^|[.!:] )(?:Unable to|(?:It is|It[’']s|This is) (?:not possible|impossible)\b)", re.I
)
_TASK = r"\b(?:task|request|description|specification|requirements?|wording|issue)\b"
_LACKS = re.compile(
    r"\b(?:not|n[’']t|without|no|lacks?|lacking|missing|insufficient|needs?|more|additional|further)\b[^.\n]{0,50}\b(?:detail|information|specif\w*|clarif\w*|defin\w*|stated?|says?)"
    r"|\bclarif|\bunclear\b|\bambiguous\b|\bunspecified\b",
    re.I,
)


def refusal(text: str) -> tuple[str, bool]:
    """What a model says in plain words if it sends nothing that can be used: that it cannot do this, and whether information is missing.
    Empty if the answer is something else, for example a change in a wrong format."""
    said = " ".join(strip_thinking(text).split())
    if not 10 <= len(said) <= 1500 or re.search(r"<<<|```|^[{\[]|\bdef \w+\(", said) or re.search(r"={5}|>{5}|<{5}", said):
        return "", False
    if not _CANNOT.search(said) and not any(re.search(_TASK, part, re.I) and _LACKS.search(part) for part in re.split(r"(?<=[.!?]) ", said)):
        return "", False
    return said, _LACKS.search(said) is not None


def load_json(text: str) -> Any:
    """JSON, also with trailing commas or real line breaks in strings; raises ``ValueError``."""
    try:
        return _load_json(text.strip())
    except RecursionError:
        raise ValueError("nested too deeply") from None


def _load_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        pass
    try:
        return json.loads(text, strict=False)
    except ValueError:
        pass
    return json.loads(_TRAILING_COMMA.sub(lambda m: m[1] if m[1] is not None else m[0], text), strict=False)


def json_objects(text: str, limit: int = 20) -> list[tuple[int, int, Any]]:
    """Top-level JSON objects in a text, with their positions. Linear: every character is looked at a bounded number of times."""
    out: list[tuple[int, int, Any]] = []
    i, n, failures, unclosed = 0, len(text), 0, 0
    while len(out) < limit and failures < 200 and unclosed < 6:
        i = text.find("{", i)
        if i < 0:
            break
        end = _closing(text, i, n)
        if end < 0:  # a stray brace in the prose before the object
            unclosed += 1
            i += 1
            continue
        try:
            out.append((i, end, load_json(text[i:end])))
            i = end
        except ValueError:
            failures += 1
            i += 1
            if end - i > 20_000:
                i = end
    return out


def _closing(text: str, i: int, n: int) -> int:
    depth, quoted, j = 0, False, i
    while j < n:
        ch = text[j]
        if quoted:
            if ch == "\\":
                j += 1
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return -1


def read_object(
    text: str, schema: dict[str, Any], tidy: Callable[[dict[str, Any]], None] | None = None
) -> tuple[dict[str, Any] | None, list[str]]:
    """The first JSON object in an answer that follows ``schema``; otherwise ``None`` and what was wrong with the best one.
    ``tidy`` may correct harmless deviations of an object first."""
    found = [v for _, _, v in json_objects(strip_thinking(text)[:MAX_ANSWER_CHARS]) if isinstance(v, dict)]
    problems = ["the answer contains no complete JSON object"]
    for v in found:
        if tidy is not None:
            tidy(v)
        errors = check(v, schema)
        if not errors:
            return v, []
        problems = errors
    return None, problems


# ---- reading an answer ---------------------------------------------------------------------------------------------
_CALL = re.compile(r"<<<\s*CALL\s+([A-Za-z_]\w{0,40})\s*")
_FENCE = re.compile(r"^[ \t]*(```+|~~~+)([^\n`]*)$", re.M)
_NAMED = re.compile(r"(?:^|[\s`*#(:\"'])((?:[\w@.+-]+/)*[\w@+-][\w@.+-]*\.[A-Za-z][A-Za-z0-9]{0,9})[`*\"')]*:?\s*$")
_SUMMARY = re.compile(r"^[ \t]*(?:\*\*)?SUMMARY(?:\*\*)?\s*:\s*(\S.{0,1500})", re.I | re.M)
_JSON_CHANGE = {"replace": "content", "create": "content"}


def _calls_in_blocks(text: str, ans: Answer) -> str:
    """``<<<CALL name {json}>>>``. Returns the text without them."""
    out, pos = [], 0
    while len(ans.calls) + len(ans.errors) < MAX_CALLS and (m := _CALL.search(text, pos)):
        out.append(text[pos : m.start()])
        i = m.end()
        if i < len(text) and text[i] == "{":
            end = _closing(text, i, min(len(text), i + MAX_ANSWER_CHARS))
            if end < 0:
                ans.errors.append(f"the arguments of {m.group(1)} are not complete")
                return "".join(out)
            raw = text[i:end]
            pos = end + (3 if text.startswith(">>>", end) else 0)
        else:
            stop = text.find(">>>", i)
            raw, pos = "{}", stop + 3 if stop >= 0 and "\n" not in text[i:stop] else i
        try:
            _call(m.group(1), load_json(raw), ans)
        except ValueError:
            ans.errors.append(f"the arguments of {m.group(1)} are not valid JSON")
    out.append(text[pos:])
    return "".join(out)


def _call(name: Any, args: Any, ans: Answer) -> None:
    tool = TOOLS.get(str(name))
    if tool is None:
        ans.errors.append(f"there is no tool {str(name)[:60]!r}; available are {', '.join(TOOLS)}")
        return
    if isinstance(args, str):  # some servers deliver arguments as a JSON string
        try:
            args = load_json(args or "{}")
        except ValueError:
            args = None
    if not isinstance(args, dict):
        ans.errors.append(f"the arguments of {tool.name} must be a JSON object")
        return
    args = {k: v for k, v in args.items() if v is not None}
    problems = check(args, tool.schema())
    if problems:
        ans.errors.append(f"{tool.name}: {'; '.join(problems)}")
        return
    if tool.kind == "propose":
        ans.summary = ans.summary or args.get("summary", "")
        for c in args["changes"]:
            _json_change(c, ans)
        return
    call = Call(tool.name, args)
    if call not in ans.calls:
        ans.calls.append(call)


def _json_change(c: dict[str, Any], ans: Answer) -> None:
    action = c["action"]
    if action in _JSON_CHANGE and not isinstance(c.get("content"), str):
        ans.errors.append(f"{c['path']}: action {action} needs the complete text in 'content'")
    elif action == "edit" and not c.get("edits"):
        ans.errors.append(f"{c['path']}: action edit needs 'edits'")
    elif action == "delete":
        ans.changes.append({"path": c["path"], "action": "delete"})
    elif action == "edit":
        ans.changes.append(
            {"path": c["path"], "action": "edit", "edits": [(e["find"], e["replace"]) for e in c["edits"]]}
        )
    else:
        text = c["content"]
        ans.changes.append(
            {
                "path": c["path"],
                "action": "write",
                "content": text if text.endswith("\n") or not text else text + "\n",
                "must_be_new": action == "create",
            }
        )
        # Some models fill in both. Which one is meant shows only next to the file: see ``proposal.check``.
        if edits := [(e["find"], e["replace"]) for e in c.get("edits") or [] if e["find"].strip()]:
            ans.changes[-1]["edits"] = edits


def _fenced(text: str, ans: Answer, known: set[str]) -> None:
    """Code blocks with a file name next to them, as models write them when they forget the format."""
    marks = list(_FENCE.finditer(text))[:400]
    i, named, labelled = 0, set(), set()
    while i < len(marks):
        a = marks[i]
        j = next(
            (
                k
                for k in range(i + 1, len(marks))
                if marks[k].group(1).startswith(a.group(1)[:3]) and not marks[k].group(2).strip()
            ),
            None,
        )
        name = _name_near(text, a, known)
        if j is None:
            if name:
                ans.unfinished = name not in named
                ans.recovered.append(f"{name}: the code block was not closed")
            return
        body = text[a.end() + 1 : marks[j].start()]
        if name in named and any(c["path"] == name and c["content"].rstrip("\n") == body.rstrip("\n") for c in ans.changes):
            i = j + 1  # the same text once more says nothing new
            continue
        if name in labelled and _labelled(text, a) and body.strip():  # like two FILE blocks: a model that corrects itself
            ans.changes = [c for c in ans.changes if c["path"] != name]
            ans.recovered.append(f"{name}: the answer contains this file twice; the last version is used")
            named.discard(name)
        elif name in named:
            ans.changes = [c for c in ans.changes if c["path"] != name]
            ans.errors.append(f"{name}: there are several code blocks for this file; give one change in the required format")
            return
        if name.lower().endswith((".md", ".markdown")) and body.strip() and not _single(marks, i, j):
            ans.errors.append(f"{name}: it is not clear where this file ends, because it contains code blocks itself; use <<<FILE")
            return
        if name and body.strip():
            named.add(name)
            if _labelled(text, a):
                labelled.add(name)
            first = body.split("\n", 1)[0]
            if name in first and re.match(r"\s*(?:#|//|/\*|<!--|--)", first) and name not in known:
                body = body.split("\n", 1)[1] if "\n" in body else ""
            ans.changes.append(
                {
                    "path": name,
                    "action": "write",
                    "content": body.rstrip("\n") + "\n",
                    "must_be_new": False,
                    "guessed": True,  # may be only a part of the file; the check looks at what would be lost
                }
            )
            ans.recovered.append(f"{name}: taken from a code block")
        i = j + 1


def _labelled(text: str, fence: re.Match[str]) -> bool:
    """Is the line above ``FILE: path``? Then the block is meant as the whole file, not as an excerpt in an explanation."""
    return text[max(0, fence.start() - 300) : fence.start()].rstrip().rsplit("\n", 1)[-1].lstrip(" \t*#`<").startswith(("FILE:", "FILE "))


def _single(marks: list[re.Match[str]], i: int, j: int) -> bool:
    """Is the block from ``i`` to ``j`` followed by complete blocks only? A text with inner code blocks leaves one mark over."""
    return sum(1 for m in marks[j + 1 :] if m.group(1)[:3] == marks[i].group(1)[:3] and not m.group(2).strip()) == sum(
        1 for m in marks[j + 1 :] if m.group(1)[:3] == marks[i].group(1)[:3] and m.group(2).strip()
    )


def _name_near(text: str, fence: re.Match[str], known: set[str]) -> str:
    """The file a code block is for: in its info string, on the line above, or in a comment on its first line."""
    info = fence.group(2)[:300].strip()
    above = text[max(0, fence.start() - 300) : fence.start()].rstrip().rsplit("\n", 1)[-1]
    first = text[fence.end() + 1 : fence.end() + 300].split("\n", 1)[0]
    for where, line in (("info", info.replace(":", " ")), ("above", above), ("first", first)):
        m = _NAMED.search(line.strip())
        if m and (
            m.group(1) in known
            or (where != "first" and "/" in m.group(1))
            or (where == "first" and re.match(r"\s*(?:#|//|/\*|<!--)", line))
        ):
            return m.group(1)
    return ""


def parse_answer(text: str, *, known_paths: set[str] | None = None, finish_reason: str = "stop") -> Answer:
    """Read one model answer. ``known_paths``: files that exist, used only to recognise names next to code blocks."""
    ans = Answer(truncated=finish_reason == "length")
    if len(text) > MAX_ANSWER_CHARS:
        ans.errors.append("the answer is too long")
        text = text[:MAX_ANSWER_CHARS]
    text = strip_thinking(text)
    blocks, rest, _ = change_blocks(text, known_paths or ())
    if ans.truncated and len(blocks) > 1 and not blocks[-1].closed and any(b.path == blocks[-1].path and b.closed for b in blocks[:-1]):
        blocks.pop()  # it had begun to repeat a file that it had given completely
    whole: set[str] = set()
    for b in blocks:
        if not b.closed:  # without a length limit the model just forgot the end mark; the checks see what is missing
            ans.recovered.append(f"{b.path}: the end mark was missing or written differently; look at the last lines of the file")
        if b.kind == "write":
            if b.path in whole:
                ans.recovered.append(f"{b.path}: the answer contains this file twice; the last version is used")
            whole.add(b.path)
        _block(b, ans)
    if m := _SUMMARY.search(rest):
        ans.summary = " ".join(m.group(1).split())
    rest = _calls_in_blocks(rest, ans)
    if not ans.calls and not ans.changes:
        kept, pos = [], 0
        for a, b, v in json_objects(rest):
            if (
                isinstance(v, dict)
                and ("tool" in v or "name" in v)
                and ({"arguments", "args", "parameters"} & set(v) or "tool" in v)
            ):
                args = next((v[k] for k in ("arguments", "args", "parameters") if k in v), {})
                _call(v.get("tool", v.get("name")), args, ans)
            elif isinstance(v, dict) and "changes" in v:
                _call("propose_changes", v, ans)
            else:
                continue
            kept.append(rest[pos:a])
            pos = b
        rest = "".join(kept) + rest[pos:]
    if not ans.calls and not ans.changes and not ans.errors:
        _fenced(rest, ans, known_paths or set())
    if ans.truncated and ans.changes and not ans.errors and all(b.closed for b in blocks) and not ans.unfinished and not re.search(r"^[ \t]*<<<", rest, re.M):
        ans.truncated = False  # it broke off in the words behind the change, which nobody needs
        ans.recovered.append("the answer was cut off after the change; look whether a file is missing")
    ans.recovered = list(dict.fromkeys(ans.recovered))
    ans.text = rest.strip()[:8000]
    if not ans.usable and not ans.errors and not ans.truncated:
        ans.errors.append("the answer contains neither a tool call nor a change in the required format")
    return ans


def _block(b: EditBlock, ans: Answer) -> None:
    if b.error:
        ans.errors.append(f"{b.path}: {b.error}")
    elif b.kind == "delete":
        ans.changes.append({"path": b.path, "action": "delete"})
    elif b.kind == "edit":
        ans.changes.append({"path": b.path, "action": "edit", "edits": b.edits})
    elif edits := _as_patch(b.path, b.content):
        ans.changes.append({"path": b.path, "action": "edit", "edits": edits})
        ans.recovered.append(f"{b.path}: the answer gave lines with + and - instead of the complete file")
    else:
        ans.changes.append({"path": b.path, "action": "write", "content": b.content, "must_be_new": False})


def _as_patch(path: str, content: str) -> list[Edit]:
    """A FILE block that contains the lines of a patch (``@@``, then lines with a space, + or - in front): what to replace by what."""
    lines = [ln for ln in content.rstrip("\n").split("\n") if not ln.startswith(("*** ", "\\ No newline"))]
    while lines and (not lines[0].strip() or lines[0].startswith(("--- ", "+++ "))):
        del lines[0]
    if path.endswith((".diff", ".patch")) or not lines or not lines[0].startswith("@@") or any(ln and not ln.startswith((" ", "+", "-", "@@")) for ln in lines):
        return []
    parts: list[list[str]] = []
    for ln in lines:
        if ln.startswith("@@"):
            parts.append([])
        else:
            parts[-1].append(ln or " ")
    out: list[Edit] = []
    for p in parts:
        old, new = ("\n".join(ln[1:] for ln in p if ln[0] in keep) for keep in (" -", " +"))
        if old == new:
            continue
        if not old.strip():
            return []  # nobody knows where these lines belong
        out.append((old, new))
    return out


# ---- what the model is told ----------------------------------------------------------------------------------------
_CHANGE_WORD = r"\b(?:chang|correct|edit|extend|fix|modif|rename|replac|rewr|updat|adjust|adapt)\w{0,4}"
_CHANGED = re.compile(
    _CHANGE_WORD + r"(?:\s{1,3}(?:the|existing|both|function|functions|method|methods|class)){0,3}"
    r"((?:\s{0,3}(?:,|and|,\s{0,3}and)?\s{0,3}`[\w.]{1,100}(?:\(\))?`){1,6})",
    re.IGNORECASE,
)
# "corrected the calculation in Line.total() to ..."
_CHANGED_IN = re.compile(_CHANGE_WORD + r" [\w' -]{1,60} in (?:the )?(?:`([\w.]{1,100})(?:\(\))?`|((?:\w{1,60}\.){1,4}\w{1,60})\(\))", re.IGNORECASE)


def names_to_change(text: str) -> list[str]:
    """Names of functions and classes that a sentence says to change: "Update `csvio.dumps` and `loads` to ...", "corrected the sum in
    Line.total()". "Uses `x`" does not count."""
    text = text[:20_000]
    found = [n.removesuffix("()") for m in _CHANGED.finditer(text) for n in re.findall(r"`([^`]+)`", m.group(1))]
    found += [m.group(1) or m.group(2) for m in _CHANGED_IN.finditer(text)]
    return list(dict.fromkeys(n for n in found if n.strip(".")))


def tool_help(names: list[str]) -> str:
    out = []
    for n in names:
        t = TOOLS[n]
        args = ", ".join(
            f'"{k}": {"1" if v.get("type") == "integer" else chr(34) + "…" + chr(34)}' for k, v in t.args.items()
        )
        opt = [k for k in t.args if k not in t.required]
        out.append(
            f"<<<CALL {n} {{{args}}}>>>  {t.description}"
            + (f" Optional: {', '.join(opt)}." if opt and t.required else "")
        )
    return "\n".join(out)


AGENT_TOOLS = list(TOOLS)


def native_tools(names: list[str]) -> list[dict[str, Any]]:
    """The same tools in the form that OpenAI-compatible servers expect."""
    return [
        {
            "type": "function",
            "function": {"name": n, "description": TOOLS[n].description, "parameters": TOOLS[n].schema()},
        }
        for n in names
    ]
