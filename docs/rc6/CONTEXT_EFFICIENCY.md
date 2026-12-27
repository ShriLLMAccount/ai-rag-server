# What the agent asks a model to read

**In short.** For the same tasks RC6 asks for a quarter fewer input tokens on average than RC5 (38 % fewer for the task in the middle) if the model makes no mistake. How that changes the results with real models: [CODING_EVALUATION.md](CODING_EVALUATION.md).

## Two kinds of numbers

* **Estimated tokens.** The application counts characters and estimates tokens (four characters are one token). Compared with what the server of Qwen3-Coder counted in 17
  requests, the estimate was between 11 % too low and 9 % too high, 1 % in the middle. Used for comparing versions, and for deciding what fits.
* **Reported tokens.** What the model server counted. Shown in the run and used in the evaluation with real models. The two are never added up; a sum that contains estimates is marked "about".

## A perfect model

`scripts/context_cost.py` runs the 18 development tasks completely, with all approvals. A script answers instead of a model: a plan with one step, the finished solution, and its tests where tests are asked for.
So every version sends exactly the requests that a model without mistakes would get. **Estimated tokens. This says nothing about how good an answer is.**

| | Input tokens, mean | Median | Mean against RC5 | Requests | Largest request |
|---|---|---|---|---|---|
| RC5 | 5,707 | 5,008 | | 2.9 | 6,105 |
| **RC6, automatic** | **4,290** | **3,104** | **−25 %** | 2.4 | 4,543 |
| RC6, quick | 2,228 | 1,524 | −61 % | 1.2 | 4,543 |
| RC6, standard | 3,840 | 3,104 | −33 % | 2.2 | 4,543 |
| RC6, thorough | 7,827 | 7,558 | +37 % | 4.4 | 5,882 |

15 of the 18 tasks need fewer tokens than with RC5, the task in the middle 38 % fewer. **The goal of 30 % is therefore met for most tasks, but not for the mean:** two tasks with more than twelve requirements get the strategy
thorough and need 1.5 and 1.7 times as many tokens as with RC5. That is intended; they are the tasks in which most can be overlooked.

* *Automatic* is what a new run uses. It chose standard for 14 tasks, thorough for 2, quick for 2.
* A quick run needs the fewest tokens, but nobody writes tests for the requirements then. The result says "not verified". Fewer tokens alone are therefore no reason to choose it for a task that matters. With a real model it solved about as many tasks as the others ([CODING_EVALUATION.md](CODING_EVALUATION.md#strategies-does-more-effort-help)).
* Thorough costs more than RC5. It plans, writes tests, asks once more for requirements without a test, and has a last look at what no test shows.

Where the tokens go, mean for a task:

| Part | RC5 | RC6, automatic |
|---|---|---|
| files | 3,214 | 2,460 |
| rules and answer formats | 1,325 | 1,028 |
| the task | 490 | 397 |
| description of the project | 410 | 61 |
| the step, specification, earlier answers, test output | 230 | 306 |

## What was changed

| Change | Effect |
|---|---|
| No plan request for a task that can be done in one step. The points of the task are listed without a model anyway | one request less |
| Rules, answer formats and tools: only those that the step can use. Reading tools are offered only if something of the project is not shown | small: 431 instead of 450 tokens for each request, although RC6 has more rules |
| A project is described by its folders with counts, files are named where the task points to them, instead of a list of all files | stays about the same size from 50 to 2,000 files |
| A program of up to about 2,500 tokens is shown completely; larger files as an outline plus the parts that the task names | costs tokens in small projects. A real model did not see the mistake when it got only an outline |
| For a failing test that the task is about: only the definitions that it runs through, instead of whole files with similar words | the mistake can be several calls away. In d-17 the request got shorter (3,767 instead of 4,515 tokens) and now contains the cause |
| Files that a model has asked for take the place of files that were only added because there was room | a conversation cannot grow beyond the window; in RC5 it could |
| An unchanged file as an answer: the same request once more from the beginning, then the tests run, so that the model learns something new | two such answers at most, instead of three; then the model sees which test fails |
| An answer that repeats itself is stopped and its complete part is used | seen after 17 repetitions of six lines |

What is **never** left out: the task in its own words, the requirements of the step, the files to change (completely, or the step is refused as too large), and your decisions. If these do not fit into the window, the request is not sent and the run says why.

## Larger projects

`scripts/repo_scale.py`: generated projects, twelve questions of each kind, window of 12,000 tokens.

| Files | Request, median (RC5 → RC6) | The right file can be found from the request (RC5 → RC6) |
|---|---|---|
| 10 | 1,395 → 1,337 | all → all |
| 50 | 1,777 → 1,408 | all → all |
| 100 | 1,885 → 1,451 | 6 of 10 → all |
| 500 | 1,902 → 1,486 | 0 of 12 → all |

The last column is for tasks that use other words than the program. RC5 listed files until its share was full, so the right folder was often missing. Finding the file is still up to the model then; the ranking
itself does not find such files (0 of 12), because it compares words. If the task uses words from the program or names a function, the right file is complete in the request in all cases up to 500 files. Among 2,000 files it is among the first
ten for 8 of 12 described tasks and for 7 of 12 callers of a function.

## Limits

* The estimate is the same for all models, and was compared with one tokenizer only.
* A model that makes mistakes needs more: every refused answer and every failed test is another request. See the evaluation.
* The tasks are small. In projects with long files the files to change dominate, and those are always sent completely.
* Nothing is cached between requests. Local servers reuse the beginning of a request by themselves; whether a paid provider does it, and what that costs, is not considered.

Raw data: [results/context_cost.json](results/context_cost.json), [results/repo_scale.json](results/repo_scale.json).
