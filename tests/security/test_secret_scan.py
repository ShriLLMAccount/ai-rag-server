"""The repository secret scanner: detection, history coverage, masking and the reviewed ignore list.

Secret-shaped values are assembled at runtime so that this file itself never contains one.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FAKE_AWS = "AKIA" + "Q" * 4 + "7" * 12           # shape of an AWS access key id (not a real key)
FAKE_GH = "gh" + "p_" + "a1B2" * 9                 # shape of a GitHub token (not a real token)
FAKE_EMAIL = "someone" + "@" + "mailhost" + ".net"  # shape of a personal address (fictional)


def _repo(tmp_path: Path) -> Path:
    """A throwaway git repository with a copy of the scanner and its pattern module."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "backend" / "airag" / "core").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "secret_scan.py", repo / "scripts")
    for rel in ("backend/airag/__init__.py", "backend/airag/core/__init__.py", "backend/airag/core/redaction.py"):
        shutil.copy(ROOT / rel, repo / rel)
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path)}
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"],
                 ["config", "user.name", "t"], ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", *args], cwd=repo, check=True, env=env)
    return repo


def _git(repo: Path, *args: str) -> None:
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(repo.parent)}
    subprocess.run(["git", *args], cwd=repo, check=True, env=env)


def _scan(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(repo / "scripts" / "secret_scan.py"), *args],
                          cwd=repo, capture_output=True, text=True, check=False)


@pytest.fixture(scope="module", autouse=True)
def _need_git() -> None:
    if not shutil.which("git"):
        pytest.skip("git not installed")


def test_clean_repository_passes(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert _scan(repo).returncode == 0
    assert _scan(repo, "--history").returncode == 0


def test_detects_secrets_and_masks_output(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "config.py").write_text(f'KEY = "{FAKE_AWS}"\nTOKEN = "{FAKE_GH}"\nowner = "{FAKE_EMAIL}"\n')
    _git(repo, "add", "config.py")
    staged = _scan(repo, "--staged")
    assert staged.returncode == 1
    r = _scan(repo)
    assert r.returncode == 1
    assert "aws_access_key" in r.stdout and "github_token" in r.stdout and "email_address" in r.stdout
    assert FAKE_AWS not in r.stdout and FAKE_GH not in r.stdout  # values are masked


def test_history_scan_finds_secrets_removed_later(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "leak.txt").write_text(FAKE_AWS + "\n")
    _git(repo, "add", "leak.txt")
    _git(repo, "commit", "-qm", "oops")
    _git(repo, "rm", "-q", "leak.txt")
    _git(repo, "commit", "-qm", "remove")
    assert _scan(repo).returncode == 0           # gone from the working tree...
    r = _scan(repo, "--history")                 # ...but not from history
    assert r.returncode == 1 and "aws_access_key" in r.stdout


def test_placeholders_and_reviewed_fingerprints_are_not_findings(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "doc.md").write_text("api_key = replace-me\nhttps://user:<token>@host.example.invalid/x\n"
                                 "contact admin@example.com\nssh://git@github.com/a/b.git\n"
                                 "reserved-tld test address: dev@build.test\n")
    (repo / "fixture.py").write_text(f'BAD = "{FAKE_GH}"\n')
    _git(repo, "add", "doc.md", "fixture.py")  # the working-tree scan covers tracked files
    r = _scan(repo)
    assert r.returncode == 1 and r.stdout.count("\n") == 1  # only the token, not the placeholders
    fp = r.stdout.strip().rsplit("[", 1)[1].rstrip("]")
    (repo / ".secret-scan-ignore").write_text(f"{fp}  # reviewed test fixture\n")
    assert _scan(repo).returncode == 0


def test_this_repository_is_clean() -> None:
    for args in ([], ["--history"]):
        r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "secret_scan.py"), *args],
                           cwd=ROOT, capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stdout + r.stderr


def test_opt_in_pre_commit_hook_blocks_secret_commits(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    hooks = repo / "scripts" / "git-hooks"
    hooks.mkdir()
    shutil.copy(ROOT / "scripts" / "git-hooks" / "pre-commit", hooks / "pre-commit")
    (hooks / "pre-commit").chmod(0o755)
    _git(repo, "config", "core.hooksPath", "scripts/git-hooks")
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(tmp_path),
           "PATH": f"{Path(sys.executable).parent}:/usr/local/bin:/usr/bin:/bin"}

    (repo / "settings.py").write_text(f'TOKEN = "{FAKE_GH}"\n')
    _git(repo, "add", "settings.py")
    blocked = subprocess.run(["git", "commit", "-qm", "leak"], cwd=repo, env=env, capture_output=True, text=True,
                             check=False)
    assert blocked.returncode != 0
    assert "github_token" in blocked.stdout + blocked.stderr
    assert FAKE_GH not in blocked.stdout + blocked.stderr

    (repo / "settings.py").write_text('TOKEN = "env:EXAMPLE_TOKEN"\n')
    _git(repo, "add", "settings.py")
    ok = subprocess.run(["git", "commit", "-qm", "clean"], cwd=repo, env=env, capture_output=True, text=True,
                        check=False)
    assert ok.returncode == 0, ok.stdout + ok.stderr
