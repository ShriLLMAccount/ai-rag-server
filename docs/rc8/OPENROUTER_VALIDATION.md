# OpenRouter: free models only

**No request was ever sent to OpenRouter.** The rules below are tested with prepared answers. How the owner checks them for real is at the end.

## The rule

The entry "OpenRouter, free models only" sets `free_only`. Then this holds for **every** request, for chat, agent, reviews, embeddings, tests and
`airag try` alike:

1. The list of models is fetched if it is older than ten minutes. **No list, no request.**
2. The exact name must be in it, with prices for input and output, and **every** price in the entry must be zero, whatever it is for. A missing price
   or something that is not a number does not count as zero. A name that ends in `:free` proves nothing.
3. Of the settings that somebody added to the entry, only harmless ones are sent. Everything that could choose another model or switch on something
   that costs (`models`, `route`, `plugins`, web search and whatever is invented later) is left out.
4. If an answer reports a cost all the same, nothing more is sent until somebody has looked and saved the entry again.
5. No paid provider steps in for a free one, not even if the conversation names it as a fallback.

| Case | What you see |
|---|---|
| Model has a price | refused before sending: "the provider reports a price for it" |
| Model is not in the list | refused: "the provider's list does not contain it" |
| No prices, or no list | refused, with the reason |
| Limit reached | "rate limited" with the time to wait; nobody steps in |
| Another model answered than was asked for | the answer names the one that did |
| `free_only` written in the wrong place of a file | the entry is refused instead of accepted without protection |

Tests: `test_rc8_review_costs.py`, `test_rc8_review_providers.py`, `test_rc3_provider_protocols.py`.

## What it cannot do

* The list is up to ten minutes old. A model that gets a price within these minutes can cost **one** request; rule 4 stops the second. A key of an
  account without credit closes this gap completely, and so does a limit of 0 for the key, if OpenRouter offers one.
* AIRAG trusts the list. If OpenRouter charges for something that it lists as free, only the reported cost shows it.
* Embedding models that are not in the general list are refused.
* Requests of other programs with the same key are not seen.

## What was found out about terms

OpenRouter's pages were not reachable from the development environment. The names of the fields were compared with the official Python package
`openrouter` 1.3.337. The following comes from **summaries of a search engine** about the official pages, 2026-12-29; read the original.

| Subject | Summary said | Page |
|---|---|---|
| Limits of free models | 20 per minute; 50 per day, 1000 after buying credit for at least 10 dollars; failed ones count too | https://openrouter.ai/docs/faq, https://openrouter.ai/pricing |
| Negative balance | blocks free models too, status 402 | the same |
| Who gets the text | the provider behind the model; some train with it. An account setting and a field of the request (`data_collection`, `zdr`) restrict that | https://openrouter.ai/docs/guides/routing/provider-selection |
| Highest price per request | a field `max_price` exists in the routing settings | the same |

`max_price` with zeros could make rule 2 hold on their side as well. It is **not** sent: nobody has seen how it treats free models, and a wrong guess would
refuse all of them.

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
