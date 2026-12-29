# Gemini: what is checked, and how to check the rest

**No request with a key was ever sent to Google.** The state of the adapter is: compared with Google's documentation and its machine-readable
description, tested against prepared answers, not validated live. This page shows the difference and how the owner closes it.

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

## What Google's pages say

Read in the original on 2026-12-29. Pages change; the addresses are given so that you can look again. `ai.google.dev` leads to the same pages.

| Subject | What it says | Page |
|---|---|---|
| Free ("unpaid") quota | Google uses what you send and the answers to improve its products, and people may read it: "Do not submit sensitive, confidential, or personal information" | [terms](https://aistudio.google.com/docs/terms) |
| The same in the EEA, Switzerland and the United Kingdom | there the data rules of the paid service hold for the free quota as well | the same |
| Paid service | content is not used for that; it is kept for a limited time to detect misuse. "Paid" is every request of a project with an active billing account | the same |
| Who may use it | 18 years or older, "for professional or business purposes, not for consumer use", in an available region. Whoever makes a program available **to users** in the EEA, Switzerland or the United Kingdom may use only the paid service for it | the same |
| Limits | per project and not per key; requests per day start again at midnight, Pacific time. The numbers differ per model and are shown in the account; AIRAG names none | [limits](https://aistudio.google.com/docs/rate-limits) |
| New keys | may need up to a minute before they work | [keys](https://aistudio.google.com/docs/api-key) |
| Status 403 | not only a wrong key: also a project that has to be verified for the free tier, or is restricted | [troubleshooting](https://aistudio.google.com/docs/troubleshooting) |
| Status 402 | the prepaid credit is empty; do not try again | [errors](https://aistudio.google.com/docs/api-errors) |
| This interface | `generateContent` is "legacy" but still supported; a newer one, the Interactions API, is recommended. AIRAG uses the former | [overview](https://aistudio.google.com/docs/interactions) |

AIRAG therefore proposes `public` as the only approved classification, never calls Gemini free, never chooses a model by itself and never changes
to another provider. **Whether a project costs money can only be seen in the account.** Whether the terms allow your use is your decision.

### What was changed after reading them

| The page says | AIRAG before | Now |
|---|---|---|
| The limit of an answer counts the thoughts of the model, too, and does not shorten them; thinking is on by default | sent the length that you chose: with a thinking model there could be nothing but thoughts, charged and without an answer | 8192 tokens of room are added for models that think. The list of models says which can; without it the name decides. None for `gemini-2.5-flash-lite`, which thinks only if told to, nor if `thinkingBudget` is 0; a `thinkingBudget` of your own is taken as the room |
| Newer models ignore `temperature` and `topP`, or work best without them, and later ones may refuse them | always sent `temperature` | not sent to models after `gemini-2`. The setting has no effect there |
| An empty credit comes with status 402 and the same word as a limit that passes | "rate limited", and could be tried again | "asks for payment", not repeated |
| Status 403 has several reasons | "authentication failed" with the text only | the reason is shown, for example `FREE_TIER_VERIFICATION_REQUIRED` |
| `gemini-embedding-2` has no `task_type`; the purpose belongs into the text | sent the setting | refused before sending, with the reason; the form offers the prefixes that Google names |

**The room for thoughts means that an answer can have, and cost, more output tokens than the length that you chose, up to 8192 more**: Google has one limit for
both, so a model that thinks little may also write more. The forms say so. To limit it, set `"max_output_tokens"` for the model (*Edit*, *More
settings*): that number is never exceeded. The coding agent looks at its total before each request, so its last request can go beyond the total by this
amount, too.

The same rules hold if Gemini is used through `openai_compatible` with the preset `gemini`. That Google counts the thoughts there in the same way is an
assumption; its page about that interface does not say so.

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
* If a model thinks for longer than the room allows, there is no answer. AIRAG says so. Raise the length of the answer, or let it think less:
  `"generation": {"thinkingConfig": {"thinkingLevel": "LOW"}}` in the settings of the model (Gemini 3 and later).
* If a model refuses a setting, write for example `"omit_params": ["stop"]` into its settings; the same goes for `temperature`, `top_p` and `seed`.
* Google's newer interface is not used. If the present one is ever switched off, AIRAG needs a new adapter.
