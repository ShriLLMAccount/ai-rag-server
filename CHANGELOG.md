# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow semantic versioning.

## [Unreleased] — 0.1.0rc9 (conversations, development workspace, costs, evaluation)

Ninth release candidate, built on the exact RC8 commit `a2778e1`. Focus: use it every day for conversations and for development, know what a request may cost, and measure what it does. The database schema goes from 9 to 18; an upgrade
migrates it after its backup. Evidence and limits: `docs/rc9/`. **Not production-ready.** No request was sent to a provider outside, and nothing ran on the owner's computer.

### Changed: what an operator has to know
- **A provider in the cloud gets no request until an administrator has decided about costs**: only what is listed as free, or requests that may cost money. RC8 had no such question. `airag upgrade --dry-run` and `airag preflight` name the
  providers that wait for it.
- `free_only` promised too much in RC8 when several requests ran at the same time or an answer was stopped. What holds now, and what cannot be guaranteed: `docs/rc9/COST_CONTROLS.md`.
- PDF and Office files are read in a process of its own with limits for time and memory.
- `DELETE /api/files/{id}` refuses (409, with the names) to delete an attachment that other conversations use too, unless `anyway=true` is given. Answers to deletions have the new field `left`.
- An answer ends with an error if one of its sources was changed or deleted before the request left; no other provider is asked with the old text.
- A backup could hold passages of a file from before a change that kept its size and time, and so could an installation restored from it. Now the index in an archive fits the files in the same archive, and a restore puts archives of older versions right.
- **After a restore on another machine, into an empty directory or over a damaged database nothing leaves the own network** until `airagctl reconcile --confirm`. The application cannot know there what was decided and used since the backup.
- **An upgrade that changes the schema is refused if its backup would be incomplete** (an upload or a workspace is missing or damaged), before anything is stopped. `--accept-incomplete-backup` accepts it.
- `undo-restore` keeps what was decided and used since, ends all sessions like a restore, and refuses data that this version cannot use. `--force` is for a damaged database that can still be read.
- `verify` and the page name the state of a backup: good, incomplete, damaged, not checked. An undamaged archive whose upload is not what was uploaded counts as incomplete, no longer as good.
- **A restore over the same installation keeps the present passwords. On another machine those of the backup let nobody in** until you have confirmed them at the machine (`airagctl user confirm`) or set new ones: `docs/rc10d3a/SIGN_IN_AFTER_RECOVERY.md`. A script that restores somewhere else and signs in needs that step.
- **Only administrators push with the git credential of the server.** For others: `airagctl user allow-push NAME`.
- Disabling the only administrator who can sign in is refused without `--force`. Workers that somebody has let in end when that account is disabled, demoted or removed.
- `POST /api/auth/login` answers 403 with `code: sign_in_held` for an account that waits. A page that was opened by another person gets 409 with `code: other_user`.
- `prune` keeps the newest complete backup of each kind, also if it is older than asked for, and deletes nothing where it cannot find out which one is complete. `export-backup` reads the whole archive first.
- The list of backups and the page say what the last check found *then*, and that a file has changed since. Backups that an older version has checked count as not checked until the next `verify`.
- Requests that are counted on a day still to come (the clock was set back) count as used today, and hold connections outside after a restore.
- The first start after RC10D.1 or earlier cleans remains of earlier deletions out of the search index. There is no migration of the schema.

### Added
- **Accounts on the host**: `airagctl user` lists, creates, disables, demotes, signs out, confirms and removes them; removing transfers what they own and deletes nothing. *Sign out everywhere* in the page. `docs/rc10d3a/ACCOUNT_MANAGEMENT.md`.
- **Record of costs**: every request with its purpose, tokens and cost; *unknown* is a value of its own and never zero. Budgets for a day and a month that hold for requests at the same time.
- **Connections**: everything, only the own network, or only this computer (offline). One page shows every connection that is possible and why.
- **Conversations**: pin, search in the text, change a question and keep the earlier version, answers to choose from, drafts, copy from a place, previews, formulas, summary of long conversations, and what an answer is based on.
- **Project memory** for conversations too: chosen, shown before it is sent, and never written by a model alone.
- **Workspace**: find and replace, history of a file, side by side comparison, acceptance of single files of a change, a bin for deleted files, questions about marked lines, read-only projects.
- **Documents**: page with state, reasons and passages; XLSX, PPTX, notebooks, better DOCX and tables.
- **Reviews by several models**: complete findings, check of quotations, joined and disputed findings, decisions, comparison, a cost limit that holds.
- **Specifications** with milestones over several runs, and one page with everything that runs or waits.
- **Providers**: Groq and Cloudflare (tested with imitations only), order of providers for a failure, who would be asked and why not the others, usage of 14 days, limits with their source.
- **Research on the web**, off by default: every question is approved word for word, public projects only; excerpts by hand without any connection.
- **Evaluation**: 29 deterministic scenarios of the application, six sets of questions and tasks, preview of what would be sent, comparison with intervals, export; `airag eval`.
- Reranking (experimental, off), `workers/common/airag_fit.py` (estimates which model fits which machine), *First steps* with a demonstration that needs no model.

