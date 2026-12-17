"""A part recorded as missing leaves the list only with a card, and the breakdown says which.

SEEN ON A DEPLOYMENT: a requirement had one part recorded as not filed for twelve days. Its
breakdown was run again, and the part left the list of what is stopped — with no card made and
nothing recorded about why. The loop closed with a generic outcome, whatever the breakdown filed,
and a person had to read the requirement, three cards, the code and two tests to learn that cards
that existed already covered the part.

What these pin, through the real `file_issues` and the ledger: for every part recorded as missing
the next breakdown records ONE outcome — `filed` (the card), `covered` (the existing card, and its
criterion that covers the part, quoted), `not_filed` (why) — and a part leaves the list with the
first two only; a part the breakdown did not answer for stays, saying so; the requirements read and
the product role's facts carry the outcomes, and so does the act's message.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import lacking, unfiled
from beeverforge.product.authoring import WriteResult
from beeverforge.product.triage import Ticket as BoardCard
from tests.test_a_breakdown_ends_with_every_card_on_the_board import (  # noqa: F401
    _a_door_of_this_tests,
    _break_down,
    _front,
    _Live,
)
from tests.test_a_person_names_the_parts_an_agreed_requirement_lacks import row  # noqa: F401

BOOKS = SimpleNamespace(name="books", language="en")
COVERED, FILED, FAILS, SILENT = ("Tell the new assignee what changes", "Keep the audit trail",
                                 "Export the trail", "Show the totals")
CRITERION = "The new assignee is told of every change from the moment the assignment takes effect"
DID_NOT_ANSWER = "the last breakdown did not answer for this part"


def _body() -> str:
    return (f"## Objective\n\no\n\n## Acceptance criteria\n\n- [ ] Unrelated words only\n"
            f"- [ ] {CRITERION}\n\n## Source\n\nExecutes **REQ-0066** in "
            f"[a/docs](https://github.com/a/docs) — `requirements/0066.md`.\n")


def _recorded(*parts: str) -> None:
    """What the requirement's first breakdown left out."""
    unfiled.record(BOOKS, 66, [WriteResult(ok=False, detail=f"“{p}” was not filed", front=p,
                                           because="the review refused it") for p in parts],
                   now="2026-12-01T10:00:00+00:00")


def _board() -> _Live:
    return _Live(BoardCard(number="7", title="Assignment notices", body=_body(), column="Backlog"))


def _second_breakdown(tmp_path, monkeypatch, *fronts, live=None):
    return _break_down(tmp_path, monkeypatch, live or _board(), list(fronts))


def _outcomes() -> dict[str, dict]:
    return {o["front"]: o for o in unfiled.outcomes(BOOKS)[66]}


def _three_and_a_silent_one(tmp_path, monkeypatch):
    _recorded(COVERED, FILED, FAILS, SILENT)
    return _second_breakdown(
        tmp_path, monkeypatch,
        _front("Assignment notices", already_on_board="7", completes=COVERED),
        _front("The audit trail", completes=FILED),
        _front(FAILS, completes=FAILS, acceptance_criteria=[]))


def test_a_part_covered_by_an_existing_card_names_the_card_and_quotes_its_criterion(
        tmp_path, monkeypatch):
    _three_and_a_silent_one(tmp_path, monkeypatch)

    found = _outcomes()[COVERED]
    assert (found["outcome"], found["ref"]) == ("covered", "#7")
    assert found["criterion"] == CRITERION


def test_a_part_filed_says_the_card(tmp_path, monkeypatch):
    live = _board()
    _recorded(COVERED, FILED, FAILS, SILENT)
    results, _, _ = _break_down(tmp_path, monkeypatch, live, [
        _front("The audit trail", completes=FILED)])

    found = _outcomes()[FILED]
    assert found["outcome"] == "filed" and found["ref"] == next(r.ref for r in results if r.ok)


