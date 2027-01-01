# Remediation report of RC10D.2C

Built on the exact commit `b754d85` (RC10D.2B), on branch `claude/adoring-cerf-v8uog2`, the name that the environment assigned. The review branches were read, not merged. Each finding: [FINDINGS.md](FINDINGS.md).

## What the findings had in common

Three assumptions, each of them nearly always right:

1. **"If it failed, nothing happened."** One handler answered every failure of the storage with the same sentence. It could not know what the request had already confirmed.
2. **"What failed can be undone."** Undoing needed what had just run out: room, and a database that can be written.
3. **"Whoever sets a state will also clear it."** `applying`, `streaming`, `running`, `indexing` were cleared by the same code that the storage had just stopped. Then only a restart helped.

## What changed

| | |
|---|---|
| **What a request has done is noted where it happens** | `outcome.py` (new). `Database.tx` notes each confirmed or unclear transaction, `safefs` each change to a file. `api/app.py` answers from that |
| **Audit entries wait** | `core/audit.py`: an entry that belongs to a finished action and cannot be written waits in memory, in order, limited in number, and is announced in the answer and the log |
| **Patches prepare first** | `workspace/patches.py`, `workspace/safefs.py`: room is checked and everything is written before the first exchange; exchange and way back are moves. `recover()` can be repeated and runs every 20 seconds if something is open |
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

@@TESTS@@

### Counts compared with RC10D.2B

@@COUNTS@@

### Older tests that were changed

In three tests only the place of the simulated fault was added, because patches and imports now move prepared files (`safefs.put`) instead of writing them (`safefs.write_file`). Every assertion is as it was:
`test_agent_recovery.py`, `test_rc9_review_workspace.py` (`test_an_import_that_fails_half_way_puts_back_what_was_there`), `test_audit_rc2_reliability.py` (`test_patch_rollback_failure_is_reported_honestly`). All other tests that simulate a fault in `write_file` were looked through: they write directly, or fail if the fault does not occur.

## Changes of the development environment

Nothing outside the container. Two checkouts of the repository beside it with Python environments of their own (one of the version before), a Docker daemon and the image `airag-sandbox`, `shellcheck` from PyPI in an environment of its own. All of it was removed or stopped at the end, except the image in the container.
In the workflow: one step with the fifteen drills on x86-64 and ARM64; the permission for small file systems, which ARM64 already had, now for both. No new dependency.
