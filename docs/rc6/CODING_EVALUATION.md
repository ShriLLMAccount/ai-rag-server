# Does the change do what was asked for?

**In short.** On 17 unseen tasks with a real local model (gpt-oss 20B) the final version of RC6 solved **8**, RC5 **2** and a single request **4**. That is a clear direction, but with so few tasks not a proof (p = 0.07). RC6 read a quarter fewer
tokens than RC5. **About half of its results with passing tests were still wrong**, so every change has to be read. An earlier version of RC6 had solved 3 of 17 other tasks against 5 of RC5; the reason was found and corrected between the two rounds.
**More effort did not help measurably:** on the same tasks *quick* solved 7 with a third of the tokens, *thorough* 7 with 41 % more ([strategies](#strategies-does-more-effort-help)).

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

Both compared models are public files from Docker Hub, checked against the checksum of the registry (`scripts/fetch_oci_model.py`): `ai/gpt-oss:20B-MXFP4`, SHA-256 `be37a636aca0fc1aae0d32325f82f6b4d21495f06823b5fbc1898ae0303e9935`, and
`ai/granite4.1:3b-q4_K_M`, SHA-256 `ac08a622126e1feec0e3ae6b08505c8ecdd90d9d4002f07ac8820fd6169eb979`.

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

## How the result is judged

*Written on 25 December, 09:20 UTC, with 34 of 51 runs finished and before any of them was opened.*

**Which tasks.** The 17 held-out tasks with an even number, with gpt-oss 20B: RC5, RC6 (strategy "automatic") and the single request. All of them are reported, whatever comes out. If an error of the program ends a run, it counts as not solved
and is listed. A run that is cut off from outside is started again from the beginning and is also listed.

**Three main numbers, RC6 against RC5:**

1. **Solved** tasks. With them: requirements fulfilled.
2. **Wrong claims:** results that are wrong although the application says "the tests pass". For RC6 also wrong results that it calls "verified", as a whole and for single points.
3. **Input tokens**, as counted by the model server. The goal was 30 % fewer without fewer solved tasks.

Everything else (output tokens, requests, time, corrections, unnecessary files) is only described.

**When it counts as better.** Only if the exact test gives p < 0.05, or the 95 % interval for the tokens excludes "no difference". Otherwise this page says "no difference shown", also if RC6 has the higher count.
17 tasks are few: the exact test can only reach p < 0.05 if the versions differ on at least six tasks, and with six all must point the same way. A real but moderate improvement will probably not be provable.

**What favours RC6 and will be said next to the numbers:**

* gpt-oss needs its tools declared. RC5 then declares all 12 in every request of a working step, by our estimate about 1,250 tokens. RC6 declares only those that make sense in the step, 3 to 8 of them, about 460 to 890 tokens.
  The token comparison is therefore also given without these declarations, as an estimate.
* RC6 reads answers in a slightly wrong form that RC5 refuses. That was improved with the answers of this same model on the development tasks.
* The script that replaces the person says yes to everything, also if RC6 asks to leave out a test that cannot work.

## First comparison: RC6 was not better

17 held-out tasks (even numbers), gpt-oss 20B, commit `6ab5415` against RC5. 51 runs, none ended with an error of the program. One run was cut off by a restart of the container and started again from the beginning (h-26, RC5).

| | RC5 | RC6 `6ab5415` | single request |
|---|---|---|---|
| **solved** | **5 of 17** (13 to 53 %) | **3 of 17** (6 to 41 %) | **3 of 17** (6 to 41 %) |
| wrong, or nothing that can be used | 11 and 1 | 14 and 0 | 11 and 3 |
| requirements met | 55 of 88 | 57 of 88 | 55 of 88 |
| says "the tests pass", but is wrong | 3 of 7 | 4 of 7 | says nothing |
| calls the whole "verified", but it is wrong | not available | 1 of 1 | not available |
| calls a single requirement "verified", but it is not met | not available | 9 of 36 that can be checked | not available |
| wrong only because of a test that the run added | 0 | 3 | 0 |
| input tokens, mean | 33,033 | 28,833 | 2,948 |
| output tokens, mean | 4,984 | 5,768 | 653 |
| requests, mean | 7.5 | 7.5 | 1.0 |
| minutes, mean | 26.8 | 32.1 | 3.9 |

* **Solved: no difference shown.** RC6 solved one task that RC5 did not, and three the other way round (p = 0.62).
* **Wrong claims: not fewer.** 3 of 7 against 4 of 7.
* **Input tokens: 87 % of RC5** (73 to 106 %), so neither the goal of 30 % fewer nor any saving is shown.
* The single request solved as many tasks as RC6 with a tenth of the tokens. It never says whether its change is right.

### Why

Every version that the program had during these runs was judged afterwards with the hidden tests (requirements met, in the order of the changes; bold: everything right).

| Task | RC5 | RC6 |
|---|---|---|
| h-02 | **4/4** | **4/4**, but a wrong test stayed in the project |
| h-04 | 5/6, 3/6 | **6/6**, but wrong tests stayed |
| h-08 | 4/6, 1/6 | **6/6**, then 4/6, 2/6, 4/6 |
| h-16 | 3/5 | 4/5, then **5/5** |
| h-20 | 1/6, then 5/6; own tests wrong | 3/6, then 1/6 |
| h-26 | 4/5, then **5/5** | **5/5**, but wrong tests stayed |
| h-28 | 3/7, 0/7, then 6/7; own tests wrong | 3/7, 1/7, 4/7, 0/7 |
| h-34 | up to **6/6** in five steps, then own tests wrong and 5/6 | 5/6, then 4/6 |

* **The first change of RC6 was completely right in 6 tasks, its final result only in 3.** What came after the first change did more harm than good.
* **The tests from the task were the reason.** 55 of them failed right after the change; with the prepared solution as the program, 44 of those fail as well, so they are wrong themselves. RC6 corrected the program until it fitted them, or kept them.
* RC5 writes its tests after the change and spoils results with them, too. What helped both versions were failing tests that the *project* already had.
* In h-10 the model said twice that the task lacks detail. RC6 asked again until it invented a value.

The changes that followed are described in [ACCEPTANCE_VERIFICATION.md](ACCEPTANCE_VERIFICATION.md#if-an-approved-test-fails). They were made with the knowledge of these 17 tasks, so these no longer count as unseen: the corrected version is
measured on the 17 others.

Before the version was frozen (`8ccd7bd`) it was tried on two of these known tasks, h-02 and h-26. Both were solved, with the levels "partly verified" and "not verified" ([raw data](results/coding/trial-gptoss-rc6.jsonl)). That shows that the correction works, not how good it is.

### Can a model tell who is wrong?

Recorded failures of tests from the task, each with the task, the old program and the test up to the failing line. The model works out the value without seeing expectation or result, and the application compares (37 of 70 questions). If the line ended with an error, or shows its value in a condition, nothing can be hidden: the question is whether it can work at all (33).

| | confirmed | not confirmed | cannot be asked |
|---|---|---|---|
| test is right (17) | 15 | 1 | 1 |
| test is wrong (58) | 17 | 37 | 4 |

Version `8ccd7bd`, gpt-oss 20B, each question once; every answer is in [results/coding/blind-question.json](results/coding/blind-question.json). The first version of the question recognised 27 of 51 wrong tests. The model does not answer the same way each time:
with the version before, 29 of 42 wrong tests of the held-out tasks were recognised, with this one 25 of 41. These are the tasks on which the method was developed.

**On new tasks it is worse.** The same question, asked about the 69 failing tests of the second comparison ([answers](results/coding/blind-question-new-tasks.json)):

| | confirmed | not confirmed | cannot be asked |
|---|---|---|---|
| test is right (22) | 19 | 2 | 1 |
| test is wrong (47) | 17 | 23 | 7 |

So 17 of 40 wrong tests were confirmed (43 %, on the known tasks 31 %). Most of them ended with an error, where nothing can be hidden from the model. The 7 that could not be asked are all from h-27; their text could not be put together again afterwards.

A question for a verdict ("test or program?") failed: the model calculated the right value and still blamed the program. The wrong tests include some that are right in the line that fails and wrong only later.

## Second comparison: the corrected version

The 17 other held-out tasks (odd numbers), gpt-oss 20B, frozen version `8ccd7bd` against RC5. 51 runs, saved unseen and opened together on 26 December, 14:56 UTC. None ended with an error of the program. One run (h-09, RC5) was stopped twice, unseen, and started again from
the beginning: once because test runs had paused the model, once because the order of the runs was changed.

**This is a second round after a correction, not a fresh start.** The rules above were not changed. The correction was made with the 17 even tasks; the odd ones come from the same authors and partly from the same example projects.

| | RC5 | RC6 `8ccd7bd` | single request |
|---|---|---|---|
| **solved** | **2 of 17** (3 to 34 %) | **8 of 17** (26 to 69 %) | **4 of 17** (10 to 47 %) |
| wrong, or gave up, or nothing that can be used | 13 and 2 | 8 and 1 | 5 and 8 |
| requirements met | 43 of 85 (30 to 70 %) | 58 of 85 (49 to 85 %) | 40 of 85 (26 to 69 %) |
| says "the tests pass", but is wrong | 4 of 5 | 6 of 13 | says nothing |
| calls the whole "verified", but it is wrong | not available | 0 of 0 | not available |
| calls a single requirement "verified", but it is not met | not available | 4 of 28 that can be checked | not available |
| wrong only because of a test that the run added | 2 | 0 | 0 |
| tests of the project broken | 1 | 1 | 1 |
| input tokens, mean | 33,992 | 25,559 | 2,942 |
| output tokens, mean | 5,391 | 4,577 | 924 |
| requests, mean | 8.5 | 7.6 | 1.0 |
| minutes, mean | 28.8 | 23.8 | 4.7 |

* **Solved: RC6 has clearly more, but by the rule above that is not proven.** RC6 solved seven tasks that RC5 did not, and one the other way round: p = 0.07, the limit was 0.05.
* **Wrong claims: not fewer.** 6 results of RC6 and 4 of RC5 were wrong although their tests passed. RC6 can say "the tests pass" more often (13 against 5 times), so the share is smaller (46 against 80 %), but **about every second result of RC6 with passing tests was still wrong.**
* **Input tokens: 75 % of RC5** (58 to 94 %). By the rule that is a real difference; the goal of 30 % fewer was missed. **A part of it comes from shorter tool descriptions,** which only matter for models like this one: the 12 tools of RC5 take 452 tokens in each
  request (counted by the model server; the estimate above was too high), those of RC6 149 to 315. Without them it is 79 to 81 % (61 to 103 %), and then no saving is proven.
* **Against the single request** RC6 solved five more and one fewer (p = 0.22) and needed almost nine times as many input tokens.

**What weakens this result:**

* RC5 did worse here (2 of 17) than in the first round (5 of 17), with the same program. Such swings are part of the difference. RC5 and the single request both have 7 of 34 over the two rounds.
* If only the hidden tests of the requirements count, and neither wrong added tests nor giving up, RC5 has 5 tasks, RC6 8 and the single request 5 (RC6 against RC5: five more, two fewer, p = 0.45). The difference is mostly that RC5 leaves wrong tests behind or gives up.
* In h-17 the code had to stay as it is. RC5 left it alone but ended with a question, and counts as "gave up".

### Task by task

| Task | Kind | RC5 | RC6 | RC6 says | single request |
|---|---|---|---|---|---|
| h-01 | logic correction | 2/3 | **solved** | partly verified | unusable |
| h-03 | configuration | 4/5, "tests pass" | **solved** | partly verified | **solved** |
| h-05 | something is missing in the task | 0/5, "tests pass" | **solved**, asked for it | not verified | unusable |
| h-07 | database | **solved** | **solved** | partly verified | unusable |
| h-09 | files, errors | 1/5 | 3/5, "tests pass" | partly verified | 4/5 |
| h-11 | unicode | 0/3 | **solved** | partly verified | **solved** |
| h-13 | compatibility | **solved** | 5/6, "tests pass" | partly verified | **solved** |
| h-15 | refactoring | 3/4, "tests pass" | 3/4, "tests pass" | partly verified | unusable |
| h-17 | nothing to do | gave up | **solved** | nothing changed | unusable |
| h-19 | several callers, large | 0/6 | 1/6 | failed | unusable |
| h-21 | old and new code, large | 5/5, but wrong tests stayed | 2/5, "tests pass" | partly verified | 4/5 |
| h-23 | cause in another module, large | 0/4 | **solved** | not verified | unusable |
| h-25 | changed signature, large | gave up | 4/6 | failed | unusable |
| h-27 | feature in several files | 5/7, "tests pass" | 6/7, "tests pass" | partly verified | 6/7 |
| h-29 | data migration | 4/7 | gave up | failed | 1/7 |
| h-31 | something is missing in the task | 0/6 | 0/6, "tests pass" | not verified | 0/6 |
| h-33 | report | 6/6, but wrong tests stayed | **solved** | partly verified | **solved** |

### What the correction changed

* **RC6 did not spoil a right result any more.** At some point 8 tasks were completely right (one of them without any change), and all 8 were right at the end. In the first round the first change was right in 6 tasks and the final result in 3. RC5 was
  completely right at some point in 6 of these 17 tasks and ended with 2: afterwards it added wrong tests, or changed the program to fit them.
* **The model's tests from the task are as bad as before:** 69 of them failed right after the change, 47 were wrong themselves (68 %). In the three tasks in which a wrong one stayed to the end, RC6 says "failed".
* In h-23 a correction broke a right change and was taken back.
* **What RC6 says is careful, but does not sort well.** It never called a whole result "verified". "Failed" was right three times out of three. "Partly verified" stood on five right and five wrong results, so it does not tell them apart.
  For single requirements it helps a little: of those called "verified" 24 of 28 were met.
* **All 79 requirements that stand in the task texts were recognised.** The other 6 of the 85 are known only from the person's answer to a question. In h-05 RC6 asked and used the answer, but did not list its numbers as points, so nothing says whether they are fulfilled.
* **What went wrong in the six wrong results with passing tests:** a condition without a test or with one that checks too little (h-09, h-13, h-15, h-27), places in the program that were not found (h-21), and a missing number that RC6 should have asked for (h-31).

## Strategies: does more effort help?

**The rules, written on 26 December, 15:02 UTC, before any of these results was opened.** The frozen version runs the 17 odd tasks again, once with *quick* and once with *thorough* for all of them. The automatic choice of the second comparison (14 times *standard*, 3 times *thorough*) is the third column. Nothing in RC6 was changed after
these tasks were opened. What is reported: solved tasks, requirements met, wrong claims, input tokens, minutes. A difference counts under the same rule as above (exact test, p < 0.05). For the three tasks for which "automatic" chose *thorough*, the two
runs are repetitions of the same thing; they show how much results vary by themselves.

**Result (27 December): with this model more effort costs more and does not solve measurably more.**

| | quick | automatic (second comparison) | thorough |
|---|---|---|---|
| solved, of 17 | 7 (22 to 64 %) | 8 (26 to 69 %) | 7 (22 to 64 %) |
| against automatic, task by task | 1 more, 2 fewer, p = 1.00 | – | 1 more, 2 fewer, p = 1.00 |
| requirements met, of 85 | 49 | 58 | 59 |
| says "the tests pass", but is wrong | 7 of 13 | 6 of 13 | 5 of 12 |
| input tokens, mean | 8,707 | 25,559 | 36,027 |
| against automatic | **34 %** (20 to 53 %) | – | **141 %** (111 to 179 %) |
| requests, mean | 2.4 | 7.6 | 11.5 |
| minutes, mean | 7.1 | 23.8 | 35.7 |
| single points called "verified"; of those that can be checked, not met | 2; 1 of 1 | 52; 4 of 28 | 40; 4 of 25 |
| level of the results with a change: failed, partly, not verified | 1, 1, 12 | 2, 10, 3 | 3, 9, 3 |

* **Only the differences in tokens and time are proven.** In solved tasks and requirements met, none is.
* **The tests from the task have not shown that they make programs better.** *Quick* leaves them out, apart from literal examples in the task, and solved about as many tasks, all of them without a correction. What the tests do give is evidence: without them RC6 can show almost nothing, and says "not verified" for 12 of its 14 results with a change.
* **The same thing twice gives different results.** Of the three tasks that ran twice with *thorough*, h-13 was wrong once (5 of 6) and solved once, h-27 met 6 and then 4 of 7 requirements, and h-29 was given up both times. Differences of one or two tasks mean nothing here.
* Five tasks were solved with every strategy (h-01, h-03, h-05, h-11, h-23), seven with none (h-09, h-15, h-19, h-25, h-27, h-29, h-31). There more effort did not help.
* *Thorough* changed a program that already did what was asked (h-17): blank lines, a comment and a new test. The other two changed nothing there, which was right.
* **Against the other programs** (looked at afterwards, so only a hint): *quick* solved 7 tasks, RC5 2 (7 more, 2 fewer, p = 0.18), with 26 % of its input tokens (15 to 40 %). Against the single request, which solved 4, it was 5 more and 2 fewer (p = 0.45), with three times the tokens.

**What follows.** The default stays *automatic*: a new default would rest on a result that is not proven, on tasks that are known now. But if the model is slow or costs money, *quick* first and a careful look at the change is a reasonable way to work with a model of this size.
A next version should test on new tasks whether *quick* is enough and when the tests from the task are worth their price.

*Small print:* the container restarted during the last run (h-33, thorough); it was repeated from the beginning. The results of two tasks with *thorough* (h-27 and h-31: "wrong") came into view shortly before the last run was finished; nothing depended on it.
Raw data: `results/coding/strategy-{quick,thorough}-gptoss.jsonl`, `strategy-gptoss-table.json`.

## Development tasks: what a real model does

**These are not results of the final version.** Each run was used to improve RC6, and the version changed in between. Nine of the 18 development tasks were tried with gpt-oss 20B; the table shows the newest try of each. "Commit" is the
version of RC6. The first five were run before the tools were declared to the model (see "Models").

| Task | Commit | Requirements fulfilled (hidden tests) | Result | RC6 said | Requests | Input tokens | Minutes |
|---|---|---|---|---|---|---|---|
| d-01 | `91656f2` | 2 of 2 | solved | verified | 2 | 2,829 | 5 |
| d-03 | `91656f2` | 5 of 5 | wrong: only a test that the run added fails | failed | 8 | 19,127 | 36 |
| d-05 | `91656f2` | 3 of 4 | wrong | partly verified | 4 | 5,914 | 9 |
| d-07 | `bfdc816` | 6 of 6 | solved | partly verified | 2 | 3,495 | 9 |
| d-09 | `e6fbc04` | 2 of 3 | wrong | partly verified | 3 | 3,694 | 6 |
| d-11 | `e6fbc04` | 3 of 4 | wrong | failed | 6 | 13,216 | 22 |
| d-13 | `24ab627` | 2 of 2 | solved | not verified | 2 | 2,408 | 3 |
| d-15 | `48e7730` | 2 of 5 | wrong | failed | 11 | 48,928 | 35 |
| d-17 | `45b1070` | 0 of 2 | wrong | failed | 14 | 63,403 | 49 |

Three of nine solved, 25 of 33 requirements fulfilled. None of the six wrong results was called "verified" as a whole; two of them were called "partly verified" although all visible tests passed.

**Single points can be wrongly "verified".** In these nine runs RC6 called 24 single points verified. 19 of them can be compared with a hidden test, and 3 were wrong (d-05, d-09, d-15): a test from the task existed, failed before and passed
afterwards, but checked too little. Reading the tests before approving them is the only protection against that.

RC5 was tried on two of these tasks: it solved d-01 (7 requests, 18,989 tokens; it says that tests fail) and d-13 (2 requests, 2,800 tokens).

**What these runs changed in RC6:** answers that a model writes in a slightly wrong form are read; the way from a failing test to its cause is followed; the same question is not answered twice; tests that call the program in a way that it
does not support are left out if a person agrees. Every change was made for a general reason, but the tasks above are known to it. Only the held-out tasks count.

**Qwen3-Coder 30B, compressed to 2 bits** (commit `5daa9db`): 0 of 3 solved, all three correctly reported as failed. It is no measure for the original model.

Raw data: [results/coding](results/coding) (`dev-*`; `dev-gptoss-rc6-earlier` holds the earlier tries).
