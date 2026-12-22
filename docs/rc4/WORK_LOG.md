# RC4 work log

Newest entry last. Branch: `claude/elegant-davinci-6vs6b0` (assigned by the environment; the preferred name
`claude/rc4-reliability-grounding` could not be used because pushes are only permitted to the assigned branch).
Baseline: RC3 `ca37008e4fc17bba947b024cf0bc973e30c5dffa`, reached by fast-forward from `main`. Dates are UTC.

## 1. Baseline (2026-12-21)

* RC3 suite reproduced in this container (Python 3.13): **571 passed, 11 skipped**, 164 s. RC3 reported 572/10 with the
  development models present; the one-test difference is the documented one (`AIRAG_DEV_MODELS`).
* GitHub Actions runs 50881741776 (push) and 50895768652 (pull request) read through the API: both on `ca37008`, all five
  jobs `success`. RC3's own documents say Actions had not run; that statement was out of date, not the runs.
* A Docker daemon can be started in this container, so sandbox and image tests can run here (RC3 could not).
* Models fetched from Docker Hub `ai/` and verified against registry digests, and llama.cpp built from the hash-checked
  PyPI sdist of `llama-cpp-python` 0.3.38 (`f5e6915`): see MODEL_COMPATIBILITY.md.

## 2. Evaluation data before implementation

Specification and validator written first; the held-out split is authored by separate agent contexts that see only the
specification, then frozen by hash before any grounding code exists (EVALUATION_METHODOLOGY.md).

## 3. Independent review: defects reproduced on RC3 first

15 suspected defects were written as black-box tests and run against an untouched RC3 checkout; all 15 fail there
(INDEPENDENT_REVIEW.md). One of them (event loop frozen during indexing) first looked like a false alarm because the
probe was cancelled before it could record the gap; the corrected probe measured a 5.8 s freeze for one 4 MB file.

All 15 were fixed, plus 5 found while fixing (commit `b4323ca`, 20 defects, each with a regression test).

## 4. Grounding modes and evidence (commit `55e8a3a`)

General, assisted and strict modes in backend, API and interface; claim-by-claim check without a second model; reports
stored with the message (migration 0004). Tests: 717 passed before the commit.

**Problem found with the real model:** SmolLM2 given numbered sources and the instruction to cite wrote correct sentences with
wrong numbers, or repeated the source blocks. Decision: the model only drafts; the application checks, composes and cites.

## 5. Tightening on the development split (commits `479b7db`, `3793396`)

**Objective.** Fewer wrong and fewer needlessly withheld answers, judged only on `dev`.
**Tried, with the result** (24 to 36 development questions each, SmolLM2):

| Idea | Result |
|---|---|
| free text with markers instead of JSON | clearly worse |
| list of up to three copied passages | slower, not better; dropped |
| one copied passage, then the answer | kept |
| quote the best-ranked passage when the draft fails | held the answer in 2 of 18 cases; dropped |
| fusion weights 0.5–3, path boost 0.2–1.0, chunks of 900/1,200/2,600 characters, no overlap | differences within noise; defaults kept |
| regular word forms in keyword search, hash vectors only fill up keyword results | recall@3 with hash vectors .545 → .659; kept |

**Method.** Recorded drafts are checked again after each change (`replay`), so a change of the check is compared on
identical model output. **Problems found this way and fixed:** sources split at line ends cut sentences in half; conflicts were
found in 2 of 6 cases (now 4) because both passages had to use the question's words; "2.4 m" passed for a question about
2.7 m; two-step evidence was withheld.
**Tests.** 781 passed, 2 skipped (sandbox image not available here), browser walkthrough passed.
**Provider review.** See MODEL_COMPATIBILITY.md. Fixed: two Gemini finish reasons, OpenRouter's `error` and `content_filter`
endings (were stored as complete answers), Ollama's `think`.

## 6. Second review and its corrections (commit `6cce701`)

**Objective.** Have the RC4 changes attacked by contexts that did not write them, before anything is measured on the
held-out split. **Areas.** Grounding rules (reviewer A), application, providers, browser (reviewer B).
**Result.** 15 and 13 findings, all reproduced, all corrected (INDEPENDENT_REVIEW.md, "Second review").
**Problems on the way.**

* The first version of the stricter check withheld true sentences ("the Skerry 11 weighs 61 kg" next to an answer about the
  Skerry 14) and took "1200 euros" after "Hull" for a series name. A list of 58 right and wrong pairs decides now; it is a test.
* Two searches in the check grew with the square of the text. Hostile input of 85,000 characters now takes 0.8 s.
* The browser walkthrough failed once and passed four times. The screenshots of the failed run showed the chat page drawn
  twice: a race in the router, present since RC1. Fixed, with a step that fails on the old code.

**Effect on recorded development drafts** (168): shown right answers 34 → 33, shown wrong answers 20 → 18.
**Tests.** 880 passed, 2 skipped (sandbox image not available here), both browser walkthroughs passed.

