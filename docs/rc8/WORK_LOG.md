# RC8 work log

Newest last. Dates are UTC. Tests ran in the development container unless stated otherwise.

## 2026-12-29 — baseline

* Branch set to the RC7 commit `7f526002`; its CI run was green.
* Baseline: 2553 tests, 2540 passed, 11 skipped, 2 expected failures (Python 3.13, x86_64, Docker available).
* Audit written; 24 findings.

## 2026-12-29 — provider adapters, repeated requests, capabilities (milestones 1 and 2)

* All adapters for HTTP providers now go through one guarded path. The guard for `free_only`, the check that a model stays where the
  provider is declared to be, the handling of broken streams and of half characters exist once (P1–P4, P6, P12).
* A request that a cloud provider may have processed is not repeated automatically, in the chat, the coding agent and the reviews (P5).
* Image input is decided per model (P7). Settings that a model refuses can be left out (`omit_params`).
* Results of tests are kept per provider and model (migration `0008`) and are dropped when the provider is changed. The diagnosis can
  also try structured output, tool calls, image input and cancellation. Every statement about a capability names its source (P8).
* Gemini: reasons for an early end and retired models are explained (P10). Ollama no longer shortens texts for embedding (P11).
* Two older tests expected the defective behaviour and were rewritten: a name ending in `:free` as a proof of price, and skipped stream
  events. The fake Ollama servers of the older tests now answer the request for the list of models.
* New tests: 69 in `test_rc8_provider_protocols.py`, 24 in `test_rc8_provider_status.py`. Against the RC7 code 53 of the 69 fail; the
  other 16 pin behaviour that was right before.
* Whole suite on a snapshot with the adapter changes: 2624 tests, 2610 passed, 1 failed (one more fake Ollama without a list, since
  corrected), 13 skipped or expected.
* CI on `ea42a5d` (that state): all seven jobs passed.

## 2026-12-29 — notebooks and jobs carried by hand (milestone 3)

* Notebooks: nine steps that check what they need. Without its settings, or out of order, a cell names the step to run first and does
  nothing. Worker mode needs three explicit settings, and no cell reads a credential before that (N1).
* The model list has sources with exact digests, read from the registry. A small model is the default for a first try (N9). Memory is
  planned per device, and a job that needs more context than the server has is refused before it is sent.
* An answer that broke off, or that contains something unreadable, gives no result file and fails the job of a worker (N2–N4).
* The result names the model that ran; AIRAG marks an answer that came from another model than the one asked for (N5).
* A job can be reviewed and withdrawn (N6, N7). Its notice is not part of later prompts (N8).
* The Colab notebook was run for real on the development computer, without a GPU: build 148 s, download 15 s, start 7 s, 22 tokens/s.
  No notebook was run on Kaggle or Colab.
* New: `test_rc8_batch.py` (25 tests; 23 fail against the RC7 code), `test_rc3_notebooks.py` rewritten (41).
* Whole suite on a snapshot: 2707 tests, 2693 passed, 1 failed, 13 skipped or expected. The failure was right: a test contained an
  address with a made-up password, and the secret scanner found it. It was replaced.
* CI on `e16f3a6` (that state): all jobs passed.

## 2026-12-29 — embeddings (milestone 4)

* Every document is indexed for keywords first. Vectors follow, and a failure of the embedding model no longer ends the run (R1).
  A text that the model refuses is remembered and does not stop the others.
* Nothing is sent to an embedding model outside the computer before the owner has agreed, per project, to that model at that address
  (migration `0009`). The answer to an index run says how many documents and characters wait, and with which classification (R2).
* The embedding model can be chosen and tried while AIRAG runs, without the configuration file (R3; the interface follows in
  milestone 6).
* New: `test_rc8_embeddings.py` (27 test cases). Of the first 44 tests on embeddings, new and adapted, 27 fail against the RC7 code.
* Whole suite on a snapshot: 2734 tests, 2721 passed, 0 failed, 13 skipped or expected.

## 2026-12-29 — real local models (milestone 5)

* A small invented project, "Ferry desk", with nine questions and a follow-up whose answers are known, and a task for the coding agent.
  `airag try PROVIDER` (`./airagctl try` with Docker) runs it in a temporary installation and writes a report without names or addresses.
* Run with llama.cpp and Ollama. Works together, right source and right answer are counted separately; the table is in
  [LOCAL_INFERENCE.md](LOCAL_INFERENCE.md).
