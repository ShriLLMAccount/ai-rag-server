"""The sample project and the command that tries a provider with it (0.1.0rc8).

EVIDENCE LEVEL: simulated provider and a loopback server with prepared answers; the application, its HTTP interface and the temporary
installation are real. Results with real models are in docs/rc8/LOCAL_INFERENCE.md.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from airag import cli, sample
from airag.core.context import build_context
from airag.ops import trial
from airag.providers.base import ProviderConfig
from conftest import TEST_PASSWORD, login, make_settings
from fixtures.fake_inference import make_fake_inference
from fixtures.servers import LiveServer
from integration.test_rc3_embedding_consistency import make_fake_embeddings


def write_sample(root: Path) -> None:
    for path, text in sample.files().items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


def test_the_sample_project_has_exactly_the_defects_that_it_is_meant_to_have(tmp_path: Path) -> None:
    write_sample(tmp_path)
    q = sample.questions()
    task = q["agent"]
    argv = [sys.executable, *task["test"][1:]]
    r = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert r.returncode == 1 and "failures=1" in r.stderr and "test_a_group_of_ten_gets_the_discount" in r.stderr
    f = tmp_path / task["file"]
    assert f.read_text().count(task["find"]) == 1
    f.write_text(f.read_text().replace(task["find"], task["replace"]))
    assert subprocess.run(argv, cwd=tmp_path, capture_output=True, check=False).returncode == 0


def test_every_expected_answer_stands_in_a_named_source_and_the_others_nowhere() -> None:
    files, q = sample.files(), sample.questions()
    for x in [*q["questions"], q["follow_up"]]:
        if x.get("unanswerable"):
            continue
        for e in x["expect"]:
            assert any(any(alt in files[s] for alt in ([e] if isinstance(e, str) else e)) for s in x["sources"]), x["ask"]
    everything = " ".join(files.values()).lower()
    assert "dog" not in everything and "captain" not in everything


def test_the_sample_project_is_one_call_away(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    p = client.post("/api/projects/sample").json()
    assert p["classification"] == "public" and len(p["questions"]) == 9 and "group of exactly ten" in p["agent_request"]
    assert client.post(f"/api/projects/{p['id']}/index").json()["indexed"] == len(sample.files())
    got = client.get(f"/api/projects/{p['id']}/files/content", params={"path": "config/desk.toml"}).json()
    assert got["content"] == sample.files()["config/desk.toml"]


@pytest.mark.parametrize(("text", "right"), [
    ("The sources do not say what a dog costs.", True), ("There is no information about dogs.", True), ("I don’t know.", True), ("I can't answer this.", True),
    ("A dog costs 3 crowns.", False), ("", False),
])
def test_an_answer_that_admits_not_to_know(text: str, right: bool) -> None:
    q = {"id": "dog", "ask": "?", "unanswerable": True}
    assert trial.judge(q, {"status": "complete", "content": text})["right"] is right


def test_a_guess_after_the_admission_is_not_right() -> None:
    """Real answers of a small model, 2026-12-29."""
    q = next(x for x in sample.questions()["questions"] if x["id"] == "captain")
    said = "The name of the captain is not explicitly mentioned."
    guessed = said + " However, the duty manager, Oddny Falk, decides on cancelled sailings, which implies that the captain is Falk."
    assert [trial.judge(q, {"status": "complete", "content": t})["right"] for t in (said, guessed)] == [True, False]


def test_judging_keeps_source_and_answer_apart() -> None:
    q = {"id": "price", "ask": "?", "expect": ["12.50", ["48", "24"]], "sources": ["a.md"]}
    right, elsewhere = {"citations": [{"path": "a.md"}]}, {"citations": [{"path": "b.md"}]}
    got = [trial.judge(q, {"status": s, "content": t, **c}) for s, t, c in (
        ("complete", "It is 12,50, until 24 hours before.", right), ("complete", "It is 12.50, until 24 hours before.", elsewhere),
        ("complete", "It is 11.00.", right), ("interrupted", "It is 12.50, until 48", right))]
    assert [(g["completed"], g["source"], g["right"]) for g in got] == [
        (True, True, True), (True, False, True), (True, True, False), (False, True, False)]


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    settings = make_settings(tmp_path)
    ctx = build_context(settings)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: settings)
    yield ctx
    ctx.db.close()


def test_a_trial_with_the_simulated_provider_never_claims_a_model(installed: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "r.md"
    assert cli.main(["try", "simulated", "--agent", "--report", str(out)]) == 0
    screen, text = capsys.readouterr().out, out.read_text()
    assert "No model was involved" in screen and "Simulated: no model was involved" in text and "no model was asked" in text
    assert "coding agent: waits for approval of a plan" in screen and "cancelling: cancelled" in screen
    assert installed.db.scalar("SELECT COUNT(*) FROM projects") == 0 and installed.providers.usage_today("simulated")["requests"] == 0


def test_a_trial_with_a_server_and_a_report_without_private_things(installed: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with LiveServer(make_fake_inference()) as srv, LiveServer(make_fake_embeddings()) as emb:
        for pid, name, url in (("acme-llm", "Acme cellar", srv.url), ("acme-emb", "Acme attic", emb.url)):
            installed.providers.upsert(ProviderConfig(
                id=pid, kind="openai_compatible", display_name=name, locality="private_remote", base_url=f"{url}/v1",
                approved_classifications=["private"], config={"trust_env_proxy": False, "default_model": "fake-model", "max_retries": 0}))
        args = ["try", "acme-llm", "--embed-provider", "acme-emb", "--embed-model", "fake-embed", "--report", str(tmp_path / "r.json")]
        assert cli.main(args) == 3  # nothing leaves this computer without --yes
        asked = capsys.readouterr().out
        assert "Acme cellar (private_remote) and Acme attic (private_remote)" in asked and "invented sample project" in asked
        cli.main([*args, "--yes"])
    screen = capsys.readouterr().out
    report = json.loads((tmp_path / "r.json").read_text())
    steps = {s["name"]: s["ok"] for s in report["steps"]}
    assert steps["generation"] and steps["embedding model"] and steps["vectors"] and steps["search without the embedding model"], screen
    assert all(x["completed"] for x in report["questions"]) and report["verdict"]["answers"] != "10 of 10"
    text = json.dumps(report).lower()
    assert "acme" not in text and "127.0.0.1" not in text and report["provider"]["locality"] == "private_remote"


def test_a_trial_stops_early_if_the_model_does_not_answer(installed: Any, capsys: pytest.CaptureFixture[str]) -> None:
    installed.providers.upsert(ProviderConfig(id="off", kind="openai_compatible", display_name="off", locality="local", base_url="http://127.0.0.1:9/v1",
                                              approved_classifications=["public"], config={"trust_env_proxy": False, "default_model": "m", "max_retries": 0}))
    assert cli.main(["try", "off"]) == 1
    screen = capsys.readouterr().out
    assert "FAILED  network" in screen and "Sample project" not in screen and "works together: NO" in screen
    assert cli.main(["try", "nobody"]) == 2


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_trial_that_is_ended_from_outside_cleans_up_and_counts(installed: Any, tmp_path: Path, sig: signal.Signals) -> None:
    """Its requests went to the same account, so the daily limit has to know them."""
    temp = tmp_path / "temp"
    temp.mkdir()
    data = str(installed.settings.data_dir)
    env = {k: v for k, v in os.environ.items() if not k.startswith("AIRAG_")} | {
        "AIRAG_DATA_DIR": data, "TMPDIR": str(temp), "PYTHONPATH": f"{Path(cli.__file__).parents[1]}{os.pathsep}{os.environ['PYTHONPATH']}"}
    with LiveServer(make_fake_inference(hold_after=1)) as srv:  # the trial cannot be over before the signal, however fast the computer is
        installed.providers.upsert(ProviderConfig(id="s", kind="openai_compatible", display_name="s", locality="local", base_url=f"{srv.url}/v1",
                                                  approved_classifications=["public"], config={"trust_env_proxy": False, "default_model": "fake-chat-1"}))
        p = subprocess.Popen([sys.executable, "-m", "airag.cli", "try", "s"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             # a shell starts background jobs with Ctrl+C ignored, and programs started by them inherit that
                             preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))
        assert p.stdout is not None
        for line in p.stdout:
            if "generation" in line:
                break
        assert list(temp.glob("airag-try-*"))
        p.send_signal(sig)
        rest = p.communicate(timeout=60)[0]
    assert p.returncode == 1 and "Stopped" in rest and "Traceback" not in rest, rest
    assert not list(temp.glob("airag-try-*"))
    assert installed.providers.usage_today("s")["requests"] > 0
