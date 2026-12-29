# What RC8 left open, and what became of it

## The two unintended connections

Pull request 8 reports two, both on 2026-12-29, during internal reviews by AI tools. No key, text or cost was involved in either.

| | What happened | What would happen in RC9 |
|---|---|---|
| Google | A reviewer saved a Gemini entry without a key in a test installation. AIRAG asks every enabled entry for its list of models by itself, so it may have asked Google. Whether the request arrived is not known | An entry of a cloud service without a key is never contacted, for any purpose, until somebody confirms that the service needs none. Nothing outside is asked by itself at all, unless the entry says `background_checks` |
| OpenRouter | A reviewer ran a test against an older commit. Its entry had `free_only` in the wrong place, which that commit ignored. The network of the development environment refused the connection | The same two rules. In addition the tests cannot do it any more: `tests/netguard` refuses every connection that is not to this computer, before the name is looked up, in the test process and in every Python process that it starts; the browser cannot resolve names; and a test in which it is tried **fails** |

Both are tests now: `test_an_entry_without_a_key_is_never_asked_for_its_list` (three kinds of providers), `test_a_provider_outside_is_not_asked_by_itself_although_it_could_be`,
`test_the_guard_of_the_tests_stops_and_reports`.

## The limits of `free_only` that pull request 8 lists

| Limit | RC9 |
|---|---|
| Requests at the same time all go through | One request of an account at a time, across entries, purposes and processes |
| The cost of a stopped answer is never seen | Recorded as unknown; asked for afterwards at OpenRouter; three unknown ones stop the provider |
| The price can be ten minutes old | 60 seconds, checked when it is the turn of the request; OpenRouter gets the limit in the request too |
| Gemini cannot be protected | Still so. `free_only` refuses it; `may_cost` has to be chosen knowingly |
| Costs were only known in passing | A record per request, budgets, an overview |
| The word of the provider is all there is | **Still so.** See "What nobody can promise here" in [COST_CONTROLS.md](COST_CONTROLS.md) |

## Text that promised too much

`docs/rc8/PULL_REQUEST_DRAFT.md` and the RC8 security review were corrected with a note at the top; the documents of RC8 are otherwise left as they were written.
