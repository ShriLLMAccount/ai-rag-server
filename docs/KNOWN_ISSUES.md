# Known issues and limitations

Status: experimental release candidate. Ordered roughly by impact. "Security" items are also covered in
[SECURITY_MODEL.md](SECURITY_MODEL.md).

## Security limitations

1. **The sandbox broker holds the Docker socket, which is root-equivalent on the host.** The web
   application never touches the socket (it talks to the broker over HTTP with a bearer token), but a
   compromise of the broker process is a host compromise. Ordinary containers are not a perfect
   security boundary: a kernel or runtime escape defeats every container setting used here. Mitigations
   available but not set up here: rootless Docker, gVisor (`sandbox.runtime = "runsc"`), a separate VM.
   Execution stays **disabled by default** for this reason.
2. **DNS rebinding for provider URLs.** Git clone/push now connect to the addresses that were validated
   (`http.curloptResolve`, git ≥ 2.37; an older git ignores the option and the old window returns). Provider endpoint
   URLs are validated by *form* (metadata/link-local/internal literals, `cloud` ≠ internal), not by resolved address at
   connect time, and are admin-configured: a provider host name that later resolves to an internal address is not
   detected. Keep provider host names to ones you control.
3. **No independent security review.** Two internal, AI-assisted reviews exist (the original self-audit and the RC2
   audit in `docs/audit/`, same model family). Treat everything not covered by a test as unreviewed.
4. **Prompt injection is mitigated, not solved.** Retrieved text is delimited and labelled as untrusted,
   model output is never executed or applied without explicit human approval, and model-originated
   commands need a second approval. A model can still be steered into giving bad advice or proposing a
   harmful patch; review diffs before approving them.
5. **The `origin` of an execution request (`user` / `model`) is supplied by the browser client.** It
   only adds a second confirmation step in the UI; the actual protection is that the server has no path
   that runs model output by itself.
6. **Single-node rate limiting and sessions** are in-process/SQLite. Fine for one server; not for a
   multi-instance deployment (not supported). Login can still be disrupted by an attacker with many source
   addresses (about 10 sources per 5 minutes for one username); without `trusted_proxies` behind a tunnel all
   clients share one throttle bucket.

## Unverified integrations (simulated or mocked only)

7. **No hosted API has been called, and Ollama/vLLM were never run.** *(RC3: llama.cpp was run with a real model;
   see [rc3/REAL_INFERENCE_RESULTS.md](rc3/REAL_INFERENCE_RESULTS.md).)* Gemini, OpenRouter and Ollama adapters are
   tested against fixtures written from documentation and project-written fakes only; real request/response details
   can differ ([rc3/PROVIDER_COMPATIBILITY.md](rc3/PROVIDER_COMPATIBILITY.md)).
8. **Kaggle and Colab notebook templates have never been run there.** *(RC8: rules, session limits and quotas were read in the original on
   2026-12-29: [rc8/KAGGLE_GPU.md](rc8/KAGGLE_GPU.md), [rc8/COLAB.md](rc8/COLAB.md); models and file sizes come from the registry.)* They change: read
   the current terms before use.
9. **Default embeddings are not semantic.** Hash embeddings capture lexical overlap only; they exist so
   retrieval works offline. *(RC3: a real embedding model, nomic-embed-text-v1.5 via llama.cpp, was evaluated:
   [rc3/SEMANTIC_RETRIEVAL_EVALUATION.md](rc3/SEMANTIC_RETRIEVAL_EVALUATION.md). It is optional and off by default.)*
10. **No GPU or TPU testing** of any kind. Throughput, memory fit of quantized 30B-class models on dual T4,
    and TPU behaviour are unknown.

## Hardware and deployment

11. **Never deployed on the target laptop** (Debian 13, 4 cores, 16 GB). Performance numbers come from a
    development container and a GitHub runner. See [HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md).
12. **The application image's default build installs git from Debian mirrors.** That path was verified
    on the GitHub runner; the development container could only build without git (no mirror access).
    Without git, git features answer `503 git is not installed`.
13. Cloudflare Tunnel, Tailscale and reverse-proxy setups are documented but were **not** exercised.

## Product gaps

