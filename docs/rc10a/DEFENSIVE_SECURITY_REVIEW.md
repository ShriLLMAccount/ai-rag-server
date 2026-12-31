# Defensive security and privacy review

Frozen source 9b72d87 (0.1.0rc9), unmodified copy (backend, frontend, sandbox, compose.yaml, Dockerfile compared again at the end). Everything ran locally with invented data and invented keys; providers were a recording server on loopback, so **all results are simulated, none come from a real model or service**. x86-64, one machine.

## 1. Overall

| Area | Verdict | Basis |
|---|---|---|
| Authorization | PASS | 213 method/path pairs, 0 deviations |
| Sessions, CSRF, Origin, Host, headers | PASS | 46 of 46 checks; no real proxy or TLS |
| Provider keys and tokens do not leak | PASS (default log format) | 5 invented credentials followed through 7 kinds of output |
| Secrets inside the owner's documents are hidden | FAIL as a promise, useful as a help | 25 of 45 formats missed, JSON altogether |
| Data classes at the model providers | PASS | 11 ways out, each with a control that did send |
| Data classes at git push | FAIL | local_only project was pushed |
| Files and uploads | PASS | 26 of 26 checks, three umasks |
| Sandbox | PASS | real container inspected from outside and inside |
| Approvals | PASS where tried at the API | agent service read in parts |
| Python dependencies | PASS on the day of the check | pip-audit 2.10.1; system packages of the image: INSUFFICIENT EVIDENCE |

Isolated trial with public or invented data: nothing here speaks against it. Before private documents: section 5.

## 2. What was checked and what came out

**Routes** (`review/rc10a/repro/sec/authorization_matrix.py`, result table `authz.json`). Guards: none 5 (`/`, `/healthz`, `/api/auth/status`, `POST /api/auth/login`, `/worker-api/v1/health`), session 153, administrator 48, worker token 7; total 213.
* 208 guarded routes without credentials: 401. The session and administrator routes also with a deleted session and a disabled user: 401.
* All changing routes with a session but no CSRF token, or with a foreign Origin: 403.
* 123 routes with an id, as another user and as an administrator who is not the owner: 404 each time. 48 administrator routes as a normal user: 403. 18 nested pairs with the id of another project of the same person: refused. Rows of the owner in 9 tables unchanged.
* Positive controls: 199. Five of them answered 404 because the fixture had no such object (proposed file, PUT summary, evaluation item, agent decision, documents/replace), one 503 (sandbox off). For these the refusal is shown by the ownership check on the parent object, not by an existing child object.
* Five session routes do not use the caller's identity: agent/config, agent/spec-preview, connections, projects/sample, providers. They return nothing that belongs to a person.
* No route without an ownership check was found.

**Sessions** (`review/rc10a/repro/sec/sessions_and_browser.py`). scrypt N=2^15 r=8 p=1, 16-byte salt; at least 12 characters; cookie HttpOnly, SameSite=strict, 7 days, idle 24 h; `Secure` only with AIRAG_SECURE_COOKIES (documented). Token stored hashed, new at each login. Password change needs the present one and ends all sessions. Five failures, then 429, also with the right password. An invented X-Forwarded-For does not evade the counter, neither directly nor behind a trusted proxy. The first administrator is created at the command line only; there is no default password. CSP `script-src 'self'`; no innerHTML, eval or similar in frontend/static/js (search).

**Credentials** (`review/rc10a/repro/sec/secrets_flow.py`). Two provider keys, a GitHub token, a broker token and a password of a user are in none of: database with WAL and other files (2.6 MB), unpacked backup, log at DEBUG in JSON, 59 KB of API answers with exports, diagnostics. The fake server repeated the key in its error message; it was removed. A literal key is refused where a reference is expected.

**Redaction** (`review/rc10a/repro/sec/redaction_corpus.py`). 45 formats of secrets: 20 removed, 25 missed. 25 ordinary lines that resemble secrets: 13 changed. Both lists were made up for this check; the shares are no estimate for real files.

**Data classes** (`review/rc10a/repro/sec/data_class_enforcement.py`, `review/rc10a/repro/sec/class_raised_later.py`). For local_only nothing was sent by: index and embedding, search, message, message that names provider and fallbacks, regenerate, summary, proposal for a web search, notebook job, review, coding agent, message after the conversation left its project and was relabelled public. In the first script three controls did not send (summary, web search, agent); the second script covers these three with controls that did (1, 1 and 6 requests). There the class was raised after the work began; the agent stopped with "not approved for local_only data", 0 further requests. Offline mode refuses a push before the name is looked up. Exception: git push.
* A provider elsewhere cannot be approved for local_only.
* A run of a user who is disabled is paused by the background sweep; 0 further requests in 6 seconds.

**Files** (`review/rc10a/repro/sec/files_and_downloads.py`). Under umask 000, 022 and 077: data directory 0700 even if it was 0777 before, backups 0600. Database, WAL and workspace files are 0644 inside that directory, so the directory is the only barrier; a log file configured outside it follows the umask (0666 with 000). HTML, SVG, XML, PDF: `application/octet-stream`, attachment, nosniff; pictures inline. Names with line breaks or paths do no harm. Archives with `..`, absolute names, links or extreme compression: 400. setuid bits and `.git/config` are not taken over. 51 and 61 MB uploads: 413, no remains. Document reader: processor time, memory and writing are limited; it can read files of the application's user (documented).

