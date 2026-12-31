"""What was observed about each requirement, and what follows from it.

Nothing a model says raises a state here. A requirement counts as shown only if a test that names it passed for exactly the
present content of the working copy, makes an assertion, and either failed without the change or states what was true before and has to stay true; if
the application could look it up itself; or if a person confirmed it for this content. When a file changes, all of this is void.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Callable
from typing import Any

from ..db import Database, dumps, loads, new_id, now
from . import acceptance
from .repomap import definition, language_of, role_of
from .requirements import SOURCES, TESTABLE, TYPES, Requirements
from .testing import Result, Verdict

STATES = {
    "open": "not started",
    "planned": "planned",
    "test_ready": "a test is ready",
    "implemented": "changed, not verified",
    "weak": "its test also passes without the change",
    "indirect": "no test of its own",
    "verified": "verified",
    "confirmed": "confirmed by you",
    "look": "changed, please look at it",
    "failed": "failed",
    "outdated": "to be tested again",
    "blocked": "left out or stopped",
    "waived": "waived by you",
    "not_applicable": "does not apply",
    "excluded": "not part of the task",
    "context": "explanation",
}
SHOWN = ("verified", "confirmed")
RECHECKS = 2  # comparisons of a test with the task that gave no usable answer, before the test counts as it is
ASIDE = ("waived", "not_applicable", "excluded", "context")
ORIGINS = {
    "acceptance": "written from the task before the change",
    "owner": "named by you",
    "change": "written with the change",
    "project": "test of the project",
}
LEVELS = {
    "verified": "Every requirement is verified.",
    "look": "Everything that can be tested is verified. The rest needs your eyes.",
    "partial": "Only a part of the requirements is verified.",
    "unverified": "No requirement is verified.",
    "failed": "Something that was asked for does not work.",
    "empty": "Nothing was changed.",
}
# "Add `mean(values)` to calc/prices.py." and "Correct `mean`." say nothing that the other points do not say more exactly, so their tests show it.
# Every word more is a wish of its own.
_DECLARES = re.compile(
    r"^(?:please |also )?(?:add|write|create|implement|introduce|provide|define|correct|fix|repair|change|extend|adapt|update|improve)(?: an?| the)?(?: new)?(?: (?:function|method|class|module|command|constant|helper|exception|type))? `[^`]+`"
    r"(?:(?: to| in| into| of)(?: the)?(?: new)?(?: (?:file|module|class|package))? (?:`[^`]+`|[\w./-]+\.py|[\w/]+))?[.:]?$",
    re.I,
)


class Evidence:
    def __init__(self, db: Database, requirements: Requirements) -> None:
        self.db = db
        self.req = requirements

    # -- tests ---------------------------------------------------------------------------------------------------------
    def tests(self, run_id: str) -> list[dict[str, Any]]:
        out = []
        for r in self.db.query("SELECT * FROM agent_tests WHERE run_id=? AND status='active' ORDER BY created_at, path, name", (run_id,)):
            d = dict(r)
            d["info"] = loads(d.pop("info_json"), {})
            out.append(d)
        return out

    def register(
        self, run: dict[str, Any], path: str, text: str | None, *, origin: str, provider_id: str | None = None, model: str | None = None,
        revs: dict[str, int] | None = None, renewed: set[str] | None = None,
    ) -> int:
        """Take over the tests of an approved file. ``revs``: the wording of each requirement when the file was written. An unchanged test
        keeps what is known about it, also for which wording it was written: if that has changed since, the test says nothing about the new
        one, unless it is among those that were written again (``renewed``, ``*`` for all). Without ``revs`` the file is an earlier state that came back."""
        task = f"{run['request_text']}\n{run['spec_text']}\n" + "\n".join(r["text"] for r in self.req.rows(run["id"]))
        try:
            found = acceptance.read_tests(text or "", task) if path.endswith(".py") else []
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            found = []
        rows = {r["key"]: r for r in self.req.rows(run["id"])}
        have = {(t["name"], t["requirement"]): t for t in self.tests(run["id"]) if t["path"] == path and t["origin"] != "owner"}
        once = {} if revs is not None else {
            (r["name"], r["requirement"], r["body_sha256"]): dict(r)
            for r in self.db.query("SELECT * FROM agent_tests WHERE run_id=? AND path=? AND status='replaced' AND origin!='owner' ORDER BY created_at", (run["id"], path))
        }
        there = self.of_before(run["id"], path) if origin == "change" else set()
        t, n = now(), 0
        with self.db.tx() as c:
            for w in found:
                for key in w.keys:
                    if key not in rows or w.name in there:
                        continue
                    n += 1
                    old = have.pop((w.name, key), None)
                    rev, before = (revs or {}).get(key, rows[key]["rev"]), ""
                    if old and old["body_sha256"] == w.sha256:
                        if renewed and renewed & {w.name, "*"} and rev > old["requirement_rev"]:
                            c.execute("UPDATE agent_tests SET requirement_rev=? WHERE id=?", (rev, old["id"]))
                        continue
                    if known := once.get((w.name, key, w.sha256)):
                        rev, before = known["requirement_rev"], known["before"]
                    info = {**w.info(), "source": w.source[:4000]}
                    if old:  # one comparison for each test, not for each version of it
                        info |= {k: old["info"][k] for k in ("rechecked", "unclear", "corrected", "verdicts") if k in old["info"]}
                    if old:
                        c.execute("UPDATE agent_tests SET status='replaced' WHERE id=?", (old["id"],))
                    c.execute(
                        "INSERT INTO agent_tests(id, run_id, requirement, requirement_rev, path, name, origin, body_sha256, before, info_json, provider_id, model, created_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (new_id("at_"), run["id"], key, rev, path, w.name, old["origin"] if old else origin, w.sha256, before, dumps(info), provider_id, model, t),
                    )
            for old in have.values():  # no longer in the file
                c.execute("UPDATE agent_tests SET status='replaced' WHERE id=?", (old["id"],))
        return n

    def own(self, run: dict[str, Any], key: str, path: str, name: str, text: str | None, *, content: str = "", last: Result | None = None, before: Result | None = None) -> None:
        """A test that a person names for a requirement. ``last``: a run of exactly the present files (``content``), if there is one."""
        r = self.req.get(run["id"], key)
        try:
            found = next((t for t in acceptance.read_tests(text or "") if t.name in (name, name.replace(".", "::"))), None)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            found = None
        if found is None:
            raise ValueError(f"{path} has no test {name}")
        if not found.asserts:
            raise ValueError(f"{name} makes no assertion, so it cannot show anything")
        t = {"path": path, "name": found.name}
        first = _outcome(t, before)[0] if before is not None else ""
        with self.db.tx() as c:
            c.execute("UPDATE agent_tests SET status='replaced' WHERE run_id=? AND requirement=? AND path=? AND name=?", (run["id"], key, path, found.name))
            c.execute(
                "INSERT INTO agent_tests(id, run_id, requirement, requirement_rev, path, name, origin, body_sha256, before, info_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (new_id("at_"), run["id"], key, r["rev"], path, found.name, "owner", found.sha256, first if first in ("passed", "failed") else "", dumps({**found.info(), "source": found.source[:4000]}), now()),
            )
            if last is not None and content:
                outcome, detail = _outcome(t, last)
                self._row(c, run, key, r["rev"], "test", f"{path}::{found.name}", "owner", "failed" if outcome == "not_loaded" else outcome, detail, content, None)

    def refresh_named(self, run_id: str, read: Callable[[str], str | None]) -> None:
        """A test that a person named was changed since: with an approval, but it is no longer the test that was named."""
        texts: dict[str, dict[str, str]] = {}
        for t in self.tests(run_id):
            if t["origin"] == "owner":
                if t["path"] not in texts:
                    texts[t["path"]] = {w.name: w.sha256 for w in tests_of(read(t["path"]))}
                if texts[t["path"]].get(t["name"]) != t["body_sha256"]:
                    self.db.execute("UPDATE agent_tests SET status='replaced' WHERE id=?", (t["id"],))

    def ours(self, run_id: str, result: Result) -> dict[str, str]:
        """Failed names of a run that belong to approved tests: name in the output → ``path::name``, or only the path if the file
        could not be loaded."""
        out = {}
        for t in self.tests(run_id):
            if t["origin"] in ("acceptance", "owner"):
                for i in result.failed_ids:
                    if _same(t, i):
                        out[i] = f"{t['path']}::{t['name']}"
                    elif _is_file(t, i):
                        out[i] = t["path"]
        return out

    def from_task(self, run_id: str) -> set[str]:
        """Files with tests that were written from the task of this run. Their name says nothing: a finished run leaves such a file in the
        project, and for the next run it is a test like any other."""
        out = {r["path"] for r in self.db.query("SELECT DISTINCT path FROM agent_tests WHERE run_id=? AND origin='acceptance'", (run_id,))}
        for r in self.db.query("SELECT files_json FROM agent_items WHERE run_id=? AND role='acceptance_author'", (run_id,)):
            out |= set(loads(r["files_json"], []))
        return out

    def outdated(self, run_id: str, result: Result) -> set[str]:
        """Names in an earlier run of the tests that nobody has to find in the next one: the person agreed to leave this test out, or to correct
        an expected value, which can be a part of the name of a case."""
        now_ = self.tests(run_id)
        there = {(t["path"], t["name"]) for t in now_ if not t["info"].get("corrected") or t["info"].get("given")}
        old = [t for t in self.db.query("SELECT * FROM agent_tests WHERE run_id=? AND status='replaced' AND origin='acceptance'", (run_id,)) if (t["path"], t["name"]) not in there]
        old += [t for t in now_ if t["origin"] == "acceptance" and t["info"].get("corrected") and not t["info"].get("given")]
        return {i for i in (*result.passed_ids, *result.failed_ids, *result.skipped_ids) if any(_same(t, i) for t in old)}

    def of_before(self, run_id: str, path: str) -> set[str]:
        """Tests that a file already had before the run. A number in their name belongs to the task of an earlier run."""
        text = self.db.scalar("SELECT content FROM agent_base_files WHERE run_id=? AND path=? AND sha256!=''", (run_id, path))
        return {t.name for t in tests_of(text)} if text else set()

    def rechecked(self, run_id: str, *, confirmed: bool = False) -> set[str]:
        """Tests that were compared with the task as a whole, before the change or because their file cannot be loaded, and are not compared like
        this again: the comparison said that they are right
        (``confirmed``), or it gave no answer twice."""
        return {
            f"{t['path']}::{t['name']}"
            for t in self.tests(run_id)
            if t["info"].get("rechecked") is True or not confirmed and (t["info"].get("unclear") or 0) >= RECHECKS
        }

    def protected(self, run_id: str) -> dict[str, set[str]]:
        """Approved tests that nobody may change without asking: path → names."""
        out: dict[str, set[str]] = {}
        for t in self.tests(run_id):
            if t["origin"] in ("acceptance", "owner"):
                out.setdefault(t["path"], set()).add(t["name"])
        return out

    def _mark(self, run_id: str, path: str, names: set[str] | None, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        """``names``: ``None`` for every test of the file. An empty set changes nothing."""
        with self.db.tx() as c:
            for t in self.tests(run_id):
                if t["path"] == path and (names is None or t["name"] in names):
                    c.execute("UPDATE agent_tests SET info_json=? WHERE id=?", (dumps({**t["info"], **change(t["info"])}), t["id"]))

    def _info(self, run_id: str, path: str, name: str) -> list[dict[str, Any]]:
        return [t["info"] | {"origin": t["origin"]} for t in self.tests(run_id) if t["path"] == path and t["name"] == name]

    def mark_rechecked(self, run_id: str, path: str, names: set[str] | None, *, clear: bool) -> None:
        """``clear``: the model said that the test demands what the task says, or sent another version. No answer proves nothing about the test."""
        self._mark(run_id, path, names, lambda i: {"rechecked": True} if clear else {"unclear": (i.get("unclear") or 0) + 1})

    def mark_verdicts(self, run_id: str, path: str, name: str, found: dict[str, str | None]) -> None:
        """What was found out about single assertions of a test (``arbiter.Question.mark``, ``arbiter.place``). ``None``: no answer that can be read;
        an empty text: none yet, it may be asked again."""
        self._mark(run_id, path, {name}, lambda i: {"verdicts": {**(i.get("verdicts") or {}), **{m: "unread" if v is None else v for m, v in found.items()}}})

    def mark_unsure(self, run_id: str, path: str, sure: dict[str, bool]) -> None:
        """Tests that failed after the change: is it confirmed what they expect? If not, passing later is no proof."""
        for name, ok in sure.items():
            self._mark(run_id, path, {name}, lambda i, ok=ok: {"unsure": not ok})  # type: ignore[misc]

    def verdicts(self, run_id: str, path: str, name: str) -> dict[str, str]:
        return {m: v for i in self._info(run_id, path, name) for m, v in (i.get("verdicts") or {}).items()}

    def mark_aside(self, run_id: str, path: str, names: set[str]) -> None:
        """A person was asked to leave these tests out. That is asked once. If they agree, the test disappears from the file, and the mark
        says why."""
        self._mark(run_id, path, names, lambda i: {"aside": True})

    def mark_later(self, run_id: str, path: str, names: set[str]) -> None:
        """A part of what these tests expect is confirmed, a part is not. The program is corrected first, then a person is asked about the rest."""
        self._mark(run_id, path, names, lambda i: {"later": True})

    def is_later(self, run_id: str, path: str, name: str) -> bool:
        return any(i.get("later") for i in self._info(run_id, path, name))

    def mark_corrected(self, run_id: str, path: str, names: set[str]) -> None:
        """A corrected value is proposed. The test may fail at its next line, which is another question, but not without end."""
        self._mark(run_id, path, names, lambda i: {"corrected": (i.get("corrected") or 0) + 1})

    def corrected(self, run_id: str, path: str, name: str) -> int:
        return max([i.get("corrected") or 0 for i in self._info(run_id, path, name)], default=0)

    def mark_given(self, run_id: str, path: str, names: set[str], why: str) -> None:
        """``why``: ``person`` wrote, edited or kept these tests; ``example``: the application took them over from the task word for word."""
        self._mark(run_id, path, names, lambda i: {"given": why})

    def given(self, run_id: str, path: str, name: str) -> str:
        """Why no model may doubt this test. Empty for a test that a model wrote. The name of a test proves nothing."""
        return next((i.get("given") or "person" for i in self._info(run_id, path, name) if i["origin"] == "owner" or i.get("given")), "")

    def is_aside(self, run_id: str, path: str, name: str) -> bool:
        return any(i.get("aside") for i in self._info(run_id, path, name))

    def left_out(self, run_id: str) -> dict[str, list[str]]:
        """For each requirement the tests that a person agreed to leave out, for its present wording."""
        there = {(t["path"], t["name"]) for t in self.tests(run_id)}
        revs = {r["key"]: r["rev"] for r in self.req.rows(run_id)}
        out: dict[str, list[str]] = {}
        for t in self.db.query("SELECT * FROM agent_tests WHERE run_id=? AND status='replaced' AND origin='acceptance' ORDER BY created_at", (run_id,)):
            if loads(t["info_json"], {}).get("aside") and (t["path"], t["name"]) not in there and revs.get(t["requirement"]) == t["requirement_rev"]:
                if t["name"] not in out.setdefault(t["requirement"], []):
                    out[t["requirement"]].append(t["name"])
        return out

    # -- observing -----------------------------------------------------------------------------------------------------
    def before(self, run: dict[str, Any], result: Result, needs: Callable[[str], dict[str, list[str]]] = lambda path: {}) -> None:
        """A run without the change: which tests notice that something is missing? ``needs(path)``: for each test of a file the names that do
        not exist without the change. A file that cannot be loaded says nothing about its tests, except about those that need such a name."""
        for t in self.tests(run["id"]):
            outcome = _outcome(t, result)[0]
            if outcome == "not_loaded" and t["before"] == "" and needs(t["path"]).get(t["name"]):
                outcome = "failed"
            if t["before"] == "" and outcome in ("passed", "failed", "not_loaded"):
                self.db.execute("UPDATE agent_tests SET before=? WHERE id=?", (outcome, t["id"]))

    def record(
        self, run: dict[str, Any], result: Result, verdict: Verdict, content: str, execution_id: str | None, before: Result | None, read: Callable[[str], str | None] = lambda path: None
    ) -> None:
        """A run of the present content. One row for each test and requirement, and one for the tests that existed before."""
        rows = {r["key"]: r for r in self.req.active(run["id"])}
        with self.db.tx() as c:
            c.execute("DELETE FROM agent_evidence WHERE run_id=? AND content=? AND kind IN ('test','existing')", (run["id"], content))
            for t in self.tests(run["id"]):
                if t["requirement"] in rows:
                    outcome, detail = _outcome(t, result)
                    outcome = "failed" if outcome == "not_loaded" else outcome
                    self._row(c, run, t["requirement"], t["requirement_rev"], "test", f"{t['path']}::{t['name']}", t["origin"], outcome, detail, content, execution_id)
            named = {f"{t['path']}::{t['name']}" for t in self.tests(run["id"])}
            still = set(result.passed_ids)
            old = [i for i in (before.passed_ids if before else []) if i.split("[")[0] not in named and i in still]
            broken = [i for i in (*verdict.regressions, *verdict.lost) if i.split("[")[0] not in named]
            sources: dict[str, dict[str, str]] = {}
            for r in rows.values() if (old or broken) and verdict.compared else ():
                if r["type"] != "compatibility":
                    continue
                outcome = "supports"
                text = f"{len(old)} test(s) of the project passed before and still pass; whether one of them looks at this cannot be told"
                if broken:
                    outcome, text = "failed", f"passed before, not now: {', '.join(broken[:5])}"
                elif names := acceptance.names_in(r["text"]):
                    using = [i for i in old if names <= _words_of(i, sources, read)]
                    if using:
                        outcome, text = "passed", f"{len(using)} test(s) of the project that use {', '.join(sorted(names)[:4])} passed before and still pass, for example {using[0]}"
                self._row(c, run, r["key"], r["rev"], "existing", "tests of the project", "project", outcome, text, content, execution_id)

    @staticmethod
    def _row(c: Any, run: dict[str, Any], key: str, rev: int, kind: str, subject: str, origin: str, outcome: str, detail: str, content: str, execution_id: str | None) -> None:
        c.execute(
            "INSERT INTO agent_evidence(id, run_id, requirement, requirement_rev, kind, subject, origin, outcome, detail, content, execution_id, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (new_id("ev_"), run["id"], key, rev, kind, subject[:400], origin, outcome, detail[:1000], content, execution_id, now()),
        )

    def look_up(self, run: dict[str, Any], changes: list[dict[str, Any]], content: str, *, project_imports: set[str], tested: Result | None) -> None:
        """Requirements that need no test and no model: which files changed, what they import, whether there are new tests."""
        from_task = self.from_task(run["id"])
        with self.db.tx() as c:
            c.execute("DELETE FROM agent_evidence WHERE run_id=? AND content=? AND kind='check'", (run["id"], content))
            for r in self.req.active(run["id"]):
                found = _check(r, changes, project_imports, tested, run["kind"], from_task)
                if found:
                    self._row(c, run, r["key"], r["rev"], "check", "looked up by the application", "app", *found, content, None)

    def inspected(self, run: dict[str, Any], key: str, outcome: str, detail: str, content: str, who: str) -> None:
        r = self.req.get(run["id"], key)
        with self.db.tx() as c:
            c.execute("DELETE FROM agent_evidence WHERE run_id=? AND content=? AND kind='inspection' AND requirement=?", (run["id"], content, key))
            self._row(c, run, key, r["rev"], "inspection", who, "model", outcome, detail, content, None)

    # -- deriving ------------------------------------------------------------------------------------------------------
    def table(self, run: dict[str, Any], content: str) -> list[dict[str, Any]]:
        """Each requirement with its state, what it rests on, and what remains to be done. ``content``: fingerprint of the present
        files; empty if there are none yet."""
        rows = self.req.rows(run["id"])
        tests, items = self.tests(run["id"]), [dict(i) for i in self.db.query("SELECT * FROM agent_items WHERE run_id=? ORDER BY seq", (run["id"],))]
        seen: dict[str, list[dict[str, Any]]] = {}
        for e in self.db.query("SELECT * FROM agent_evidence WHERE run_id=? ORDER BY created_at", (run["id"],)):
            seen.setdefault(e["requirement"], []).append(dict(e))
        revs, out_ = {r["key"]: r["rev"] for r in rows}, self.left_out(run["id"])
        passing = [
            t for t in tests
            if t["before"] == "failed" and t["info"].get("asserts", 1) and t["requirement_rev"] == revs.get(t["requirement"])
            and any(e["kind"] == "test" and e["subject"] == f"{t['path']}::{t['name']}" and e["outcome"] == "passed" and e["content"] == content for e in seen.get(t["requirement"], []))
        ]
        out = []
        for r in rows:
            mine = [t for t in tests if t["requirement"] == r["key"]]
            facts = [e for e in seen.get(r["key"], []) if e["requirement_rev"] == r["rev"]]
            steps = [i for i in items if r["key"] in loads(i["covers_json"], []) and i["role"] != "acceptance_author"]
            current = [t["info"].get("source", "") for t in mine if t["requirement_rev"] == r["rev"]]
            missing = acceptance.gaps(r["text"], current) if current and r["type"] in TESTABLE else []
            state, why, todo = _state(r, mine, [e for e in facts if e["content"] == content and content], facts, steps, passing, content, bool(items), missing)
            gone = out_.get(r["key"])
            if state == "outdated" and gone and not mine and not r["decision"]:
                state, todo = "implemented", "Read the change, and confirm the requirement if it is right."
                why = f"Its test {', '.join(gone[:3])} failed and was left out, and nothing else shows it."
            elif state == "verified" and gone and not any(t["origin"] == "owner" for t in mine):
                state, todo = "look", "Look whether the other tests show the whole requirement, and confirm it if the change is right."
                why = f"{why} But {', '.join(gone[:3])} failed and was left out, so what it was to show is not proven."
            elif state == "verified" and (open_ := [t["name"] for t in mine if t["info"].get("unsure") and not t["info"].get("given") and t["requirement_rev"] == r["rev"]]):
                state, todo = "look", "Compare this test with your words, and confirm the requirement if it is right."
                why = f"{why} But {', '.join(open_[:3])} failed after a change, and nobody could confirm what it expects."
            out.append(
                {
                    **{k: r[k] for k in ("key", "text", "quote", "source", "section", "type", "priority", "question", "answer", "decision", "decision_note", "rev")},
                    "type_name": TYPES[r["type"]],
                    "source_name": SOURCES[r["source"]],
                    "state": state,
                    "state_name": STATES[state],
                    "why": why,
                    "todo": todo,
                    "steps": [i["seq"] for i in steps],
                    "not_looked_at": missing,
                    "tests": [
                        {k: t[k] for k in ("path", "name", "origin", "before", "model")}
                        | {"origin_name": ORIGINS.get(t["origin"], t["origin"]), "own_values": t["info"].get("own_values", []), "source": t["info"].get("source", ""), "current": t["requirement_rev"] == r["rev"]}
                        for t in mine
                    ],
                    "evidence": [{k: e[k] for k in ("kind", "subject", "origin", "outcome", "detail", "execution_id", "created_at")} | {"current": e["content"] == content} for e in facts[-12:]],
                }
            )
        return out


def _same(t: dict[str, Any], i: str) -> bool:
    """Does a name in the output of pytest or unittest mean this test?"""
    i = i.split("[")[0]
    if "::" in i:
        return i == f"{t['path']}::{t['name']}"
    dotted = f"{t['path'].removesuffix('.py').replace('/', '.')}.{t['name'].replace('::', '.')}"
    return dotted == i or i.count(".") > t["name"].count("::") and dotted.endswith(f".{i}")


def _is_file(t: dict[str, Any], i: str) -> bool:
    return "::" not in i and (i == t["path"] or i.split(".")[-1] == t["path"].rsplit("/", 1)[-1].removesuffix(".py"))


def _words_of(i: str, known: dict[str, dict[str, str]], read: Callable[[str], str | None]) -> set[str]:
    """Names in the source of a test that a run named. Empty if its source cannot be found."""
    path, _, name = i.split("[")[0].partition("::")
    if not name:
        return set()
    if path not in known:
        known[path] = {t.name: t.source for t in tests_of(read(path)) if t.asserts}
    return set(re.findall(r"[A-Za-z_]\w*", known[path].get(name, "")))


def _outcome(t: dict[str, Any], result: Result) -> tuple[str, str]:
    """What a run of the tests says about one test function (all its parameters together)."""

    def same(i: str) -> bool:
        return _same(t, i)

    if bad := [i for i in result.failed_ids if same(i)]:
        f = next((f for f in result.failures if f.test in bad), None)
        return "failed", " ".join((f.message if f else "").split())[:600]
    passed, skipped = ([i for i in ids if same(i)] for ids in (result.passed_ids, result.skipped_ids))
    if skipped:  # also a single case: it may be the one that matters
        return "skipped", f"{len(skipped)} of its {len(skipped) + len(passed)} cases were skipped or expected to fail" if passed else "the test was skipped"
    if passed:
        return "passed", ""
    if any(_is_file(t, i) for i in result.failed_ids):
        f = next((f for f in result.failures if _is_file(t, f.test)), None)
        return "not_loaded", "the test file could not be loaded: " + " ".join((f.message if f else "").split())[:500]
    return "missing", "the output does not name this test"


def _state(
    r: dict[str, Any],
    tests: list[dict[str, Any]],
    now_: list[dict[str, Any]],
    ever: list[dict[str, Any]],
    steps: list[dict[str, Any]],
    passing: list[dict[str, Any]],
    content: str,
    planned: bool,
    missing: list[str],
) -> tuple[str, str, str]:
    """State, reason and what remains, for one requirement. ``planned``: the steps are decided. ``missing``: what the requirement names and its
    tests do not contain. The order matters: a failure beats everything but a person's decision."""
    if r["type"] in ("context", "excluded"):
        return r["type"], "", ""
    if r["decision"] in ("waived", "not_applicable"):
        return r["decision"], r["decision_note"], ""
    current = [t for t in tests if t["requirement_rev"] == r["rev"]]
    failed = [e for e in now_ if e["outcome"] in ("failed", "contradicts") and e["kind"] != "inspection"]
    if failed:
        return "failed", f"{failed[0]['subject']}: {failed[0]['detail'] or 'failed'}"[:700], "Correct the change, or the test if it does not say what you want."
    if r["decision"] == "confirmed":
        if r["decision_content"] == content and content:
            return "confirmed", r["decision_note"], ""
        return "outdated", "You confirmed this for an earlier version of the files.", "Look at it again."
    passed = [e for e in now_ if e["kind"] == "test" and e["outcome"] == "passed"]
    by_name = {f"{t['path']}::{t['name']}": t for t in current}
    empty = [t for t in current if not t["info"].get("asserts", 1)]
    if passed:
        good = [e for e in passed if e["subject"] in by_name]
        sound = [e for e in good if by_name[e["subject"]] not in empty]
        proof = [e for e in sound if by_name[e["subject"]]["before"] == "failed"]
        named = [e for e in sound if by_name[e["subject"]]["origin"] == "owner"]
        skipped = [e for e in now_ if e["kind"] == "test" and e["outcome"] in ("skipped", "missing")]
        if skipped:
            return "implemented", f"{skipped[0]['subject']}: {skipped[0]['detail']}", "Find out why this test did not run."
        if proof and missing and not named:
            return "look", f"Its tests pass and failed without the change, but none of them contains {', '.join(missing[:4])}.", "Look whether they show the whole requirement. Confirm it, or ask for a test."
        if proof:
            return "verified", f"{len(proof)} test(s) that failed without the change pass" + (f", {len(good) - len(proof)} more pass" if len(good) > len(proof) else "") + ".", ""
        if named:
            return "verified", f"The test that you named passes ({named[0]['subject'].split('::', 1)[1]}).", ""
        if r["type"] == "compatibility" and sound and all(by_name[e["subject"]]["before"] == "passed" for e in sound):
            return "verified", f"{len(sound)} test(s) for this pass, before the change and after it.", ""
        if good and not sound:
            return "implemented", "Its test makes no assertion, so it shows nothing.", "Ask for a test that checks the result."
        if good and all(by_name[e["subject"]]["before"] == "passed" for e in good):
            return "weak", "Its test also passes without the change: either it was true before, or the test shows nothing.", "Decide whether it was true before, or ask for a better test."
        if good and any(by_name[e["subject"]]["before"] == "not_loaded" for e in good):
            return "implemented", "Its test passes, but its file could not be loaded without the change, so nobody knows whether this test would have noticed anything.", "Look at the test."
        if good:
            return "implemented", "Its test passes, but it was never run without the change, so it may pass in any case.", "Look at the test."
        return "outdated", "The wording was changed after its test was written, so the test says nothing about it.", "Ask for a new test, or name one."
    if silent := [e for e in now_ if e["kind"] == "test" and e["outcome"] in ("skipped", "missing")]:
        return "implemented", f"{silent[0]['subject']}: {silent[0]['detail']}", "Run the tests with a command that names every test, for example with pytest -v."
    if any(e["kind"] in ("existing", "check") and e["outcome"] == "passed" for e in now_):
        e = next(e for e in now_ if e["kind"] in ("existing", "check") and e["outcome"] == "passed")
        return "verified", e["detail"], ""
    done = [i for i in steps if i["status"] in ("verified", "unverified")]
    if steps and not done and all(i["status"] in ("skipped", "failed") for i in steps):
        return "blocked", "The step for it was left out or did not succeed.", "Give a hint and continue, or do it yourself."
    if ever and not now_ and any(e["kind"] != "inspection" for e in ever) and done:
        return "outdated", "It was looked at for an earlier version of the files.", "Run the tests again."
    if not done:
        if not current and not steps and planned:
            return "open", "No step is planned for it.", "Ask for it with a remark at the end, name a test that shows it, or confirm it if the change does it already."
        return ("test_ready", "", "") if current else ("planned", "", "") if steps else ("open", "", "")
    if hint := next((e["detail"] for e in now_ if e["kind"] in ("check", "existing") and e["outcome"] == "supports"), ""):
        return "look", hint, "Read the change."
    if r["type"] in TESTABLE and (names := acceptance.names_in(r["text"])):
        uses = sorted({t["requirement"] for t in passing if names <= set(re.findall(r"[A-Za-z_]\w*", t["info"].get("source", "")))})
        if uses:
            if _DECLARES.match(" ".join(r["text"].split())):
                return "verified", f"The tests of {', '.join(uses[:4])} use it, and they failed without the change.", ""
            return "indirect", f"No test of its own; the tests of {', '.join(uses[:4])} use what it names.", "Look at it in the change."
    opinion = next((e for e in reversed(now_) if e["kind"] == "inspection"), None)
    why = f"{opinion['subject']} says: {opinion['detail']}" if opinion else "No test looks at it."
    return "implemented", why[:700], "Look at it in the change, and confirm it if it is right."


