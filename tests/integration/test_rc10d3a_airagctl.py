"""RC10D.3A: accounts with ``airagctl``, on the host and without a browser. The real script with the stand-in for Docker, see test_rc7_airagctl.py and test_rc10d2b_airagctl.py."""

from __future__ import annotations

from integration.test_rc7_airagctl import Machine, ctl  # noqa: F401 - a fixture
from integration.test_rc10d2b_airagctl import machine, running  # noqa: F401 - a fixture


def answers(m: Machine, command: str, said: str) -> None:
    docker = m.bin / "docker"
    docker.write_text(docker.read_text().replace('case "$*" in\n', f'case "$*" in\n    *"{command}") echo "{said}"; exit ;;\n', 1))


def passed(m: Machine, call: str) -> bool:
    return any(c.endswith(call) for c in m.calls)


def test_accounts_are_managed_on_the_host(machine: Machine) -> None:  # noqa: F811
    for args in (("list",), ("disable", "bob"), ("enable", "bob"), ("grant-admin", "bob"), ("revoke-admin", "bob"), ("allow-push", "bob"), ("deny-push", "bob"), ("sessions", "bob"),
                 ("end-sessions", "--everybody"), ("confirm", "bob", "carol"), ("confirm",)):
        r = machine("user", *args)
        assert r.returncode == 0 and passed(machine, " ".join(("airag", "user", *args))), (args, r.stderr, machine.calls[-2:])
    assert machine("user").returncode == 0 and machine.calls[-1].endswith("user list")
    for wrong in (("invent",), ("create",), ("set-password", "--admin")):
        assert machine("user", *wrong).returncode == 2


def test_a_password_is_in_no_list_of_processes(machine: Machine) -> None:  # noqa: F811
    for args, call in ((("set-password", "bob"), "user set-password bob --password-stdin"), (("create", "--admin", "dora"), "user create --admin dora --password-stdin")):
        r = machine("user", *args, stdin="a-long-synthetic-password\n")
        assert r.returncode == 0 and passed(machine, call), r.stderr
        assert "a-long-synthetic-password" not in "\n".join(machine.calls) + r.stdout + r.stderr


def test_what_concerns_everybody_or_cannot_be_undone_is_asked_first(machine: Machine) -> None:  # noqa: F811
    for args, call in ((("confirm", "--all"), "user confirm --all --yes"), (("remove", "bob", "--transfer-to", "alice"), "user remove bob --transfer-to alice --yes")):
        r = machine("user", *args)
        assert r.returncode != 0 and not passed(machine, call), (r.stdout, r.stderr)
        assert machine("--yes", "user", *args).returncode == 0 and passed(machine, call)
    n = len(machine.calls)
    r = machine("--dry-run", "user", "disable", "bob")
    assert "would run: airag user disable bob" in r.stdout and not any(c.endswith("user disable bob") for c in machine.calls[n:])


def test_a_rollback_says_who_waits_and_what_the_earlier_version_cannot_do(machine: Machine) -> None:  # noqa: F811
    assert machine("upgrade", "--no-build").returncode == 0
    answers(machine, " user list", "bob admin=False disabled=False sign-in=waits for a confirmation")
    r = machine("--yes", "rollback")
    assert r.returncode == 0 and "Accounts wait for a confirmation" in r.stdout + r.stderr and running(machine) == "sha:one", r.stdout + r.stderr
