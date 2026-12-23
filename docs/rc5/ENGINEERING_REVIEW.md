# Engineering review of RC5

Three reviewing contexts read the complete difference between RC4 (`fc3209a`) and RC5 (`cccbcec`), each with its own clone and its own part of the work, and tried to
break it. They had no part in writing the code. They are AI agents, as the author is: this is a second look, **not an independent external audit**.

The full reports, with evidence and recommendations: [A](review/REPORT_A.md) security, privacy, approvals; [B](review/REPORT_B.md) state machine and data integrity;
[C](review/REPORT_C.md) everything between the model's answer and the user. Every finding was checked against the code before it was corrected.

## State

All 64 findings (6 high, 25 medium, 33 low as the reviewers rated them) were confirmed and are corrected, two of them with a rest that is named in the table.

The regression tests began as the reviewers' own experiments. To see that they test something, they were also run against the version that was reviewed: there,
57 of 59 integration tests and 67 of 74 unit tests fail; some of them only because a function that came with the correction does not exist yet. With the corrections all pass.
(Local run, Python 3.13.) The two integration tests that pass on both versions are `test_a1` in R, where the same finding is covered by H, and `test_c10` in R: the fault
was in the page, which W covers.

Tests: **S** `tests/integration/test_rc5_review_state.py`, **R** `tests/integration/test_rc5_review_requests.py`, **U** `tests/unit/test_rc5_review_units.py`, **H** `tests/unit/test_rc5_hostile_text.py`, **W** `tests/e2e/agent_edges_walk.cjs` (in a real browser).

