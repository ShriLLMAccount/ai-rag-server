"""Files that a deployment relies on stay complete and consistent with each other."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def locked(name: str) -> dict[str, tuple[str, int]]:
    """Package: version and number of hashes."""
    out: dict[str, tuple[str, int]] = {}
    current = ""
    for line in (ROOT / name).read_text().splitlines():
        if m := re.match(r"([A-Za-z0-9._-]+)==([^ ;\\]+)", line):
            current = m[1].lower().replace("_", "-")
            out[current] = (m[2], 0)
        elif "--hash=sha256:" in line:
            v, n = out[current]
            out[current] = (v, n + 1)
    return out


def test_the_lock_file_fits_the_declared_dependencies() -> None:
    from packaging.requirements import Requirement

    have = locked("requirements.lock")
    assert all(n for _, n in have.values()), "every package has hashes"
    for text in tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]:
        r = Requirement(text)
        version, _ = have[r.name.lower().replace("_", "-")]
        assert r.specifier.contains(version, prereleases=True), f"{text}, but the lock file has {version}: make it again, see its first lines"


def test_compiled_dependencies_are_locked_for_both_architectures() -> None:
    """A wheel for x86-64, one for ARM64 and more: fewer hashes would mean that the file was made for one machine only."""
    have = locked("requirements.lock")
    assert have["numpy"][1] > 20 and have["pydantic-core"][1] > 20


def test_every_variable_of_compose_is_explained_in_the_example() -> None:
    used = set(re.findall(r"\$\{(AIRAG_[A-Z_]+|DOCKER_GID)", (ROOT / "compose.yaml").read_text()))
    explained = set(re.findall(r"^#? ?([A-Z_]+)=", (ROOT / ".env.example").read_text(), re.M))
    assert used - explained == set()


def test_the_example_holds_no_credentials() -> None:
    for line in (ROOT / ".env.example").read_text().splitlines():
        if re.match(r"#? ?AIRAG_(KEY_|.*TOKEN|GITHUB)", line):
            assert "=replace-" in line, line


@pytest.mark.parametrize("image", ["Dockerfile", "sandbox/Dockerfile"])
def test_base_images_are_pinned_and_not_bound_to_one_architecture(image: str) -> None:
    text = "\n".join(line for line in (ROOT / image).read_text().splitlines() if not line.lstrip().startswith("#"))
    assert re.search(r"@sha256:[0-9a-f]{64}", text)
    assert "--platform" not in text
    assert "amd64" not in text


def test_the_unit_keeps_the_service_in_its_place() -> None:
    text = (ROOT / "deploy/systemd/airag.service").read_text()
    for line in ("NoNewPrivileges=yes", "ProtectSystem=strict", "ProtectHome=yes", "CapabilityBoundingSet=", "User=airag"):
        assert f"\n{line}\n" in text
    assert "AIRAG_HOST=" not in text, "the application listens on 127.0.0.1 unless it is told otherwise"


def test_defect_memory_that_was_given_back_is_used_again() -> None:
    """By default the C library keeps separate pools for up to eight threads per processor core. They filled up with gaps: the
    application grew by 40 MB per hour under load, and only a restart gave the memory back (docs/rc7/STABILITY_TEST_REPORT.md)."""
    assert re.search(r"^\s+MALLOC_ARENA_MAX=2 MALLOC_MMAP_THRESHOLD_=131072 ", (ROOT / "Dockerfile").read_text(), re.M)
    assert "\nEnvironment=MALLOC_ARENA_MAX=2 MALLOC_MMAP_THRESHOLD_=131072\n" in (ROOT / "deploy/systemd/airag.service").read_text()
