"""A Stop after the role told the operators knows the notice was written (#1016).

A notice is performed at once, with no yes (`ops/notice.py`), and it lands where operators look:
the project's inbox (a row the messages' own door counts), the project's channel when that is not
the panel, and a comment on the card. Each place that took it is a write of the turn, counted on
its stop; a notice the same day already holds, or one that landed nowhere, writes nothing."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.ops import notice
from beeverforge.product import engine, stop
from beeverforge.product.engine import Message
from beeverforge.product.role import read_answer
from tests.test_a_stop_after_a_write_says_what_was_recorded_stays import ADMIN, STAYS
from tests.test_the_po_streams_its_answer_and_can_be_stopped import (  # noqa: F401 — the bed
    _Module,
    _project,
    _Staged,
    memory,
    metered,
)
from tests.the_sink_door import SINK_DOOR

SEEN = "the trunk pipeline cannot push the images: the registry refuses the factory's credential"


@pytest.fixture(autouse=True)
def _fresh():
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


def _where_it_lands(monkeypatch, *, inbox: bool, card: bool, channel: bool) -> list:
    """The inbox takes the row or not; the card's door's comment port says it or raises; the
    project's channel is a chat that takes the post, or the panel (whose channel IS the inbox)."""
    from beeverforge.adapters.channel import panel
    from beeverforge.lifecycle import ports

    landed: list = []

    def _record(row):
        landed.append(("inbox", row.kind)) if inbox else None
        return inbox

    monkeypatch.setattr(SINK_DOOR, lambda *a, **k: SimpleNamespace(record=_record))
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda *a, **k: [])

    def _comment(self, card_, text):
        if not card:
            raise RuntimeError("the tracker is down")
        landed.append(("card", card_))
        return "said"

    monkeypatch.setattr(ports.Ports, "comment", _comment)

    class _Chat:
        def say(self, *, project, channel, text):
            landed.append(("channel", channel))
            return True

    monkeypatch.setattr("beeverforge.adapters.channel.build_channel",
                        lambda project: _Chat() if channel else panel.PanelChannel.__new__(
                            panel.PanelChannel))
    monkeypatch.setattr("beeverforge.adapters.channel.registry.channel_destination",
                        lambda project: "C0OPS")
    return landed


@pytest.mark.parametrize("inbox, card, channel, place", [
    (True, False, False, "inbox"),
    (False, True, False, "card"),
    (False, False, True, "channel"),
], ids=["the-inbox", "the-card", "the-channel"])
def test_each_place_a_notice_lands_counts_on_the_turn(monkeypatch, inbox, card, channel, place):
    landed = _where_it_lands(monkeypatch, inbox=inbox, card=card, channel=channel)
    halt = stop.TurnStop()

    with stop.holding(halt):
        notice.notify(_project(), seen=SEEN, card="15" if card else "", conversation="C0PROD")

    assert [p for p, _ in landed] == [place], "the scene was not set"
    assert halt.writes >= 1, f"a notice that landed in {place} is not known to the turn"
    counted = halt.writes
    notice.notify(_project(), seen=SEEN + " again", card="16" if card else "",
                  conversation="C0PROD")
    assert halt.writes == counted, "a notice outside the turn was counted on it"


def test_a_notice_that_landed_nowhere_or_was_filed_already_today_writes_nothing(monkeypatch):
    landed = _where_it_lands(monkeypatch, inbox=False, card=False, channel=False)
    halt = stop.TurnStop()

    with stop.holding(halt):
        notice.notify(_project(), seen=SEEN, card="15", conversation="C0PROD")
    assert landed == [] and halt.writes == 0, "a notice that landed nowhere was counted"

    _where_it_lands(monkeypatch, inbox=True, card=True, channel=False)
    notice.notify(_project(), seen=SEEN + " today", card="17", conversation="C0PROD")
    with stop.holding(halt):
        again = notice.notify(_project(), seen=SEEN + " today", card="17",
                              conversation="C0PROD")
    assert again.again and halt.writes == 0, "a notice the day already held was counted"


@pytest.mark.parametrize("refuses", ["says-no", "raises"])
def test_a_notice_the_projects_channel_did_not_take_writes_nothing_there(monkeypatch, refuses):
    """A chat channel that answers no, or breaks: the notice is in the inbox and the log only, and
    neither is counted here (the inbox refuses its row too)."""
    _where_it_lands(monkeypatch, inbox=False, card=False, channel=True)
    tried: list = []

    class _Refusing:
        def say(self, *, project, channel, text, **_k):
            tried.append(channel)
            if refuses == "raises":
                raise RuntimeError("the chat is down")
            return False

    monkeypatch.setattr("beeverforge.adapters.channel.build_channel",
                        lambda project, *_a, **_k: _Refusing())
    halt = stop.TurnStop()

    with stop.holding(halt):
        notice.notify(_project(), seen=SEEN + f" {refuses}", card="", conversation="C0PROD")

    assert tried == ["C0OPS"], "the channel was never asked: the scene was not set"
    assert halt.writes == 0, "a notice the channel did not take was counted"


class _TellsTheOperatorsThenProposes(_Module):
    """The role's reply reports a platform defect and proposes a fact for the glossary; the person
    presses Stop as the reply is written, and the staging door hears it."""

    def __init__(self, tmp_path, stopper) -> None:
        super().__init__(tmp_path, "unused", _Staged())
        self.stopper = stopper

    def answer(self, question, **_kw):
        self.stopper.request("ana")
        return read_answer("Isso é do ferramental da fábrica.\n"
                           f"[[AVISO_OPERADORES: {SEEN}; #15]]\n"
                           "[[FATO: um relatório mensal é sempre exportado em PDF]]")


def test_a_stop_after_the_role_told_the_operators_says_what_was_recorded_stays(
        tmp_path, memory, metered, monkeypatch):  # noqa: F811
    """The inbox refuses the row; the card's comment is the notice's one write, and it stays.
    The conversation's case is noted by its own door at every turn (counted in its own test), so
    it is left out here: a whole turn could not tell the two apart."""
    project, stopper = _project(), stop.TurnStop()
    landed = _where_it_lands(monkeypatch, inbox=False, card=True, channel=False)
    monkeypatch.setattr("beeverforge.product.case.note_turn", lambda *a, **k: None)

    said = engine.turn(project, Message(project="books", conversation="C0PROD", room="C0PROD",
                                        speaker=ADMIN, text="o quadro não abre", id="m7"),
                       module=_TellsTheOperatorsThenProposes(tmp_path, stopper), halt=stopper)

    assert ("card", "#15") in landed, "the notice was not written: the scene was not set"
    assert [r.text for r in said if r.kind != "receipt"][-1] == STAYS
