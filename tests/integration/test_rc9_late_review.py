"""RC9, the look at the corrections of the internal reviews themselves. Most of what was found here had been made by a correction. What was found in the page: ``tests/e2e/late_walk.cjs``.

EVIDENCE LEVEL: scripted providers, written answers, real SQLite files. The answer about a cost is written after the public interface description of OpenRouter.
"""

from __future__ import annotations

import argparse
import asyncio
import compileall
import contextlib
import io
import json
import os
import random
import shutil
import sqlite3
import tarfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from airag.evaluation import command, datasets
from airag.evaluation.service import Evaluations, code_in
from airag.grounding.answer import ground
from airag.ops import restored
from airag.providers.base import ProviderError
from airag.workspace.patches import PatchError, parse_unified_diff
from conftest import login, requires_git
from fixtures.scripted_provider import install
from integration.test_rc9_costs import FREE, Server, add, ask, chunk, rows
from integration.test_rc9_evaluation import BASICS, ev, me
from integration.test_rc9_review_evaluation import begun, judged, third_waits
from integration.test_rc9_review_workspace import paths, project, send_archive, text

__all__ = ["ev"]
CODE = [c for s in datasets.built_in().values() if s.kind == "coding" for c in s.cases]
USE = "from thing import f\n\nprint(f(100, 20))  # 80.0\ntry:\n    f(100, 150)\nexcept ValueError as e:\n    print(e)\nresult = f(1, 2)\nprint(f'the result is {result}, as was asked for in the task')\n" * 3


# ---- which block of an answer is the file ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("case", CODE, ids=lambda c: c["id"])
def test_an_example_of_the_use_is_never_taken_for_the_file(case: dict[str, Any]) -> None:
    given, right = case["files"][case["answer_file"]], case["reference"]
    assert code_in(f"```python\n{right}```\n\nExample usage:\n```python\n{USE}```\n", given) == right.strip("\n") + "\n"
    assert code_in(f"Until now:\n```python\n{given}```\nThe new content:\n```python\n{right}```\nExample usage:\n```python\n{USE}```", given) == right.strip("\n") + "\n"


def test_a_part_that_is_shown_again_to_explain_it_is_not_the_file() -> None:
    whole = "def f(x):\n    a = x + 1\n    b = a * 2\n    return b\n"
    assert code_in(f"```python\n{whole}```\nWhat changed:\n```python\ndef f(x):\n```", "def f(x):\n    return x\n") == whole


def test_a_line_that_only_moves_makes_another_file() -> None:
    old = "def total(xs):\n    s = 0\n    for x in xs:\n        s += x\n        return s\n"
    new = old.replace("        return s", "    return s")
    assert code_in(f"```python\n{new}```\nExample:\n```python\nfrom total import total\nprint(total([1, 2, 3]))\n```\n", old) == new


def test_the_old_file_that_is_quoted_first_is_not_the_answer_when_names_change() -> None:
    old, new = "SEP = ','\n\ndef old_name(x):\n    return x.split(SEP)\n", "def new_name(x):\n    return x.split(',')\n"
    assert code_in(f"The old file:\n```python\n{old}```\nNow:\n```python\n{new}```\n", old) == new
    assert code_in(f"Nothing has to be changed:\n```python\n{old}```\n", old) == old


# ---- amounts of money ------------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", ["1. Adults: 9 €\n2. Children from 6 to 14: 4 €", "Adults 9 € [1]\n2 children are free.", "Adult ticket: 9 EUR\n14 and under: 4 EUR", "Adults: €9\n2 children: €8",
                                    "Since 2024 €9.", "Since 2024 € 9.", "Since 2024 EUR 9 per adult.", "Adults aged 15-64 € 9, children € 4.", "Adults from 15 € 9 [1]", "Since 2024 € 9 were due.",
                                    "From age 15 € 9 | from age 6 € 4", "Adults: 9 EUR 14 or under: 4 EUR", "Adults 9 € 6 to 14 years 4 €", "Adults 9 € 10% off online", "An adult pays €\n9 a day.", "It rose from 9 € 2023 to 11 € 2024",
                                    "Tickets from 9 € 2 days in advance.", "Tickets from 9 € 2 children go free.", "9 € 24/7", "9 € 12.05.2024", "Since 2024 € 9 (was 8 €)", "Under 9 € 10+ people", "Room 12 € 9/night"])
