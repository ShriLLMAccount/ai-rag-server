# Maintenance after reliability

Measured from the RC9 tree. Bytes include every tracked file in each subtree. Physical lines include Python, JS/CJS, CSS, HTML, SQL and Markdown, including comments, excluding JSON, notebooks and archives.

|Tree|Files|Bytes|Lines|
|---|---:|---:|---:|
|backend|218|2630501|49087|
|frontend|35|588704|8096|
|tests|514|4338928|49264|
|docs|239|4334624|15017|
|workers|9|434101|2017|
|scripts|31|389131|7051|

The frozen tree contains 12,899,747 tracked bytes before Git metadata. Three tracked notebooks. Test and historical evidence size is separate from runtime. Docker reported 312 MB app and 132 MB sandbox. Editable development environment 171 MiB including tooling. NumPy plus native libraries about 72 MiB. No unused dependency proven. JSON evaluation data, fixtures and compiled dependencies need separate retention and distribution decisions.

1. Keep current behavioral oracles. Consolidate admission, pricing and settlement by modality and policy. Centralize recovery and quota invariants before simplifying UI.
2. Isolate transition decisions from side effects in agent/engine.py (2,689 lines) and service.py (1,771). Replace late-bound service attributes with explicit interfaces in small steps. Keep approvals and cancellation barriers.
3. Maintain adversarial semantic pairs around grounding/verify.py (1,192). Separate protocol translation in openai_compatible.py (1,081) from selection in registry.py (1,061). Measure quality before replacing heuristics.
4. Profile vector scans, cache invalidation, archive work and repeated UI refresh at target scale. Keep optional tools and evidence outside the runtime image. Preserve migration and replay compatibility. No changes to these components were made.
