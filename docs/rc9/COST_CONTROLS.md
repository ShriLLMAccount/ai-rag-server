# Costs and connections

What AIRAG does so that requests do not cost money unexpectedly, what it cannot do, and how to stop every connection to the outside.

## What nobody can promise here

**AIRAG cannot guarantee that no money is spent.** Only the provider knows what it charges. AIRAG sees price lists, and what a provider reports about a request. Both can be late or wrong.
The only protections that hold in every case are at the provider: an account without credit, a project without billing, or a spending limit there. Everything below lowers the risk.

## The decision that every cloud provider needs

Nothing is sent to a cloud provider before an administrator has chosen one of these (Admin → Providers → Edit, or the configuration file):

| Choice | Setting | What AIRAG does |
|---|---|---|
| Only what is listed as free | `free_only = true` | refuses every model that the provider's own list, not older than **60 seconds**, does not give as free; sends **one request of an account at a time**; stops after a reported cost, or after three requests of unknown cost |
| Requests may cost money | `may_cost = true` | sends them; refuses those that could exceed a budget, if you set one |
| nothing chosen | – | sends no text, and says so ("Decide about costs"). *Check* and *Test* still ask for the list of models, with the key, when somebody presses them |

Entries from RC8 with `free_only` go on as before. **Entries from RC8 without it are "nothing chosen"**: choose once after the upgrade.
Models on this computer or in your own network, and jobs that you carry by hand, need no decision. AIRAG assumes that a server that you run yourself does not charge you.

## Six words for what a request has cost

| Word | Meaning |
|---|---|
| free, says the provider | *confirmed zero*: the complete answer came with a cost of zero |
| free, says its price list | *advertised zero*: the list gives zero, and the answer said nothing about cost |
| estimated | counted tokens times the price from the list, or from you (`prices`) |
| reported | the provider said what the request cost |
| on the way | *reserved*: the request has left. What it is expected to cost, if the answer is as long as allowed, is held against the budget |
| **unknown** | the answer was cancelled or cut off, or came without a number of tokens for the question or for the answer, or named a cost that cannot be read, or no price is known. **Never shown or added up as zero.** In a budget it counts with what was held for it |

Admin → *Costs and connections* shows them for today, for the month, and for the last requests, with the purpose (conversation, review, coding agent, documents, test, evaluation, research). Only numbers are kept.

## How it works

1. **The record is written before the request leaves**, in one transaction of the database (`provider_requests`). So requests that begin at the same moment know of each other, also those of a command beside the server.
   If the record cannot be written (a full disk), nothing is sent. The HTTP client itself refuses a request without a record: a new part of the program cannot forget it.
2. **One at a time.** With `free_only`, the next request of the same account waits until it is known what the one before has cost, however long that answer takes. The same account means: the same host, and the same **name** of the variable with the key, also under another entry. AIRAG does not compare the values of keys. The price is looked up again when it is its turn.
3. **A cancelled answer** has no cost in it. OpenRouter tells it afterwards; AIRAG asks for it before the next request (`GET /generation`). Until then, and at every other provider, it is unknown.
4. **After a restart**, whatever was on its way is unknown.
5. **OpenRouter gets the limit too**: with `free_only`, every request says `max_price` zero, and with a budget or a limit the price that was counted on. Its documentation says that this "prevents your request from running when no endpoint is within your price limits".
6. **Budgets** (`daily_budget_usd`, `monthly_budget_usd`) stop requests of the entry that has them, and count what all entries with the same account have used. Set them in every entry of an account. Without a known price, or with a list
   that cannot be fetched, nothing is sent against a budget. The size of a prompt is estimated high, but it is an estimate: a budget can be exceeded by a little.
7. **A stop ends only when you say so**: *I have looked at my account*, under Costs. Saving an entry, or adding another one with the same key, changes nothing about it (in RC8 it did).
8. **Your own prices** (`prices`) replace those of the list, also if they are lower. If they are too low, the budget counts too little.
9. **A key of your own at another company** (OpenRouter calls it BYOK): the cost of the answer is only the fee of OpenRouter. AIRAG adds what the other company charges, if the answer says it, and calls the cost unknown if not.

No fallback begins by itself, and none is allowed because the first provider was: every destination is checked again, with its own rule, right before the request. If the provider that was chosen does not exist any more, nothing that may cost
money takes its place. A request that still waits when a provider is switched off or deleted is not sent.

### What is left