def test_the_sign_of_an_amount_does_not_take_the_number_of_the_next_line(answer: str) -> None:
    assert judged("obs-04", answer)["outcome"] == "correct"


@pytest.mark.parametrize("answer", ["1. Adults: 4 €\n9. Children: 9.50 €", "Adults 19 €\n9 children: free"])
def test_the_number_of_a_line_is_no_amount(answer: str) -> None:
    assert judged("obs-04", answer)["outcome"] != "correct"


# ---- a cost that is asked for afterwards --------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("above", "kind", "usd"), [(0.75, "reported", 0.75), (None, "unknown", None), (0, "confirmed_zero", 0.0)])
async def test_the_later_answer_about_a_cost_counts_what_another_company_charges(ctx: Any, above: float | None, kind: str, usd: float | None) -> None:
    s = Server(**{"m:free": FREE})

    async def server(r: httpx.Request) -> httpx.Response:
        if "/generation" in r.url.path:
            s.looked_up.append(r.url.params["id"])
            return httpx.Response(200, json={"data": {"id": "gen-1", "total_cost": 0, "is_byok": True, "upstream_inference_cost": above, "native_tokens_prompt": 10}})
        return await s(r)

    s.answer = lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=f"data: {json.dumps({'id': 'gen-1', **chunk('hal')})}\n\n".encode())
    p = add(ctx, server, url="https://openrouter.ai/api/v1", free_only=True, models=["m:free"])
    with pytest.raises(ProviderError):
        await ask(p, "m:free")
    assert rows(ctx)[0]["cost_kind"] == "unknown"
    s.answer = None
    if kind == "reported":
        with pytest.raises(ProviderError):
            await ask(p, "m:free")
        assert len(s.asked) == 1, "a cost where only free requests are allowed stops the next one"
    else:
        await ask(p, "m:free")
    assert s.looked_up[0] == "gen-1" and (rows(ctx)[0]["cost_kind"], rows(ctx)[0]["cost_usd"]) == (kind, usd)


# ---- a restore ---------------------------------------------------------------------------------------------------------------------------------------------------
SQL = ("INSERT INTO provider_requests(provider_id, account, model, purpose, free_only, state, cost_kind, cost_usd, holder, started_at, expires_at)"
       " SELECT provider_id, account, ?, purpose, 1, ?, ?, ?, holder, ?, ? FROM provider_requests WHERE model = 'm'")


async def test_a_restore_keeps_the_reason_of_a_stop_however_old_it_is_and_knows_what_was_refused(ctx: Any, tmp_path: Path) -> None:
    p = add(ctx, Server(m=FREE), free_only=True)
    await ask(p)
    old, now, t = Path(ctx.settings.db_path), tmp_path / "coming.db", time.time()
    ctx.db.execute(SQL, ("busy", "in_flight", "reserved", None, t - 5, t + 100))
    ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    shutil.copy(old, now)
    ctx.db.execute("UPDATE provider_requests SET state = 'settled', cost_kind = 'refused' WHERE model = 'busy'")
    ctx.db.execute(SQL, ("long ago", "settled", "reported", 0.5, t - 70 * 86400, t))
    ctx.db.execute(SQL, ("long ago, free", "settled", "confirmed_zero", 0, t - 70 * 86400, t))
    ctx.db.execute(SQL, ("refused since", "settled", "refused", None, t - 1, t))
    said = restored.carry_over(old, now)
    db = sqlite3.connect(now)
    there = {m: (state, kind) for m, state, kind in db.execute("SELECT model, state, cost_kind FROM provider_requests")}
    db.close()
    assert there["long ago"] == ("settled", "reported") and there["busy"] == ("settled", "refused") and not {"long ago, free", "refused since"} & set(there), there
    assert said == ["1 request(s) to cloud providers since the backup still count in the budgets"], said


