"""The repository map, the scratch copies and the project memory."""

from __future__ import annotations

import os

import pytest

from airag.agent.memory import MemoryStoreError
from airag.agent.repomap import analyze, search_text
from airag.agent.workcopy import CopyError
from fixtures.agent_harness import CALC, FIX, PLAN, Harness

SHOP = {
    "shop/__init__.py": "",
    "shop/db.py": 'import os\n\nURL = os.environ.get("SHOP_DB", "x")\n\n\nclass StoreError(Exception):\n    """Cannot store."""\n\n\ndef connect(url=URL):\n    raise StoreError(url)\n',
    "shop/orders.py": "from .db import StoreError, connect\n\n\nclass Orders:\n    def add(self, item):\n        try:\n            connect()\n        except StoreError:\n            return None\n",
    "shop/web/routes.js": "import {fmt} from './util.js';\nexport function listOrders(n) {\n  return fmt(n);\n}\n",
    "shop/web/util.js": "export const fmt = (x) => String(x);\n",
    "tests/test_orders.py": "from shop.orders import Orders\n\n\ndef test_add():\n    assert Orders().add(1) is None\n",
    "docs/storage.md": "# Storage\n\n## Connection\nSet `SHOP_DB`.\n",
    "config.toml": '[db]\nurl = "x"\n',
    "broken.py": "def f(:\n",
}

FAKE_TOKEN = "ghp_" + "a1b2" * 9  # synthetic, put together here so that the secret scanner stays useful


@pytest.fixture
def h(ctx) -> Harness:
    return Harness(ctx)


def test_python_is_parsed_and_the_rest_is_marked_as_a_guess() -> None:
    py = analyze("a.py", "import x.y\nfrom . import z\n\nclass A(B):\n    def m(self, a, *, b=1) -> int:\n        '''Does it.'''\n        return go(a)\n")
    assert py.method == "ast" and [(s.qualname, s.kind, s.line, s.end_line) for s in py.symbols] == [("A", "class", 4, 7), ("A.m", "method", 5, 7)]
    assert "b=1" in py.symbols[1].signature and any(r[0] == "go" for r in py.refs)
    js = analyze("a.ts", "export class Q {\n}\nexport async function run(a: number) {\n}\n")
    assert js.method == "heuristic" and {"Q", "run"} <= {s.name for s in js.symbols}
    bad = analyze("b.py", "def f(:\n  pass\n")
    assert bad.error and bad.method != "ast"


def test_the_map_answers_where_who_and_which_tests(h: Harness) -> None:
    p = h.project(SHOP)["id"]
    h.agent.repo.update(p)
    assert [(r["path"], r["line"]) for r in h.agent.repo.find_symbol(p, "connect")] == [("shop/db.py", 10)]
    assert {r["path"] for r in h.agent.repo.references(p, "StoreError")} == {"shop/db.py", "shop/orders.py"}
    g = h.agent.repo.graph(p)
    assert g.imports["shop/orders.py"] == {"shop/db.py"} and g.imports["shop/web/routes.js"] == {"shop/web/util.js"}
    assert g.tests_for("shop/orders.py") == ["tests/test_orders.py"]
    ranked = [x[0] for x in g.rank("Orders.add should use the SHOP_DB setting so that it can be changed", 4)]
    assert "shop/orders.py" in ranked[:2] and "shop/db.py" in ranked
    named = g.rank("Fix config.toml", 1)[0]
    assert named[0] == "config.toml" and named[2] == "named in the task" and g.rank("add the and of it to a", 3) == []


def test_only_changed_files_are_read_again(h: Harness) -> None:
    p = h.project(SHOP)["id"]
    first = h.agent.repo.update(p)
    assert first["parsed"] == len(SHOP) and h.agent.repo.update(p)["parsed"] == 0
    h.ctx.workspace.write(p, "shop/db.py", "def other(): pass\n")
    h.ctx.workspace.delete(p, "config.toml")
    second = h.agent.repo.update(p)
    assert second["parsed"] == 1 and second["removed"] == 1
    assert not h.agent.repo.find_symbol(p, "connect") and h.agent.repo.find_symbol(p, "other")


def test_search_shows_no_secrets(h: Harness) -> None:
    p = h.project({"a.py": f'key = 1\nAPI_KEY = "{FAKE_TOKEN}"\n'})["id"]
    hits, more = search_text(h.ctx.workspace, p, ["a.py"], "key", limit=10)
    assert [x["line"] for x in hits] == [1, 2] and not more and "ghp_" not in str(hits)


# ---- copies --------------------------------------------------------------------------------------------------------
def _run(h: Harness, files=None, **kw):
    h.model("x")
    p = h.project(files)
    return p, h.agent.row(h.user, h.create(p, **kw)["id"])