def _paths_in(text: str) -> list[str]:
    return [m.strip("`'\"") for m in re.findall(r"[`'\"]?[\w./-]+\.(?:py|js|ts|md|rst|txt|toml|json|ini|cfg|ya?ml|csv|sql|html|css)\b[`'\"]?", text)]


def _named(path: str, names: list[str]) -> bool:
    return any(path == n or path.endswith("/" + n) for n in names)


_EXCEPT = re.compile(r"\b(?:except(?: for)?|other than|outside(?: of)?|apart from|besides|but)\b", re.I)


def _new_words(changes: list[dict[str, Any]], name: str) -> list[str]:
    """Changed files in which a name occurs more often than before."""
    rx = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    return [c["path"] for c in changes if len(rx.findall(c["new"] or "")) > len(rx.findall(c["old"] or ""))]


_VERBS = "add|change|modify|edit|touch|use|import|call|remove|delete|rename|send|write|store|log|print|open|create|introduce|break|disable|skip"
_NEXT_CLAUSE = re.compile(
    r";\s*|[.!]\s+(?=[A-Z`])|,?\s+(?:and|but|nor)\s+(?=(?:do not|don['’]t|never|no|must|should|may|keep|leave|avoid|only|every|each|all|any|the|it|they|use|without|" + _VERBS + r")\b)"
    r"|,\s+(?=(?:do not|don['’]t|never|no|must|should|keep|leave|avoid|every|each|all|use|without)\b)|,?\s+or\s+(?=(?:" + _VERBS + r")\b)", re.I)


