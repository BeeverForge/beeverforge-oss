"""A card whose wait a person decided is still brought up to date when its part has a card.

SEEN ON A DEPLOYMENT: dozens of open cards in the Backlog kept "builds on a part … not filed yet"
for ever. `unfiled_waits.stale` left an open queued card to `settle`, and `settle` never writes a
wait a person decided: so neither touched it. The sentence is dead text there; only it is amended,
and the wait the person decided (`depends_on`) is never touched.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from beeverforge.contracts import waiting
from beeverforge.product import unfiled_waits
from tests.test_a_card_stops_saying_it_waits_for_a_part_that_has_its_card import (  # noqa: F401
    PART,
    _card,
    _round,
    _says,
    platform,
)


def _decided(card, by: str = "an-operator"):
    front = f"---\ndepends_on: ['#71']\ndepends_on_decided_by: {by}\n---\n"
    return card.model_copy(update={"body": front + card.body})


def test_an_open_backlog_card_with_a_decided_wait_says_the_card_the_part_has(platform):
    live = platform.over(_decided(_card("58", "Show the live request", on=PART)),
                         _card("70", PART))

    done = _round(live)

    assert [one.card for one in done] == ["#58"]
    assert "is filed as #70" in _says(live, "58") and waiting.title_in(_says(live, "58")) == ""


def test_the_wait_a_person_decided_is_never_changed_by_the_amend(platform):
    live = platform.over(_decided(_card("58", "Show the live request", on=PART)),
                         _card("70", PART))
    before = _says(live, "58").split("---\n")[1]

    _round(live)

    assert _says(live, "58").split("---\n")[1] == before
    assert "depends_on: ['#71']" in _says(live, "58")


def test_a_decided_card_whose_requirement_is_out_of_force_loses_the_sentence(platform):
    from tests.test_a_card_stops_saying_it_waits_for_a_part_that_has_its_card import _corpus

    platform.corpus = _corpus("superseded")
    live = platform.over(_decided(_card("58", "Show the live request", on=PART)))

    assert [one.card for one in _round(live)] == ["#58"]
    assert waiting.title_in(_says(live, "58")) == ""


def test_an_undecided_queued_card_is_still_left_to_the_settling(platform):
    live = platform.over(_card("58", "Show the live request", on=PART), _card("70", PART))

    assert _round(live) == [] and live.writes == []


def test_a_decided_card_is_bounded_per_round_with_the_others(platform):
    cards = [_decided(_card(str(100 + i), f"Card {i}", on=PART))
             for i in range(unfiled_waits.AMENDED_PER_ROUND + 3)]
    live = platform.over(*cards, _card("70", PART))

    assert len(_round(live)) == unfiled_waits.AMENDED_PER_ROUND
    assert len(_round(live)) == 3 and _round(live) == []