def test_a_copy_leaves_out_credentials_links_and_caches(h: Harness) -> None:
    p, run = _run(h)
    root = h.ctx.workspace.root(p["id"])
    os.symlink("/etc/hostname", os.path.join(root, "link"))
    os.makedirs(os.path.join(root, "node_modules/x"))
    for name, text in ((".env", "A=1"), ("node_modules/x/i.js", "1"), ("id_rsa", "k")):
        with open(os.path.join(root, name), "w") as f:
            f.write(text)
    facts = h.agent.copies.create(run)
    assert facts["files"] == len(CALC) and {x["path"] for x in facts["left_out"]} == {".env", "id_rsa", "link"}
    assert sorted(f["path"] for f in h.agent.repo.files(run["copy_id"])) == [] and not os.path.exists(os.path.join(h.ctx.workspace.root(run["copy_id"]), "link"))
    assert h.agent.copies.drift(run) == []


def test_what_tests_leave_behind_is_gone_in_the_next_copy(h: Harness) -> None:
    _, run = _run(h)
    h.agent.copies.create(run)
    before = h.agent.copies.fingerprint(run)
    t = h.agent.copies.fresh_test_copy(run)
    with open(os.path.join(h.ctx.workspace.root(t), "calc/prices.py"), "w") as f:
        f.write("changed by a test")
    with open(os.path.join(h.ctx.workspace.root(t), "conftest.py"), "w") as f:
        f.write("planted")
    assert h.agent.copies.fresh_test_copy(run) == t
    assert not os.path.exists(os.path.join(h.ctx.workspace.root(t), "conftest.py"))
    assert h.agent.briefing.text_of(t, "calc/prices.py") == CALC["calc/prices.py"] and h.agent.copies.fingerprint(run) == before


def test_a_project_that_is_too_large_is_refused_and_not_copied_partly(h: Harness) -> None:
    _, run = _run(h)
    h.agent.copies.max_files = 2
    with pytest.raises(CopyError, match="too large"):
        h.agent.copies.create(run)


def test_changes_of_the_project_are_noticed(h: Harness) -> None:
    p, run = _run(h)
    h.agent.copies.create(run)
    h.ctx.workspace.write(p["id"], "README.md", "new")
    h.ctx.workspace.write(p["id"], "added.txt", "new")
    h.ctx.workspace.delete(p["id"], "calc/__init__.py")
    assert h.agent.copies.drift(run) == ["README.md", "added.txt", "calc/__init__.py"]
    assert h.agent.copies.drift(run, ["calc/prices.py"]) == []


# ---- memory --------------------------------------------------------------------------------------------------------
def test_only_what_a_person_said_or_the_application_checked_reaches_a_model(h: Harness) -> None:
    p, m = h.project()["id"], h.agent.memory
    m.add(p, "convention", "Use tabs in calc.", "user")
    m.add(p, "command", "Tests run with pytest in calc.", "verified")
    hint = m.add(p, "decision", "calc uses Decimal.", "suggested")
    m.add(p, "limitation", "calc cannot round.", "assumed")
    texts = [e["text"] for e in m.select(p, "change calc", 500)]
    assert texts and set(texts) == {"Use tabs in calc.", "Tests run with pytest in calc."}
    m.update(p, hint["id"], confirm=True)
    assert m.get(p, hint["id"])["provenance"] == "user" and len(m.select(p, "change calc", 500)) == 3
    assert m.select(p, "change calc", 5) == []


def test_a_model_cannot_raise_its_own_statement(h: Harness) -> None:
    p, m = h.project()["id"], h.agent.memory
    a = m.add(p, "decision", "x is y", "user")
    assert m.add(p, "decision", "x is y", "suggested")["id"] == a["id"] and m.get(p, a["id"])["provenance"] == "user"
    b = m.add(p, "decision", "y is z", "suggested")
    assert m.add(p, "decision", "y is z", "verified")["id"] == b["id"] and m.get(p, b["id"])["provenance"] == "verified"


def test_entries_become_stale_with_their_file_and_can_be_corrected_and_deleted(h: Harness) -> None:
    p, m, ws = h.project()["id"], h.agent.memory, h.ctx.workspace
    sha = ws.current_hash(p, "calc/prices.py")
    e = m.add(p, "architecture", "discounted lives in prices.py", "verified", source_path="calc/prices.py", source_sha256=sha)
    ws.write(p, "calc/prices.py", "x = 1\n")
    assert m.refresh(p, lambda path: ws.current_hash(p, path)) == 1 and m.get(p, e["id"])["status"] == "stale"
    assert m.select(p, "discounted prices", 500) == []
    m.update(p, e["id"], text="discounted is gone", status="active")
    assert m.select(p, "discounted prices", 500)[0]["provenance"] == "user"
    m.delete(p, e["id"])
    with pytest.raises(KeyError):
        m.get(p, e["id"])
    with pytest.raises(MemoryStoreError):
        m.add(p, "decision", " ", "user")


