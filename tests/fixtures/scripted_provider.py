"""An in-process provider that answers from a script and records exactly what it was sent (no inference). It is part of the application since
RC9, because the evaluation of the application uses it as well."""

from airag.evaluation.scripted import ALL, Reply, ScriptedProvider, install

__all__ = ["ALL", "Reply", "ScriptedProvider", "install"]
