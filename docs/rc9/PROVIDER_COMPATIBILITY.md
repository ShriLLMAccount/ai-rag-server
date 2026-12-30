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
| **Groq** (new) | preset `groq` | simulated HTTP, after excerpts of its documentation, see below |
| **Cloudflare Workers AI** (new, experimental) | preset `cloudflare` | simulated HTTP, after excerpts of its documentation, see below |
| vLLM, LM Studio, OpenAI | the same interface | simulated HTTP only |
| Kaggle, Colab | jobs that you carry by hand | generated notebooks, run with simulated hardware |

Neither preset needs a new package or a program in between: both services speak the interface that `openai_compatible` already uses.

## Groq

| What the documentation says | What AIRAG does with it |
|---|---|
| Address `https://api.groq.com/openai/v1`, key as bearer token | the preset |
| `logprobs`, `logit_bias`, `top_logprobs`, `messages[].name`, `n` other than 1 are refused with 400 | AIRAG sends none of them. `logit_bias` could only come from your own settings for a model |
| Limits in `x-ratelimit-*` headers; for requests they mean a day, for tokens a minute | shown under *Usage and routing* as the provider's words |
| `retry-after` in seconds, only with 429 | the wait is shown; nobody else steps in unless named |
| Limits differ by plan and model and stand on a page of the account | **no numbers are built in** |

* **"Only free" cannot be used with it.** Its list of models gives no prices (as far as the excerpts show), so nothing can show that a request is free, and AIRAG refuses. Choose *may cost money* only if you accept that AIRAG cannot see
  the plan of your account.
* The size of the context is taken from the field `context_window` of its list. This name comes from an example, not from a page that was read.
* What Groq does with your text was not looked up: approve *public* data only until you have read its terms.

## Cloudflare Workers AI

| What the documentation says | What AIRAG does with it |
|---|---|
| `https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1` with `/chat/completions` and `/embeddings` | the preset; the account's ID has to be written into the address, and saving without it is refused |
| names such as `@cf/meta/…` | you enter them: no list of models is known at this address. The application says so and works all the same |
| a free share of Neurons each day; on the paid plan, more than that is charged | AIRAG does not count Neurons. Nothing shows which plan an account has |
| the same address also passes requests on to models of other companies, for credit | enter only names that begin with `@cf/`, or set a budget and prices |
| some models are refused on the free plan (403, code 5035) | reported as a matter of quota, not as a wrong key |

No infrastructure at Cloudflare is needed or created: no Worker, no gateway.

## Where these facts come from

Excerpts that a search engine returned on 2026-12-29 and 30 from: console.groq.com `/docs/openai`, `/docs/rate-limits`, `/docs/billing-faqs`; developers.cloudflare.com `/workers-ai/configuration/open-ai-compatibility`, `/workers-ai/platform/pricing`,
and its changelog. **The pages themselves could not be opened** from the development environment, whose network does not allow these two sites. Before the first use, compare the two tables with the pages.
The wording of Cloudflare's error for a used-up free share, and the field `x_groq` in which older answers of Groq carried their token counts, are from memory; the tests with them show that AIRAG understands this form, not that the service uses it.

## A first try with a real account, by you

1. Read the terms, the prices and what happens to your text. Set a spending limit in the account, or leave it without a payment method.
2. Add the provider with *public* data only. *Test* asks for the list of models, and with the box ticked for one short answer to an invented text.
3. Compare the costs page with the usage page of the provider.
4. Write down in this file what you saw, with the date.
