"""Writes the tests that belong to the task, before the change and in requests of their own.

The author gets the task and the code as it was. It never sees a plan or a proposed change, and the author of the change does not see
these tests until one of them fails. If that author says that a test contradicts the task, the reason is passed on, marked as a claim. Both can be the same model: then a common misunderstanding
is still possible, and the result says so.
"""

from __future__ import annotations

import ast
import asyncio
import re
import sys
from typing import TYPE_CHECKING, Any

from ..db import dumps, loads, now
from . import acceptance, arbiter, diagnosis, examples, prompts, proposal
from .context import ContextTooSmall, Part, build, data_block
from .protocol import Answer, parse_answer, refusal, repeats, strip_thinking
from .repomap import Graph
from .requirements import TESTABLE
from .states import State, event, transition
from .testing import Result

if TYPE_CHECKING:
    from .engine import Engine

ATTEMPTS = 3
_BLOCK = re.compile(r"^```(?:python|py)?[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)


class _Everything(set):  # type: ignore[type-arg]
    """The names of a module that imports with a star: nobody can tell from its text."""

    def __contains__(self, _: object) -> bool:
        return True


class Modules:
    """Python modules of a project by the names under which its tests can import them."""

    def __init__(self, e: Engine, run: dict[str, Any], graph: Graph) -> None:
        self.e, self.run, self.graph = e, run, graph
        self.roots = ["", "src/"]
        self.imported: set[str] = set()
        for r in e.db.query("SELECT path, imports_json FROM repo_files WHERE project_id=? AND language='python'", (run["copy_id"],)):
            for name in loads(r["imports_json"], []):
                self.imported.add(name.lstrip("/").split(".")[0])
                if graph.role.get(r["path"]) != "test" or name.startswith("/") or not (at := graph._resolve(r["path"], name)):
                    continue
                plain = at.removesuffix(".py").removesuffix("/__init__")
                for cut in (name.replace(".", "/"), name.rpartition(".")[0].replace(".", "/")):
                    if cut and plain.endswith(cut) and (root := plain[: -len(cut)]) not in self.roots and (not root or root.endswith("/")):
                        self.roots.insert(0, root)

    def own(self, module: str) -> bool:
        """Does a module belong to the project, or will it (because nothing else provides it)?"""
        top = module.split(".")[0]
        return not (top in sys.stdlib_module_names or top in ("pytest", "__future__") or top in self.imported and self.defined(top) is None)

    def missing(self, path: str) -> dict[str, list[str]]:
        """For each test of a file the names that do not exist without the change."""
        return acceptance.missing(self.e.briefing.text_of(self.run["copy_id"], path) or "", self.defined, self.own)

    def path_of(self, module: str) -> str:
        rel = module.replace(".", "/")
        return next((p for root in self.roots for p in (f"{root}{rel}.py", f"{root}{rel}/__init__.py") if p in self.graph.role), "")

    def defined(self, module: str) -> set[str] | None:
        path, rel = self.path_of(module), module.replace(".", "/")
        inside = {p[len(f"{root}{rel}/") :].split("/")[0].removesuffix(".py") for root in self.roots for p in self.graph.role if p.startswith(f"{root}{rel}/")}
        if not path:
            return inside or None
        return _names(self.e.briefing.original(self.run, path) or "") | inside

    def name_of(self, path: str) -> str:
        """The module name of a file; the longest root that fits gives the shortest name."""
        root = max((r for r in self.roots if path.startswith(r)), key=len, default="")
        return path[len(root) :].removesuffix(".py").removesuffix("/__init__").replace("/", ".")

    def of_function(self, name: str, task: str) -> str:
        """For an example: where a function is, if that is certain. A function that does not exist yet belongs into the only file that the task names."""
        if found := self.e.repo.locate(self.run["copy_id"], name):
            return self.name_of(found[0]) if "." not in found[1] else ""
        if "." in name or self.e.repo.find_symbol(self.run["copy_id"], name, 1):
            return ""
        named = [p for p, r in self.graph.role.items() if r == "source" and p.endswith(".py") and p in task]
        return self.name_of(named[0]) if len(named) == 1 else ""


def _names(text: str) -> set[str]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return _Everything()
    out: set[str] = set()
    todo = list(tree.body)
    while todo:
        n = todo.pop()
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            out.add(n.name)
        elif isinstance(n, ast.Import | ast.ImportFrom):
            if any(a.name == "*" for a in n.names):
                return _Everything()
            out |= {(a.asname or a.name).split(".")[0] for a in n.names}
        elif isinstance(n, ast.Assign | ast.AnnAssign | ast.AugAssign):
            for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                out |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name)}
        else:
            todo += [x for x in ast.iter_child_nodes(n) if isinstance(x, ast.stmt)] + [y for h in getattr(n, "handlers", []) for y in h.body]
    return out


