"""RC10D.2B, section 6: what ``airagctl`` finds out before it stops a version that works, and what it does when a step fails.

EVIDENCE LEVEL: the real script with the stand-in for Docker of test_rc7_airagctl.py, which here also has a database schema and recovery points. With real
images: scripts/upgrade_drill.py and CI."""

from __future__ import annotations

from pathlib import Path

import pytest

from integration.test_rc7_airagctl import Machine, ctl  # noqa: F401 - a fixture
from integration.test_rc7_data_safety import airag
from rc10d2b_tools import choose, world

POINT = "airag-before-upgrade-20260101T000000Z.tar.gz"
MORE = r"""
schema() { cat "$STATE/schema" 2>/dev/null || echo 7; }
case "$*" in
    *"upgrade --dry-run") [[ ! -e $STATE/incomplete ]] || { echo "error: a backup of this data would be incomplete: --accept-incomplete-backup" >&2; exit 1; }
        printf '{\n  "schema": %s,\n  "newest": 9\n}\n' "$(schema)"; exit ;;
    *"upgrade --accept-incomplete-backup --dry-run") printf '{\n  "schema": %s,\n  "newest": 9\n}\n' "$(schema)"; exit ;;
    *"app upgrade" | *"app upgrade --accept-incomplete-backup") [[ ! -e $STATE/upgrade-fails ]] || exit 1; echo 9 >"$STATE/schema"; exit ;;
    *"backup recovery-point "*) if [[ -e $STATE/older ]]; then echo "airag backup: error: invalid choice: 'recovery-point'" >&2; exit 2; fi
        if [[ -e $STATE/no-point ]]; then echo "error: there is no usable backup" >&2; exit 1; fi
        echo "note: another one is damaged" >&2; cat "$STATE/point" 2>/dev/null || echo "POINT"; exit ;;
    *" reconcile --json") [[ ! -e $STATE/reconcile ]] || cat "$STATE/reconcile"; exit ;;
    *"backup verify "*) [[ ! -e $STATE/damaged ]] || exit 1; exit ;;
    *"backup restore "*"--force") [[ ! -e $STATE/restore-fails ]] || { echo "error: no space" >&2; exit 1; }; echo 7 >"$STATE/schema"; exit ;;
esac
""".replace("POINT", POINT)


@pytest.fixture
def machine(ctl: Machine, tmp_path: Path) -> Machine:  # noqa: F811
    """Version one runs, with schema 7; version two needs 9."""
    ctl.ready(tmp_path)
    docker = ctl.bin / "docker"
    first = 'case "$*" in\n'
    docker.write_text(docker.read_text().replace(first, MORE + first, 1))
    (ctl.state / "running").write_text("sha:one\n")
    (ctl.state / "schema").write_text("7\n")
    ctl.set_image(f"airag-new:{_project(ctl)}", "sha:two")
    ctl.server = ctl.answer()  # type: ignore[attr-defined]
    return ctl


def _project(m: Machine) -> str:
    """The name that Compose gives, as the script works it out."""
    r = m("--dry-run", "upgrade", "--no-build")
    return r.stdout.split("airag-previous:")[1].split()[0]


def schema(m: Machine) -> str:
    return (m.state / "schema").read_text().strip()


def stops(m: Machine) -> int:
    return sum(c.endswith(" stop") for c in m.calls)


def running(m: Machine) -> str:
    return (m.state / "running").read_text().strip()


def test_an_upgrade_and_the_way_back(machine: Machine) -> None:
    r = machine("upgrade", "--no-build")
    assert r.returncode == 0 and (running(machine), schema(machine)) == ("sha:two", "9"), r.stdout + r.stderr
    r = machine("--yes", "rollback")
    assert r.returncode == 0 and (running(machine), schema(machine)) == ("sha:one", "7"), r.stdout + r.stderr
    asked = next(i for i, c in enumerate(machine.calls) if "recovery-point" in c)
    assert f"--schema 7 --prefer {POINT}" in machine.calls[asked]
    assert [c for c in machine.calls[asked:] if c.endswith(" stop") or "--force" in c][0].endswith(" stop"), "looked for while the application still ran"


def test_defect_a_rollback_without_a_usable_backup_does_not_begin(machine: Machine) -> None:
    """Until RC10D.2B the application was stopped first, and the damaged backup was met afterwards."""
    assert machine("upgrade", "--no-build").returncode == 0
    (machine.state / "no-point").touch()
    n = stops(machine)
    r = machine("--yes", "rollback")
    assert r.returncode == 1 and "no usable backup" in r.stdout and "Nothing was changed" in r.stdout, r.stdout + r.stderr
    assert (stops(machine), running(machine), schema(machine)) == (n, "sha:two", "9") and not any("--force" in c for c in machine.calls)


def test_defect_the_backup_that_the_record_names_is_not_taken_if_another_one_is_the_good_one(machine: Machine) -> None:
    assert machine("upgrade", "--no-build").returncode == 0
    good = POINT.replace("20260101", "20251231")
    (machine.state / "point").write_text(good + "\n")
    assert machine("--yes", "rollback").returncode == 0
    assert any(f"restore /data/backups/{good} --force" in c for c in machine.calls) and not any(f"restore /data/backups/{POINT}" in c for c in machine.calls)