### Fixed
- After the review of RC9 (RC10D.3A), accounts and sessions: an account that was disabled, demoted or given a new password while somebody signed in still got a session; a worker that was revoked while it waited got the next question; evaluations went on without the rights for them; undoing a restore chose a password by the clock; a deleted account
  could come back enabled. Ten typing mistakes of one person no longer lock out everybody behind the same address. The sign-in page tells a wrong password from a server in trouble, several tabs go on after signing in anew, and nothing of the person before stays in the browser. Large uploads are read only from somebody who is signed in.
  Evidence: `docs/rc10d3a/`.
- After the review of RC9 (RC10D.2C), full and failing storage: a request that failed said "nothing was partially saved" although a project, a file or a message was there; now the answer says `rejected`, `partial` (with names) or `unknown`, and a missing audit entry no longer turns a success into an error but waits and is announced
  (`X-AIRAG-Incomplete`). A patch that does not fit is refused before its first file is touched, and putting files back needs no room. No model is asked when its answer could not be kept. Reviews and index updates end instead of staying "running". A server on a full disk answers 503 with the reason and starts by itself when there is room.
  `/healthz` no longer waits for the write lock; new: `/livez` and `/readyz`. Evidence: `docs/rc10d2c/`.
- After the second review of RC10D.2C: undoing a patch replaced or deleted what somebody had saved while it went on; taking a patch back removed files with the same content that it had not made; originals could change after the patch, and the undo called that restored. Now files change places in one step and are looked at
  afterwards, whose file it is does not depend on its content, and originals are independent copies that are compared. An undo that meets newer work stops there and names all files. A failed import of an archive leaves files that somebody has changed since. An applied patch keeps its originals twice.
- After the review of RC9 (RC10D.1): identical documents that arrived at the same moment could delete each other. Attachments of a conversation that goes on in another project were deleted with the first project, and could not be
  used again there. A document that is sent again with a stricter class, and an attachment that leaves a project, keep the stricter protection.
  An attachment that another conversation used for the first time while its own one was deleted could be lost; now the question keeps it, or is refused (409) and not stored.
- After the review of RC9 (RC10D.2B), recovery: undoing a restore brought older rules for privacy and lower spending back; a restore began the daily counters of providers and research again; a backup passed although an upload was damaged;
  an interrupted upgrade used a damaged backup again; a rollback recommended a way to a newer schema; backups with a foreign name were missing in the list and in `prune`; a killed check left the unpacked database for up to a day. New:
  `airagctl reconcile`, `verify --trial-restore`, `prune --imported`, `export-backup NAME -` and `import-backup -`. Evidence: `docs/rc10d2b/`.
- After the review of RC9 (RC10D.2A), deletion: words of deleted documents stayed readable in the search index and in new backups; workspaces of deleted projects could stay on the disk and enter new backups; attachments, summaries and the
  text of notebook and worker jobs outlived their question; an interruption could bring a deleted or replaced document back into the search. Now records go in one transaction, the answer says what the disk did not give up, and
  `airag cleanup` shows and removes what is left. Rules: `docs/rc10d2a/OWNERSHIP_AND_DELETION.md`.
- After the review of RC9 (RC10D.2A), search: changed, moved and deleted files of a workspace were found and cited with their old text until the index was updated, also if size and time were the same. Now every passage is compared with its
  file, what changed after the search is not sent to anybody, and the pages, answers and refusals say how many files the index has not read yet.
- Two requests at the same time could both pass a limit; the cost of a stopped answer was not seen.
- `max_cost_usd` of a review was accepted and ignored.
- Reading a run in the moment in which it ends was an internal error.
- A command with a setting that does not exist was accepted, and the setting ignored.
- A new answer deleted the old one.
- Later passages of a long table did not have the names of its columns; DOCX lost headings and tables.
- Eight internal reviews, and four more of the corrections themselves, found about 180 mistakes, some of them older than this version: among others, a private key in a file given along could be sent in part, two people saving the same file could lose a text, a folder was deleted
  without a copy, an older backup took back stricter rules, and one user could stop the server for all. Each with its test: `docs/rc9/REVIEW_FINDINGS.md`.
