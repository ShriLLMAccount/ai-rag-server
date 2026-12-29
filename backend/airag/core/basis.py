"""What an answer is based on, in terms a person can check: what the model was shown, and what it can only know by itself."""

from __future__ import annotations

from typing import Any

from ..grounding.modes import STRICT

CODE_KINDS = ("code", "module", "function", "class", "method")


def source_kind(citation: dict[str, Any]) -> str:
    """``attachment`` | ``web`` | ``source_code`` | ``documents``"""
    kind = citation.get("kind")
    if kind in ("attachment", "web"):
        return str(kind)
    return "source_code" if citation.get("chunk_kind") in CODE_KINDS else "documents"


def basis(message: dict[str, Any], *, simulated: bool = False) -> dict[str, Any] | None:
    """For an answer: ``shown`` counts what the model was given besides the conversation, ``own_knowledge`` says whether it may have added
    something of its own, ``simulated`` whether there was a model at all.

    What was shown is a fact. That the model used it, and used it correctly, is not: that is what the grounding check is for."""
    if message.get("role") != "assistant":
        return None
    routing = message.get("routing") or {}
    if routing.get("answered_by") == "application":
        return {"by": "application", "simulated": False, "own_knowledge": False, "shown": {}}
    shown: dict[str, int] = {}
    for c in message.get("citations") or []:
        k = source_kind(c)
        shown[k] = shown.get(k, 0) + 1
    if routing.get("memory"):
        shown["memory"] = len(routing["memory"])
    if routing.get("summary"):
        shown["summary"] = 1
    simulated = bool(routing.get("simulated", simulated))
    strict = (message.get("grounding") or {}).get("mode") == STRICT
    return {"by": "simulation" if simulated else "model", "simulated": simulated, "own_knowledge": not strict and not simulated, "shown": shown}


WORDS = {"documents": ("passage from documents", "passages from documents"), "source_code": ("passage from source code", "passages from source code"),
         "attachment": ("attached file", "attached files"), "web": ("excerpt from the web", "excerpts from the web"),
         "memory": ("entry of the project memory", "entries of the project memory"), "summary": ("summary of earlier messages", "summaries")}


def in_words(b: dict[str, Any] | None) -> str:
    """One sentence, for exports."""
    if b is None:
        return ""
    if b["by"] == "application":
        return "Written by the application; no model was asked."
    shown = ", ".join(f"{n} {WORDS[k][n != 1]}" for k, n in b["shown"].items())
    if b["simulated"]:
        return "Simulated: no real model was asked." + (f" It was given {shown}." if shown else "")
    if not shown:
        return "From the model's own knowledge. Nothing but the conversation was shown to it."
    return f"The model was given {shown}." + (" It may also have used its own knowledge." if b["own_knowledge"] else " Only what they confirm is shown.")