* Real servers showed seven more defects (L1–L7 in [BASELINE_AUDIT.md](BASELINE_AUDIT.md)); all are corrected.
* After L2 the check fails closed: an Ollama server declared as local that does not list a model is not asked. Eighteen older tests
  used simulated servers that list no models; the simulations now list them, the check was not loosened.
* New: `test_rc8_trial.py` (12), `test_live_rc8_real_servers.py` (5, run by hand with real servers, all passed).
* Whole suite on exactly this commit: 2774 tests, 2756 passed, 0 failed, 18 skipped or expected (among them the tests that need real
  servers).

## 2026-12-29 — interface (milestone 6)

* Providers: setup by purpose, with the safest approval as the start; a test that keeps "answers", "model in the list" and "the model
  wrote something" apart; every statement about a capability with its source; what to do in each state; the place where text goes.
  A key that is typed in instead of its name is refused in the browser and never sent.
* A page to try and choose the embedding model. Indexing asks before text goes to a model elsewhere and shows how much, of which
  classification, and where. The code view says which documents are found by keywords only, and why.
* Sample project with one button. Jobs by hand can be read, downloaded, imported and withdrawn in the conversation, in the agent and in
  the administration.
* On a phone the messages of a conversation had no height left and could not be read, before RC8 as well. The page scrolls now.
* The check of a connection showed only "ConnectError"; it now says what that means, and in a container that 127.0.0.1 is the container.
* New: `provider_walk.cjs`, 20 steps through all of this in a browser, on a desktop, on a phone in dark mode and on the smallest phone,
  with checks of width and contrast. The model server in it gives prepared answers.
* Whole suite on a snapshot: 2780 tests, 2762 passed, 0 failed, 18 skipped or expected. After it only documents, examples and the
  default port of one preset changed.

## 2026-12-29 — the coding agent on the sample project

* The task of the sample project ran from the plan to the change in the real container sandbox (scripted model), with a restart while
  a person thinks. It found a defect in the agent: "…does not get the discount, although docs/fares.md says that it should" was taken
  for a request to change the documentation, and the finished run said "not fulfilled". A document that is only cited as the authority
  no longer decides what a sentence asks for; sentences that ask for a corrected document still do (7 new cases).

## 2026-12-29 — internal reviews, first part: costs, adapters, settings, keys

Six independent contexts reviewed `fb3c3c5`: adapters, costs, security, embeddings, notebooks, interface. They are internal reviews by
the same kind of tool that wrote the code, not external ones. Every finding was reproduced by the reviewer before it was accepted.

* **Costs.** An error inside an answer that had begun with status 200 was repeated at a cloud provider; so was a review step after a
  restart, and a request of the agent whose text got lost. A test picked the first model of a cloud provider's list. `free_only` in the
  wrong place of the configuration was silently ignored. Now nothing of that is sent without a person, every request that leaves is
  counted (repeated ones, tests and `airag try` as well) and held against the daily limit, a reported cost stops a provider that may
  only be free, and an answer from another provider or model says why.
* **Settings and keys.** `local` is believed only of addresses of this computer. A key pasted as `env:AIza…` is refused, a key that a
  provider repeats in an error is removed, and a setting of the wrong type stops one provider instead of the list of all.
* **What is said about a provider.** A public list of models no longer proves a key; an old error ends with a successful test; nothing
  that was seen at an old address is said of a new one; models that think before they answer pass the test.
* New: `test_rc8_review_costs.py` (36, of which 32 fail on `fb3c3c5`), `test_rc8_review_providers.py` (83, of which 74 fail there).

## 2026-12-29 — internal reviews, second part: document search and notebooks

* **Search and embeddings.** Consent to an embedding model outside the computer is bound to model, place and address, ends with every
  change and can be withdrawn. A classification that is raised, an approval that is withdrawn, or a document that is deleted while an
  index run is busy counts at once, also in the middle of a long document. A model that hangs holds a question up for 10 seconds at
  most, and its failures do not stop the chat with the same provider. Refused documents can be tried again. `airag reindex --force`
  no longer mixes vectors of two models.
* **Notebooks.** A model file of one's own works, and the result names it. A job is recognised by its content, not by its file name; a
  finished one no longer counts for the next plan, and results from before an interruption are offered. A download goes on after any
  number of interruptions and says when the disk is full. The session limit counts from the start of the session. Another program at
  the same port is not taken for the new server.