- In a low window (a phone on its side, 200 % zoom) a conversation showed no message. The keyboard focus survives lists that are drawn again.
- The check of statements against sources took some wrong statements for confirmed and some right ones for wrong; the corrections are in `docs/rc9/EVALUATION_RESULTS.md`.

## 0.1.0rc8 (providers, local models and notebooks)

Eighth release candidate, built on the exact RC7 commit `7f52600`. Focus: connect a model, know what is proven about it, change it, and know what leaves the computer. The database schema goes
from 7 to 9; an upgrade migrates it after its backup. Evidence and limits: `docs/rc8/`. **Not production-ready.** No request with a key was ever sent to Gemini or OpenRouter, and nothing ran on Kaggle or Colab.

### Added
- **Providers in the browser**: entries for llama.cpp, Ollama, another computer, Google AI Studio, OpenRouter (free models only) and notebooks; a test with real requests; and for every provider what of
  it is proven: reachable, key accepted, model listed, answer seen, embeddings seen. A key is never typed in there, only the name of its variable.
- **Embedding model in the browser**, independent of the model that answers. It is tried first, and a change says what it means for each project. Text of a project goes to an embedding model elsewhere only after
  its owner agreed; that can be taken back.
- **`airag try`** (`./airagctl try`): ten questions about an invented project through the whole application, with a report without private things.
- **Sample project** with nine questions, some of them without an answer on purpose, and a small task for the coding agent.
- **Jobs for notebooks**: look at what is sent, cancel, a result that names the model that really ran. The notebooks take the model that the job names, continue broken downloads and refuse what does not fit.
- Provider kind `ollama` in full use, reasons why a provider was passed over, time to wait after a rate limit, `max_retries` and `omit_params` per provider and model.

### Changed
- **"local" is only accepted for an address of this computer.** An entry with another address is treated as another computer of yours, without `local_only` data.
- `free_only` checks the price list before every request of every kind and stops a provider that reports a cost. A paid provider never steps in for a free one.
- A request that a cloud provider may have processed is not repeated by itself; an interrupted review or agent run in a cloud step waits for a decision.
- Unknown keys in a provider entry are refused instead of ignored. The preset for llama.cpp uses port 9931, because 8080 belongs to this application.
- After the vendors' pages were read: at OpenRouter only names ending in `:free` and `openrouter/free` count as free; Gemini models that think get 8192 tokens for it on top of the length of the answer
  (`max_output_tokens` of a model limits both), and models after `gemini-2` no longer get `temperature` and `top_p`, which they ignore.
- Requests are counted one by one when they are sent, tests and embeddings included, and the daily limit holds for all of them.
- The keyword index no longer depends on the embedding model: if that fails, documents are found by keyword and the next run goes on.
- Notebooks run jobs that you carry by hand unless you deliberately choose worker mode.

### Fixed
- An answer that broke off could be stored as complete (streams, notebooks, workers).
- Tool calls, thinking models, empty lines, wrong types and other peculiarities of servers: 53 of 69 new protocol tests fail on RC7.
- An empty prepaid credit at Gemini was called a rate limit and could be tried again; a used-up spending limit or a content filter of the account at OpenRouter was called a wrong key; the end of OpenRouter's limit for free models was not read.
- An index run went on sending documents after their classification was raised, their approval withdrawn or the provider exchanged.
- Error texts could contain the key; a pasted Google key was stored as the name of a variable.
- What was typed or attached was lost or sent to the wrong provider when the provider of a conversation was changed.
- A job file could be downloaded after its approval was withdrawn.
- A provider with one wrong setting made the whole list unusable, or kept the server from starting. It is switched off now, with the reason; `airag preflight`, `check-config` and the rehearsal of an upgrade name it.
- A question went to an embedding model on another computer although no provider was allowed to answer it.
- An approval that was withdrawn while a question waited, or before a request was repeated, did not count for this question.
- A dialog stayed open after *Back* and could draw one page over another; a click beside it threw away what was typed.
- *Admin → Status* could show the former result of a backup check as the present one for up to 15 seconds.

## 0.1.0rc7 (installation, recovery and operation)

Seventh release candidate, built on the exact RC6 commit `8ec0a6c`. Focus: install it, keep it running, repair it, and move it to another machine. The coding agent, search and
models are unchanged, and so is the database schema (7). Evidence and limits: `docs/rc7/`. **Not production-ready.**

### Added
- **`./airagctl`**: check a machine, write `.env` for it, build, start, stop, status, backups in and out, restore, upgrade with automatic return, rollback, diagnostics without private things, uninstall
  without data loss. Bash and Docker are enough; `--dry-run` shows what would happen. It installs nothing, opens nothing and never uses sudo.
