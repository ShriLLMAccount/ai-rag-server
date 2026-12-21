"""Data classification and provider-approval rules.

Classifications (least to most restrictive):

* ``public``     – may be sent to any enabled provider approved for public data.
* ``private``    – personal/unpublished data; only providers explicitly
                   approved for ``private``.
* ``sensitive``  – confidential data; only providers explicitly approved for
                   ``sensitive``.
* ``local_only`` – must never leave hardware the operator controls; only
                   providers with ``locality == "local"`` that are approved
                   for ``local_only``.

A request's effective classification is the most restrictive classification
of everything it contains (conversation, project, attachments and retrieved
chunks). Providers declare an explicit *set* of approved classifications;
there is no implicit "higher approval implies lower" rule so that approvals
are always visible and deliberate. Approving a higher level automatically
implies the lower levels for convenience only when the operator says so via
:func:`expand_approvals`.
"""

from __future__ import annotations

from collections.abc import Iterable

CLASSIFICATIONS = ("public", "private", "sensitive", "local_only")
_RANK = {c: i for i, c in enumerate(CLASSIFICATIONS)}

LOCALITIES = ("local", "private_remote", "cloud", "worker_pool")


class ClassificationError(ValueError):
    pass


def validate_classification(value: str) -> str:
    if value not in _RANK:
        raise ClassificationError(f"invalid classification {value!r}; expected one of {CLASSIFICATIONS}")
    return value


def rank(value: str) -> int:
    return _RANK[validate_classification(value)]


def most_restrictive(values: Iterable[str | None]) -> str:
    best = "public"
    for v in values:
        if v is None:
            continue
        if rank(v) > rank(best):
            best = v
    return best


def expand_approvals(approved: Iterable[str]) -> list[str]:
    """Return approvals plus all lower levels (opt-in helper for admin UI)."""
    top = max((rank(a) for a in approved), default=-1)
    return [c for c in CLASSIFICATIONS if rank(c) <= top]


def validate_approvals(approved: Iterable[str], locality: str) -> list[str]:
    approved = sorted({validate_classification(a) for a in approved}, key=rank)
    if locality not in LOCALITIES:
        raise ClassificationError(f"invalid locality {locality!r}")
    if "local_only" in approved and locality != "local":
        raise ClassificationError("only providers with locality 'local' may be approved for local_only data")
    return approved


def provider_allows(approved: Iterable[str], locality: str, classification: str) -> bool:
    classification = validate_classification(classification)
    approved_set = set(approved)
    if classification == "local_only" and locality != "local":
        return False
    return classification in approved_set