| Finding | Severity | What was wrong | Now | Test |
| --- | --- | --- | --- | --- |
| A-1 | high | Small hostile or degenerate text freezes the whole server (super-linear regular expressions) | all patterns over untrusted text rewritten to linear time or given limits; long answers and test outputs are read in another thread | H, R `test_a1` |
| A-2 | medium | "Verified by a test run of exactly this content" is shown and applied for content that was never tested | evidence belongs to a fingerprint of the whole working copy and is dropped when the content changes | S `test_b2`, `test_b3` |
| A-3 | medium | Tightening a project or withdrawing a provider does not stop a retry | class and provider are checked again before every request, including repeats | R `test_a3` |
| A-4 | medium | Reviews keep sending code to remote reviewers after the project became local_only | the same check before every request of a review | R `test_a4` |
| A-5 | medium | Notebook jobs use an outdated classification and stay downloadable | the present class of the project decides; a job file that is no longer allowed cannot be downloaded. An import of a result stays possible: it sends nothing | R `test_a5` |
| A-6 | medium | Private key material reaches models through partial reads and search | secrets are hidden in the whole file before a part is taken | R `test_a6` |
| A-7 | low | `find_symbol` returns unredacted default values | signatures, defaults and docstrings are cleaned | U `test_a7`, R `test_a6` |
| A-8 | low | A "must not be changed" pattern can silently protect nothing | directories, `./` and other letter case are understood; a pattern that can match nothing in a project is refused | U `test_a8`, R `test_a8` |
| A-9 | low | An added line can be displayed as unchanged in the approval view | only a line feed ends a line; characters that hide or turn text are marked in the diff | U `test_a9`, W |
| A-10 | low | Hidden working copies can be reviewed through the older workflow route | the route accepts projects of users only | R `test_a10` |
| A-11 | low | Secrets typed into a task, or printed by tests, are stored and sent unredacted | cleaned in requests, events, evidence and reports; the plan says that something was hidden | R `test_a11`, W |
| A-12 | low | After a restart at the wrong moment, an edited approval can neither be approved nor rejected | the digest is computed again from what is asked | R `test_a12` |
| A-13 | low | Smaller gaps in checking proposals | .git at any depth and in any case is out of reach; warnings for new kinds of files; confirmed changes | U `test_a13` |
| B-1 | high | The server no longer starts after cancelling a run that was restored without workspaces | missing copies are handled in every decision and at the start | S `test_b1` |
| B-2 | high | "Verified: this exact content was tested" although tests fail, when the last step changes nothing | the last known result counts, also for a step without a change | S `test_b2` |
| B-3 | high | Old test evidence is shown for new content after "Take my changes over" | evidence is dropped and the tests are asked for again | S `test_b3`, W |
| B-4 | medium | The missing-copy guard is switched off by `ensure()`, and a file is then deleted from the project | reading never creates a directory; a copy without its base files counts as missing | S `test_b4` |
| B-5 | medium | TESTING has a dead end: "no approved command is stored for this step", forever | the approved command stays stored until the change of state that uses its result | S `test_b5` |
| B-6 | medium | A user's save between the drift check and the apply is overwritten without a word | every file is compared again in the moment of writing | S `test_b6` |
| B-7 | medium | Failing tests count as passed when one command starts the test runner more than once | all sessions in an output are added up | S `test_b7`, U `test_b7` |
| B-8 | medium | "Tests passed" although no test exists or ran | no test seen means not verified | S `test_b8`, U `test_the_numbers_of_other_test_programs` |
| B-9 | medium | A test that disappeared is not noticed with `pytest -q` or after a small change of the command | missing names make a result uncertain, and changes that can hide tests need a confirmation | S `test_b9`, U `test_b9` |
| B-10 | medium | "Leave this step out" leaves the step's change in the result | the step's change is taken back | S `test_b10` |
| B-11 | medium | Decisions that are stored in several parts can leave a run nobody can decide, or a false "the project was not changed" | one transaction for each decision; what was written to the project is recorded first | S `test_b11` |
| B-12 | medium | Time and token limits can be passed | checked before every request, also inside a step; interrupted requests count | S `test_b12` |
| B-13 | medium | A review can run twice, and can go on after the run was cancelled | one review at a time, bound to the run's state | R `test_a4`; a request that had begun at the moment of a cancel is still finished, see [limitations](KNOWN_LIMITATIONS.md) |
| B-14 | medium | The executable bit is lost | the mode of a file is kept | S `test_b14`, U `test_a13` |
| B-15 | low | Take-over problems | line ends, large files and interruptions | S `test_b15` |
| B-16 | low | An imported notebook answer is thrown away | the answer is bound to the request it was made for and survives other changes | `integration/test_agent_notebook.py` |
| B-17 | low | A file that is not UTF-8 ends in `internal_error` each time | refused with the reason | S `test_b17` |
| B-18 | low | False "no progress" after a crash | an attempt is counted together with its result | S `test_b18` |
| B-19 | low | A pause request survives into the next decision | a pause ends with the state it was asked in | S `test_b19` |
| B-20 | low | A test step stays "running" after "stop now" | closed as cancelled | S `test_b20` |
| B-21 | low | "accept" or "skip" on a paused run silently drops the change that waits for approval | only offered and accepted for a stopped step | S `test_b21` |
| B-22 | low | Lines that are not part of a change are altered | the end of a file and its line ends stay as they were | U `test_b22` |
| B-23 | low | A very large project can be copied partly | refused instead | S `test_b23` |
| B-24 | low | The database write lock is held while all files are hashed | files are hashed before the transaction | by reading; `scripts/bench_agent.py` measures the waiting time |
| C-1 | high | An imported specification can be missing from every request without notice | the specification is a required part; what does not fit is named to the model, in the history and to the person who approves the plan; the model can read the rest | R `test_c1`, U `test_c1` |
| C-2 | high | A result is "verified" although existing tests were switched off | module marks, `__test__`, ignored files, options and other languages are noticed | S `test_c2`, U `test_c2` |
| C-3 | medium | "Apply" refused because of your own edits, but the offered way out is missing | the page is drawn again after a refusal | W |
| C-4 | medium | SEARCH text containing a line of 5 to 9 `=` corrupts the file silently | the separator is the line that leaves a match | U `test_c4` |
| C-5 | medium | Wrong or missing end marks put markers and prose into files | variants are recognised; what stays unclear is refused | U `test_c5` |
| C-6 | medium | A snippet in a code block replaces the whole file | refused if much of the file would disappear | U `test_c6` |
| C-7 | medium | The wrong failure is shown for tests with the same name | bound by file and name | U `test_c7` |
| C-8 | medium | "Ask again if you need it", then "is shown above and has not changed" | what counts as shown is computed from what is still in the request | R `test_c8` |
| C-9 | medium | "Continue" does not use the model you chose | only differences are sent; a role can be given back | S `test_c9`, W |
| C-10 | medium | Typed input is lost | the form is kept, answers are sent with a refusal, an edited text is not thrown away by accident | W, R `test_c10` |
| C-11 | medium | The model cannot say "nothing to change here" | `report_done` | R `test_c11` |
| C-12 | low | "Stop the request now" stays disabled while tests run | enabled | W |
| C-13 | low | With a slow server, tabs show the wrong content | each tab draws into its own place | W |
| C-14 | low | History shows the oldest 300 entries | newest first, older ones on request | R `test_c14` |
| C-15 | low | Editing a CRLF file in the browser converts all of it to LF | line ends of the file are restored | S `test_c15`, U `test_c15` |
| C-16 | low | A cleared test command comes back | an empty command is a decision | S `test_c16` |
| C-17 | low | A test command you confirmed becomes "outdated" | entries of the user stay as they are | R `test_c17` |
| C-18 | low | Drafts from the thinking part can be applied | everything before a lone end of the thinking is dropped | U `test_c18` |
| C-19 | low | JSON repair changes code | strings are skipped | U `test_c19` |
| C-20 | low | Special characters in files are altered | only a line feed ends a line | U `test_a9_c20` |
| C-21 | low | Imprecise edits | whole words and lines, and a note about what was tolerated | U `test_c21` |
| C-22 | low | Placeholder check misses common forms and refuses valid comments | new rules for remarks in place of code | U `test_c22` |
| C-23 | low | Other test output is misread | more forms, more kinds of runners | U `test_c23`, `test_the_numbers_of_other_test_programs` |
| C-24 | low | The suggested test command can be useless | only commands that can find a test | U `test_c24` |
| C-25 | low | Repository map: missing and wrong relations | more file types, aliases, entry points, no links to modules of the standard library. Methods of TypeScript classes are still listed as functions | U `test_c25`, `scripts/eval_repomap.py` |
| C-26 | low | Specifications: many forms are not recognised, without a hint | underlined, bold and plain headings, German words; the preview says if nothing was recognised | U `test_c26` |
| C-27 | low | Harmless deviations make a plan unusable | corrected if the meaning is clear | U `test_c27`, R `test_c27` |

## Found while the corrections were tested

- The page reshaped an approved test command into a longer form that names every test. This broke the promise that the approved command is what runs; the browser test in CI
  found it. The longer form is now only offered next to the command (S `test_a_command_stays_exactly_as_a_person_wrote_it`).
- The test for A-1 found one more slow case that no reviewer had named: a thousand names assigned in one line of a Python file took 8 seconds in the repository map. Now 0.05 seconds.
- `test_a10` first passed for the wrong reason, an invalid request. It now also sends the same request for the project itself, which has to succeed.