- **Backups of one point in time**, checked when they are made, with links, empty directories, times and Git repositories. `airag backup list`, `prune`, `airag cleanup`.
- **A restore that survives a kill at any moment** and can be undone (`undo-restore`). The present data is moved aside, never deleted. Single files can be taken out of a backup (`unpack`). Nothing continues by itself afterwards: unfinished work is paused, approved commands are asked for again.
- **Upgrades on a copy** after a verified backup, exchanged by one rename. A version that does not start is replaced by the previous one. A lost connection does not interrupt an upgrade once it has begun; before that, during the build, nothing has changed yet.
- **Locks**: one server and one maintenance operation for each data directory.
- **Admin → Status** shows memory, disk, backups, what needs attention, what waits for you, and whether an upgrade is possible. A backup can be made and checked there.
- User, memory and processor limits come from `.env`; ARM64 is built and tested. Python packages are locked with hashes.
- `airag preflight`, `airag diagnostics`; systemd units and a timer in `deploy/systemd/`.
- `scripts/migration_drill.py` (three machines), `scripts/upgrade_drill.py` (upgrades that go wrong), `scripts/stability.py` (hours of mixed load), `scripts/bench_server.py`.

### Fixed
- A Git repository in a workspace could be unusable after backup and restore (empty directories were not archived).
- A restore was possible while the server ran; one that was killed half way left an empty installation that called itself healthy; after a crash nothing could be restored.
- Any command of a newer version migrated the database without a backup. A second server on the same data marked the work of the first as failed.
- After a restore, reviews and agent runs asked providers again by themselves, and old sessions and worker tokens were valid again.
- `/healthz` answered 200 when the database could not be read.
- A full disk lost the answer that was being written and gave "internal server error" for most requests.
- A sandbox container could go on running after the application had ended. Two installations on one machine removed each other's containers.
- With the sandbox, Docker created the workspace directory as root at the first start, and no project could be created.
- `compose.yaml` did not start on a machine with fewer than three processors.
- Files of interrupted uploads, writes and imports, and expired sessions stayed for ever.
- Connections of ended threads stayed open, so the server could run out of files after days.
- Under load the server grew by about 40 MB per hour until it was restarted: memory that was free again was kept in separate pools of the C library. The image and the systemd unit limit these now, and large blocks stay out of them.
- The check of answers and the search remembered whole passages and long checksums; full, these caches could take several hundred megabytes. They are limited by the length of the texts now.
- Every small file was read into a buffer of 1 MB, by the search index, the workspace and the check of a backup. The buffer is 64 KB now.
- When a project was deleted, the files as they were before its patches stayed on the disk and went into every backup. They go with the project now, and what earlier versions left behind is removed at the start (older than an hour, and unknown to the database).
- What was confirmed in the last seconds before a power cut could be lost; the database and uploads are flushed first now.
- Twenty browsers at the same time were much slower than one after the other.
- Many sign-ins at the same moment could end a server with little memory, without an account, because each check of a password takes 32 MB on purpose; and more
  wrong passwords were checked than the limit allows. Two are checked at a time now, and the limit is asked again before each.
- A backup said nothing about a workspace or an upload that was missing on the disk, and a small crafted archive could fill the memory.

### Changed
- **`compose.yaml` has no processor limit unless `AIRAG_CPUS` is set** (it was 3), and does not create a missing data directory any more.
- Only `airag serve` and `airag upgrade` change the database schema; other commands refuse data of another version.
- Everybody has to sign in again, and workers have to be enrolled again, after a restore.

## 0.1.0rc6 (requirements and evidence)

Sixth release candidate, built on the exact RC5 commit `fc962ef`. Focus: does the finished change do what the task asked for, and how does anybody know? Evidence and
limits: `docs/rc6/`. **Not production-ready.**

**Measured with a real local model (gpt-oss 20B) on 17 unseen invented tasks:** RC6 solved 8, RC5 2, a single request to the same model 4; that is not a proof (p = 0.07). RC6 read 25 % fewer tokens than RC5. **6 of 13 results of RC6 whose tests had passed were still wrong**: read every change.
The strategy *quick* solved 7 of the same tasks with a third of the tokens, *thorough* 7 with 41 % more. Before a correction an earlier version had solved 3 of 17 other tasks, RC5 5. `docs/rc6/CODING_EVALUATION.md`.

### Added
- **Every point of a task is listed and followed to the end.** Sentences, list entries and acceptance criteria become stored requirements with their own words. No model
  can drop, reword or fulfil one. You can correct, add, answer, waive or confirm them.
