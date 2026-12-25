"""Collects what a planner or an implementer should know, as parts for ``context.build``."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from ..core.redaction import redact
from ..db import Database, loads
from ..workspace.patches import unified_diff
from ..workspace.service import WorkspaceError, WorkspaceService, sha256
from . import acceptance, testing
from . import spec as specs
from .context import Part, data_block, excerpt
from .evidence import Evidence
from .memory import KINDS as MEMORY_KINDS
from .memory import ProjectMemory
from .repomap import Graph, RepoMap, analyze, folders, language_of, outline_of, role_of, stems
from .requirements import Requirements, annotate

SMALL_FILE_LINES = 160
EXCERPT_LINES = 120  # of the definitions that share words with a task, if it does not name any
NEAR_TOKENS = 2000  # for small files next to the ones to change, shown as a whole
SMALL_PROJECT = 2500  # tokens of a program that is shown as a whole: a few files, of which nobody can say yet which one has to change
SPEC_LEAST = 300  # tokens of a specification that every request contains, however small the window is


class Briefing:
    def __init__(
        self, db: Database, ws: WorkspaceService, repo: RepoMap, memory: ProjectMemory, requirements: Requirements | None = None
    ) -> None:
        self.db = db
        self.req = requirements or Requirements(db)
        self.evidence = Evidence(db, self.req)
        self.ws = ws
        self.repo = repo
        self.memory = memory

    # -- pieces ------------------------------------------------------------------------------------------------------
    def text_of(self, project_id: str, path: str) -> str | None:
        try:
            f = self.ws.read(project_id, path)
        except WorkspaceError:
            return None
        return None if f["binary"] else f["content"]

    def clean_text(self, project_id: str, path: str) -> str | None:
        """A file with its secrets hidden. The whole file is searched for them before a part of it is taken: the middle of a key
        is not recognised as one. Line numbers stay."""
        text = self.text_of(project_id, path)
        return None if text is None else redact(text)[0]

    def about(self, run: dict[str, Any], item: dict[str, Any] | None = None) -> str:
        """The words by which files are chosen: also those of the specification, because a run that was started from one says nothing else.
        A step looks for the words of its own points."""
        out = [item["title"], item["description"]] if item else [run["title"]]
        out.append(run["request_text"])
        if run["spec_text"]:
            covers = set(loads(item["covers_json"], [])) if item else set()
            points = [r for r in self.req.active(run["id"]) if r["source"] == "spec"]
            mine = [r["text"] for r in points if r["key"] in covers]
            out.append("\n".join(mine) if mine and len(mine) < len(points) else run["spec_text"])
        return "\n".join(out)[:24_000]

    # -- tests that the author of a change does not know yet -----------------------------------------------------------
    def unknown(self, run: dict[str, Any], item: dict[str, Any] | None, verdict: testing.Verdict | None = None) -> Callable[[str], bool]:
        """For a name in the output of the tests: is it a test from the task of this run that must not be shown to the author of the change?
        Before a step was tested that is every one of them; after a failure those for points that only later steps are about."""
        files = self.evidence.from_task(run["id"])
        if not files:
            return lambda test: False
        if item is None or run["state"] not in ("ANALYZING_FAILURE", "REPAIRING"):
            return lambda test: testing.in_files(test, files)
        points: dict[bool, set[str]] = {True: set(), False: set()}
        for r in self.db.query("SELECT seq, covers_json FROM agent_items WHERE run_id=? AND role!='acceptance_author'", (run["id"],)):
            points[r["seq"] > item["seq"]] |= set(loads(r["covers_json"], []))
        later, broken = points[True] - points[False], set(verdict.regressions) if verdict else set()
        return lambda test: test not in broken and testing.in_files(test, files) and bool(set(acceptance.keys_of(test)) & later)

    def known_tests(self, run: dict[str, Any], item: dict[str, Any], path: str, result: testing.Result | None) -> str:
        """Of a file with tests from the task only what the author of the change may see: the tests that failed, and what they use."""
        unknown = self.unknown(run, item)
        if result is None or run["state"] not in ("ANALYZING_FAILURE", "REPAIRING"):
            return ""
        names = {i.split("[")[0] for i in result.failed_ids}
        ours = {i: t for i, t in self.evidence.ours(run["id"], result).items() if t.split("::")[0] == path}
        unread = path in ours.values() or path in names
        failed = {t.split("::", 1)[1] for t in ours.values() if "::" in t} | {n.split("::", 1)[1] for n in names if n.startswith(f"{path}::")}
        if not unread and not failed:
            return ""
        return acceptance.only(self.clean_text(run["copy_id"], path) or "", lambda n: (unread or n in failed) and not unknown(f"{path}::{n}"))

    def rules(self, run: dict[str, Any], opts: dict[str, Any], *, repair: bool, tools: list[str] | None = None) -> list[str]:
        out = [
            "Do everything the current step asks for, and nothing else. Leave unrelated code, names, comments and formatting as they are.",
            "Keep existing behaviour and interfaces unless the task says otherwise.",
        ]
        if self.req.active(run["id"]):
            out[0] = (
                "Do everything the current step asks for, and nothing else. [R1], [R2] ... mark the points of the task: go through them one by one and"
                " do not leave one out. Leave unrelated code, names, comments and formatting as they are."
            )
        if opts.get("allowed_paths"):
            out.append("You may only change: " + ", ".join(opts["allowed_paths"][:30]))
        if opts.get("protected_paths"):
            out.append("You must not change: " + ", ".join(opts["protected_paths"][:30]))
        out.append(
            "Never make a test pass by weakening, skipping or deleting it. "
            + (
                "If a test that was written from the task contradicts it, say so with report_wrong_test; if another test is wrong, with report_blocker."
                if "report_wrong_test" in (tools or [])
                else "If a test is wrong, say so with report_blocker."
            )
            if repair or run["kind"] != "tests"
            else "Do not change or delete existing tests."
        )
        out.append("If the information is not sufficient or contradictory, do not guess: use report_blocker.")
        return out

    def task(self, run: dict[str, Any], opts: dict[str, Any], *, about: str, spec_tokens: int) -> list[Part]:
        rows = self.req.rows(run["id"])
        if not rows:  # a run that an earlier version created
            criteria = [f"- {r['text']}" for r in self.db.query("SELECT text FROM agent_criteria WHERE run_id=? ORDER BY seq", (run["id"],))]
            limits = [f"- {x}" for x in opts.get("restrictions", [])]
        else:
            left = [r for r in rows if not _dropped(r)]
            criteria = [f"- [{r['key']}] {r['text']}" for r in left if r["source"] == "criteria"]
            limits = [f"- [{r['key']}] {r['text']}" for r in left if r["source"] == "restriction"]
        parts = [Part("request", "Task", annotate(run["request_text"], rows, "request"), required=True)]
        if criteria:
            parts.append(Part("criteria", "Acceptance criteria", "\n".join(criteria), required=True))
        if limits:
            parts.append(Part("restrictions", "Restrictions", "\n".join(limits), required=True))
        if later := self._corrections(rows):
            parts.append(Part("corrections", "What the user corrected or added", "\n".join(later), required=True))
        said = self.db.query(
            "SELECT kind, text, answer FROM agent_notes WHERE run_id=? AND ((kind='question' AND answer!='') OR"
            " (kind='decision' AND source='user' AND item_id IS NULL)) ORDER BY created_at",
            (run["id"],),
        )
        if said:
            parts.append(
                Part(
                    "answers",
                    "What the user said later",
                    "\n".join(
                        f"- Question: {r['text']}\n  Answer: {r['answer']}"
                        if r["kind"] == "question"
                        else f"- {r['text']}"
                        for r in said
                    ),
                    required=True,
                )
            )
        if run["spec_text"]:
            parts.append(self.spec_part({**run, "spec_text": annotate(run["spec_text"], rows, "spec")}, about, spec_tokens))
        return parts

    @staticmethod
    def _corrections(rows: list[dict[str, Any]]) -> list[str]:
        """The words of a person about single points. They count more than the text they belong to."""
        out = []
        for r in rows:
            if r["type"] in ("context", "excluded") and not _dropped(r):
                continue
            if _dropped(r):
                out.append(f"- Not needed any more: “{' '.join((r['quote'] or r['text']).split())[:300]}”")
            elif r["source"] in ("user", "model"):
                out.append(f"- [{r['key']}] {r['text']}")
            elif r["rev"] > 1 and r["answer"]:
                out.append(f"- [{r['key']}] {r['text']} (The user explains: {r['answer']})")
            elif r["rev"] > 1:
                out.append(f"- [{r['key']}] now reads: {r['text']}")
        return out

    def hidden_points(self, run: dict[str, Any], parts: list[Part], keys: list[str]) -> Part | None:
        """Requirements of a step that a shortened specification does not show. None of them may be missing without a word."""
        spec = next((p for p in parts if p.kind == "spec"), None)
        if spec is None:
            return None
        text = spec.text if spec.smaller is None else spec.smaller.text
        rows = [r for r in self.req.active(run["id"]) if r["source"] == "spec" and (not keys or r["key"] in keys) and f"[{r['key']}]" not in text]
        if not rows:
            return None
        full = "\n".join(f"- [{r['key']}] {' '.join(r['text'].split())}" for r in rows)
        short = "\n".join(f"- [{r['key']}] {' '.join(r['text'].split())[:80]}" for r in rows)
        title = "Points of the specification for this step"
        least = f"{span([r['key'] for r in rows])}: {len(rows)} points in sections of the specification for which there was no room here."
        smaller = Part("points", title, short, mode="excerpt", required=True, smaller=Part("points", title, least, mode="outline", required=True))
        return Part("points", title, full, required=True, smaller=smaller)

    def original(self, run: dict[str, Any], path: str) -> str | None:
        """A file as it was before the run."""
        r = self.db.one("SELECT sha256, content FROM agent_base_files WHERE run_id=? AND path=? AND content IS NOT NULL", (run["id"], path))
        if r is None:
            return self.text_of(run["copy_id"], path)
        return r["content"] if r["sha256"] else None

    @staticmethod
    def spec_part(run: dict[str, Any], about: str, tokens: int) -> Part:
        """The specification, as much of it as ``tokens`` allow. It is required: if not even a short version fits, the run stops
        instead of working without it. What is missing is named in the text and for the user."""
        spec = specs.parse(run["spec_text"])
        part: Part | None = None
        for budget in dict.fromkeys((min(tokens, SPEC_LEAST), max(tokens, SPEC_LEAST))):
            text, missing = specs.select(spec, about, budget)
            names = "; ".join(t[:80] for t in missing[:20]) + (f"; {len(missing) - 20} more" if len(missing) > 20 else "")
            body, _ = data_block("specification", text, f"not shown completely, missing: {names}" if missing else "")
            part = Part(
                "spec",
                "Specification",
                body,
                ref="specification",
                sha256=run["spec_sha256"],
                mode="excerpt" if missing else "complete",
                why=f"not shown: {names}" if missing else "",
                required=True,
                smaller=part if part is not None and part.text != body else None,
            )
        assert part is not None
        return part

    def small(self, run: dict[str, Any], room: int) -> bool:
        """Is the whole program (without tests and documents) short enough to be shown completely?"""
        size = sum(f["size"] for f in self.repo.files(run["copy_id"]) if f["role"] in ("source", "config"))
        return size / 3.5 <= min(SMALL_PROJECT, room / 3)

    def refresh_memory(self, project_id: str) -> None:
        """Entries that name a file are marked when that file is no longer the same."""

        def hash_of(path: str) -> str | None:
            try:
                return self.ws.current_hash(project_id, path)
            except (WorkspaceError, OSError):
                return None

        self.memory.refresh(project_id, hash_of)

    def memories(self, run: dict[str, Any], about: str, tokens: int) -> list[Part]:
        self.refresh_memory(run["project_id"])
        rows = self.memory.select(run["project_id"], about, tokens)
        if not rows:
            return []
        return [
            Part(
                "memory",
                "Known about this project",
                "\n".join(f"- {MEMORY_KINDS[r['kind']]}: {r['text']}" for r in rows) + "\nWhere the task says something else, the task is right.",
                ref=",".join(r["id"] for r in rows),
                rank=4,
                why=f"{len(rows)} entries from the project memory",
            )
        ]

    def file_part(
        self,
        run: dict[str, Any],
        path: str,
        *,
        title: str,
        why: str,
        rank: int,
        about: str = "",
        lines: list[int] | None = None,
        outline_only: bool = False,
    ) -> Part | None:
        pid = run["copy_id"]
        text = self.text_of(pid, path)
        if text is None:
            return None
        digest = sha256(text.encode())
        body, hidden = data_block(path, text)
        note = f"{hidden} secret-looking value(s) hidden" if hidden else ""
        outline = self.repo.outline(pid, path)
        small = (
            Part(
                "file",
                title,
                data_block(path, outline, "list of its definitions, not its text")[0],
                path,
                digest,
                "outline",
                why,
                rank=rank,
            )
            if outline
            else None
        )
        if outline_only:
            return small
        middle = self._excerpt(pid, path, redact(text)[0], about, lines or [])
        if middle:
            part = Part(
                "file",
                title,
                data_block(path, middle, "excerpt")[0],
                path,
                digest,
                "excerpt",
                why,
                rank=rank,
                smaller=small,
            )
        return Part(
            "file",
            title,
            body,
            path,
            digest,
            "complete",
            "; ".join(x for x in (why, note) if x),
            rank=rank,
            smaller=part if middle else small,
        )

    def _excerpt(self, pid: str, path: str, text: str, about: str, lines: list[int]) -> str:
        """Imports, the definitions a task names, and what stands around given lines."""
        words = set(re.findall(r"[A-Za-z_]\w{2,}", about))
        ranges = [(n - 6, n + 6) for n in lines]
        symbols = self.repo.symbols(pid, path)
        for s in symbols:
            if s["kind"] in ("function", "method") and (
                s["name"] in words or any(s["line"] <= n <= s["end_line"] for n in lines)
            ):
                ranges.append((s["line"], s["end_line"]))
            elif s["kind"] in ("class", "constant") and s["name"] in words:
                ranges.append((s["line"], min(s["end_line"], s["line"] + 15)))
            elif s["kind"] == "heading" and s["name"].lower() in about.lower():
                ranges.append((s["line"], s["end_line"]))
        if not ranges:
            ranges = self._likely(text, symbols, about)
        if not ranges:
            return ""
        first = next((s["line"] for s in symbols if s["kind"] in ("function", "class")), 15)
        return excerpt(text, [(1, min(first, 40)), *ranges])[0]

    @staticmethod
    def _likely(text: str, symbols: list[dict[str, Any]], about: str) -> list[tuple[int, int]]:
        """The definitions (or sections) of a file that share the most words with a task, the rare words of the file counting most."""
        want, lines = stems(about), text.split("\n")
        parts = [s for s in symbols if s["kind"] in ("function", "method", "heading")]
        found = [
            (s, stems(f"{s['name']} {s['doc']}") & want, stems("\n".join(lines[s["line"] - 1 : s["end_line"]])) & want)
            for s in parts
        ]
        often: dict[str, int] = {}
        for _, _, body in found:
            for w in body:
                often[w] = often.get(w, 0) + 1
        scored = sorted(
            ((sum((3 if w in name else 1) / often.get(w, 1) for w in name | body), -i) for i, (_, name, body) in enumerate(found)),
            reverse=True,
        )
        out, room = [], EXCERPT_LINES
        for score, i in scored[:6]:
            s = parts[-i]
            n = min(s["end_line"] - s["line"] + 1, room, 80)
            if score < 0.5 or n < 1:
                break
            out.append((s["line"], s["line"] + n - 1))
            room -= n
        return out

    def overview(self, run: dict[str, Any], ranked: list[str], tokens: int = 900) -> Part | None:
        ours = self.evidence.from_task(run["id"])
        files = [f for f in self.repo.files(run["copy_id"]) if f["path"] not in ours]
        if not files:
            return Part("overview", "Project files", "(The project is empty.)", required=True)
        text = folders([f["path"] for f in files if f["lines"] or not f["path"].endswith("__init__.py")], ranked[:5], tokens, {f["path"] for f in files if f["role"] == "source"})
        return Part("overview", "Project files", text, rank=6, mode="outline")

    # -- whole requests ----------------------------------------------------------------------------------------------
    def for_plan(self, run: dict[str, Any], opts: dict[str, Any], room: int) -> list[Part]:
        about = self.about(run)
        graph = self.repo.graph(run["copy_id"])
        named = [p for p in opts.get("files", []) if p in graph.role]
        ranked = list(dict.fromkeys(named + [p for p, _, _ in graph.rank(about, 10)]))
        parts = self.task(run, opts, about=about, spec_tokens=int(room * 0.45))
        parts += self.memories(run, about, int(room * 0.08))
        for i, p in enumerate(ranked[:8]):
            part = self.file_part(
                run,
                p,
                title="Files that are probably involved",
                why="named by the user" if p in named else "ranked by the repository map",
                rank=2 if i < 3 else 5,
                about=about,
                outline_only=i >= 3,
            )
            if part:
                parts.append(part)
        ov = self.overview(run, ranked)
        if ov:
            ov.rank = 1
            parts.append(ov)
        last = "Plan the task. Remember: only one JSON object."
        rejected = self.db.query(
            "SELECT text FROM agent_notes WHERE run_id=? AND kind='decision' AND source='user' AND status='plan'",
            (run["id"],),
        )
        if rejected:
            last = (
                "Your earlier plan was not accepted. The user said:\n"
                + "\n".join(f"- {r['text']}" for r in rejected)
                + "\n\n"
                + last
            )
        parts.append(Part("instruction", "Now", last, required=True))
        return parts

    def for_acceptance(
        self, run: dict[str, Any], opts: dict[str, Any], item: dict[str, Any], room: int, *, keys: list[str], again: testing.Result | None = None, claim: str = "", ask: str = ""
    ) -> list[Part]:
        """What the author of the tests sees: the task and the code as it was. No plan, no step, nothing that was changed. ``ask``: questions
        about the failing tests ``again`` that show neither what a test expects nor what the program returned."""
        about = self.about(run)
        graph = self.repo.graph(run["copy_id"])
        parts = self.task(run, opts, about=about, spec_tokens=int(room * 0.45))
        if hidden := self.hidden_points(run, parts, keys):
            parts.append(hidden)
        parts += self.memories(run, about, int(room * 0.05))
        path = next(iter(loads(item["files_json"], [])), "")
        named = [
            p
            for r in self.db.query("SELECT files_json FROM agent_items WHERE run_id=? AND role!='acceptance_author' ORDER BY seq", (run["id"],))
            for p in loads(r["files_json"], [])
        ]
        order = [p for p, _, _ in graph.rank(about, 8)]
        source = [p for p in dict.fromkeys([*opts.get("files", []), *named, *order]) if graph.role.get(p) == "source" and self.original(run, p) is not None]
        small = self.small(run, room)
        needed: list[str] = []
        if again is not None:  # what the tests themselves import decides whether they can work, first of all what the output names
            said = "\n".join(f"{f.message}\n{f.excerpt}" for f in again.failures)
            names = {p: {s["name"] for s in self.repo.symbols(run["copy_id"], p)} for p in graph.imports.get(path, set()) if graph.role.get(p) == "source"}
            needed = sorted((p for p in names if self.original(run, p) is not None), key=lambda p: (not any(re.search(rf"\b{re.escape(n)}\b", said) for n in names[p]), p))[:4]
            source = list(dict.fromkeys([*needed, *source]))
        if small:
            source += [p for p, r in sorted(graph.role.items()) if r == "source" and p not in source and (self.original(run, p) or "").strip()]
        for i, p in enumerate(source if small else source[:5]):
            if part := self._as_it_was(run, p, "Code before the change", rank=1 if i < 2 else 3, whole=small or i < 2 or p in needed):
                parts.append(part)
        used = [q for p in source[:2] for q in sorted(graph.imports.get(p, set())) if q not in (source if small else source[:5]) and graph.role.get(q) == "source"]
        for p in dict.fromkeys(used[:4]):
            if part := self._as_it_was(run, p, "Code before the change", rank=4, whole=False):
                parts.append(part)
        ours = self.evidence.from_task(run["id"])
        there = [t for p in source[:3] for t in graph.tests_for(p) if t not in ours]
        shared = [p for p, r in graph.role.items() if p.rsplit("/", 1)[-1] == "conftest.py"][:2]
        for p in [*shared, *list(dict.fromkeys(there))[:1]]:
            text = self.original(run, p)
            if text and text.strip():
                body = "\n".join(redact(text)[0].split("\n")[: 60 if p in there else 120])
                parts.append(Part("file", "Existing tests, to see how tests look here", data_block(p, body)[0], p, sha256(text.encode()), why="an example", rank=3))
        said = self.db.query(
            "SELECT text FROM agent_notes WHERE run_id=? AND item_id=? AND kind='decision' AND source='user' ORDER BY created_at", (run["id"], item["id"])
        )
        if said:
            parts.append(Part("answers", "The user looked at your earlier tests and said", "\n".join(f"- {r['text']}" for r in said), required=True))
        if ask:
            text = self.text_of(run["copy_id"], path) or ""
            if head := acceptance.only(text, lambda name: False).strip():
                parts.append(Part("file", "What the test file imports and sets up", data_block(path, head)[0], path, sha256(text.encode()), required=True))
            parts.append(Part("questions", "Questions", ask, required=True))
            step = "Answer the questions, one line for each."
        elif again is None:
            step = f"Write the tests for {', '.join(keys)} into {path}." if keys else f"Write the tests into {path}."
        else:
            text = self.text_of(run["copy_id"], path) or ""
            parts.append(Part("file", "The tests", data_block(path, text)[0], path, sha256(text.encode()), required=True))
            body, _ = data_block("test output", testing.digest(again, max_failures=4, max_chars=max(1200, int(room * 0.2 * 4))))
            parts.append(Part("test_result", "What failed", body, required=True))
            if claim := " ".join(claim.split())[:500]:
                parts.append(Part("claim", "Why the author of the program doubts the test (a claim; check it against the task)", data_block("claim", claim)[0], required=True))
            step = "Check the failing tests against the task."
        parts.append(Part("step", "Now", step, required=True))
        return parts

    def _as_it_was(self, run: dict[str, Any], path: str, title: str, *, rank: int, whole: bool) -> Part | None:
        text = self.original(run, path)
        if text is None:
            return None
        digest = sha256(text.encode())
        clean = redact(text)[0]
        outline = outline_of(vars(x) for x in analyze(path, clean).symbols)
        small = Part("file", title, data_block(path, outline, "list of its definitions, not its text")[0], path, digest, "outline", rank=rank) if outline else None
        if whole and text.count("\n") <= 2 * SMALL_FILE_LINES:
            return Part("file", title, data_block(path, clean)[0], path, digest, rank=rank, smaller=small)
        return small

    def for_evaluation(self, run: dict[str, Any], opts: dict[str, Any], room: int, *, changes: list[dict[str, Any]], keys: list[str]) -> list[Part]:
        """What the last look gets: the task and the changed files as they are now."""
        about, ours = self.about(run), self.evidence.from_task(run["id"])
        parts = self.task(run, opts, about=about, spec_tokens=int(room * 0.4))
        if hidden := self.hidden_points(run, parts, keys):
            parts.append(hidden)
        order = sorted(changes, key=lambda c: (role_of(c["path"], language_of(c["path"])) == "test", c["path"]))
        for i, c in enumerate(order):
            if c["new"] is None:
                parts.append(Part("file", "Changed files", f"{c['path']} was deleted.", c["path"], rank=2))
                continue
            if c["path"] in ours:
                continue
            diff = unified_diff(c["path"], redact(c["old"])[0] if c["old"] is not None else None, redact(c["new"])[0])
            short = Part("file", "Changed files", data_block(f"change of {c['path']}", diff)[0], c["path"], "", "excerpt", rank=1 if i < 4 else 3)
            parts.append(Part("file", "Changed files", data_block(c["path"], redact(c["new"])[0])[0], c["path"], sha256(c["new"].encode()), rank=1 if i < 4 else 3, smaller=short))
        rows = {r["key"]: r for r in self.req.active(run["id"])}
        listed = "\n".join(f"- {k}: {' '.join(rows[k]['text'].split())[:400]}" for k in keys if k in rows)
        parts.append(Part("step", "Now", f"Check these points against the changed files:\n{listed}", required=True))
        return parts

    def targets(self, run: dict[str, Any], item: dict[str, Any], graph: Graph) -> list[str]:
        named = [p.strip("/") for p in loads(item["files_json"], [])]
        out = [p for p in named if p in graph.role]
        for d in named:
            if d not in graph.role:
                out += [p for p in graph.role if p.startswith(d + "/")][:6]
        done = [
            f["path"]
            for r in self.db.query(
                "SELECT p.files_json FROM patches p JOIN agent_approvals a ON a.subject_id=p.id WHERE a.item_id=? AND p.status='applied'",
                (item["id"],),
            )
            for f in loads(r["files_json"], [])
        ]
        out += [p for p in done if p in graph.role]
        hidden = self.evidence.from_task(run["id"])
        if not out and not named:
            if trail := self.trail(run, item, graph, None, None)[0]:
                return [p for p in trail if p not in hidden]
            return [p for p, _, _ in graph.rank(self.about(run, item), 8) if p not in hidden][:3]
        return [p for p in dict.fromkeys(out) if p not in hidden]

    @staticmethod
    def _stated(item: dict[str, Any], graph: Graph) -> bool:
        """Does the step name its files, or a folder with them?"""
        return any(p.strip("/") in graph.role or any(q.startswith(p.strip("/") + "/") for q in graph.role) for p in loads(item["files_json"], []))

    def for_work(
        self,
        run: dict[str, Any],
        opts: dict[str, Any],
        item: dict[str, Any],
        room: int,
        *,
        result: testing.Result | None,
        verdict: testing.Verdict | None,
        finding: str = "",
        tools: list[str] | None = None,
    ) -> tuple[list[Part], list[str]]:
        """Parts for a change, and the files that are shown to be edited. ``tools``: what the model may ask for or report in this step."""
        about, ours = self.about(run, item), self.evidence.from_task(run["id"])
        if result is not None:
            unknown = self.unknown(run, item, verdict)
            result = testing.without(result, unknown)
            if verdict is not None:
                verdict = replace(verdict, still_failing=[t for t in verdict.still_failing if not unknown(t)])
        graph = self.repo.graph(run["copy_id"])
        targets = self.targets(run, item, graph)
        where: dict[str, list[int]] = {}
        made: list[str] = []
        if result is not None:
            for f in result.failures:
                for m in re.finditer(r"([\w./-]+\.\w+)(?::|\", line )(\d+)", f"{f.where}\n{f.excerpt}"):
                    p = m.group(1).removeprefix("/workspace/").removeprefix("./")
                    if p in graph.role:
                        where.setdefault(p, []).append(int(m.group(2)))
            # A right test can fail because of an earlier step. An assertion does not name the file with the mistake.
            tests = {p for p in (*targets, *where) if graph.role[p] == "test"}
            made = [p for p in self._made(run, graph, tests) if p not in targets]
            targets = list(dict.fromkeys(targets + [p for p in where if graph.role[p] != "test"] + made))
            about += "\n" + "\n".join(f"{f.test} {f.message}" for f in result.failures[:5])
        covers = loads(item["covers_json"], [])
        guessed = not self._stated(item, graph)
        trail, failed = self.trail(run, item, graph, result, verdict)
        follow = bool(trail) and guessed and result is None  # better than files that share words with the task
        parts = self.task(run, opts, about=about, spec_tokens=int(room * 0.3))
        if hidden := self.hidden_points(run, parts, covers):
            parts.append(hidden)
        parts += self.memories(run, about, int(room * 0.06))
        shown: set[str] = set()
        for i, p in enumerate(targets[:12]):
            part = self._passed(run, p, trail[p], rank=1 if i < 4 else 2) if follow and p in trail and p not in self._changed(run) else self.file_part(
                run,
                p,
                title="Files",
                why="part of this step, named in the test output"
                if p in where
                else "changed earlier in this run, used by the failing test"
                if p in made
                else "part of this step",
                rank=1 if i < 4 else 2,
                about=about,
                lines=where.get(p),
            )
            if part:
                parts.append(part)
                shown.add(p)
        for p in [q for q in trail if q not in shown]:
            if part := self._passed(run, p, trail[p], rank=3):
                parts.append(part)
                shown.add(p)
        tests = list(
            dict.fromkeys(
                [p for p in (*where, *failed) if graph.role[p] == "test"]
                # Tests that were written from the task are kept from the author of the change until one of them fails.
                + [t for p in ([] if follow else targets) for t in graph.tests_for(p) if t not in ours]
            )
        )
        for p in [t for t in tests if t not in shown][:4]:
            if p in ours:
                if text := self.known_tests(run, item, p, result):
                    body = data_block(p, text, "only the tests that fail; this step cannot change them")[0]
                    parts.append(Part("file", "Files", body, p, sha256(text.encode()), "excerpt", "tests from the task that fail", rank=2))
                    shown.add(p)
                continue
            part = self.file_part(
                run,
                p,
                title="Files",
                why="tests of these files",
                rank=2 if p in where else 3,
                about=about,
                lines=where.get(p),
            )
            if part:
                parts.append(part)
                shown.add(p)
        before = loads(item["depends_json"], [])  # a test needs to see what it tests, also while its file does not exist yet
        near = [
            p
            for r in self.db.query("SELECT key, files_json FROM agent_items WHERE run_id=? ORDER BY seq", (run["id"],))
            if r["key"] in before
            for p in loads(r["files_json"], [])
            if p in graph.role
        ]
        near += [p for p in self._changed(run) if p in graph.role]
        if not follow:
            near += [q for p in targets[:4] for q in sorted(graph.imports.get(p, set()) | graph.imported_by.get(p, set()))]
            near += [p for p, _, _ in graph.rank(about, 6)]
        if item["role"] != "documenter" and not any(r["type"] == "docs" and (not covers or r["key"] in covers) for r in self.req.active(run["id"])):
            near = [p for p in near if graph.role[p] != "docs" or p in run["request_text"]]
        spare, small = min(NEAR_TOKENS, room // 6), self.small(run, room)
        lines = {f["path"]: f["lines"] for f in self.repo.files(run["copy_id"])}
        if small:
            near += [p for p, r in sorted(graph.role.items()) if r in ("source", "config") and lines.get(p)]
        # Without a plan the files of the step are only a guess. Then no other file may look like one that must not be changed.
        for p in [q for q in dict.fromkeys(near) if q not in shown and q not in ours][: None if small else 6]:
            program = graph.role[p] in ("source", "config")
            whole = small and program or lines.get(p, 0) <= SMALL_FILE_LINES and lines.get(p, 0) * 8 <= spare
            part = self.file_part(
                run,
                p,
                title="Files" if guessed and whole and program else "Other files" if guessed else "Other files, only to look at",
                why="used by or similar to these files",
                rank=5,
                outline_only=not whole,
            )
            if part:
                if whole and not (small and program):
                    spare -= part.tokens
                parts.append(part)
                shown.add(p)
        ov = self.overview(run, targets, 600)
        # A list of files says nothing new if every file is in the request.
        if ov and any(n and p not in shown and p not in ours for p, n in lines.items()):
            parts.append(ov)
        done = self.db.query(
            "SELECT seq, title, status FROM agent_items WHERE run_id=? AND seq<? AND role!='acceptance_author' ORDER BY seq",
            (run["id"], item["seq"]),
        )
        if done:
            parts.append(
                Part(
                    "progress",
                    "Steps before this one",
                    "\n".join(f"- {r['title']} ({r['status']})" for r in done),
                    rank=4,
                )
            )
        tried = self.db.query(
            "SELECT text FROM agent_notes WHERE run_id=? AND item_id=? AND kind='failed_attempt' ORDER BY created_at DESC LIMIT 3",
            (run["id"], item["id"]),
        )
        if tried:
            parts.append(
                Part(
                    "attempts",
                    "What was tried before and did not work",
                    data_block("earlier attempts", "\n".join(f"- {r['text']}" for r in reversed(tried)))[0],
                    rank=2,
                )
            )
        if result is not None:
            head = f"{finding}\n" if finding else ""
            text = testing.digest(result, verdict, max_chars=max(1500, int(room * 0.3 * 4)))
            body = head + data_block("test output", text)[0]
            title = "Test result after your last change"
            sizes = [body, *(head + data_block("test output", testing.digest(result, verdict, max_failures=1, max_chars=n))[0] for n in (1200, 400))]
            part = None
            for i in (2, 1, 0):  # without the result nobody can correct anything, so its shortest form always has to fit
                part = Part("test_result", title, sizes[i], mode="excerpt" if i else "complete", rank=0, required=True, smaller=part)
            assert part is not None
            parts.append(part)
        elif (now_failing := self.failing(run)) is not None:
            text = testing.digest(now_failing, max_failures=3, max_chars=max(1200, int(room * 0.15 * 4)))
            body, _ = data_block("test output", text)
            title = "Tests that fail at the moment, before your change"
            parts.append(Part("test_result", title, body, rank=3))
        said = self.db.query(
            "SELECT text FROM agent_notes WHERE run_id=? AND item_id=? AND kind='decision' AND source='user' ORDER BY created_at",
            (run["id"], item["id"]),
        )
        others = [r["seq"] for r in self.db.query("SELECT seq FROM agent_items WHERE run_id=? AND role!='acceptance_author' ORDER BY seq", (run["id"],))]
        others = others or [item["seq"]]
        if len(others) == 1 and (not item["description"].strip() or item["description"].strip() == run["request_text"].strip()[:3000]):
            step = "Do the whole task."
        else:
            step = f"Step {others.index(item['seq']) + 1} of {len(others)}: {item['title']}\n\n{item['description']}".strip()
            if covers and len(others) > 1:
                step += f"\n\nThis step is for {span(covers)}. The other points belong to other steps."
        named = [p for p in loads(item["files_json"], []) if not p.endswith("/")]
        if named and result is None:
            step += "\n\nFiles of this step: " + ", ".join(
                p if p in graph.role else f"{p} (does not exist yet)" for p in named[:12]
            )
            step += ". Leave files that stay as they are out of your answer."
        if result is None and item["role"] == "implementer" and len(others) == 1 and self._holds_already(run):
            step += (
                "\n\nTests were written from the task, and all of them pass before any change. So the program may already do what is asked for."
                " Compare the points with the files. If nothing is missing, change nothing and answer only with a report_done line."
            )
        if not shown and ov and result is None:
            step += "\n\nNo file could be told from the words of the task. Find the right one first: read or search with the lines described above."
        if made:
            step += (
                f"\n\nThe mistake can be in the test or in {', '.join(made)}, which an earlier step changed. Compare both with the task:"
                " if the test demands what the task says, leave the test as it is and correct the code."
            )
            last = self._patches(run)[:1]
            if item["repairs"] > 1 and last and all(graph.role.get(p, "test") == "test" for p in last[0]):
                step += f" Your last correction changed only tests and they still fail, so look for the mistake in {', '.join(made)} now."
        if result is not None and (failing := self._failing_points(run, result)):
            step += (
                "\n\nThese tests were written from the task before your change, and the user approved them. They fail for:\n"
                + "\n".join(failing)
                + "\nRead these points again and correct the program. You cannot change these tests."
                + (" If a test demands something that contradicts the task, answer only with the report_wrong_test line." if "report_wrong_test" in (tools or []) else "")
            )
        if said:
            step += "\n\nThe user looked at your earlier change and said:\n" + "\n".join(
                f"- {r['text']}" for r in said
            )
        if result is not None and (lost := self._lost(run, result)):
            parts.append(lost)
        parts.append(Part("step", "Current step", step, required=True))
        return parts, targets

    def _passed(self, run: dict[str, Any], path: str, spans: list[tuple[int, int]], *, rank: int) -> Part | None:
        """The definitions of a file that a failing test runs through."""
        text = self.text_of(run["copy_id"], path)
        if text is None:
            return None
        body, lines = excerpt(redact(text)[0], spans, pad=0)
        whole = lines >= text.count("\n") * 0.8
        body, _ = data_block(path, text) if whole else data_block(path, body, "excerpt: what the failing test runs through")
        return Part("file", "Files", body, path, sha256(text.encode()), "complete" if whole else "excerpt", "the failing test runs through it", rank=rank)

    def trail(
        self, run: dict[str, Any], item: dict[str, Any], graph: Graph, result: testing.Result | None, verdict: testing.Verdict | None
    ) -> tuple[dict[str, list[tuple[int, int]]], list[str]]:
        """Where a failing test leads, and the files of these tests. An assertion names the test and not the place of the mistake, which
        can be several calls away. Before the change only for tests that the task is about; afterwards for those that still fail."""
        if self.small(run, 10**9):
            return {}, []  # the whole program is in the request
        if result is None:
            failed = self.failing(run) if item["role"] == "implementer" else None
            tests = failed.failures if failed else []
            named = [f for f in tests if re.split(r"::|\.", f.test.split("[")[0])[-1] in run["request_text"]]
            tests = named or (tests if run["kind"] == "bugfix" and len(tests) <= 3 else [])
        else:
            tests = [f for f in result.failures if verdict and f.test in verdict.still_failing]
        starts = []
        for f in tests[:3]:
            path, _, name = f.test.split("[")[0].partition("::")
            line = f.where.rpartition(":")[2] if f.where.startswith(path) else ""
            starts.append((path, name.replace("::", "."), int(line) if line.isdigit() else 0))
        starts = [s for s in starts if s[0] in graph.role]
        # After a change its files are in the request as a whole. What is still wrong is usually near them.
        return graph.trail(starts) if result is None else graph.trail(starts, files=6, most=12), list(dict.fromkeys(s[0] for s in starts))

    def _holds_already(self, run: dict[str, Any]) -> bool:
        """Did every test that was written from the task pass before the change?"""
        rows = self.db.query("SELECT before FROM agent_tests WHERE run_id=? AND status='active' AND origin='acceptance'", (run["id"],))
        return bool(rows) and all(r["before"] == "passed" for r in rows)

    def _failing_points(self, run: dict[str, Any], result: testing.Result) -> list[str]:
        """The requirements whose tests fail, in the words of the task."""
        rows = {r["key"]: r for r in self.req.active(run["id"])}
        files = self.evidence.from_task(run["id"])
        tests = [t for t in result.failed_ids if testing.in_files(t, files) or t in files]
        keys = list(dict.fromkeys(k for t in tests for k in acceptance.keys_of(t)))
        return [f"- [{k}] {' '.join(rows[k]['text'].split())[:600]}" for k in keys if k in rows] or ["- (the test file cannot be loaded)"] * bool(tests)

    def used_by(self, run: dict[str, Any], path: str, name: str) -> list[str]:
        """Files that import this file and mention the name. The tests from the task are not named."""
        users, ours = self.repo.graph(run["copy_id"]).imported_by.get(path, set()), self.evidence.from_task(run["id"])
        return sorted({"a test" if r["path"] in ours else r["path"] for r in self.repo.references(run["copy_id"], name, 500) if r["path"] in users})

    def _lost(self, run: dict[str, Any], result: testing.Result) -> Part | None:
        """Definitions that this run removed and that the failing tests name. The files as they are now do not show what is missing."""
        said = set(re.findall(r"\w+", "\n".join(f"{f.test} {f.message} {f.excerpt}" for f in result.failures[:10])[:20_000]))
        found: list[str] = []
        rows = self.db.query("SELECT path, content FROM agent_base_files WHERE run_id=? AND content IS NOT NULL AND sha256!='' ORDER BY path", (run["id"],))
        for r in rows:
            now = analyze(r["path"], self.text_of(run["copy_id"], r["path"]) or "")
            there = {s.qualname for s in now.symbols}
            lines = redact(r["content"])[0].split("\n")
            gone = [s for s in analyze(r["path"], r["content"]).symbols if s.qualname not in there and s.name in said and s.kind in ("function", "class", "method")]
            found += [f"{r['path']}, line {s.line}:\n" + "\n".join(lines[s.line - 1 : min(s.end_line, s.line + 59)]) for s in gone]
        if not found:
            return None
        body, _ = data_block("original text", "\n\n".join(found[:4]))
        return Part("removed", "Removed by an earlier change of this run, and still needed by the failing tests", body, rank=1)

    def _changed(self, run: dict[str, Any]) -> list[str]:
        """Files that this run changed, the last one first."""
        return list(dict.fromkeys(p for files in self._patches(run) for p in files))

    def _patches(self, run: dict[str, Any]) -> list[list[str]]:
        rows = self.db.query("SELECT files_json FROM patches WHERE project_id=? AND status='applied' ORDER BY rowid DESC", (run["copy_id"],))
        return [[f["path"] for f in loads(r["files_json"], [])] for r in rows]

    def _made(self, run: dict[str, Any], graph: Graph, tests: set[str]) -> list[str]:
        """Files other than tests that this run changed and that these tests use, directly or through other files."""
        used, edge = set(tests), set(tests)
        for _ in range(3):
            edge = {q for p in edge for q in graph.imports.get(p, ())} - used
            used |= edge
        return [p for p in self._changed(run) if graph.role.get(p) not in (None, "test", "docs") and (p in used or tests & set(graph.tests_for(p)))][:4]

    def failing(self, run: dict[str, Any]) -> testing.Result | None:
        """The last test run of this content if tests failed in it, otherwise the run before any change. Tests that were written from the
        task fail before the change; the author of the change is not told what is in them."""
        result, ours = loads(run["result_json"], {}), self.evidence.from_task(run["id"])
        for stored in (result.get("last_result"), loads(run["baseline_json"], None)):
            if stored:
                r = testing.Result.from_dict(stored)
                assert r is not None
                r = testing.without_files(r, ours)
                r.failures = [f for f in r.failures if not any(p.rsplit("/", 1)[-1].removesuffix(".py") in f"{f.message}{f.excerpt}" for p in ours)]
                return r if r.failures else None
        return None


def _dropped(r: dict[str, Any]) -> bool:
    """Did a person say that this point is not wanted? What the application itself took for excluded stands in the task and speaks for itself."""
    return r["decision"] in ("waived", "not_applicable") or r["type"] == "excluded" and r["rev"] > 1


def span(keys: list[str]) -> str:
    """R1, R2, R3, R5 as ``R1 to R3, R5``."""
    out: list[list[int]] = []
    for n in sorted({int(k[1:]) for k in keys}):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"R{a}" if a == b else f"R{a}, R{b}" if b == a + 1 else f"R{a} to R{b}" for a, b in out)