@pytest.mark.parametrize("damaged", [False, True])
def test_defect_an_image_from_before_is_asked_in_the_words_that_it_knows(machine: Machine, damaged: bool) -> None:
    """The version after the upgrade may be older than this script, and has no ``recovery-point``. Its backup is verified at least."""
    assert machine("upgrade", "--no-build").returncode == 0
    (machine.state / "older").touch()
    if damaged:
        (machine.state / "damaged").touch()
    n = stops(machine)
    r = machine("--yes", "rollback")
    assert any(f"backup verify /data/backups/{POINT}" in c for c in machine.calls)
    assert (r.returncode, running(machine), stops(machine)) == ((1, "sha:two", n) if damaged else (0, "sha:one", n + 1)), r.stdout


def test_defect_a_rollback_waits_for_the_reconciliation_that_the_older_version_does_not_know(machine: Machine, tmp_path: Path) -> None:
    """RC10D.2A and older ignore the wait and would send to providers at once. The answer is the one of the real command."""
    world(tmp_path / "first")
    assert airag(tmp_path / "first", "backup", "create", "--output", str(tmp_path / "b.tar.gz")).returncode == 0
    assert airag(tmp_path / "second", "backup", "restore", str(tmp_path / "b.tar.gz")).returncode == 0
    waits = airag(tmp_path / "second", "reconcile", "--json").stdout
    choose(tmp_path / "second", "own_network")
    offline = airag(tmp_path / "second", "reconcile", "--json").stdout
    assert machine("upgrade", "--no-build").returncode == 0
    n = stops(machine)
    (machine.state / "reconcile").write_text(waits)
    r = machine("--yes", "rollback")
    assert r.returncode == 1 and "waits for a reconciliation" in r.stderr and (stops(machine), running(machine)) == (n, "sha:two"), r.stdout + r.stderr
    (machine.state / "reconcile").write_text(offline)  # every version since RC9 respects that
    assert machine("--yes", "rollback").returncode == 0 and running(machine) == "sha:one"


def test_defect_a_restore_that_fails_leaves_the_present_version_running(machine: Machine) -> None:
    assert machine("upgrade", "--no-build").returncode == 0
    (machine.state / "restore-fails").touch()
    (machine.state / "running").write_text("sha:two\n")
    r = machine("--yes", "rollback")
    assert r.returncode == 1 and "was not restored" in r.stdout and schema(machine) == "9", r.stdout
    assert machine.calls[-1].endswith("up --detach --no-build") or any(c.endswith("up --detach --no-build") for c in machine.calls[-6:])
    (machine.state / "restore-fails").unlink()
    assert machine("--yes", "rollback").returncode == 0 and (running(machine), schema(machine)) == ("sha:one", "7"), "it can be repeated"


def test_defect_an_upgrade_with_an_incomplete_backup_needs_a_decision_before_anything_is_stopped(machine: Machine) -> None:
    (machine.state / "incomplete").touch()
    n = stops(machine)
    r = machine("upgrade", "--no-build")
    assert r.returncode == 1 and "nothing was changed" in r.stdout and (stops(machine), running(machine), schema(machine)) == (n, "sha:one", "7"), r.stdout
    r = machine("upgrade", "--no-build", "--accept-incomplete-backup")
    assert r.returncode == 0 and schema(machine) == "9" and any(c.endswith("app upgrade --accept-incomplete-backup") for c in machine.calls), r.stdout


def test_an_upgrade_that_fails_returns_by_itself(machine: Machine) -> None:
    (machine.state / "upgrade-fails").touch()
    r = machine("upgrade", "--no-build")
    assert r.returncode == 1 and "the previous version runs again" in r.stdout and (running(machine), schema(machine)) == ("sha:one", "7"), r.stdout
    assert not any("--force" in c for c in machine.calls), "the data was never changed"


def test_defect_undoing_a_restore_that_cannot_work_does_not_stop_the_application(machine: Machine) -> None:
    docker = machine.bin / "docker"
    docker.write_text(docker.read_text().replace('case "$*" in\n', 'case "$*" in\n    *"undo-restore"*"--dry-run") echo "error: it belongs to a newer version" >&2; exit 1 ;;\n', 1))
    n = stops(machine)
    r = machine("--yes", "undo-restore")
    assert r.returncode == 1 and "was not stopped" in r.stderr and stops(machine) == n


def test_new_commands_are_passed_on(machine: Machine) -> None:
    for args, call in ((("verify", POINT, "--trial-restore"), f"backup verify /data/backups/{POINT} --trial-restore"), (("--yes", "prune", "2", "--imported"), "backup prune --keep 2 --imported"),
                       (("reconcile", "--spent-today", "far=1", "--confirm"), "reconcile --spent-today far=1 --confirm"), (("--dry-run", "reconcile", "--confirm"), "reconcile")):
        assert machine(*args).returncode == 0 and machine.calls[-1].endswith(f"airag {call}") or machine.calls[-1].endswith(f"app {call}"), (args, machine.calls[-2:])
    assert machine("verify").returncode == 2 and machine("prune", "0").returncode == 2
