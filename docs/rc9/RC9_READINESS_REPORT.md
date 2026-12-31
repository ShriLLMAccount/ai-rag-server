# RC9 readiness report

**Status: experimental release candidate (`0.1.0rc9`), not production-ready.** Built with substantial AI assistance on the exact RC8 commit `a2778e1c2ae1a0524bec107c8b2054464c0174dd`. RC9 is about one question: *can one person work with this platform
every day, for conversations and for development, and know what it costs, what leaves the computer and how good it is?* No provider account, no GPU, no notebook platform, no physical machine of the owner and no real data was used, and nobody outside this
project has reviewed it.

## 1. Summary

**In the browser, with everything on one computer: yes, as far as tests can show it.** Twenty journeys from the first conversation to a program that is planned, changed, tested in the sandbox, committed, interrupted, restored and upgraded run through the
real application in a real browser. The models in these journeys are played by small programs.

**With real models: the parts fit; two small models were measured.** 3 billion parameters gave 10 good answers of 14 to questions about documents, 1.7 billion 5 of 14, and with so few questions that difference can be chance. Neither is a statement about
larger models.

**Costs: controlled as far as an application can, and no further.** Unknown is never zero, requests at the same time cannot pass a limit together, and nothing is asked before somebody has decided about costs. That nothing costs money **cannot be guaranteed**
by AIRAG; only the settings of the account at the provider can do that ([COST_CONTROLS.md](COST_CONTROLS.md)).

**Providers and search services outside: prepared, never tried.** No request was sent to one.

**The reviews found a lot, also in their own corrections.** Twelve internal reviews found about 180 mistakes; the last four looked only at corrections, and most of the 45 mistakes that they found had been made by corrections. That is the best reason for the independent reviews that come next.

## 2. How to read the evidence

| Word | Meaning here |
|---|---|
| **real model** | open weights computed the answer, on this development computer |
| played model | a small program of the tests answers with fixed text, over the real protocol |
| simulated | the built-in provider without a model |
| container tested | real containers, set up with `airagctl` |
| compared with official material | documentation or machine-readable description of the vendor; not a run |
| estimate | calculated, for example from the size of a model; nothing was run |
| **never** | nobody has seen it work |

## 3. What the assignment asked for

Feature by feature, with what RC8 had: [FEATURE_MATRIX.md](FEATURE_MATRIX.md).

| Goal | State | Evidence |
|---|---|---|
| P0 Corrections of the financial safeguards of RC8 | done | prepared servers; compared with OpenRouter's interface description; [RC8_FOLLOWUP.md](RC8_FOLLOWUP.md) |
| P0 Control of connections, offline mode, no connection from tests | done | integration, browser |
| P0 Conversations and development workspace | done | browser, sandbox with real containers |
| P0 Persistence, approval by a person, privacy | done; unchanged guarantees, more tests | kills and restarts of the real process, second user on every address |
| P0 Fixed evaluation of the application | done: 29 of 29 situations, the same twice, also inside the image | no model involved |
| P0 Journeys A to T | 23 of 23 steps | browser, real process, played models; [ACCEPTANCE_TEST_REPORT.md](ACCEPTANCE_TEST_REPORT.md) |
| P1 Project memory, reviews by several models, long specifications, first steps | done | browser; quality of reviews with real models **unknown** |
| P1 Evaluation of models | done | real models (two, small); [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) |
| P1 Usage and routing | done | integration, browser |
| P1 Groq | preset, **simulated only**, compared with its documentation | [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md) |
| P1 Research on the web | excerpts by hand: done. Search service: implemented, off, **never asked one** | prepared server, browser; [WEB_RESEARCH.md](WEB_RESEARCH.md) |
| P2 Cloudflare | preset, **simulated only**, compared with its documentation | the same |
| P2 Reranking | experimental, off | real small models; the gain was small; [EMBEDDING_AND_RERANKING.md](EMBEDDING_AND_RERANKING.md) |
| P2 XLSX, PPTX, notebooks | done; no file of a real Office program was tried | integration |
| P2 Hardware | **estimates** | calculation |

**Deferred, with the reason:** text recognition in pictures (a large program that reads untrusted pictures); folding, several cursors and language servers (they need a large editor); roles for several people (one person uses it); acceptance of parts of a
file. **Not supported on purpose:** a terminal of the host, opening web pages by itself, a paid model that steps in for a free one, keeping notebooks alive, training of models.

## 4. Tests

GitHub Actions on commit `8cb16c8`, the last one that changed code or tests: all seven jobs passed ([run 52876227487](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52876227487)). The commits after it change documents only.

| Where | Passed | Skipped | Expected failures | Failed |
|---|---|---|---|---|
| GitHub, x86-64, Python 3.12, with Docker sandbox | 3,851 | 14 | 2 | 0 |
| GitHub, **native ARM64**, Python 3.12, with Docker sandbox | 3,851 | 14 | 2 | 0 |
| GitHub, x86-64, Python 3.11 in a container without git and Docker | 3,775 | 72 | 2 | 0 |
| GitHub, browser: 19 ways of a user and the journeys A to T (headless Chromium, played models) | 20 | 0 | 0 | 0 |
| Development container, Python 3.13, everything except the browser, commit `8cb16c8` | 3,849 | 16 | 2 | 0 |
| Development container, browser, commit `8cb16c8` | 20 | 0 | 0 | 0 |

