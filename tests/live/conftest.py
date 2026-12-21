"""Opt-in live tests: never run in ordinary CI, never need credentials in the repository.

Each module skips itself unless the matching environment variables are set. Keys are read from the environment
variable *named* by ``AIRAG_LIVE_<X>_KEY_ENV`` so the value never appears in a command line or a report.
"""

from __future__ import annotations

import os

import pytest


def env_or_skip(*names: str) -> list[str]:
    vals = [os.environ.get(n, "") for n in names]
    if not all(vals):
        pytest.skip("live test: set " + ", ".join(names) + " (see docs/rc3/PROVIDER_COMPATIBILITY.md)")
    return vals


def key_ref(prefix: str) -> str:
    name = os.environ.get(f"AIRAG_LIVE_{prefix}_KEY_ENV", "")
    return f"env:{name}" if name else ""