async def test_a_cost_that_was_learned_after_the_backup_is_not_unknown_again(ctx: Any, tmp_path: Path) -> None:
    p = add(ctx, Server(m=FREE), free_only=True)
    await ask(p)
    old, now, t = Path(ctx.settings.db_path), tmp_path / "coming.db", time.time()
    for model in ("learned", "still unknown", "refused"):
        ctx.db.execute(SQL, (model, "settled", "unknown", None, t - 50, t))
    ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    shutil.copy(old, now)
    ctx.db.execute("UPDATE provider_requests SET cost_kind = 'reported', cost_usd = 0.25 WHERE model = 'learned'")
    ctx.db.execute("UPDATE provider_requests SET cost_kind = 'refused' WHERE model = 'refused'")
    for other, kind in ((now, "unknown"), (old, "unknown")):  # two requests in the same moment: one of them was learned
        with contextlib.closing(sqlite3.connect(other)) as db, db:  # "with db" alone commits and leaves it open
            db.executemany(SQL, [("twice", "settled", kind, None, t - 60, t)] * 2)
            if other is old:
                db.execute("UPDATE provider_requests SET cost_kind = 'reported', cost_usd = 1 WHERE id = (SELECT max(id) FROM provider_requests)")
            else:
                db.execute(SQL, ("ended there", "settled", "unknown", None, t - 40, t))
    ctx.db.execute(SQL, ("ended there", "in_flight", "reserved", None, t - 40, t + 100))
    restored.carry_over(old, now)
    db = sqlite3.connect(now)
    there = [tuple(r) for r in db.execute("SELECT model, cost_kind, cost_usd FROM provider_requests WHERE model != 'm' ORDER BY model, cost_kind")]
    db.close()
    assert there == [("ended there", "unknown", None), ("learned", "reported", 0.25), ("refused", "refused", None), ("still unknown", "unknown", None),
                     ("twice", "reported", 1.0), ("twice", "unknown", None)]  # each as often as it was asked


# ---- evaluations that are stopped --------------------------------------------------------------------------------------------------------------------------------
async def test_another_name_for_a_provider_does_not_end_an_evaluation(ev: Evaluations) -> None:
    m = third_waits(ev)
    eid = await begun(ev, m)
    ev.cancel(me(ev), eid)
    await ev.wait(eid)
    m.gate = None
    cfg = ev.ctx.providers.get_config("m")
    cfg.display_name = "My small model"
    ev.ctx.providers.upsert(cfg)
    ev.resume(me(ev), eid)  # would be refused, if something that was agreed to had changed
    await ev.wait(eid)
    assert "has changed" not in ev.get(me(ev), eid)["reason"]


async def test_work_of_a_disabled_account_is_ended_once(ev: Evaluations) -> None:
    m = third_waits(ev)
    first, alice = await begun(ev, m), me(ev)
    bob = ev.ctx.auth.create_user("bob", "correct-horse-battery-staple", is_admin=True).id
    waiting = ev.create(bob, {**BASICS, "token": ev.preview(BASICS)["token"]})["id"]
    ev.ctx.auth.set_disabled("bob", True)
    for _ in range(4):
        await ev.ctx.end_work_of_disabled()
        await asyncio.sleep(0.02)
    assert ev.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'evaluation_cancelled'") == 1
    ev.cancel(alice, first)
    await ev.wait(waiting)
    assert ev.db.scalar("SELECT status FROM evaluations WHERE id = ?", (waiting,)) == "cancelled"


async def test_the_wish_to_stop_survives_the_program_that_should_have_heard_it(ev: Evaluations) -> None:
    third_waits(ev)
    config = ev._config(BASICS)[0]
    eid = ev._insert(me(ev), "quality", "t", "external", datasets.built_in()["basics-development"].about(), {**config, "agreed": ev._agreed(config)}, [("bas-01", "a", "easy")], 1)
    ev.db.execute("UPDATE evaluations SET status = 'running', holder = 'cli:1' WHERE id = ?", (eid,))
    assert ev.cancel(me(ev), eid)["stopping"]
    ev.db.execute("UPDATE evaluations SET alive_until = ? WHERE id = ?", (time.time() - 1, eid))
    assert ev.get(me(ev), eid)["status"] == "cancelled"


