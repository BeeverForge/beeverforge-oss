"""What a person's words do in the classic form of the role (review of the classic reading)."""
# ruff: noqa: F811,F401
from __future__ import annotations

import pytest

from beeverforge.product import cards, staging
from tests.test_what_the_role_waits_for_survives_a_restart import (
    ADMIN,
    GESTURE,
    GOOD,
    KEY,
    _past_every_deadline,
    _project,
    _Role,
    _say,
    store,
)

MINE = staging.key_for(KEY, ADMIN)
NEW = {**GOOD, "title": "Exportar o fecho em Excel"}


class _Says(_Role):
    """The model that judges a reply reads "record it" as a yes, as the real one does."""

    def confirmed(self, reply, *, proposal):
        return "approve"


@pytest.mark.parametrize("word", ["regista", "registra isso", "guarda", "record it", "save it"])
@pytest.mark.parametrize("restart", [True, False])
def test_record_it_is_about_what_waits_now_not_a_lapsed_one_told_before(word, restart):
    role = _Says(GOOD, NEW)
    _say(role, GESTURE)
    with _past_every_deadline():
        _say(role, "quantos cartões temos?")          # says once that the first one lapsed
        if restart:
            staging._reset_for_tests()
            cards._OPEN.clear()
        shown = _say(role, GESTURE)
        assert NEW["title"] in shown
        _say(role, word)
        waits = staging.pending_for(MINE, project=_project())
        assert [f["title"] for f in role.filed] == [NEW["title"]], (waits, role.filed)


# ── a wait a person decided survives the card being written again ───────────────────────────────

from tests.a_product_session import ADMIN as PERSON  # noqa: E402
from tests.test_what_was_read_before_the_yes_decides_the_write import (  # noqa: E402
    SECOND,
    _card,
    _front,
    _module,
    _proposed,
    _with_its_card,
    _writes,
    git_bed,
    session,
)


def _decided(session, ref: str):
    other = _module(session).file_ticket(title="Choose the template", described="x",
                                         reported_by=PERSON)
    done = _module(session).correct_split(ref, actor=PERSON, depends_on=[other.ref],
                                          because="the template comes first")
    assert done.ok, done
    return other.ref


def test_a_wait_a_person_decided_is_kept_when_the_card_is_written_again(session, monkeypatch):
    number, ref = _with_its_card(session)
    other = _decided(session, ref)
    before = _card(session, ref).waits_decided
    _writes(monkeypatch, _front(SECOND, already_on_board=ref))
    _proposed(session, SECOND, supersedes=[number])

    [again] = _module(session).open_cards_for(number, actor=PERSON)

    card = _card(session, ref)
    assert again.rewritten, again
    assert [canonical(d) for d in card.depends_on] == [canonical(other)], card.raw[:400]
    assert card.waits_decided.by == before.by and card.waits_decided.because == before.because
    assert card.waits_decided.at == before.at


def test_a_wait_the_tech_lead_wrote_is_the_new_texts_to_change(session, monkeypatch):
    number, ref = _with_its_card(session)
    other = _module(session).file_ticket(title="Choose the template", described="x",
                                         reported_by=PERSON)
    _writes(monkeypatch, _front(SECOND, already_on_board=ref, depends_on=[other.ref]))
    _proposed(session, SECOND, supersedes=[number])

    [again] = _module(session).open_cards_for(number, actor=PERSON)

    assert again.rewritten
    assert [canonical(d) for d in _card(session, ref).depends_on] == [canonical(other.ref)]


def test_a_wait_a_person_decided_that_the_board_makes_a_circle_is_said_never_dropped(
        session, monkeypatch):
    number, ref = _with_its_card(session)
    other = _decided(session, ref)
    # the other card was mended by hand to wait for this one
    tracker = _module(session)._tracker()
    held = tracker.get_ticket(other.lstrip("#"))
    tracker.update_body(other, f"---\ndepends_on: [\"#{ref}\"]\n---\n{held.raw}")
    from beeverforge.product.board import forget_board
    forget_board()
    _writes(monkeypatch, _front(SECOND, already_on_board=ref))
    _proposed(session, SECOND, supersedes=[number])

    [done] = _module(session).open_cards_for(number, actor=PERSON)

    assert not done.ok and done.because, done
    assert [canonical(d) for d in _card(session, ref).depends_on] == [canonical(other)]