14. **The code editor is a textarea with a highlight overlay**, not Monaco or code-server (kept to avoid a
    build step and large vendored bundles; see ADR-007). No IntelliSense, multi-cursor or minimap.
15. **No interactive terminal** — only one-shot commands in the sandbox (by design).
16. **Pinecone adapter not implemented** (optional in the brief).
17. Image/screenshot attachments are sent (as data URLs) only to providers that declare `vision`; others
    are refused up front. Tested with a mocked provider; whether a given real model interprets the
    images well is unverified.
18. PDF extraction uses `pypdf` text extraction only: no OCR, tables or layout. *(Since RC9 it runs in a process of its own with limits, and says which pages had no text.)*
19. Repository settings: secret scanning and push protection are **enabled**; Dependabot security
    updates are **disabled** pending the owner's decision.

## Test-suite notes

20. `StarletteDeprecationWarning` from the FastAPI test client (`httpx` vs `httpx2`): test-only warning.
21. Performance ceilings in `tests/perf` are deliberately loose (regression guard, not a benchmark).

## Added by the RC2 audit

22. **API keys can only be sent as `Authorization: Bearer`** (`api_key_ref`). Services that need a key in another
    header (`x-api-key` …) are not supported; `extra_headers` deliberately refuses credential-looking names.
23. **Git is unavailable for a project while a sandbox execution that started without a read-only `.git` runs**
    (409 with an explanation). Initialise the repository before running code to avoid it. This closes a real
    command-execution race (AUD-006); the cost is availability during such runs.
24. **(RC7: such files are named in the archive.) Backups are consistent per file, not a point-in-time snapshot of the workspace** (a file can change between two
    files being archived); a file that shrinks mid-copy is retried, then fails the backup. The manifest is unsigned.
25. **Durability:** SQLite runs WAL with `synchronous=NORMAL`. A process kill loses nothing committed (tested); an OS
    crash or power loss can lose the last transactions (never corrupt the database).
26. **Sandbox quota watchdog** polls the workspace size (≥ 0.1 s apart): a container can briefly exceed the quota
    by what it writes in that interval, and very large trees make the scan itself costly. If the sandbox process
    outlives the execution record (a failed `kill`), the git/sandbox exclusion in item 23 does not know about it.
