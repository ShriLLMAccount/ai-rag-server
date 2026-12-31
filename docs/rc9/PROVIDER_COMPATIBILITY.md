# Providers: what was tried, and how

General rules and presets: [../PROVIDER_COMPATIBILITY.md](../PROVIDER_COMPATIBILITY.md). Setting one up: [../rc8/PROVIDER_SETUP_GUIDE.md](../rc8/PROVIDER_SETUP_GUIDE.md). What a request may cost: [COST_CONTROLS.md](COST_CONTROLS.md).

**No external service has ever been asked by this project.** There is no account and no key for it, and the assignment forbids using the owner's.

| Provider | How it connects | Evidence |
|---|---|---|
| llama.cpp (`llama-server`) | preset `llama_cpp` | **real**: small models on the CPU of the development container, RC4 to RC9 ([EVALUATION_RESULTS.md](EVALUATION_RESULTS.md)) |
| Ollama | kind `ollama` | **real** in RC8 ([../rc8/LOCAL_INFERENCE.md](../rc8/LOCAL_INFERENCE.md)); simulated HTTP in RC9 |
| A server in your own network | any of the two above, *another computer of yours* | loopback and simulated HTTP. **Not tried between two computers** |
| OpenRouter | preset `openrouter` | simulated HTTP, after its documentation (read in RC8 and RC9) |
| Google AI Studio | kind `gemini` | simulated HTTP, after its documentation (read in RC8) |
| **Groq** (new) | preset `groq` | simulated HTTP, after its documentation (read on 2026-12-30), see below |
| **Cloudflare Workers AI** (new, experimental) | preset `cloudflare` | simulated HTTP, after its documentation (read on 2026-12-30), see below |
| vLLM, LM Studio, OpenAI | the same interface | simulated HTTP only |
| Kaggle, Colab | jobs that you carry by hand | generated notebooks, run with simulated hardware |

Neither preset needs a new package or a program in between: both services speak the interface that `openai_compatible` already uses.

## Groq

| What the documentation says | What AIRAG does with it |
|---|---|
| Address `https://api.groq.com/openai/v1`, key as bearer token | the preset |
| `logprobs`, `logit_bias`, `top_logprobs`, `messages[].name`, `n` other than 1 are refused with 400 | AIRAG sends none of them. `logit_bias` could only come from your own settings for a model |
| **An answer in a given form (`response_format` with a schema) cannot be streamed** | AIRAG streams every answer, so it never sends Groq a schema: strict answers, reviews and the coding agent describe the form in words, and check it. Small models keep to it less often then |
| Limits in `x-ratelimit-*` headers; for requests they mean a day, for tokens a minute | shown under *Usage and routing* as the provider's words |
| `retry-after` in seconds, only with 429 | the wait is shown; nobody else steps in unless named |
| Limits differ by plan and model and stand on a page of the account | **no numbers are built in** |
| The list of models gives `context_window` and no prices | the size of the context is taken from it |
| A spending limit of the account can be set on a **paid** plan only. Groq updates it every 10 to 15 minutes, so it can be exceeded; then requests get 400 with `blocked_api_access` | reported as a spending limit, and not repeated |

* **"Only free" cannot be used with it.** Its list of models gives no prices, so nothing can show that a request is free, and AIRAG refuses. Choose *may cost money* only if you accept that AIRAG cannot see the plan of your account.
* An account without a payment method is on the free plan. With the paid plan Groq draws money as soon as the use reaches 1, 10, 100, 500 and 1,000 dollars, and at the end of the month.
* **Your text:** Groq says that it does not keep questions and answers by default, but may log them for up to 30 days to find errors or abuse, and that this can be switched off in the account (*Data Controls*). Its terms were not read:
  approve *public* data only until you have.

## Cloudflare Workers AI

| What the documentation says | What AIRAG does with it |
|---|---|
| `https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1` with `/chat/completions` and `/embeddings` | the preset; the account's ID has to be written into the address, and saving without it is refused |
| names such as `@cf/meta/…` | you enter them: the pages name no list of models at this address. The application says so and works all the same |
| 10,000 Neurons a day are free, counted from 00:00 UTC. After that the free plan refuses (429, code 3036), and the paid plan costs 0.011 dollars for 1,000 | AIRAG does not count Neurons. The refusal is reported as a matter of quota. Nothing shows which plan an account has |
| **The same address passes other names, such as `openai/…`, on to other companies.** That costs credits, and goes through a gateway of the account whose log keeps questions and answers unless you switch it off | **enter only names that begin with `@cf/`.** AIRAG does not refuse the others; a budget and prices limit what they can cost |
| some `@cf/` models are refused on the free plan (403, code 5035) | reported as a matter of quota, not as a wrong key |
| no capacity at the moment: 429, code 3040; a model that is gone: 410, code 5028 | the first is a limit that passes, the second a request that cannot work; both with Cloudflare's words |

* **Your text:** for `@cf/` models Cloudflare says that it keeps neither questions nor answers longer than needed to answer, and does not train with them.
* No infrastructure at Cloudflare is needed or created: no Worker, no gateway.

## Where these facts come from

The pages themselves, read on 2026-12-30 without an account: console.groq.com `/docs/openai`, `/docs/rate-limits`, `/docs/errors`, `/docs/billing-faqs`, `/docs/spend-limits`, `/docs/your-data`, `/docs/structured-outputs`, `/docs/api-reference`;
developers.cloudflare.com `/workers-ai/configuration/open-ai-compatibility`, `/workers-ai/platform/pricing`, `/errors`, `/limits` and `/data-usage`, `/ai-gateway/usage/rest-api`, `/ai-gateway/observability/logging`. The presets were first written from
excerpts of a search engine; the comparison with the pages led to the three rows about the schema, the spending limit and the withdrawn model. **Both services can change this, and neither was ever asked.**
From memory only: the field `x_groq` in which older answers of Groq carried their token counts. The test with it shows that AIRAG understands this form, not that the service uses it.

## A first try with a real account, by you

1. Read the terms, the prices and what happens to your text. Leave the account without a payment method, or set a spending limit in it if the service has one.
2. Add the provider with *public* data only. *Test* asks for the list of models, and with the box ticked for one short answer to an invented text.
3. Compare the costs page with the usage page of the provider.
4. Write down in this file what you saw, with the date.
