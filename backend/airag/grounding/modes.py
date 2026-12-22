"""Grounding modes: how much an answer may rely on anything but the project's documents.

* ``general``   no retrieval and no citations; an ordinary chat.
* ``assisted``  passages are retrieved and offered to the model, which may also use its general knowledge. The answer is
                streamed unchanged; afterwards each statement is marked as found in the sources or not.
* ``strict``    only the project's documents count. The model writes a draft that is never shown; statements that cannot
                be confirmed in the retrieved passages are withheld, and if nothing remains the application says why.
"""

from __future__ import annotations

from typing import Any

GENERAL, ASSISTED, STRICT = "general", "assisted", "strict"
MODES = (GENERAL, ASSISTED, STRICT)


def resolve_mode(*, requested: str | None, use_retrieval: bool | None, conversation: dict[str, Any],
                 project: dict[str, Any] | None, has_project: bool, code: bool) -> str:
    """The mode of one answer: the request, else the conversation, else the project default.

    ``use_retrieval`` is the switch that clients before 0.1.0rc4 send and store; ``False`` means ``general``.
    Without a project there is nothing to retrieve from, so only an explicit ``strict`` changes anything there (it is
    then answered with the reason why it cannot work, instead of silently becoming an ordinary chat).
    """
    mode = requested
    if mode is None and use_retrieval is False:
        mode = GENERAL
    if mode is None:
        mode = conversation.get("grounding")
    if mode is None and use_retrieval is None and conversation.get("use_retrieval") is False:
        mode = GENERAL
    if mode is None and has_project:
        mode = (project or {}).get("default_grounding")
        if mode == STRICT and code:
            mode = ASSISTED  # proposed changes are new text; only the project default is relaxed, never a choice
    if mode not in MODES:
        mode = ASSISTED if has_project else GENERAL
    if mode == ASSISTED and not has_project:
        mode = GENERAL
    return mode


INSTRUCTIONS = {
    GENERAL: "",
    ASSISTED: (
        "Numbered sources from the user's project come with the question. Where a source is relevant, use it and write"
        " its number in brackets, for example [1], directly after each statement taken from it. You may also use general"
        " knowledge: write no number after such statements and never claim that the documents say so. If the sources"
        " contradict each other or the question, point that out."
    ),
    STRICT: (
        "Answer questions with facts from the numbered sources that come with them, and with nothing else. If the"
        " question assumes something the sources contradict, correct it. If sources disagree, give each value with its"
        " source."
    ),
}
# Stands after the question, where small models take most notice of it. Without it the 1.7B model of the evaluation began
# every fourth assisted answer by copying a whole source. No limit on the length: assisted mode also writes code.
REMINDER = {
    GENERAL: "",
    ASSISTED: (
        "Answer the request above in your own words, based on the sources where they help. Be as brief as it allows."
        " Do not repeat the sources."
    ),
    STRICT: (
        'Find the passage that answers the question. Reply in JSON: "quote" is the sentence or table row copied from it,'
        ' "answer" answers the question in one or two short sentences based on that quote.'
    ),
}
