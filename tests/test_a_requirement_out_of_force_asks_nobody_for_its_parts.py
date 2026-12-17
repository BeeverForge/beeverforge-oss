"""A requirement that is superseded or dropped asks nobody for the parts of it with no card.

SEEN ON A DEPLOYMENT: most of the things a product's list of what is stopped asked its owner
to do were about requirements that were out of force, the oldest for weeks. The list read the
breakdown's record of parts left out and never the requirement's status; the record closes when the
requirement's next breakdown ends, and a requirement that was replaced is never broken down again,
so nothing the person could do made the item go away.

Pinned on the real ledger and the real list: the requirement out of force is left out, what replaced
it is listed when it has parts with no card, a chain that ends in a dropped text asks nobody, and
the hourly round closes the record with why.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import blockers, unfiled
from beeverforge.product.corpus import Corpus, Requirement
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import _actor, _card


def _left_out(title: str):
    return SimpleNamespace(ok=False, detail=f"“{title}” was not filed.", front=title,
                           because="it names no test")


def _corpus(*rows: tuple[int, str, int | None]) -> Corpus:
    return Corpus(requirements=[Requirement(number=n, slug=f"r{n}", path=f"requirements/{n}.md",
                                            status=status, superseded_by=by)
                                for n, status, by in rows])


@pytest.fixture
def requirements(monkeypatch):
    """Which requirements the product has: set by the test."""
    from beeverforge.techlead import sight

    held: dict = {}

    def context(_project):
        return SimpleNamespace(available=True, corpus=held["corpus"], link=SimpleNamespace(kind=""),
                               reason="")

    monkeypatch.setattr(sight, "_product_context", context)
    monkeypatch.setattr(blockers, "unreadable", lambda _project: {})
    return lambda *rows: held.update(corpus=_corpus(*rows))


def _items(project):
    return blockers.of(project, jobs=[], language="en", by=_actor()).items


def _keys(project) -> list[str]:
    return sorted(i.key for i in _items(project))


def test_a_superseded_requirement_is_not_listed_and_what_replaced_it_is(deployment, requirements):  # noqa: F811
    requirements((1, "superseded", 2), (2, "accepted", None))
    unfiled.record(deployment, 1, [_left_out("Price table")])
    unfiled.record(deployment, 2, [_left_out("Price table")])

    assert _keys(deployment) == ["unfiled:2"]


def test_a_dropped_requirement_is_not_listed(deployment, requirements):  # noqa: F811
    requirements((3, "dropped", None), (4, "accepted", None))
    unfiled.record(deployment, 3, [_left_out("Rates")])

    assert _keys(deployment) == []


def test_a_requirement_in_force_is_listed_as_before(deployment, requirements):  # noqa: F811
    requirements((5, "accepted", None))
    unfiled.record(deployment, 5, [_left_out("Rates")])

    assert _keys(deployment) == ["unfiled:5"]


def test_a_requirement_replaced_by_one_that_was_dropped_asks_nobody(deployment, requirements):  # noqa: F811
    requirements((1, "superseded", 2), (2, "dropped", None))
    unfiled.record(deployment, 1, [_left_out("Price table")])

    assert _keys(deployment) == []
    assert unfiled.retirement(_corpus((1, "superseded", 2), (2, "dropped", None)), 1).carrier is None


def test_a_chain_of_replacements_ends_at_the_one_in_force(deployment, requirements):  # noqa: F811
    corpus = _corpus((8, "superseded", 12), (12, "superseded", 13), (13, "superseded", 19),
                     (19, "accepted", None))

    assert unfiled.retirement(corpus, 8).carrier == 19
    assert unfiled.retirement(corpus, 19) is None


def test_the_parts_awaited_of_a_requirement_out_of_force_are_not_listed(deployment, requirements):  # noqa: F811
    requirements((5, "superseded", 6), (6, "dropped", None))
    _card(deployment, "Screen", on_title="REQ-0005: Price table", requirement=5)

    assert [k for k in _keys(deployment) if k == "unfiled:5"] == []


def test_the_round_closes_the_record_with_why_and_leaves_the_rest(deployment):  # noqa: F811
    from beeverforge.memory import store
    from beeverforge.memory.ledger import UNFILED, fold

    corpus = _corpus((1, "superseded", 2), (2, "accepted", None), (3, "dropped", None))
    for number in (1, 2, 3):
        unfiled.record(deployment, number, [_left_out("Price table")])

    closed = unfiled.settle_retired(deployment, corpus)

    assert sorted(c.number for c in closed) == [1, 3]
    rows = {row.subject: row for row in fold(store.read("acme")) if row.kind == UNFILED}
    assert rows["1"].outcome == "superseded_by_2" and rows["3"].outcome == "dropped"
    assert rows["2"].waiting
    assert unfiled.settle_retired(deployment, corpus) == [], "closed twice"
