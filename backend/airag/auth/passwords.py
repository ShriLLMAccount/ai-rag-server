"""Password hashing with scrypt (stdlib, memory-hard).

Format: ``scrypt$<log2_n>$<r>$<p>$<salt_b64>$<hash_b64>``.

One that waits for a confirmation after a restore has ``held$`` in front. This stands in the value itself, and not beside it, because then it goes wherever the
account goes (into backups, to other machines, through interrupted operations), and no version of the application accepts it by mistake: one that does not know the
prefix sees a hash that no password matches.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_LOG2_N = 15  # N = 32768 -> ~32 MiB with r=8
_R = 8
_P = 1
_DKLEN = 32
_MAXMEM = 128 * 1024 * 1024

MIN_PASSWORD_LENGTH = 12


class PasswordPolicyError(ValueError):
    pass


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > 1024:
        raise PasswordPolicyError("password is too long")
    if password.strip() != password:
        raise PasswordPolicyError("password must not start or end with whitespace")


def hash_password(password: str, *, log2_n: int = _LOG2_N) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**log2_n, r=_R, p=_P, dklen=_DKLEN, maxmem=_MAXMEM
    )
    return "$".join(
        [
            "scrypt",
            str(log2_n),
            str(_R),
            str(_P),
            base64.b64encode(salt).decode(),
            base64.b64encode(dk).decode(),
        ]
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, log2_n, r, p, salt_b64, hash_b64 = encoded.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=2 ** int(log2_n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
            maxmem=_MAXMEM,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk, expected)


HELD = "held$"


def held(encoded: object) -> bool:
    """Whether this password came back with a restore, and nobody on the machine has confirmed yet that it is still the right one."""
    return str(encoded).startswith(HELD)


def hold(encoded: str) -> str:
    return encoded if held(encoded) else HELD + encoded


def released(encoded: str) -> str:
    return encoded.removeprefix(HELD)


def readable(encoded: object) -> bool:
    """Whether a password can match it at all, now or after a confirmation. One that is damaged would lock its owner out."""
    try:
        scheme, log2_n, r, p, salt, key = released(str(encoded)).split("$")
        return scheme == "scrypt" and 0 < int(log2_n) < 25 and int(r) > 0 and int(p) > 0 and len(base64.b64decode(salt, validate=True)) >= 8 and len(base64.b64decode(key, validate=True)) >= 16
    except ValueError:
        return False


# A precomputed hash used to equalize timing when the username does not exist.
_DUMMY_HASH: str | None = None


def dummy_verify(password: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
    verify_password(password, _DUMMY_HASH)