# ---- "not" in other languages ------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("source", "answer"), [
    ("The SEM images show cracks in the alloy.", "The SEM images do not show cracks in the alloy."), ("The heading uses a sans font.", "The heading does not use a sans font."),
    ("The SIN of a customer is stored.", "The SIN of a customer is not stored.")])
def test_a_word_of_english_does_not_take_back_a_not(source: str, answer: str) -> None:
    cite = [{"n": 1, "path": "lab.md", "text": f"# Report\n\n{source}\n", "start_line": 1, "end_line": 3, "heading": "", "outdated": ""}]
    assert ground("strict", "Is that so?", json.dumps({"quote": "", "answer": answer}), cite)[1]["outcome"] != "answered"
    assert ground("strict", "Is that so?", json.dumps({"quote": source, "answer": source}), cite)[1]["outcome"] == "answered"


@pytest.mark.parametrize(("source", "opposite"), [
    ("L'appareil est livré SANS batterie.", "L'appareil est livré avec batterie."), ("El aparato se entrega SIN batería.", "El aparato se entrega con batería."),
    ("O aparelho é entregue SEM bateria.", "O aparelho é entregue com bateria."), ("LE SERVICE FONCTIONNE SANS RÉSEAU.", "Le service fonctionne avec réseau."),
    ("Le proof of concept fonctionne sans licence.", "Le proof of concept fonctionne avec licence."), ("Le service « Out of Office » fonctionne sans réseau.", "Le service « Out of Office » fonctionne avec réseau."),
    ("El servicio Sign in with Google funciona sin red.", "El servicio Sign in with Google funciona con red.")])
def test_the_opposite_of_a_source_in_another_language_is_not_confirmed(source: str, opposite: str) -> None:
    cite = [{"n": 1, "path": "lab.md", "text": f"# Info\n\n{source}\n", "start_line": 1, "end_line": 3, "heading": "", "outdated": ""}]
    assert ground("strict", opposite, json.dumps({"quote": "", "answer": opposite}), cite)[1]["outcome"] != "answered"
    assert ground("strict", opposite, json.dumps({"quote": "", "answer": source}), cite)[1]["outcome"] == "answered"


@pytest.mark.parametrize("answer", ["There the restaurant stops when the wind is stronger than 17 metres per second.", "The quay restaurant stops when the wind is stronger than 17 metres per second.",
                                    "Work on the restaurant stops when the wind is stronger than 17 metres per second."])
def test_a_thing_that_no_source_mentions_is_noticed_wherever_it_stands_in_the_sentence(answer: str) -> None:
    cite = [{"n": 1, "path": "quay.md", "text": "# Quay\n\nWork on the quay stops when the wind is stronger than 17 metres per second.\n", "start_line": 1, "end_line": 3, "heading": "", "outdated": ""}]
    assert ground("strict", "What is the name of the restaurant?", json.dumps({"quote": "", "answer": answer}), cite)[1]["outcome"] != "answered"


RESTAURANT = "The restaurant stops when the wind is stronger than 17 metres per second."


@pytest.mark.parametrize(("question", "source", "answer"), [
    *((q, RESTAURANT.replace("The restaurant", "Work on the quay"), RESTAURANT) for q in (
        "Name of the restaurant?", "Tell me names of restaurants here.", "Which names of restaurants are known?", "How can I find the name of the restaurant?", "What is the restaurant called if it rains?")),
    ("What is the name of the restaurant?", "The harbour office opens and closes with the tide, at 8:30 and 20:15.", "The restaurant opens and closes with the tide, at 8:30 and 20:15."),
    ("What is the name of the restaurant?", "The technician is called when the pump stops for 10 minutes.", "The restaurant is called when the pump stops for 10 minutes."),
    ("What is the name of the restaurant?", "Notes: work stops when the wind is stronger than 17 metres per second.", "Restaurant: work stops when the wind is stronger than 17 metres per second.")])
