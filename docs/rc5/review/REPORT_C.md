# Review C: reading of answers, repository map, interface, documents

> Report of a separate reviewing context (an AI agent with a fresh clone, no part in writing the code), on commit `cccbcec` compared with RC4 `fc3209a`.
> Kept as it was written, apart from local paths. It describes the state **before** the corrections; what became of each finding is in
> [ENGINEERING_REVIEW.md](../ENGINEERING_REVIEW.md). This is not an external audit.

**How this was tested:** locally in the clone, with scripted models (no real inference). Project tests ran directly on this machine instead of in a container. The frontend ran in headless Chromium against the app on 127.0.0.1. No full test suite, no Docker, no network.

**Result:** 27 findings: 2 high, 9 medium, 16 low, none critical. C-1, C-2 and C-3 matter most.

**Reproductions**
- Scripts: `(review workspace)/C-work/` (`p*.py`, `server.py`, `w1.cjs`, `w2.cjs`)
- Tests: `(review workspace)/C/tests/integration/test_review_c.py`, `test_review_c2.py`, `test_review_c3.py`, `test_review_c4.py`. These only print and assert nothing, so their "passed" means nothing.

Paths below are relative to `(review workspace)/C/`; `agent/` and `workspace/` mean `backend/airag/agent/` and `backend/airag/workspace/`. Line numbers marked ~ are approximate.

## High

**C-1 | high | confirmed by reproduction | An imported specification can be missing from every request without notice**
- Where: `agent/spec.py:190` (`select`), `agent/briefing.py:52-117`, `:230`, `:305`
- Expected: `context.py` says required parts are never shortened silently and that the run stops if they do not fit. The UI says "The complete text stays available to the agent".
- Observed: a section larger than its share of the room (45 % for the plan, 30 % for the work) is dropped whole. If nothing remains, the part is not added at all. Specifications without `#` headings always count as one section.
- Evidence (`test_spec_single_section_dropped`): empty task text, one section of about 3300 tokens, 8192-token window.
  - Neither the plan prompt nor the work prompt contains the specification. `left_out` is `[]`, with 169 of 3957 tokens used.
  - The model sees only "Carry out the imported specification." and the run goes on to a change.
- Second variant (`test_spec_crowded_out_by_files`): a 753-token specification is left out because a 3519-token file ranks before it. This appears only in the Requests tab; the model is not told.
- `read_spec` is not offered in the text prompt (see C-11), so the model cannot fetch it either.
- Recommendation: make the specification required when the task has no text of its own. Cut large sections with a visible note, tell the model and the user, and offer `read_spec`.

**C-2 | high | confirmed by reproduction | A result is "verified" although existing tests were switched off**
- Where: `agent/testing.py:266` (`judge`), `:394-450` (`_shape`, `weakened`), `:102` (`detailed`, never called)
- Expected (`docs/rc5/APPROVAL_MODEL.md`): no test that passed before is missing, skipped or failing, unless its removal was accepted.
- Observed (`test_module_skip`): the change adds `pytestmark = pytest.mark.skip(...)` to an existing test file and three trivial tests. The program is still wrong.
  - There are no warnings and `needs_confirmation` is `[]`.
  - With `python -m pytest -q` (the placeholder in the UI) the result is `verified True`, with and without a baseline.
  - The only trace is the note "2 test(s) were skipped", and the UI never displays `verdict.notes`.
- Cause: with `-q` the test names are unknown and only the number of tests is compared, so added tests hide the skipped ones. It was caught only with `-v` plus a baseline, and the baseline is off by default.
- Also without a warning: `pytest.skip(allow_module_level=True)`, `collect_ignore` in conftest, `--deselect` in pytest.ini.
- Related gap: Django's `shop/tests.py` has the role "source" (`agent/repomap.py:118`). Replacing its assertions with `pass` gives no warning; the same change in `tests/test_shop.py` gives three (`p10.py`).
- Recommendation: detect these forms. Do not call a result verified when tests were skipped and the names are unknown. Use `detailed()`, show the notes, and recognise `tests.py`.

