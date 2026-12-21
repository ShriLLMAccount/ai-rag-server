# Provider policy review (Kaggle, Colab)

**Result: the official policies could not be read. Everything below about Kaggle and Colab rules is UNVERIFIED.**
Technical feasibility does not establish that a use is permitted.

## What was attempted

| Date accessed | Source | Method | Outcome |
|---|---|---|---|
| 2026-12-21 | `https://www.kaggle.com/terms` | HTTPS from the development container (through the session's egress proxy) | refused by the proxy: *host not in the network allow-list* |
| 2026-12-21 | `https://www.kaggle.com/docs/notebooks`, `https://www.kaggle.com/docs/tpu` | same, and a separate web-fetch tool | proxy refusal; the web-fetch tool failed with `getaddrinfo ENOTFOUND www.kaggle.com` |
| 2026-12-21 | `https://research.google.com/colaboratory/faq.html` | same | proxy refusal; web-fetch: `ENOTFOUND research.google.com` |
| 2026-12-21 | `https://colab.research.google.com/pro/terms/v1` (Colab additional terms) | same | proxy refusal; web-fetch: `ENOTFOUND colab.research.google.com` |

No workaround was used: no mirror, cache, search snippet, forum post or third-party summary was treated as policy, and
blocked hosts were not retried beyond these probes. **To close this**: an owner who can reach the pages reads them (or
allows those three hosts for a later session so the pages can be fetched and quoted), then records the date and the
clauses relied on *in this table*.

| Question | Status | Evidence |
|---|---|---|
| May a Kaggle notebook serve model inference to an external application (outbound polling worker)? | **UNVERIFIED — treat as not permitted until read** | none |
| May a Colab notebook do so? | **UNVERIFIED — widely reported to be restricted, especially on free plans; treat as not permitted until read** | none (secondary reports exist but were deliberately not relied on) |
| Does a manually run notebook that processes one job file you uploaded (no connection to your server) fit "using the notebook for your own computation"? | **UNVERIFIED but the lowest-risk pattern**: the notebook only does what any user-run notebook does (load a model, run a prompt, write a file) | none |
| Maximum session length, idle timeout, weekly GPU/TPU quota, current accelerator types (T4×2? P100? TPU v5e-8?) | **UNVERIFIED**; the notebooks do not assume them: they detect the hardware they were given and stop at a configured `MAX_SESSION_HOURS` | none |
| Is a tunnel / reverse proxy / inbound connection allowed? | **UNVERIFIED; not used**: the notebooks open no inbound port and no tunnel | none |

## Resulting implementation decisions

1. **Notebook connectivity is OFF by default.** Each notebook starts in `MODE = "batch"`: it has no code path to your
   server. `MODE = "worker"` (outbound HTTPS polling) exists but only runs after the operator sets
   `I_HAVE_REVIEWED_THE_TERMS = True` *and* `MODE = "worker"`.
2. The terms gate defaults to `False` and stops "Run all" with a message (tested).
3. **A manually carried batch workflow** is the supported route while policy is unverified: you export a job file, upload
   it to a session you start yourself, run a bounded job, download the result file and import it
   ([BATCH_WORKFLOW.md](BATCH_WORKFLOW.md)). No credential travels in either file.
4. Hardware is detected at run time; the notebooks print what they found and refuse a model that the memory estimate says
   does not fit. They never silently download alternatives and never assume a particular GPU/TPU allocation.
5. There is no keepalive, anti-idle, reconnect-to-evade-limits, account rotation or quota-avoidance code anywhere, and
   tests assert the absence of the usual patterns. Sessions end at `MAX_SESSION_HOURS`, `IDLE_EXIT_MINUTES` or
   `MAX_JOBS`, whichever comes first.
6. Cloud API providers (Gemini, OpenRouter) have their own terms and data-use policies; their pages were not reachable
   either (`ai.google.dev`, `openrouter.ai`). Free tiers may use submitted prompts to improve products. They stay approved
   for `public` data only by default, and the staged validation sends only synthetic prompts.

## Operator decisions required

* Read the current Kaggle and Colab terms yourself and decide whether *batch* use and/or *worker* use is acceptable for
  your account and plan; record the date and clauses here.
* Decide which data classifications each external provider may receive (default: `public` only).
* Decide whether to allow the three hosts for a future documentation-fetch session.
