"""Do the tests of RC10D.2C notice when the code is wrong? Each entry puts one mistake into a copy of the repository and runs the tests that should fail.

    python tests/rc10d2c_mutations.py [--at-once 3] [--only 3,7] [--work DIR]

Not part of the test run: it takes some minutes. The result is in docs/rc10d2c/REMEDIATION_REPORT.md. The repository itself is not touched."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
A = "backend/airag"
# what is wrong, file, what is replaced, by what, tests (of test_rc10d2c_*.py): which of them
MUTATIONS: list[tuple[str, str, str, str, str]] = [
    # CODEX-07, CLAUDE-043: what is said of a failure
    ("it is always said that nothing was changed", f"{A}/outcome.py", "return UNKNOWN if self.unknown else PARTIAL if self.commits or self.files else REJECTED", "return REJECTED", "outcomes"),
    ("a commit of which nobody knows whether it is stored counts as refused", f"{A}/outcome.py", "        o.unknown = True\n", "        pass\n", "outcomes"),
    ("files of a workspace are not noted", f"{A}/outcome.py", "        o.files.append(what)\n", "        pass\n", "outcomes: deletion_that"),
    ("the entry in the audit log is no part of creating a project", f"{A}/api/routes_chat.py", '            audit(ctx.db, user.id, "project_created", "project", pid)\n            if ctx.workspace',
     "            if ctx.workspace", "outcomes: project"),
    ("a missing entry in the audit log makes the request fail", f"{A}/core/audit.py", "        if not outcome.storage_trouble(exc):\n            raise\n", "        raise\n", "outcomes"),
    ("a missing entry in the audit log is not said", f"{A}/core/audit.py", '        outcome.missing("audit")\n', "", "outcomes"),
    ("a missing entry in the audit log is forgotten", f"{A}/core/audit.py", "                db.unaudited.append(entry)\n", "                pass\n", "outcomes"),
    # CLAUDE-038: patches
    ("a patch begins without room for all of it", f"{A}/workspace/patches.py", "            self._prepare(root, bdir, files, len(r[\"files_json\"]) + len(r[\"diff_text\"]))\n        except Exception as exc:",
     "            self._prepare(root, bdir, files[:1], 0)\n        except Exception as exc:", "patches"),
    ("nothing is put back when a patch stops half way", f"{A}/workspace/patches.py", "            back = self._put_back(root, bdir, files, project_id, reached)\n", "            back = _Back()\n", "patches"),
    ("putting back replaces what somebody has edited since", f"{A}/workspace/patches.py", "            return s.content == wrote and new(s)\n", "            return True\n", "patches"),
    ("files that could not be put back are not named", f"{A}/workspace/patches.py", "                back.left.append(f[\"path\"])\n", "                pass\n", "patches"),
    ("nobody finishes an interrupted patch while the server runs", f"{A}/core/context.py", "if self.patches is not None and self.patches.unfinished() and (n := self.patches.recover()):", "if (n := 0):", "patches"),
    ("a patch is taken back while it is being applied", f"{A}/workspace/patches.py", "                    if pid in self._at_work:\n                        continue\n", "", "patches"),
    ("a link in the place of a file is an error of the program", f"{A}/workspace/patches.py", '            return "no file"\n', "            raise\n", "patches: link"),
    ("the files keep no rights", f"{A}/workspace/patches.py", "                mode = entry[\"mode\"] if mode is None else mode\n", "", "patches"),
    ("an import that cannot be taken back is called a mistake of the user", f"{A}/workspace/archives.py", "            failed.status = {", "            _ = {", "outcomes: archive_that"),
    # SR-1, SR-2, SR-3: corrections that look right and are not
    ("files are compared before they are replaced, and not looked at afterwards", f"{A}/workspace/moving.py", "    if out is not None and fits(out):\n        return True\n    _newest_first", "    if True:\n        return True\n    _newest_first", "independent"),
    ("the same when a file is taken away", f"{A}/workspace/moving.py", "    if out is not None and fits(out):\n        return True\n    bring_or_keep", "    if True:\n        return True\n    bring_or_keep", "independent"),
    ("what was taken by mistake is kept, and does not go back", f"{A}/workspace/moving.py", "    _newest_first(root, rel, slot, mine, out)\n", "    keep(slot)\n", "independent"),
    ("the same content is taken for the same file", f"{A}/workspace/patches.py", "return s.content == wrote if copied else s.same_file(proof) if proof is not None else s.ino == entry.get(\"ino\")", "return s.content == wrote", "independent: replaced or told_apart"),
    ("taking back does not ask whether the patch had come to the file", f"{A}/workspace/patches.py", "            return \"\"  # it lies ready: this file was not reached, or is back already\n", "            held = None\n", "independent: same"),
    ("a new file takes its place whatever is there", f"{A}/workspace/safefs.py", "        _renameat2(_AT_FDCWD, src, dfd, n, _NOREPLACE)\n", "        os.rename(src, n, dst_dir_fd=dfd)\n", "independent"),
    ("the originals are second names of the files", f"{A}/workspace/patches.py", "                written.append(orig)\n", "                written.append(orig); orig.unlink(); os.link(f\"{root}/{f['path']}\", orig)\n", "independent: original"),
    ("an undo does not compare the originals", f"{A}/workspace/patches.py", "any(_content(moving.look(p)) == f[\"base_sha256\"] for p in", "any(p.exists() for p in", "independent: original"),
    ("what was written into the replaced file is thrown away", f"{A}/workspace/patches.py", "                moving.keep(slot)  # somebody has written into", "                slot.unlink()  # somebody has written into", "independent: original"),
    ("the replaced files are not looked at again before the end", f"{A}/workspace/patches.py", "            if late := [f[\"path\"]", "            if late := [] and [f[\"path\"]", "independent: lost"),
    ("an undo does not look again before its end", f"{A}/workspace/patches.py", "            changed += [p for p in self._changed_since(", "            changed += [] and [p for p in self._changed_since(", "independent: undone"),
    ("recovery does not see that it was interrupted itself", f"{A}/workspace/patches.py", "held.ino != here.ino and self._is_original(stage, i, f, entry, here):", "False:", "independent: moving_and_looking"),
    ("nobody looks after an undo that was interrupted", f"{A}/workspace/patches.py", "                self._after_undo(mark.parent.name)\n", "                pass\n", "independent: moving_and_looking"),
    ("the clean-up removes what was kept for somebody", f"{A}/core/context.py", " OR error IS NOT NULL", "", "independent: original"),
    ("a failed import takes back files of others", f"{A}/workspace/archives.py", "                return s == new\n", "                return True\n", "independent: import"),
    ("an import replaces what came after its beginning", f"{A}/workspace/archives.py", "lambda s, old=old: s == old)", "lambda s: True)", "independent: import"),
    ("the room for the originals is not asked for", f"{A}/workspace/patches.py", "(bdir, old), (stage, new)", "(stage, new)", "independent: fit"),
    ("the number of a file is enough to know the original", f"{A}/workspace/patches.py", """        if here.content != f["base_sha256"]:
            return False
        was = moving.look(stage / f"{i}.was")
        return here.same_file(was) if was is not None else here.ino""", """        return here.ino""", "independent: newest"),
    ("an earlier version of somebody stays unnamed", f"{A}/workspace/patches.py", """            if said in ("edited", "unclear") and (held""", """            if said in () and (held""", "independent: newest"),
    ("the number of an imported file can be given away", f"{A}/workspace/archives.py", """            safefs.second_name(slot, beside / f"{i}.set")""", """            pass""", "independent: given_away"),
    # CLAUDE-044: answers and other work
    ("an answer that nobody writes stays", f"{A}/core/chat.py", "        for mid in left:\n            self.db.execute(", "        for mid in []:\n            self.db.execute(", "answers: nobody_writes"),
    ("an answer that is under way is ended", f"{A}/core/chat.py", 'if ((gen := self.generations.get(r["id"])) is None or gen.done) and not', "if not", "answers: under_way"),
    ("it is not said that an answer waits for room", f"{A}/core/chat.py", '"stored": stored})', '"stored": True})', "answers"),
    ("an answer that waits for room cannot be read", f"{A}/core/chat.py", 'if m["status"] == "streaming" and (g :=', 'if False and (g :=', "answers: can_be_read"),
    ("who opens a running review stores what was read before its end", f"{A}/orchestration/runner.py", "                if self.reports(run_id, inp) != reports:\n", "                if False:\n", "rc9_reviews: take_away"),
    ("a model is asked although its answer cannot be kept", f"{A}/core/chat.py", '            await asyncio.to_thread(self.db.execute, "UPDATE messages SET provider_id = ?',
     '            with contextlib.suppress(sqlite3.Error): await asyncio.to_thread(self.db.execute, "UPDATE messages SET provider_id = ?', "answers: every_step"),
    ("an answer of a review is not kept until it can be stored", f"{A}/core/later.py", "        if not await self.store(key, work) and key in self._waiting:", "        work()\n        if False:", "answers: review"),
    ("indexing that broke off is shown as going on", f"{A}/retrieval/service.py", "            self._broke_off.add(project_id)", "            pass", "answers: indexing"),
    # CLAUDE-042: the start
    ("a full disk is an error of the database", f"{A}/ops/storage.py", '        return "is on a file system that is full"\n', '        return ""\n', "small_disk: waits_for_room"),
    ("used up inodes are an error of the database", f"{A}/ops/storage.py", '        return "is on a file system on which no more files can be made (its inodes are used up)"\n', '        return ""\n', "small_disk: no_more_files"),
    ("the server does not go on by itself", f"{A}/ops/storage.py", "            again = not told.is_set() and await asyncio.to_thread(_may_try, settings.data_dir, before, since)\n", "            pass\n", "small_disk: waits_for_room"),
    ("damage counts as a full disk", f"{A}/ops/storage.py", '        return "is on a file system that is full"\n    return ', '        return "is on a file system that is full"\n    return "is full" or ', "health: told_apart"),
    # health
    ("the health page waits for the device", f"{A}/ops/storage.py", "        done, _ = await asyncio.wait({f}, timeout=self.wait_s)\n", "        done, _ = await asyncio.wait({f})\n", "health: device"),
    ("a question that is stored holds up the server", f"{A}/core/chat.py", "                await asyncio.to_thread(store)\n", "                store()\n", "answers: write_lock"),
    ("an end that is stored holds up the server", f"{A}/core/later.py", "                await asyncio.to_thread(work)\n                return True\n", "                work()\n                return True\n", "answers: in_a_thread"),
    ("a full disk is ready", f"{A}/ops/storage.py", '"full" if free < NOTHING', '"low" if free < NOTHING', "health: state_of"),
    ("an empty folder of no project stays", f"{A}/core/context.py", "                | datadir.empty_workspaces(", "                | set() and datadir.empty_workspaces(", "patches: never_came"),
]


def trial(n: int, work: Path) -> tuple[int, str, str, float]:
    what, file, old, new, tests = MUTATIONS[n]
    there, start = work / f"m{n}", time.monotonic()
    shutil.copytree(ROOT, there, symlinks=True, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"))
    try:
        p = there / file
        text = p.read_text(encoding="utf-8")
        if text.count(old) != 1:
            return n, "NOT APPLIED", f"found {text.count(old)} times", 0.0
        p.write_text(text.replace(old, new), encoding="utf-8")
        name, _, only = tests.partition(": ")
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--basetemp", str(work / f"t{n}"), f"tests/integration/test_{name if name.startswith('rc') else 'rc10d2c_' + name}.py", *(["-k", only] if only else [])], cwd=there, capture_output=True, text=True, check=False)
        failed = [x.split("::")[1].split(" ")[0] for x in r.stdout.splitlines() if x.startswith("FAILED")]
        return n, "noticed" if r.returncode == 1 and failed else "NOT NOTICED", ", ".join(failed) or r.stdout[-300:], time.monotonic() - start
    finally:
        shutil.rmtree(there, ignore_errors=True)
        shutil.rmtree(work / f"t{n}", ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--at-once", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--work", type=Path)
    args = ap.parse_args()
    if args.work:
        args.work.mkdir(parents=True, exist_ok=True)
    which = [int(x) for x in args.only.split(",")] if args.only else list(range(len(MUTATIONS)))
    bad = 0
    with tempfile.TemporaryDirectory(dir=args.work) as tmp, ThreadPoolExecutor(args.at_once) as pool:
        for n, result, detail, seconds in pool.map(lambda n: trial(n, Path(tmp)), which):
            bad += result != "noticed"
            print(f"{n:2} {result}: {MUTATIONS[n][0]} ({seconds:.0f} s): {detail}", flush=True)
    print(f"{len(which) - bad} of {len(which)} noticed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
