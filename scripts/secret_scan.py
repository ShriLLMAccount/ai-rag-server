#!/usr/bin/env python3
"""Scan the repository for committed secrets and personal e-mail addresses.

    python scripts/secret_scan.py             # tracked files in the working tree
    python scripts/secret_scan.py --history   # every line ever added, in all reachable commits
    python scripts/secret_scan.py --staged    # what is about to be committed

Uses the same high-confidence patterns as the application's redaction module
(``backend/airag/core/redaction.py``) and needs no third-party packages. Matches are
printed masked. Exit status 1 when anything is found.

This is a heuristic safety net, not a guarantee. Deleting a secret in a later commit does
NOT remove it from history: rotate the credential.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from airag.core.redaction import SECRET_PATTERNS  # noqa: E402  (dependency-free module)

# The free-form "password = ..." heuristic is useful for redacting documents but far too noisy
# for source code, so the scanner keeps the token-shaped patterns only.
SKIP_KINDS = {"assignment"}
PATTERNS = [(k, p) for k, p in SECRET_PATTERNS if k not in SKIP_KINDS]

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}\b")
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "example.invalid", "localhost.invalid",
                         "users.noreply.github.com", "noreply.github.com")
# Reserved top-level domains (RFC 2606 / RFC 6761): never a real mailbox.
RESERVED_TLDS = ("test", "example", "invalid", "localhost")
# Obvious placeholders are not findings (e.g. https://user:<token>@host in documentation).
PLACEHOLDER = re.compile(r"(?i)(example|placeholder|replace[-_]?me|changeme|dummy|redacted|your[-_]|<[^>]*>|\$\{?|"
                         r"x{6,}|\*{4,}|\.\.\.)")
# Reviewed false positives: "<kind>:<first 16 hex of sha256(value)>  # reason". Only a hash of the
# matched value is stored, never the value itself.
IGNORE_FILE = ROOT / ".secret-scan-ignore"
# Files that cannot hold real secrets or are scanned elsewhere.
SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".whl", ".lock")


def _mask(s: str) -> str:
    return s[:4] + "…" + f"({len(s)} chars)" if len(s) > 8 else "…"


def fingerprint(kind: str, value: str) -> str:
    return f"{kind}:{hashlib.sha256(value.encode()).hexdigest()[:16]}"


def _ignored() -> set[str]:
    if not IGNORE_FILE.is_file():
        return set()
    return {ln.split("#", 1)[0].strip() for ln in IGNORE_FILE.read_text(encoding="utf-8").splitlines()
            if ln.split("#", 1)[0].strip()}


def _fmt(where: str, kind: str, value: str) -> str:
    return f"{where}: {kind}: {_mask(value)} [{fingerprint(kind, value)}]"


def scan_text(text: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for kind, pat in PATTERNS:
        for m in pat.finditer(text):
            if not PLACEHOLDER.search(m.group(0)):
                found.append((kind, m.group(0)))
    for m in EMAIL.finditer(text):
        addr = m.group(0)
        if addr.startswith("git@"):  # SSH remote syntax (git@host:owner/repo), not a mailbox
            continue
        domain = addr.split("@", 1)[1].lower()
        if domain.rsplit(".", 1)[-1] in RESERVED_TLDS:
            continue
        if not any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS) \
                and not PLACEHOLDER.search(addr):
            found.append(("email_address", addr))
    return found


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True,
                          encoding="utf-8", errors="replace").stdout


def scan_worktree() -> list[str]:
    ignored = _ignored()
    out = []
    for rel in _git("ls-files", "-z").split("\0"):
        if not rel or rel.endswith(SKIP_SUFFIXES):
            continue
        p = ROOT / rel
        if not p.is_file() or p.is_symlink():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for kind, value in scan_text(line):
                if fingerprint(kind, value) not in ignored:
                    out.append(_fmt(f"{rel}:{lineno}", kind, value))
    return out


def _scan_patch(patch: str, label: str) -> list[str]:
    ignored = _ignored()
    out = []
    commit, path = "", ""
    for line in patch.splitlines():
        if line.startswith("commit "):
            commit = line.split()[1][:12]
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and not line.startswith("+++"):
            if path.endswith(SKIP_SUFFIXES):
                continue
            for kind, value in scan_text(line[1:]):
                if fingerprint(kind, value) not in ignored:
                    out.append(_fmt(f"{label}{commit + ' ' if commit else ''}{path}", kind, value))
    return out


def scan_history() -> list[str]:
    patch = _git("log", "-p", "--all", "--no-color", "-U0", "--no-ext-diff", "--format=commit %H")
    return _scan_patch(patch, "history ")


def scan_staged() -> list[str]:
    return _scan_patch(_git("diff", "--cached", "--no-color", "-U0", "--no-ext-diff"), "staged ")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--history", action="store_true", help="scan all lines added in reachable history")
    g.add_argument("--staged", action="store_true", help="scan staged changes only")
    args = ap.parse_args(argv)
    findings = scan_history() if args.history else scan_staged() if args.staged else scan_worktree()
    for f in findings:
        print(f)
    scope = "history" if args.history else "staged changes" if args.staged else "working tree"
    print(f"secret scan ({scope}): {len(findings)} finding(s)", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
