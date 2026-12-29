# RC8 security review

> **Corrected by RC9:** where this text says or suggests that nothing can cost money by accident, or that at most one request can, it promises too much. Requests that ran at the
> same time could all cost something, and the cost of a stopped answer was not seen. The description of pull request 8 is right. What applies since RC9: [../rc9/COST_CONTROLS.md](../rc9/COST_CONTROLS.md).

Internal review of the code of this branch, 2026-12-29. It is no audit by an outside party. Six separate review contexts looked at commit
`fb3c3c5`: costs, security, provider interfaces, search, notebooks, interface. Two more looked at the corrected commit `06f17d5`: one at the
server, one at the differences from RC7. A ninth looked only at what these last corrections had changed (`e340919`), a tenth at the changes after
the vendors' documentation had been read (`039f90e`). Everything ran with
invented data on one development machine; no provider account was used.

## What is protected, and how

| Subject | Rule now | Tests |
|---|---|---|
| Keys | An entry holds the name of a variable or a file, never a key. The browser and the server refuse what looks like a key, including Google's form. Error texts of a provider are searched for the key that was sent, and it is cut out before they are stored, shown or logged | `test_rc8_review_providers.py`, `test_rc8_provider_status.py` |
| Key and address belong together | No redirect is followed. An address with a name or password in it is refused. A new address in the form asks whether the key is meant for it | `test_rc8_provider_protocols.py`, `provider_walk.cjs` |
| TLS | A cloud provider needs `https`. Certificates are always checked; there is no switch to turn that off | `test_rc8_review_providers.py` |
| "On this computer" | Only for addresses of this computer (loopback, its own addresses, from a container the host and the services of its own Compose project). Any other address is refused as `local`; an old entry is treated as another computer and loses `local_only` | `test_rc8_review_providers.py` |
| Classification | Checked for the chosen provider, for every fallback, for every document before it is embedded, and again before every part of a long one. Asked once more when each single request leaves, whoever sends it | `test_rc8_embeddings.py`, `test_rc8_review_retrieval.py`, `test_rc8_final_review.py`, `test_rc8_late_review.py` |
| Text of documents to an embedding model elsewhere | Only after the owner of the project agreed to this model at this place and address. Ends with any change, can be taken back | the same |
| Costs | `free_only` checks the provider's own price list, at most ten minutes old, before every request of any kind, embeddings and tests included. No list, no request. At OpenRouter the name must also end in `:free` or be `openrouter/free`. A reported cost stops the provider until somebody has looked, also while the database cannot be written. A paid provider never steps in for a free one | `test_rc8_review_costs.py` |
| Repeating | A request that a cloud provider may already have processed is not repeated. An agent or review run that was interrupted in a cloud step waits for a decision | `test_rc8_review_costs.py`, `test_rc8_official_pages.py` |
| Jobs for notebooks | The file contains the question, the passages and nothing else about the user. It is shown before the download, refused if the classification or approval has changed since, and expires | `test_rc8_batch.py`, `test_rc8_review_costs.py` |
| Results from notebooks | Read as text with limits on size and depth, bound to one job by a digest, imported once. Nothing in them is executed. A result of another model is marked | `test_rc8_batch.py`, `test_rc8_review_notebooks.py` |
| Notebooks | Hand-carried jobs are the default. Worker mode needs a deliberate choice before anything is enrolled or a secret is read. The inference server listens on the notebook's own loopback address only. No code that keeps a session alive | `test_rc3_notebooks.py`, `test_rc8_review_notebooks.py` |
| Downloads of models and programs | Fixed digests or revisions, checked after the download; a wrong file is deleted. Own models need repository, revision and SHA-256 | `test_rc3_runtime.py`, `test_rc8_review_notebooks.py` |
| Answers of a server | Limits on line, body, number of tool calls, models in a list and total time; nesting that would exhaust the stack is an error of that provider only | `test_rc8_review_providers.py` |
| Agent | Unchanged: a plan, a change and a command each need approval; approved commands are not repeated after a restart | tests of RC5 and RC6 |
| Diagnosis | Sends only fixed invented texts, says how many requests, and asks first unless the server is on this computer. It never picks a model at a cloud provider by itself | `test_rc8_provider_status.py`, `provider_walk.cjs` |

