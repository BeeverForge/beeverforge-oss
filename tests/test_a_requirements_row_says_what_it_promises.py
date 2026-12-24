"""The requirements read gives each row what the requirement promises, as recorded (#878)."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

from beeverforge import actions
from beeverforge.actions.base import Actor
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401


async def test_a_row_carries_the_requirements_why(session):
    by = Actor(id=ADMIN, via="panel", scopes=frozenset({"product"}), admin=True)

    listed = await actions.perform("product_requirements", by=by, project="acme")
    one = await actions.perform("product_requirement", by=by, project="acme", number="1")

    row = next(r for r in listed.data["requirements"] if r["number"] == 1)
    assert row["why"] and row["why"] == one.data["why"]
