"""Secret detection and redaction.

Used for: excluding credential files from indexing, redacting secret-looking
strings from indexed text and retrieved context, and scrubbing log records.

Pattern matching is heuristic. It reduces accidental exposure; it is not a
guarantee that no secret ever reaches a model or a log.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import PurePosixPath

REDACTED = "[REDACTED-SECRET]"

# (name, pattern). Patterns are intentionally conservative to limit false positives.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----[\s\S]*?-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,255}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,255}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("hf_token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("tailscale_key", re.compile(r"\btskey-[a-z]+-[A-Za-z0-9]{6,}-[A-Za-z0-9]{10,}\b")),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("airag_token", re.compile(r"\b(?:s|wk|we)_[A-Za-z0-9_\-]{40,}\b")),
    (
        "assignment",
        re.compile(
            r"(?i)\b([A-Za-z0-9_]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key|client[_-]?secret)[A-Za-z0-9_]*)"
            r"(\s*[:=]\s*)(['\"]?)([^\s'\"]{8,})(\3)"
        ),
    ),
    ("url_credentials", re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)([^/\s:@]+):([^/\s@]{3,})@")),
]

# File names / globs that are excluded from indexing and never sent as context.
SECRET_FILE_GLOBS = [
    ".env",
    ".env.*",
    "*.env",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    "*.ppk",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".dockercfg",
    "config.json.docker",
    "credentials",
    "credentials.json",
    "*credentials*.json",
    "service-account*.json",
    "kaggle.json",
    "*.tfstate",
    "*.tfstate.*",
    "*.kdbx",
    "secrets.*",
    "*secret*.yaml",
    "*secret*.yml",
    "*.gpg",
    "*.asc",
    "kubeconfig",
    ".htpasswd",
]

SECRET_DIR_NAMES = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", "secrets"}

# Allow-list: example files that are intended to be public templates.
SAFE_TEMPLATE_GLOBS = [".env.example", ".env.sample", "*.env.example", "*.example"]


def is_secret_path(path: str) -> bool:
    p = PurePosixPath(path.replace("\\", "/"))
    name = p.name.lower()
    if any(fnmatch.fnmatch(name, g) for g in SAFE_TEMPLATE_GLOBS):
        return False
    if any(part.lower() in SECRET_DIR_NAMES for part in p.parts[:-1]):
        return True
    return any(fnmatch.fnmatch(name, g) for g in SECRET_FILE_GLOBS)


def _assignment_sub(m: re.Match[str]) -> str:
    value = m.group(4)
    # Skip obvious placeholders and references so docs stay readable.
    low = value.lower()
    if (
        low.startswith(("env:", "file:", "${", "<", "change", "example", "placeholder", "xxx", "your"))
        or "example" in low
        or "placeholder" in low
        or set(value) <= {"*", "x", "X", "."}
    ):
        return m.group(0)
    return f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}{m.group(5)}"


def redact(text: str) -> tuple[str, int]:
    """Redact secret-looking substrings. Returns (text, number_of_redactions)."""
    count = 0
    for name, pat in SECRET_PATTERNS:
        if name == "assignment":
            def _sub(m: re.Match[str]) -> str:
                nonlocal count
                out = _assignment_sub(m)
                if out != m.group(0):
                    count += 1
                return out

            text = pat.sub(_sub, text)
        elif name == "url_credentials":
            text, n = pat.subn(lambda m: f"{m.group(1)}{m.group(2)}:{REDACTED}@", text)
            count += n
        else:
            text, n = pat.subn(REDACTED, text)
            count += n
    return text, count


def contains_secret(text: str) -> bool:
    return redact(text)[1] > 0