## Findings and what became of them

About ninety findings in the first round, some of them the same thing seen from two sides, 34 in the second, 8 in the third and 11 in the fourth (none severe
in these three; five of the eight and about half of the eleven came with the changes before). All of them are corrected or, in one case, written down as a limit; where a test is possible there is one, and the new tests were run against the reviewed commit to see them fail. The ones that mattered most:

| Severity | What was wrong | Since when |
|---|---|---|
| high | A provider with any address could be called "local" and then got `local_only` data | before RC8 |
| high | Consent that was carried over from an older version counted for every address, also for one that was entered later | this branch |
| high | A document whose classification was raised, or whose approval was withdrawn, during an index run was still sent to the end | before RC8 |
| high | An error inside a stream that had already begun was repeated at a cloud provider, which could cost twice | before RC8 |
| high | The test of a cloud provider took the first model of the list, whatever it costs | this branch |
| high | A review run repeated a cloud step after a restart | before RC8 |
| high | `free_only` in the wrong place of a file or request was ignored without a word | before RC8 |
| high | *Add provider* replaced an entry with the same ID | this branch |
| medium | A key in Google's form that was pasted as the name of a variable was accepted and stored | before RC8 |
| medium | An error text that repeats the key was shown | before RC8 |
| medium | A job file could be downloaded after the approval was withdrawn | before RC8 |
| medium | Without `free_only`, a conversation with a free provider could fall back to a paid one that it names | before RC8 |
| medium | `airag try` used a fixed password for its temporary installation | this branch |
| medium | A line without end, or deep nesting, could occupy the server | before RC8 |
| medium | An approval that was withdrawn while a question waited for its turn, or before a repetition, did not count for this question | before RC8 |
| medium | A cost that was reported while the entry was being saved, beside an error, or to `airag try`, did not stop the provider | this branch |
| low | An approval that was withdrawn while the list of models was being fetched (up to 10 seconds) did not count for the request that waited for it | before RC8 |
| low | The stop after a reported cost was lost if the database could not be written at that moment | this branch |
| medium | In a container on the network of the host, the router of the network counted as this computer | this branch |
| medium | On a system that lets programs use foreign addresses (`ip_nonlocal_bind`), every address counted as this computer | this branch |
| medium | A question went to an embedding model elsewhere although no provider was allowed to answer it, and the page said "Nothing was sent" | before RC8; the words are new |

"Before RC8" means that the code of RC7 behaves the same way. The complete list is in the commits "Internal reviews, part 1" to "part 3"
"Final reviews" and "Third review", and in the names of the tests.

## What remains

* **What a provider does with a text cannot be checked from here.** Approvals and prices are based on what the operator read and what the
  provider's list says.
* **A key can belong to a paid project.** Gemini's interface does not say so. Only the account page does.
* **OpenRouter:** the price list is at most ten minutes old. If a free model gets a price within these minutes, one request can cost
  something; the reported cost then stops the provider. See [OPENROUTER_VALIDATION.md](OPENROUTER_VALIDATION.md).
* **A model server on this computer has no password** unless you give it one. In a container installation it listens on Docker's bridge,
  where every container of this computer can reach it.
* **What was sent stays sent.** Taking an agreement back does not delete anything at the provider.
* **Gemini's free quota:** what is sent there may be read by people at Google and used for its products. Google itself writes "Do not submit
  sensitive, confidential, or personal information". That is why the suggestion is `public` only.
* **An administrator can approve anything.** The application asks, it does not forbid.
* The operator of a notebook platform can read everything in the session.
* No outside party has reviewed this version, and nobody has tried to attack a running installation from a network.

Two slips during the reviews, both without a key and without any text:

* A test installation held an entry for Google for a moment. Its automatic check may have sent one request for the public list of models. The
  installation was stopped and the entry deleted.
* A test that was run against an older commit tried to open the list of models at openrouter.ai. The network of the development environment
  refused the connection.

Not a slip, for completeness: when the vendors' documentation was read on 2026-12-29, OpenRouter's public list of models was fetched once on purpose,
without a key, and compared with the rules of `free_only`.
