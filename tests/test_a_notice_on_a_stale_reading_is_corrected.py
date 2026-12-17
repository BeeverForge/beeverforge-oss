"""A notice the product owner raised on a card state that has since changed is never repeated as
current: it is withdrawn when the state was its whole cause, and shown beside the state now when
only a side remark of it went stale (`ops/notice.py`, `product/blockers.py`).

SEEN ON A DEPLOYMENT: a notice to the operators said a card was blocked and also waited on another,
"still in Backlog". The other card was closed that same day. Two days later the product owner said
the card "still depends on" it and on an operators' block, and once that the line "seems out of
date" and did nothing about it.

THE RULES.
  1. Before a notice is raised, the card it is ABOUT is read again; one closed since the role read
     it makes the notice a stale reading, and it is not raised. A card it merely names is a side
     remark: it never stops the notice, whose cause may be something else.
  2. A notice keeps the state of each card it names when it is raised. When the card it is about
     closed it is withdrawn by the product owner, with the reason, and leaves the list; when only a
     named side of it went stale — or it is about no card — it stays, with the state NOW and one
     line of what changed since.
  3. A notice that kept no card states never has the state in its text read as current: the state
     of each card it names now stands before it, and says its text is from when it was raised.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.ops import notice
from beeverforge.product import blockers
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import _actor, _card, _tracker

SEEN = ("The pipeline rejects the factory's pushes because of a branch rule only the platform "
        "team can change; this blocks #{b}, which also waits on #{a}, still in Backlog")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    from beeverforge.lifecycle import ports

    monkeypatch.setattr(ports.Ports, "comment", lambda self, card, text: "said")
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


def _close(project, card: str) -> None:
    from beeverforge.product.board import forget_board

    _tracker(project).close_ticket(card, "done")
    forget_board()


def _tickets(project):
    from beeverforge.product.board import read_board

    return read_board(project, limit=0, fresh=True)[0]


def _raise(project, *, about: str, other: str, card: str | None = None, rests: bool = True,
           conversation: str = "person:ana"):
    seen = SEEN.format(a=other, b=about)
    kept = notice.readings(_tickets(project), notice.named_cards({"card": about, "seen": seen}))
    return notice.notify(project, seen=seen, card=about if card is None else card,
                         conversation=conversation, by=notice.PRODUCT,
                         rests_on=kept if rests else None)


def _list(project):
    return blockers.of(project, jobs=[], language="en", by=_actor()).items


def _setup(project):
    first = _card(project, "Prepare the data", column="Backlog")
    second = _card(project, "Publish the report", waits=(first,))
    return first, second


def test_a_notice_keeps_the_state_of_every_card_it_names(deployment):
    import json

    from beeverforge.memory import messages

    first, second = _setup(deployment)
    told = _raise(deployment, about=second, other=first)

    [row] = messages.pending("acme")
    kept = json.loads(row.payload)["rests_on"]

    assert told.id and set(kept) == {first, second}, kept
    assert kept[first]["kind"] == "open" and kept[first]["column"] == "Backlog"


def test_THE_DEFECT_a_card_that_closed_is_said_closed_beside_a_notice_that_called_it_backlog(
        deployment):
    first, second = _setup(deployment)
    _raise(deployment, about=second, other=first)
    _close(deployment, first)

    [item] = _list(deployment)

    assert f"#{first} is closed" in item.why, item.why
    assert f"#{first} was in Backlog and is now closed" in item.why, item.why
    assert item.why.index("As of now") < item.why.index("still in Backlog"), "state now comes first"


def test_a_notice_nothing_moved_under_is_listed_as_it_was(deployment):
    first, second = _setup(deployment)
    _raise(deployment, about=second, other=first)

    [item] = _list(deployment)

    assert "Since it was raised" not in item.why and "from when it was raised" not in item.why


def test_THE_DEFECT_an_old_notice_that_kept_no_states_never_has_its_text_read_as_current(
        deployment):
    first, second = _setup(deployment)
    _raise(deployment, about=second, other=first, rests=False)
    _close(deployment, first)

    [item] = _list(deployment)

    assert item.why.startswith("As of now: "), item.why
    assert f"#{first} is closed" in item.why
    assert "from when it was raised, not from now" in item.why


def test_a_notice_whose_whole_cause_was_the_card_state_is_withdrawn_with_the_reason(
        deployment, monkeypatch):
    from beeverforge.memory import messages

    first, second = _setup(deployment)
    told = _raise(deployment, about=first, other=second)
    _close(deployment, first)

    lines = notice.withdraw_what_moved(deployment, _tickets(deployment), language="en",
                                       conversation="person:ana")

    assert len(lines) == 1 and told.id in lines[0] and "rested on" in lines[0], lines
    assert f"#{first} being in Backlog" in lines[0] and "is now closed" in lines[0]
    assert messages.pending("acme") == [], "it left the list"
    assert _list(deployment) == []
    assert notice.withdraw_what_moved(deployment, _tickets(deployment), language="en") == []


def test_a_notice_whose_cause_only_partly_moved_stays(deployment):
    from beeverforge.memory import messages

    first, second = _setup(deployment)
    _raise(deployment, about=second, other=first)
    _close(deployment, first)

    assert notice.withdraw_what_moved(deployment, _tickets(deployment), language="en") == []
    assert len(messages.pending("acme")) == 1


def test_whoever_was_told_in_another_conversation_is_told_it_was_withdrawn(deployment,
                                                                           monkeypatch):
    from beeverforge.product import door

    first, second = _setup(deployment)
    told = _raise(deployment, about=first, other=second, conversation="person:rui")
    _close(deployment, first)
    heard: list[tuple[str, str]] = []
    monkeypatch.setattr(door, "announce_now", lambda project, *, id, conversation, text:
                        heard.append((conversation, text)) or True)

    lines = notice.withdraw_what_moved(deployment, _tickets(deployment), language="en",
                                       conversation="person:ana")

    assert lines == [] and len(heard) == 1
    assert heard[0][0] == "person:rui" and told.id in heard[0][1]


def _turn(project, monkeypatch, *, closed: str, notice_card: str, seen: str):
    from beeverforge.runtime import card_state

    monkeypatch.setattr(card_state, "of", lambda p, ref, **kw: card_state.CardState(
        ref=str(ref), kind=card_state.CLOSED if str(ref) == closed else card_state.NOT_STARTED))
    ex = SimpleNamespace(project=project, module=SimpleNamespace(), lang="en",
                         thread="person:ana", text="why?", context={})
    return ex, SimpleNamespace(notices=[{"seen": seen, "card": notice_card}], text="")


def test_a_notice_is_not_raised_on_the_card_it_is_about_closed_since_the_role_read_it(
        deployment, monkeypatch):
    from beeverforge.product import engine

    first, second = _setup(deployment)
    _close(deployment, first)
    ex, answer = _turn(deployment, monkeypatch, closed=first, notice_card=first,
                       seen=SEEN.format(a=second, b=first))
    # the role's files read it as waiting; the board now says it is over
    monkeypatch.setattr(engine, "_moved_past", lambda *_a, **_k: "it is closed")

    lines = engine._tell_the_operators(ex, answer)

    assert notice.unanswered(deployment) == [], "nothing was raised on the stale reading"
    assert lines and "I read it again" in lines[0], lines


def test_THE_DEFECT_a_notice_that_only_names_a_closed_card_beside_its_cause_IS_raised(
        deployment, monkeypatch):
    from beeverforge.product import engine

    first, second = _setup(deployment)
    _close(deployment, first)
    ex, answer = _turn(deployment, monkeypatch, closed=first, notice_card=second,
                       seen=SEEN.format(a=first, b=second))

    assert engine._overtaken(ex, answer) == []
    lines = engine._tell_the_operators(ex, answer)

    [raised] = notice.unanswered(deployment)
    assert raised["card"] == second and lines, lines
    assert raised["rests_on"][first]["kind"] == "closed", "the closed card is kept, as it is"


def test_a_notice_about_no_card_is_never_withdrawn_on_the_states_of_the_cards_it_names(
        deployment):
    from beeverforge.memory import messages

    first, second = _setup(deployment)
    _raise(deployment, about=second, other=first, card="")
    _close(deployment, first)
    _close(deployment, second)

    assert notice.withdraw_what_moved(deployment, _tickets(deployment), language="en") == []
    assert len(messages.pending("acme")) == 1
    [item] = _list(deployment)
    assert f"#{first} is closed" in item.why and f"#{first} was in Backlog" in item.why


def test_a_notice_the_role_raises_keeps_what_the_board_read_when_it_was_raised(deployment,
                                                                               monkeypatch):
    import json

    from beeverforge.memory import messages
    from beeverforge.product import engine
    from beeverforge.runtime import card_state

    first, second = _setup(deployment)
    monkeypatch.setattr(card_state, "of", lambda project, ref, **kw: card_state.CardState(
        ref=str(ref), kind=card_state.NOT_STARTED))
    ex = SimpleNamespace(project=deployment, module=SimpleNamespace(), lang="en",
                         thread="person:ana", text="why?", context={})
    answer = SimpleNamespace(notices=[{"seen": SEEN.format(a=first, b=second), "card": second}],
                             text="")

    engine._tell_the_operators(ex, answer)

    [row] = messages.pending("acme")
    kept = json.loads(row.payload)["rests_on"]
    assert kept[first]["column"] == "Backlog" and kept[first]["kind"] == "open", kept