def canonical(ref) -> str:
    return str(ref).lstrip("#")


# ── a conversation somebody deleted is never written to again ───────────────────────────────────

from tests.a_product_session import said  # noqa: E402
from tests.test_what_waits_for_a_person_is_told_before_it_ends_and_comes_back import (  # noqa: E402
    _a_round,
    _restarted,
)
from tests.the_chat_turn import chat_turn  # noqa: E402
from tests.the_tree_read_once import parsed  # noqa: E402

PRIVATE = f"person:{ADMIN}"


def _here(role, text):
    return str(chat_turn(_project(), text=text, user=ADMIN, thread=PRIVATE, module=role))


@pytest.mark.parametrize("minutes", [60, 130, 600])
def test_the_round_writes_nothing_to_a_conversation_somebody_deleted(said, monkeypatch, minutes):
    from beeverforge.product import sessions as convs

    role = _Role(GOOD)
    _here(role, GESTURE)
    convs.delete(_project(), conversation=PRIVATE)

    assert _a_round(monkeypatch, minutes) == 0 and said == []
    assert staging.pending_for(staging.key_for(PRIVATE, ADMIN), project=_project()) is None


def test_a_proposal_that_expired_before_the_deletion_is_not_told_either(said, monkeypatch):
    from beeverforge.product import sessions as convs

    role = _Role(GOOD)
    _here(role, GESTURE)
    with _past_every_deadline():
        staging.pending_for(staging.key_for(PRIVATE, ADMIN), project=_project())  # finds it ended
        convs.delete(_project(), conversation=PRIVATE)

        assert _a_round(monkeypatch, 150) == 0 and said == []


def test_a_card_question_held_in_a_deleted_conversation_is_not_told(said, monkeypatch):
    from beeverforge.product import sessions as convs

    role = _Role(GOOD, GOOD, blocks=2)
    _here(role, GESTURE)
    convs.delete(_project(), conversation=PRIVATE)

    assert _a_round(monkeypatch, 60) == 0 and said == []


def test_nothing_staged_in_this_process_outlives_the_conversation():
    from beeverforge.product import sessions as convs

    role = _Role(GOOD)
    _here(role, GESTURE)
    assert any(staging.conversation_of(k, e) == PRIVATE for k, e in staging._PENDING.items())

    convs.delete(_project(), conversation=PRIVATE)

    assert not any(staging.conversation_of(k, e) == PRIVATE for k, e in staging._PENDING.items())


def test_the_round_still_tells_a_conversation_nobody_deleted(said, monkeypatch):
    role = _Role(GOOD)
    _here(role, GESTURE)

    assert _a_round(monkeypatch, 60) == 1 and len(said) == 1


def test_a_deleted_conversation_is_not_offered_its_lapsed_proposal(said, monkeypatch):
    from beeverforge.product import sessions as convs

    role = _Role(GOOD)
    _here(role, GESTURE)
    with _past_every_deadline():
        convs.delete(_project(), conversation=PRIVATE)
        assert "Exportar" not in _here(role, "bom dia")
        assert staging.peek_lapsed(PRIVATE, person=ADMIN, project=_project()) is None


def test_every_writer_of_the_events_that_speak_into_a_conversation_is_named():
    """Whatever the hourly rounds write into a conversation must pass by a deleted one. The writers
    are counted: a new one fails here until its author says how it knows the conversation is there
    (`showings.ending` for the showings that end)."""
    import ast
    from pathlib import Path

    import beeverforge.product.events as events

    tree = parsed(Path(events.__file__))
    writers = sorted(f.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
                     and any(isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_in"
                             for c in ast.walk(f)) and f.name != "_in")
    assert writers == KNOWN_WRITERS, writers


#: the showings that end is the one that asks "was it forgotten" (`showings.ending`); the others
#: tell a card's own thread what happened to the card, and are not read from a record of proposals
KNOWN_WRITERS = [
    "card_moved", "ci_went_red", "document_ingested", "imported", "lanes_held_at_the_gate",
    "preview_up", "pull_requests_at_the_gate", "ready_to_try", "showing_ends",
    "to_try_at_the_stage", "tried_it_right", "went_in"]


