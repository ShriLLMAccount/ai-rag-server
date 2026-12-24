# Does the change do what was asked for?

**In short.** The measurements are running; this page states the method first and gets its numbers when they are finished.

Real local inference on a processor, invented tasks, real test runs in the Docker sandbox. No external provider, no large model and no real project was measured.

## Method

**Tasks.** 66 invented Python projects with one task each ([format](../../tests/fixtures/coding_eval_rc6/README.md)): 18 for development, 14 for validation, 34 held out. New for RC6; they are longer than those of
RC5 and state several requirements each (315 in all), some of them easy to overlook. 16 tasks live in projects of about 50 files. They include configuration, dates, amounts, file formats, compatibility, refactoring,
documentation, writing tests, speed, tasks in which something is missing that only the person can say, and tasks in which nothing has to be done.

**Hidden tests.** Every requirement has its own tests, which neither the model nor the application sees. They run after the end, in the sandbox, on a copy of the result, together with the project's own
tests. A right program with a wrong added test counts as wrong, and such cases are also counted separately. For each task it is proved that they fail before the change, pass with a prepared solution, and that a plausible incomplete change fails exactly for the requirements that it misses
(`scripts/coding_tasks.py check`).

**Held-out tasks** were written by one separate context, reviewed by another, and frozen by a hash before any variant of RC6 was measured. The agent was improved with the development tasks only.
*Known exposure:* one line and one file name of one held-out task (h-18) appeared in a search while RC6 was developed. They show only that this task is about writing tests.

**What is measured** is the application itself, with its approvals and the Docker sandbox. A script takes the place of the person. It approves every plan, test, change, command and result, also with warnings; it
gives no hints, answers a question only if the model asks, and uses the two buttons that the page offers after a step failed for good. The application has no such function. RC5 (`fc962ef`) runs through
the same script with the same model, server, window (12,000 tokens), limit for an answer (3,000), requests (16) and corrections (2).

**The single request** is one question to the same model with the same general rules and format, the task, and as many files as fit (the others are listed by name); no tests, no correction.

**Models**, all on 4 processor cores with llama.cpp, all from another family, none trained or changed for this:

| Model | Size | Use here |
|---|---|---|
| gpt-oss 20B, `MXFP4` | 12.1 GB, about 7 tokens per second | the strong model. For every version that is compared, its server runs with "reasoning effort: low" and the provider has `"native_tools": true`: llama.cpp throws away what this model asks for if the tools are not declared to it |
| Granite 4.1 3B, `Q4_K_M` | 2.1 GB, about 6 to 8 tokens per second | the small model, the same file as in the measurements of RC5 |
| Qwen3-Coder 30B-A3B, `Q2_K` | 11.3 GB, 3 to 7 tokens per second | only development tasks. We compressed it ourselves from 32 GB so that it fits, and it loses too much by that |

The strong model was changed from Qwen3-Coder to gpt-oss after three development tasks and before any held-out task.

| Word | Meaning |
|---|---|
| solved | the hidden tests of all required points pass, and so do all tests of the project afterwards: its original ones and those that the run added. A point that the task calls optional is counted on its own |
| wrong | a change was applied, but some of these tests fail |
| gave up | the agent stopped, nothing was applied |
| unusable answer | (single request) no change that could be applied |
| says: the tests pass | the application shows "tests passed on exactly this content". RC5 and RC6 use the same sentence, so this can be compared |
| says: every requirement is verified | the highest level of RC6. RC5 has nothing like it |

**Statistics.** 95 % intervals (Wilson for proportions; drawing whole tasks for requirements and tokens). Versions are compared task by task with an exact test of the tasks on which they differ. Where several
comparisons are made, the p-values are not corrected for that.

**Weak points of this method.** The tasks are small and tidy, and were written by contexts of the same AI system as the agent. The script approves tests and changes that a careful person would refuse. One run for
each task: with a temperature of 0.1 to 0.4 the results still vary. Few tasks give wide intervals.