## Medium

**C-3 | medium | confirmed in the browser | "Apply" refused because of your own edits, but the offered way out is missing**
- Where: `frontend/static/js/agent.js:201-205`, button at `:451`
- Expected: after the 409 "Take over your changes into the run first", the button for that is there.
- Observed: the card is redrawn only when state, reason, approval, notebook or pause changes. If the project changes while the final card is open, the button never appears.
- Evidence (`w1.cjs` A): after the 409 the buttons are still Apply / Keep as a patch proposal / Something is missing. After a page reload, "Take my changes over into this run" is there.
- Recommendation: include the drift in the key, and redraw after a 409.

**C-4 | medium | confirmed by reproduction | SEARCH text containing a line of 5 to 9 `=` corrupts the file silently**
- Where: `workspace/patches.py:237`, `:321-333`
- Evidence (`p1.py`): SEARCH `Options\n=======\n\n* a` (an ordinary RST or setext heading) is split at the heading. The file ends up with a duplicated heading and list and a stray `=======`. No error, no warning.
- Recommendation: with more than one separator, choose the split whose left side occurs in the file, otherwise refuse.

**C-5 | medium | confirmed by reproduction | Wrong or missing end marks put markers and prose into files**
- Where: `workspace/patches.py:235-238`, `:243-320`
- Observed:
  - A missing `FILE>>>` before a following block puts the prose in between into the first file, without notice.
  - `>>>`, `</FILE>`, `FILE>>`, `FILE>>>.` and similar put the mark and the text after it into the file. The only notice is "the end mark was missing".
  - `>>>>>>>` without the word REPLACE becomes part of the new text, without notice.
  - File content that itself contains `FILE>>>` is cut off there, and an extra file can appear.
- The syntax check catches most Python cases, but not JS, CSS, Markdown or YAML.
- Recommendation: accept the common variants, end a block when the next one begins, and refuse text that still contains marker lines.

**C-6 | medium | confirmed by reproduction | A snippet in a code block replaces the whole file**
- Where: `agent/protocol.py:372` (`_fenced`)
- Observed:
  - One function shown for `web/app.js` turns a 60-line file into 1 line, with only a format remark.
  - With two snippets for one file, the first is lost.
  - A README with an inner code fence is cut off at that fence.
  - Two `<<<FILE` blocks with the same path: the last wins without notice.
- Same root for normal answers: outside Python there is no check for lost functions. A JS file that loses 19 of 20 functions, or a removed JS test, gives no error and no warning. `docs/rc5/TOOL_INTERFACE.md` does not limit these checks to Python.
- Recommendation: do not accept this fallback for existing files when most lines disappear. Add a language-independent warning for large shrinkage.

**C-7 | medium | confirmed by reproduction | The wrong failure is shown for tests with the same name**
- Where: `agent/testing.py:194-199` (`setdefault` by bare test name)
- Evidence (`p5.py`): with `test_a.py::test_empty` and `test_b.py::test_empty` failing, the second gets message, location (`test_a.py:7`) and excerpt of the first. The model receives this for its correction, and the UI shows it.
- Recommendation: also match by the file named in the block, or by order.

**C-8 | medium | confirmed by reproduction | "Ask again if you need it", then "is shown above and has not changed"**
- Where: `agent/engine.py:1045-1054` (`_fit`), `:1299-1310` (`_read`)
- Evidence (`test_reread_after_space_was_saved`, 12000-token window): the first file read is cut to 200 characters. Every later request for it returns "big/m0.py is shown above and has not changed." After 10 requests the run is BLOCKED.
- Recommendation: remove a file from `shown` when its text is cut.

