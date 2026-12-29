"""airagctl with a stand-in for Docker that writes down how it is called. The real thing: scripts/migration_drill.py and CI."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from conftest import docker_available

ROOT = Path(__file__).resolve().parents[2]
DOCKER = r"""#!/bin/bash
# An image is a file with its id; "running" holds the id of the container's image.
printf '%s\n' "$*" >> "$CALLS"
# "docker compose run" passes every signal on to the container, also those that were ignored when it was started. So does this.
if [[ -n $SLOW && $* == *"$SLOW" ]]; then
    python3 -c 'import signal, sys, time; signal.signal(signal.SIGHUP, lambda *_: sys.exit(129)); print("slow", file=open(sys.argv[1], "w")); time.sleep(1)' "$STATE/slow" || exit
fi
file() { printf '%s/image-%s' "$STATE" "${1//[:\/]/_}"; }
id_of() { if [[ $1 == sha:* ]]; then grep -qrx "$1" "$STATE" && echo "$1"; else cat "$(file "$1")" 2>/dev/null; fi; }
used() { printf '%s' "${AIRAG_IMAGE:-airag:local}"; }
case "$*" in
    "version -f"*) echo 29.0.0 ;;
    "compose version --short") echo 2.30.0 ;;
    "buildx version") [[ ! -e $STATE/no-buildx ]] ;;
    *"config -q") if [[ -e $STATE/config-error ]]; then cat "$STATE/config-error" >&2; exit 15; fi ;;
    *"ps --all --quiet app"*)
        n=$(($(cat "$STATE/asked" 2>/dev/null || echo 0) + 1)); echo $n >"$STATE/asked"
        if ((n >= ${BUSY_FROM:-999} && n < ${BUSY_UNTIL:-999})); then echo "Error response from daemon: No such container: 4f1c" >&2; exit 1; fi
        [[ ! -e $STATE/config-error ]] || { cat "$STATE/config-error" >&2; exit 15; }; [[ -e $STATE/running ]] && echo c1; exit 0 ;;
    "inspect -f {{.State.Running}}"*) echo true ;;
    "inspect -f {{.RestartCount}}"*) echo 0 ;;
    "inspect -f {{.Image}}"*) cat "$STATE/running" ;;
    "inspect -f {{index .Config.Labels"*) cat "$STATE/working_dir" 2>/dev/null ;;
    "image inspect -f {{index .Config.Labels"*) [[ -e $STATE/old-version ]] || echo 1 ;;
    "image inspect -f"*) id_of "$5" ;;
    "image inspect"*) id_of "$3" >/dev/null ;;
    *" stop") if [[ -e $STATE/stop-fails ]]; then exit 9; fi ;;
    "tag "*) id_of "$2" >"$STATE/new" && mv "$STATE/new" "$(file "$3")" ;;
    "image rm"*) rm -f "$(file "$3")" ;;
    *" up "*) id_of "$(used)" >"$STATE/running" ;;
    *"upgrade --dry-run") printf '{\n  "state": "current",\n  "schema": 7,\n  "newest": 7\n}\n' ;;
    *"backup import "*) cat >"$STATE/imported"; echo "imported and verified: ${IMPORTED_AS:-${*##* }}" ;;
    *" try "*) printf 'Provider\n  ok      network\n\n# Trial with the sample project\n\n| a | b |\n'; exit "${TRY_CODE:-0}" ;;
    *"backup list"*) echo "airag-before-upgrade-20260101T000000Z.tar.gz 1 bytes" ;;
    *"exec sha256sum"*) echo "$(printf archive | sha256sum | cut -d' ' -f1)  x" ;;
    *"exec cat"*) printf archive ;;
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

    def __call__(self, *args: str, stdin: str = "", cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.dir / "airagctl"), *args], input=stdin, capture_output=True, text=True, check=False, timeout=60, cwd=cwd,
                              env={**self.env, **env})

    def image(self, name: str) -> str:
        f = self.state / f"image-{name.replace(':', '_')}"
        return f.read_text().strip() if f.exists() else ""

    def set_image(self, name: str, image_id: str) -> None:
        (self.state / f"image-{name.replace(':', '_')}").write_text(image_id + "\n")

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
        self.set_image("airag:local", "sha:one")
        return data

    def answer(self) -> HTTPServer:
        """The application on the port of this machine: always healthy."""
        class Healthy(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_: Any) -> None:
                pass

        srv = HTTPServer(("127.0.0.1", int(settings_of(self)["AIRAG_UI_PORT"])), Healthy)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv


