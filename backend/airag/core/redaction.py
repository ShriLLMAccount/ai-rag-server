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
    # Upper limits where a pattern can begin at many places of one long word: each beginning would be searched to its end.
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,4000}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("airag_token", re.compile(r"\b(?:s|wk|we)_[A-Za-z0-9_\-]{40,}\b")),
    (
        "typed_assignment",  # Python: ``password: str = "..."``. Only with quotes, and before the next one, which takes a long type for the value.
        re.compile(
            r"(?i)\b((?>[A-Za-z0-9_]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key|client[_-]?secret)[A-Za-z0-9_]*))"
            r"([ \t]*:[ \t]*[A-Za-z_][^:'\"\n]{0,80}?(?<![=!<>])=[ \t]*)(['\"])([^\s'\"]{8,})(\3)"
        ),
    ),
    (
        "assignment",
        re.compile(
            # (?>...): what follows the last of these words in a name follows the others as well, so they are not tried one by one
            r"(?i)\b((?>[A-Za-z0-9_]*(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key|client[_-]?secret)[A-Za-z0-9_]*))"
            r"(\s*[:=]\s*)(['\"]?)([^\s'\"]{8,})(\3)"
        ),
    ),
    ("url_credentials", re.compile(r"(?i)\b([a-z][a-z0-9+.\-]{0,40}://)([^/\s:@]+):([^/\s@]{3,})@")),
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


_BLOCK_CHARS = 200_000


def _blocks(text: str) -> list[str]:
    """Split a long text at line ends. A regular-expression pass holds the interpreter lock until it returns, so
    one pass over megabytes would stall every other request. No cut is made next to ``:`` or ``=``: the assignment
    pattern may continue on the next line."""
    out: list[str] = []
    pos = 0
    while len(text) - pos > _BLOCK_CHARS:
        cut = text.find("\n", pos + _BLOCK_CHARS)
        while cut != -1 and (text[max(pos, cut - 200):cut].rstrip()[-1:] in (":", "=")
                             or text[cut:cut + 200].lstrip()[:1] in (":", "=")):
            cut = text.find("\n", cut + 1)
        if cut == -1:
            break
        out.append(text[pos:cut])
        pos = cut
    out.append(text[pos:])
    return out


# A key without its end: the header, the lines about its encryption, and the key text that follows.
_OPEN_GAP = r"(?:\\[nr]|[^A-Za-z0-9+/]|(?<=\s)\+(?=\s)|//(?=\s)){1,30}"
_OPEN_KEY = re.compile(rf"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----(?:\s*[\w-]+: [^\n]{{0,200}}\n){{0,5}}"
                       rf"(?:{_OPEN_GAP}[A-Za-z0-9+/]{{20,}}={{0,2}})+(?:{_OPEN_GAP}[A-Za-z0-9+/]{{1,19}}={{0,2}}\s*\Z)?")
_KEY_START = re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----")
_KEY_BEGIN = re.compile(_KEY_START.pattern + r"[\s\S]*")
_KEY_END = re.compile(r"-----END (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----")
# Full lines of a key and what may stand between them: line ends (also written as \\n), quotes, comment signs, commas, " + ".
_KEY_GAP = r"(?:\\[nr]|[^A-Za-z0-9+/]|(?<=\s)\+(?=\s)|//(?=\s)){1,30}"
_KEY_BODY = re.compile(rf"(?<![A-Za-z0-9+/])(?:[A-Za-z0-9+/]{{20,76}}{_KEY_GAP})?[A-Za-z0-9+/]{{60,76}}"
                       rf"(?:{_KEY_GAP}[A-Za-z0-9+/]{{60,76}}){{2,}}(?:{_KEY_GAP}[A-Za-z0-9+/]{{20,76}}={{0,2}})?(?![A-Za-z0-9+/])")


def redact_key_parts(text: str) -> str:
    """Remove pieces of private keys from a text that was cut out of a larger one: beginning, end, or lines between."""
    def gone(m: re.Match[str]) -> str:
        return REDACTED + "\n" * m.group(0).count("\n")

    text = _KEY_BEGIN.sub(gone, redact(text)[0])
    ends = [m.end() for m in _KEY_END.finditer(text)]
    if ends:
        text = REDACTED + "\n" * text.count("\n", 0, ends[-1]) + text[ends[-1]:]
    return _KEY_BODY.sub(gone, text)


def redact_start(text: str, max_chars: int, *, margin: int = 10_000) -> tuple[str, bool]:
    """The first ``max_chars`` characters of the redacted text, without redacting more of a long text than that takes.
    Also returns whether this is all of it.

    Redaction shortens the text, so more is read until enough remains. A key that the end of the piece cuts in two is
    recognised by its beginning."""
    size = max_chars + margin
    while size < len(text):
        cut = text.rfind("\n", 0, size)
        piece = redact(text[:cut if cut > size - margin else size - 500])[0]
        if key := _KEY_BEGIN.search(piece, max(0, len(piece) - 200)):  # too little of it is left to recognise it
            piece = piece[:key.start()]
        if len(piece) >= max_chars:
            return piece[:max_chars], False
        size *= 2
    whole = redact(text)[0]
    return whole[:max_chars], len(whole) <= max_chars


def redact(text: str) -> tuple[str, int]:
    """Redact secret-looking substrings. Returns (text, number_of_redactions)."""
    text, count = _without_keys(text)
    if "PRIVATE KEY" in text:
        text, n = _OPEN_KEY.subn(lambda m: REDACTED + "\n" * m.group(0).count("\n"), text)
        count += n
    if len(text) <= _BLOCK_CHARS:
        text, n = _redact_block(text)
        return text, count + n
    parts = [_redact_block(b) for b in _blocks(text)]
    return "".join(p for p, _ in parts), count + sum(n for _, n in parts)


def _without_keys(text: str) -> tuple[str, int]:
    """Private keys with their beginning and end, in one pass over the text. As one pattern, every beginning would search for its end again, and a
    text with many beginnings would keep the whole server busy for minutes. The number of lines stays, so line numbers after a key stay true."""
    assert SECRET_PATTERNS[0][0] == "private_key"  # the same thing as a pattern, for the scan of the repository
    ends = [m.end() for m in _KEY_END.finditer(text)]
    if not ends:
        return text, 0
    out: list[str] = []
    at = i = 0
    for m in _KEY_START.finditer(text):
        if m.start() < at:
            continue  # inside the key before
        while i < len(ends) and ends[i] <= m.end():
            i += 1
        if i == len(ends):
            break
        out += [text[at:m.start()], REDACTED, "\n" * text.count("\n", m.start(), ends[i])]
        at = ends[i]
    return "".join([*out, text[at:]]), len(out) // 3


def _redact_block(text: str) -> tuple[str, int]:
    count = 0
    for name, pat in SECRET_PATTERNS[1:]:
        if name.endswith("assignment"):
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
