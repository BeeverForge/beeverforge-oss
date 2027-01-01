"""A person's words on a list are kept whole, or cut WITH a mark, through the real doors:
`open_request` / `close_request` / `requests` for the Tech Lead's list, `_settle` for a Needs
Action answer."""
from types import SimpleNamespace

import pytest

from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product import techlead_asks as asks
from beeverforge.roles import open_questions
from beeverforge.runtime.temporal import asks as the_asks
from beeverforge.util.cut import kept

WHOLE = "word " * 300  # 1,500 characters
PAST = "x" * 9000


def _marked(text: str, limit: int, of: int) -> bool:
    """Cut inside `limit`, with the mark `util/cut.py` writes: how long it was, how much is left."""
    return (len(text) <= limit and text.endswith("shown.]")
            and f"was cut here: {of:,} characters in total, the first " in text)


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
    assert _marked(shown["text"], asks.MAX_TEXT, 9000) and _marked(shown["said"], asks.MAX_TEXT, 9000)


def test_the_tech_lead_says_its_answer_in_1200_characters_and_marks_the_cut():
    whole = asks._answer(True, "queued", "y" * asks.MAX_SAID)["said"]
    assert whole == "y" * asks.MAX_SAID
    cut = asks._answer(True, "queued", "y" * (asks.MAX_SAID + 1))["said"]
    assert _marked(cut, asks.MAX_SAID, asks.MAX_SAID + 1)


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
    assert _marked(once, shared.MAX_ANSWER_ABOUT, 9000)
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
        assert _marked(once, limit, 1499)
        assert kept(once, limit) == once


@pytest.fixture
def proposing(monkeypatch):
    """A conversation opened with a proposed correction through the real registry, and answered
    through `give_answer`: what the person was shown, and what was written on the card."""
    said: list[str] = []
    written: list[str] = []
    monkeypatch.setattr(sessions, "_product", lambda project: "acme-kept-proposal")
    monkeypatch.setattr(sessions, "_record",
                        lambda project, thread, role, text, **kw: said.append(text))
    monkeypatch.setattr(the_asks, "apply_the_answer_on_the_card",
                        lambda project, tracker, card, **kw: written.append(kw["answer"])
                        or the_asks.Applied(recorded=True))
    project = SimpleNamespace(name="acme", language="en", product=None)
    module = SimpleNamespace(_tracker=lambda: None)

    def go(answer: str, *, proposed: str = "", requirement: str = "7"):
        thread = sessions.open_session(
            project, ticket=SimpleNamespace(id="#21", title="Apply the rates", raw=""),
            to_person=["Which rates?"], group="gate", requester="ana", requirement=requirement,
            proposed=proposed)
        shown = said[-1]
        assert sessions.give_answer(project, module, {"thread": thread, "text": answer},
                                    by="ana").ok
        return shown, written[-1]

    return go


@pytest.mark.parametrize("proposal", ["The rates are those of 2026.", WHOLE, PAST],
                         ids=["short", "of-1500-characters", "of-9000-characters"])
def test_a_plain_yes_writes_the_whole_correction_the_person_was_shown(proposing, proposal):
    shown, written = proposing("Yes.", proposed=proposal)
    assert proposal.strip() in shown, "the person agreed to something else than they were shown"
    assert written == proposal.strip()


def test_an_answer_in_the_person_s_own_words_is_written_and_not_the_correction(proposing):
    assert proposing("No: use 2025.", proposed="Use 2026.")[1] == "No: use 2025."


def test_a_conversation_with_no_correction_in_the_registry_takes_an_answer(proposing):
    """As every conversation the previous release opened is."""
    assert proposing("Yes.")[1] == "Yes."


def test_the_registry_keeps_the_correction_for_the_roles_list_of_open_questions(proposing):
    thread = shared.action_key("acme-kept-proposal", "card:21")
    proposing("Yes.", proposed=WHOLE)
    assert shared.get("acme-kept-proposal", thread).about["proposed"] == WHOLE.strip()


def _told_to_the_role(monkeypatch, *, question: str, proposed: str) -> str:
    """The line of the role's open questions for a conversation opened through the registry."""
    product = "acme-told-proposal"
    monkeypatch.setattr(sessions, "_product", lambda project: product)
    monkeypatch.setattr("beeverforge.product.key.product_key", lambda project: product)
    monkeypatch.setattr(sessions, "_record", lambda project, thread, role, text, **kw: None)
    project = SimpleNamespace(name="acme", language="en", product=None)
    thread = sessions.open_session(
        project, ticket=SimpleNamespace(id="#21", title="Apply the rates", raw=""),
        to_person=[question], group="gate", requester="ana", proposed=proposed)
    desk = SimpleNamespace(project=project, person="ana", conversation=thread)
    [told] = [x for x in open_questions._techlead(desk) if x.about[0] == thread]
    return told.line()


def test_a_long_question_does_not_take_the_wording_from_what_the_role_is_told(monkeypatch):
    told = _told_to_the_role(monkeypatch, question="Which rates? " + "It matters. " * 60,
                             proposed="Use the rates of 2026.")
    assert "Use the rates of 2026." in told


def test_a_wording_longer_than_the_role_is_told_says_where_it_was_cut(monkeypatch):
    told = _told_to_the_role(monkeypatch, question="Which rates?", proposed=WHOLE)
    assert WHOLE[:open_questions.SHOWN] in told and WHOLE.strip() not in told
    assert f"{len(WHOLE.strip()):,} characters" in told      # the mark says how long it is