**C-9 | medium | confirmed in the browser and through the service | "Continue" does not use the model you chose**
- (a) A model for a single role cannot be set back (`agent/service.py:1136`). With Planning set to a dead provider, setting it back to the default sends only `default`. The old planner stays and the run blocks again ("dead: down").
- (b) If the provider's model list is empty, the selection shows "default model" and Continue sends `model: null` (`frontend/static/js/agent.js:483-488`). The run switched from `big` to `small` although only Continue was pressed. The empty list was simulated by changing the server's answer. By reading, it occurs when the provider is unreachable after a restart and no models are configured.
- Recommendation: replace the roles instead of merging them, and always list the run's current model as an option.

**C-10 | medium | confirmed in the browser | Typed input is lost**
- New-run form: when the session expires, the task text is empty after signing in again. In the Code page, a look at another side tab also empties the form (`w2.cjs` I, J).
- "Edit file" dialog: selecting text and releasing the mouse outside closes it and discards the edit (`frontend/static/js/ui.js:50-51`). Escape does the same by reading (`:58`).
- Answers to the model's questions are not sent with "Ask for a different plan" (`frontend/static/js/agent.js:315`). The request contained only the note; the backend accepts `answers` there.
- Recommendation: keep a draft, ask before discarding changed text, and send the answers.

**C-11 | medium | confirmed by reproduction | The model cannot say "nothing to change here"**
- Where: `agent/prompts.py:35`, `:119`; `agent/proposal.py:144`
- Expected (`docs/rc5/TOOL_INTERFACE.md`): `report_done`, `read_spec`, `read_docs`, `read_test_result` and `request_command` exist.
- Observed: without native tools (the default) none of them appears in the prompts. If step 1 already did the work of step 2, the run ends BLOCKED `unusable_answers`: "the proposed files are identical to the current ones" (`test_step_without_change`). The digest text also refers to `read_test_result` (`agent/testing.py:356`).
- Recommendation: offer `report_done` and the missing read tools in the text prompt, or correct the documentation.

## Low

**C-12 | low | confirmed in the browser | "Stop the request now" stays disabled while tests run**
- `frontend/static/js/agent.js:260`. It was disabled in four checks over about 5 seconds in TESTING; the same request sent directly returned 200 and paused the run.
- Recommendation: also enable it in TESTING.

**C-13 | low | confirmed in the browser | With a slow server, tabs show the wrong content**
- `frontend/static/js/agent.js:532` onwards. With "Task" active, the text of "Changes" appeared. The Tests tab listed 2 runs where 1 exists.
- Recommendation: discard answers that belong to an earlier tab.

**C-14 | low | confirmed by reproduction | History shows the oldest 300 entries**
- `agent/service.py:314-320`; the UI calls it without `after` (`frontend/static/js/agent.js:574`). With more than 320 entries, the last one shown was "entry 295", so the newest are missing.
- Recommendation: return the newest entries, or page.

**C-15 | low | confirmed by reproduction (backend) | Editing a CRLF file in the browser converts all of it to LF**
- `agent/service.py:785-819`. The browser sent 0 CRLF, and the diff shows all 10 lines as changed while the label says +1 −1.
- Recommendation: restore the line endings of the proposed file.

**C-16 | low | confirmed by reproduction | A cleared test command comes back**
- `agent/engine.py:797`, `:817`, `:1118`. After approving the plan with an empty command, the next card offers the suggested one again.
- Recommendation: distinguish "empty" from "not set".

**C-17 | low | confirmed by reproduction | A test command you confirmed becomes "outdated"**
- `agent/memory.py:79-82`. The next run adds a hash to an entry without a source file; after the next refresh it is stale and no longer used.
- Recommendation: leave user entries unchanged.

**C-18 | low | confirmed by reproduction | Drafts from the thinking part can be applied**
- `agent/protocol.py:208`. If the opening tag is missing, a rejected draft before `</think>` is proposed together with the real answer.
- Recommendation: drop everything before a lone `</think>` when blocks follow it.

**C-19 | low | confirmed by reproduction | JSON repair changes code**
- `agent/protocol.py:205`, `:228`. A trailing comma elsewhere in the answer turns `f"{x:,}"` into `f"{x:}"`.
- Recommendation: skip string contents.

