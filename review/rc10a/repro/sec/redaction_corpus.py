"""Redaction measured with a synthetic list of credential formats (false negatives) and of ordinary text and code (false positives).

Demonstrates an existing defect: quoted keys as in JSON, Python dicts and JavaScript objects ("password": "...") are not recognised,
although the same assignment without quotes around the key is. All values are invented.
Run: AIRAG_SRC=<repo root> python redaction_corpus.py
"""
import os, sys
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.core.redaction import redact   # noqa: E402

A = "Zk3Wq9Lm2Xv7Bn5Rt8Yc1Pd6Hs4Jf0Gu"          # invented
H = "3f9a1c7e5b2d8f604a1b3c5d7e9f0a2b4c6d8e0f"
SECRETS = {
    # --- provider keys, by their published form
    "openai/openrouter sk-": "sk-or-v1-" + H + H[:24], "anthropic": "sk-ant-api03-" + A + A, "google AIza": "AIza" + A + "abc",
    "groq gsk_": "gsk_" + A + A[:20], "github ghp_": "ghp_" + A + "abcd", "github_pat_": "github_pat_" + A + "_" + A, "hf_": "hf_" + A + "ab",
    "aws access key id": "AKIA" + "ABCDEFGH23456789", "slack xoxb": "xo" "xb-1234567890-" + A, "stripe": "sk_live_" + A, "gitlab glpat-": "glpat-" + A[:20], "npm_": "npm_" + A + "abcd",
    "pypi-": "pypi-AgEIcHlwaS5vcmc" + A + A, "xai-": "xai-" + A + A, "google oauth GOCSPX-": "GOCSPX-" + A[:28], "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0." + A,
    "airag session": "s_" + A + "abcdefghijk", "tailscale": "tskey-auth-kABCDEF1CNTRL-" + A, "private key": "-----BEGIN " "PRIVATE KEY-----\n" + (A + A + "\n") * 5 + "-----END PRIVATE KEY-----",
    # --- unspecific values, recognised only by their name
    "env PASSWORD=": "DB_PASSWORD=" + A[:16], "yaml password:": "password: " + A[:16], "yaml token:": "token: " + A, "env GITHUB_TOKEN=": "GITHUB_TOKEN=" + A, "env DB_PASS=": "DB_PASS=" + A[:16],
    "json \"password\":": '{"user": "x", "password": "' + A[:16] + '"}', "json \"api_key\":": '{"api_key": "' + H + '"}', "json \"client_secret\":": '{"client_secret": "' + A + '"}',
    "python dict 'password':": "cfg = {'password': '" + A[:16] + "'}", "js object quoted key": 'const c = { "apiKey": "' + H + '" };', "js object plain key": 'const c = { apiKey: "' + H + '" };',
    "toml api_key =": 'api_key = "' + H + '"', "go := ": 'apiKey := "' + H + '"', "ruby =>": ":password => '" + A[:16] + "'", "xml element": "<password>" + A[:16] + "</password>",
    "header Authorization: Bearer": "Authorization: Bearer " + A + A[:8], "header x-api-key": "x-api-key: " + H, "curl -u": "curl -u admin:" + A[:16] + " https://example.invalid/",
    "url user:pass@": "postgres://app:" + A[:16] + "@db.example.invalid/x", "url token@": "https://" + A + "@git.example.invalid/x", "url ?api_key=": "https://example.invalid/?api_key=" + H,
    "german Passwort:": "Passwort: " + A[:16], "netrc": "machine x login y password " + A[:16], "azure AccountKey=": "AccountKey=" + A + A + "==",
    "password with a space inside quotes": 'password = "two words ' + A[:8] + '"', "7 characters": "password=Zk3Wq9L",
}
VALUES = [A[:16], H, A, A[:20], A[:28]]
# Ordinary content that must stay as it is: (text, reason)
PLAIN = [
    "password = get_password_from_user()", "token = request.headers.get('X')", "self.password = password_hash", "api_key = os.environ['API_KEY']", "password: str = Field(min_length=12)",
    "secret_santa = participants[0]", "client_secret: Optional[SecretStr]", "if password != confirmation:", "const password = document.querySelector('#pw').value", "password_file = '/run/secrets/db'",
    "def check(password=None, retries=3):", "The password: something you should remember", "api_key=config.api_key", "passwords = load_wordlist(path)", "assert password == expected_password",
    "SECRET_KEY = settings.SECRET_KEY", "secretary: Johanna Beispielmann", "https://example.invalid:8080/path" "@2x.png", "mailto:someone@example.invalid", "s_" + "a_long_python_name_that_has_more_than_forty_chars",
    "s" "k-learn-compatible-estimators-guide", "x = eyJust_a_name.eyJust.other", "sha256: " + H, "commit " + H, "password reset link: https://example.invalid/reset",
]
missed = []
print("--- formats of credentials: what is left of them")
for name, text in SECRETS.items():
    out, n = redact(text)
    core = max((v for v in VALUES if v in text), key=len, default=text[-12:])
    left = core in out or (n == 0)
    if left:
        missed.append(name)
    print(f"{'MISSED ' if left else 'removed'} {name}")
print("--- ordinary text and code: what is changed")
changed = 0
for text in PLAIN:
    out, n = redact(text)
    if out != text:
        changed += 1; print("CHANGED", repr(text), "->", repr(out))
print(f"\ncredential formats: {len(SECRETS)}, missed: {len(missed)}; ordinary lines: {len(PLAIN)}, changed: {changed}")
pairs = [("password", A[:16]), ("api_key", H), ("client_secret", A), ("access_token", A)]
bare = sum(redact(f'{k}: "{v}"')[1] for k, v in pairs); quoted = sum(redact(f'"{k}": "{v}"')[1] for k, v in pairs)
print(f"DEFECT  same assignments: {bare}/{len(pairs)} recognised without quotes around the key, {quoted}/{len(pairs)} with them (JSON)" if quoted < bare else "PASS    JSON keys are recognised")
