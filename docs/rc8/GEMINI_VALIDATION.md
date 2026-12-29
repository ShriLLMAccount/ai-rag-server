# Gemini: what is checked, and how to check the rest

**No request with a key was ever sent to Google.** The state of the adapter is: compared with official machine-readable material, tested against
prepared answers, not validated live. This page shows the difference and how the owner closes it.

## What the adapter relies on

| Subject | In AIRAG | Checked against | Tested with prepared answers |
|---|---|---|---|
| Address, version | `generativelanguage.googleapis.com/v1beta`; another base address can be set | description of the interface, revision 20261223 | yes |
| Key | header `x-goog-api-key`, never in the address | package `google-genai` 3.12.0 | yes |
| Models | `models.list` with pages; the list tells the limits and what a model can do | description | yes |
| Answer | `streamGenerateContent?alt=sse`; system text, roles, images inside the request | description, package | yes |
| Ends | `STOP` is complete; `MAX_TOKENS` is "at the length limit"; filters and failures are errors, never complete answers | list in the description | yes |
| Token counts | input, output and thinking, as Google reports them | description | yes |
| Answers in a given form | `responseMimeType` and `responseJsonSchema` | description | yes |
| Tools | described in the text of the request, not with Google's own function calls | – | yes |
| Embeddings | `batchEmbedContents`, at most 100 at a time, with the dimensions that you choose | description | yes |
| Errors | a wrong key comes as status 400; a wait is in `RetryInfo`; a daily limit is told apart from one per minute | description of the error types | yes |

What a description does not show: whether a certain key may use a certain model, the exact wording of errors, how fast it is, and what the limits are today.

## What was found out about terms

The pages of Google were not reachable from the development environment. The following comes from **summaries of a search engine** about the
official pages, 2026-12-29, and has to be read in the original before you rely on it.

| Subject | Summary said | Page |
|---|---|---|
| Free tier | content may be used to improve Google's products | https://ai.google.dev/gemini-api/docs/pricing |
| Paid tier | content is not used for that | the same |
| Limits | per project, not per key; the daily limit starts again at midnight, Pacific time | https://ai.google.dev/gemini-api/docs/rate-limits |
| Numbers of the limits | differ per model and change; AIRAG names none | the same |

AIRAG therefore proposes `public` as the only approved classification, never calls Gemini free, never chooses a model by itself and never changes
to another provider. **Whether a project costs money can only be seen in the account.**

## Validation by the owner

About 20 small requests with invented texts. Take a project without billing.

1. In the application: steps B1 to B7 of the [checklist](OWNER_TEST_CHECKLIST.md#b-gemini-needs-a-key-of-your-own-15-minutes).
2. Or without the application. The first command only lists models. The others send invented sentences and count against your limits.

```bash
read -rs GEMINI_API_KEY && export GEMINI_API_KEY
python scripts/validate_provider.py --kind gemini --locality cloud --api-key-env GEMINI_API_KEY
python scripts/validate_provider.py --kind gemini --locality cloud --api-key-env GEMINI_API_KEY --model MODEL --generate --extended
python scripts/validate_provider.py --kind gemini --locality cloud --api-key-env GEMINI_API_KEY --embed-model EMBEDDING_MODEL
```

| Step in the report | Good | If not |
|---|---|---|
| `authentication` | ok | "authentication failed": wrong or expired key, or the interface is not switched on for the project |
| `model_availability` | ok | choose a name from the list |
| `generation`, `streaming`, `usage_reporting` | ok | "rate limited" with a time: wait. "daily quota exhausted": tomorrow |
| `structured_output`, `tools`, `vision` | depends on the model | the application works without them |
| `cancellation` | ok | – |

Please write the date, the model and the result into `docs/TEST_RESULTS.md` under "live", without the key. If something is refused that should
work, the text of the error is what helps; AIRAG has removed the key from it.

## Known gaps

* Google's own function calls, caching of contexts, files, search and sound are not used.
* Images go inside the request; there is no upload of files.
* If a thinking model uses its whole limit for thinking, there is no answer. AIRAG says so; raise the length of the answer.
* `temperature` is always sent. The description says that newer models ignore it. If a model refuses it, write `"omit_params": ["temperature"]`
  into its settings (*Edit*, *More settings*); the same goes for `top_p`, `stop` and `seed`.