- **Tests from the task, written before the change** in a request of their own that sees no plan and no change. You approve them next to the words they check; then they run
  *without* the change, because a test that passes already shows nothing. The author of the change learns about a test only when it fails.
- **Evidence for each point**, bound to exactly these files and this wording: a test that failed before and passes now, a look-up in the difference, or your own confirmation.
- **Completion levels** (verified, please look, partly, not verified, failed) decided by the weakest required point instead of "tests passed".
- **Strategies** quick, standard and thorough, chosen by what can be counted and explained; you can choose another one. Limits and approvals are the same for all.
- **Diagnosis of failed tests** without a model: broken behaviour, missing name, wrong value, mistake in the test, something missing in the sandbox. A correction that makes things
  worse, breaks a test of the project or gets no further is taken back.
- **A failing test from the task has to be confirmed before the program is corrected for it.** The model works out the value once more without seeing what the test expects or what the program returned, and the
  application compares. Otherwise you are asked to correct the test or to leave it out; then its requirement stays unproven. No approved test changes without you.
- **If a model says that the task lacks something, you are asked**, instead of the model being pressed until it invents a value.
- **A test that calls the present program wrongly** (creates something without its values, sets what cannot be set) is compared with the task and the definition before the change, so that the program is not bent to fit it. Lists of definitions now show what a data class is created from. If it has the same fault after that, you are asked to leave it out; its requirement then stays unproven.
- **If a task is about a failing test**, the request shows the definitions that this test runs through, also in files that share no word with the task. A question that the model has asked already is not answered again.
- **Before anything runs**, a change that uses a name which nobody defines is sent back once; if it stays, you see a warning. A task that the program fulfils already can end without a change.
- **Answers in a slightly wrong form are used if their meaning is clear**: a single function instead of the complete file, replacements that come together with a fragment. You see a remark; everything else is sent back as before.
- **Calls that a server throws away** (llama.cpp with gpt-oss, if the tools are only described in the text) are noticed, and the tools are declared from then on; `native_tools: false` still switches that off.
- **Other models for single roles**, now also for the tests; the result says whether tests and change come from the same or from related models.
- Memory keeps your decisions and points that tests showed, counts how often an entry was used, and forgets what belongs to changed files.
- **Benchmark**: 66 new invented tasks (18 development, 14 validation, 34 held out and frozen) with hidden tests for each single requirement; the runner compares versions,
  strategies and a single request, and is tested itself. `scripts/context_cost.py`, `scripts/repo_scale.py`.

### Changed
- Passwords and keys with a type in front of them (`password: str = "..."`) are hidden from models, logs and the index as well, and the secret scanner finds them. RC5 did not.
- Requests contain only the formats, rules and tools that the step can use; small programs are shown completely, large projects by folders instead of a list of files.
- A model that repeats itself without end is stopped; what was complete before is used.
- Migration 0007 is forward-only: make a backup before the upgrade. Runs that RC5 started can be finished; they have no list of requirements. Nothing has to be indexed again.

### Fixed
- 105 findings of six separate-context reviewers in RC6 itself and its benchmark, 12 of them critical, corrected with regression tests (`docs/rc6/ENGINEERING_REVIEW.md`).
- Defects that RC5 has as well: a request could be larger than the model's window after several files were read; content could end its own data block; a plan was not tried again with
  less when the provider refused the length; the tokens of native tools were not counted; every start of the server left two empty folders in the system's temporary directory.

## 0.1.0rc5 (coding agent)

Fifth release candidate, built on the exact RC4 commit `fc3209a`. Focus: a coding agent that works in small steps, stops at every decision, survives a
restart, and does not call its own work correct. Evidence and limits: `docs/rc5/`. **Not production-ready.**

**Measured with a real small model (3 billion parameters) on 24 invented tasks that were kept apart:** the agent solved 10, one single request to the same model 7; that difference can be chance.
The agent broke no test that had passed before, the single request did in 6 tasks. **11 of 21 results whose tests had passed were still wrong**: read every change. `docs/rc5/CODING_EVALUATION.md`

### Added
- **Coding agent** (*Agent* page and the *Agent* tab next to the editor). Task or imported specification → plan → change → tests → correction → optional review →
  result. Each run is a state machine stored in SQLite: it can be paused, continued, cancelled and resumed after a restart or a lost connection.
- **Four separate decisions** (plan, change, command, result), each bound to exactly what was shown and used once. There is no automatic approval. Work happens in a
  hidden copy; your project changes only when you apply the result, as one patch that can be reverted. Your own changes in the meantime are never overwritten.
