"""Compare every setting of the code with the documentation and the examples (a check of documentation; RC9 has gaps).

Prints how many settings are explained in .env.example, in configuration/airag.toml.example, in the current documents, or nowhere,
and which AIRAG_* names the documents use that the application does not know.

Run:  AIRAG_SRC=<checkout> python settings_vs_docs.py [-v]
"""
from __future__ import annotations

import dataclasses
import os
import re
import sys
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3]).resolve()
sys.path.insert(0, str(SRC / "backend"))
from airag.config import Settings, unknown_variables  # noqa: E402

keys: list[tuple[str, str, str]] = []


def walk(o: object, env: str, toml: str) -> None:
    for f in dataclasses.fields(o):
        v = getattr(o, f.name)
        if dataclasses.is_dataclass(v):
            walk(v, f"{env}{f.name.upper()}__", f"{toml}{f.name}.")
        else:
            keys.append((env + f.name.upper(), toml + f.name, f.name))


walk(Settings(), "AIRAG_", "")
docs = {p.relative_to(SRC).as_posix(): p.read_text(encoding="utf-8") for p in SRC.rglob("*.md") if "fixtures" not in p.parts and "data" not in p.parts}
old = re.compile(r"docs/(audit|rc[3-8])/")
current = "\n".join(t for p, t in docs.items() if not old.match(p) or p == "docs/rc7/DEPLOYMENT_GUIDE.md")
env_example = (SRC / ".env.example").read_text(encoding="utf-8")
toml_example = (SRC / "configuration/airag.toml.example").read_text(encoding="utf-8")


def toml_has(path: str) -> bool:
    section, _, name = path.rpartition(".")
    now, found = "", False
    for line in toml_example.splitlines():
        if m := re.match(r"\[([\w.]+)\]", line):
            now = m[1]
        found |= now == section and bool(re.match(rf"#? ?{name}\s*=", line))
    return found


in_env = [k for k in keys if re.search(rf"\b{k[0]}\b", env_example)]
in_toml = [k for k in keys if toml_has(k[1])]
in_docs = [k for k in keys if re.search(rf"\b{k[0]}\b", current) or re.search(rf"(?<![\w.]){re.escape(k[1])}\b" if "." in k[1] else rf"`{k[1]}`", current)]
nowhere = [k for k in keys if k not in in_env and k not in in_toml and k not in in_docs]
print(f"{len(keys)} settings; in .env.example {len(in_env)}, in airag.toml.example {len(in_toml)}, in a current document {len(in_docs)}, in none of the three {len(nowhere)}")
if "-v" in sys.argv:
    print("nowhere:", ", ".join(k[1] for k in nowhere))
names: dict[str, set[str]] = {}
for p, t in docs.items():
    for m in set(re.findall(r"\bAIRAG_[A-Z0-9_]*[A-Z0-9]\b", t)):
        if unknown_variables({m: ""}):
            names.setdefault(m, set()).add(p)
print("names in documents that the application does not know:", {k: sorted(v)[:4] for k, v in sorted(names.items())})
print("DEFECT" if nowhere else "PASS", "the deployment guide says that .env.example explains every variable;", len(keys) - len(in_env), "of", len(keys), "settings are not in it")
raise SystemExit(bool(nowhere))