## 7. Speed, memory and the real container (commits `cbfc398`, `0d05897`)

**Objective.** RC3 against RC4 at 100 to 10,000 documents, long conversations, parallel chats and 100,000 vectors
(PERFORMANCE_RESULTS.md); all tests on Python 3.11, 3.12 and 3.13, with real Docker containers for the sandbox.
**Problem found.** One run on 3.11 failed: a command cancelled while its container was ending was stored as "completed" with exit
code 137. The race exists since RC1. Fixed, with a test that forces the order of events.
**Correction to an earlier figure.** The first measurement of 100,000 vectors (382–390 MB) included the program that generated
them. In a fresh process it is 332 MB for both versions, which confirms the figure in the RC3 report.

## 8. Third review and a new binding rule (commits `7341a10`, `38aa0fe`)

**Objective.** Have the corrections of the second review checked with examples that nobody had worked with.
**Result.** 12 findings (INDEPENDENT_REVIEW.md, "Third review"). The important one: 70 of the reviewer's 143 wrong statements were
confirmed. The rules had been fitted to known examples.
**Decision.** No thirteenth special case. One rule for what a value is about (`grounding/binding.py`), then fresh examples:
5 of 56 wrong statements passed (20 with the special cases).
**Second round.** The reviewer wrote 171 statements about new documents: 14 of 85 wrong ones passed (29 before). Its groups were
corrected in general form, then 184 more statements were written: 14 of 92 wrong ones passed (19 before the corrections). So on new
documents about one deliberately wrong statement in seven gets through. Those groups were corrected as well; after that no
further sample was taken, and the held-out run decides.
**Changed our mind.** Splitting at every semicolon was tried and dropped: "Entry is free for children; adults pay 4 euros" needs
both halves. "Twice" as the number 2 was tried and dropped: "once a week, on Sundays" is right where the document says "on Sundays".
**Also fixed.** A stemming error that kept "file" and "files" apart; the check is about twice as fast as before the round.
**Effect on recorded development drafts** (168): shown right answers 33 as before, shown wrong ones 18 → 17.
**Tests.** 1,274 passed and 2 expected failures (known gaps) on Python 3.13, both browser walkthroughs passed. The browser step for
hanging requests never finishes on the old code (stopped after 300 s).
**Problems on the way.** The first version was quadratic for hostile text (over 6 s, now below 1 s for 40,000 characters) and
withheld lists of values in another order; both are tests now.
**Effect on the 168 recorded development drafts:** shown right answers 33 → 33, shown wrong answers 18 → 17.
**Tests** at that point, before the rest of the round: 1,067 passed, both browser walkthroughs passed.

## 9. First held-out result and a second look (commits `535a7be` to `0adedf4` and the next one)