def test_memory_keeps_no_secrets(h: Harness) -> None:
    e = h.agent.memory.add(h.project()["id"], "decision", f'token = "{FAKE_TOKEN}"', "user")
    assert "ghp_" not in e["text"]


async def test_the_command_that_worked_is_remembered_until_the_test_setup_changes(h: Harness) -> None:
    h.model(PLAN, FIX, PLAN, PLAN)
    project = h.project({**CALC, "pyproject.toml": "[tool.pytest.ini_options]\naddopts = ''\n"})
    command = "python -m pytest -q tests/test_prices.py"
    run = await h.go(await h.settle(h.create(project)), command=command)
    run = await h.go(run, run_tests=True, command=command)
    h.decide(run)
    second = await h.settle(h.create(project, "Rename total"))
    assert second["approval"]["data"]["command"] == command  # proposed, still for a person to approve
    h.agent.cancel(h.user, second["id"])
    h.ctx.workspace.write(project["id"], "pyproject.toml", "[tool.pytest.ini_options]\naddopts = '-x'\n")
    third = await h.settle(h.create(project, "Rename total again"))
    assert third["approval"]["data"]["command"] != command
    entry = next(e for e in h.agent.memory.list(project["id"]) if e["kind"] == "command")
    assert entry["status"] == "stale" and entry["source_path"] == "pyproject.toml"


def test_words_in_other_forms_and_the_kind_of_file_guide_the_search(h: Harness) -> None:
    files = {
        "shop/passwords.py": "def compute(secret):\n    return secret\n",
        "shop/orders.py": "def total(items):\n    # hash of the order\n    return sum(items)\n",
        "tests/test_passwords.py": "from shop.passwords import compute\n\n\ndef test_compute():\n    assert compute(1) == 1\n",
        "docs/passwords.md": "# Passwords\n\nHow a password is stored.\n",
    }
    project = h.project(files)
    h.agent.repo.update(project["id"])
    graph = h.agent.repo.graph(project["id"])
    assert graph.rank("The password should be computed with more rounds.")[0][0] == "shop/passwords.py"
    assert graph.rank("Add tests for empty passwords.")[0][0] == "tests/test_passwords.py"
    assert graph.rank("Describe in the documentation which passwords are allowed.")[0][0] == "docs/passwords.md"


def test_the_way_of_a_test_through_the_program(h: Harness) -> None:
    files = {
        "app/__init__.py": "",
        "app/store.py": "from app.money import cents\n\n\nclass Store:\n    def add(self, x):\n        return self._keep(cents(x))\n\n    def _keep(self, x):\n        return x\n\n    def unused(self):\n        return 0\n",
        "app/money.py": "from app import store\n\n\ndef cents(x):\n    return again(x)\n\n\ndef again(x):\n    return cents(x) if x > 9 else store\n",  # a circle
        "app/other.py": "def again(x):\n    return x\n",
        "tests/test_store.py": "from app.store import Store\n\n\ndef test_add():\n    s = Store()\n    assert s.add(1) == 100\n\n\ndef test_add_more():\n    assert Store().unused() == 0\n",
    }
    p = h.project(files)["id"]
    h.agent.repo.update(p)
    g = h.agent.repo.graph(p)
    way = g.trail([("tests/test_store.py", "test_add", 6)])
    assert way == {"app/store.py": [(5, 6), (8, 9)], "app/money.py": [(4, 5), (8, 9)]}, "a file that is not imported does not count, and a circle ends"
    assert g.trail([("tests/test_store.py", "test_add", 6)], files=1) == {"app/store.py": [(5, 6), (8, 9)]}
    assert g.trail([("tests/test_store.py", "test_add", 6)], most=1) == {"app/store.py": [(5, 6)]}
    assert g.trail([("tests/gone.py", "test_add", 6)]) == {}


def test_the_way_is_found_where_many_functions_have_the_same_name(h: Harness) -> None:
    files = {f"app/p{i:02}/{n}": t for i in range(60) for n, t in {"__init__.py": "", "api.py": f"from app.p{i:02} import rules\n\n\ndef get():\n    return rules.fee()\n", "rules.py": "def fee():\n    return 1\n\n\nclass A:\n    def same(self):\n        return 2\n"}.items()}
    files["tests/test_last.py"] = "from app.p59 import api\n\n\ndef test_get(thing):\n    assert api.get() == thing.same()\n"
    p = h.project(files)["id"]
    h.agent.repo.update(p)
    assert h.agent.repo.graph(p).trail([("tests/test_last.py", "test_get", 5)]) == {"app/p59/api.py": [(4, 5)], "app/p59/rules.py": [(1, 2)]}