- A plan without tests gets a step that writes some (on by default, can be removed), because a wrong change passes where no test looks at what is new.
- **Evidence instead of statements**: "tests passed" needs a run of exactly this content, with tests that were seen to pass. Missing, skipped, switched-off and
  weakened tests are noticed. The page says what passed tests show, for example that none of them is new.
- **A model's account of its change is compared with the change**: a function that it says it corrected and did not touch, a test that it says it added, functions that
  disappeared and are still used elsewhere.
- **Specifications**: Markdown from another AI is read by simple rules, kept word for word, and never silently cut.
- **Repository map** (symbols, imports, calls, tests) that finds the files for a task without an embedding model.
- **Context built within a limit**, with a record of what was sent, what was left out and why this model was asked.
- **Limits** for requests, tokens, time, corrections, files and changed lines; a stopped run keeps its work and can go on with higher limits.
- **Roles**: other models for planning, tests, documentation, correction and review. Never chosen automatically.
- **Project memory**: decisions, commands and conventions with origin and validity; what a model notes is used only after a person confirms it.
- **Review of a finished change by other models**, with the older review workflow; notebook jobs for each request; dashboard; a report for each run.
- **Coding benchmark**: 42 synthetic tasks (18 for development, 24 held out and frozen) with acceptance tests that no model sees, `scripts/coding_eval.py`;
  `scripts/eval_repomap.py` and `scripts/bench_agent.py`.

### Fixed
- Limits that RC4 had listed: two of its examples of wrongly confirmed statements, keyword search over many documents (a quarter to a third less time), and slow
  patterns that a hostile document could use to stop the server for seconds.
- 64 findings of three separate-context reviewers in RC5 itself, corrected with regression tests (`docs/rc5/ENGINEERING_REVIEW.md`).
- A patch changed line ends or the end of a file next to the edited place, and lost the executable bit (also in RC4).
- A job file for a notebook could still be downloaded after its project had become stricter (also in RC4).
- *Diagnose* names settings of a model that nothing reads, for example a misspelled one; they were ignored without a word.
- On Python 3.11 the server could hang when it was stopped, because `asyncio.wait_for` loses a cancellation there (also in RC4).

### Changed
- Migration 0006 is forward-only: make a backup before the upgrade. A backup made with RC4 can be restored in RC5. Nothing has to be indexed again.
- Everything that existed keeps its interface. The agent can be switched off with `AIRAG_AGENT__ENABLED=false`.

## 0.1.0rc4 (grounded answers)

Fourth release candidate, built on the exact RC3 commit `ca37008`. Focus: answers that can be traced to documents, and
measuring how often they are right. Evidence and limits: `docs/rc4/`.

**Measured with two small real models on held-out questions:** when the documents have no answer, strict mode makes one up in 10 of 77 and 6
of 24 cases (RC3: 54 and 13). It also loses about three of five right answers, so *assisted* is the default.

### Added
- **Answer modes** general, assisted and strict, per message, conversation and project. Strict shows only statements that a
  retrieved passage confirms, otherwise the reason why there is no answer; the statements it withholds appear only in the details.
- **Claim-by-claim check without a second model** (numbers, codes, names, table columns, negation, sizes, two-step evidence),
  conflicts between documents, outdated documents, and text addressed to AI assistants, which never counts as evidence.
- **Evidence panel**: retrieved and referenced sources are separate; statement, confirming passage and lines; what was
  withheld and why; whether a cited document changed since. Stored with the message (migration 0004).
- Structured output requests for OpenAI-compatible servers, Gemini and Ollama, with a fallback for servers that refuse them.
- Evaluation set (413 questions, 13 synthetic collections, frozen held-out part) and tools: `scripts/grounding_run.py`,
  `grounding_grade.py`, `grounding_retrieval.py`, `bench_scale.py`.

### Fixed
- 20 defects found in a review of RC3, each with a regression test (`docs/rc4/INDEPENDENT_REVIEW.md`). Among them:
  text derived from sensitive documents could go to a provider that is not approved for it in the next turn; long private keys
  were not redacted before indexing; a failed re-index lost the old index; prompts could exceed small context windows.
- Answers that a provider ended with an error or a content filter were stored as complete.
- Assisted mode: small models often began their answer by copying a whole source. The prompt now ends with what to do.
- Moving quickly between pages could draw the chat page twice, so that a button acted on the wrong copy (present since RC1).
- After the first held-out result strict mode was corrected once more, with new development questions: an answer needs the kind of value
  that was asked for, a current document replaces an outdated one, sentences put together from unrelated passages are withheld, and a
  confirmed statement no longer disappears with an unconfirmed addition. That did not raise the held-out result.