def _restriction(text: str, changes: list[dict[str, Any]], known: set[str], from_task: set[str]) -> tuple[str, str]:
    """A sentence can hold several restrictions. All of it counts as looked up only if that is true of every part."""
    outcome, detail = _one_restriction(text, changes, known, from_task)
    parts = [p.strip() for p in _NEXT_CLAUSE.split(text) if p.strip(" .,;")]
    if outcome != "passed" or len(parts) < 2 or not re.search(r"\b(?:not|never|no|avoid|without|only|don['’]t)\s+\S+\s+\S", parts[0].lower() + " "):
        return outcome, detail
    for p in parts:
        one, why = _one_restriction(p, changes, known, from_task)
        if one == "failed" and re.match(r"(?:please )?(?:do not|don['’]t|never|no|avoid)\b", p.lower()):
            return "failed", why
        if one != "passed":
            return "supports", f"{detail}. Not looked up: {p[:200]}"
    return outcome, detail


def _one_restriction(text: str, changes: list[dict[str, Any]], known: set[str], from_task: set[str]) -> tuple[str, str]:
    """Everything that a restriction names has to hold. What is not understood completely is only a hint: a person has to look."""
    low, found = text.lower(), []
    changed = [c["path"] for c in changes]
    source = [c["path"] for c in changes if role_of(c["path"], language_of(c["path"])) == "source"]
    old_tests = [c["path"] for c in changes if role_of(c["path"], language_of(c["path"])) == "test" and c["old"] is not None]
    unclear = f"changed files: {', '.join(changed[:8]) or 'none'}"
    paths, names = _paths_in(text), acceptance.names_in(text)
    if re.search(r"\b(?:use|using|import|call)\b", low) and names and re.match(r"(?:please )?(?:do not|don['’]t|never|avoid|must not)", low):
        used = [f"{n} in {p}" for n in sorted(names) for p in _new_words(changes, n)]
        return ("failed", f"the change uses {', '.join(used[:4])}") if used else ("passed", f"the change does not use {', '.join(sorted(names)[:4])}")
    if re.search(r"\b(?:dependenc|packages?\b|librar|frameworks?\b|third[- ]party|(?:new|other|external|additional) (?:\w+ )?modules?\b)", low):
        new = sorted({m for c in changes if c["path"].endswith(".py") for m in _imports(c["new"]) - _imports(c["old"])} - known - set(sys.stdlib_module_names))
        setup = [p for p in changed if re.search(r"(?:^|/)(?:requirements[^/]*\.txt|pyproject\.toml|setup\.(?:py|cfg)|package\.json)$", p)]
        if new:
            return "failed", f"new imports from outside of the project: {', '.join(new[:5])}"
        found.append(("supports", f"no new import, but {setup[0]} was changed") if setup else ("passed", "no file imports a package that the project did not use before"))
    if paths and (_EXCEPT.search(low) or re.search(r"^(?:please )?(?:only (?:change|touch|edit|modify)|(?:change|touch|edit|modify) only)\b", low)):
        other = [p for p in changed if not _named(p, paths) and p not in from_task]
        return ("failed", f"also changed: {', '.join(other[:5])}") if other else ("passed", f"only {', '.join(changed[:5]) or 'nothing'} was changed")
    if _EXCEPT.search(low):
        return "supports", unclear
    for n in paths:
        hit = [p for p in changed if _named(p, [n])]
        found.append(("failed", f"{hit[0]} was changed") if hit else ("passed", f"{n} was not changed"))
    for name in sorted(names):
        was = [(c, d) for c in changes if c["old"] and (d := definition(c["path"], c["old"], name))]
        if was:
            c = next((c for c, d in was if d != definition(c["path"], c["new"] or "", name)), None)
            found.append(("failed", f"{name} in {c['path']} was changed") if c else ("passed", f"{name} in {was[0][0]['path']} is as it was"))
        elif any(name in (c["old"] or "") for c in changes):
            found.append(("supports", f"{name} stands in a changed file, but where it is defined was not recognised"))
        else:
            found.append(("passed", f"no changed file contains {name}"))
    if not paths and not names and not found:
        if re.search(r"\btests?\b", low) and not re.search(r"\b(?:code|program|source)\b", low):
            found.append(("failed", f"existing tests were changed: {', '.join(old_tests[:5])}") if old_tests else ("passed", "no existing test was changed"))
        elif re.search(r"\b(?:program|code|implementation|source)\b", low) and not re.search(r"\b(?:tests?|signature|interface|api|style)\b", low):
            found.append(("failed", f"the program was changed: {', '.join(source[:5])}") if source else ("passed", "no file of the program was changed"))
    if not found:
        return "supports", unclear
    for outcome in ("failed", "supports"):
        if bad := [d for o, d in found if o == outcome]:
            return outcome, "; ".join(bad[:4])
    return "passed", "; ".join(d for _, d in found[:5])