RC8 had 3,106 tests, RC9 has 3,887.

**Skipped:** 13 need a real model server or an outside account, 1 a model file; here two more need `shellcheck`, which runs on GitHub. In the container without git and Docker the tests of those are skipped as well. **Expected failures:** two known gaps in
checking statements against sources (a word that is a name and a measure; a relative amount in other words), unchanged since RC5. No test was removed or made weaker, and none was turned into an expected failure.

| Moving and upgrading, in containers | x86-64 | ARM64 |
|---|---|---|
| Upgrade of data that RC8 wrote, then a move over three machines | 92 of 92 checks | 92 of 92 checks |
| The same from RC7 and from RC6 | 92 of 92 each | 92 of 92 each |
| Upgrade from RC5, with failures and kills in between | 34 of 34 | 34 of 34 |

Do the new tests notice the defects? Run on the code before each correction: 31 of 34 (costs), 29 of 34 (workspace), 25 of 34 (memory), 21 of 22 (routing), 44 of 86 (evaluation), 10 of 10 (deployment) and 37 of 49 and 31 of 79 (the corrections themselves) fail there; the others hold
what was right before.

## 5. Real inference

| | 3 billion parameters | 1.7 billion |
|---|---|---|
| Ten basic questions, handled well | 8 | 3 |
| Fourteen questions about documents, strict, handled well | 10 (95 % interval 45 to 88 %) | 5 (16 to 61 %) |
| Answers with an unsupported claim | 0 of 8 | 1 of 7 |
| Named sources that exist | 10 of 10 | 8 of 8 |

llama.cpp on four cores of a cloud server, one run each, temperature 0, graded by rules, not by a person. Limits and settings: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md). The answers of the models to programming tasks were not run, because no person approved them.

## 6. Speed and size

Against RC8, without a model: [PERFORMANCE_COMPARISON.md](PERFORMANCE_COMPARISON.md).

| | RC8 | RC9 |
|---|---|---|
| Memory when idle / after all requests | 79 / 110 MB | 82 / 115 MB |
| Search among 1,000 documents | 11.5 ms | 11.6 ms |
| One question, without the model (after 10 / 200 earlier ones, assisted) | 25 / 39 ms | 33 / 62 ms |
| First visit of a page | 127 to 242 ms | 173 to 286 ms |
| Growth of the database for each question | 15.7 KB | 16.3 KB |
| Image | 1,734 MB | 1,737 MB |
| Dependencies | 21 packages | the same |

RC9 is a little slower where it records and checks more. Compared with the seconds that a model needs, nobody notices it.

## 7. Defects

Corrected: "Fixed" in the [changelog](../../CHANGELOG.md), and every finding of the reviews with its state in [REVIEW_FINDINGS.md](REVIEW_FINDINGS.md). No open defect is known that loses data, sends private text without permission or passes an approval.

Known and left: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md). The ones that matter most:

* Nothing was tried with a real account. The first real answer can show a difference that no prepared server knows.
* The check of statements (*Strict*) compares words, not meaning. It lets some wrong statements through and withholds some right ones.
* Grading by rules makes mistakes in both directions; a person can overrule it.
* The very last corrections (from L43 in the list of the reviews, and those for Groq) were tested, but not reviewed again.
* Users of one installation are separated, but one user can occupy the machine.

## 8. Dependencies, database, configuration

* **Dependencies:** none added, none removed, the same versions as RC8.
* **Database:** schema 9 → 18. The first start migrates; `./airagctl upgrade` makes a backup first and tries itself on a copy. There is no way back except that backup.
* **Configuration:** what worked in RC8 is read as before, with one deliberate difference: an entry of a cloud provider without `free_only` gets no request until an administrator has decided about costs. `airag preflight` names these.

## 9. Architectures and hardware

x86-64 and ARM64 are built, installed and tested natively in CI. Real models ran on x86-64 only. For the target laptop (4 cores, 16 GB) there is only the calculation in [EMBEDDING_AND_RERANKING.md](EMBEDDING_AND_RERANKING.md) and the measurements on
a cloud server with the same number of cores, which are probably faster than the laptop.

## 10. Is it ready for the laptop?

**After the independent reviews: ready for a trial** with invented or public documents and a local model, following the [checklist](OWNER_TEST_CHECKLIST.md). Not for relying on it, not for private documents with a provider outside, and not for more than one
person.

## 11. Decisions for the owner

1. **Open the pull request?** The text is in [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md); it goes against the RC8 branch. It has not been opened.
2. **Which cloud providers may be asked, and may they cost money?** Nothing is asked until you choose. The suggestion: `free_only`, class `public` only, and accounts without a way to pay.
3. **Should questions to a search service be possible at all?** They are off. Excerpts by hand work without them.
4. **Read the answers of two models to four programming tasks?** Only a person may approve that code is run, so these results are missing.
5. **Which model for daily use?** Measure on the laptop with `airag eval run`; the two small ones here are the lower end.

## 12. Next steps

1. Independent reviews: [HANDOFF.md](HANDOFF.md#for-the-independent-review) says where a mistake would cost most.
2. The owner's checklist on the laptop.
3. Weeks of real use, then optimization ([FUTURE_OPTIMIZATION.md](FUTURE_OPTIMIZATION.md)).