class AcceptanceAuthor:
    def keys(self, e: Engine, run: dict[str, Any]) -> list[str]:
        return [r["key"] for r in e.req.active(run["id"]) if r["type"] in TESTABLE]

    def examples(self, e: Engine, run: dict[str, Any], modules: Modules) -> str:
        """Tests that the application makes from literal examples in the task."""
        task = f"{run['request_text']}\n{run['spec_text']}"
        rows = [(r["key"], r["text"]) for r in e.req.active(run["id"]) if r["type"] in TESTABLE]
        return examples.tests(rows, lambda name: modules.of_function(name, task))

    # -- before the change -------------------------------------------------------------------------------------------------
    async def write(self, e: Engine, run: dict[str, Any], item: dict[str, Any], strategy: dict[str, Any]) -> None:
        path, keys = loads(item["files_json"], [])[0], self.keys(e, run)
        graph = e.repo.graph(run["copy_id"])
        modules = Modules(e, run, graph)
        given = self.examples(e, run, modules)
        text, why, answer = "", [], None
        if strategy.get("tests") == "written" and keys:
            text, why, answer = await self._ask(e, run, item, path, keys, graph, modules, strategy)
        if given:
            there = " ".join(text.split())  # an example that the author tests as well is not needed twice
            blocks = [b.strip("\n") for b in re.split(r"\n\n(?=def test_)", given)]
            more = "\n\n\n".join(b for b in blocks if (last := " ".join(b.split("\n")[-1].split())) not in there or "raise" in last)
            if text:
                text = f"{text.rstrip()}\n\n\n{more}" if more else text
            else:
                text = f'"""Examples that the task gives, taken over word for word."""\n\n\n{more}'
        if not text:
            self._without(e, run, item, "; ".join(why) or "the task has no example that can be tested as it is")
            return
        text = acceptance.defer(text.rstrip() + "\n", modules.defined, modules.own)
        self._propose(e, run, item, path, text, keys, answer)

    async def _ask(
        self, e: Engine, run: dict[str, Any], item: dict[str, Any], path: str, keys: list[str], graph: Graph, modules: Modules, strategy: dict[str, Any]
    ) -> tuple[str, list[str], Answer | None]:
        """The text of the test file, or nothing and the reasons."""
        opts = loads(run["options_json"], {})
        room, answer = e.window(run, "acceptance_author")
        system = prompts.acceptance_system(path, pytest=not self._unittest(e, run, graph))
        rows = {r["key"]: r for r in e.req.active(run["id"])}
        task = "\n".join([run["request_text"], run["spec_text"], *(r["text"] for r in rows.values())])
        need = [k for k in keys if rows[k]["type"] != "compatibility" and rows[k]["priority"] == "must"]
        shrink, talk, why, loop, assign = 1.0, [], [], False, True
        best: tuple[str, Answer] | None = None
        for n in range(ATTEMPTS):
            size = int(room * shrink) - prompts.tokens(system)
            try:
                built = build(e.briefing.for_acceptance(run, opts, item, size, keys=keys), size - sum(prompts.tokens(m["content"]) for m in talk))
                said, finish = await e.ask(
                    run,
                    "acceptance_author",
                    [{"role": "system", "content": system}, {"role": "user", "content": built.text}, *talk],
                    answer_tokens=answer,
                    context={**built.manifest(), "turn": n + 1},
                    temperature=0.1 if n < 2 and not loop else 0.5,
                )
            except ContextTooSmall as exc:
                if shrink < 0.4:
                    return best[0] if best else "", [exc.message], best[1] if best else None
                shrink, talk = shrink * 0.6, []
                continue
            loop = finish == "length" and repeats(said)  # the same words again at the same temperature end the same way
            words, lacks = refusal(said) if finish != "length" else ("", False)
            if words and best is None:  # whoever is made to write a test all the same invents the expected value
                if run["id"] not in e.replayed:
                    event(e.db, run["id"], "answer_refused", f"no tests: {words}"[:600], role="acceptance_author")
                if lacks and not e.answered(run, item):
                    raise e.question(run, item, words)
                if n:
                    return "", [f"the model says: {words[:400]}"], None
            ans = parse_answer(said, known_paths={path}, finish_reason=finish)
            text, why = self._text(said, ans, path)
            if text and assign and (open_ := acceptance.unnamed(text)):
                once = acceptance.with_keys(text, dict.fromkeys(open_, keys[:1]))
                if not acceptance.problems(path, once, list(rows.values()), task=task, defined=modules.defined, imported=modules.imported):
                    assign = False
                    if named := await self._assign(e, run, path, text, open_, {k: rows[k]["text"] for k in keys}, room, answer):
                        text = named
                        ans.recovered.append("the tests did not name their requirements; the model was asked, and the application put the numbers into the names")
            if text:
                text, dropped = acceptance.prune(text, set(rows))
                why = acceptance.problems(path, text, list(rows.values()), task=task, defined=modules.defined, imported=modules.imported)
                ans.recovered += [f"left out: {d}" for d in dropped]
            if text and not why:
                if best is None or len({k for t in acceptance.read_tests(text) for k in t.keys}) >= len({k for t in acceptance.read_tests(best[0]) for k in t.keys}):
                    best = text, ans
                have = {k for t in acceptance.read_tests(best[0]) for k in t.keys}
                missing = [k for k in need if k not in have]
                if not missing or not strategy.get("second_try") or n:
                    return best[0], [], best[1]
                reply = f"There is no test for {', '.join(missing)}. Send the complete file again with tests for these requirements added."
            else:
                if best is not None:
                    return best[0], [], best[1]
                if run["id"] not in e.replayed:
                    event(e.db, run["id"], "answer_refused", "; ".join(why)[:600], role="acceptance_author")
                reply = f"This file cannot be used: {'; '.join(why)}. Send the complete corrected file again."
            talk = [{"role": "assistant", "content": e._said(said)}, {"role": "user", "content": reply}] if n == 0 else []
        return "", why, None

    async def _assign(self, e: Engine, run: dict[str, Any], path: str, text: str, names: list[str], rows: dict[str, str], room: int, answer: int) -> str:
        """Usable tests that do not say what they check: only that is asked, in a short question, instead of the whole file once more."""
        parts = [
            Part("request", "The requirements", "\n".join(f"[{k}] {' '.join(t.split())}" for k, t in rows.items()), required=True),
            Part("file", "The tests", data_block(path, text)[0], path, required=True),
        ]
        system = prompts.naming_system()
        try:
            built = build(parts, room - prompts.tokens(system))
            messages = [{"role": "system", "content": system}, {"role": "user", "content": built.text}]
            said, finish = await e.ask(run, "acceptance_author", messages, answer_tokens=min(answer, 1500), context=built.manifest())
        except ContextTooSmall:
            return ""
        if keys := acceptance.assigned(strip_thinking(said), names, set(rows)):
            return acceptance.with_keys(text, keys)
        ans = parse_answer(said, known_paths={path}, finish_reason=finish)  # the whole file with the right names is an answer as well
        whole = "" if ans.truncated else self._text(said, ans, path)[0]
        return whole if whole and not acceptance.unnamed(whole) else ""

    @staticmethod
    def _text(said: str, ans: Answer, path: str) -> tuple[str, list[str]]:
        if ans.truncated:  # its complete tests are as good as those of a complete answer
            begun = re.split(r"^(?:<<<FILE[ \t].*|```(?:python|py)?[ \t]*)\n", strip_thinking(said), flags=re.M)[-1]
            if part := acceptance.complete_part(begun):
                ans.truncated = False
                ans.recovered.append("the answer was cut off; its complete tests are used")
                return part, []
            return "", ["the answer was cut off; write fewer and shorter tests"]
        files = [c for c in ans.changes if c["action"] == "write" and str(c["path"]).endswith(".py")]
        found = next((c["content"] for c in files if c["path"] == path), "") or (files[0]["content"] if files else "")
        if not found:
            blocks = [b for b in _BLOCK.findall(strip_thinking(said)) if "def test" in b]
            found = max(blocks, key=len, default="")
        if not found.strip():
            return "", ["it contains no test file in the required format"]
        return found, []

    @staticmethod
    def _unittest(e: Engine, run: dict[str, Any], graph: Graph) -> bool:
        """The command decides: a plain function is not found by unittest."""
        return "unittest" in e.offered_command(run, loads(run["options_json"], {}))

    def _without(self, e: Engine, run: dict[str, Any], item: dict[str, Any], why: str) -> None:
        with e.db.tx():
            e.note(run, "decision", "app", f"No tests were written from the task before the change: {why}. Its requirements stay unverified unless other tests show them.")
            e.db.execute("UPDATE agent_items SET status='skipped', evidence_json=?, updated_at=? WHERE id=?", (dumps({"why": why[:1000]}), now(), item["id"]))
            transition(e.db, run, State.READY, reason="no tests from the task", item_id=None)

    def _propose(self, e: Engine, run: dict[str, Any], item: dict[str, Any], path: str, text: str, keys: list[str], answer: Answer | None) -> None:
        opts, limits = loads(run["options_json"], {}), loads(run["budget_json"], {})
        checked = proposal.check([{"path": path, "action": "write", "content": text}], lambda p: e.patches.current_text(run["copy_id"], p), e._bounds(opts, limits), told=True)
        if checked.errors:
            self._without(e, run, item, "; ".join(checked.errors))
            return
        rows = {r["key"]: r for r in e.req.active(run["id"])}
        task = "\n".join([run["request_text"], run["spec_text"], *(r["text"] for r in rows.values())])
        found = acceptance.read_tests(text, task)
        have = {k for t in found for k in t.keys}
        checked.warnings = [w for w in checked.warnings if w["code"] == "secret"]
        for k in keys:
            mine = [t.source for t in found if k in t.keys]
            if not mine and rows[k]["type"] != "compatibility":
                checked.warn("no_test", f"{k} has no test: {' '.join(rows[k]['text'].split())[:160]}")
            elif mine and (gaps := acceptance.gaps(rows[k]["text"], mine)):
                checked.warn("gap", f"{k}: no test looks at {', '.join(gaps[:5])}")
        if worked_out := [f"{t.name} ({', '.join(t.values[:3])})" for t in found if t.values]:
            checked.warn("own_values", f"expected values that the task does not contain word for word, please work them out: {'; '.join(worked_out[:6])}")
        ans = Answer(summary=f"{len(found)} test(s) for {', '.join(k for k in keys if k in have) or 'the task'}, written before the change.")
        ans.recovered = list(answer.recovered) if answer else []
        e._propose_patch(run, item, ans, checked, by_model=answer is not None)

    # -- after a failure ---------------------------------------------------------------------------------------------------
    async def recheck(self, e: Engine, run: dict[str, Any], item: dict[str, Any], result: Result, tests: list[str], claim: str = "") -> None:
        """Compare failing tests with the task once more, still without showing the change. Either they stay, or a corrected version is
        proposed, which only a person can accept. ``claim``: why the author of the change thinks that a test is wrong."""
        path = tests[0].split("::")[0]
        names = set() if path in tests else {t.split("::", 1)[1] for t in tests if t.startswith(f"{path}::")}
        work = loads(run["work_json"], {})
        if work.get("aside"):
            if not (self._stuck(e, run, item, result, path, names, claim) if work.get("stuck") else self.set_aside(e, run, item, result, path, names)):
                e.set_work(run)  # the engine ends the step
                if work.get("stuck") and e.may_correct(run, item, ", ".join(sorted(names))):
                    e.db.execute("UPDATE agent_items SET repairs=repairs+1, updated_at=? WHERE id=?", (now(), item["id"]))
            return
        if item["role"] != "acceptance_author" and names and await self.arbitrate(e, run, item, result, path, names):
            return
        old = e.briefing.text_of(run["copy_id"], path) or ""
        ours = e.evidence.ours(run["id"], result)
        await asyncio.to_thread(e.repo.update, run["copy_id"])  # it does not know the new test file yet, nor what that imports
        opts, graph = loads(run["options_json"], {}), e.repo.graph(run["copy_id"])
        room, answer = e.window(run, "acceptance_author")
        made = item["role"] != "acceptance_author"  # is there a change yet?
        system = prompts.acceptance_system(path, pytest=not self._unittest(e, run, graph), again=True, made=made)
        size = room - prompts.tokens(system)
        only = Result.from_dict(result.to_dict())
        assert only is not None
        only.failures = [f for f in only.failures if ours.get(f.test) in tests]
        fake = {**item, "files_json": dumps([path])}
        text, stays = "", False
        try:
            built = build(e.briefing.for_acceptance(run, opts, fake, size, keys=self.keys(e, run), again=only, claim=claim), size)
            said, finish = await e.ask(
                run, "acceptance_author", [{"role": "system", "content": system}, {"role": "user", "content": built.text}], answer_tokens=answer, context=built.manifest()
            )
            ans = parse_answer(said, known_paths={path}, finish_reason=finish)
            text, _ = self._text(said, ans, path)
            stays = any(c.tool == "report_done" for c in ans.calls) and not ans.truncated
        except ContextTooSmall:
            pass
        new, what = acceptance.take_over(old, text, names) if text else (old, [])
        rows = e.req.rows(run["id"])  # all of them: a test for a point that was waived since is no reason to refuse the file
        modules = Modules(e, run, graph)
        why: list[str] = []
        if what and new != old:
            task = "\n".join([run["request_text"], run["spec_text"], *(r["text"] for r in rows)])
            why = acceptance.problems(path, new, rows, task=task, defined=modules.defined, imported=modules.imported)
        if what and new != old and not why:
            checked = proposal.check([{"path": path, "action": "write", "content": new}], lambda p: e.patches.current_text(run["copy_id"], p), e._bounds(opts, loads(run["budget_json"], {})), told=True)
            why = checked.errors
            if not why:
                e.evidence.mark_rechecked(run["id"], path, names, clear=True)
                checked.warnings = [{"code": "changes_acceptance", "text": f"changes a test that you approved: {w}"} for w in what]
                e.set_work(run)
                e._propose_patch(run, item, Answer(summary=f"Failing tests were compared with the task again and corrected: {', '.join(sorted(names)) or path}."), checked, renewed=names or None, recheck=True)
                return
        said, clear = ", ".join(sorted(names)) or path, stays or bool(text) and (not what or new == old)
        with e.db.tx() as c:
            e.evidence.mark_rechecked(run["id"], path, names, clear=clear and not why)
            if why:
                e.note(run, "decision", "app", f"{said}: a correction was proposed, but it cannot be used ({'; '.join(why)[:600]}). The test stays as it is.", item_id=item["id"])
            elif not clear:
                e.note(
                    run, "decision", "app",
                    f"{said}: the comparison with the task gave no usable answer, so it is not known whether the test or the program is wrong. The test stays"
                    " as it is; please look at it.",
                    item_id=item["id"],
                )
            else:
                e.note(run, "decision", "app", f"{said}: compared with the task once more; the model says that it demands what the task says.", item_id=item["id"])
            event(e.db, run["id"], "test_rechecked", f"{'kept' if clear and not why else 'no usable answer, kept'}: {said}")
            if item["role"] == "acceptance_author":
                e.set_work(run, recheck=tests, aside=True)  # the next round asks whether to leave them out
                return
            e.set_work(run)
            if e.may_correct(run, item, said):
                c.execute("UPDATE agent_items SET repairs=repairs+1, updated_at=? WHERE id=?", (now(), item["id"]))

    async def arbitrate(self, e: Engine, run: dict[str, Any], item: dict[str, Any], result: Result, path: str, names: set[str]) -> bool:
        """Tests from the task fail after the change. A test may only steer the correction if its expectation is confirmed: the model works out
        once more what has to come out, without seeing what the test wants or what the program did, and the application compares. What is not
        confirmed is proposed to be corrected or left out, which only a person can accept. False: nothing could be asked or read."""
        old = e.briefing.text_of(run["copy_id"], path) or ""
        ours = e.evidence.ours(run["id"], result)
        asked: dict[str, arbiter.Question] = {}
        for f in result.failures:
            test = ours.get(f.test, "")
            name = test.split("::", 1)[-1]
            if "::" in test and name in names and name not in asked and not e.evidence.is_given(run["id"], path, name) and (q := arbiter.question(old, f, path, test)):
                asked[name] = q
        if not asked:
            return False
        await asyncio.to_thread(e.repo.update, run["copy_id"])
        found: dict[str, tuple[str, str]] = {}  # name: who is wrong, and what was worked out
        opts = loads(run["options_json"], {})
        room, answer = e.window(run, "acceptance_author")
        system = prompts.arbiter_system()
        size = room - prompts.tokens(system)
        only = Result.from_dict(result.to_dict())
        assert only is not None
        only.failures = [f for f in only.failures if ours.get(f.test, "").split("::", 1)[-1] in asked]
        todo = list(asked)
        for i in range(0, len(todo), arbiter.MAX_QUESTIONS):
            part = todo[i : i + arbiter.MAX_QUESTIONS]
            ask = arbiter.render([asked[n] for n in part])
            try:
                built = build(e.briefing.for_acceptance(run, opts, {**item, "files_json": dumps([path])}, size, keys=self.keys(e, run), again=only, ask=ask), size)
                said, _ = await e.ask(
                    run, "acceptance_author", [{"role": "system", "content": system}, {"role": "user", "content": built.text}], answer_tokens=answer, context=built.manifest()
                )
            except ContextTooSmall:
                continue
            for n, text in arbiter.answers(strip_thinking(said), len(part)).items():
                found[part[n - 1]] = arbiter.decide(asked[part[n - 1]], text), " ".join(text.split())[:200]
        if not found:
            return False
        right = {n for n, (who, _) in found.items() if who == arbiter.PROGRAM}
        new, why, fixed = old, {}, set()
        # The places in the file are those of the old text, so the last one comes first.
        for name in sorted(found.keys() - right, key=lambda n: -asked[n].where[0]):
            who, value = found[name]
            q = asked[name]
            if who == arbiter.TEST and e.evidence.corrected(run["id"], path, name) < arbiter.MAX_CORRECTIONS and (text := arbiter.corrected(new, q)) is not None:
                new, why[name] = text, f"expects {q.expected[:120]}; worked out from the task again it is {value}, and that is what the program does. The expected value is corrected"
                fixed.add(name)
                continue
            why[name] = {
                arbiter.TEST: f"expects {q.expected[:120]}; worked out from the task again: {value}" if q.expected else f"it cannot work as it is ({q.ask[:160]})",
                arbiter.UNSTATED: "the task does not say what it expects" + (f": {q.expected[:120]}" if q.kind in ("value", "raises") else ""),
            }.get(who, f"expects {q.expected[:120]}; worked out from the task again: {value}. Nobody confirms this test")
        gone = set(why) - fixed
        left = acceptance.without(new, gone) if gone else new
        checked = self._checked(e, run, path, left) if why and left != old else None
        if why and (checked is None or gone and left == new):  # they cannot be taken out by a program: the author compares them
            return False
        event(e.db, run["id"], "test_rechecked", "; ".join(f"{n}: {arbiter.WORDS[who]}" for n, (who, _) in found.items())[:600])
        e.evidence.mark_rechecked(run["id"], path, set(found) - fixed, clear=True)
        if silent := set(asked) - set(found):
            e.evidence.mark_rechecked(run["id"], path, silent, clear=False)
        intro = (
            f"{len(why)} failing test(s) do not agree with the task, as far as can be told: what has to come out was worked out from the task once more, without looking at the test's"
            " expectation or at the program's result. Please compare them with your words."
        )
        if why and checked is not None:
            self._offer(e, run, item, path, checked, gone=gone, fixed=fixed, why=why, intro=intro)
            return True
        said = ", ".join(sorted(found))
        with e.db.tx() as c:
            e.note(run, "decision", "app", f"{said}: worked out from the task once more, without seeing what the test expects; the task demands what the test expects.", item_id=item["id"])
            e.set_work(run)
            if e.may_correct(run, item, said):
                c.execute("UPDATE agent_items SET repairs=repairs+1, updated_at=? WHERE id=?", (now(), item["id"]))
        return True

    def _stuck(self, e: Engine, run: dict[str, Any], item: dict[str, Any], result: Result, path: str, names: set[str], claim: str) -> bool:
        """A correction got no further with these tests. Who is wrong cannot be told by a model any more: a person decides."""
        ours = e.evidence.ours(run["id"], result)
        why = {ours[f.test].split("::", 1)[1]: " ".join(f.message.split())[:200] or "fails" for f in result.failures if "::" in ours.get(f.test, "")}
        why = {n: w for n, w in why.items() if n in names}
        old = e.briefing.text_of(run["copy_id"], path) or ""
        new = acceptance.without(old, set(why)) if why else old
        checked = self._checked(e, run, path, new) if new != old else None
        if checked is None:
            return False
        intro = (
            f"{len(why)} test(s) that were written from the task still fail after {item['repairs']} correction(s), and nothing else does. Either the program is wrong or these tests are;"
            " a model wrote both. Please compare them with your words."
            + (f" The author of the change says (not checked): {' '.join(claim.split())[:400]}" if claim else "")
        )
        self._offer(e, run, item, path, checked, gone=set(why), fixed=set(), why=why, intro=intro)
        return True

    @staticmethod
    def _checked(e: Engine, run: dict[str, Any], path: str, new: str | None) -> proposal.Checked | None:
        """The change of a test file; ``None`` for the text if no test is left in it. Nothing if it is not allowed."""
        change = {"path": path, "action": "delete"} if new is None else {"path": path, "action": "write", "content": new}
        checked = proposal.check([change], lambda p: e.patches.current_text(run["copy_id"], p), e._bounds(loads(run["options_json"], {}), loads(run["budget_json"], {})), told=True)
        return None if checked.errors else checked

    def _offer(
        self, e: Engine, run: dict[str, Any], item: dict[str, Any], path: str, checked: proposal.Checked, *, gone: set[str], fixed: set[str], why: dict[str, str], intro: str
    ) -> None:
        """Ask a person whether tests that nobody confirms may be corrected or left out."""
        keys = {t["requirement"] for t in e.evidence.tests(run["id"]) if t["path"] == path and t["name"] in gone}
        keys -= {t["requirement"] for t in e.evidence.tests(run["id"]) if (t["path"], t["name"]) not in {(path, n) for n in gone}}
        points = ", ".join(sorted(keys, key=lambda k: (len(k), k)))
        checked.warnings = [{"code": "changes_acceptance", "text": f"{'changes' if n in fixed else 'takes out'} a test that you approved: {n} ({w})"} for n, w in sorted(why.items())]
        text = (
            intro
            + (f" Without them {points} stays unproven unless something else shows it." if points else "")
            + " If you keep them, the program has to change until they pass."
        )
        e.evidence.mark_aside(run["id"], path, gone)
        e.evidence.mark_corrected(run["id"], path, fixed)
        e.set_work(run)
        e._propose_patch(run, item, Answer(summary=text), checked, renewed=set(why), recheck=True, by_model=False, aside=True, corrected=sorted(fixed))

    def set_aside(self, e: Engine, run: dict[str, Any], item: dict[str, Any], result: Result, path: str, names: set[str]) -> bool:
        """Tests that call the present program in a way that it does not support, also after a second look. The change would be bent to fit them:
        a person is asked to leave them out. What they were to show stays unproven, and the result says so."""
        ours, task = e.evidence.ours(run["id"], result), f"{run['request_text']}\n{run['spec_text']}"
        why = {
            ours[f.test].split("::", 1)[1]: " ".join(f.message.split())[:160]
            for f in result.failures
            if "::" in ours.get(f.test, "") and (diagnosis.broken_test(f, ours) or diagnosis.doubtful_before(f, ours) and not diagnosis.asked_for(f, task))
        }
        gone = {n for n in names & why.keys() if not e.evidence.is_aside(run["id"], path, n)}
        old = e.briefing.text_of(run["copy_id"], path) or ""
        new = acceptance.without(old, gone) if gone else old
        if new == old:
            return False
        checked = self._checked(e, run, path, new)
        if checked is None:
            return False
        rows = [t for t in e.evidence.tests(run["id"]) if t["path"] == path and t["name"] in gone]
        keys = ", ".join(sorted({t["requirement"] for t in rows}, key=lambda k: (len(k), k)))
        e.evidence.mark_aside(run["id"], path, gone)
        checked.warnings = [{"code": "changes_acceptance", "text": f"takes out a test that you approved: {n} ({why[n]})"} for n in sorted(gone)]
        text = (
            f"{len(gone)} test(s) for {keys} call the program in a way that it does not support, also after a second look. Without them the change is not bent to"
            f" fit them, but {keys} stays unproven unless something else shows it. If you keep them, the change has to make them pass."
        )
        e.set_work(run)
        e._propose_patch(run, item, Answer(summary=text), checked, renewed=gone, recheck=True, by_model=False, aside=True)
        return True
