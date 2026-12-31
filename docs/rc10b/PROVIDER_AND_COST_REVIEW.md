# Provider and cost review

## First pass before RC9 reports

Network provider objects are built from persisted configuration by `ProviderRegistry`. Routing, the approval context, the HTTP event hook and a separate SQLite cost ledger each check a different part of the decision. Check both request counts at the transport boundary and settled rows, including interruption, withdrawn settings, ambiguous usage and concurrent limits. A list price has two interpretations in the compatible adapter. The free check inspects all price components, while the budget estimate takes three. Test using an image fee. Verify that every returned vector maps to exactly one input even if the service mislabels a batch. Test native usage with an absent field. Keep all requests inside a mock transport.