# ── "continua" goes on with a card's question only when nothing else was talked of since ───────

from tests.test_what_the_role_waits_for_survives_a_restart import ASK  # noqa: E402


@pytest.fixture
def _the_wait_ended_when_the_question_was_held(monkeypatch):
    """The lines of a test are stamped by the real clock, only the waits' clocks are moved: so the
    question's end is, for the lines, the moment it was held."""
    monkeypatch.setattr("beeverforge.product.engine.PROPOSAL_TTL_SECONDS", 0)


@pytest.mark.parametrize("word", ["continua", "continue", "continuar", "resume", "go on"])
def test_a_bare_continue_after_other_talk_goes_on_with_the_talk(
        word, _the_wait_ended_when_the_question_was_held):
    role = _Role(GOOD, GOOD, GOOD, blocks=2)
    _say(role, GESTURE)
    with _past_every_deadline():
        _restarted()
        _say(role, "quantos cartões temos?")
        _say(role, "explica o fecho do mês, por favor")
        before = role.answered

        out = _say(role, word)

        assert ASK not in out, out
        assert role.answered == before + 1, "the message went to the role"


@pytest.mark.parametrize("word", ["continua", "go on"])
def test_a_bare_continue_right_after_the_question_ended_asks_it_again(
        word, _the_wait_ended_when_the_question_was_held):
    role = _Role(GOOD, GOOD, GOOD, blocks=2)
    _say(role, GESTURE)
    with _past_every_deadline():
        _restarted()

        out = _say(role, word)

        assert ASK in out, out


# ── a mend by hand that changes nothing of what is promised stops no card ───────────────────────

from tests.test_what_was_read_before_the_yes_decides_the_write import FIRST, _by_hand  # noqa: E402


@pytest.mark.parametrize("was, now", [
    ("finance closes the month", "Finance closes the month."),
    ("finance closes the month", "finance  closes the month,"),
    ("finance closes the month", "finance closes the “month”"),
])
def test_a_mend_that_changes_nothing_it_promises_stops_no_card(session, was, now):
    from beeverforge.product import new_text

    number, ref = _with_its_card(session)
    assert _module(session).accept(number, actor=PERSON).ok
    _by_hand(session, number, was, now)

    assert new_text.behind(_module(session)) == []
    assert new_text.hold_the_behind(_module(session)) == ([], [])
    assert _card(session, ref).earlier_text is None


def test_a_mend_that_changes_what_it_promises_still_stops_the_card(session):
    from beeverforge.product import new_text

    number, ref = _with_its_card(session)
    assert _module(session).accept(number, actor=PERSON).ok
    _by_hand(session, number, "finance closes the month", "finance closes the quarter")

    assert [t.number for t, _ in new_text.behind(_module(session))] == [ref]


def test_a_limit_or_a_range_is_another_text():
    from beeverforge.product.authoring import terms_digest

    def text(line: str) -> str:
        return f"# REQ-0001: Pack\n\n## Must be true\n\n- {line}\n"

    assert terms_digest(text("at most 5%")) != terms_digest(text("at most 5"))
    assert terms_digest(text("between 5-10")) != terms_digest(text("between 510"))
    assert terms_digest(text("1/2 the pack")) != terms_digest(text("12 the pack"))
    assert terms_digest(text("At most 5%.")) == terms_digest(text("at most  5%"))


def test_a_yes_that_only_mends_letters_of_the_text_holds_no_card(session, monkeypatch):
    number, ref = _with_its_card(session)
    again = _proposed(session, FIRST.upper() + ".", supersedes=[number])

    assert again == number, "it is the same requirement written anew"

    assert _card(session, ref).earlier_text is None


# ── one who may not agree cannot take an agreed requirement out of force ────────────────────────

from tests.a_product_session import OUTSIDER  # noqa: E402
from tests.test_what_was_read_before_the_yes_decides_the_write import (  # noqa: E402
    _draft,
    _numbers,
    _one,
    _says,
    _waiting,
)

ROOM_OF_BRUNO = "room-bruno"


def _the_draft_that_replaces_the_agreed():
    from tests.test_what_was_read_before_the_yes_decides_the_write import _draft as draft

    return draft("it grows by client", "Seed, by client", supersedes=[1])


