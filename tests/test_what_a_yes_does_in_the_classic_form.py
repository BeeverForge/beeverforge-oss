"""What a person's words do in the classic form of the role (review of the classic reading)."""
# ruff: noqa: F811,F401
from __future__ import annotations

import pytest

from beeverforge.product import cards, staging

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


def _the_draft_that_replaces_the_agreed():
    from tests.test_what_was_read_before_the_yes_decides_the_write import _draft as draft

    return draft("it grows by client", "Seed, by client", supersedes=[1])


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


# ── second reading ──────────────────────────────────────────────────────────────────────────────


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
