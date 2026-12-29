"""Prices in crowns."""

from __future__ import annotations

import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config" / "desk.toml"


def load_fares(path: Path = CONFIG) -> dict[str, float]:
    with path.open("rb") as f:
        return tomllib.load(f)["fares"]


def ticket(age: int, fares: dict[str, float]) -> float:
    """Price of one passenger. Children under 4 travel free."""
    if age < 4:
        return 0.0
    return fares["child"] if age <= 15 else fares["adult"]


def total(ages: list[int], bicycles: int, fares: dict[str, float]) -> float:
    """Price of one booking. Groups get a discount on their tickets, never on bicycles."""
    tickets = sum(ticket(age, fares) for age in ages)
    if len(ages) > fares["group_from"]:
        tickets -= tickets * fares["group_discount"] / 100
    return round(tickets + bicycles * fares["bicycle"], 2)
