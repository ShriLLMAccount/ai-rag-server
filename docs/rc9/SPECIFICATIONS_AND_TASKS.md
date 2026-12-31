# RC9: specifications with milestones, and the page of tasks

## Specifications

RC5 to RC7 made one run of the agent careful: every sentence of its task is a requirement, tests are written from the task before the change, a requirement counts as *verified* only by a test that failed without
the change and passes on exactly the approved version, by a check of the application, or by your confirmation. That is unchanged. What was missing was the level above: a document that is too long for one run.

**Agent → Specifications** (`agent/roadmap.py`, `routes_roadmaps.py`, `specs.js`):

1. **Import.** The text is kept word for word, with its SHA-256. It is divided by its own headings, without a model: "Milestone 1", "Phase 2", "Step 3" and similar in English and German; otherwise the sections of one
   level that ask for something; or the headings that you tick.
2. **Before anything is stored** each milestone shows how much it asks for, which points are not clear enough to be checked and why, which files it names, and which of them do not exist yet. "Small", "medium" and "large" are counted
   (requirements, length, files) and are no estimate of time.
3. **Prepare a run.** The form of a run is filled in: the milestone, below it the rest of the document. The restrictions of the rest hold in every run; its other sentences are shown to the model as an explanation and are not
   requirements of this run. Milestones before it that are not finished are named. Nothing starts by itself.
4. **Progress**, over any number of runs and days: the current milestone, what waits for you, the last checkpoint, requests, tokens and known cost of all runs, and for each milestone its runs, its test results and every requirement that is not shown.
5. **Handoff** as Markdown, for a person or for another agent.

| Word | Means |
|---|---|
| shown | the change is in the project, and every requirement was shown by a test of exactly that version or confirmed by you |
| applied | the change is in the project, but something is not shown; the page lists what |
| done, says you | your decision, never mixed with what tests have shown |
| left out | your decision |

If a later run changes a file of a finished milestone, the milestone says so: its tests ran on the earlier text. If you correct the text of a milestone after its run, it is not called shown any more.
The same holds for the files: if the change of the run was reverted, the milestone is "taken back" and open again; if its files were changed since by hand or by another patch, it is "changed since".
**What a model says about its own work changes none of this** (`test_what_a_model_claims_does_not_finish_a_milestone`).

## Tasks

**Tasks** in the navigation shows everything that waits, works, stopped or ended: answers, runs of the agent, reviews, indexes, commands, proposed changes, requests for a notebook, backups (for administrators); by project and by kind.
(`core/activity.py`, `routes_activity.py`, `tasks.js`.) Nothing is stored for it: each part of the application keeps its own state and rules, and an action on this page is the same address that the page of that part uses.

* **An approval is never offered in the list.** What is approved has to be seen first, so the entry leads to it.
* A command is never offered for "again": the files may have changed since it was approved. It is asked for again on the page Code, with a new approval.
* The page asks every 3 seconds while something works, every 20 seconds otherwise, and not at all while it is hidden.

### What happens to each kind when the server stops

| Kind | After a restart |
|---|---|
| Answer | *interrupted*; what had arrived is kept. Nothing is asked again by itself |
| Run of the agent | goes on from its last stored step. A command or a request that was running is not repeated without you |
| Review | goes on; an answer that arrived is not asked for again. A request to a cloud provider that was running stops the review until you decide |
| Index | *stopped*; finished files stay. "Go on" does the rest |
| Command | *interrupted*, never run again |
| Request for a notebook | still valid until it expires; a result is taken once |
| Backup | an unfinished one is removed at the next start and is never offered for a restore |

## Limits

* Dividing works with headings. A document without any can only be given to one run as a whole.
* The points of the general part (for example "every function has a docstring") are not checked in every run, because they would be open in each of them. Make them a milestone of their own, or add them to one.
* "Shown" is about the tests of the last applied run. It does not say that the milestones work together; the tests of the whole project do, as far as they go.

## Evidence

`tests/integration/test_rc9_milestones.py` (scripted model; the tests of the example really run), `test_rc9_activity.py`, `tests/e2e/tasks_walk.cjs` (Chromium).
