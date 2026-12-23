"""What a session shows of a proposal and what is recorded on the yes hold the same criteria (#1276,
ADR-0061).

A document groups its criteria under headings, and a role that copies them hands the headings over
with them. The record takes them for none (`role.RequirementDraft`), and what the person was shown
counted every one: they agreed to a number of things the requirement did not have.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from tests.a_product_session import git_bed, session  # noqa: F401

CRITERIA = ["the pack has every ledger line", "a closed month cannot be closed again",
            "the pack opens in a spreadsheet", "each row names its supplier"]
GIVEN = ["### The pack", CRITERIA[0], "**Closing**", CRITERIA[1],
         f"### The file\n1. {CRITERIA[2]}\n2. {CRITERIA[3]}", "Later:"]
TERMS = {"title": "Monthly closing pack", "why": "Finance closes the month by hand today."}


def test_what_waits_for_their_yes_has_no_heading_among_its_criteria(session):
    from beeverforge.roles import waiting

    session.wrote("we need a closing pack")
    desk = session.desk()
    text, refused = session.call(desk, "propose_requirement", **TERMS, must_be_true=GIVEN)
    assert not refused, text
    [row] = waiting.waiting(session.project, desk.person, desk.conversation)
    assert row["draft"]["must_be_true"] == CRITERIA


def test_headings_alone_say_nothing_that_must_be_true(session):
    session.wrote("we need a closing pack")
    desk = session.desk()
    text, refused = session.call(desk, "propose_requirement", **TERMS,
                                 must_be_true=["### The pack", "Closing:", " "])
    assert refused and "at least one statement" in text and desk.proposals() == {}