def test_no_way_to_ask_for_a_name_confirms_a_thing_that_no_source_mentions(question: str, source: str, answer: str) -> None:
    cite = [{"n": 1, "path": "quay.md", "text": f"# Quay\n\n{source}\n", "start_line": 1, "end_line": 3, "heading": "", "outdated": ""}]
    assert ground("strict", question, json.dumps({"quote": "", "answer": answer}), cite)[1]["outcome"] != "answered"


def test_to_call_somebody_is_not_to_ask_for_a_name() -> None:
    cite = [{"n": 1, "path": "pump.md", "text": "# Pump\n\nThe technician is called when the pump stops for 10 minutes.\n", "start_line": 1, "end_line": 3, "heading": "", "outdated": ""}]
    answer = "The plumber is called when the pump stops for 10 minutes."
    assert ground("strict", "Is the plumber called when the pump stops?", json.dumps({"quote": "", "answer": answer}), cite)[1]["outcome"] == "answered"


CONFIRMED = [("Sin embargo, el servicio funciona con red.", "El servicio funciona con red."), ("O serviço, sem dúvida, funciona com rede.", "O serviço funciona com rede."),
             ("L'appareil est livré SANS batterie.", "L'appareil est livré sans batterie."),
             ("La souris Sans Fil coûte 20 euros.", "La souris sans fil coûte 20 euros."), ("The café menu uses sans-serif fonts.", "The menu uses sans-serif fonts."),
             ("The El Niño model computes sin(x) for 12 months.", "The model computes sin(x) for 12 months."), ("As imagens SEM da peça mostram 3 defeitos.", "As imagens SEM mostram 3 defeitos."),
             ("The SEM images show cracks in the alloy.", "The images show cracks in the alloy."), ("The page is set in Open Sans, by a team in La Paz.", "The page is set in Open Sans.")]
REFUSED = [("O serviço funciona sem rede.", "O serviço funciona com rede."), ("El servicio funciona sin red.", "El servicio funciona con red."), ("Le service fonctionne sans réseau.", "Le service fonctionne avec réseau."),
           ("Le Forfait Sans Engagement coûte 10 euros par mois.", "Le forfait avec engagement coûte 10 euros par mois."), ("El menú Sin Gluten cuesta 12 euros.", "El menú con gluten cuesta 12 euros."),
           ("PRODUIT SANS GLUTEN", "Produit avec gluten."), ("Livraison sans batterie.", "Livraison avec une batterie."), ("L'appareil est livré avec batterie.", "L'appareil est livré sans batterie."),
           ('The contract is titled "Contrat sans engagement".', 'The contract is titled "Contrat avec engagement".'), ("Le menu est servi sans réglisse.", "LE MENU EST SERVI AVEC REGLISSE."),
           ("The résumé template uses sans-serif fonts of 11 points.", "The résumé template does not use fonts of 11 points."), ("The El Niño model computes sin(x) for 12 months.", "The model does not compute values for 12 months."),
           ("Con abono el museo es gratis, sin abono cuesta 9 euros.", "Sin abono el museo es gratis."), ("Avec badge la porte s'ouvre, sans badge elle reste fermée.", "Sans badge la porte s'ouvre."),
           ("Com assinatura o museu é grátis, sem assinatura custa 9 euros.", "Sem assinatura o museu é grátis."), ("Entrega do produto sem taxa.", "Entrega do produto tem taxa."),
           ("Uso do laboratório sem luvas proibido.", "Uso do laboratório proibido."), ("Service « Out of Office » sans réseau.", "Service « Out of Office » demande réseau."),
           ("Le jouet est vendu sans (2 piles LR6 nécessaires).", "Le jouet est vendu avec 2 piles LR6."),
           ("As imagens SEM da peça mostram defeitos.", "As imagens da peça não mostram defeitos."), ("El SIN del contribuyente está en la tarjeta.", "El número del contribuyente no está en la tarjeta.")]


