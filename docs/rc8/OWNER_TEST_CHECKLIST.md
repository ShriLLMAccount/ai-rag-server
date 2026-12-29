# Checklist for the owner

What only you can test, in an order in which each step builds on the one before. Stop at the first one that fails: the later ones would only
fail again. Nothing here needs money. Times are for a person at the laptop and are estimates.

Write down for every run: date, commit (`git rev-parse HEAD`), what you did, what you saw. `./airagctl try … --report` does most of that.
A template is at the end.

## A. Without any account (about an hour, mostly downloads)

| | Do | Expected |
|---|---|---|
| ☐ A1 | `./airagctl preflight`, `init`, `build`, `create-admin`, `start` ([guide](../rc7/DEPLOYMENT_GUIDE.md)) | `status` says healthy, the page opens |
| ☐ A2 | Code → *Create the sample project* | a dialog with nine questions; Search says "Found by keywords and similar words" |
| ☐ A3 | Start a model server with a small model ([LOCAL_INFERENCE.md](LOCAL_INFERENCE.md)); mind the address for containers ([guide](PROVIDER_SETUP_GUIDE.md#a-server-on-the-same-computer)) | it says that it listens |
| ☐ A4 | Admin → Providers → *Add provider* → "llama.cpp on this computer", then the test | **Generation verified**. If only "Reachable": the model did not answer |
| ☐ A5 | `./airagctl try PROVIDER --report a5.md` | "Everything works together: yes". Right answers are a matter of the model: 7 or more of 10 with a small one is normal |
| ☐ A6 | Stop the model server during a long answer; ask again; start it; ask again | the text so far stays; then "nothing answers at the provider's address"; then an answer |
| ☐ A7 | Watch the memory while you ask ten long questions (`free -h`) | llama.cpp stays below the size of the model + 3 GB |
| ☐ A8 | Start the embedding model on another port (`--embedding`); add it as a second provider of the same kind and test it with the field "Embedding model" only; Admin → Embeddings; try it, use it; Code → Search → *Update index* | "Embeddings verified"; then "13 of 13 documents found by keywords and by meaning" |
| ☐ A9 | Open the page on your phone (through your VPN or SSH, never through an open port) | you can ask and read; nothing is cut off |

## B. Gemini (needs a key of your own; 15 minutes)

| | Do | Expected |
|---|---|---|
| ☐ B1 | Take a project **without billing** in Google AI Studio, put the key into `.env`, restart | – |
| ☐ B2 | Add provider → "Google AI Studio (Gemini)", leave it at `public`; *Check connection* | reachable; a list of models |
| ☐ B3 | Test with a model from the list, with "Also try…" ticked: five small requests | generation, streaming, token counts; structured output, tool calls and images probably yes |
| ☐ B4 | `./airagctl try PROVIDER --report b4.md`: it only says how much would be sent (up to 14 requests with the invented project). Then the same with `--yes` | works together: yes |
| ☐ B5 | Look at the usage page of AI Studio | the number of requests is near what AIRAG shows for today; no cost |
| ☐ B6 | Put a wrong key into `.env`, restart, *Check connection* | "authentication failed", and the key appears nowhere |
| ☐ B7 | If you want: an embedding model of Gemini for the sample project | first the question whether the text may be sent; after yes, 13 of 13; *Stop sending* takes it back |

## C. OpenRouter, free models only (needs a key; 10 minutes)

| | Do | Expected |
|---|---|---|
| ☐ C1 | Key without credit into `.env`, restart; look at the privacy settings of the account; add "OpenRouter, free models only" | the list shows only names ending in `:free` and `openrouter/free` (15 on 2026-12-29) |
| ☐ C2 | Test with one of them | generation verified, or "rate limited" (20 a minute, 50 a day; the card says how long) |
| ☐ C3 | Type the name of a paid model into the test | **refused before anything is sent**, with the reason |
| ☐ C4 | Look at the activity page of OpenRouter | cost 0; C3 does not appear |

## D. Notebook by hand (needs an account; 30 to 60 minutes)

Read the current rules of the platform first and decide whether your use is allowed: [KAGGLE_GPU.md](KAGGLE_GPU.md), [COLAB.md](COLAB.md).

| | Do | Expected |
|---|---|---|
| ☐ D0 | Read what the platform permits; the pages and what they said on 2026-12-29 are in the two documents above. Do not use worker mode | – |
| ☐ D1 | Add "Notebook (Kaggle, Colab), by hand" and leave the suggested small model (`smollm2-1.7b-q4`); ask one question of the sample project | a job; *Show what is sent* shows all of it |
| ☐ D2 | Upload the job file, set `I_HAVE_REVIEWED_THE_TERMS = True` in Step 1 once that is so, change nothing else, and run all cells | it takes the model that the job names; Step 6 ends with "it works: …", Step 7 names the result file; no cell ends with an error |
| ☐ D3 | Import the result | the answer, with its sources checked |
| ☐ D4 | The same with a large model on two T4 (`qwen3-coder-30b-a3b-q4`) | write down: which GPUs, download time, load time, tokens per second, memory used. **No number for this exists yet** |
| ☐ D5 | Only if you have TPU quota: [KAGGLE_TPU.md](KAGGLE_TPU.md) | experimental; a failure here is information, not a problem |
| ☐ D6 | End the session yourself | – |

## E. The coding agent (sample project; 15 minutes)

| | Do | Expected |
|---|---|---|
| ☐ E1 | Agent → new run in the sample project, with the request from the dialog and a model of 8B or more (local, Gemini) | a plan that names `ferrydesk/fares.py`; **nothing is changed before you approve** |
| ☐ E2 | Approve; look at the change; approve the test run if the sandbox is on | one character changes (`>` to `>=`); the tests pass |
| ☐ E3 | Restart AIRAG while the run waits | the run is still there and waits for the same decision |

## Clean up

* Delete the sample project (Code → *Delete project*) and providers you do not need.
* Stop the model servers. Models are in the folder that you chose; delete the files.
* Notebook: end the session, delete the uploaded job and the result there.
* Delete test keys at the provider.

## Report

```
Date, commit:
Computer (processor, memory) / notebook and accelerator:
Provider kind, model, context:
Which steps, and the result of each:
Works together (yes/no), right source x/8, right answers x/10, seconds per question:
Measured memory, tokens per second:
What was unexpected:
```

Leave out names, addresses, keys and your own documents. The file from `try --report` is already without them.
