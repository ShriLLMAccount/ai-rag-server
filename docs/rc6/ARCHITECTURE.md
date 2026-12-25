# RC6 architecture: from the words of a task to evidence

RC6 adds to the agent of RC5 ([../rc5/ARCHITECTURE.md](../rc5/ARCHITECTURE.md)). The state machine, the two hidden copies, the approvals, the
sandbox and the final patch are the same. New is what happens around them: the application knows the single points of a task, has tests written
from them before the change, and says for each point what shows that it is met.

```
 task, specification ─▶ requirements R1, R2 … (no model) ─▶ strategy ─▶ plan ─▶ [you approve, correct, add, waive]
                                                                                        │
      a model writes tests from the task and the ORIGINAL code ─▶ [you approve them next to the words they check]
                                                                                        │
             they run WITHOUT the change ─▶ a test that passes already shows nothing
                                                                                        │
      a model writes the change; it is not told about these tests ─▶ [you approve the diff]
                                                                                        │
             they run WITH the change ─▶ evidence for R1, R2 … that belongs to exactly these files
                                                                                        │
      failure ─▶ diagnosis (no model) ─▶ correct the change │ look at the test again │ take a worse correction back │ stop
                                                                                        │
                        completion report from the evidence ─▶ [you accept] ─▶ normal patch on your project
```

## New modules (`backend/airag/agent/`)

| Module | Job | Asks a model |
|---|---|---|
| `requirements.py` | every sentence and list entry of the task becomes a stored row with its own words, type, priority and doubt | no |
| `strategy.py` | quick, standard or thorough, from what can be counted | no |
| `examples.py` | turns literal examples ("`f(200, 10)` returns 180") into tests | no |
| `acceptance.py` | reads test files, finds tests that show nothing, values that the author worked out alone | no |
| `author.py` | has the tests written before the change; has a failing one worked out again | yes, in requests of its own |
| `arbiter.py` | makes a question of a failing test that hides what the test expects and what the program returned, and compares the answer with both | the question goes through `author.py`; the comparison needs none |
| `evidence.py` | what each run says about each requirement; its state; the completion level | no |
| `diagnosis.py` | kind of failure and what helps | no |
| `frontend/static/js/requirements.js` | table of requirements, tests to approve, completion | |

Tables (migration `0007`): `agent_requirements`, `agent_tests` (which test is for which requirement, who wrote it, its result without the change),
`agent_evidence` (result, method, fingerprint of the files). Columns: the requirements of a step, the strategy of a run, how often a memory entry was used.

## Decisions

**1. Code finds the requirements, not a model.** Every sentence of the task becomes a row, so none can disappear without a trace. The price is a clumsy
list at times: an explanation can be listed as a requirement. That is visible and corrected with one click; a point that a model forgot is not visible.
The task as given stays the authority, and its original words stand next to each row. Details: [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md).

**2. The state of a requirement is computed, never stored.** `evidence.table` derives it each time from tests, results and the fingerprint of the present
files. A changed file or a changed wording therefore makes evidence old by itself; no code has to remember to reset something.

**3. Tests are written before the change, by a request that sees neither plan nor change.** The author of the change learns about a test only when it
fails. Tests written afterwards tend to repeat what the program does. Details: [ACCEPTANCE_VERIFICATION.md](ACCEPTANCE_VERIFICATION.md).

**4. A test counts only if it failed without the change.** Exceptions are named in the report: a test for behaviour that has to stay as it is, and a test
that you named yourself.

**5. A failing approved test is not simply trusted and not simply changed.** Once per test, a separate request compares it with the task. If it contradicts the task,
a corrected test is shown to you as a normal change; otherwise the program has to be corrected.

**6. A strategy changes effort, never rules.** It decides about a plan, about who writes tests and about a last look. Limits, privacy and approvals are those
of the run. A quick run ends with more points that nobody verified, and says so.

**7. Requests contain what the step needs.** The instructions contain only the answer formats and rules that apply, read tools are offered only if something is not
shown, a project is described by its folders instead of a list of files. Details and numbers: [CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md).

**8. No confidence numbers.** A completion level (`verified`, `look`, `partial`, `unverified`, `failed`, `empty`) is decided by the weakest required point.

## What did not change

Approvals are bound to digests (now including the requirements), nothing is applied or executed without one. Privacy classes, no implicit fallback, no paid
provider by itself, sandbox off by default, hidden copies, one normal patch at the end. Runs that RC5 started can be finished; they have no
list of requirements, and nothing is claimed about one.