def _check(r: dict[str, Any], changes: list[dict[str, Any]], known: set[str], tested: Result | None, kind: str, from_task: set[str]) -> tuple[str, str] | None:
    """``(outcome, detail)`` for a requirement that can be looked up, otherwise ``None``."""
    text, low = r["text"], r["text"].lower()
    changed = [c["path"] for c in changes]
    if r["type"] == "restriction":
        return _restriction(text, changes, known, from_task)
    if r["type"] == "testing":
        new = [
            (f"{c['path']}::{t.name}", t.asserts)
            for c in changes if role_of(c["path"], language_of(c["path"])) == "test"
            for t in tests_of(c["new"]) if t.name not in {x.name for x in tests_of(c["old"])}
        ]
        if not new:
            return "failed", "no test was added"
        names = [n.split("::", 1)[1] for n, _ in new]
        ran = [_outcome({"path": n.split("::")[0], "name": n.split("::", 1)[1]}, tested)[0] if tested else "missing" for n, _ in new]
        idle = [n for n, (_, asserts), o in zip(names, new, ran, strict=True) if not asserts or o == "skipped"]
        if len(idle) == len(new):
            return "failed", f"no new test checks anything: {', '.join(idle[:4])} (skipped, or without an assertion)"
        good = [n for n, o in zip(names, ran, strict=True) if o == "passed" and n not in idle]
        if kind == "tests" or len(good) < len(new):  # whether they are good tests is a question for a person
            return "supports", f"{len(new)} new test(s)" + (" that pass" if len(good) == len(new) else f", {len(good)} of them pass and check something" if tested else "")
        return "passed", f"{len(new)} new test(s): {', '.join(names[:4])}"
    if r["type"] == "docs":
        docs = [p for p in changed if role_of(p, language_of(p)) == "docs"]
        names = [n for n in _paths_in(text) if role_of(n, language_of(n)) == "docs"]
        if docs or re.search(r"docstring|comment", low):
            hit = [p for p in docs if _named(p, names)] if names else docs
            return "supports", f"{', '.join((hit or docs or changed)[:5])} was changed"
        return "failed", "no documentation was changed"
    return None


