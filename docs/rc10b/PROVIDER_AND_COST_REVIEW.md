# Provider and cost review

## First pass before RC9 reports

Network provider objects are built from persisted configuration by `ProviderRegistry`. Routing, the approval context, the HTTP event hook and a separate SQLite cost ledger each check a different part of the decision. Check both request counts at the transport boundary and settled rows, including interruption, withdrawn settings, ambiguous usage and concurrent limits. A list price has two interpretations in the compatible adapter. The free check inspects all price components, while the budget estimate takes three. Test using an image fee. Verify that every returned vector maps to exactly one input even if the service mislabels a batch. Test native usage with an absent field. Keep all requests inside a mock transport.

## Results

[Adapter traces](ac_providers.json) and [API cross-check](ac_cost_api.json) used only synthetic inputs. Configuration resolves through registry to configured/discovered capabilities. The request is checked against classification, allowed destinations, estimated budget and concurrency, then HTTP transport and settlement. Never interpret registration as validated support. The local-only selection contained just local. Offline and missing credentials sent zero. In overlapping daily, monthly and task cases only one reservation reached transport. The second was refused while $0.25 was held. Cancellation left unknown cost. 429 and 503 were retry-eligible refusals, 504 ambiguous and ineligible. Do not automatically replay a possibly processed request. Failure after dispatch can survive in the ledger even if ancillary counters fail.

CODEX-04 directly qualifies the readiness claim on cost controls. The image fee is present in the supplied price list. With no reported total both zero-budget calls went through. When a total was reported, only the second stopped. The free-only control refused. Other probes found output counts converted to zero, ambiguous embedding order and different price parameters by endpoint (18–20). No evidence a real vendor billed anything. A stricter installation-wide connection setting wins over a looser database choice. Undo and quota restoration need separate checks (05,10).

Leave cloud, research, notebooks and implicit alternatives unavailable during trial. Rely on no account credentials and provider-side spending restrictions before considering remote use. Revalidate price age, modality, fallback, tool support and interruption per model. No external billing, real tool execution, vendor uptime, OAuth or notebook runtime was tested.
