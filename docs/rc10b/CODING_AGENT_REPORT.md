# Coding agent review

## First pass before RC9 reports

A run has two histories worth checking separately. State transitions compare a revision and record events. Acceptance evidence links requirements, test identities and a content fingerprint. A completed run can still have unverified requirements. Check each approval against the current digest, repeat an old decision, compare original and working files before final approval, and compare the resulting patch with an oracle kept outside the project. Include ambiguity, an inadequate test, a failed first attempt and a restart. Keep proposed code inert and use scripted responses and controlled sandbox results for deterministic plumbing tests.

## Independent trials

[Results](ac_agent.json) from ac_agent.py use real RC9 run state, workspace, approvals and patches, scripted model replies and ScriptedSandbox output. The external oracle reads literal maps without executing proposed code. It checks exact values, unrelated files, approval boundaries and reversibility.

|Task|Requests|Seconds|Outcome|
|---|---:|---:|---|
|Repair warm flags|3|2.145|Corrected a blue regression after tests. Scripted single answer failed.|
|Add amber and documentation|3|1.240|Passed, original unchanged before final approval, patch retained on restart|
|Incomplete amber|3|0.699|Asked and incorporated clarification|
|Conflicting amber|3|1.023|Asked and incorporated clarification|
|Warm flags with inadequate acceptance|2|1.022|Missed rose, red-only check yielded full verification label|

4/5 solved, one misleading verification, 2/2 appropriate scripted questions. No final blue regression or premature original edit in these five. All reverted. Times include simulated work only. Declining refused stale/repeated plan decisions, double cancellation ran no command. Separate withdrawal variant blocked with internal_error even after reassignment and recovered with the original reviewer. Treat role replacement as unproven. Transcript comparison can miss a disappearing previously failing case. Require a stable collected test manifest, hidden boundary cases and human review of the entire patch.

The inherited browser walk also exercised ZIP import, specification, decisions, real Docker tests and two scripted reviews. Journey I failed during resume observation. No evidence here for autonomous planning quality, production code safety, independent model judgment or superior solve rate over one prompt. Keep sandbox off outside controlled disposable tests.