@pytest.mark.parametrize(("source", "answer", "outcome"), [(*x, "answered") for x in CONFIRMED] + [(*x, "abstained") for x in REFUSED])
def test_without_in_another_language_is_compared_and_never_guessed(source: str, answer: str, outcome: str) -> None:
    cite = [{"n": 1, "path": "lab.md", "text": f"# Info\n\n{source}\n", "start_line": 1, "end_line": 3, "heading": "", "outdated": ""}]
    assert ground("strict", "Is that so?", json.dumps({"quote": "", "answer": answer}), cite)[1]["outcome"] == outcome


@pytest.mark.parametrize(("question", "source", "answer"), [
    ("What are the names of the ingredients?", "The bread contains flour, water, salt and yeast.", "The bread has the ingredients flour, water, salt and yeast."),
    ("What are the names of the colours?", "The paint is sold in red, blue and green.", "The paint is sold in the colours red, blue and green."),
    ("What is the name of the cheese?", "The dairy makes gouda and sells it on Fridays.", "The dairy makes a cheese called gouda and sells it on Fridays."),
    ("Which characters are allowed in the names of branches?", "Letters, digits and dashes are allowed.", "For branches, letters, digits and dashes are allowed."),
    ("What's the customer called about?", "The client gets a phone call about late payments.", "The customer gets a phone call about late payments.")])
def test_a_word_that_only_says_what_the_names_belong_to_is_no_invention(question: str, source: str, answer: str) -> None:
    cite = [{"n": 1, "path": "lab.md", "text": f"# Info\n\n{source}\n", "start_line": 1, "end_line": 3, "heading": "", "outdated": ""}]
    assert ground("strict", question, json.dumps({"quote": "", "answer": answer}), cite)[1]["outcome"] == "answered"


