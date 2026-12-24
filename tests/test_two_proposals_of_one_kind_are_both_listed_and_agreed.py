"""A session that keeps two proposals of one kind keeps both: each is listed by `product pending`
to the person it waits for, to nobody else, and each is agreed."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import asyncio

from beeverforge.actions.base import FLOOR, PRODUCT, Actor
from beeverforge.actions.catalog import _product_pending
from beeverforge.roles import waiting
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401

ONE = {"title": "Reports keep the filter", "why": "They filter again every time.",
       "must_be_true": ["the filter is still there the next day"]}
TWO = {"title": "Export in colour", "why": "They print it.",
       "must_be_true": ["the export has colour"]}


def _pending(who: str) -> list[str]:
    by = Actor(id=who, display=who, via="cli", admin=True, scopes=frozenset({FLOOR, PRODUCT}))
    outcome = asyncio.run(_product_pending(project="acme", by=by))
    assert outcome.ok, outcome
    return [row["text"] for row in outcome.data["pending"]]


def test_two_proposals_of_one_kind_both_wait_are_listed_and_are_agreed(session):
    session.wrote("keep the filter, and colour the export")
    desk = session.desk()
    for terms in (ONE, TWO):
        text, refused = session.call(desk, "propose_requirement", **terms)
        assert not refused, text

    assert _pending(ADMIN) == [ONE["title"], TWO["title"]]
    assert _pending("bruno") == []

    _after, answered = session.yes(desk, "yes to both")

    assert answered["outcome"] == "done", answered["said"]
    assert waiting.waiting(session.project, ADMIN, "room") == []
    assert _pending(ADMIN) == []
