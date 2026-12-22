# RC4 readiness report

**Status: experimental release candidate (`0.1.0rc4`), not production-ready.** Built with substantial AI assistance. Answers
can now be traced to documents, and how often they are right was measured with small real local models on invented
documents. No external provider, accelerator, notebook platform, real document collection or physical machine has been
used, and nobody outside this project has audited it.

## 1. Summary

RC4 makes answers traceable and reduces what is made up. It does not make small models answer more questions correctly.

* **Reached:** every shown source number exists; strict mode showed no number or code that is missing from the documents; made-up answers fell by
  more than half with two model families; the default search finds clearly more; 20 defects of RC3 are corrected.
* **Missed:** strict mode was to keep right answers. It shows about a third of those that RC3 gave. The abstention target of 90 % was not
  reached either (78 % and 63 %).
* **So:** the default mode is *assisted*, which shows the whole answer and marks each statement. Strict suits uses in which a wrong answer
  costs much more than none.

## How to read the evidence words

| Word | Meaning here |
|---|---|
| implemented | code exists |
| unit tested, integration tested | automatic tests in one process or with servers on the same machine |
| simulated | the simulated provider, a scripted provider or simulated hardware; says nothing about real models or services |
| real local inference | a real model file, run by llama.cpp in the development container |
| GitHub Actions | the workflow in `.github/workflows/ci.yml` on GitHub's machines |
| external provider, physical hardware | **never used** |

## 2. RC3 and RC4 compared

| | RC3 `ca37008` | RC4 |
|---|---|---|
| Answer modes | documents on or off | general, assisted, strict; per message, conversation, project |
| Check of the answer | none; a marker `[9]` with eight sources was shown like any other | every statement compared with the sources; invalid markers removed (strict) or marked |
| Evidence for the reader | list of retrieved passages | used and retrieved sources apart, statement next to passage with lines, state of the document, what was withheld and why |
| No answer in the documents | the model decides | strict: a stated reason; the draft never leaves the server |
| Conflicts, outdated documents, hidden instructions | not noticed | noticed (within limits), shown |
| Prompt size | fixed budget | fits the window of the selected model |
| Search in the default installation, recall@8 | 75 % | 85 % |
| Tests | 571 | 1,377 |

## 3. Architecture changes

A new package `backend/airag/grounding` (no new dependency, no second model), a common place for building prompts
(`core/prompt.py`), an evidence panel in the browser, two migrations (0004, 0005). Everything else keeps its structure.
Reasons and alternatives: [GROUNDING_ARCHITECTURE.md](GROUNDING_ARCHITECTURE.md).

## 4. Defects found and corrected

* **20 in RC3**, each with a test that fails on RC3 ([INDEPENDENT_REVIEW.md](INDEPENDENT_REVIEW.md)). The serious ones: text derived
  from sensitive documents could go to a provider not approved for it in the next turn; long private keys were stored
  unredacted; a failed re-index lost the old index; prompts exceeded small windows; Ollama dropped the sources.
* **54 in RC4 itself**, by three reviewers who had not written the code (agents of the same kind in separate contexts). The third
  one showed that the check had been fitted to known examples; its special cases were replaced by one rule.
* **22 findings of a fourth reviewer** about the corrections made after the first held-out result; 19 corrected completely or mostly, the rest
  documented. The most serious one was new: a condition ("as long as the plug is pulled") was cut off a confirmed sentence.
* On statements built to deceive about new documents, 17 of 121 wrong ones still passed when the fourth reviewer first tried them, and 21 of
  110 right ones were withheld. Expect rates of this order on your documents too.
* **Three that were there since RC1 and showed up in repeated test runs**: a page drawn twice after quick navigation; a cancelled
  command stored as "completed"; provider errors stored as complete answers.

## 5. Grounding

Strict mode decides sentence by sentence whether one passage states it: numbers with their unit, dates, names, codes and
table columns must belong to the thing the sentence is about; negation and bounds must agree; enough of the words must
occur. What does not pass is withheld, and the reader is told why. If the model quoted the right passage but worded it
badly, the passage itself is shown. The check needs a few milliseconds and no second model.

## 6. Citations

Every marker has one of these states: confirmed, not confirmed, contradicted, no such source. The record keeps document id,
content hash, lines, excerpt and the statement it supports. After a change the panel says that the document changed, was
renamed or deleted. Existence, support and correctness are kept apart ([CITATION_SYSTEM.md](CITATION_SYSTEM.md)). No
confidence number is shown, because none would be calibrated.

## 7. Data and method

413 questions about thirteen invented collections; 239 of them held out, written by other contexts, frozen by hash before the
grounding code existed. Same model file, settings, documents and machine for both versions. Grading is automatic, by fixed
rules that treat both alike; a sample was graded again by hand. Definitions: [EVALUATION_METHODOLOGY.md](EVALUATION_METHODOLOGY.md).

## 8. Results

Full tables and raw results: [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md), [results/](results/).

Real local inference, held-out questions, 4-bit models, the same model file, settings, documents and machine for both versions.
Brackets: 95 % interval.