* The full test run also found two defects of this version's own changes: an expression for cited documents that took seconds for hostile
  text, and an empty piece of a tool call that was reported as a call. Both are corrected; their tests existed before.
* New: `test_rc8_review_retrieval.py` (26, all fail on `fb3c3c5`), `test_rc8_review_notebooks.py` (18, all fail there).

## 2026-12-29 — internal reviews, third part: interface

* A second provider of the same kind no longer replaces the first. An ID comes from the name. A notebook provider asks for consent to
  private data like every other place outside the computer. A new address asks whether the key is meant for it. The context that is typed in
  before the model is known is kept for the model; a model's other settings can be edited and are not dropped.
* A refused message stays with its reason and *Try again*; one that never reached the server goes back into its field. The state of the
  provider above a conversation is brought up to date after every answer. If a fallback has answered, the answer says so and why.
* Search says what really happens while documents wait: keywords only, for the whole project. The agreement can be taken back, refused
  documents tried again, and a rebuild asks where that is needed.
* The questions of the sample project can be opened again; there is one sample project, not one more for every click.
* Phone: sources are scrolled into view. Keyboard: it stays inside a dialog. Messages no longer cover *Send* or the buttons of a dialog.
* The pattern for an ID in the form was invalid in current browsers (found by the new browser steps, not by the review).
* Tests: `test_rc8_review_interface.py` (24) and 12 more steps in `provider_walk.cjs`.
* Full run of the state after part 2 on Python 3.13: 2952 tests, 2933 passed, 18 skipped or expected to fail, 1 failed: a start with a database
  of version 3 looked for a column that only the migration adds. Corrected (nothing to settle in an empty index).
* Full run of the state after part 3 on Python 3.13: 2952 tests, 2933 passed, 18 skipped or expected to fail, 1 failed: an older test
  looked for the internal name `rate_limited` in an error text that now says "rate limited" in words. The test was brought up to date; what it
  checks (it fails at once and says how long to wait) is unchanged.

## 2026-12-29 — documents, version, real servers again

* The tests with real servers were repeated on the corrected state: 10 passed, 3 skipped (two need an outside service, one a key at the local
  server). Results: [INTEGRATION_TEST_REPORT.md](INTEGRATION_TEST_REPORT.md).
* The new browser steps were run against the reviewed commit `fb3c3c5`: most fail there, some only because an earlier one had failed.
* Written: security review, known limits, integration report, compatibility matrix. Version `0.1.0rc8`.

## 2026-12-29 — two final reviews of the corrected state

Two fresh contexts looked at commit `06f17d5`: one at the server (14 findings, one of them serious for some users: a key that may answer but not
list models could not be used), one at the differences from RC7 (20 findings: 7 medium, 13 small). All are corrected.

* **Compared with RC7.** Values that RC7 accepted without a word (numbers as text, more attempts than sensible, half an hour) work again; a value that
  makes no sense stops one provider, not the server. A stored provider that is used in another way than before says so on its card, in
  `airag preflight` and in the rehearsal of an upgrade.
