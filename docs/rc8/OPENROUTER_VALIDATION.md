# OpenRouter: free models only

**No model at OpenRouter was ever asked, and no key was ever used.** On 2026-12-29 its public list of models was read once, without a key, to
compare the rules below with the real thing. Everything else is tested with prepared answers. How the owner checks it for real is at the end.

## The rule

The entry "OpenRouter, free models only" sets `free_only`. Then this holds for **every** request, for chat, agent, reviews, embeddings, tests and
`airag try` alike:

1. The list of models is fetched if it is older than ten minutes. **No list, no request.**
2. The exact name must be in it, with prices for input and output, and **every** price in the entry must be zero, whatever it is for. A missing price
   or something that is not a number does not count as zero.
   At OpenRouter the name must also end in `:free`, or be `openrouter/free`. The price in the list is that of *one* company that serves the model
   ("the top provider"); without the ending, another one that costs money could answer. The ending alone proves nothing either.
3. Of the settings that somebody added to the entry, only harmless ones are sent. Everything that could choose another model or switch on something
   that costs (`models`, `route`, `plugins`, web search and whatever is invented later) is left out.
4. If an answer reports a cost all the same, nothing more is sent until somebody has looked and saved the entry again.
5. No paid provider steps in for a free one, not even if the conversation names it as a fallback.

| Case | What you see |
|---|---|
| Model has a price | refused before sending: "the provider reports a price for it" |
| Model is not in the list | refused: "the provider's list does not contain it" |
| Price zero, but the name does not end in `:free` | refused: "OpenRouter promises that only for names that end in ':free'" |
| No prices, or no list | refused, with the reason |
| Limit reached | "rate limited" with the time to wait; nobody steps in |
| A spending limit that you set for the account or key is used up | "a spending limit of the account (quota) is reached", not "wrong key" |
| A content filter of the account stops the request | "the provider refused the content of the request" |
| A request that is larger than a limit per minute | "rate limited", and not tried again: it would never fit |
| Another model answered than was asked for | the answer names the one that did |
| `free_only` written in the wrong place of a file | the entry is refused instead of accepted without protection |

**With the real list of 2026-12-29** (491 models): 14 names ending in `:free` and `openrouter/free` count as free, and nothing else. Three models
for music have a token price of zero and a price per request; they are refused, as they should be. Nine entries that choose a model by
themselves have the price -1, which means "it depends"; they are refused too. 85 have prices that change with the length or the time of day; if
one of those prices or conditions is not zero, the model does not count as free.

Tests: `test_rc8_official_pages.py`, `test_rc8_review_costs.py`, `test_rc8_review_providers.py`, `test_rc3_provider_protocols.py`.

## What it cannot do

* The list is up to ten minutes old. A model that gets a price within these minutes can cost **one** request; rule 4 stops the second. A key of an
  account without credit closes this gap completely. OpenRouter also lets you set a spending limit for a key.
* AIRAG trusts the list. If OpenRouter charges for something that it lists as free, only the reported cost shows it.
* **No embedding model of OpenRouter works with this entry.** It keeps a list of its own for them, which AIRAG does not read; what is not in the general list is
  refused. Use a local embedding model or Gemini's.
* Requests of other programs with the same key are not seen.

## What OpenRouter's pages say

Read in the original on 2026-12-29, starting at https://openrouter.ai/docs/. Pages change; look again before you rely on it.

| Subject | What it says | Page |
|---|---|---|
| Limits of free models | 20 requests a minute; 50 a day, or 1000 a day once at least 10 credits (dollars) have been bought | [limits](https://openrouter.ai/docs/api_reference/limits) |
| Such a limit in an answer | status 429 without `Retry-After`; the end is in `X-RateLimit-Reset`, in milliseconds since 1970. AIRAG reads it since this comparison | the same |
| Negative balance | status 402, for free models too | the same |
| Who gets the text | the company that runs the model. OpenRouter itself does not keep prompts unless you allow it. Companies that keep or train on prompts are used only if your privacy settings there allow it | [providers](https://openrouter.ai/docs/guides/routing/provider-selection), [FAQ](https://openrouter.ai/docs/faq) |
| Restrict that for each request | `provider: {"data_collection": "deny"}` or `{"zdr": true}` | the same |
| Highest price per request | `provider: {"max_price": …}`: the request is refused if nobody is cheap enough | the same |
| Thinking | counts as output, so a short limit can be used up before the answer starts | [errors](https://openrouter.ai/docs/api_reference/errors-and-debugging) |

`max_price` with zeros could make rule 2 hold on their side as well. It is **not** sent: nobody has seen how it treats free models, and a wrong guess would
refuse all of them. The privacy settings of your account do the same for every program that uses it; look at them before the first question.

Because the text goes to a provider that you do not choose, leave the approval at `public`.

## Validation by the owner

Use a key of an account **without credit**. In the application: steps C1 to C4 of the [checklist](OWNER_TEST_CHECKLIST.md#c-openrouter-free-models-only-needs-a-key-10-minutes).
Without it:

```bash
read -rs OPENROUTER_API_KEY && export OPENROUTER_API_KEY
python scripts/validate_provider.py --kind openai_compatible --locality cloud --base-url https://openrouter.ai/api/v1 \
  --api-key-env OPENROUTER_API_KEY --free-only --model FREE_MODEL --generate
```

Then the same command with a paid model: it must be refused without a request. The activity page of OpenRouter shows whether that is true.
Please write date, model and result into `docs/TEST_RESULTS.md` under "live", without the key.
