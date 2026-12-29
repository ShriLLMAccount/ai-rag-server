# RC8 implementation plan

Extends the existing code. No new runtime dependency. Findings: [BASELINE_AUDIT.md](BASELINE_AUDIT.md).

| # | Milestone | Findings | How it is proven |
|---|---|---|---|
| 1 | **Adapters.** One reader for event streams that refuses unreadable data; typed errors for every malformed answer; "may have been processed" on errors, and no automatic repetition of such a request at a cloud provider; free-only that fails closed, in one place for every adapter and operation; images decided per model | P1–P7, P10, P11 | contract tests that fail on RC7 |
| 2 | **Capabilities and status.** Declared, reported by the server, and tested are three different things; test results are stored with the configuration they belong to; one list of states for the interface | P8 | unit, API and browser tests |
| 3 | **Notebooks and batch.** No default mode; a broken stream is an error; the model that ran is recorded; review before download; cancel; the notice stays out of prompts; smoke-test default | N1–N9 | the cells executed in and out of order; the whole path with a real local model |
| 4 | **Embeddings.** Keyword indexing survives a failing embedder; preview and confirmation before a collection goes to a new embedding provider; choice in the interface | R1–R4 | failure injection, real local embedding model |
| 5 | **Real local inference.** Small generation and embedding models, both servers of the application's own supported kinds where obtainable | – | recorded run on the sample project |
| 6 | **Interface and owner package.** Guided setup, states, reasons, mobile; checklist, sample project, report template | P9 | browser tests at desktop and mobile size |
| 7 | **Vendor documentation.** Compare with the official pages, if access is given | – | URLs and dates in PROVIDER_COMPATIBILITY.md |
| 8 | **Reviews and regression.** Separate review passes, all supported Python versions, upgrade from RC7, CI on the final commit | – | RC8_READINESS_REPORT.md |

Not planned: hosting inference in a notebook, any keep-alive, automatic choice of a provider or model, tool calling in
normal chat, web research (a design note only if time remains).

## Decisions

* **A timeout is not repeated at a cloud provider.** The user sees that the request may have been processed and decides.
  Local servers are asked again: nothing is charged and nothing but text results.
* **Free means that every price in a current list is zero.** No list, an old list or an unknown field that is not zero: no
  request. Providers that report no prices cannot satisfy `free_only`; requests are refused with that reason.
* **Test results belong to a configuration.** After a change of address, kind or settings they are shown as outdated.
* **Changing the embedding provider asks first.** The number of documents and characters, their classification and the
  destination are shown; until the owner confirms, nothing is sent and keyword search keeps working.
