"""A card's text has one writer, `ProductModule.correct_card`, whoever corrects it (#156, #1276).

A session wrote the body itself: a closed card was rewritten with nobody named, the old text was
kept nowhere, and a card the classic pens wrote could not be corrected at all. The writer takes the
parts of a card now (`parts`), with the same gates, the same note and the same one write.

WITH ITS OLD ARGUMENTS IT WRITES, BYTE FOR BYTE, WHAT IT WROTE BEFORE: the card, the note and the
answer of eight corrections, in both languages, taken from the code as it was before `parts` existed
(`tests/fixtures/a_card_corrected_with_the_old_arguments.json`). A change to what a classic project's
correction writes is made on purpose, there.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.product import confirm
from beeverforge.product.module import ProductModule, card_with_parts
from tests.a_product_session import ADMIN, OUTSIDER, Session, git_bed, session  # noqa: F401

BEFORE = json.loads((Path(__file__).parent / "fixtures"
                     / "a_card_corrected_with_the_old_arguments.json").read_text(encoding="utf-8"))

#: which pen wrote the card, the language, and the corrections made of it, the last one compared
CASES = {
    "request text": ("ticket", "en", [{"text": "Finance needs the VAT rate in the export."}]),
    "request title": ("ticket", "en", [{"title": "Export: the VAT rate"}]),
    "request both, pt": ("ticket", "pt-BR", [{"text": "A exportação leva a taxa.",
                                              "title": "Exportação: a taxa"}]),
    "request criteria": ("ticket", "en", [{"criteria": ["the export has the rate",
                                                        "a total row"]}]),
    "defect text": ("defect", "en", [{"text": "The total leaves the VAT out."}]),
    "refined, then its text": ("ticket", "en", [{"criteria": ["one", "two"]},
                                                {"text": "Another text."}]),
    "refined, then its criteria": ("ticket", "en", [{"criteria": ["one", "two"]},
                                                    {"criteria": ["two", "three"]}]),
    "the same again": ("ticket", "en", [{"title": "Export: add VAT"}]),
}


def _module(session: Session, language: str = "en") -> ProductModule:
    return ProductModule(session.project.model_copy(update={"language": language}), via="panel")


def _written(session: Session, pen: str = "ticket", language: str = "en") -> str:
    module = _module(session, language)
    made = (module.file_ticket(title="Export: add VAT", described="Finance needs VAT.",
                               reported_by=ADMIN) if pen == "ticket" else
            module.file_defect(restated="The total is wrong.", reported_by=ADMIN, violates=None,
                               title="Export: the total"))
    assert made.ok, made.detail
    return str(made.ref).lstrip("#")


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_old_arguments_write_what_they_wrote_before(session, name):
    pen, language, corrections = CASES[name]
    ref = _written(session, pen, language)
    for given in corrections:
        done = _module(session, language).correct_card(ref, actor=ADMIN, **given)
    tracker = _module(session)._tracker()
    card = tracker.get_ticket(ref)
    assert {"title": card.title, "body": card.raw,
            "notes": [c.body for c in tracker.comments(ref, limit=20)], "ok": done.ok,
            "existed": bool(done.existed), "detail": done.detail} == BEFORE[name]


def test_the_cases_are_the_ones_that_were_taken():
    assert set(CASES) == set(BEFORE)


# ── the parts ───────────────────────────────────────────────────────────────────────────────────

PARTS = {"objective": "Finance needs the VAT rate.", "out_of_scope": ["the import"],
         "criteria": [{"must": "the export has the rate", "proof": "test"}]}


def test_the_parts_go_on_a_card_that_has_none_of_them_and_the_old_text_is_kept(session):
    ref = _written(session)
    done = _module(session).correct_card(ref, actor=ADMIN, parts=PARTS)
    assert done.ok, done.detail
    tracker = _module(session)._tracker()
    body = tracker.get_ticket(ref).raw
    assert "## What was asked\n\nFinance needs the VAT rate.\n" in body, "its own section, renewed"
    assert "## Objective" not in body and "- the import" in body
    read = parse_ticket_body(id="", title="", body=body, repo="")
    assert [(c.text, c.verified_by) for c in read.acceptance_criteria] == [
        ("the export has the rate", "test")]
    [note] = [c.body for c in tracker.comments(ref, limit=20)]
    assert ADMIN in note and "> Finance needs VAT." in note


def test_only_the_parts_given_change(session):
    ref = _written(session)
    _module(session).correct_card(ref, actor=ADMIN, parts=PARTS)
    before = _module(session)._tracker().get_ticket(ref).raw
    done = _module(session).correct_card(ref, actor=ADMIN, parts={"out_of_scope": ["the report"]})
    after = _module(session)._tracker().get_ticket(ref).raw
    assert done.ok and after == before.replace("- the import", "- the report")
    note = [c.body for c in _module(session)._tracker().comments(ref, limit=20)][-1]
    assert "Out of scope said before" in note and "> - the import" in note


@pytest.mark.parametrize("part, value, stays", [
    ("objective", "Finance needs the VAT rate.", ("the import", "the export has the rate")),
    ("out_of_scope", ["the totals"], ("Finance needs VAT.", "the export has the rate")),
])
def test_one_part_of_a_classic_card_changes_and_takes_no_other_away(session, part, value, stays):
    """SEEN IN A TEST: the objective went in as a whole new text, and a new text takes away what was
    refined from the old one, so a better sentence cost the card its criteria."""
    ref = _written(session)
    _module(session).correct_card(ref, actor=ADMIN, parts={
        k: v for k, v in PARTS.items() if k != "objective"})
    done = _module(session).correct_card(ref, actor=ADMIN, parts={part: value})
    assert done.ok and not done.existed, done.detail
    body = _module(session)._tracker().get_ticket(ref).raw
    assert all(one in body for one in stays), body
    assert ("".join(value) in body) and "## Objective" not in body


#: a card with everything a correction of its text could take away
AGREED_BAR = [{"must": "the export has the rate", "proof": "manual_verify"},
              {"must": "a total row closes it", "proof": "test"}]


def _agreed(session: Session, language: str = "en") -> tuple[str, str]:
    ref = _written(session, language=language)
    assert _module(session).correct_card(ref, actor=ADMIN, parts={
        "criteria": AGREED_BAR, "out_of_scope": ["the import"]}).ok
    return ref, _module(session)._tracker().get_ticket(ref).raw


@pytest.mark.parametrize("language, said", [
    ("en", "The acceptance criteria stay as they were."),
    ("pt-BR", "Os critérios de aceite ficaram como estavam.")])
def test_a_new_text_alone_changes_the_text_and_says_that_the_criteria_stay(session, language, said):
    """A card lost nine criteria its owner had agreed, with the proof of each, to a correction of
    its description that asked to keep them."""
    ref, before = _agreed(session, language)
    done = _module(session, language).correct_card(ref, actor=ADMIN, text="Finance needs the rate.")
    tracker = _module(session)._tracker()
    assert done.ok and tracker.get_ticket(ref).raw == before.replace(
        "Finance needs VAT.", "Finance needs the rate."), "only what was asked changed"
    note = [c.body for c in tracker.comments(ref, limit=20)][-1]
    assert said in done.also and said in note and "> Finance needs VAT." in note


@pytest.mark.parametrize("given", [{"title": "Export: the rate"}, {"text": "Finance needs VAT."}])
def test_nothing_is_said_of_the_criteria_when_the_text_did_not_change(session, given):
    ref, _ = _agreed(session)
    done = _module(session).correct_card(ref, actor=ADMIN, **given)
    assert done.ok and "criteria" not in done.also


def test_a_text_with_criteria_of_its_own_replaces_them_and_keeps_the_proof_of_the_same_one(session):
    ref, _ = _agreed(session)
    done = _module(session).correct_card(ref, actor=ADMIN, text=(
        "Finance needs the rate.\n\n## Acceptance criteria\n\n- the file opens in a sheet\n"
        "- the export has the rate\n"))
    read = parse_ticket_body(id="", title="", repo="",
                             body=_module(session)._tracker().get_ticket(ref).raw)
    assert done.ok and "stay" not in done.also
    assert [c.text for c in read.acceptance_criteria] == ["the file opens in a sheet",
                                                          "the export has the rate"]
    assert read.acceptance_criteria[1].verified_by == "manual_verify"


@pytest.mark.parametrize("section, said", [
    ("Out of scope", "Out of scope said before:"),
    ("Open questions", "The open questions said before:")])
def test_a_section_the_new_text_brings_takes_the_place_of_the_cards_own(session, section, said):
    """The card says it once, and the note keeps what the card said before."""
    ref, body = _agreed(session)
    tracker = _module(session)._tracker()
    if section not in body:
        tracker.update_body(ref, f"{body.rstrip()}\n\n## {section}\n\n- the import\n")
    done = _module(session).correct_card(ref, actor=ADMIN, text=(
        f"Finance needs the rate.\n\n## {section}\n\n- the report\n"))
    body = tracker.get_ticket(ref).raw
    assert done.ok and body.count(f"## {section}") == 1
    assert "- the report" in body and "a total row" in body
    note = [c.body for c in tracker.comments(ref, limit=20)][-1]
    assert said in note and "> - the import" in note, note


@pytest.mark.parametrize("door", ["the act", "the confirmed correction"])
def test_each_door_keeps_the_criteria_and_says_so(session, door):
    """What the person reads, and the card they find, through the act of a front end and through
    the yes given in a conversation."""
    ref, before = _agreed(session)
    if door == "the act":
        done = asyncio.run(catalog._product_correct_card(
            project="acme", number=ref, by=Actor(id=ADMIN, via="panel"),
            text="Finance needs the rate.", yes=True))
        assert done.ok, done.message
        said = done.message
    else:
        said = str(confirm._confirm_correct(
            session.project, {"number": ref, "text": "Finance needs the rate."},
            module=_module(session), user=ADMIN, lang="en"))
    assert "The acceptance criteria stay as they were." in said, said
    card = _module(session)._tracker().get_ticket(ref).raw
    assert card == before.replace("Finance needs VAT.", "Finance needs the rate.")
    read = parse_ticket_body(id="", title="", body=card, repo="").acceptance_criteria
    assert [(c.text, c.verified_by) for c in read] == [(c["must"], c["proof"]) for c in AGREED_BAR]


def test_the_same_parts_again_write_nothing(session):
    ref = _written(session)
    _module(session).correct_card(ref, actor=ADMIN, parts=PARTS)
    notes = len(_module(session)._tracker().comments(ref, limit=20))
    done = _module(session).correct_card(ref, actor=ADMIN, parts=PARTS)
    assert done.ok and done.existed
    assert len(_module(session)._tracker().comments(ref, limit=20)) == notes


def test_a_closed_card_is_refused_and_not_rewritten(session):
    ref = _written(session)
    assert _module(session).close_card(ref, actor=ADMIN, reason="not wanted").ok
    before = _module(session)._tracker().get_ticket(ref).raw
    done = _module(session).correct_card(ref, actor=ADMIN, parts=PARTS)
    assert not done.ok and done.refusal == "already_closed", done
    assert _module(session)._tracker().get_ticket(ref).raw == before


def test_who_may_not_correct_a_card_corrects_no_part_of_it(session):
    ref = _written(session)
    done = _module(session).correct_card(ref, actor=OUTSIDER, parts=PARTS)
    assert not done.ok and "VAT rate" not in _module(session)._tracker().get_ticket(ref).raw


def test_a_card_of_a_requirement_takes_its_parts_and_still_refuses_a_text(session):
    """Its parts say how the promise is built; the promise is in the document, which is where a
    change to it goes (`correction_refused("requirement")`)."""
    from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD

    desk = session.desk()
    text, refused = session.call(desk, "write_cards", cards=[CARD], requirement_number=AGREED)
    assert not refused, text
    ref = desk.acts()[-1].on.lstrip("#")
    assert not _module(session).correct_card(ref, actor=ADMIN, text="Another promise.").ok
    done = _module(session).correct_card(ref, actor=ADMIN, parts=PARTS)
    body = _module(session)._tracker().get_ticket(ref).raw
    assert done.ok and "## Objective\n\nFinance needs the VAT rate.\n" in body, done.detail
    assert "Executes **REQ-0001**" in body, "what it executes is as it was"


def test_what_was_found_by_reading_stays_with_a_new_objective():
    body = ("## Objective\n\nOld words.\n\n### What exists today, and where\n\n`app.py` holds it.\n"
            "\n## Out of scope\n\n- nothing said\n")
    after = card_with_parts(None, body, {"objective": "New words."})
    assert after == body.replace("Old words.", "New words.")