def tests_of(text: str | None) -> list[acceptance.Written]:
    try:
        return acceptance.read_tests(text or "")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []


def _imports(text: str | None) -> set[str]:
    try:
        tree = ast.parse(text or "")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return set()
    return {
        name.split(".")[0]
        for node in ast.walk(tree)
        for name in ([a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else [])
    }


# ---- the result as a whole ---------------------------------------------------------------------------------------------
def family(model: str) -> str:
    """The first word of a model's name: qwen3-coder and Qwen2.5 are related. A name is only what the provider says."""
    m = re.match(r"[a-z]+", model.rsplit("/", 1)[-1].lower())
    return m.group() if m else model


def authorship(db: Database, run_id: str) -> str:
    """Did the same model write the change and the tests that are to show that it is right? In that case both can share a mistake."""
    by: dict[bool, set[str]] = {True: set(), False: set()}
    for r in db.query(
        "SELECT DISTINCT role, COALESCE(model, provider_id, '') AS model FROM agent_steps WHERE run_id=? AND kind='model' AND status='done' AND role NOT IN ('planner', 'reviewer', 'evaluator')", (run_id,)
    ):
        if r["model"]:
            by[r["role"] == "acceptance_author"].add(r["model"])
    tests, change = by[True], by[False]
    if not tests or not change:
        return ""
    if tests & change:
        return f"The tests from the task and the change come from the same model ({', '.join(sorted(tests & change))}), in separate requests. A misunderstanding of the task that it has in both would not be noticed."
    if {family(m) for m in tests} & {family(m) for m in change}:
        return f"The tests from the task ({', '.join(sorted(tests))}) and the change ({', '.join(sorted(change))}) come from related models. They can share misunderstandings."
    return f"The tests from the task ({', '.join(sorted(tests))}) and the change ({', '.join(sorted(change))}) come from different models."


def level_name(level: str, group: dict[str, list[str]]) -> str:
    """The sentence for a level. It never says more than the table: what a person confirmed is no test, and what is optional or was waived
    is not part of "every requirement"."""
    if level == "look" and group["optional_failed"]:
        return "Everything required is verified, but something optional does not work."
    if level != "verified":
        return LEVELS[level]
    what = "required point" if group["optional"] or group["waived"] else "requirement"
    return f"Every {what} is verified{' or confirmed by you' if group['confirmed'] else ''}."


def short(done: dict[str, Any]) -> dict[str, Any]:
    """For a list of runs, and for a run that is over: the level with what limits it."""
    if "groups" not in done:
        return done
    g = done["groups"]
    return {**{k: done[k] for k in ("level", "level_name", "text")}, "confirmed": len(g["confirmed"]), "narrowed": bool(g["optional"] or g["waived"])}


def completion(table: list[dict[str, Any]], *, changed: list[str], planned: list[str], tests: dict[str, Any], result: dict[str, Any], applied: bool, approved: bool) -> dict[str, Any]:
    """What may be said about the whole run. The lowest state of a requirement decides, never the number of passed tests alone."""
    must = [r for r in table if r["state"] not in ASIDE and r["priority"] == "must"]
    group = {
        "verified": [r["key"] for r in must if r["state"] in SHOWN],
        "failed": [r["key"] for r in must if r["state"] == "failed"],
        "left_out": [r["key"] for r in must if r["state"] == "blocked"],
        "look": [r["key"] for r in must if r["state"] in ("look", "indirect")],
        "unverified": [r["key"] for r in must if r["state"] in ("implemented", "weak", "outdated")],
        "open": [r["key"] for r in must if r["state"] in ("open", "planned", "test_ready")],
        "waived": [r["key"] for r in table if r["state"] in ("waived", "not_applicable")],
        "optional": [r["key"] for r in table if r["priority"] == "optional" and r["state"] not in (*ASIDE, *SHOWN)],
        "optional_failed": [r["key"] for r in table if r["priority"] == "optional" and r["state"] == "failed"],
        "confirmed": [r["key"] for r in must if r["state"] == "confirmed"],
        "questions": [r["key"] for r in table if r["question"] and not r["answer"] and r["state"] not in (*ASIDE, "confirmed")],
    }
    verdict = result.get("last_verdict") or {}
    ran, passed = bool(result.get("last_result")) and not verdict.get("nothing"), bool(verdict.get("passed"))
    if not changed:
        level = "empty"
    elif group["failed"] or ran and not passed:
        level = "failed"
    elif not group["verified"]:
        level = "unverified"
    elif group["unverified"] or group["open"] or group["left_out"]:
        level = "partial"
    else:
        level = "look" if group["look"] or group["optional_failed"] else "verified"
    n, m, by_hand = len(group["verified"]), len(must), len(group["confirmed"])
    text = f"{n - by_hand} of {m} requirements are verified{f', {by_hand} confirmed by you' if by_hand else ''}." if m else "The task has no requirement that was recognised."
    if group["failed"]:
        text += f" Not fulfilled: {', '.join(group['failed'])}."
    elif ran and not passed:
        text += " The tests did not pass."
    if group["left_out"]:
        text += f" Left out: {', '.join(group['left_out'])}."
    if rest := [*group["look"], *group["unverified"], *group["open"]]:
        text += f" Not shown by a test: {', '.join(rest)}."
    if group["optional"]:
        text += f" Optional and not verified: {', '.join(group['optional'])}."
    if group["waived"]:
        text += f" Not needed, as you decided: {', '.join(group['waived'])}."
    if not ran and changed:
        text += " There is no test, so nothing was tested." if verdict.get("nothing") else " No test was run for this version."
    return {
        "level": level,
        "level_name": level_name(level, group),
        "text": text,
        "groups": group,
        "stages": [
            {"name": "Changed in the working copy, with your approval", "done": bool(changed)},
            {"name": "Tests of the project and new tests pass", "done": ran and passed and tests.get("verified", False)},
            {"name": "Every requirement is verified", "done": level == "verified"},
            {"name": "Accepted by you", "done": approved},
            {"name": "Written into the project", "done": applied},
        ],
        "unexpected": [p for p in changed if planned and p not in planned and role_of(p, language_of(p)) != "test"],
    }