def test_a_part_that_fails_stays_listed_with_its_reason(tmp_path, monkeypatch):
    _three_and_a_silent_one(tmp_path, monkeypatch)

    assert _outcomes()[FAILS]["outcome"] == "not_filed" and _outcomes()[FAILS]["why"]
    stays = {e["front"]: e["why"] for e in unfiled.left_out(BOOKS)[66]}
    assert FAILS in stays and stays[FAILS]
    assert COVERED not in stays and FILED not in stays


def test_a_part_the_breakdown_did_not_mention_stays_listed_and_says_so(tmp_path, monkeypatch):
    _three_and_a_silent_one(tmp_path, monkeypatch)

    stays = {e["front"]: e["why"] for e in unfiled.left_out(BOOKS)[66]}
    assert stays[SILENT] == DID_NOT_ANSWER
    assert _outcomes()[SILENT]["outcome"] == "not_answered"
    assert sorted(stays) == sorted([FAILS, SILENT])


def test_the_loop_closes_only_when_every_part_has_a_card(tmp_path, monkeypatch):
    from beeverforge.memory import store as loops
    from beeverforge.memory.ledger import UNFILED, fold

    _three_and_a_silent_one(tmp_path, monkeypatch)
    assert unfiled.open_fronts(BOOKS)[66], "the parts without a card left the list"

    _second_breakdown(tmp_path, monkeypatch, _front(FAILS, completes=FAILS),
                      _front(SILENT, completes=SILENT))
    assert unfiled.open_fronts(BOOKS) == {}
    closed = [x for x in fold(loops.read("books")) if x.kind == UNFILED]
    assert closed and all(x.state == "closed" for x in closed)
    assert {o["outcome"] for o in _outcomes().values()} <= {"filed", "covered"}
    assert len(_outcomes()) == 4, "what became of the first round's parts was lost"


def test_the_requirements_read_carries_the_outcomes(tmp_path, monkeypatch):
    from beeverforge.product.filed import filed_for

    _three_and_a_silent_one(tmp_path, monkeypatch)
    read = filed_for([], {}, unfiled.left_out(BOOKS), unfiled.outcomes(BOOKS))[66]

    assert {o["front"]: o["outcome"] for o in read["outcomes"]} == {
        COVERED: "covered", FILED: "filed", FAILS: "not_filed", SILENT: "not_answered"}
    assert read["not_filed"] == 2


def test_the_act_says_the_outcome_of_each_part(tmp_path, monkeypatch):
    _three_and_a_silent_one(tmp_path, monkeypatch)

    said = unfiled.outcomes_said(BOOKS, 66, language="en")
    assert f"“{COVERED}”: already covered by #7, whose criterion says: “{CRITERION}”" in said
    assert f"“{FILED}”: filed as #" in said
    assert f"“{FAILS}”: not filed, because" in said
    assert f"“{SILENT}”: {DID_NOT_ANSWER}; it stays listed." in said


def test_the_role_is_given_the_outcomes_with_the_card_and_the_criterion(tmp_path, monkeypatch):
    from beeverforge.product.role import _outcomes_said

    _three_and_a_silent_one(tmp_path, monkeypatch)
    said = "; ".join(_outcomes_said(list(unfiled.outcomes(BOOKS)[66])))

    assert f"the part “{COVERED}” is covered by #7, whose criterion says “{CRITERION}”" in said
    assert f"the part “{SILENT}”: {DID_NOT_ANSWER}" in said


@pytest.mark.parametrize("title, criteria, best", [
    ("Tell the assignee", ["Show a list", "Tell the assignee at once"], "Tell the assignee at once"),
    ("Anything", ["Show a list"], "")])
def test_the_criterion_is_the_one_that_shares_the_parts_words_never_a_guess(title, criteria, best):
    body = "## Acceptance criteria\n\n" + "\n".join(f"- [ ] {c}" for c in criteria) + "\n"
    assert lacking.criterion_of(body, title) == best


def test_a_part_a_card_carries_by_its_title_is_covered_by_that_card(tmp_path, monkeypatch):
    """Not asked for (a card carries it), so nothing else would answer for it: it stays listed for
    ever, or it leaves with no word. It is answered here, with the card and the criterion."""
    live = _Live(BoardCard(number="9", title=FAILS, body=_body(), column="Backlog"))
    _recorded(FAILS)
    _break_down(tmp_path, monkeypatch, live, [_front("Something else")])

    assert _outcomes()[FAILS]["outcome"] == "covered" and _outcomes()[FAILS]["ref"] == "#9"
    assert unfiled.open_fronts(BOOKS) == {}


