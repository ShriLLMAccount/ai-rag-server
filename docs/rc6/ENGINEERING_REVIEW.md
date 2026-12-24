# RC6 engineering review

Five separate contexts read the difference between RC5 (`fc962ef`) and RC6 and tried to break it. They saw the code and the task of the
version, not the reasoning of the author. They are contexts of the same AI system that wrote the code, **not an external audit**. Each
finding below was reproduced with a script by the reviewer (scripted models, no sandbox unless stated), unless the row says "read".

* A: requirements and evidence. B: state, recovery, integrity. C: tests and benchmark. D: context, resources, routing. E: page and documents.
* Severity: critical, high, medium, low. Confidence is high for all rows unless stated.
* Status: **fixed** (with the name of the test that failed before), **partly**, **open** (then also in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md)).

Paths are relative to `backend/airag/agent/`.

## A: requirements and evidence

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| A-1 | critical | `evidence` | A test is proof only if it noticed that something was missing | A test file that cannot be loaded before the change (one import of a new name) made **all** its tests proof, also of behaviour that was already there or still wrong | open |
| A-2 | critical | `engine._guard_approved`, `acceptance` | Nobody changes an approved test without asking | Constants, helpers and imports of the same file could be changed without a warning; the test kept its proof | open |
| A-3 | critical | `requirements.classify` | "Add `mean` without new dependencies" is a requirement for behaviour | It became a restriction and was verified because no package was imported, although `mean` did not exist | open |
| A-4 | critical | `evidence.record` | A compatibility point needs a test that looks at it | Any test of the project that still passed verified every such point | open |
| A-5 | critical | `requirements.extract` | Different points stay different | The comparison for duplicates ignored signs, operators, the sentence above a list and the section: `f(5)` and `f(-5)` became one | open |
| A-6 | critical | `requirements.classify` | A sentence with a condition and a result is a requirement | "If a value is negative, `mean` raises `ValueError`" became an explanation and left the count; so did a criterion written by the person | open |
| A-7 | high | `evidence`, `acceptance.problems` | A test that checks nothing is no evidence | Tests without an assertion, `assert (x == 3, "text")`, `async def` in a normal `TestCase`, and tests whose decisive parameter is marked `xfail` counted | open |
| A-8 | high | `evidence._state` | "Fix `mean` for lists with `None`" needs its own test | Verified because tests of another point use `mean` | open |
| A-9 | high | `evidence._check` | "Write a test" needs a test that ran and checks something | A skipped test and one that consists of `pass` were enough | open |
| A-10 | high | `evidence.register` | A test for the old wording proves nothing about the new one | As soon as the file was registered again, the unchanged test counted for the new wording | open |
| A-11 | high | `evidence._check` | "Do not change `total` and tests/x.py": both hold | The first thing found decided, for two names at random; "except", "outside of" and "do not use module x" were read wrongly | open |
| A-12 | high | `examples` | The wrong present value of a report is no expected value | "returns `190`, but it should return `180`" gave a test for 190 | open |
| A-13 | high | `requirements` | Headings and bold lines can be requirements; headings of the request structure it | They were lost; "Out of scope" in the request gave required points; "Carry out the imported specification." became a point | open |
| A-14 | medium | `requirements.pieces` | One point, one row | Nested lists, several sentences in one entry, "•", "a)", rows of a table and texts in other scripts became one row, cut after 4,000 characters | open |
| A-15 | medium | `requirements.sentences` | Reading a text takes linear time | 20,400 characters of initials took 8.9 s while the database was locked | fixed (`test_rc6_hostile_text`) |
| A-16 | medium | `requirements.classify`, `service` | One word does not decide | "bonus" made a point optional, "document" made it documentation, the file name `test_acceptance_*` made a test "written from the task" | open |

