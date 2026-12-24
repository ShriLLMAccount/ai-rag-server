#!/usr/bin/env python3
"""The invented coding tasks: reading them, and proving that they are what they claim to be.

    python scripts/coding_tasks.py check [--data rc6] [--split dev] [--quiet]   # see the README next to the tasks for what is proved
    python scripts/coding_tasks.py freeze [--data rc6]                          # (re)write heldout.sha256

``check`` runs the repository's own files (projects, solutions, acceptance tests) directly with pytest, never something a model wrote.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
SETS = {"rc5": FIXTURES / "coding_eval", "rc6": FIXTURES / "coding_eval_rc6"}
SPLITS = {"rc5": ("dev", "heldout"), "rc6": ("dev", "validation", "heldout")}
KINDS = {"feature", "bugfix", "refactor", "docs", "tests", "performance"}
SIZES = {"trivial", "small", "medium", "large"}
_TEST = re.compile(r"^\s*def (test_\w+)\(", re.MULTILINE)
_NUMBER = re.compile(r"test_r(\d+)_")
_LINE = re.compile(r"^(\S+?)::(\S.*?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b", re.MULTILINE)


@dataclass
class Task:
    id: str
    head: dict[str, Any]
    project: dict[str, str] = field(default_factory=dict)
    hidden: dict[str, str] = field(default_factory=dict)
    solution: dict[str, str] = field(default_factory=dict)
    partial: dict[str, str] = field(default_factory=dict)
    name: str = ""

    def solved(self) -> dict[str, str]:
        return overlay(self.project, self.solution)

    @property
    def requirements(self) -> list[dict[str, Any]]:
        return self.head.get("requirement", [])

    @property
    def expect(self) -> str:
        return str(self.head.get("expect", "change"))


def overlay(base: dict[str, str], new: dict[str, str]) -> dict[str, str]:
    """``new`` over ``base``; a file that is only the word DELETED is taken away."""
    out = {**base, **new}
    return {k: v for k, v in out.items() if v.strip() != "DELETED"}


def _parts(body: str) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for part in re.split(r"^=== ", body, flags=re.MULTILINE)[1:]:
        name, _, text = part.partition("\n")
        place, _, rel = name.strip().partition("/")
        out.setdefault(place, {})[rel] = text
    return out


def read_task(path: Path) -> Task:
    _, head, body = path.read_text(encoding="utf-8").split("+++\n", 2)
    meta = tomllib.loads(head)
    parts = _parts(body)
    if unknown := set(parts) - {"project", "hidden", "solution", "partial"}:
        raise ValueError(f"{path.name}: unknown places {sorted(unknown)}")
    t = Task(meta["id"], meta, name=path.stem, **parts)
    if repo := meta.get("repo"):
        t.project = overlay(read_repo(path.parents[1] / "repos", repo), t.project)
    return t


def read_repo(folder: Path, name: str) -> dict[str, str]:
    """A shared project: one text file with ``=== path`` lines."""
    text = (folder / f"{name}.txt").read_text(encoding="utf-8")
    return {p.partition("\n")[0].strip(): p.partition("\n")[2] for p in re.split(r"^=== ", text, flags=re.MULTILINE)[1:]}


def tasks(split: str, data: str = "rc5") -> list[Task]:
    return [read_task(p) for p in sorted((SETS[data] / split).glob("*.txt"))]


def digest(split: str, data: str = "rc5") -> str:
    """Of the tasks, and of the shared projects that they use."""
    h = hashlib.sha256()
    files = sorted((SETS[data] / split).glob("*.txt"))
    for p in files:
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    if data != "rc5":
        for name in sorted({str(r) for p in files if (r := tomllib.loads(p.read_text(encoding="utf-8").split("+++\n", 2)[1]).get("repo"))}):
            h.update(name.encode() + b"\0" + (SETS[data] / "repos" / f"{name}.txt").read_bytes() + b"\0")
    return h.hexdigest()


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


# -- check ------------------------------------------------------------------------------------------------------------
def _pytest(root: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, "-m", "pytest", "-v", "--tb=line", "-p", "no:cacheprovider", *args], cwd=root, capture_output=True, text=True,
                       env={"PATH": os.environ["PATH"], "PYTHONPATH": ".", "PYTHONDONTWRITEBYTECODE": "1"}, check=False, timeout=120)
    return r.returncode, r.stdout + r.stderr


def by_requirement(output: str, names: list[str]) -> dict[str, bool]:
    """Which requirements hold: all tests that carry its number ran and passed. ``names``: the test functions of the hidden files."""
    passed: dict[str, bool] = {}
    for _, test, state in _LINE.findall(output):
        name = test.split("[")[0].split("::")[-1]
        passed[name] = passed.get(name, True) and state == "PASSED"
    out: dict[str, bool] = {}
    for n in names:
        if m := _NUMBER.match(n):
            key = f"R{m.group(1)}"
            out[key] = out.get(key, True) and passed.get(n, False)
    return out


def hidden_names(t: Task) -> list[str]:
    return [n for text in t.hidden.values() for n in _TEST.findall(text)]


def _run_hidden(files: dict[str, str], t: Task) -> tuple[int, dict[str, bool], str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root, {**files, **{f"_accept/{k}": v for k, v in t.hidden.items()}})
        code, text = _pytest(root, "_accept")
        return code, by_requirement(text, hidden_names(t)), text


def _run_own(files: dict[str, str]) -> int:
    if not any(k.startswith("tests/") for k in files):
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        write(Path(tmp), files)
        return _pytest(Path(tmp), "tests")[0]


def _old_check(t: Task) -> list[str]:
    """The rules of the RC5 set."""
    problems = []
    before, solved = _run_hidden(t.project, t)[0], _run_hidden(t.solved(), t)[0]
    if before == 0:
        problems.append("acceptance tests pass before the change")
    if solved:
        problems.append(f"acceptance tests fail with the solution: exit code {solved}")
    if code := _run_own(t.solved()):
        problems.append(f"own tests fail with the solution (exit code {code})")
    return problems


def check_task(t: Task, data: str = "rc5") -> list[str]:
    outside = set(t.solution) - set(t.head.get("scope", []))
    problems = [f"the solution changes files outside the scope: {sorted(outside)}"] if outside else []
    if data == "rc5":
        return problems + _old_check(t)
    h, names = t.head, hidden_names(t)
    keys = [r["id"] for r in t.requirements]
    if h["kind"] not in KINDS or h.get("size") not in SIZES or t.expect not in ("change", "ask", "none"):
        problems.append("unknown kind, size or expect")
    if t.expect == "ask" and not h.get("answer"):
        problems.append("a task that needs a question needs an answer")
    if not keys or len(set(keys)) != len(keys):
        problems.append("requirements are missing or have the same id")
    said = " ".join("\n".join([h["request"], h.get("spec", ""), h.get("answer", ""), *h.get("criteria", [])]).split())
    for r in t.requirements:
        if " ".join(r["quote"].split()) not in said:
            problems.append(f"{r['id']}: the quote is not in the task: {r['quote'][:80]!r}")
    tested = {f"R{m.group(1)}" for n in names if (m := _NUMBER.match(n))}
    if odd := [n for n in names if not _NUMBER.match(n)]:
        problems.append(f"hidden tests without the number of a requirement: {odd}")
    if tested != set(keys):
        problems.append(f"requirements {sorted(set(keys) ^ tested)} have no hidden test, or are not listed")
    if missing := [f for f in h.get("relevant", []) if f not in t.project and f not in t.solution]:
        problems.append(f"relevant files that do not exist: {missing}")
    for place in ("project", "solution", "partial"):
        for path, text in getattr(t, place).items():
            if path.endswith(".py") and text.strip() != "DELETED":
                try:
                    compile(text, path, "exec")
                except SyntaxError as exc:
                    problems.append(f"{place}/{path}: {exc}")
    code, held, _ = _run_hidden(t.project, t)
    if t.expect == "none" and code:
        problems.append("nothing should have to change, but acceptance tests fail before the change")
    if t.expect != "none" and all(held.values()):
        problems.append("acceptance tests pass before the change")
    code, _, text = _run_hidden(t.solved(), t)
    if code:
        problems.append("acceptance tests fail with the solution:\n    " + "\n    ".join(ln for ln in text.splitlines() if "FAILED" in ln or "Error" in ln)[:1500])
    if _run_own(t.solved()):
        problems.append("the project's own tests fail with the solution")
    own = _run_own(t.project)
    if bool(own) != bool(h.get("failing_before")):
        problems.append("the project's own tests fail before the change" if own else "failing_before is set, but the project's own tests pass")
    if t.partial:
        files = overlay(t.project, t.partial)
        _, held, _ = _run_hidden(files, t)
        fails = sorted(k for k, ok in held.items() if not ok)
        if fails != sorted(h.get("partial_fails", [])) or not fails:
            problems.append(f"the incomplete change misses {fails}, but partial_fails says {h.get('partial_fails')}")
        if _run_own(files):
            problems.append("the incomplete change breaks the project's visible tests, so it would be noticed")
    return problems


def check(data: str, only: str = "", quiet: bool = False) -> int:
    from concurrent.futures import ThreadPoolExecutor

    bad, found, seen = 0, [], set()
    for split in [only] if only else SPLITS[data]:
        for p in sorted((SETS[data] / split).glob("*.txt")):
            try:
                found.append((split, read_task(p)))
            except Exception as exc:
                bad += 1
                print(f"{split}/{p.name}: cannot be read: {type(exc).__name__}: {exc}")
    for _, t in found:
        if t.id in seen:
            bad += 1
            print(f"{t.id}: this id exists twice")
        seen.add(t.id)
    with ThreadPoolExecutor(4) as pool:
        for (split, t), problems in zip(found, pool.map(lambda x: check_task(x[1], data), found), strict=True):
            for p in problems:
                bad += 1
                print(f"{split}/{t.name or t.id}: {'has a problem' if quiet else p}")
    if not only or only == "heldout":
        f = SETS[data] / "heldout.sha256"
        if (f.read_text().split()[0] if f.exists() else "") != digest("heldout", data):
            bad += 1
            print("heldout.sha256 does not match the held-out tasks")
    print(f"{len(found)} tasks, {bad} problem(s)")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("do", choices=["check", "freeze"])
    ap.add_argument("--data", choices=sorted(SETS), default="rc6")
    ap.add_argument("--split", choices=["dev", "validation", "heldout"], default="")
    ap.add_argument("--quiet", action="store_true", help="do not say what is wrong (for held-out tasks)")
    a = ap.parse_args()
    if a.do == "freeze":
        (SETS[a.data] / "heldout.sha256").write_text(f"{digest('heldout', a.data)}  heldout/*.txt\n")
        return 0
    return check(a.data, a.split, a.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
