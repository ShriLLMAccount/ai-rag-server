# Remediation report of RC10D.2C

Built on the exact commit `b754d85` (RC10D.2B), on branch `claude/adoring-cerf-v8uog2`, the name that the environment assigned. The review branches were read, not merged. Each finding: [FINDINGS.md](FINDINGS.md).

## What the findings had in common

Four assumptions, each of them nearly always right:

1. **"If it failed, nothing happened."** One handler answered every failure of the storage with the same sentence. It could not know what the request had already confirmed.
2. **"What failed can be undone."** Undoing needed what had just run out: room, and a database that can be written.
3. **"What I looked at is still so."** A file was compared and then replaced, and one with the same content was taken for the same file. This one the second review found (SR-1 to SR-3).
4. **"Whoever sets a state will also clear it."** `applying`, `streaming`, `running`, `indexing` were cleared by the same code that the storage had just stopped. Then only a restart helped.

## What changed

| | |
|---|---|
| **What a request has done is noted where it happens** | `outcome.py` (new). `Database.tx` notes each confirmed or unclear transaction, `safefs` each change to a file. `api/app.py` answers from that |
| **Audit entries wait** | `core/audit.py`: an entry that belongs to a finished action and cannot be written waits in memory, in order, limited in number, and is announced in the answer and the log |
| **Patches prepare first** | `workspace/patches.py`, `workspace/safefs.py`: room is checked and everything is written before the first exchange; exchange and way back are moves. `recover()` can be repeated and runs every 20 seconds if something is open |
| **Files change places and are looked at then** | `workspace/moving.py` (new), `workspace/safefs.py`: one step of the kernel (`renameat2`), then the look; what belongs to somebody else goes back. Used by patches, their undo and recovery, and by imports |
| **Whose file it is** | a second name of each new file and of each original while the patch is being applied or undone, so that no other file can get their numbers; no longer the content alone |
| **Originals** | independent copies with room asked for first, compared at each use; what was written into a replaced file is kept and named |
| **Archives** | `workspace/archives.py`: what an import replaces is moved aside, not read into memory, and moved back. An import that cannot be taken back is a failure of the storage (507/503/500) with names, no longer 400 |
| **Questions and answers** | `core/chat.py`, `api/routes_chat.py`: question and empty answer in one transaction; provider and sources are stored before the model is asked; no question to a model whose answer could not be kept; storing happens in threads |
| **What has to be stored in the end** | `core/later.py`: tried again until it is stored, now also for reviews |
| **States end** | `orchestration/runner.py`, `retrieval/service.py`, `agent/service.py`: reviews and index updates end with a state when the storage refuses a step |
| **A full disk at the start** | `ops/storage.py` (new), `cli.py`, `db/database.py`: exhausted and damaged are told apart; the server waits with 503 and goes on |
| **Health** | `/livez`, `/readyz` new; `/healthz` with its own thread and a limit |
| **Page** | says what the server says; a button puts the files of an interrupted patch back |

**No change of the database schema (18), of the format of backups, or of any setting.** New in answers, additive: `outcome`, `made`, `files`, header `X-AIRAG-Incomplete`, `stored: false` in an answer, state `interrupted` of an index, `storage` in `/api/admin/status`, route `POST …/patches/{id}/finish`.
Changed status: a patch that the storage refuses stays `proposed` (before: `failed` or `applying`); an import that cannot be taken back: 507, 503 or 500 (before: 400). RC10D.2B opens data of this version and the other way round, also in the middle of a patch: `tests/rc10d2c_versions.py`.

**Earlier guarantees** (documents that arrive together, ownership and deletion of attachments, the index that follows the files, confidentiality, integrity of backups, recovery points, retention, the clock, costs and spending, passwords after a recovery, reconciliation): their code was not changed except where it says so above, and all their tests and the
twelve drills of RC10D.2B pass.

## Tests