@pytest.mark.parametrize("language, yes, stays", [
    ("en", "yes", "stays in force"), ("pt-BR", "sim", "continua valendo")])
def test_a_yes_of_one_who_may_not_agree_leaves_the_agreed_one_in_force(
        session, language, yes, stays):
    theirs = _the_draft_that_replaces_the_agreed()

    shown = _says(session, "another seed", theirs, user=OUTSIDER, thread=ROOM_OF_BRUNO,
                  language=language)
    assert stays in shown and "ana" in shown and "rui" in shown, shown
    done = _says(session, yes, theirs, user=OUTSIDER, thread=ROOM_OF_BRUNO, language=language)

    assert _one(session, 1).is_live and _one(session, 1).is_promise, done
    assert _one(session, 1).superseded_by is None
    assert _numbers(session) == [1, 2], "their draft is kept, as their request"
    assert not _one(session, 2).is_promise


def test_a_duplicates_conflict_is_a_replacement_they_may_not_make_either(session):
    from beeverforge.product.role import Conflict, ProductAnswer

    draft = _draft("it grows by client", "Seed, by client",
                   conflicts=[Conflict(requirement=1, kind="duplicates", explanation="same")])

    done = _module(session, OUTSIDER).propose(
        ProductAnswer(ok=True, draft=draft), actor=OUTSIDER, asked_by=OUTSIDER,
        date="2026-12-18", on_own_behalf=True)

    assert done.ok, done
    assert _one(session, 1).is_live and _one(session, 1).superseded_by is None


def test_what_nobody_agreed_to_is_still_replaced_by_one_who_may_not_agree(session):
    from beeverforge.product.role import ProductAnswer

    first = _module(session, PERSON).propose(
        ProductAnswer(ok=True, draft=_draft("a text nobody agreed to", "Unagreed pack")),
        actor=PERSON, asked_by=PERSON, date="2026-12-18")
    assert first.ok and not _one(session, first.number).is_promise
    draft = _draft("it is by client", "Unagreed pack, by client", supersedes=[first.number])

    done = _module(session, PERSON).propose(
        ProductAnswer(ok=True, draft=draft), actor=OUTSIDER, asked_by=OUTSIDER,
        date="2026-12-18", on_own_behalf=True)

    assert done.ok and _one(session, first.number).superseded_by == done.number, done


def test_one_who_may_agree_is_not_told_the_agreed_one_stays(session):
    shown = _says(session, "another seed", _the_draft_that_replaces_the_agreed(), user=PERSON,
                  thread="room-ana")

    assert "no longer in force" in shown and "stays in force" not in shown, shown


def test_the_write_itself_refuses_to_replace_what_they_may_not_take_away(session):
    from beeverforge.product.role import ProductAnswer

    done = _module(session, OUTSIDER).propose(
        ProductAnswer(ok=True, draft=_the_draft_that_replaces_the_agreed()), actor=OUTSIDER,
        asked_by=OUTSIDER, date="2026-12-18", on_own_behalf=True)

    assert done.ok, done
    assert _one(session, 1).is_live and _one(session, 1).superseded_by is None


def test_the_yes_of_one_who_may_agree_does_both(session):
    from beeverforge.product.role import ProductAnswer

    done = _module(session, PERSON).propose(
        ProductAnswer(ok=True, draft=_the_draft_that_replaces_the_agreed()), actor=PERSON,
        asked_by=PERSON, date="2026-12-18")

    assert done.ok, done
    assert _one(session, 1).superseded_by == done.number and not _one(session, 1).is_live


# ── after a proposal lapsed, a no that asks for something goes to the role ──────────────────────

ASKS = "não, quero outra coisa: preciso de exportar o fecho do mês em Excel até sexta"


class _Heard(_Role):
    def answer(self, question, **k):
        self.heard = [*getattr(self, "heard", []), question]
        return super().answer(question, **k)


@pytest.mark.parametrize("between", [0, 1])
def test_a_no_that_asks_for_something_reaches_the_role(between):
    from beeverforge.product.voice import proposal_expired

    role = _Heard(GOOD)
    _say(role, GESTURE)
    with _past_every_deadline():
        for _ in range(between):
            _say(role, "quantos cartões temos?")

        out = _say(role, ASKS)

        assert ASKS in getattr(role, "heard", []), out
        assert proposal_expired(language="pt-BR") not in out