* **What leaves the computer.** Approval and place are asked for again directly before every request, repetition and step. A question that nobody
  may answer is not sent to an embedding model either. An agreement of RC7 is recognised if a number of dimensions was set. Commands no longer end
  agreements. "This computer" is decided without `bind`, and by the kind of the network card in a container (tried in real containers: Docker's
  bridge, a Compose network, the host's network).
* **Costs.** A cost stops the provider whatever has happened to its entry meanwhile, also beside an error, and also when `airag try` caused it.
* **Interface.** Dialogs close with their page; typed text survives a refused message even if the next one is begun; a job that has ended elsewhere
  is not offered any more, and a refused download says why; "Reachable" is about reaching, not about success.
* **Notebooks.** A smaller model that was permitted may run the job that asked for the bigger one. The TPU notebook names only what it has.
* New: `test_rc8_final_review.py` (51; 46 fail on `06f17d5`, the others are marked as "stays"), three notebook tests (all fail there), six
  browser steps and additions to four others.
* Full run on Python 3.13: 3032 tests, 3013 passed, 18 skipped or expected to fail, 1 failed: the secret scan, because of an invented key in a new
  test. It is put together from two parts now.

## 2026-12-29 — third review, only of the last corrections

One fresh context looked at the differences between `06f17d5` and `e340919`. It found no way around `free_only`, the daily limit, `local_only` or an
approval, and eight smaller things, five of them made by the corrections themselves. All are corrected.

* A second address of the same network card is this computer again. The page no longer says that a question has left when it did not. A message that
  arrived although its answer got lost is not asked for again. Two tool calls of a server that numbers them alike stay two.
* Approval, agreement, place and address are asked when each single request leaves. Before, up to ten seconds with the list of models lay between.
* A reported cost stops a provider also while the database cannot be written. A priority that no database can hold concerns one provider only.
* `airag reindex` directly after an upgrade from RC7 keeps the agreement of a project.
* Found beside it: `airag try` did not count its requests and left its temporary installation behind when it was stopped, also with Ctrl+C.
* New: `test_rc8_late_review.py` (19; 17 fail on `e340919`, one cannot run there, one is marked as "stays"), three cases in `test_rc8_trial.py` (all
  fail there), one browser step (fails there).
* Full run of the state after this on Python 3.13: 3054 tests, 3035 passed, 18 skipped or expected to fail, 1 failed: a test that imitated
  `ip_nonlocal_bind` without the setting itself. It is complete now, and the real setting is tried in a network of its own beside it.
* On the final code: move from RC7 in containers 92 of 92 checks, real servers 10 passed and 3 skipped, `airag try` 8 of 8 and 9 of 10.
* RC7 against RC8, three rounds each: as fast within the noise, 3 MB more memory after 1,000 documents (`results/bench-server.json`).
* GitHub Actions on `33400dc`: all seven jobs passed (Python 3.12: 3,031 passed on each architecture).

## 2026-12-29 — the vendors' own pages

The owner opened the network of the development environment for the documentation sites (Google AI Studio, OpenRouter, Ollama, Kaggle, Colab). They were read
in the original and compared with the adapters and notebooks. No key was used and no model asked; OpenRouter's public list of models was fetched once.

* **OpenRouter.** The price in the list is that of one of the companies behind a model. Only names ending in `:free`, and `openrouter/free`, count as free now.
  With the real list the rule finds exactly those 15 of 491. The end of the limit for free models comes in `X-RateLimit-Reset`, which was not read. A used-up
  spending limit was called a wrong key.
* **Gemini.** The limit of an answer includes the thoughts: 1024 tokens could end without an answer; there is room for them now. Newer models do not
  want `temperature`. 402 means an empty credit and was called a rate limit. 403 has reasons that were not shown. The newer embedding model has no
  `task_type`.
* **Ollama.** Agrees with what the real server did. The reason of a refusal is shown.
* **Kaggle and Colab.** Rules, times and hardware are in the notebooks and documents now, with the day on which they were read. Colab forbids workers in free
  sessions; Kaggle's pages name another TPU than the one that was seen in an account.
* **Reviewed once more** by a fresh context (commit `039f90e`): no way around `free_only`, eleven smaller findings, all corrected or written down. The room for thoughts was
  given to models that do not think, was not mentioned in the forms, and could be more than the limit of a model whose name was written with
  `models/`; the same rules were missing behind the other interface to Gemini. A content filter of an OpenRouter account counted as a wrong key, its limit
  for running requests as an empty balance. Two strange answers could crash the reading of an error. After a restart the reason of a refusal was not shown.
* New: `test_rc8_official_pages.py` (51 tests; 34 fail on `8baed34` and 14 on `039f90e`, the others show that the rest already agreed), one browser step. Two older tests that fixed the former
  request to a made-up Gemini model were adjusted without taking a check away.
* Full run on Python 3.13 with the Docker sandbox and the browser: on `6bc29ec` one failure (a test that reads the interface's source did not recognise
  a rewritten line), corrected; on `e991a10` 3,105 tests, 3,087 passed, 18 skipped or expected to fail, none failed. Real llama.cpp and Ollama again: 10 passed, 3 skipped.
* **GitHub Actions on `e991a10`: one test failed on x86-64** and passed everywhere else, a test of RC7 about a damaged backup. It was not repeated but looked into, and it was
  right: the status page read the stored result of a check first and asked afterwards whether a check is running. If the check ended in between, the page got the
  former result together with "nothing is running", and asked again only after 15 seconds. The order is turned round (`9b7726f`), with a test that fails on the former code. Asked without a
  pause during 3,000 checks, the former code showed an old result 255 times, the corrected one never. The message of that commit says that the page stopped asking; that is not so.
* GitHub Actions on `6d896b4`: all seven jobs passed; the numbers are in RC8_READINESS_REPORT, section 4.