- 54 findings that three separate-context reviewers made in RC4 itself, corrected before the held-out results were looked at. Among them:
  part of a private key could be shown at the cut of a long attachment, a key without its end was not redacted, a hanging request
  blocked the menu, and a command cancelled while it ended was stored as completed.

### Changed
- Keyword search matches regular word forms. The default hash vectors only fill up keyword results; they no longer reorder
  them. Embedding-model vectors are fused as before.
- `use_retrieval` still works: `false` means general, `true` means assisted.
- Migrations 0004 and 0005 are forward-only: make a backup before the upgrade. A backup made with RC3 can be restored in RC4.
- The text of finished worker and batch jobs is no longer kept in the job table; it is only in the message. 0005 empties the old ones.
- **Index every project once after the upgrade.** That run rebuilds all chunks, because redaction and page numbers changed;
  until then an old index keeps what RC3 stored, including long private keys it did not redact. Document ids are kept.

## 0.1.0rc3 (inference integration)

Third release candidate, built on the exact RC2 commit `ab501f8`. Focus: make real inference and real semantic retrieval
work and measurable. Evidence and limits: `docs/rc3/`. Not an independent audit.

### Added
- **Real local inference validated** end to end (llama.cpp + a pretrained 1.7 B model; retrieval, streaming, cancel,
  restart, errors) with `scripts/real_inference_smoke.py`, `scripts/real_rag_e2e.py`, `scripts/fetch_oci_model.py`
  (digest-verified model download).
- **Native Gemini and Ollama adapters**; honest capability reporting (`tools`/`json_mode` are never advertised);
  `Retry-After`/`RetryInfo` handling; OpenRouter `free_only` guard; discovery of served context length, vision and pricing.
- **Staged provider diagnostics** (network → auth → discovery → availability → generation → streaming → usage →
  embeddings): admin UI, `POST /api/providers/{id}/diagnose`, `airag provider-check`, `scripts/validate_provider.py`;
  opt-in live tests in `tests/live/`.
- **Embedding profiles and consistency**: vectors are keyed by model, revision, declared dimensions, prefixes, truncation
  and text format; interrupted re-embedding is resumable and never searched half-built; dimension changes are refused;
  weighted RRF, optional path/symbol boost and cosine floor (default off); query/document prefixes.
- **Notebooks**: hardware detection, memory estimate (KV formula verified against a real run), refusal before download,
  smoke test, bounded runs (`--max-jobs`), `MODE = "batch"` by default; TPU notebook labelled experimental.
- **Manually carried batch jobs** (`batch_export` provider, `/api/batch/*`, `airag_batch.py`): no connection from the
  notebook to the server; results are untrusted, single-import, expiring.
- Retrieval evaluation with a real embedding model (`scripts/eval_retrieval_semantic.py`, Tideline dataset).

### Fixed
- llama.cpp context-overflow errors were reported as generic `bad_request`; HTTP 402/408/529 mapping.
- `models = ["name"]` in the shipped example configuration crashed on first use.
- An embedding failure during indexing was an unhandled HTTP 500 (now 502, resumable).
- The diagnostics never call a simulated provider "verified inference".

### Changed
- Provider-embedding vectors are stored under a new key format; an RC2 provider-embedding index is rebuilt once
  (document by document). Hash-embedding indexes are unchanged. Migrations 0002 and 0003 are forward-only.

## 0.1.0rc2 (audit-hardened)

Second release candidate: the result of a fresh-context, AI-assisted audit of 0.1.0rc1 (commit `821916d`). It is
**not** an independent external audit. Details: `docs/audit/` (findings AUD-001 … AUD-026).

### Security
- Indexer reads workspace files fd-relative (no symlink swaps); embedding approvals are evaluated live (revoking
  or disabling a provider takes effect immediately); `extra_headers` can no longer carry credentials; local
  providers ignore environment proxies by default; push validates `pushurl` and scopes the askpass helper; git
  refuses to run while a sandbox that could rewrite `.git` is active and uses explicit `--git-dir/--work-tree`;
  address policy uses `not is_global` (CGNAT/Tailscale ranges, IPv4-mapped, NAT64) and git clone/push pin the
  checked addresses; provider URLs reject metadata/link-local targets; sandbox executions are capped by file size
  and watched against the workspace quota; login lock-out is per (username, client) with a high global ceiling,
  successful logins no longer reset the IP-wide counter, password changes are throttled; review inputs are
  redacted; tar archives cannot force unbounded decompression; compose broker mounts only `workspaces`.