@pytest.mark.parametrize("word", ["não", "no", "Não."])
def test_a_bare_no_after_the_proposal_lapsed_is_answered_by_the_platform(word):
    from beeverforge.product.voice import proposal_expired

    role = _Heard(GOOD)
    _say(role, GESTURE)
    with _past_every_deadline():
        _say(role, "quantos cartões temos?")      # says once that it lapsed

        out = _say(role, word)

        assert proposal_expired(language="pt-BR") in out, out
        assert word not in getattr(role, "heard", [])


# ── an expired proposal is told once: by the round, or by the next message, not by both ─────────

def test_what_the_round_told_of_an_expired_proposal_is_not_told_again(said, monkeypatch):
    role = _Role(GOOD)
    _say(role, GESTURE)
    with _past_every_deadline():
        assert _a_round(monkeypatch, 150) == 1 and len(said) == 1

        out = _say(role, "quantos cartões temos?")

        assert "expirou" not in out and "nada foi registrado" not in out, out


def test_the_next_message_still_tells_an_expired_proposal_nobody_told(said, monkeypatch):
    role = _Role(GOOD)
    _say(role, GESTURE)
    with _past_every_deadline():
        out = _say(role, "quantos cartões temos?")

        assert "expirou" in out, out
        assert said == []


def test_what_the_round_told_of_a_question_that_ended_is_not_told_again(said, monkeypatch):
    from beeverforge.product.voice import card_question_ended

    role = _Role(GOOD, GOOD, blocks=2)
    _say(role, GESTURE)
    with _past_every_deadline():
        assert _a_round(monkeypatch, 150) == 1 and len(said) == 1

        out = _say(role, "quantos cartões temos?")

        assert card_question_ended(title=GOOD["title"], language="pt-BR") not in out, out


# ── a card already being built is named even when the board was unread at the question ──────────

def test_a_card_being_built_is_named_when_the_board_was_unread_at_the_question(
        session, monkeypatch):
    from beeverforge.product.module import ProductModule
    from tests.test_what_was_read_before_the_yes_decides_the_write import _starts

    number, ref = _with_its_card(session)
    _starts(session, monkeypatch, ref)
    theirs = _draft(SECOND, supersedes=[number])
    whole = ProductModule._read_board
    with monkeypatch.context() as down:
        down.setattr(ProductModule, "_read_board", lambda self, **k: ([], "down"))
        _says(session, "one per client", theirs)
    _writes(monkeypatch, _front(SECOND, "Write a pack per client"))
    assert whole is ProductModule._read_board

    done = _says(session, "yes", theirs)

    assert f"#{ref}" in done and "built" in done, done
    assert _one(session, number).is_live
    assert _card(session, ref).earlier_text is None, "the card being built is not touched"


def test_a_card_written_again_is_not_said_to_be_opened(session, monkeypatch):
    number, ref = _with_its_card(session)
    _writes(monkeypatch, _front(SECOND, "Write a pack per client", already_on_board=ref))
    theirs = _draft(SECOND, supersedes=[number])
    _says(session, "one per client", theirs)

    done = _says(session, "yes", theirs)

    assert f"Card #{ref} was written again" in done, done
    assert f"I opened card #{ref}" not in done and "I opened" not in done, done


# ── what ended before the round began on a project is not told at all ───────────────────────────

