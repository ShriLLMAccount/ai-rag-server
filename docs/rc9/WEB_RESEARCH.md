# RC9: optional web research

Off by default. A person approves each question word for word, a search service answers with excerpts, a person chooses the excerpts, and the answer names them as sources of their own kind. The design of RC8
([../rc8/WEB_RESEARCH_DESIGN.md](../rc8/WEB_RESEARCH_DESIGN.md)) proposed this smallest step; opening pages is still **not** part of AIRAG.

## State of the evidence

| Part | State |
|---|---|
| The way from the question to the cited answer | implemented; tested with an imitation of a wiki inside the test process, a scripted model, and a real browser (`tests/integration/test_rc9_research.py`, `tests/e2e/research_walk.cjs`, scenario `research-provenance`) |
| Excerpts entered by hand | implemented and tested; needs no service and no connection |
| Wikipedia and other wikis (`mediawiki`) | adapter written after the documentation. **Never tried with a real wiki** |
| Tavily (`tavily`) | adapter written after the documentation. **Never tried with the real service** |
| Quality: does an answer get better? | **not measured** |

## How it works

1. An administrator adds a search service (**Admin → Providers → Web search**). None is there by default.
2. In a conversation, **From the web** opens the dialog. *Allow it in this conversation* switches it on (`web_research`, off by default).
3. You write a question, or let the model of the conversation propose one. The proposal is only text in a field.
4. *Show what would be sent* shows the host, the question, and on request the whole request with its headers (the key is named, not shown). Nothing has left yet.
5. *Approve and send* sends exactly that. The approval holds for this service, address, question and number of results, for 15 minutes and for one request. After any change, and for a second request, it has to be shown again.
6. Titles, addresses and excerpts appear. **No model has seen them.** You mark what the model may see; it goes along with your next question only.
7. The answer cites them (`[1]`). Under *Sources and evidence* each has the mark **web**, a link, the service, when it was found and the date that the service gives. Statements are compared with the excerpts as they are with documents.
   Exports contain the address and the date.

By hand: *Enter an excerpt yourself* takes a title, an address, a date and text that you copied. This works in every conversation, also in private ones and in offline mode.

## Rules that the server enforces

| Rule | How |
|---|---|
| Only public information | the strictest class of the conversation, its project, its files and everything that earlier answers were based on must be `public`; checked for the preview and again when the request is about to leave |
| Nothing hidden leaves | one request for one approval; a question that looks like it contains a key is refused; an e-mail address, a telephone number, an address of the home network or a path is pointed out |
| No other service instead | a failed or limited service is reported. There is no fallback |
| No costs without a word | a service with an account is asked only after an administrator has confirmed that the account cannot be charged. **AIRAG cannot check that**; it is a promise of the person who looked at the plan |
| Limits | questions a day (default 30, counted before sending, failed ones too), seconds to wait (default 15), one question at a time for each service, a pause when the service asks for one |
| Uncertain requests | a timeout, a broken connection or a stop of the server in between is shown as *not known whether it was carried out*. Nothing is sent again by itself |
| One address | `https` only, a public name without a password; no redirect is followed; answers above 1 MB are not read; no cookies |
| No pages are opened | neither by the search nor by the model, nor because an excerpt says so. Links open in the browser of the person who clicks, without telling the page where from |
| Text of strangers | markup removed, put between the same marks as documents, with the instruction not to follow anything in it. It cannot start a tool, a search or an approval |
| Kept apart | stored with the conversation and deleted with it; a copy of the shown text stays with the answer. Never in the index, never in the memory of a project |
| Strict answers | refuse web excerpts, because they promise to come from your documents only |
| Offline mode | stops the search services, also a question that is already waiting |

What an administrator does is in the audit log; of a question, the log says which service was asked and with what result, not its words. The words are in the conversation (and so in its backups).

## Which service?

No service was found that searches the whole web, is free, and can be shown from outside to be unable to charge. Therefore none is preset.

| Service | What was found (excerpts of a web search on 2026-12-30; the pages were not opened) | Not verified |
|---|---|---|
| Wikipedia and other MediaWiki wikis | search through `action=query&list=search`, up to 500 results, no key. Programs must name themselves with a contact; Wikimedia limits the rate ([API:Search](https://www.mediawiki.org/wiki/API:Search), [API:Etiquette](https://www.mediawiki.org/wiki/API:Etiquette), [access policy](https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy)) | whether a self-hosted program that says nothing about its owner is let through |
| Tavily | 1,000 credits a month without a credit card; a basic search takes one; "you will not be charged unless you turn on pay-as-you-go" ([credits](https://docs.tavily.com/documentation/api-credits), [billing](https://help.tavily.com/articles/8298987937-billing-credits-usage-limits)) | the terms for storing results; the exact answer when the credits are used up |
| Brave Search | needs a credit card; the plan without one has ended ([pricing](https://api-dashboard.search.brave.com/documentation/pricing)) | – ; no adapter was written |

Search engines without a documented interface are not asked: reading their result pages would break their terms.

**Before you use one:** read its terms yourself, look at the plan of the account, and begin with a limit of a few questions a day. For Wikipedia, enter a page or an address for the contact, if you agree that it is sent with every question.

## For developers

`backend/airag/research/engines.py` (one class for each interface: what leaves, how the answer is read), `service.py` (rules, the only place that opens a connection), `api/routes_research.py`, `core/prompt.py` (`_web_text`),
`frontend/static/js/research.js`, migration 17. A new service is one class with `outgoing()` and `read()`. The search services are not in the list of model providers, because approvals for classes of data, models and fallbacks mean nothing for them.

## What is missing on purpose

* Opening pages, following links, searching by itself. It needs a separate process without access to the database and the home network (the design of RC8).
* Searching for private conversations.
* A judgement whether a page is trustworthy.