27. *(Closed in RC8.)* The rules of Kaggle and Colab were not reachable until RC8; they were read on 2026-12-29. Whether a certain use fits them, the owner decides.
28. **`http.curloptResolve` pinning needs git ≥ 2.37** (the image installs Debian 13's git 2.47; the development
    container's git 2.43 was tested; the application image itself was built without git here).

## Added by RC3

29. **Small models invent answers and ignore citation instructions.** With a 1.7 B model all 3 unanswerable questions
    got a confident invented answer and 0 of 9 answers carried a correct `[n]` marker; the source list shown beside an
    answer comes from retrieval and says nothing about whether the answer is true. A prompt tweak that looked better made
    the model echo its prompt and invent a source and was reverted
    ([rc3/REAL_INFERENCE_RESULTS.md](rc3/REAL_INFERENCE_RESULTS.md)). Use a larger model, calibrate `retrieval.min_vector_score`,
    and treat answers as unverified. *(RC4: strict mode withholds what the documents do not confirm; see
    [rc4/EVALUATION_RESULTS.md](rc4/EVALUATION_RESULTS.md) for how often that works.)*
30. **Semantic retrieval was evaluated on two tiny synthetic corpora with one small model** (34 and 19 queries). The
    margin over keyword search is visible at rank 1 / MRR, not a benchmark. Nearest-neighbour search always returns
    results; without a calibrated cosine floor irrelevant queries still show sources.
31. **Gemini, OpenRouter and Ollama have never been contacted.** No credentials exist for the project; fixtures follow
    documentation as remembered. Run `scripts/validate_provider.py` before relying on any of them.
32. **Kaggle GPU/TPU and Colab notebooks have never run.** Hardware overheads in the memory estimator are heuristics; llama.cpp
    tags, GGUF repository/file names and the vLLM TPU package are UNVERIFIED placeholders; sharded GGUF models need extra
    handling in the download cell; the TPU notebook is experimental and may not work. Platform policies are unread
    ([rc3/PROVIDER_POLICY_REVIEW.md](rc3/PROVIDER_POLICY_REVIEW.md)); worker mode stays off by default.
33. **Batch results are unauthenticated by design** (a notebook holds no secret): anyone holding a job file can produce a
    result that passes the checks. Imported text is untrusted model output and is never executed or applied.
34. **Provider-embedding indexes built by RC2 are rebuilt once** after upgrading (new key format); until every document is
    re-embedded, vector search is off for that project and keyword search is unaffected.
35. **`tools` is not implemented** in the chat path and is reported as such; the Gemini/Ollama adapters do not use
    safety-setting or thinking-budget controls. *(RC4: structured output is used for strict mode only.)*
36. The dev llama.cpp binary used for validation was built with `-march=native` (AVX-512) and the evaluation ran on a cloud
    CPU: speeds say nothing about the target laptop.

## Added by RC4

37. Limits of the answer modes, the evidence check and the evaluation: [rc4/KNOWN_LIMITATIONS.md](rc4/KNOWN_LIMITATIONS.md).

## Added by RC5

38. Limits of the coding agent, its evidence and its evaluation: [rc5/KNOWN_LIMITATIONS.md](rc5/KNOWN_LIMITATIONS.md). The most important one: "tests passed" means that the tests of the
    project passed on exactly this content. It does not mean that the change is right.
39. **(Fixed in RC7.)** Two installations on one Docker engine remove each other's sandbox containers when they start. This was so before RC5; the agent makes it more likely to be noticed.

## Added by RC6

40. Limits of the list of requirements, of the tests written from a task, and of "verified": [rc6/KNOWN_LIMITATIONS.md](rc6/KNOWN_LIMITATIONS.md). The most important one: "verified" is as
    good as the tests that you approved.

## Added by RC7

41. Limits of installation, backup, upgrade and operation: [rc7/KNOWN_LIMITATIONS.md](rc7/KNOWN_LIMITATIONS.md). The most important ones: nothing ran on a physical machine, no real power cut was tried, and a backup on the same
    disk does not help when that disk fails.

## Added by RC8

42. Limits of providers, models, notebooks and embeddings: [rc8/KNOWN_LIMITATIONS.md](rc8/KNOWN_LIMITATIONS.md). The most important ones: Gemini, OpenRouter, Kaggle and Colab were never
    contacted, no GPU or TPU was ever used, and the small models that were tried show that the parts work together, not that the answers are good.

## Added by RC9

43. Limits of costs, conversations, workspace, files, research, evaluation and operation: [rc9/KNOWN_LIMITATIONS.md](rc9/KNOWN_LIMITATIONS.md). The most important ones: **nobody can guarantee that a provider charges nothing**, no provider outside was ever contacted,
    the sets of questions are small, only Chromium was tested, and there is no way back to RC8 except the backup that the upgrade makes.

## Corrected in RC10D.1

44. **RC10D1-R1, corrected: an attachment could be lost if it was used for the first time in a second conversation at the moment in which its own conversation or project was deleted.** The question was accepted (200) and its message named
    the file, but the file was gone. *Why:* the attachment was checked before the prompt was made, and the message that keeps it was stored in a later transaction. RC9 (`9b72d87`) has this defect. *Now:* the transaction that stores a
    question checks again whether its attachments are there and allowed, whether the conversation is still in its project, and whether the classification has become stricter. If the question is first, the deletion hands the file over to
    its conversation. If the deletion is first, the question is refused with 409 and nothing of it is stored. This holds for a new question, a changed one, asking again, and a question that is stored although no provider may answer it.
    A continued conversation (fork) is read and written in one transaction.
    *What stays:* Files that were lost before cannot be brought back. (The rest of what stood here, about `DELETE /api/files/{id}`, replaced documents and changes after a question is stored, was corrected in RC10D.2A.)

## Corrected in RC10D.2A

45. **Deletion and the search did not agree with each other**: deleted text in the search index and in new backups, workspaces of deleted projects, attachments and prompts that outlived their question, documents that came back after an
    interruption, and changed files that were cited as current. What was wrong, what holds now and how it was shown: [rc10d2a/REMEDIATION_REPORT.md](rc10d2a/REMEDIATION_REPORT.md). The rules:
    [rc10d2a/OWNERSHIP_AND_DELETION.md](rc10d2a/OWNERSHIP_AND_DELETION.md).
    *What stays, on purpose or not:* deletion by the application is **not forensic erasure**; backups that were made before keep what they had; an answer keeps the passages that it cites; a normal deletion in a workspace can be undone and
    therefore keeps the text in its patch; the audit log keeps names; what was sent before a deletion cannot be taken back; a new or changed file is found only when the index has read it (the application says how many wait, it does not
    start a run by itself, because that can cost money).
46. **A test of the browser can fail without a fault in the application (CODEX-23).** In step I of the acceptance journeys the helper `decide` asks for the state of the run right after "Continue" was pressed. If the request has not arrived yet, it
    still sees `PAUSED`, returns without a decision, and the test ends with `Cannot read properties of undefined`. Not changed here; the correction is to wait until the state is no longer `PAUSED`. How it was shown:
    [rc10d2a/REMEDIATION_REPORT.md](rc10d2a/REMEDIATION_REPORT.md#the-browser-journey-step-i-codex-23).

## Corrected in RC10D.2B

47. **Recovery could make things worse**: undoing a restore brought back older rules for privacy and lower spending, a restore began the daily counters again, a backup passed its check although an upload was damaged, an interrupted upgrade trusted a damaged backup,
    the way back could exchange the data for a newer schema that the older version cannot open, and backups with a foreign name were not seen. What was wrong, what holds now and how it was shown: [rc10d2b/REMEDIATION_REPORT.md](rc10d2b/REMEDIATION_REPORT.md).
    *What stays, on purpose or not:* [rc10d2b/KNOWN_LIMITATIONS.md](rc10d2b/KNOWN_LIMITATIONS.md). The most important ones: archives are neither signed nor encrypted by the application; files in workspaces have no checksum in the database, so a change of them by the disk
    is not noticed; `good` in the list is what a check found then; versions before RC10D.2B do not know that a reconciliation is still owed; no real loss of power was tried.

## Corrected in RC10D.2C

48. **A full disk led to false statements and half work**: "nothing was partially saved" although a project had been created, patches applied to some of their files, no start after an orderly stop, reviews and index updates that stayed "running", and `/healthz` that waited for the write lock. What was wrong, what holds now and how it was
    shown: [rc10d2c/REMEDIATION_REPORT.md](rc10d2c/REMEDIATION_REPORT.md). *What stays:* [rc10d2c/KNOWN_LIMITATIONS.md](rc10d2c/KNOWN_LIMITATIONS.md). The most important ones: no sign-in and no start on a completely full disk; what waits in memory is lost with a kill; an import that is killed leaves a part;
    steps of the coding agent, reviews and indexing still wait for the write lock on the event loop; no loss of power, no real quota and no real hardware was tried.
49. **A patch could lose what somebody else saved at the same moment**: its undo replaced or deleted it, taking it back removed files of the same content, and originals could change afterwards. Corrected after the second review (SR-1 to SR-3, [rc10d2c/FINDINGS.md](rc10d2c/FINDINGS.md#the-second-review-sr-1-sr-2-sr-3)). *What stays:* a few moments that no
    program can close on a usual file system ([rc10d2c/CONSISTENCY_GUARANTEES.md](rc10d2c/CONSISTENCY_GUARANTEES.md#where-they-end)); an applied patch keeps its originals twice.

## Corrected in RC10D.3A

50. **Passwords, rights and sessions outlived what had ended them**: a backup brought back passwords that had been given up, everybody could push with the credential of the owner, a sign-in overtook a lock, workers and evaluations went on after the rights were gone, one person's typing mistakes locked out everybody behind the same address, and the page showed the next
    person what the one before had open. What was wrong, what holds now and how it was shown: [rc10d3a/REMEDIATION_REPORT.md](rc10d3a/REMEDIATION_REPORT.md). *What stays:* [rc10d3a/KNOWN_LIMITATIONS.md](rc10d3a/KNOWN_LIMITATIONS.md). The most important ones: copying an old data directory by hand is no restore and is not noticed; a restore that is made
    *by* an older version does not know the wait; a push does not look at the class of a project (CLAUDE-017); drafts stay in a tab after a session has expired until somebody signs in, *Sign out* removes them at once.