| | Before (`b754d85`) | Now |
|---|---|---|
| Development container, Python 3.12, with Docker, without the browser | 4,269 passed, 16 skipped, 2 expected failures | 4,673 passed, 14 skipped, 2 expected failures; then two more tests |
| The 118 new tests of the first submission | 103 fail, 15 pass | 118 pass |
| The 286 tests of the second review, on `40b56b4` | 258 fail, 28 pass | 286 pass |
| Faults put into the code | – | 53 of 53 noticed |
| Drills A to O / recovery drills A to L | – / 12 of 12 | 15 of 15 / 12 of 12 |
| Browser | 21 passed | 22 passed (here and on GitHub) |
| GitHub, Python 3.12 (x86-64), first submission | 4,271 passed, 14 skipped, 2 expected failures | 4,389 passed, 14 skipped, 2 expected failures |
| GitHub, ARM64, first submission | 4,271 passed, 14 skipped, 2 expected failures | 4,389 passed, 14 skipped, 2 expected failures |
| GitHub, Python 3.11, first submission | 4,194 passed, 73 skipped, 2 expected failures | 4,302 passed, 83 skipped, 2 expected failures |

**After the second review:** the numbers of GitHub for the last commit are in the description of the draft pull request. The run of `5792084` failed in three of seven jobs with one new test, and for a good reason: [FINDINGS.md](FINDINGS.md#found-by-github-in-the-correction-itself).

First submission: all seven jobs of run [53193185347](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/53193185347) at `cfb8522` passed; after it only documents changed. On the way there, run 53185773784 showed finding 12, and in run 53187537571 the ARM64 job was stopped by its limit of 45 minutes, without a failure: it had needed 41 for RC10D.2B, and the new tests and drills take about six. Its limit is 75 now, and that of the two other long jobs 60 instead of 40 (Python 3.12 took between 31 and 43). Lint, notebooks, scan for secrets (also the history), audit of dependencies, ShellCheck, the image, installation, migration from RC5 to RC8, upgrades that fail and the way back are part of these jobs. Details of faults, drills and the reviewers' scripts: [DRILLS.md](DRILLS.md).

### Counts compared with RC10D.2B

4,271 + 118 new = 4,389. In the browser 21 + 1 new = 22. In the development container two tests were skipped on `b754d85` only because ShellCheck was not installed then; with it the count is that of GitHub. No test was removed, skipped or marked as an expected failure. After the second review 4,389 + 286 = 4,675. On Python 3.11: 4,194 + 108 = 4,302 passed and 73 + 10 = 83 skipped. The ten are the tests on a small file system of their own, which the container of that job may not mount; they run on Python 3.12 on both architectures. One of the 118 belongs to a fault that the browser test of the reviews met on GitHub ([FINDINGS.md](FINDINGS.md), number 12).

### Older tests that were changed

In three tests only the place of the simulated fault was added, because patches and imports now move prepared files (`safefs.put`) instead of writing them (`safefs.write_file`). Every assertion is as it was:
`test_agent_recovery.py`, `test_rc9_review_workspace.py` (`test_an_import_that_fails_half_way_puts_back_what_was_there`), `test_audit_rc2_reliability.py` (`test_patch_rollback_failure_is_reported_honestly`). All other tests that simulate a fault in `write_file` were looked through: they write directly, or fail if the fault does not occur.

In the second review the place of the simulated fault or of the damage was changed in three more, for the same reason: `test_rc10d2c_patches.py` (`test_defect_an_undo_without_originals_touches_nothing` now removes both originals, because one good one is enough), `test_rc10d2c_outcomes.py` (an import takes back with `safefs.take`), and the tools
that end or stop the process at each step know the new step. No assertion was weakened or removed.

## Changes of the development environment

Nothing outside the container. Two checkouts of the repository beside it with Python environments of their own (one of the version before), a Docker daemon and the image `airag-sandbox`, `shellcheck` from PyPI in an environment of its own. All of it was removed or stopped at the end, except the image in the container.
In the workflow: one step with the fifteen drills on x86-64 and ARM64; the permission for small file systems, which ARM64 already had, now for both. No new dependency.