def test_the_first_round_does_not_tell_what_ended_before_it_began(said, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from beeverforge.product import showings

    role = _Role(GOOD)
    _say(role, GESTURE)
    showings.began(_project(), at=datetime.now(UTC) + timedelta(hours=10))

    assert _a_round(monkeypatch, 150) == 0 and said == []


def test_the_round_tells_what_ends_after_it_began(said, monkeypatch):
    role = _Role(GOOD)
    _say(role, GESTURE)

    assert _a_round(monkeypatch, 60) == 1
    assert _a_round(monkeypatch, 150) == 0, "…and once is enough"


# ── second reading ──────────────────────────────────────────────────────────────────────────────

def _revised(session, monkeypatch, number, ref):
    _writes(monkeypatch, _front(SECOND, already_on_board=ref))
    theirs = _draft(SECOND, supersedes=[number])
    _says(session, "one per client", theirs)
    return _says(session, "yes", theirs), theirs


def test_a_second_yes_staged_is_always_asked_in_the_text_just_sent(session, monkeypatch):
    """The class: when every card was written again and the agreement waits for a yes, the reply
    still asks for it: nothing waits for a yes that was not asked."""
    number, ref = _with_its_card(session)
    done, theirs = _revised(session, monkeypatch, number, ref)

    waiting = _waiting(session)
    assert waiting and waiting["kind"] == "accept"
    assert "Do you confirm" in done and "I opened" not in done, done


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_every_sentence_the_platform_teaches_works_when_said_back(language):
    """What a line tells a person to say is read by the engine as what it means."""
    import re

    from beeverforge.product.staging import brings_back, goes_on
    from beeverforge.product.voice import card_question_ended, proposal_lapsed_line

    lines = [card_question_ended(title="Title", language=language)] + [
        proposal_lapsed_line(title="Title", why=why, language=language)
        for why in ("expired", "set_aside")]
    taught = [w for line in lines for w in re.findall(r"\*([^*]+)\*", line) if w != "Title"]
    assert taught
    for words in taught:
        assert goes_on(words) or brings_back(words), words


@pytest.mark.parametrize("word", ["retomar o cartão", "go on with the card", "continuar com o cartão"])
def test_the_words_the_line_teaches_work_after_other_talk(
        word, _the_wait_ended_when_the_question_was_held):
    role = _Role(GOOD, GOOD, GOOD, blocks=2)
    _say(role, GESTURE)
    with _past_every_deadline():
        _restarted()
        _say(role, "quantos cartões temos?")
        _say(role, "explica o fecho do mês, por favor")

        assert ASK in _say(role, word)


def test_a_shared_conversation_is_not_written_to_by_the_round(said, monkeypatch):
    from beeverforge.product import sessions as convs

    role = _Role(GOOD)
    _here(role, GESTURE)
    convs.share(_project(), conversation=PRIVATE, name="Fecho", by=ADMIN)

    assert [s for s in said if s["conversation"] == PRIVATE] == []
    assert _a_round(monkeypatch, 150) == 0 and said == []


@pytest.mark.parametrize("was, now, holds", [
    ("finance closes the month", "finance closes the mounth", True),
    (f"- [ ] {FIRST}", f"* [ ] {FIRST}", False),
    (f"- [ ] {FIRST}", f"- [x] {FIRST}", False),
    (f"- [ ] {FIRST}", "- [ ] one pack != everybody", True),
])
def test_what_is_not_certain_to_be_the_same_promise_is_a_new_text(session, was, now, holds):
    from beeverforge.product import new_text

    number, ref = _with_its_card(session)
    assert _module(session).accept(number, actor=PERSON).ok
    _by_hand(session, number, was, now)

    assert bool(new_text.hold_the_behind(_module(session))[0]) is holds


def test_an_operator_is_never_dropped_from_a_text():
    from beeverforge.product.authoring import _the_same_words as same

    assert same("status != open") != same("status = open")
    assert same("a < b") != same("a > b")
    assert same("- [ ] one\n* [x] two.") == same("1. one\n- two")
    assert same("a ação é “nova”") == same("A acao e nova")


def _outsiders_draft(session):
    theirs = _the_draft_that_replaces_the_agreed()
    _says(session, "another seed", theirs, user=OUTSIDER, thread=ROOM_OF_BRUNO)
    _says(session, "yes", theirs, user=OUTSIDER, thread=ROOM_OF_BRUNO)


def test_the_text_kept_says_what_it_was_to_replace(session):
    _outsiders_draft(session)

    assert "REQ-0001" in _one(session, 2).body


def test_an_admins_yes_to_the_text_replaces_what_it_was_to_replace_and_says_so_before(session):
    _outsiders_draft(session)

    asked = _says(session, "agree to requirement 2", _draft("x"), user=PERSON,
                  thread="room-ana", act="[[ACORDO: REQ-2]]")
    assert "no longer in force" in asked and "requirement 1" in asked, asked
    done = _says(session, "yes", _draft("x"), user=PERSON, thread="room-ana", act="")

    assert _one(session, 2).is_promise, done
    assert not _one(session, 1).is_live and _one(session, 1).superseded_by == 2