**Objective.** Measure RC3 and RC4 with SmolLM2-1.7B on 120 held-out questions, then deal with what it shows.
**Result.** Made-up answers fell from 30 to 9 of 40, but right answers from 22 to 7 of 72 (EVALUATION_RESULTS.md, "first held-out
result"). So a goal of strict mode was missed: right answers were not kept.
**Decision.** The rules for a second look were written down before any new result (EVALUATION_METHODOLOGY.md): causes are searched only
with development questions, prompts stay as they are, both held-out results are reported.
**New data.** A separate context wrote `dev2`: a group of veterinary practices and a hive scale with software, 90 questions.

| Collection of `dev2`, SmolLM2 | right answers shown (answerable) | wrong or mixed | unanswerable, not declined |
|---|---|---|---|
| veterinary practices, code of the first result | 5 of 28 | 3 | 2 of 14 |
| the same after its causes were corrected | 7 of 28 | 0 | 1 of 14 |
| hive scale, code of the first result | 4 of 28 | 7 | 5 of 14 |
| hive scale, corrected with the first collection only: **unseen** | 5 of 28 | 5 | 5 of 14 |
| the same after its own causes were corrected | 8 of 28 | 4 | 1 of 14 |

The unseen row is the honest one: most of what was corrected with one collection did not matter for the next. The last row is fitted.
**Corrected, in general form, each with examples of its own as tests:** an answer needs the measure asked for (a mass for "how heavy", a
number for "what is the timeout"); a table row about another code is no answer; "every month" and "every three months" belong to their
columns; a bare number does not confirm a unit the document never gives, and "6 requests per hour" does not confirm "6 minutes"; two
points of a list, or a title of another document, do not confirm a sentence together; "What happens when …" does not ask for a time; a
condition that both documents share no longer hides a conflict.
**So that right answers are kept:** an added reason ("…, as it is made of steel") is cut off instead of withholding the whole sentence (a
condition is not cut off); a cell of a table is shown with its row if nobody said which row it is; the current document's value replaces
an outdated one.
**Tried and dropped.** Other thresholds for how much of a question must be covered (0.35 stays); less weight for words of the question
that no passage has: one more right answer for two more wrong ones; similarity of embeddings instead of words: it did not separate
right from wrong among the withheld statements (area under the curve 0.55 for the statement, 0.77 for its passage, with only four
right ones).
**What this cannot repair.** The model's own draft was right for 16 of the 56 answerable questions of `dev2`. Questions in other
words than the documents ("bunny", "put under") are still declined, although a statement about them was confirmed.
**Checked with a second model.** The first 25 drafts of Granite 4.0 (3B) for `dev2`, all for answerable questions, were right in 12 cases and showed four more
causes: "Dr Quill" and "Dr Nerys Quill" were taken for two people, "Wednesdays" for a name, an inserted clause separated what belongs
together, and an inserted clause of which no source knows anything passed. Corrected, with tests.
The next 45 showed five: a changelog label ("Breaking:") was taken for what the line is about; `10_000` in code was not read as 10,000; a
value was taken from the row of a similar item ("eye gel" for "ear drops"); "but the quote does not say …" was confirmed with the
sentence before it; "How long do they last?" was compared with passages that contain "last".
**Fourth review (a separate agent context).** Of 121 wrong or irrelevant statements about new documents, the corrected code still showed 17
(before this round 18); of 110 right ones it withheld 21 (before 24). It named causes, some of them new in this round, among them a
serious one: a cut-off condition. They were corrected; INDEPENDENT_REVIEW.md lists them, and what was left as it is. The development
results did not change by this (one wrong answer less).
**Threshold rechecked** with drafts of two models: 0.4 instead of 0.35 would remove two wrong answers and cost two right ones and some
answers to yes/no questions. It stays.
**Tests.** 1,377 passed, 2 expected failures (known gaps), Python 3.13.

## 10. Second held-out result (code of commit `f1408d7`)

**Objective.** Grade the held-out set once more, as the protocol says, and measure a second model family.
**Result.** SmolLM2: made-up answers 7 of 40 (first result 9, RC3 30), right answers 7 of 72 (first result 7, RC3 22). Granite 4.0 Micro:
made-up 6 of 24 (RC3 13), right 9 of 48 (RC3 26). The corrections of round two made no difference that can be told from chance, and none at
all for Granite's right answers (the code of the first result gives the same 9).
**What was looked at.** Totals, and how often each kind of reason was given for a withheld draft. Ten kinds share the losses; none has more
than 3 of 18. No held-out question, answer or document was read.
**Experiments with the development questions** (EVALUATION_RESULTS.md, "Tried after the second result"): switching single rules off, lower
thresholds, asking the model itself whether its draft is stated. None gives back right answers without letting more wrong ones through.
**All 239 questions** with SmolLM2 and the unchanged code, afterwards: made-up answers 10 of 77 (RC3 54), right 17 of 138 (RC3 44), handled well 96
(RC3 69). Assisted mode on 60: no difference from RC3 that can be told from chance.
**Decision.** No third round. The held-out set has now been graded twice; tuning further would need new questions, and what was learned from
three collections did not carry over to others. The interface and the README now say that strict mode answers less often.
**Tests** on commit `5b9f345`: 1,377 passed on Python 3.13, 3.12 and 3.11, browser 2, speed 1, live 4 (4 skipped: services not used).
**Second blind reading** for Granite by another separate context: agreement with the rules in 76 of 80 cases; answers with an unsupported statement 18 of 40
(RC3) and 2 of 40 (RC4).

## 11. Check of the reports, and a defect in assisted mode (commit `d6ee9bf`)

**Objective.** Have a separate context compare every number in the reports with the result files.
**Result.** 17 corrections of the reports (INDEPENDENT_REVIEW.md, "Check of the reports against the results"), and one real defect: in assisted mode, the
default, the small model copied source blocks into 11 of 60 answers. The number had been measured since the first run, and nobody had read that row.
**Changed.** After the question stands what to do with the sources. Three wordings were compared on 47 development questions, and with a request for code, which
decided between the last two.
**Measured again.** The 60 held-out questions once more (0 copied blocks), latency, the cost of a chat turn, and the processor time of the check,
all on this commit.
**Tests** on this commit: 1,378 passed on Python 3.13, 3.12 and 3.11, browser 2, speed 1, live 4 (4 skipped: services not used), image healthy.
**Decision.** The rest of the evaluation stays valid: the prompt of strict mode and the check did not change.

## Tests of RC3 that expect something else now

No test was removed. Four were changed because the behaviour changed on purpose:

| Test | RC3 | RC4 | Reason |
|---|---|---|---|
| `test_rc3_batch_jobs.py`, sources of an exported job | in the system message | in front of the question | works better with small models, and text of documents no longer has the authority of the system message |
| `test_rc3_provider_protocols.py`, Ollama without a configured window | no `num_ctx` sent | the window the application assumes | the server cut the prompt to its smaller default without saying so (R4-18) |
| `tests/integration/test_retrieval_eval.py`, form of a keyword query | `"word"` only | also `"beginning"*` | finds other endings of a word |
| `test_worker_protocol.py`, text of a running job | read from the job's row | read from what was sent on | the row keeps only the length, so an answer that is not checked yet cannot be read there |