## B: state, recovery, integrity

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| B-1 | high | `engine._guard_approved` | as A-2 | A helper of an approved test was emptied without a warning, the point stayed verified | open |
| B-2 | high | `service`, `evidence.register` | New wording makes waiting tests stale | A point was changed while its tests waited for approval; the approval was still accepted and the old test counted for the new text. Also after taking back a correction | open |
| B-3 | high | `acceptance.take_over` | A test that forgot an import can be corrected | Only bodies of tests were compared, so the right file with the import was dropped and no program could pass | open |
| B-4 | medium | `testing.with_new_tests` | Names of tests that no longer exist leave the comparison | They stayed, and the run could never pass ("1 test that passed before did not run") | open |
| B-5 | medium | `engine.content`, `close` | Evidence only for the files at the end | A cancelled run said "every requirement is verified" for files that were changed after the last test | open |
| B-6 | medium | `service` | "Go on without the tests from the task" removes them | An earlier approved version stayed, ran and failed | open |
| B-7 | medium | `author` | A waived point does not matter for its neighbours | The corrected test file was refused because it named the waived point, and the page said "kept" | open |
| B-8 | medium | `requirements`, `service.create` | Reading a text does not block other writes | Two quadratic places, inside the write transaction | open |
| B-9 | medium | `engine._take_back` | An interruption leaves files and database in agreement | Files were taken back, the database was not; the step could not be left out afterwards | open |
| B-10 | medium | `evidence`, `service` | A test is compared once; the limit of corrections holds | Each corrected version could be compared again; rejecting it started a correction beyond the limit | open |
| B-11 | medium | `evidence` | The sentence "failed without the change" is true | It was also shown for tests that could not be loaded and for tests that the person named | open |
| B-12 | medium | API | A decision belongs to what the person saw | "Fulfilled" from an old tab confirmed a newer version of the files; the final approval did not cover points added since | open |
| B-13 | low | several | – | A test named at the end was not looked up in the last result; `before` was kept after taking over newer project files; no maximum for added points | open |

## C: tests and benchmark

Found before any number of the new benchmark was published. No held-out or validation file was opened by the reviewer.

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| C-1 | high | `scripts/coding_eval.py` | The same statement counts the same for both versions | "Tests passed" counted as a claim for RC5, for RC6 only "every requirement is verified"; **favoured RC6** | open |
| C-2 | high | `judge`, `outcome` | An optional point does not decide over "solved" | A result without the optional point of d-15 was "wrong" | open |
| C-3 | high | `single` | The single request differs in having one request, not in worse instructions | It lacked two general rules, was not told that files were missing, and always had to write whole files; **handicapped the single request** | open |
| C-4 | high | `outcome` | "Nothing to do" is solved only by saying so | An unusable answer, and a needless change of the program, counted as solved | open |
| C-5 | high | `table`, `run` | A crash counts as "no result" | The task disappeared from all columns without a word | open |
| C-6 | medium | `says_complete` | A claim needs a finished run | Stopped runs that were never applied counted as false claims; **handicapped RC6** | open |
| C-7 | medium | `restart` | The task with an interruption interrupts a request | The request had always finished before | open |
| C-8 | medium | `run`, `table` | One file, one version, one setting | Continuing with other settings mixed them; overlapping calls counted a task twice | open |
| C-9 | medium (confidence medium to high) | `evidence.completion` | A failed run of the tests is never "verified", and a test says so | The rule was right, but no test noticed when it was taken out | open |
| C-10 | medium | `points`, tests | The numbers about single points are complete | Statements without a counterpart were left out silently; one row with the whole text counted as "everything recognised" | open |
| C-11 | medium | tests | Limits do not depend on the strategy, and a test notices it | The test compared the limits before the strategy was set | open |
| C-12 | medium | statistics | The interval has the stated coverage | Points of one task were treated as independent: 74 % instead of 95 % in a simulation | open |
| C-13 | low | options | A misspelt option is an error | It was dropped without a word | open |
| C-14 | low | task d-16 | The hidden check notices each missing point | One wrong program was not in its list | open |