def _until(ready: Callable[[], bool], timeout_s: float = 20) -> bool:
    end = time.monotonic() + timeout_s
    while not ready() and time.monotonic() < end:
        time.sleep(0.02)
    return ready()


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
def test_a_file_that_is_restored_is_always_the_one_that_was_named(ctl: Machine, tmp_path: Path) -> None:
    """There may be an older backup with the same name, so the file is imported, and the name that the import gives it is used."""
    ctl.ready(tmp_path)
    usb = tmp_path / "usb"
    usb.mkdir()
    (usb / "backup.tar.gz").write_bytes(b"the newer one")
    for name, cwd in ((str(usb / "backup.tar.gz"), None), ("backup.tar.gz", usb), ("./backup.tar.gz", usb)):
        r = ctl("--yes", "restore", name, cwd=cwd, IMPORTED_AS="backup-2.tar.gz")
        assert r.returncode == 0, r.stderr
        assert (ctl.state / "imported").read_bytes() == b"the newer one"
        assert ctl.calls[-1].endswith("backup restore /data/backups/backup-2.tar.gz --force"), ctl.calls[-3:]
        (ctl.state / "imported").unlink()
    assert ctl("--yes", "restore", "backup.tar.gz").returncode == 0 and not (ctl.state / "imported").exists()  # a name, not a file here


