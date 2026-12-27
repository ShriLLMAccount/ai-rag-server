"""airagctl with a stand-in for Docker that writes down how it is called. The real thing: scripts/migration_drill.py and CI."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conftest import docker_available

ROOT = Path(__file__).resolve().parents[2]
DOCKER = r"""#!/bin/bash
printf '%s\n' "$*" >> "$CALLS"
case "$*" in
    "version -f"*) echo 29.0.0 ;;
    "compose version --short") echo 2.30.0 ;;
    *"ps --all --quiet app"*) [[ -e $STATE/running ]] && echo c1; exit 0 ;;
    "inspect -f {{.State.Running}}"*) echo true ;;
    "inspect -f {{.RestartCount}}"*) echo 0 ;;
    "image inspect"*) [[ -e "$STATE/image-${3//[:\/]/_}" ]] ;;
    *"upgrade --dry-run") printf '{\n  "state": "current",\n  "schema": 7,\n  "newest": 7\n}\n' ;;
esac
"""


class Machine:
    def __init__(self, tmp: Path) -> None:
        self.dir, self.bin, self.state = tmp / "checkout", tmp / "bin", tmp / "state"
        for d in (self.dir, self.bin, self.state):
            d.mkdir()
        for f in ("airagctl", "compose.yaml", ".env.example"):
            shutil.copy2(ROOT / f, self.dir / f)
        (self.bin / "docker").write_text(DOCKER)
        (self.bin / "sudo").write_text('#!/bin/sh\necho sudo "$*" >> "$CALLS"\nexit 1\n')
        for f in self.bin.iterdir():
            f.chmod(0o755)
        self.log = tmp / "calls"
        self.log.touch()
        self.env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "CALLS": str(self.log), "STATE": str(self.state), "HOME": str(tmp)}

    def __call__(self, *args: str, stdin: str = "", **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.dir / "airagctl"), *args], input=stdin, capture_output=True, text=True, check=False, timeout=60, env={**self.env, **env})

    @property
    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def ready(self, tmp: Path, **more: Any) -> Path:
        """A configured machine with an image."""
        data = tmp / "data"
        data.mkdir(mode=0o700)
        settings = {"AIRAG_HOST_DATA_DIR": data, "AIRAG_UID": os.geteuid() or 1000, "AIRAG_GID": os.getegid() or 1000,
                    "AIRAG_UI_PORT": _free(), "AIRAG_WORKER_PORT": _free(), **more}
        if os.geteuid() == 0:
            os.chown(data, 1000, 1000)
        (self.dir / ".env").write_text("".join(f"{k}={v}\n" for k, v in settings.items()))
        (self.dir / ".env").chmod(0o600)
        (self.state / "image-airag_local").touch()
        return data


def _free() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def ctl(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def settings_of(ctl: Machine) -> dict[str, str]:
    return dict(re.findall(r"^([A-Za-z_]+)=(.*)$", (ctl.dir / ".env").read_text(), re.M))


@pytest.mark.parametrize("profile", ["minimal", "standard", "expanded"])
def test_init_writes_a_private_configuration_once(ctl: Machine, tmp_path: Path, profile: str) -> None:
    r = ctl("init", "--profile", profile, "--data-dir", str(tmp_path / "d"))
    assert r.returncode == 0, r.stderr
    env = ctl.dir / ".env"
    s = settings_of(ctl)
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert s["AIRAG_HOST_DATA_DIR"] == str(tmp_path / "d") and s["AIRAG_UID"] not in ("0", "")
    assert "AIRAG_SANDBOX_BACKEND" not in s, "the sandbox is off unless it is asked for"
    assert float(s["AIRAG_CPUS"]) <= (os.cpu_count() or 1) and re.fullmatch(r"\d+m", s["AIRAG_MEM_LIMIT"])
    assert (tmp_path / "d").is_dir() and stat.S_IMODE((tmp_path / "d").stat().st_mode) == 0o700
    env.write_text(env.read_text() + "AIRAG_LOG_LEVEL=DEBUG\n")
    before = env.read_bytes()
    again = ctl("init", "--profile", "minimal", "--data-dir", "/elsewhere")
    assert again.returncode == 0 and "stays as it is" in again.stdout
    assert env.read_bytes() == before and sorted(p.name for p in ctl.dir.iterdir()) == [".env", ".env.example", "airagctl", "compose.yaml"]


def test_init_with_a_sandbox_makes_a_token_and_does_not_show_it(ctl: Machine, tmp_path: Path) -> None:
    r = ctl("init", "--sandbox", "--data-dir", str(tmp_path / "d"))
    token = settings_of(ctl)["AIRAG_SANDBOX_BROKER_TOKEN"]
    assert len(token) >= 48 and token not in r.stdout + r.stderr
    assert ctl("init", "--profile", "minimal", "--sandbox").returncode == 0  # there is a configuration already
    (ctl.dir / ".env").unlink()
    r = ctl("init", "--profile", "minimal", "--sandbox")
    assert r.returncode == 2 and not (ctl.dir / ".env").exists()


@pytest.mark.parametrize("args", [("--uid", "0"), ("--uid", "me"), ("--data-dir", "/srv/my data"), ("--data-dir", "/srv/$HOME"), ("--profile", "huge"), ("--what",)])
def test_init_refuses_what_would_not_work(ctl: Machine, args: tuple[str, ...]) -> None:
    r = ctl("init", *args)
    if args == ("--uid", "0"):  # never as root: it takes the usual user instead
        assert settings_of(ctl)["AIRAG_UID"] == "1000"
    else:
        assert r.returncode == 2 and not (ctl.dir / ".env").exists() and "error:" in r.stderr


def test_a_dry_run_changes_nothing(ctl: Machine, tmp_path: Path) -> None:
    r = ctl("--dry-run", "init", "--data-dir", str(tmp_path / "d"))
    assert r.returncode == 0 and "would write" in r.stdout and not (tmp_path / "d").exists() and not (ctl.dir / ".env").exists()
    ctl.ready(tmp_path)
    for cmd in (["start"], ["stop"], ["uninstall"], ["build"], ["prune", "1"], ["upgrade"], ["create-admin", "x"]):
        r = ctl(*cmd, "--dry-run")
        assert r.returncode == 0, (cmd, r.stderr)
    changing = [c for c in ctl.calls if re.search(r"\b(up|stop|down|rm|tag|build|create)\b", c.replace("compose.yaml", "")) and "--dry-run" not in c]
    assert changing == []


def test_the_configuration_is_read_and_never_executed(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    with (ctl.dir / ".env").open("a") as fh:
        fh.write(f"AIRAG_LOG_LEVEL=$(touch {tmp_path}/pwned)\nAIRAG_CPUS=`touch {tmp_path}/pwned`\nAIRAG_MEM_LIMIT='$(touch {tmp_path}/pwned)'\n")
    ctl("preflight")
    ctl("status")
    ctl("start", "--dry-run")
    assert not (tmp_path / "pwned").exists()


def test_settings_are_read_as_compose_reads_them(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    port = _free()
    for line in (f"AIRAG_UI_PORT={port}", f'AIRAG_UI_PORT="{port}"', f"AIRAG_UI_PORT='{port}'  # mine", f"  export AIRAG_UI_PORT={port}   # mine"):
        with (ctl.dir / ".env").open("a") as fh:
            fh.write(line + "\n")
        assert f"127.0.0.1:{port}" in ctl("health").stdout, line
    assert "127.0.0.1:1234" in ctl("health", AIRAG_UI_PORT="1234").stdout  # the environment comes first


def test_start_explains_what_is_wrong_and_starts_nothing(ctl: Machine, tmp_path: Path) -> None:
    data = ctl.ready(tmp_path)
    env = ctl.dir / ".env"
    good = env.read_text()

    def refused(change: str, message: str) -> None:
        env.write_text(good + change)
        r = ctl("start")
        assert r.returncode == 1 and message in r.stderr, (change, r.stdout, r.stderr)

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        refused(f"AIRAG_UI_PORT={s.getsockname()[1]}\n", "in use by another program")
    refused("AIRAG_UID=4242\n", "sudo chown -R 4242")
    refused("AIRAG_CPUS=4096\n", "Docker would refuse")
    refused("AIRAG_HOST_DATA_DIR=relative\n", "absolute path")
    refused(f"AIRAG_HOST_DATA_DIR={tmp_path}/none\n", "sudo install -d")
    refused("AIRAG_SANDBOX_BACKEND=broker\nAIRAG_SANDBOX_BROKER_TOKEN=short\n", "AIRAG_SANDBOX_BROKER_TOKEN")
    assert not any(" up " in c for c in ctl.calls) and not any(c.startswith("sudo") for c in ctl.calls)
    assert data.is_dir() and not list(data.iterdir())


def test_uninstall_keeps_data_and_configuration(ctl: Machine, tmp_path: Path) -> None:
    data = ctl.ready(tmp_path)
    (data / "airag.db").write_text("synthetic")
    assert ctl("uninstall").returncode == 1, "without a terminal it needs --yes"
    assert not any("down" in c for c in ctl.calls)
    r = ctl("--yes", "uninstall")
    assert r.returncode == 0 and (data / "airag.db").read_text() == "synthetic" and (ctl.dir / ".env").exists()
    assert "image rm airag:local" in ctl.calls and not any("sandbox:latest" in c for c in ctl.calls if c.startswith("image rm"))
    assert not any("-v" in c.split() or "--volumes" in c for c in ctl.calls if "down" in c)


def test_only_one_of_them_changes_something_at_a_time(ctl: Machine, tmp_path: Path) -> None:
    import fcntl

    ctl.ready(tmp_path)
    with (ctl.dir / "airagctl").open() as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        r = ctl("stop")
        assert r.returncode == 1 and "another ./airagctl" in r.stderr
        assert ctl("backups").returncode == 0


def test_unknown_commands_and_missing_configuration(ctl: Machine) -> None:
    assert ctl("deploy").returncode == 2 and ctl().returncode == 2 and ctl("--what").returncode == 2
    for cmd in (["start"], ["backup"], ["upgrade"], ["restore", "x"], ["diagnostics"]):
        r = ctl(*cmd)
        assert r.returncode == 1 and "./airagctl init" in r.stderr, cmd
    assert ctl("help").returncode == 0
    assert ctl("rollback").returncode == 1


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck is not installed")
def test_shellcheck() -> None:
    r = subprocess.run(["shellcheck", str(ROOT / "airagctl")], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker is not available")
def test_compose_keeps_the_security_defaults(tmp_path: Path) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "AIRAG_HOST_DATA_DIR": str(tmp_path), "AIRAG_UID": "1234", "AIRAG_WORKER_PORT": "9999"}

    def config(*profile: str) -> dict[str, Any]:
        r = subprocess.run(["docker", "compose", "--env-file", "/dev/null", *profile, "config", "--format", "json"], cwd=ROOT, env=env,
                           capture_output=True, text=True, check=True)
        return dict(json.loads(r.stdout)["services"])

    assert set(config()) == {"app"}, "the sandbox is optional"
    services = config("--profile", "sandbox")
    for name, s in services.items():
        assert not s.get("privileged") and s["cap_drop"] == ["ALL"] and s["read_only"] and s["user"].split(":")[0] == "1234", name
        assert "no-new-privileges:true" in s["security_opt"] and s.get("network_mode") != "host", name
        assert all(p["host_ip"] == "127.0.0.1" for p in s.get("ports", [])), name
    app = services["app"]
    assert not any("docker.sock" in v["source"] for v in app["volumes"])
    assert app["environment"]["AIRAG_SANDBOX__BACKEND"] == "disabled"
    assert app["environment"]["AIRAG_WORKER_PORT"] == "8081" and {p["target"] for p in app["ports"]} == {8080, 8081}  # not the port of the host
    assert not services["sandbox-broker"].get("ports")
