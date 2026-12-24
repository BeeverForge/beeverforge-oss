"""`finish`: a card whose change is merged and that no job holds is taken to its delivery by the
tech lead, over the act the platform has for it (`recheck`).

  1. it performs that act, writes one sentence on the card as the other tools do, and counts as an
     act of the card (the same-act limit);
  2. it is refused, with what to do instead and nothing written, when a job holds the card or the
     change is not merged;
  3. the instructions name it in one line.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from pathlib import Path

from beeverforge.roles import limits
from tests.a_techlead_session import Floor, floor, git_bed  # noqa: F401


def _said_on(floor: Floor, card: str) -> list[str]:
    return [c.body for c in floor.session.desk().module()._tracker().comments(card, limit=30)]


def test_finish_takes_the_card_to_its_delivery_and_says_so_on_the_card(floor):
    card = floor.a_card()
    text, refused = floor.call("finish", number=card, why="its pull request merged after the stop")
    assert not refused, text
    assert floor.acts("recheck") == [("recheck", {"issue": card})]
    assert any("took the card to its delivery. its pull request merged after the stop" in b
               for b in _said_on(floor, card))


def test_finish_is_counted_like_the_other_acts(floor):
    card = floor.a_card()
    for turn in range(limits.SAME_ACT_MOST):
        assert not floor.call("finish", desk=floor.desk(turn=f"t{turn}"), number=card,
                              why="again")[1]
    assert limits.times_done(floor.desk(), card, "finish") == limits.SAME_ACT_MOST
    text, refused = floor.call("finish", desk=floor.desk(turn="t9"), number=card, why="once more")
    assert refused and "already made" in text
    assert len(floor.acts("recheck")) == limits.SAME_ACT_MOST


def test_finish_while_a_job_holds_the_card_is_refused_with_what_to_do_instead(floor):
    card = floor.a_card()
    floor.parked(card)
    text, refused = floor.call("finish", number=card, why="x")
    assert refused and "A job holds" in text and "`carry_on`" in text
    assert not floor.performed and not any("delivery" in b for b in _said_on(floor, card))


def test_finish_of_a_change_that_is_not_merged_is_refused_and_says_what_to_do(floor):
    card = floor.a_card()
    floor.refuses["recheck"] = "the pull request is not merged"
    text, refused = floor.call("finish", number=card, why="x")
    assert refused and "the pull request is not merged" in text
    assert "`merge`" in text and "Nothing was changed" in text
    assert limits.times_done(floor.desk(), card, "finish") == 0


def test_the_instructions_name_finish_in_one_line():
    import beeverforge.roles as roles

    text = (Path(roles.__file__).parent / "instructions" / "techlead.md").read_text()
    assert len([line for line in text.splitlines() if "finish it" in line]) == 1