def test_the_breakdown_the_role_is_asked_about_carries_the_outcomes(tmp_path, monkeypatch):
    from beeverforge.product.corpus import Corpus, Requirement
    from beeverforge.product.module import _breakdowns_of
    from beeverforge.product.role import ProductRole

    _three_and_a_silent_one(tmp_path, monkeypatch)
    monkeypatch.setattr("beeverforge.product.breaking.running_numbers_now", lambda project: set())
    breakdowns = _breakdowns_of(BOOKS)
    assert {o["front"]: o["outcome"] for o in breakdowns.outcomes[66]}[COVERED] == "covered"

    req = Requirement(number=66, slug="x", path="0066-x.md", title="req", status="accepted")
    role = ProductRole(SimpleNamespace(name="h"), corpus=Corpus(requirements=[req]), cards=[],
                       breakdowns=breakdowns)
    said = role._breakdown_column()[66]
    assert f"the part “{COVERED}” is covered by #7" in said and CRITERION in said
    assert f"the part “{SILENT}”: {DID_NOT_ANSWER}" in said


def test_the_acts_message_says_the_outcome_of_each_part(row):
    """`product_break_down`'s own sentence ends with what became of every part recorded as
    missing, kept by the breakdown — filed, covered, or still listed — never silence."""
    from tests.test_closing_correcting_and_aligning_are_acts_the_role_proposes import _Project

    unfiled.record(_Project(), 66, [WriteResult(ok=False, detail="no", front=COVERED, because="x"),
                                    WriteResult(ok=False, detail="no", front=SILENT, because="y")])
    unfiled.record(_Project(), 66, [WriteResult(ok=True, ref="#12", existed=True, front=COVERED,
                                                part=COVERED, criterion=CRITERION)])
    out = row.run()

    assert out.ok
    assert "#12" in out.message and CRITERION in out.message and COVERED in out.message
    assert SILENT in out.message


def test_the_requirements_read_of_the_catalogue_is_given_the_outcomes(tmp_path, monkeypatch):
    import asyncio

    from beeverforge.actions import catalog
    from beeverforge.product import board

    _three_and_a_silent_one(tmp_path, monkeypatch)
    monkeypatch.setattr(board, "read_board", lambda project, **_k: ([], ""))
    monkeypatch.setattr(board, "stages_for", lambda project, read: {})
    filed, _nothing = asyncio.run(catalog._filed_by_requirement(BOOKS))

    assert {o["front"]: o["outcome"] for o in filed[66]["outcomes"]}[COVERED] == "covered"


def _closed_board(reason: str) -> _Live:
    return _Live(BoardCard(number="7", title="Assignment notices", body=_body(), column="Done",
                           state="closed", state_reason=reason))


def test_a_card_closed_as_not_done_never_covers_a_part(tmp_path, monkeypatch):
    """A card closed as given up carries nothing: the writer's claim that a part is "already on"
    it is not honoured, and the part is filed."""
    _recorded(COVERED)
    results, _, _ = _second_breakdown(
        tmp_path, monkeypatch,
        _front("Assignment notices", already_on_board="7", completes=COVERED),
        live=_closed_board("not_planned"))

    found = _outcomes()[COVERED]
    assert found["outcome"] == "filed" and found["ref"] != "#7"
    assert any(r.ok and r.ref != "#7" for r in results)


def test_a_card_closed_as_done_still_covers_a_part(tmp_path, monkeypatch):
    _recorded(COVERED)
    _second_breakdown(
        tmp_path, monkeypatch,
        _front("Assignment notices", already_on_board="7", completes=COVERED),
        live=_closed_board("completed"))

    found = _outcomes()[COVERED]
    assert (found["outcome"], found["ref"]) == ("covered", "#7")
    assert found["criterion"] == CRITERION