# ---- files -------------------------------------------------------------------------------------------------------------------------------------------------------------
def test_two_files_whose_names_differ_in_a_blank_are_two_files(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    pid = project(client, {})
    root = Path(ctx.workspace.root(pid))
    (root / "d").mkdir()
    (root / "d/x.txt").write_text("one")
    (root / "d/x.txt ").write_text("two")
    assert text(client, pid, "d/x.txt ") == "two" and text(client, pid, "d/x.txt") == "one" and text(client, pid, "d//x.txt") == "one"
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": "d"}).status_code == 200
    patch = client.get(f"/api/projects/{pid}/patches").json()[0]["id"]
    assert client.post(f"/api/projects/{pid}/patches/{patch}/revert").status_code == 200
    assert {f.name: f.read_text() for f in (root / "d").iterdir()} == {"x.txt": "one", "x.txt ": "two"}
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": "d/x.txt "}).status_code == 200 and [f.name for f in (root / "d").iterdir()] == ["x.txt"]


@pytest.mark.parametrize("name", ["x.txt\n", "\tx.txt", "x.txt\r\n", " x.txt "])
def test_a_line_end_that_was_copied_with_a_name_does_no_harm(app_ctx: Any, name: str) -> None:
    client, _ = app_ctx
    login(client)
    pid = project(client, {"x.txt": "one"})
    assert text(client, pid, name) == "one"
    assert client.post(f"/api/projects/{pid}/files/delete", json={"path": name}).status_code == 200 and paths(client, pid) == []


def test_of_two_names_the_one_with_the_blank_is_found_with_a_line_end_too(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    pid = project(client, {"x.txt": "one"})
    Path(ctx.workspace.root(pid), "x.txt ").write_text("two")
    assert text(client, pid, "x.txt \n") == "two" and text(client, pid, "x.txt\n") == "one"


@pytest.mark.parametrize(("diff", "expected"), [
    ("--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-B\n+B9\nrename from a.py\nrename to b.py\nrename from b.py\nrename to n.py\n", {"b.py": "A\n", "n.py": "B9\n"}),
    ("rename from a.py\nrename to n.py\nrename from n.py\nrename to m.py\n", {"b.py": "B\n", "m.py": "A\n"}),
    ("rename from a.py\nrename to b.py\nrename from b.py\nrename to c.py\n", {"b.py": "A\n", "c.py": "B\n"}),
    ("rename from b.py\nrename to c.py\nrename from a.py\nrename to b.py\n", {"b.py": "A\n", "c.py": "B\n"}),
    ("rename from a.py\nrename to b.py\nrename from b.py\nrename to a.py\n", {"a.py": "B\n", "b.py": "A\n"})], ids=["changed first", "one after another", "chain", "chain backwards", "swap"])
def test_files_that_take_the_names_of_each_other_keep_their_text(app_ctx: Any, diff: str, expected: dict[str, str]) -> None:
    client, ctx = app_ctx
    login(client)
    pid = project(client, {"a.py": "A\n", "b.py": "B\n"})
    p = ctx.patches.propose(pid, {}, title="t", diffs=parse_unified_diff(diff))
    ctx.patches.apply(pid, p["id"], "u")
    root = Path(ctx.workspace.root(pid))
    assert {f.name: f.read_text() for f in root.glob("*.py")} == expected
    ctx.patches.revert(pid, p["id"], "u")
    assert {f.name: f.read_text() for f in root.glob("*.py")} == {"a.py": "A\n", "b.py": "B\n"}


def test_a_renamed_file_can_still_be_executed_and_a_missing_one_is_refused(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    pid = project(client, {"run.sh": "#!/bin/sh\n"})
    root = Path(ctx.workspace.root(pid))
    (root / "run.sh").chmod(0o755)
    with pytest.raises(PatchError, match="does not exist, so it cannot be renamed"):
        ctx.patches.propose(pid, {}, title="t", diffs=parse_unified_diff("rename from no.py\nrename to new.py\n"))
    p = ctx.patches.propose(pid, {}, title="t", diffs=parse_unified_diff("rename from run.sh\nrename to go.sh\n"))
    ctx.patches.apply(pid, p["id"], "u")
    assert (root / "go.sh").stat().st_mode & 0o777 == 0o755
    ctx.patches.revert(pid, p["id"], "u")
    assert (root / "run.sh").stat().st_mode & 0o777 == 0o755 and not (root / "go.sh").exists()


def tar(compression: str, *names: str, size: int = 200_000) -> bytes:
    rnd, b = random.Random(1), io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:" + compression, encoding="utf-8", errors="surrogateescape") as t:  # type: ignore[call-overload]
        for n in names:
            i = tarfile.TarInfo(n)
            i.size = size
            t.addfile(i, io.BytesIO(rnd.randbytes(size)))
    return b.getvalue()


@pytest.mark.parametrize("compression", ["gz", "bz2", "xz"])
@pytest.mark.parametrize("where", [0.25, 0.5, 0.75])
def test_a_compressed_archive_that_was_damaged_is_not_imported(app_ctx: Any, compression: str, where: float) -> None:
    client, _ = app_ctx
    login(client)
    pid, good = project(client, {"one.txt": "mine"}), tar(compression, "one.txt", "two.txt")
    at = int(len(good) * where)
    r = send_archive(client, pid, good[:at] + bytes(b ^ 0x55 for b in good[at:at + 40]) + good[at + 40:], True, "x.tar." + compression)
    assert r.status_code == 400 and paths(client, pid) == ["one.txt"] and text(client, pid, "one.txt") == "mine", r.text
    assert send_archive(client, pid, good, True, "x.tar." + compression).status_code == 200


def test_a_damaged_header_is_not_the_end_of_an_archive(app_ctx: Any) -> None:
    client, _ = app_ctx
    login(client)
    pid, good = project(client), tar("", "one.txt", "two.txt", size=600)
    at = good.index(b"two.txt")
    r = send_archive(client, pid, good[:at] + b"\x55" * 40 + good[at + 40:], False, "x.tar")
    assert r.status_code == 400 and paths(client, pid) == [], r.text
    assert send_archive(client, pid, good, False, "x.tar").status_code == 200


def test_names_that_are_not_utf8_do_not_break_the_report_of_an_import(app_ctx: Any) -> None:
    client, _ = app_ctx
    login(client)
    pid, data = project(client), tar("", "caf\udce9.txt", ".git/caf\udce9.txt", "ok.txt", size=10)
    assert [send_archive(client, pid, data, False, "x.tar").status_code for _ in range(2)] == [200, 200]


# ---- git ----------------------------------------------------------------------------------------------------------------------------------------------------------------
@requires_git
def test_only_what_was_ticked_is_committed_and_what_cannot_be_named_is_said(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    pid = project(client, {"a.py": "a\n" * 30})
    ctx.git.init(pid)
    ctx.git.commit(pid, "one")
    root = ctx.workspace.root(pid)
    ctx.git._git(root, ["mv", "a.py", "z.py"])
    Path(root, "a.py").write_text("new, and not ticked\n")
    assert client.post(f"/api/projects/{pid}/git/commit", json={"message": "two", "paths": ["z.py"]}).status_code == 200
    assert "not ticked" not in ctx.git._git(root, ["show", "HEAD"]) and "a.py" in {f["path"] for f in ctx.git.status(pid)["files"]}
    Path(root, "tab\tname.txt").write_text("x")
    Path(os.fsdecode(os.fsencode(root) + b"/caf\xe9.txt")).write_text("x")
    files = ctx.git.status(pid)["files"]
    assert sum("unusable" in f for f in files) == 2
    r = client.post(f"/api/projects/{pid}/git/commit", json={"message": "three", "paths": [f["path"] for f in files if "unusable" not in f]})
    assert r.status_code == 200 and len(ctx.git.status(pid)["files"]) == 2, r.text


@requires_git
def test_a_list_of_changes_that_is_cut_says_so(app_ctx: Any) -> None:
    client, ctx = app_ctx
    login(client)
    pid = project(client, {})
    ctx.git.init(pid)
    for i in range(2003):
        Path(ctx.workspace.root(pid), f"f{i}.txt").touch()
    st = client.get(f"/api/projects/{pid}/git/status").json()
    assert len(st["files"]) == 2000 and st["more"] == 3


# ---- the length of an answer --------------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("known", "sent"), [(None, 16_000), (8192, None)])
def test_a_window_that_nobody_has_named_does_not_cut_an_answer(app_ctx: Any, known: int | None, sent: int | None) -> None:
    client, ctx = app_ctx
    login(client)
    p = install(ctx, "llm", ["hello"])
    p.context_window = lambda model: 8192  # type: ignore[method-assign]
    p.window_source = lambda model: "you" if known else "assumed"  # type: ignore[method-assign]
    cid = client.post("/api/conversations", json={"provider_id": "llm"}).json()["id"]
    client.post(f"/api/conversations/{cid}/messages", json={"content": "a long story", "stream": False, "params": {"max_tokens": 16_000}})
    room = client.get(f"/api/conversations/{cid}").json()["messages"][-1]["routing"]["prompt"].get("answer_cut_to")
    got = p.requests[-1].params.max_tokens
    assert got == (sent or room) and (room is None) == (sent is not None) and got <= (known or got)


# ---- found by the complete run after it ----------------------------------------------------------------------------------------------------------------------------------
def test_an_installation_with_pip_does_not_damage_the_sets_of_questions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = {i: d.sha256 for i, d in datasets.built_in().items()}
    shutil.copytree(datasets.BUILT_IN, tmp_path / "data", ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(datasets, "BUILT_IN", tmp_path / "data")
    assert compileall.compile_dir(tmp_path / "data", quiet=1) and list(tmp_path.rglob("*.pyc"))  # what pip does with every .py file of a package
    assert len(before) == 6 and {i: d.sha256 for i, d in datasets.built_in().items()} == before
    assert command.sets(argparse.Namespace()) == 0
    (tmp_path / "data" / "harbour-development" / "dataset.json").write_text("{", encoding="utf-8")
    assert command.sets(argparse.Namespace()) == 1  # a check that finds something does not end with "all right"