## D: context, resources, routing

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| D-1 | high | `acceptance.is_acceptance` | Only the tests of this run are hidden from the author of the change | Decided by the file name, so tests of an earlier run were hidden, and their numbers were read as points of the new task | open |
| D-2 | high | `diagnosis` | A module that the task asks for and that has another name is corrected | "The sandbox has no package slugs", the run stopped. Also for "not found" in a message of the program | open |
| D-3 | high | `author.compare` | "The test is right" only after a clear answer | An empty answer, a refused request and "the test is wrong" in words all counted as a confirmation | open |
| D-4 | high | `briefing.targets` | Files are chosen by the specification too | Without a plan only the words "Carry out the imported specification" were used, so the named file was not shown | open |
| D-5 | high | `engine._fit` | No request is larger than the window (also in RC5) | Six read requests in one answer gave 12,476 tokens for a window of 8,192 | open |
| D-6 | high | `briefing`, `proposal` | The author of the change does not see the tests from the task before one fails | Visible through a folder in the plan, through `read_test_result`, in a refusal text and for tests of later steps | open |
| D-7 | high | `context.data_block` | Content cannot end its block (also in RC5) | `DATA>>>>` became `DATA>>>` | open |
| D-8 | medium | `briefing`, `diagnosis` | Test output stands inside the marks | The first line of a failure stood outside, twice | open |
| D-9 | medium | `briefing` | "Not part of this task" reaches the model | Only "waived" did | open |
| D-10 | medium | `briefing.hidden_points` | A long specification works as in RC5 | 200 points did not fit into a window of 8,192 and the run stopped | open |
| D-11 | medium | `context.build` | The model knows what was left out | Files and even the test result were missing without a remark | open |
| D-12 | medium | `engine.ask` | Native tools are those of the text, and they are counted (partly RC5) | All 13 were offered, 1,368 tokens uncounted | open |
| D-13 | medium | `engine` | The planner tries a shorter request (also in RC5) | The second attempt was dead code | open |
| D-14 | low | `prompts` | Instructions agree | `report_blocker` and `report_wrong_test` for the same case; a tool named that is not offered | open |
| D-15 | low | `diagnosis`, `strategy` | Hints are true | A missing import in the program was described as a wrong name in the test; a pasted log made a task "long"; a named path counted several times | open |

## E: page and documents

| ID | Severity | Component | Expected | Observed | Status |
|---|---|---|---|---|---|
| E-1 | high | `agent.js` | The decision card shows the present level after a point is corrected | After one edit of the plan the card was never drawn again: header "needs your eyes", card green "every requirement is verified"; a needed confirmation never appeared | open |
| E-2 | high | `evidence.table` | A test for the old wording no longer counts | A point stayed verified through its own outdated test ("the tests of R1 use it") | open |
| E-3 | high | `agent.js` | "+ Add a step" adds a step | An error in the browser; an invisible step without a title blocked the approval | open |
| E-4 | high | `agent.js`, `/state` | After "no longer current" the new list is shown before it can be approved | The new digest was taken over while the old list stayed on the screen; the second click approved it | open |
| E-5 | high | `agent.js` | Typed text survives a correction of a point | Remarks, command, and an edited test file were lost without a message | open |
| E-6 | medium | `evidence.completion`, page | Green only if nothing listed has failed | A failed optional point left everything green; waived points were not mentioned | open |
| E-7 | medium | page, `service` | "It is fulfilled" works or is not offered | Offered for failed points, without any effect | open |
| E-8 | medium | `agent.js` | The list of tests shows the version of the person | It kept the text of the model | open |
| E-9 | medium | `strategy`, page | The card says what happens in this run | "Tests are written from the task" also where none are | open |
| E-10 | medium | page, `service` | What the page asks for can be done | A point added at the end had no next action; a named test could not be run | open |
| E-11 | medium | page | A field that does not count cannot be edited | Edits of the step "Tests from the task" were dropped without a message | open |
| E-12 | medium | `requirements.js` | Refused text can be corrected | The dialog closed before the server answered; the text was lost | open |
| E-13 | medium (confidence medium) | page | Success colour only for what was shown | "Completed" in green without any test; "verified" for points that only a person confirmed | open |
| E-14 | low to medium | page | Usable on a phone and with a keyboard | Long file names made the page 206 px too wide at 360 px; the focus was lost after each action; grey badges 4.36:1 | open |
| E-15 | low | documents, page | Statements are true | The kind of a failure was not shown; several sentences did not match | open |
