# Security policy

## Status

ai-rag-server is an **experimental release candidate** built with substantial AI assistance. It has had
only an internal self-audit, not an independent security review. Do not expose it to the public internet
and do not trust it with data you cannot afford to lose or leak. The design and its limits are described
in [docs/SECURITY_MODEL.md](docs/SECURITY_MODEL.md) and [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).

## Supported versions

| Version | Supported |
|---|---|
| `0.1.0rc7` (deployment, recovery and operation, development branch) | Best effort |
| `0.1.0rc5` (coding-agent development branch) | Superseded by rc6 |
| `0.1.0rc4` (grounded-answers development branch) | Superseded by rc5 |
| `0.1.0rc3` (inference-integration development branch) | Superseded by rc4 |
| `0.1.0rc2` (hardened development branch) | Superseded by rc3 |
| `0.1.0rc1` (original development branch) | Superseded by rc2 |
| Anything else | No |

## Reporting a vulnerability

Please report privately, not in a public issue:

1. Use GitHub's **"Report a vulnerability"** button on the repository's *Security* tab (private
   vulnerability reporting), if it is enabled.
2. If it is not enabled, open a public issue that says only that you have a security report and asks for
   a private channel. Do not include details, proof-of-concept code or affected endpoints in it.

Include the version or commit, the configuration that matters (for example whether the sandbox is
enabled), steps to reproduce and the impact you expect. You should receive an acknowledgement within
two weeks; this is a personal project without a security team, so timelines are best effort.

## Scope

In scope: the application in `backend/`, the frontend in `frontend/`, the sandbox broker and images,
the worker client in `workers/common/`, the notebook templates, the CI workflow and the deployment files.

Out of scope: vulnerabilities in third-party providers, notebooks platforms or models; findings that
require an already-compromised administrator account or host; denial of service by an authenticated
administrator; issues only reproducible with the sandbox deliberately configured with network access.

## Handling secrets

Never put real credentials in issues, pull requests, logs or test fixtures. The repository runs a secret
scanner in CI (`scripts/secret_scan.py`) and GitHub secret scanning with push protection is enabled. If
a secret is committed by mistake, **revoke it first**: removing it from a later commit does not remove it
from git history.
