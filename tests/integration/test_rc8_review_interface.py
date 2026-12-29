"""RC8: findings of the review of the interface that can be checked without a browser.

EVIDENCE LEVEL: the application through its HTTP interface, and the text of the interface's own files. What a person sees and clicks
is in tests/e2e/provider_walk.cjs. No model is involved.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from airag.providers.base import ErrorCode, ProviderConfig, in_words
from airag.providers.status import STATES, setup_of

ROOT = Path(__file__).resolve().parents[2]
JS = ROOT / "frontend" / "static" / "js"


def test_the_questions_of_the_sample_project_can_be_shown_again(client: Any) -> None:
    made = client.post("/api/projects/sample").json()
    again = client.get("/api/projects/sample").json()
    assert again == {k: made[k] for k in ("questions", "agent_request", "test_command")} and len(again["questions"]) == 9
    client.patch(f"/api/projects/{made['id']}", json={"settings": {"test_command": ["pytest"]}}).raise_for_status()
    [listed] = client.get("/api/projects").json()
    assert listed["settings"] == {"sample": True, "test_command": ["pytest"]}  # known as the sample, whatever it is called
    own = client.post("/api/projects", json={"name": "Mine", "settings": {"sample": True}}).json()
    assert "sample" not in own["settings"]


def test_the_model_that_is_suggested_for_a_notebook_is_one_that_the_notebooks_know() -> None:
    import airag_runtime as rt

    entry = re.search(r'"Notebook \(Kaggle, Colab\), by hand": \{(.*?)\n\s*note:', (JS / "providers.js").read_text(), re.S)
    assert entry
    model = re.search(r'model: "([^"]+)"', entry[1])
    assert model and rt.match_model(model[1])


@pytest.mark.parametrize("state", sorted(set(STATES) - {"unknown"}))
def test_every_state_of_a_provider_has_a_colour(state: str) -> None:
    kinds = re.search(r"const STATE_KIND = \{(.*?)\};", (JS / "providers.js").read_text(), re.S)
    assert kinds and re.search(rf"\b{state}:", kinds[1])


@pytest.mark.parametrize("state", ["charged", "unusable", "offline", "auth_failed", "no_credential", "quota", "rate_limited"])
def test_every_state_that_needs_somebody_says_what_to_do(state: str) -> None:
    assert f'case "{state}": return' in (JS / "providers.js").read_text()
    assert f'"{state}"' in re.findall(r"\[[^\]]*\]\.includes\(\(prov\.status", (JS / "chat.js").read_text())[0]  # above a conversation too


@pytest.mark.parametrize(("code", "message", "said"), [
    (ErrorCode.RATE_LIMITED, "rate limited: try later", "rate limited: try later"),
    (ErrorCode.CONTEXT_LENGTH, "the prompt is too long", "context length: the prompt is too long"),
])
def test_errors_are_told_in_words(code: ErrorCode, message: str, said: str) -> None:
    assert in_words(code, message) == said


def test_a_context_that_only_limits_prompts_does_not_undo_a_test() -> None:
    def setup(kind: str, **model: Any) -> str:
        return setup_of(ProviderConfig(id="p", kind=kind, display_name="p", locality="local", base_url="http://127.0.0.1:9",
                                       config={"models": [{"id": "m", **model}]} if model else {}), "m")

    assert setup("openai_compatible") == setup("openai_compatible", context_length=4096)
    assert setup("openai_compatible") != setup("openai_compatible", native_tools=True)
    # For Ollama it is part of the request, and more of it needs more memory; 8192 is what is asked for without a setting.
    assert setup("ollama") == setup("ollama", context_length=8192) != setup("ollama", context_length=32768)
