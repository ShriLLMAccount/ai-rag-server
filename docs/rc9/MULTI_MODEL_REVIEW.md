# Reviews by several models

Several reviewers look at the same code, patch or text without seeing each other. Then each one can judge the findings of the others. AIRAG joins what they say, checks what it can check
itself, and leaves the decision to you. **No finding is ever decided by a vote, and agreement between models is shown, but never called a proof.**

Code: `backend/airag/orchestration/` (`roles.py` instructions, `findings.py` reading, checking, joining, comparing, `runner.py` running). Pages: `frontend/static/js/reviews.js`, `review_edit.js`,
`review_run.js`. Reviews of an agent's change (`agent/review.py`) use the same code for joining and checking.

## What RC8 had, and what is new

RC8 had independent reviewers with roles, a second look, a summary, limits, checkpoints, cancelling, continuing, reports and records for a handoff. New in RC9:

| | |
|---|---|
| A finding has | title, severity, file, line, **quoted code, observed, expected, how to reproduce, a proposed regression test**, correction, **the model's own confidence** |
| Checked by AIRAG | whether the quoted text stands in the reviewed files. If it does, its real file and line replace what the model said |
| Second look | every finding has a number (`A1`); the other reviewers answer with *confirmed*, *disputed* or *unclear* and a reason. Reviewers have letters, not names, in what the others see |
| Joining | the same place or the same quotation, described in similar words, is one finding. Two defects of one line stay two. What another reviewer wrote differently is shown under its name, *In its own words* |
| Disagreement | different severities (two or more steps) and disputed findings are marked, and can be listed alone |
| Independence | it is said when reviewers share a model, a provider or a simulation; the judgement of a model about its own finding is not counted |
| Your decision | open, confirmed, rejected, corrected, with a note. Only you set it. It is in the report and in the handoff record |
| Again | the same reviewers for the present state of the files, compared with the earlier review |
| Cost limit | `max_cost_usd` was accepted and ignored in RC8. It holds now, see below |
| Form | reviewers, their parts, the second look and the limits are chosen in a form; before the start it is shown who gets what |
| Failures | go on without a reviewer, or give its part to another provider. A failed summary does not hold back the findings |

## The way of a review

1. **What:** files of a project, a patch, or pasted text. Files that look like credentials are left out, values that look like secrets are hidden (as before).
2. **Who:** each reviewer has a provider, a model, a role, and if you like a part of its own ("only the calculation of discounts").
3. **Check:** AIRAG shows the class of the data, every reviewer with the place where its model runs, the number of requests, the size, the limits. A provider that is not approved for the class of the
   data cannot be chosen, and the server refuses it again when the review starts and before every single request. Nothing has been sent so far.
4. **Independent pass:** all reviewers get the same material and the same form for the answer.
5. **Second look** (none, or one to three rounds). It is left out, without a request, if nobody reported anything.
6. **Summary** by one model, from the joined findings. It is marked as written by a model and adds no findings.
7. **You decide.** A finding can become the draft of a task for the coding agent. Nothing starts by itself.

Every finished answer is stored before the next request. After a restart the review goes on; a request to a cloud provider that was running then is not repeated by itself.

## What "quoted text is there" means

It is the only statement that AIRAG makes itself. The quotation is searched in the text that the reviewers got, blanks aside. *It is there* shows the place, not that the finding is right. *It does not exist* is a
strong sign that the finding is invented: such findings stay in the list, after the others of the same severity. For a patch, the new version of the changed lines is searched, with the line numbers of the new file, and
then the lines that it deletes, with the numbers of the old one; the finding says so. If a reviewer fills in the field for the quotation, only that is searched, not what it writes elsewhere.

A model that repeats a finding in the second look without a word on it has not confirmed it: it is listed as *repeated*. A reviewer without any text counts as failed, and a review in which nobody answered
pauses. If a provider names another model than the one that was asked for, the review shows that name, and two reviewers that were served by the same model count as one.

## Costs

* `max_cost_usd` is the limit of one review. Before each request the most that it can cost (price × size of the prompt and of the longest answer) is held back in the record of costs, in the same transaction
  that checks the limit. Two reviewers at the same time therefore cannot pass it together. When the real cost is known, the rest is free again.
* **Without a known price the limit cannot be kept, so nothing is sent.** Enter a price at the provider, or remove the limit.
* The rules of each provider (only free models, daily and monthly budget) hold in any case. See [COST_CONTROLS.md](COST_CONTROLS.md), also for what no program can guarantee.
* The page of a review shows what is known of its cost, how much of that is estimated, and how many requests have an unknown cost.

## Limits of this

* **Nothing here says how good the findings of a model are.** All tests use scripted answers. The quality of real reviewers is a question for the evaluation (step 8) and for the owner's own models.
* Joining works with words and places. Two descriptions of one defect that share neither place nor words stay two findings, and that is the intended side to err on.
* The proposed regression test is a text. It is not run. The coding agent can turn it into a test, which then needs your approval like every other one.
* An answer that has no readable form counts as answered, but its findings are not in the list. The page says so and shows the answer.
* The built-in workflow uses the simulated provider. It finds a few patterns with fixed text rules, so that the way of a review can be seen without a model. Every title and every page says that it is simulated.
* A model may write instructions into a finding that another reviewer then reads. The instructions for the second look say that all of this is data; that lowers the risk and does not remove it. A reviewer can
  do nothing but answer, so the worst result is a wrong judgement.

## Evidence

`tests/integration/test_rc9_reviews.py` (36 tests: scripted providers, simulated HTTP for the costs), `test_orchestration.py`, `test_agent_review.py`, `tests/e2e/reviews_walk.cjs` (Chromium, scripted providers).