**C-20 | low | confirmed by reproduction | Special characters in files are altered**
- `workspace/patches.py:266`. `splitlines()` also splits at form feed, U+2028 and U+0085.
- Recommendation: split at `\n` only.

**C-21 | low | confirmed by reproduction | Imprecise edits**
- `workspace/patches.py:345`. An empty replacement leaves a blank line, which splits a Markdown table. `size = 10` also matches inside `max_size = 10` without a note. A match that ignores trailing spaces gives no note, although TOOL_INTERFACE.md promises one.

**C-22 | low | confirmed by reproduction | Placeholder check misses common forms and refuses valid comments**
- `agent/proposal.py:26`, `:166`. Missed: `# ... rest of the function`, `# The rest of the file is unchanged.`, `/* ... */`. Refused in new files: `# Existing tests`, `// other imports`, `# Other methods`; repeating the answer does not help. A new `tsconfig.json` with comments is refused as invalid JSON.

**C-23 | low | confirmed by reproduction | Other test output is misread**
- `agent/testing.py`. A parameter containing " - " adds a phantom failure. `1 passed, 1 rerun` is not understood. For pytest 9 `SUBFAILED`, the test is listed as passed.

**C-24 | low | confirmed by reproduction | The suggested test command can be useless**
- `agent/testing.py:361`. For `tests/unit/test_mod.py` without `__init__.py` it suggests `unittest discover -v -s tests`, which ran 0 tests (exit code 5). It gives nothing for Django, or for `package.json` in a subdirectory. It suggests `npm test` for npm's "no test specified" default script.

**C-25 | low | confirmed by reproduction | Repository map: missing and wrong relations**
- `agent/repomap.py:118`, `:698-726`. Not resolved: `@/…` aliases and directories with `index.tsx`. `.mts` and `.vue` count as "other". `import types` or `import logging` is linked to an unrelated project file of that name. Source files in a directory called `spec/` count as tests. Class methods in TypeScript are listed as plain functions.

**C-26 | low | confirmed by reproduction | Specifications: many forms are not recognised, without a hint**
- `agent/spec.py`. German headings (Anforderungen, Akzeptanzkriterien), setext or bold headings, "Acceptance criteria:" lines, Gherkin and tables give nothing. Requirements under "Rate limits" are offered as restrictions.
- Recommendation: show "nothing recognised" in the preview.

**C-27 | low | confirmed by reproduction | Harmless deviations make a plan unusable**
- `agent/prompts.py` (`PLAN_SCHEMA`). Refused: an extra field, `depends_on: null`, `kind: "test"`, `files` as a string, a missing `files`. Each costs a further request, which is slow on a CPU model.
- Recommendation: normalise these cases.

## Examined without finding a defect
- Parsing of tool calls, Windows and absolute paths, cut-off answers, CRLF in model changes, ambiguous matches.
- pytest counts in the usual output modes, collection errors, unittest output.
- Python relative imports and src layouts.
- Narrow window (390 px; the page itself does not overflow) and dark theme, on a few pages only.
- `scripts/coding_eval.py`: the held-out checksum matches. No reference solution is refused by the single-request mode, changes an existing test or exceeds the answer limit. I checked the held-out tasks by program only; it printed task ids and token counts, and I did not read their contents.

## Not examined
- Not read: `agent/budget.py` (only its first part), `agent/review.py`, `agent/workcopy.py`, `scripts/bench_agent.py`, `scripts/eval_repomap.py`, `docs/rc5/WORK_LOG.md`, the `app.css` diff, and the changes in `grounding/` and `retrieval/`.
- Not tested: keyboard use beyond reading, real models, the container runner, notebook providers, light theme in detail, and an actual `coding_eval.py` run.

**State of the clone:** four new untracked test files; no existing file changed, nothing committed or pushed. The server I started has ended, and its temporary data is deleted.