def test_the_restore_says_what_comes_back(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    r = ctl("restore", "x.tar.gz")
    assert r.returncode == 1 and "passwords" in r.stderr and not any("--force" in c and "--dry-run" not in c for c in ctl.calls)


def test_paths_are_those_of_the_person(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    usb = tmp_path / "usb"
    usb.mkdir()
    before = sorted(p.name for p in ctl.dir.iterdir())
    r = ctl("export-backup", "airag-backup-20260101T000000Z.tar.gz", ".", cwd=usb)
    assert r.returncode == 0 and str(usb) in r.stdout, r.stderr
    assert (usb / "airag-backup-20260101T000000Z.tar.gz").read_bytes() == b"archive"
    assert ctl("diagnostics", "report.json", cwd=usb).returncode == 0 and (usb / "report.json").is_file()
    assert ctl("--dry-run", "diagnostics", "other.json", cwd=usb).returncode == 0 and not (usb / "other.json").exists()
    assert sorted(p.name for p in ctl.dir.iterdir()) == before


def test_secrets_of_the_configuration_are_not_shown(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path, AIRAG_KEY_ACME_BANK="sentinel-secret")
    (ctl.state / "config-error").write_text('failed to read .env: line 9: unterminated quoted value "sentinel-secret\n')
    for cmd in ("preflight", "start", "check-config"):
        r = ctl(cmd)
        assert r.returncode == 1 and "sentinel" not in r.stdout + r.stderr and "line 9" in r.stdout + r.stderr, r
    (ctl.state / "config-error").unlink()
    r = ctl("diagnostics")
    assert r.returncode == 0 and "ACME" not in r.stdout and '"other_settings_in_env_file": 1' in r.stdout


@pytest.mark.parametrize("line", ["AIRAG_UI_PORT: 19181", "AIRAG_HOST_DATA_DIR=${HOME}/data", 'AIRAG_IMAGE="$X:local"'])
def test_what_compose_reads_differently_is_refused(ctl: Machine, tmp_path: Path, line: str) -> None:
    ctl.ready(tmp_path)
    env = ctl.dir / ".env"
    env.write_text(env.read_text() + f"AIRAG_KEY_X='a$b'\n# AIRAG_CPUS=$X\n{line}\n")
    r = ctl("start")
    assert r.returncode == 1 and "line 8" in r.stderr and not any(" up " in c for c in ctl.calls), r.stderr


def test_a_second_checkout_does_not_take_over_the_first(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    first = tmp_path / "first"
    first.mkdir()
    (first / "compose.yaml").touch()
    (ctl.state / "running").write_text("sha:one\n")
    (ctl.state / "working_dir").write_text(f"{first}\n")
    for cmd in (["create-admin", "x"], ["start"], ["stop"], ["backup"]):
        r = ctl("--yes", *cmd, stdin="synthetic-password-1\n")
        assert r.returncode == 1 and str(first) in r.stderr and "COMPOSE_PROJECT_NAME" in r.stderr, (cmd, r.stderr)
    assert not any(w in c for c in ctl.calls for w in (" up ", " stop", " run ", " exec "))
    (first / "compose.yaml").unlink()  # it was moved: this is its new place
    assert ctl("stop").returncode == 0


def test_an_installation_that_was_started_through_a_link_is_the_same_one(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(ctl.dir)
    (ctl.state / "running").write_text("sha:one\n")
    (ctl.state / "working_dir").write_text(f"{link}\n")  # what "docker compose up" notes when it is called there
    r = ctl("stop")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("cmd", ["start", "stop", "restart", "status", "backup", "check-config", "upgrade"])
def test_a_mistake_in_the_configuration_is_always_said(ctl: Machine, tmp_path: Path, cmd: str) -> None:
    ctl.ready(tmp_path)
    (ctl.state / "config-error").write_text('failed to read .env: line 7: unterminated quoted value "SECRET\n')
    r = ctl("--yes", cmd)
    assert r.returncode == 1 and "line 7" in r.stderr and "SECRET" not in r.stdout + r.stderr, (r.stdout, r.stderr)


def test_little_space_does_not_keep_the_application_from_starting(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    (ctl.bin / "df").write_text("#!/bin/sh\necho 'Filesystem 1024-blocks Used Available Capacity Mounted on'\necho 'x 1000000 700000 296960 71% /'\n")
    (ctl.bin / "df").chmod(0o755)
    (ctl.state / "running").write_text("sha:one\n")  # it holds its ports itself
    srv = ctl.answer()
    try:
        for cmd in ("start", "restart"):
            r = ctl(cmd)
            assert r.returncode == 0 and "290 MB free" in r.stdout + r.stderr and any(" up " in c for c in ctl.calls), (cmd, r.stdout, r.stderr)
    finally:
        srv.shutdown()
    ctl.set_image("airag-new:airag", "sha:two")
    r = ctl("--yes", "upgrade", "--no-build")
    assert r.returncode == 1 and "290 MB free" in r.stderr and "nothing was changed" in r.stderr  # this needs the space


def test_a_docker_without_buildx_is_found_before_the_build(ctl: Machine, tmp_path: Path) -> None:
    (ctl.state / "no-buildx").touch()
    r = ctl("preflight")
    assert r.returncode == 1 and "buildx" in r.stdout


def test_an_older_version_is_recognised(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    (ctl.state / "old-version").touch()
    for cmd in (["backups"], ["prune", "3"], ["cleanup"], ["diagnostics"], ["undo-restore"]):
        r = ctl("--yes", *cmd)
        assert r.returncode == 1 and "older than this script" in r.stderr and "./airagctl upgrade" in r.stderr, (cmd, r.stderr)
    assert ctl("--yes", "restore", "x.tar.gz").returncode == 0
    assert ctl.calls[-1].endswith("backup restore /data/backups/x.tar.gz --force --target-dir /data")
    assert ctl("backup").returncode == 0 and ctl("verify", "x.tar.gz").returncode == 0


def test_the_way_back_is_the_version_that_ran(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    (ctl.state / "running").write_text("sha:one\n")
    ctl.set_image("airag:local", "sha:two")  # built before the upgrade was asked for
    ctl.set_image("airag-new:airag", "sha:two")
    srv = ctl.answer()
    try:
        r = ctl("--yes", "upgrade", "--no-build")
        assert r.returncode == 0, r.stdout + r.stderr
        assert (ctl.image("airag-previous:airag"), ctl.image("airag:local"), (ctl.state / "running").read_text()) == ("sha:one", "sha:two", "sha:two\n")
        ctl.set_image("airag-new:airag", "sha:two")
        again = ctl("--yes", "upgrade", "--no-build")
        assert again.returncode == 0 and "already" in again.stdout and ctl.image("airag-previous:airag") == "sha:one"
        env = ctl.dir / ".env"
        text = env.read_text()
        env.write_text(text + "AIRAG_IMAGE=airag:other\n")
        ctl.set_image("airag:other", "sha:two")
        r = ctl("--yes", "rollback", AIRAG_IMAGE="airag:other")
        assert r.returncode == 1 and "Set it back" in r.stdout + r.stderr and (ctl.state / "running").read_text() == "sha:two\n"
        env.write_text(text)
        ctl.set_image("airag:local", "sha:one")  # a first attempt was killed after it had exchanged the names
        r = ctl("--yes", "rollback")
        assert r.returncode == 0, r.stdout + r.stderr
        assert (ctl.state / "running").read_text() == "sha:one\n" and "undone=" in (ctl.dir / ".airagctl" / "upgrade").read_text()
    finally:
        srv.shutdown()


@pytest.mark.parametrize("step", ["upgrade --dry-run", " stop", "app backup create --before-upgrade", "app upgrade", "app backup list", "--remove-orphans"])
def test_an_upgrade_survives_the_loss_of_the_connection(ctl: Machine, tmp_path: Path, step: str) -> None:
    ctl.ready(tmp_path)
    (ctl.state / "running").write_text("sha:one\n")
    ctl.set_image("airag-new:airag", "sha:two")
    srv = ctl.answer()
    try:
        p = subprocess.Popen([str(ctl.dir / "airagctl"), "--yes", "upgrade", "--no-build"], env={**ctl.env, "SLOW": step}, start_new_session=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert _until(lambda: (ctl.state / "slow").exists() and (ctl.state / "slow").read_text() == "slow\n")
        os.killpg(p.pid, signal.SIGHUP)
        said = p.communicate(timeout=60)[0]
        assert p.returncode == 0 and "Upgraded" in said and (ctl.state / "running").read_text() == "sha:two\n", said
        assert "Upgraded" in (ctl.dir / ".airagctl" / "last.log").read_text()
    finally:
        srv.shutdown()


def test_an_upgrade_never_ends_without_a_word(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    (ctl.state / "running").write_text("sha:one\n")
    ctl.set_image("airag-new:airag", "sha:two")
    (ctl.state / "stop-fails").touch()
    r = ctl("--yes", "upgrade", "--no-build")
    said = r.stdout + r.stderr
    assert r.returncode == 9 and "may be stopped" in said and "To go on: ./airagctl upgrade" in said, said


def test_defect_docker_is_asked_again_while_it_removes_a_container(ctl: Machine, tmp_path: Path) -> None:
    """A repeated upgrade could end without a word right after the first one had been killed: Docker was still removing its container."""
    ctl.ready(tmp_path)
    srv = ctl.answer()

    def attempt(command: str, **busy: str) -> tuple[subprocess.CompletedProcess[str], int]:
        (ctl.state / "asked").unlink(missing_ok=True)
        r = ctl("--yes", *command.split(), **busy)
        return r, int((ctl.state / "asked").read_text())

    def before() -> None:
        (ctl.state / "running").write_text("sha:one\n")
        ctl.set_image("airag:local", "sha:one")
        ctl.set_image("airag-new:airag", "sha:two")
        shutil.rmtree(ctl.dir / ".airagctl", ignore_errors=True)

    try:
        before()
        questions = attempt("upgrade --no-build")[1]
        assert questions >= 3
        for n in range(1, questions + 1):
            before()
            r, asked = attempt("upgrade --no-build", BUSY_FROM=str(n), BUSY_UNTIL=str(n + 1))
            assert r.returncode == 0 and asked == questions + 1 and (ctl.state / "running").read_text() == "sha:two\n", (n, r.stdout + r.stderr)
            r, _ = attempt("rollback", BUSY_FROM=str(n), BUSY_UNTIL=str(n + 1))
            assert r.returncode == 0 and (ctl.state / "running").read_text() == "sha:one\n", (n, r.stdout + r.stderr)
        for n in range(1, questions + 1):  # it does not answer any more: that is said, and nothing is changed
            before()
            r, _ = attempt("upgrade --no-build", BUSY_FROM=str(n))
            assert r.returncode == 1 and "error: " in r.stderr and (ctl.state / "running").read_text() == "sha:one\n", (n, r.stdout + r.stderr)
    finally:
        srv.shutdown()


def test_an_upgrade_goes_on_when_nobody_reads_what_it_says(ctl: Machine, tmp_path: Path) -> None:
    """``ssh machine ./airagctl --yes upgrade``: without a terminal there is no signal when the connection drops, only a closed pipe."""
    ctl.ready(tmp_path)
    (ctl.state / "running").write_text("sha:one\n")
    ctl.set_image("airag-new:airag", "sha:two")
    srv = ctl.answer()
    try:
        p = subprocess.Popen([str(ctl.dir / "airagctl"), "--yes", "upgrade", "--no-build"], env={**ctl.env, "SLOW": "upgrade --dry-run"},
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert p.stdout is not None and p.stdout.readline()
        p.stdout.close()
        assert p.wait(timeout=60) == 0 and (ctl.state / "running").read_text() == "sha:two\n"
        assert "Upgraded" in (ctl.dir / ".airagctl" / "last.log").read_text()
    finally:
        srv.shutdown()


def test_the_data_of_before_a_restore_is_not_deleted_without_a_question(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    r = ctl("cleanup", "--previous-data")
    assert r.returncode == 1 and "--yes" in r.stderr and not any("cleanup" in c for c in ctl.calls)


def test_a_provider_is_tried_in_the_container_and_the_report_lands_with_the_person(ctl: Machine, tmp_path: Path) -> None:
    ctl.ready(tmp_path)
    (here := tmp_path / "here").mkdir()
    assert ctl("try").returncode == 2 and ctl("try", "--agent").returncode == 2
    r = ctl("try", "laptop", "--embed-model", "e", "--doc-prefix", "search_document: ", "--report", "r.md", cwd=here)
    assert r.returncode == 0, r.stderr
    assert (here / "r.md").read_text() == "# Trial with the sample project\n\n| a | b |\n"
    assert any(c.endswith("airag try laptop --embed-model e --doc-prefix search_document:  --report -") or c.endswith(
        "app try laptop --embed-model e --doc-prefix search_document:  --report -") for c in ctl.calls), ctl.calls
    # 3: it wants --yes, because the provider is outside. That is no failure of the script, but not a success either.
    r = ctl("try", "cloud", cwd=here, TRY_CODE="3")
    assert r.returncode == 3 and not any(c.endswith("--yes") for c in ctl.calls)
    ctl("try", "cloud", "--yes", cwd=here)
    assert ctl.calls[-1].endswith("try cloud --yes")


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck is not installed; CI runs it in the lint job in any case")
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