**Containers** (`docker compose --profile sandbox config` with an invented .env; `review/rc10a/repro/sec/sandbox_policy.py`). Application: uid 1000, no capabilities, no-new-privileges, read-only system, 6 GB, 512 processes, both ports on 127.0.0.1, data directory rw, configuration ro, no Docker socket. Broker: the same hardening, 512 MB, no published port, workspaces ro, the Docker socket, and every variable of .env, provider keys included (documented). Sandbox container as Docker reports it: network none, read-only system, all capabilities dropped, no new privileges, no swap, 256 processes, uid 1000, only /workspace (rw) and /workspace/.git (ro). From inside: no capabilities, seccomp on, only `lo`, no socket, no variable of the application. Broker: 401 without or with a wrong token; other image, path as project id, network, LD_PRELOAD, DOCKER_HOST refused; too high memory and processors lowered, but not processes and /tmp.

**Approvals** (`review/rc10a/repro/sec/approvals.py`). A proposed patch changes nothing; applying after the file changed: 409; command of a model waits; a refused command cannot be approved later; push without confirm: 400. Asked by the browser only, not required by the API: lowering the class of a project, deleting a project. `origin` of a command comes from the client (documented).

**Dependencies.** pip-audit: no known vulnerabilities in requirements.lock and deploy/build-tools.lock (2026-12-31). Image: Debian 12.15, git 2.39.5, Python 3.12.16, base pinned by digest; pip is present in the image. Licences: permissive, certifi MPL-2.0; one version in the list is out of date.

**The repository's own security tests**: 136 collected, 135 passed, 1 failed (`test_secret_scan.py::test_this_repository_is_clean`) only because the copy has no .git directory. The same scan in the real checkout: 0 findings. Not a defect.

## 3. Findings

CLAUDE-015 (JSON passwords are not hidden) and CLAUDE-017 (push ignores the data class) are P2, CLAUDE-016 and CLAUDE-018 P3, CLAUDE-019 to CLAUDE-024 P4. Text: [FINDINGS.md](FINDINGS.md).

## 4. Trust model for a private server with a few trusted users

**What is worth protecting:** documents, conversations and code; provider keys and the GitHub token; the host, above all through the Docker socket; money at paid providers; backups, which contain everything in clear.

**Who is trusted with what**

| Party | Trusted with | Not trusted with |
|---|---|---|
| Owner of the host | everything: .env, database file, backups, Docker | |
| Administrator in the application | which provider gets which class, costs, audit. Can approve a provider of their own for private data and so read what users send later | content of others through the API (404). As a rule the same person as the owner of the host |
| Normal user | own projects; commands in the sandbox; push with the shared token | data of others, administration |
| Provider | the text of the classes approved for it | anything else |
| Notebook worker | jobs of its pool | the rest of the server |
| Model answers, documents, web excerpts, cloned code | nothing | being applied or run without a person |

**Boundaries:** browser to application (session, CSRF, Origin, Host); user to user (owner of each object); application to provider (class, address policy); application to broker (one token, checked request); broker to Docker (root on the host); container to host kernel.

**What must remain true**
1. The ports stay on loopback or in a private network. Nothing here was made or tested for the open internet.
2. Whoever has the Docker socket has the host. The broker's token and the application container are therefore as valuable as root once the sandbox profile is on. Without need, leave the profile off.
3. Data is not encrypted at rest and backups are not either. The disk has to be encrypted, and exported backups too.
4. The data directory stays 0700; the files in it rely on that.
5. Text in documents can talk a model into wrong or harmful proposals. The person who approves a patch, a command or a push is the protection, and must read it.
6. Commands in the sandbox share the kernel of the host. This suits code of trusted people, not hostile code.
7. Classes work only if they are set correctly. The default is private, not local_only.
8. Hiding secrets is a help. A file with real passwords does not belong in a project.

## 5. Before private documents
1. Make git push respect the class, or have no push token.
2. Correct redaction for JSON and the key formats of the offered services, then rebuild the index. Until then keep configuration files with real values out.
3. Approve private only for providers whose terms the owner has read; sensitive and local_only stay with models of the own network.
4. Encrypt disk and exported backups. Practise a restore (others look at that).
5. Before a second account exists: decide who may push with the shared token.
6. With Tailscale or a proxy: secure cookies, trusted proxies, allowed hosts, and a look at the address in the audit log.

## 6. Not examined
* A real reverse proxy, TLS, Tailscale, cloudflared; browsers other than through the headers.
* System packages of the images: the Debian server could not be reached and no image scanner was used.
* macOS, ARM64, Docker Desktop and its handling of file owners; rootless Docker, gVisor; escape from a container.
* Files made to attack the PDF or Office parser; load by many anonymous uploads at once.
* Worker protocol beyond authentication and storage of tokens. Batch export and evaluation with local_only data: read or covered in part only.
* DNS rebinding of provider addresses (documented as open). Git history of the repository.
* Agent approvals in detail, backup and restore in detail: areas of other reviewers.
* Whether the tmpfs of a sandbox run is really bounded by the memory limit (expected, not measured).

## 7. Running the scripts
`AIRAG_SRC=<repo root> python -W ignore repro/<name>.py`. Each says in its header what it does. `sandbox_policy.py` needs Docker and `airag-sandbox:latest`. PASS and DEFECT lines; the exit status is always 0.
