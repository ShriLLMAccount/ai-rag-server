# Engineering review of RC5

Three reviewing contexts read the complete difference between RC4 (`fc3209a`) and RC5 (`cccbcec`), each with its own clone and its own part of the work, and tried to
break it. They had no part in writing the code. They are AI agents, as the author is: this is a second look, **not an independent external audit**.

The full reports, with evidence and recommendations: [A](review/REPORT_A.md) security, privacy, approvals; [B](review/REPORT_B.md) state machine and data integrity;
[C](review/REPORT_C.md) everything between the model's answer and the user. Every finding was checked against the code before it was corrected.

| Finding | Severity | What was wrong | State |
| --- | --- | --- | --- |
| A-1 | high | Small hostile or degenerate text freezes the whole server (super-linear regular expressions) | open |
| A-2 | medium | "Verified by a test run of exactly this content" is shown and applied for content that was never tested | open |
| A-3 | medium | Tightening a project or withdrawing a provider does not stop a retry | open |
| A-4 | medium | Reviews keep sending code to remote reviewers after the project became local_only | open |
| A-5 | medium | Notebook jobs use an outdated classification and stay downloadable | open |
| A-6 | medium | Private key material reaches models through partial reads and search | open |
| A-7 | low | `find_symbol` returns unredacted default values | open |
| A-8 | low | A "must not be changed" pattern can silently protect nothing | open |
| A-9 | low | An added line can be displayed as unchanged in the approval view | open |
| A-10 | low | Hidden working copies can be reviewed through the older workflow route | open |
| A-11 | low | Secrets typed into a task, or printed by tests, are stored and sent unredacted | open |
| A-12 | low | After a restart at the wrong moment, an edited approval can neither be approved nor rejected | open |
| A-13 | low | Smaller gaps in checking proposals | open |
| B-1 | high | The server no longer starts after cancelling a run that was restored without workspaces | open |
| B-2 | high | "Verified: this exact content was tested" although tests fail, when the last step changes nothing | open |
| B-3 | high | Old test evidence is shown for new content after "Take my changes over" | open |
| B-4 | medium | The missing-copy guard is switched off by `ensure()`, and a file is then deleted from the project | open |
| B-5 | medium | TESTING has a dead end: "no approved command is stored for this step", forever | open |
| B-6 | medium | A user's save between the drift check and the apply is overwritten without a word | open |
| B-7 | medium | Failing tests count as passed when one command starts the test runner more than once | open |
| B-8 | medium | "Tests passed" although no test exists or ran | open |
| B-9 | medium | A test that disappeared is not noticed with `pytest -q` or after a small change of the command | open |
| B-10 | medium | "Leave this step out" leaves the step's change in the result | open |
| B-11 | medium | Decisions that are stored in several parts can leave a run nobody can decide, or a false "the project was not changed" | open |
| B-12 | medium | Time and token limits can be passed | open |
| B-13 | medium | A review can run twice, and can go on after the run was cancelled | open |
| B-14 | medium | The executable bit is lost | open |
| B-15 | low | Take-over problems | open |
| B-16 | low | An imported notebook answer is thrown away | open |
| B-17 | low | A file that is not UTF-8 ends in `internal_error` each time | open |
| B-18 | low | False "no progress" after a crash | open |
| B-19 | low | A pause request survives into the next decision | open |
| B-20 | low | A test step stays "running" after "stop now" | open |
| B-21 | low | "accept" or "skip" on a paused run silently drops the change that waits for approval | open |
| B-22 | low | Lines that are not part of a change are altered | open |
| B-23 | low | A very large project can be copied partly | open |
| B-24 | low | The database write lock is held while all files are hashed | open |
| C-1 | high | An imported specification can be missing from every request without notice | open |
| C-2 | high | A result is "verified" although existing tests were switched off | open |
| C-3 | medium | "Apply" refused because of your own edits, but the offered way out is missing | open |
| C-4 | medium | SEARCH text containing a line of 5 to 9 `=` corrupts the file silently | open |
| C-5 | medium | Wrong or missing end marks put markers and prose into files | open |
| C-6 | medium | A snippet in a code block replaces the whole file | open |
| C-7 | medium | The wrong failure is shown for tests with the same name | open |
| C-8 | medium | "Ask again if you need it", then "is shown above and has not changed" | open |
| C-9 | medium | "Continue" does not use the model you chose | open |
| C-10 | medium | Typed input is lost | open |
| C-11 | medium | The model cannot say "nothing to change here" | open |
| C-12 | low | "Stop the request now" stays disabled while tests run | open |
| C-13 | low | With a slow server, tabs show the wrong content | open |
| C-14 | low | History shows the oldest 300 entries | open |
| C-15 | low | Editing a CRLF file in the browser converts all of it to LF | open |
| C-16 | low | A cleared test command comes back | open |
| C-17 | low | A test command you confirmed becomes "outdated" | open |
| C-18 | low | Drafts from the thinking part can be applied | open |
| C-19 | low | JSON repair changes code | open |
| C-20 | low | Special characters in files are altered | open |
| C-21 | low | Imprecise edits | open |
| C-22 | low | Placeholder check misses common forms and refuses valid comments | open |
| C-23 | low | Other test output is misread | open |
| C-24 | low | The suggested test command can be useless | open |
| C-25 | low | Repository map: missing and wrong relations | open |
| C-26 | low | Specifications: many forms are not recognised, without a hint | open |
| C-27 | low | Harmless deviations make a plan unusable | open |
