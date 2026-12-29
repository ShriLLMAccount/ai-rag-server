# RC9 work log

Newest entry last. What was tried and measured, where, and what it showed.

## 2026-12-29 — audit and baseline

The RC8 commit was checked out on the assigned branch and its whole suite run ([BASELINE_AUDIT.md](BASELINE_AUDIT.md)): one failure, a test that depends on the speed of the machine.
OpenRouter's public documentation was read again for prices, limits in the request, the cost of cancelled answers and the question for the cost of an answer. No request to its API was made.

## 2026-12-29 — step 1: costs and connections

* Migration 10: `provider_requests` (a record per request, written before it leaves) and `provider_lists` (the last list of models, so that no question is needed after a restart).
* `providers/costs.py`: records, budgets, reasons to stop. `core/connections.py`: three modes, asked where a request leaves.
* A cloud provider needs a decision about costs, and a key or the confirmation that it needs none.
* `tests/netguard`: no test reaches a real service, and one that tries fails.
* While the tests were written: a service on the Internet that is declared as "another computer of mine" would have escaped both rules. Known services are refused there now, and offline mode looks at the address.

**Shown on the RC8 commit** (the same situations, written for its interface; run in a copy of that commit and not kept, because the new tests need the new parts):

| Situation, with `free_only` where it applies | RC8 | RC9 |
|---|---|---|
| Five requests at once, the first one turns out to cost something | 5 leave | 1 leaves |
| Six answers in a row are cancelled | 6 leave, nothing noted | 3 leave, then it stops |
| The price rises 61 seconds after the list was read | the request leaves | refused |
| A cloud entry about which nobody decided anything | the request leaves | refused |
| An enabled entry without a key | asked for its list by itself | never contacted |

**Whole suite** (development container, Python 3.13): 3,123 passed, 16 skipped, 2 expected failures. Browser walks: 7 passed; one first failed because the new part of the provider form was too wide for the smallest phone, which was corrected.
The setup of 6 older test files now says that their cloud provider may cost money and needs no key; no assertion was changed.