| | SmolLM2-1.7B, RC3 | SmolLM2-1.7B, RC4 strict | Granite 4.0 Micro 3B, RC3 | Granite 4.0 Micro 3B, RC4 strict |
|---|---|---|---|---|
| made-up answer, nothing in the documents | 30 of 40 (75 %) | **7 of 40 (18 %)** [9, 32] | 13 of 24 (54 %) | **6 of 24 (25 %)** [12, 45] |
| correct abstention | 3 of 40 (8 %) | **31 of 40 (78 %)** [62, 88] | 4 of 24 (17 %) | **15 of 24 (63 %)** [43, 79] |
| right answer, documents have it | **22 of 72 (31 %)** [21, 42] | 7 of 72 (10 %) [5, 19] | **26 of 48 (54 %)** [40, 67] | 9 of 48 (19 %) [10, 32] |
| declined although it is there | 2 of 62 (3 %) | 49 of 62 (79 %) | 1 of 43 (2 %) | 26 of 43 (60 %) |
| right, of the answers given | 29 of 116 (25 %) | 9 of 29 (31 %) | 33 of 75 (44 %) | 14 of 31 (45 %) |
| value that is in no document | 20 of 116 | 0 of 29 | 8 of 75 | 0 of 31 |
| answers with a source | 6 of 116 | 29 of 29 | 63 of 75 | 31 of 31 |
| source numbers that exist | 18 of 25 | 40 of 40 | 111 of 111 | 38 of 38 |
| handled well overall | 32 of 120 (27 %) | 47 of 120 (39 %) | 37 of 80 (46 %) | 34 of 80 (43 %) |

The held-out set was graded twice with SmolLM2, before and after a second round of corrections. The first result was 9 of 40 made up and 7 of
72 right, so that round changed nothing that can be told from chance.

Two blind readers (separate agent contexts) counted answers with an unsupported statement: 23 → 4 of 40 with SmolLM2 (first result) and 18 → 2 of 40 with
Granite. They agreed with the automatic grades in 155 of 160 cases. So a wrong strict answer is mostly true but beside the point, a wrong
answer of RC3 mostly false.

@@ASSISTED@@

## 9. Real models

@@MODELS@@

## 10. Hallucination and abstention against the targets

| Target of the assignment | Result | Met? |
|---|---|---|
| at least 90 % correct abstention in strict mode | 78 % [62, 88] and 63 % [43, 79] | **no** |
| at least 95 % valid source numbers | 78 of 78; ensured by code, not by the model | yes |
| clearly fewer unsupported claims | made-up answers −58 points [−75, −40] and −29 points [−54, −4]; answers with an unsupported statement 23 → 4 and 18 → 2 of 40 | yes |
| high retention of right answers | 7 against 22, and 9 against 26 | **no** |
| retrieval not worse than RC3 | recall@8 +10 points (default), +3 points (embedding model) | yes |
| no unreasonable cost | search a third slower, memory equal, check about 20 ms | yes |

## 11. Retrieval

| Held-out questions | Recall@8 RC3 → RC4 | MRR RC3 → RC4 |
|---|---|---|
| built-in hash vectors (default) | 75 % → 85 % | .566 → .707 |
| nomic-embed-text | 85 % → 88 % | .717 → .735 |

No measure got worse.

## 12. Resources

Container, not the target laptop ([PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md)). At 10,000 documents (40,000 passages):
search 76 ms instead of 57 ms, full index 22 s instead of 16.5 s, peak memory 151 MB instead of 150 MB. 100,000 vectors of
768 values: 332 MB peak in both (RC3 stated about 335 MB). @@LATENCY@@

## 13. Tests

@@TESTS@@

## 14. Limitations

The ones that matter most ([all](KNOWN_LIMITATIONS.md)):

1. "Confirmed" means that a passage says so. The passage can be wrong.
2. **Strict mode hides most right answers of small models.** It declined 79 % (1.7B) and 60 % (3B) of the questions the documents answer.
3. The check compares facts and words; it does not understand them. It can be fooled: 17 of 121 statements built to deceive passed.
4. English, invented and tidy documents only; small models only.
5. Assisted mode marks doubtful statements but does not remove them.

## 15. Compatibility and upgrade

* Existing conversations, projects and API calls keep working; `use_retrieval` is still accepted. A database and a backup made
  with RC3 were opened with RC4.
* Migrations 0004 and 0005 cannot be undone: make a backup first. Going back means restoring it.
* **Update the index of every project once**; the interface shows where. Until then an old index can contain long private keys
  that RC3 did not redact; RC4 removes them when reading.
* No new dependency, no new required setting.

## 16. Decisions for the owner

1. **Open the pull request?** The text is ready in [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md); base is the RC3 branch.
2. **Which mode should be the default?** Now it is assisted, like RC3's behaviour plus marks. Strict is safer and declines more.
3. **An embedding model?** It improves retrieval more than anything in RC4, and needs about 270 MB on disk and a second server.
4. **Licence of the model files.** The SmolLM2 and Qwen3 images carry no licence text; check before you distribute them.

## 17. What should come next

1. Strict mode with a larger model (7B or more) and your own documents, with questions in the same format.
2. One external provider with `scripts/validate_provider.py`, starting with synthetic documents.
3. The target laptop: `scripts/bench_scale.py`, `scripts/real_inference_smoke.py`.
4. Questions written by people who do not know the code.
5. Contradictions in words, and other languages.

## 18. State of the repository

Branch `claude/elegant-davinci-6vs6b0`; the final commit is its head (a report cannot name the commit that contains it).
Nothing was merged, released or deployed. `main` and the branches of RC1, RC2 and RC3 are unchanged:
`783debc`, `821916d`, `ab501f8`, `ca37008`.
