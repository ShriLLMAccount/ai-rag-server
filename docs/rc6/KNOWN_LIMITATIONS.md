# Known limitations of RC6

Limits from earlier versions still apply: [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md), [../rc5/KNOWN_LIMITATIONS.md](../rc5/KNOWN_LIMITATIONS.md). RC6 narrows number 2 of RC5
("tests passed" means that *these* tests passed); it does not remove it.

## Requirements

1. **Simple rules read the task, no model.** They work sentence by sentence and are written for English. Other languages are split into sentences, but their requirements are all
   of the type "behaviour", and vague words are not noticed.
2. **An explanation can be listed as a requirement, and now and then the other way round.** In doubt a sentence counts. What was read as an explanation is listed under the table
   and in the report; one click moves it.
3. **What the task does not say is not in the table.** RC6 checks what was asked for, not whether that was a good idea. What you answer to a question of the model is used, but does not become a point by itself; add it if it matters.
4. A specification with more than 300 points is summed up by section, and a run takes at most 1,000 points.

## Tests and evidence

5. **"Verified" is as good as the tests that you approve.** A test with a wrong expected value proves the wrong thing. Values that are not in the task are marked for that reason.
   A test that checks too little proves too little: with a real model, 3 of 19 single points that were called verified in development runs were wrong ([CODING_EVALUATION.md](CODING_EVALUATION.md)). RC6 does not notice that.
   **A failing test from the task is wrong itself more often than the program** (44 of 55 and 47 of 69 in the two comparisons with a strong local model). RC6 has its expectation worked out once more, blind. On the
   new tasks of the second comparison that confirmed 19 of 21 right tests, but also 17 of 40 wrong ones. A wrong test that is confirmed costs a correction, and then you are asked. Look at the values yourself.
   A test that uses the program in a wrong way (for example hands it a wrong kind of object) is hard to recognise like this: the answer to "should this work?" is yes. In a trial that cost two useless corrections, which were taken back.
6. **The same model often writes tests and change.** The requests are separate, but a misunderstanding that the model has in both is not noticed. The page says whether the models are the
   same, related, or different.
7. **A test that names everything can still check little.** The application looks for assertions, for tests that pass without the change, and for names and values that no test
   contains. It does not judge whether an assertion is strong enough.
8. **Tests before the change exist for Python only.** Other languages get evidence from the project's own tests, with the limits of RC5.
9. **Documentation, wording, appearance and "easier to read" are never verified** by the application. They end as "please look at it".
10. "Nothing else may change" without a name is shown only by the tests that exist. If nobody can tell whether a test looks at it, it ends as "please look at it".
11. Speed is shown only by a test with a limit; a busy sandbox can make such a test fail.

## Working

12. **The model still decides how good the code is.** With the best local model that was measured, 8 of 17 unseen tasks were solved, and 6 of 13 results with passing tests were wrong: [CODING_EVALUATION.md](CODING_EVALUATION.md).
13. **More decisions for you.** Approving the tests is a step that RC5 did not have. The strategy *quick* leaves it out, and then more points stay open.
    A question about several failing tests can only be answered for all of them together, not one by one.
14. The strategy is chosen by what can be counted (points, files, length), not by how hard a task is. **That more effort gives better programs is not shown:** on 17 tasks *quick* solved 7, the automatic choice 8, *thorough* 7, with 1, 3 and 4 times the tokens.
15. Diagnosis of a failure follows patterns of pytest and Python. An unknown failure is treated as a wrong value.
16. Files are found by names, imports and words of the task. In projects of 2,000 files the right file was not always first ([CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md)).
    If the task is about a failing Python test, its calls are followed as well, but only as far as the code can be read: a function that is chosen while the program runs is not found.
17. Memory keeps decisions and shown points as sentences. Whether that improves later runs was not measured with real models.

## Evidence for all of this

18. The benchmark tasks are small and invented, and came from the same AI system as the agent. Real projects are larger and less tidy.
19. No external provider, notebook service, GPU or the target laptop was used. All times come from a cloud container with four virtual processors.
20. The reviewers of [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md) are separate contexts of the same system, not an external audit.