### Reliability
- Streams ending without a finish marker are errors (were stored as complete answers); provider responses
  (lines, error bodies, discovery/embedding bodies) and total output are bounded; disk-full is a clear 507;
  `regenerate` can no longer lose the user's message; backups are consistent under concurrent writes, verified
  after creation and preserve the executable bit; patch apply detects edits that slip in after the staleness check
  and reports incomplete rollbacks honestly; the edit-block parser is linear; workflow budgets cannot be exceeded by
  parallel steps; malformed `usage` can no longer break accounting; create-only writes are atomic.

### Performance
- Indexing about 40 % faster (memoised hash-embedding features, bit-identical output); vector-cache load for
  100k × 768-d chunks peaks at 364 MB instead of 967 MB and is bounded by bytes (`retrieval.vector_cache_mb`).
- Retrieval: adjacent query words are also tried as `snake_case`/concatenated identifiers (keyword success@1 0.61 → 0.83
  on the synthetic evaluation set).

### Changed / compatibility
- Provider configurations with credential-looking `extra_headers` are rejected on save; older stored ones keep
  loading but those headers are **not sent** (a warning is logged): use `api_key_ref`.
- `trust_env_proxy` now defaults to `false` for `local`/`private_remote` providers (still `true` for `cloud`).
- Setting `ssrf_allow_private_provider_urls` (never read) was removed; remove it from configuration files.
- Worker notebooks require `HF_REVISION` (a 40-hex model commit) and verify `MODEL_SHA256` when set.
- New settings: `chat_max_output_chars`, `retrieval.vector_cache_mb`. No schema migration; data created by 0.1.0rc1
  opens unchanged and vice versa (verified).
- Execution status `quota` and HTTP 507 are new outcomes.

## 0.1.0rc1 (original implementation, commit 821916d)

Experimental release candidate — development-environment tested, physical deployment and live-provider
validation pending. Not published as a release.

### Added
- Chat with persistent conversations, project threads, rename/delete/export, streaming with
  cancellation and resume, markdown and code highlighting, attachments (text, PDF, code, images for
  vision-capable providers), citations, system instructions, provider availability indicators.
- Retrieval: ingestion of text, Markdown, code and PDF; repository indexing with code symbols;
  configurable chunking; SQLite FTS5 keyword search, vector search and hybrid fusion; incremental
  re-indexing and deletion; per-project isolation; secret redaction before indexing. Deterministic hash
  embeddings (not semantic) by default, provider embeddings optional.
- Browser coding workspace: file tree, editor, upload, ZIP import/export, assistant panel, patch
  proposals with diff preview, approval, drift detection, atomic apply, revert and audit; sandboxed
  command runner (disabled by default) through a separate sandbox broker; git integration with
  hardening and push guards; per-project search.
- Provider-agnostic inference: simulated provider, OpenAI-compatible adapter (llama.cpp, Ollama, vLLM,
  OpenRouter, Gemini compatibility endpoint, OpenAI), worker pools; discovery, health, capabilities,
  concurrency limits, timeouts, bounded retries, usage and daily limits, circuit breaker, explicit
  fallback.
- Privacy classifications (`public`, `private`, `sensitive`, `local_only`) and routing policies with no
  implicit fallback.
- Distributed workers: enrollment tokens, outbound long-polling, leases with fencing, idempotent
  streaming, reaping, revocation; standalone worker client; Kaggle GPU, Kaggle TPU and Colab notebook
  templates (unverified) and local inference box configuration.
- Multi-model review orchestration: roles, independent reviews, cross-review, synthesis, findings,
  reports, budgets, checkpoints, cancel/resume, handoff records.
- Operations: WAL-consistent backups with verify and restore, admin monitoring, audit log, structured
  JSON logs with redaction, CLI, Dockerfile, hardened compose file, systemd guidance.
- Security: sessions, CSRF and Origin checks, Host allowlist (DNS-rebinding protection), rate limits,
  security headers and CSP, request-size limits, workspace and archive attack protections.
- CI without third-party actions: lint, tests on Python 3.11 and 3.12, Docker sandbox tests, browser
  E2E, image smoke test, secret scanning (tree and history), pip-audit and npm audit.
- Documentation set under `docs/`, notebook generator, secret scanner and opt-in pre-commit hook.

### Fixed during development (with regression tests)
- Sandbox broker rejected every request (FastAPI annotation resolution).
- In-place restore failed on read-only parents; backup verification used the small system temp dir.
- Provider health probes were callable by non-admin users.
- The UI listener accepted any `Host` header (DNS rebinding).
- Several UI issues found by the browser walkthrough (stale views after navigation, error formatting).
