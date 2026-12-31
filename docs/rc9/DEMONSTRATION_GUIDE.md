# Demonstration

A way to show the application in about ten minutes, for example in an interview. It needs **no model, no network, no account and no money**, and it uses one invented project, *Ferry desk*: a small program of a ferry company, its documents and its tests.

## What is real, and what is played

| Real | Played (simulated) |
|---|---|
| the search, the sources, the check of every statement | the sentences of the answers: prepared for the questions of the sample |
| the plan, the approvals, the copy, the sandbox, the tests, the record of the agent | the test and the corrected line that the "model" sends back |
| the independent reviews, the comparison of findings, the decisions of a person | the findings: a few fixed text rules |
| the evaluation of the application itself | |

Every simulated answer says so in the interface. **Say it as well.** The demonstration shows how the application treats models, not how good a model is. For that, connect a real one and run the same steps
([EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) has numbers of two small ones).

## Preparation

1. Install as in the [README](../../README.md) and sign in. A new installation opens **First steps** by itself; later it is in the menu with your name.
2. Press **Try everything without a model**. This creates the sample project, reads its documents and switches the simulated provider to its prepared answers.
3. The tests of the sample run in the sandbox, so Docker and the sandbox image must be there (`./airagctl preflight` says whether they are). Without them, everything up to the test run can still be shown.
4. For a clean start, delete the project *Ferry desk (sample)* and create it again.

## The ten minutes

| Minute | Show | What to say |
|---|---|---|
| 0–1 | *First steps* | A self-hosted application for two kinds of work: questions about your documents, and work on programs. It runs on an old laptop without a graphics card; the models are elsewhere or small |
| 1–3 | *Ask: How much does a ticket for an adult cost?* Then click the number behind the answer | The answer names its passage. Every statement is compared with the passages, by rules, not by another model |
| 3–4 | *Ask: What is the name of the captain of the Marlin?* Then **Details** | The simulated model answers "Oddny Falk". The name **is** in the documents, but as the duty manager. The answer is withheld, and the details show what was withheld and why. This is what the application is for |
| 4–5 | In the same project: *How many hours before departure can a passenger cancel free of charge?* | The README says 24, the configuration 48. Documents that contradict each other are normal; the answer shows both with their sources |
| 5–8 | *Prepare the task*, then **Start** | See below |
| 8–9 | *Prepare the review* | Three reviewers who do not see each other's findings. That they agree proves nothing, and the page says so. One finding is real: a booking for a negative number of passengers is accepted |
| 9–10 | *Evaluation* → *Test the application* | 29 fixed situations with scripted answers, for example "the tests pass but the code is wrong". Run it twice: the same result, with the same fingerprint |

## The coding task in detail

The defect: `docs/fares.md` says that groups of ten **or more** get a discount. `ferrydesk/fares.py` compares with `>`, so a group of exactly ten pays the full price. The existing tests do not notice it.

1. **The plan.** First a test from the task, then the change. Nothing has happened yet; you can change the plan.
2. **"Do these tests say what you want?"** The test was written from the task, before the change. Compare the number in it with the document: 10 × 12.50 = 125, less 15 percent = 106.25. Accept it and let it run: it fails, as it should. That is the
   evidence that the test sees the defect.
3. **The change**: one character. Accept it and let the tests run in the sandbox: no network, no rights, limited memory and time.
4. **The result.** One requirement, shown by a test that failed before and passes now. Then **Apply to the project**, and under *Code → Patches* it can be taken back.

What to point out: the model only ever *proposed* text. A person approved the test, the change and the command. A model's claim to be finished is recorded as a claim.

## Questions that are likely to come

* *What happens if the model writes nonsense?* The check withholds what it cannot confirm. It compares words and facts and does not understand them, so a wrong answer can pass; the interface says that too.
* *Why not trust three models that agree?* They are trained on similar data and share mistakes. Agreement is shown as a number, never as proof.
* *How do you know that it works?* Several thousand automatic tests on two processor architectures, real browser walks (this demonstration is one of them: `tests/e2e/start_walk.cjs`), and an evaluation that runs the application itself against fixed situations.
* *What does it cost?* Nothing by itself. A provider that can cost money is not asked before an administrator has allowed that for it. Budgets and prices can be set, and AIRAG says when they are missing; what a provider really charges only the provider knows ([COST_CONTROLS.md](COST_CONTROLS.md)).
* *What does not work yet?* [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md). Naming the limits yourself is the strongest part of the demonstration.