* Between the price list and the answer a price can change. The limit in the request closes that gap at OpenRouter, if it works as documented. This was **not tried with the real service**.
* The first request that turns out to cost something has already cost it. With `free_only` it is one request, not several.
* Gemini tells neither prices nor whether billing is on. `free_only` therefore refuses every Gemini model. Use `may_cost`, and a key of a project without billing.
* AIRAG counts only its own requests. Another program with the same key is not seen. A second installation is not seen either.
* A provider that reports zero and charges all the same cannot be recognised.
* A server that you declare as your own (`private_remote`) needs no decision about costs, also if its address is a public one: AIRAG believes you that it is yours. The well-known services cannot be declared like that.

## Which connections AIRAG opens

Nothing outside your network is contacted by itself. In RC8, an enabled entry of a cloud provider was asked for its list of models every two minutes.

| When | RC8 | RC9 |
|---|---|---|
| Entry names no key | asked at once and every two minutes | **never contacted**, for any purpose, until you confirm that the service needs none (`keyless = true`) |
| Entry names a key that has no value | not contacted | not contacted |
| Entry is complete, nobody uses it | asked every two minutes | contacted when somebody asks, tests or checks. Every two minutes only with `background_checks = true` |
| Model server on this computer or in your network | asked every two minutes | the same; `background_checks = false` ends it |
| `check-config`, `preflight`, `status`, `diagnostics`, `upgrade` | nobody | nobody (checked by a test) |

## Offline mode

Admin → *Costs and connections*, `airag connections own_network`, or `AIRAG_CONNECTIONS=own_network`. The stricter of the configuration and the interface applies. It holds from the next request on; an answer that is on its way is not called back.

| Operation | Offline (`own_network`) | Strictly offline (`this_computer`) |
|---|---|---|
| Answers from a cloud provider | stopped | stopped |
| Embeddings from a cloud provider | stopped | stopped |
| Lists of models, prices, tests and checks of a cloud provider | stopped | stopped |
| Web research with a search service | stopped | stopped |
| Jobs for connected notebook workers | stopped, also those that wait | stopped |
| git clone and push | stopped before the name is looked up | stopped |
| Commands in the sandbox with network access, if the owner allowed any | stopped | stopped |
| Model servers on another computer of yours | goes on | stopped |
| Model servers on this computer | goes on | goes on |
| Keyword search, documents, projects, editing, tests in the sandbox, backups | goes on | goes on |
| Job files that you carry to a notebook yourself, and their results | goes on | goes on |
| Telemetry, update checks | do not exist, in no mode | do not exist |

A restore of an older backup does not switch offline mode off, and the requests since that backup still count in the budgets and daily limits. If the application cannot know what was used since, for example on another machine, it stays in the own network until `airag reconcile --confirm` ([backup and recovery](../rc7/BACKUP_AND_RECOVERY.md)).
The page of the index and the choice of the embedding model say so when offline mode, a missing decision about costs or a stopped account keeps questions from the embedding model: then only words are searched.

The switch is about the application. It is no firewall: the operating system, Docker and your browser are not affected. *Own network* means a provider that you have declared as another computer of yours (`private_remote`). Well-known services cannot be declared like that, and in offline mode AIRAG looks up the address before every request and refuses a public one.

## Settings

| Key of a provider | Meaning |
|---|---|
| `free_only`, `may_cost` | the decision, see above; both together are refused |
| `keyless` | this cloud service needs no key; without it, an entry without a key is never contacted |
| `background_checks` | ask for the list of models every two minutes, also when nobody uses it. Default: only for your own servers |
| `daily_budget_usd`, `monthly_budget_usd` | with `may_cost`; days and months begin at 00:00 UTC |
| `prices` | `{"model": {"prompt": 0.5, "completion": 1.5}}`, US dollars per million tokens, if the provider lists none |
| `unknown_cost_limit` | with `free_only`: how many requests of unknown cost stop it (default 3) |
| `daily_request_limit` | as in RC8, now also exact for requests at the same time |

## Evidence

`tests/integration/test_rc9_costs.py`, `tests/integration/test_rc9_connections.py`, `tests/integration/test_rc9_review_costs.py`: simulated servers inside the test, with the order of events fixed. No request to a real provider was made during the development of RC9.

## Limit of one piece of work

Every record says what the request belonged to (`ref`: a review, a run of the agent, a conversation). A review can have a limit of its own (`max_cost_usd`). It is checked in the same transaction that writes the
record: what is spent, estimated or held for the review, plus what the next request is expected to cost at most, must stay within it. An evaluation has such a limit too; it covers the embeddings of its documents and questions. Without a known price nothing is sent. See [MULTI_MODEL_REVIEW.md](MULTI_MODEL_REVIEW.md).
