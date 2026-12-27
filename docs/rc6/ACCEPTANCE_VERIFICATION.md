# Acceptance tests and evidence

Implemented in `author.py`, `acceptance.py`, `examples.py`, `evidence.py`, `diagnosis.py`.

## Tests from the task, before the change

1. The application turns literal examples of the task into tests (`discounted(200, 10)` returns `180`). No model is asked.
2. In the strategies *standard* and *thorough* a model writes further tests in a request of its own. It gets the task with its keys and the original
   code. It gets no plan and no change, because there is none yet. Another model can be chosen for this role ("Tests from the task").
3. The answer is checked: Python that can be read, a test function that names its requirement, no test without an assertion, no copy of an example, no file outside of the
   test directory.
4. You see each test next to the words of the task that it checks. Values that do not appear in the task are marked: the author worked them out.
5. The approved tests run **without** the change.

The author of the change is told neither that these tests exist nor what is in them, until one fails. They are not in the list of files, not in search results
and not in counts of failures. They are protected: a change that touches one is refused, unless you approve a corrected test.

## What counts as evidence

| For | Verified if | Otherwise |
|---|---|---|
| behaviour, speed | a test for it failed without the change, passes with it, and contains what the point names (values, names, exceptions) | test passes in both cases, or its file could not be loaded before: "shows nothing". Something named is in no test: "please look at it". No test: "not verified" |
| what has to stay as it is | its own test passes before and after, or a test of the project that uses the named function passed before and still passes | "please look at it" if nobody can tell whether a test looks at it; failed, if a test that passed before no longer passes |
| a test that you named | it passes | failed |
| new tests are asked for | new test functions exist and pass | if the task *is* to write tests: "please look at it" |
| "do not change `x`", "only change `a.py`", "no new dependency" | compared with the original files | failed, or "please look at it" if the sentence cannot be looked up |
| documentation | never by itself | "please look at it", or failed if no document was changed |
| "add a function `x`" without further behaviour | tests of other points use it and failed without the change | "no test of its own" |

A test that is skipped or that the output does not name is not evidence. Neither is any statement of a model: the strategy *thorough* has a model look at points without
a test and shows its answer as an opinion, without changing the state.

**Currentness.** Each result is stored with a fingerprint of all files of the working copy and with the revision of the wording. If either differs, the result no longer
counts. A confirmation by you is bound to the files in the same way.

## If an approved test fails

`diagnosis.py` reads the output without a model: something that worked is broken, a name is missing, a call does not fit, a wrong value, the mistake is in the test
itself, too slow, something is missing in the sandbox. This selects the next action.

* The test cannot work with any program (a fixture that does not exist): it is corrected, with your approval.
* Before the change, a test calls the *present* program in a way that it does not support: it creates something without its values, or passes a text where the program works with
  an object. It is compared with the task and the definition once. If it stays as it is, or the corrected version has the same fault, you are asked to leave it out. Otherwise the
  change would be bent to fit it. Its requirement then does not count as verified, whatever other tests show, and the result says so. You can refuse; then the test stays, and you are not asked again. If the task
  itself names the missing value or the kind of thing (a plain number, a string), nothing is left out.
* **A test from the task fails after the change: first it is checked who is wrong** (`arbiter.py`). A model wrote the test, too, and in our recordings with a real model most of the failing ones were wrong
  themselves. The model gets the task, the program as it was and the test up to the failing line, and is asked only which value belongs there. It sees neither what the test expects nor
  what the program returned; a model that is asked "who is wrong?" blames the program even against its own calculation. The names of tests and of cases, comments and constants with the
  value are left out as well, because they can give it away. The application compares:
    * The test's expectation is confirmed: the program is corrected.
    * The program's value is confirmed: the corrected test is proposed to you, with both values.
    * Neither, or the task does not say it: you are asked to leave the test out. Its requirement is then at most "please look at it", whatever other tests show.
    * If the value cannot be hidden (a helper function compares, or the test works with the value), the author of the tests compares the test with the task, without seeing the change. That
      holds for the line at which the test failed.
    * An answer that cannot be read is asked for once more, then the question stays open. If nobody can confirm a test, the correction is told so ("do not bend the program for it"), and
      if the test passes later, its requirement is still at most "please look at it".
  Each answer holds for **one assertion with one set of data**, not for the whole test. A test that gets past the confirmed line and fails at the next one is asked about anew, up to three
  corrected values for a test and twelve failing cases at once. If a loop fails and the output does not say in which pass, each pass is a question of its own. If a test has confirmed and
  doubtful cases, the program is corrected for the confirmed ones first; then you are asked about the rest.
  In each case you decide. If you keep the test, the program is corrected, and your reason is passed on. Tests that you wrote, edited or kept, and examples that the application took over from the task word for word, are never doubted by a model. If the author of the change
  says that such a test is wrong, you decide whether it stays, once.
  Nothing is asked as long as the change breaks a test of the project or crashes by itself.
* **A correction must bring something.** If more fails than before, or it breaks a test of the project, or the same tests from the task still fail, it is taken back. If nothing but tests from the task is left, you are asked whether to
  leave them out, instead of bending the program further.
* **The model says that something is missing in the task:** that becomes a question to you. It is not pressed for a test or a change, because it would invent a value.
* The sandbox lacks something: the run stops and says what, because no change of the project can help.

## Completion

The level follows from the required points; the number of passed tests alone never decides.

| Level | When |
|---|---|
| `verified` | every required point is verified or confirmed by you; the sentence says which of both, and mentions optional and waived points |
| `look` | everything that can be tested is verified; documentation and similar points need your eyes, or something optional failed |
| `partial` | some points are not verified, were not started or left out |
| `unverified` | nothing is verified, or the project has no test at all |
| `failed` | a point is contradicted, or the tests do not pass |
| `empty` | nothing was changed |

Below it are five separate facts: changed in the working copy; tests pass; every requirement verified; accepted by you; written into the project. The report also says whether the tests
and the change come from one model, from related models or from different ones: a misunderstanding that one model has in both is not noticed by its test.
Accepting a result with the level `failed` needs an explicit confirmation.

## Limits

* Tests before the change exist for Python only. In other projects the evidence comes from existing and new tests of the project.
* A test shows what it looks at. A wrong expected value that you approve is evidence for the wrong thing; that is why values that are not in the task are marked.
* How often "verified" was wrong with real models is measured in [CODING_EVALUATION.md](CODING_EVALUATION.md).
