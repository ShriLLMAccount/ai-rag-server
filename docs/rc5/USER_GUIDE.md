# Working with the coding agent

For people who use the application. How it works inside: [ARCHITECTURE.md](ARCHITECTURE.md).

## Before the first run

1. **A project with files** (*Code* page). If it has tests, the agent can check itself. Without tests its work can only be shown as *not verified*.
2. **A model.** Any configured provider that is approved for the project's classification. Size matters much more than settings; see
   [CODING_EVALUATION.md](CODING_EVALUATION.md) for what small local models managed.
3. **Optional but recommended: the sandbox** ([DEPLOYMENT.md](../DEPLOYMENT.md)). Without it no test can run. It is off by default.

## A task from start to end

**Start.** *Agent → New run*, or the *Agent* tab next to the editor on the *Code* page. Describe the result you want, not the way there. Useful additions:

* **Import a specification**: a Markdown file, for example one that you prepared with another AI. The application reads headings, requirements, acceptance
  criteria and named files without a model and shows what it found; you decide which of them become criteria. The text is stored word for word. If it is too long for the model's
  context window, the plan names what the model did not see.
* **Acceptance criteria**: one per line. They are part of every request. You tick them off at the end; nobody else does.
* **Files and restrictions**: what may be changed and what must not. This is enforced, not just asked for.
* **Test command**: suggested if the project shows it.
* **Small task**: skips planning by a model: one step for the change and one for tests.
* **Add a step that writes tests**: on by default. If the plan of the model has no tests for what is new, the application adds a step. Without them all tests can pass although the change is
  wrong, because no test looks at it. You can remove the step from the plan.

**1. Plan.** Read the steps. You can change them, answer questions, or ask for another plan. Ticking *run the tests before the change* is worth it: failures
that were there already are then not blamed on the agent, and tests that disappear are noticed.

**2. Change.** You see the difference and warnings. You can accept it, accept only some files, edit it, or reject it with a reason. With *run the tests* the shown
command runs right after your click, once, in an isolated copy.

**3. Tests.** If they fail, the agent gets the failures and proposes a correction, which you see again as a change. After the set number of
attempts, or if the same failure comes twice, it stops and asks you.

**4. Result.** You see everything together: complete difference, test evidence, optional review by other models. *Apply to the project* writes one patch into your project. It can be
undone under *Code → Patches*. *Keep as a patch proposal* leaves the project as it is. Committing is up to you.

You can close the browser at any time. The badge on *Agent* counts the runs that wait for you.

## If a run stops

The page says why and offers what helps. The most frequent cases:

| Message | Try |
|---|---|
| corrections used up, same failure again | a hint in one sentence ("the rounding happens in `money.py`"), then continue. Small models profit a lot from this |
| answers could not be used | another model, or a smaller step. Models under about 3 billion parameters often fail here |
| the answer was cut off | a higher limit *size of one answer*, above all for models that think before they answer |
| context too small | fewer files in the step, a larger context window |
| the model says that nothing has to be changed | agree, or say what is missing |
| budget | look at what was used, then raise the limit |
| your files changed meanwhile | *Take my changes over into this run*; nothing of yours is overwritten |

You can change the model of a stopped run and continue with the same plan and the same files.

## Different models for different roles

*Other models for single roles*: planning, implementation, tests, documentation, correction, review. A larger remote model for the plan and a local one for the rest is a
reasonable combination, **if the project may be sent there**. Each request is checked against the project's classification; a provider that is not
approved is not offered, and is refused if the classification becomes stricter later.

## Notebooks (Kaggle, Colab)

With a provider of the kind `batch_export` ([rc3/BATCH_WORKFLOW.md](../rc3/BATCH_WORKFLOW.md)) every request becomes a file. The run waits; you download the job,
run it in a notebook that you start yourself, and import the result. That costs one round trip for each request, so use *Small task* or few steps.

## A local model on the same computer

llama.cpp's server keeps old prompts in memory, up to 8 GB by default. On a computer with 16 GB start it with a small limit and one slot, for example
`llama-server -m model.gguf -c 16384 -np 1 --cache-ram 256`. The context of the server (`-c`) should not be smaller than the `context_length` of the model in the provider's configuration.
*Diagnose* names settings of a model that have no effect, for example a misspelled one.

## Native tool calls

For OpenAI-compatible servers with reliable tool calls, add to the provider's configuration:

```json
{"native_tools": true}
```

Without it the agent uses a text format that works with every model.

## What the agent never does

Change your files before your last click, run a command that you did not see, use a provider you did not choose, commit, push, or merge.

## For administrators

`AIRAG_AGENT__ENABLED=false` switches agents off. Other defaults (`AIRAG_AGENT__MAX_REQUESTS=…` and so on) are listed in
[APPROVAL_MODEL.md](APPROVAL_MODEL.md). Each unfinished run needs disk space for two copies of the project without `.git`; they are deleted when it ends.
Projects of more than 20,000 files or 300 MB are refused (`MAX_PROJECT_FILES`, `MAX_PROJECT_MB`).
