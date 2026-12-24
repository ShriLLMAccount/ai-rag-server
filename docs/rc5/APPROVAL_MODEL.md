# Approvals and limits

## Four decisions

| Decision | You see | The approval covers |
|---|---|---|
| **Plan** | steps, files, assumptions, questions, test command | these steps (also edited by you), and, if ticked, one run of the test command *before* any change |
| **Change** | the difference to the working copy, warnings, which model wrote it | exactly this difference; you can leave out files or edit them; and, if ticked, one run of the shown command on the result |
| **Command** | the command, why, who suggested it | one execution of this command on this content |
| **Result** | the complete difference to your project, test evidence, review | one ordinary patch on your project |

An approval stores a digest of what was shown. If the content is different by the time you click, the answer is 409 and nothing happens. An approval
is used once. **There is no setting that approves automatically, for one run or in general.** Rejecting needs a reason, which the model gets.

Your project changes only with the last decision. It is a normal patch: with a backup and *Revert*. If you changed one of the files in the
meantime, nothing is written; the run first takes over your version, and lines changed on both sides are left to you. Nothing is
committed, pushed or merged.

## Commands

* Execution is off unless the operator configured the sandbox. Without it a run can still be finished; its result says **not verified**.
* A command proposed by a model is stored with that origin and is not started without a decision.
* An approved command runs exactly as it is written on the page. If a longer form would show more (pytest with `-v` names every test), the page offers it next to the command.
* Tests run in a copy that is made for each execution, without network, with limits for time, memory, processes and disk.

## "Tests passed"

The application decides this from the execution, not from what a model says. All of this must hold:

* the command ended by itself with exit code 0, and its output is complete
* at least one test was seen to pass. A command whose output shows no test can end well, but the result stays *not verified*
* no test failed in any of the test runs that one command started
* no test that passed before is missing, skipped or failing now, unless you accepted its removal
* if test files or test settings were changed: the output names the tests, so that a test that was switched off is noticed
* the run used exactly the content that is offered as the result. Any later change of the working copy, also by you, drops the evidence, and the tests are asked for again

For a step in the middle of a plan, failures that existed before the change are noted and do not stop the run. The final run after the last step must be
completely clean. If you keep a change although tests fail, the run and its report say so.

## Limits

Defaults are in `airag.config.AgentSettings` (`AIRAG_AGENT__…`), and can be changed for each run, also while it is stopped.

| Limit | Default | |
|---|---|---|
| `max_requests` | 40 | counted before they are sent, also failed ones |
| `max_input_tokens`, `max_output_tokens` | 600,000 / 120,000 | the provider's numbers, otherwise an estimate; shown separately |
| `max_minutes` | 240 | working time, not waiting for you; checked before every request |
| `request_timeout_s` | 1200 | a small model on a CPU needs minutes |
| `max_repairs` | 3 | per step |
| `max_files`, `max_changed_lines` | 20 / 1500 | whole run |
| `max_tool_calls` | 60 | |
| `context_tokens`, `answer_tokens` | the provider's / 4096 | |
| `test_timeout_s`, `test_memory_mb` | 300 / 1024 | per execution |

A limit stops the run in a state from which it can continue; finished work is kept.

## Privacy

The classification of the project is checked again **for every request**. If a project becomes stricter while a run exists, the next request to a provider that is
not approved for it is refused. No other provider is tried. The same holds for every request of a review, for repeats after an error, and for the download of a job file for a notebook.

What looks like a password or key is replaced by `[REDACTED-SECRET]` in every request, in events and in reports, also if it stands in the task or the
specification. The plan then says so. Recognition follows patterns and can miss something.
