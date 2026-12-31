# Who is asked, and what is known about limits

Admin → **Usage and routing** answers three questions: who would be asked now and why not the others, what was sent, and what is known about limits.
Code → **Settings** of a project says with which provider its conversations begin.

## Who is asked first

A conversation always shows its provider. A new one begins with the first of these that may receive the data:

1. for work on code: the project's own choice for code, if it has one;
2. the project's provider for conversations;
3. the provider that you used last;
4. a provider that cannot cost money: one of your own servers, else the simulated one.

A provider that may cost money is never chosen by step 4. The coding agent, reviews and evaluations name their models in their own forms; the project's choice is only filled in as a suggestion.

## When another one steps in

Only a provider that is **named as a fallback**, in the project or in the conversation. The project's fallbacks are copied into a new conversation, where they can be seen and changed.

| Situation | What happens |
|---|---|
| The first one could not be reached, was busy, refused the key, … and no word of the answer has arrived | the next named one is asked |
| A part of the answer is there | the answer is *interrupted*; nobody else goes on with it |
| Nobody knows whether the provider has worked on the request (it broke off, no answer in time, error 500, 502 or 504) | nobody is asked by itself: not the same provider, and since RC9 not the named fallback either. The message says so, and you can ask again with one click. A running task stops and leaves the decision to you |
| The model returned an empty answer, for example because it used up its limit with thinking | the same as if nobody knows: it has worked, and a cloud provider may charge for it |
| The question and the instructions do not fit into the window of a model (at least 300 tokens for the answer included) | nothing is sent there; the next named provider is used if it fits there, otherwise the question is refused and stays in the input field |
| No model is chosen for a cloud provider | it is not asked: the provider would choose one itself, at its price |
| A question waits for a worker, and the approval of the provider is withdrawn meanwhile | no worker gets it any more |
| The same, but the provider is a server on this computer | the named fallback is asked: your own server cannot charge, and what it did leaves no trace |
| The fallback may not receive the class of data | it is not asked. A class is never lowered |
| The first one is allowed only for free, the fallback may cost money | it is not asked |
| The prompt is too long for a model | a shorter prompt is made, and the answer shows what was left out. No other model is taken. Without room for the instructions and the question, nothing is sent |
| No fallback is named | the answer fails and says why |

Every candidate is checked for itself: switched on, approved for the data, settings usable, connection allowed, decision about costs, not stopped by a reported cost, key there, daily limit, not failing at present. The same checks run
**again directly before each request**, so an approval that is taken away while a question waits counts.

The page uses the same functions as the real choice (`ProviderRegistry.explain` calls `route` and `eligibility`), and a test compares the two for 144 combinations. It sends nothing.

`GET /api/routing?classification=…&project_id=…&use=chat|code` gives the same to a program, for every signed-in user.

## Limits: who says so

| Source | Shown as | Where it comes from |
|---|---|---|
| The provider | *said by the provider, time* | the headers `x-ratelimit-limit-…`, `-remaining-…` and `-reset-…` of its last answer; for OpenRouter also the limit of the key, when you press *Ask the provider now* |
| You | *set by you, counted here* | `daily_request_limit`, `daily_budget_usd`, `monthly_budget_usd` |
| This application | *Sent today*, *The last 14 days* | its own count. Other programs with the same account are not in it |
| An estimate | on the page *Costs and connections* | tokens times the price from a list |
| Nobody | **unknown** | not the same as unlimited |

No limit of any provider is written into the program. What a provider said is kept in memory only, and forgotten when its count begins anew, after an hour if it did not say when, and after a restart.
A provider's headers do not name the period; the documentation of Groq says that its requests are counted per day and its tokens per minute. AIRAG repeats only what the header says.

## What failed

The last 1,000 failures are kept: time, provider, model, kind of failure, and whether the provider may have worked on the request. Never what was asked, and not what the provider wrote (table `provider_failures`, migration 0016).

## What is not there

* No choice by price, speed or quality, and no automatic use of a model with a longer context: a provider is asked because somebody named it.
* No reservation of a provider's quota. Two installations with one account do not know of each other.
* The time per kind of work (conversation, review, …) is only known for providers outside, on the costs page.
