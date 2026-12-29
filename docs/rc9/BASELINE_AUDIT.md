# Audit of RC8, the baseline of RC9

Baseline: branch `claude/funny-knuth-efkleq`, commit `a2778e1c2ae1a0524bec107c8b2054464c0174dd` (`0.1.0rc8`, database schema 9), draft pull request 8. Read: the whole provider layer, chat, retrieval,
reviews, agent memory, API, command line, configuration, browser code, migrations and the RC8 documents. The state of every feature is in [FEATURE_MATRIX.md](FEATURE_MATRIX.md).

## Checks of the baseline (2026-12-29, development container, x86-64, 4 cores, Python 3.13, Docker available)

| Check | Result |
|---|---|
| Unit, integration, security, performance and live tests, without the browser | 3,080 passed, **1 failed**, 16 skipped, 2 expected failures |
| The failure | `test_rc8_trial.py::test_a_trial_that_is_ended_from_outside_cleans_up_and_counts[2]`: the test sends the signal after a fixed output line; the trial had finished before that. A fault of the test (it depends on speed), not of the application. Corrected in RC9 |
| The two expected failures | `test_grounding_rc5.py`: a word that is a name and a measure; a relative amount in other words. Known since RC5 |
| Skipped | no `shellcheck` here (CI has it), 13 live tests without a configured server |
| GitHub Actions on the baseline commit | as reported in pull request 8: all jobs passed |

## Priority 0: money and connections

| Finding | Where | Consequence |
|---|---|---|
| Every check of `free_only` looks at what is known before the request, and nothing holds back a second request while the first is on its way | `openai_compatible._check_free` | five requests at once: all five leave before the first cost arrives |
| The daily limit is read and counted in two steps | `registry._count` | exact only within one process |
| A cancelled answer has no usage; the application noted nothing | `_chat`, `reported_cost` | unknown cost looked like zero |
| `reported_cost` returned 0 both for "costs nothing" and for "says nothing" | `base.py` | the same |
| Price list up to ten minutes old | `LIST_MAX_AGE_S` | a raised price was not seen |
| A paid model could be used without any decision, if `free_only` was not set | registry | the interface showed a hint, nothing more |
| Nothing is kept about single requests; a restart forgets what was on its way | `provider_usage` has numbers per day only | no record to compare with a bill |
| Enabled entries are asked for their model list every two minutes, those without a key too | `start_background_health` | the two unintended connections, see [RC8_FOLLOWUP.md](RC8_FOLLOWUP.md) |
| No central switch for connections to the outside | – | each provider had to be disabled by hand |
| The tests could reach real services | `tests/conftest.py` | the second unintended connection |
| `docs/rc8/PULL_REQUEST_DRAFT.md`: "Nothing costs money by accident"; "one" request can cost | documents | stronger than what the program can do |

## What was missing for daily work

**Conversations.** No pinning; no search in the text of conversations; no way to change a question and ask again; asking again deleted the old answer; deleting a message in the middle left answers to a question that was gone;
a conversation could not be moved to a project; a draft was lost with the page; no formulas; no preview of attachments; the default model of a project existed in the API only; nothing said whether an answer came from
documents or from the model's memory; the memory of a project was used by the coding agent only.

**Editor.** No find and replace, no resizable parts, no side-by-side comparison, no questions about selected lines, no changes of a commit, branch not visible.

**Reviews.** A finding had no place for expected behaviour, reproduction or a proposed test; duplicates were joined only if title and place were equal; nothing told that two reviewers were the same model;
`max_cost_usd` was accepted and ignored; workflows are written as JSON.

**Overview.** No page with everything that runs or waits; no evaluation in the application (only scripts); no research with outside sources; no reranking; usage only as today's numbers per provider.

**Documents of the program.** `providers/ollama.py` said that the adapter had never met a real server; RC8 had used one.
