"""The acceptance journeys A to T, one after the other in one installation that begins with data written by 0.1.0rc8.

EVIDENCE LEVEL: the application runs as a process of its own (``airag serve``) and is operated with a real browser. It is killed in the middle of work and
started again; commands run in the real sandbox. The models are small servers with fixed answers (tests/fixtures/acceptance_world.py): no model runs, and
nothing outside this computer is asked.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import zipfile
from pathlib import Path

import httpx
import pytest

from conftest import TEST_PASSWORD, docker_available
from e2e.test_browser import _playwright_available
from fixtures import office_files as made
from fixtures.acceptance_world import Installation, make_control, make_model, unpack_as_installation
from fixtures.agent_harness import CALC
from fixtures.servers import LiveServer
from integration.test_rc7_data_safety import airag
from integration.test_rc9_milestones import SPEC

pytestmark = [pytest.mark.browser, pytest.mark.slow]
RC8 = Path(__file__).parents[1] / "fixtures" / "rc8_data"
FACTS = json.loads((RC8 / "facts.json").read_text())


def _sandbox() -> bool:
    return docker_available() and subprocess.run(["docker", "image", "inspect", "airag-sandbox:latest"], capture_output=True, check=False).returncode == 0


def _files(folder: Path) -> Path:
    folder.mkdir()
    (folder / "boats.md").write_text("# Boats\n\nThe Heron has room for 12 passengers.\n")
    (folder / "crew.docx").write_bytes(made.docx(made.para("Crew", "berschrift1") + made.para("The Tern sails with a crew of three.")))
    (folder / "tool.exe").write_bytes(b"MZ\x90\x00" + bytes(200))
    for name, more in (("calc.zip", {}), ("hostile.zip", {"../outside.py": "print('must never be written')\n"})):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            for path, text in {**CALC, **more}.items():
                z.writestr(path, text)
        (folder / name).write_bytes(archive.getvalue())
    return folder


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
@pytest.mark.skipif(not _sandbox(), reason="Docker or the sandbox image is not available")
def test_acceptance_journeys(tmp_path: Path) -> None:
    old = tmp_path / "installed" / "data"
    unpack_as_installation(RC8 / "backup.tar.gz", old)
    restored = tmp_path / "restored"
    r = airag(restored, "backup", "restore", str(RC8 / "backup.tar.gz"))
    assert r.returncode == 0 and "SIGN-IN WAITS" in r.stdout, r.stdout + r.stderr
    common = {"AIRAG_SANDBOX__BACKEND": "docker", "AIRAG_SANDBOX__UID": str(os.getuid() or 1000), "AIRAG_KEY_OUTSIDE": "no-key-" + "x" * 12}
    app, second, shots = Installation(old, **common), Installation(restored, **common), tmp_path / "screenshots"
    shots.mkdir()
    try:
        app.start()
        second.start()  # which brings the data of RC8 up to date
        r = airag(restored, "user", "confirm", "--all", "--yes")  # on another machine the passwords of a backup wait for that (RC10D.3A)
        assert r.returncode == 0, r.stderr
        with LiveServer(make_model("ada")) as ada, LiveServer(make_model("bea")) as bea, LiveServer(make_model("vec")) as vec, LiveServer(make_control(app)) as control:
            env = {**os.environ, "BASE": app.url, "RESTORED": second.url, "CONTROL": control.url, "ADA": ada.url, "BEA": bea.url, "VEC": vec.url, "OUT": str(shots),
                   "AIRAG_E2E_USER": FACTS["username"], "AIRAG_E2E_PASSWORD": TEST_PASSWORD, "FACTS": json.dumps(FACTS), "FILES": str(_files(tmp_path / "files")), "SPEC": SPEC}
            with open(shots / "walk.txt", "w") as told:  # a file, so that it can be read while the walk goes on
                walk = subprocess.run(["node", str(Path(__file__).with_name("acceptance_walk.cjs"))], env=env, stdout=told, stderr=subprocess.STDOUT, timeout=900, check=False)
            said = (shots / "walk.txt").read_text()
            print(said)
            held = httpx.get(ada.url + "/seen", trust_env=False).json()
        assert walk.returncode == 0 and "FAIL" not in said, f"{said}\n{app.log.read_text()[-3000:]}\nscreenshots: {shots}"
        assert held["chats"] > 0
        done = {line.split()[1] for line in said.splitlines() if line.startswith("OK")}
        assert set("ABCDEFGHIJKLMNOPQRST") <= done, sorted(set("ABCDEFGHIJKLMNOPQRST") - done)
        assert not list(tmp_path.rglob("outside.py"))
    finally:
        app.end()
        second.end()
