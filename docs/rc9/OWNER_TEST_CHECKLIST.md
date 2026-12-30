# RC9: checklist for the owner

What only you can test: your computer, your accounts, your documents, your judgement. In an order in which each step builds on the one before. **Do this after the reviews that come next, not before.** Stop at the first step that fails.
Nothing here needs money. The times are estimates for a person at the laptop.

For the parts that RC9 did not change, the checklist of RC8 still holds and is not repeated here: Gemini, OpenRouter and a notebook by hand ([../rc8/OWNER_TEST_CHECKLIST.md](../rc8/OWNER_TEST_CHECKLIST.md), parts B, C and D).
The limits of the machine itself (heat, memory, disk) are in [../HARDWARE_VALIDATION_REQUIRED.md](../HARDWARE_VALIDATION_REQUIRED.md).

## Before anything else: the accounts (10 minutes)

AIRAG cannot guarantee that a provider charges nothing ([COST_CONTROLS.md](COST_CONTROLS.md)). These settings can, and only you can make them.

| | Do | Why |
|---|---|---|
| ☐ 0.1 | Google AI Studio: a project **without billing** | then no request can cost money |
| ☐ 0.2 | OpenRouter: no credit, no automatic top-up, no key of another company, and a limit of 0 on the key | the same |
| ☐ 0.3 | Groq, Cloudflare, Tavily: only if you want them; the plan without a credit card | the same |
| ☐ 0.4 | A key of its own for AIRAG at each provider | it can be withdrawn without touching anything else, and its use can be seen apart |

## A. Installation or upgrade (30 minutes, mostly waiting)

| | Do | Expected |
|---|---|---|
| ☐ A1 | New: `./airagctl preflight`, `init`, `build`, `create-admin`, `start` ([guide](../rc7/DEPLOYMENT_GUIDE.md)). With data of RC8: `./airagctl upgrade` | `status` says healthy. An upgrade makes a backup first, tries itself on a copy, and says which cloud providers now need a decision about costs |
| ☐ A2 | Open the page | *First steps* on a new installation; after an upgrade your conversations and projects as before |
| ☐ A3 | After an upgrade: Admin → Providers | every cloud entry without `free_only` says **Decide about costs**, and gets nothing until you have |
| ☐ A4 | `./airagctl backup`, then `verify`, `export-backup` to another disk | the way back exists before you rely on anything |

## B. Without a model (15 minutes)

| | Do | Expected |
|---|---|---|
| ☐ B1 | *First steps* → *Try everything without a model*, then the [demonstration](DEMONSTRATION_GUIDE.md) from beginning to end | as described there; every answer is marked as simulated |
| ☐ B2 | Evaluation → *Test the application* | 29 of 29 passed. A second run observes exactly the same |
| ☐ B3 | Admin → Costs and connections → switch to *offline*; ask a cloud provider something | refused before anything leaves. A model on this computer goes on |

## C. A model on this computer (30 minutes and downloads)

| | Do | Expected |
|---|---|---|
| ☐ C1 | [../rc8/LOCAL_INFERENCE.md](../rc8/LOCAL_INFERENCE.md); `python3 workers/common/airag_fit.py --help` says which models can fit | the estimate and what you measure: write down both |
| ☐ C2 | Evaluation → *New*: "Harbour of Lindholm (development)", your model, strict | the preview says how many requests; then a result with intervals. [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) has the numbers of two small models to compare |
| ☐ C3 | During C2, restart the computer. Start AIRAG again, open the evaluation, press *Go on* | "paused: the server was stopped", all answers so far are kept |
| ☐ C4 | Read five answers yourself and give your own grade | your grade stands beside the one of the rules. How often they differ tells how far the rules can be trusted |

## D. Your own work (the test that matters; a few days)

| | Do | Look at |
|---|---|---|
| ☐ D1 | A project with 20 to 50 of **your own** documents, real Word, Excel and PowerPoint files among them. They stay on this computer (`local_only`) | Documents page: is everything read? Are the passages of tables sensible? No file of a real Office program was ever tried |
| ☐ D2 | Ten questions whose answers you know; two whose answers are not in the documents | right source? Does it say when it does not know? |
| ☐ D3 | A specification of a page or more for a small program: Agent → *Specifications* | are the milestones sensible? Does "verified" always mean that you would agree? |
| ☐ D4 | Work on one of your own programs for an hour: edit, search and replace, compare, commit | is anything lost, or in the way? |
| ☐ D5 | Project memory: write three entries, ask in three conversations | does the answer use them, and does the page show that it did? |
| ☐ D6 | An independent review of a change by two real models | are the findings true? Nothing is known about their quality yet |

## E. Providers outside (15 minutes each; read their terms first)

| | Do | Expected |
|---|---|---|
| ☐ E1 | One provider: add, decide about costs, *Check connection*, *Test…*. Public data only | generation verified |
| ☐ E2 | Ask ten questions; compare Admin → *Costs and connections* with the page of the provider | the same number of requests, cost 0. **If not, stop and write it down**: this comparison was never made |
| ☐ E3 | OpenRouter with *only free*: ask for a paid model by name | refused before it leaves; nothing on the activity page |
| ☐ E4 | Use up a daily limit, or put in a wrong key | the reason and the time to wait; no other provider steps in by itself |
| ☐ E5 | Groq or Cloudflare: the same as E1. These two were written from the documentation without seeing the pages themselves | it works, or the message says what was different |
| ☐ E6 | Web research with Wikipedia: Admin → Providers → *Web search*, then in a public conversation *From the web* | you see what would be sent; the sources are marked *web* |

## F. Other devices (15 minutes)

| | Do | Expected |
|---|---|---|
| ☐ F1 | Your phone and tablet, through your VPN or SSH | everything can be read and used; nothing scrolls sideways |
| ☐ F2 | Firefox or Safari: one conversation, one file, one dialog | as in Chromium, which is the only one that was tested |
| ☐ F3 | If you can: a screen reader for one question and its answer | the answer is read once, when it is complete |

## G. Days of operation

| | Do | Look at |
|---|---|---|
| ☐ G1 | One week of normal use with a daily backup | size of the data, memory (`./airagctl status`), Admin → *Status* |
| ☐ G2 | One restore on another machine or into an empty directory | everything is there. Paused work waits until you say so |

## Report

```
Date, commit (git rev-parse HEAD):
Computer (processor, memory), browser:
Provider kind, model, context:
Steps done, and the result of each:
Requests as AIRAG counts them / as the provider counts them:
Own grade different from that of the rules: x of y
What was unexpected:
```

Leave out names, addresses, keys and your own documents. `./airagctl diagnostics` and the reports of an evaluation are already without them.
