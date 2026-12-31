# Web research: a design, not a feature

**In RC8 nothing of this was implemented.** RC9 has built the smallest first step below: [../rc9/WEB_RESEARCH.md](../rc9/WEB_RESEARCH.md). What follows is the design as it was.

**Nothing of this is implemented, and nothing was tried.** It is written down so that a later version can decide. Until then, AIRAG never opens a web page
by itself.

## What it would be for

"Is there something newer than my documents about this?" The answer would come with sources from the web, kept strictly apart from the owner's documents.

## What makes it different from everything so far

1. **A search query is text that leaves the computer.** Today a question goes to one place that was approved for its classification. A query would go to a
   search service, and every opened page tells its operator that somebody at this address reads it.
2. **A web page is written by strangers.** It can contain instructions for the model. Documents of the owner are mostly trusted, pages never.
3. **The server would open addresses that a model or a page names.** That is a way into the home network if it is not closed.

## Rules it would have to keep

| Subject | Rule |
|---|---|
| Off by default | switched on per conversation, by the owner; never in a project that holds `private` or stricter data |
| The query | written by the model, **shown before it is sent**, edited or refused by the user. It counts as `public` only because the user said so |
| Search service | a provider like the others: approved classifications, key by the name of a variable, daily limit, `free_only`, no fallback that was not named |
| Opening pages | only `https`, only public addresses. The name is resolved once and the connection goes to exactly that address. No redirect without the same check, no cookies, no scripts, limits on size and time |
| Who opens them | a small process of its own without access to the database, the keys or the home network, like the sandbox broker today |
| robots.txt and terms | respected; a page that refuses automatic access is shown as a link only |
| What the model sees | text between the same marks as documents, with the same check of claims. A page can never start a tool, a search or an approval |
| Citations | an own kind of source with address, title and date of the visit; the evidence panel shows "from the web" next to every statement |
| Storage | the text used is kept with the answer, so that it can be checked later; it is not added to the index of the project |

## Smallest first step

Search without opening pages: the user approves one query, sees titles, addresses and excerpts, and picks which of them go into the prompt. That needs no
fetcher, no parser and no new process, and shows whether the feature is worth more.

## What would have to be tested

Addresses that point into the home network (also after a redirect, also by a name that changes its address), pages with instructions, very large and endless pages, a query that contains a
passage of a private document, a service that costs money, an answer that mixes both kinds of sources.

## Open questions for the owner

* Which search service, with which terms and which price? None was compared.
* Is a query that the user has to approve each time acceptable, or is the feature then useless to you?
