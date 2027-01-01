"""A person's words on a list are kept whole, or cut WITH a mark, through the real doors:
`open_request` / `close_request` / `requests` for the Tech Lead's list, `_settle` for a Needs
Action answer."""
from types import SimpleNamespace

import pytest

from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product import techlead_asks as asks
from beeverforge.util.cut import CUT_MARK, kept

WHOLE = "word " * 300  # 1,500 characters
PAST = "x" * 9000


class World:
    language = "en"

    def __init__(self):
        self.rows = []
        self.tick = 0

    def now(self):
        self.tick += 1
        return f"2026-12-01T10:00:{self.tick:02d}+00:00"

    def read_ledger(self):
        return list(self.rows)

    def write_ledger(self, rows):
        self.rows.extend(rows)


def _asked(world, text, said):
    ident = asks.open_request(world, kind=asks.QUEUE, card="7", by="ana", text=text)
    asks.close_request(world, ident, {"ok": True, "outcome": "queued", "said": said}, card="7")
    return asks.requests(world.read_ledger())[0]


def test_a_tech_lead_question_and_answer_of_1500_characters_are_shown_whole():
    shown = _asked(World(), WHOLE, WHOLE)
    assert shown["text"] == WHOLE.strip() and shown["said"] == WHOLE.strip()


def test_a_tech_lead_question_and_answer_past_the_bound_end_with_a_mark():
    shown = _asked(World(), PAST, PAST)
    assert len(shown["text"]) == asks.MAX_TEXT and shown["text"].endswith(CUT_MARK)
    assert len(shown["said"]) == asks.MAX_TEXT and shown["said"].endswith(CUT_MARK)


def test_the_tech_lead_says_its_answer_in_1200_characters_and_marks_the_cut():
    whole = asks._answer(True, "queued", "y" * asks.MAX_SAID)["said"]
    assert whole == "y" * asks.MAX_SAID
    cut = asks._answer(True, "queued", "y" * (asks.MAX_SAID + 1))["said"]
    assert len(cut) == asks.MAX_SAID and cut.endswith(CUT_MARK)


def test_an_entry_the_previous_release_cut_is_loaded_and_shown_as_it_was():
    world = World()
    ident = asks.open_request(world, kind=asks.QUEUE, card="7", by="ana", text="q")
    opened = world.rows[0]
    old = "y" * 400  # what the previous release stored: cut at 400, with no mark
    world.rows[0] = opened.__class__(**{**opened.__dict__, "context": {**opened.context, "text": old}})
    asks.close_request(world, ident, {"ok": True, "outcome": "queued", "said": "z" * 400}, card="7")
    shown = asks.requests(world.read_ledger())[0]
    assert shown["text"] == old and shown["said"] == "z" * 400


def test_closing_a_request_twice_leaves_the_same_list():
    world = World()
    ident = asks.open_request(world, kind=asks.QUEUE, card="7", by="ana", text=WHOLE)
    answer = {"ok": True, "outcome": "queued", "said": PAST}
    asks.close_request(world, ident, answer, card="7")
    once = asks.requests(world.read_ledger())
    asks.close_request(world, ident, answer, card="7")
    assert asks.requests(world.read_ledger()) == once


@pytest.fixture
def entry(monkeypatch):
    monkeypatch.setattr(sessions, "_product", lambda project: "acme-kept-words")
    item, _ = shared.ensure_action("acme-kept-words", "action:card-7", name="Card 7", by="ana",
                                   about={"card": "7", "group": "now"})
    return item


def _answer_of(entry) -> str:
    return shared.get("acme-kept-words", entry.key).about.get("answer", "")


def test_an_answer_of_1500_characters_on_a_needs_action_entry_is_kept_whole(entry):
    assert sessions._settle(None, entry, where="chat", by="ana", answer=WHOLE)
    assert _answer_of(entry) == WHOLE.strip()


def test_an_answer_past_the_bound_is_marked_and_settling_again_changes_nothing(entry):
    assert sessions._settle(None, entry, where="chat", by="ana", answer=PAST)
    once = _answer_of(entry)
    assert len(once) == shared.MAX_ANSWER_ABOUT and once.endswith(CUT_MARK)
    assert sessions._settle(None, entry, where="chat", by="ana", answer=once)
    assert _answer_of(entry) == once


def test_an_answer_the_previous_release_cut_at_600_is_loaded_and_shown_as_it_was(entry):
    old = "y" * 600
    shared.settle_action("acme-kept-words", entry.key, answer=old)
    assert _answer_of(entry) == old
    assert sessions._settle(None, entry, where="chat", by="ana", answer=old)
    assert _answer_of(entry) == old


def test_a_text_cut_after_a_space_is_kept_again_as_it_is():
    """Ordinary prose, at every place a cut can fall in a word and after it."""
    for limit in range(100, 112):
        once = kept("word " * 300, limit)
        assert len(once) <= limit and once.endswith(CUT_MARK)
        assert kept(once, limit) == once


def _shown_to_the_person(monkeypatch, proposed: str) -> str:
    said: list[str] = []
    monkeypatch.setattr(sessions, "_product", lambda project: "acme-kept-proposal")
    monkeypatch.setattr(sessions, "_record",
                        lambda project, thread, role, text, **kw: said.append(text))
    project = SimpleNamespace(name="acme", language="en", product=None)
    sessions.open_session(project, to_person=["Which rates?"], group="gate", requester="ana",
                          requirement="7", proposed=proposed)
    return said[-1]


def test_a_correction_proposed_to_a_person_is_shown_whole_or_marked(monkeypatch):
    assert WHOLE.strip() in _shown_to_the_person(monkeypatch, WHOLE)
    shown = _shown_to_the_person(monkeypatch, PAST)
    assert CUT_MARK in shown and "x" * (shared.MAX_ANSWER_ABOUT - len(CUT_MARK)) in shown
