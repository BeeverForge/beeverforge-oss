"""A heading at another level is named by the refusal, not called absent (#98).

Only a `## ` line opens a section. An author who picks Heading 1 or Heading 3 for "Acceptance
criteria" was refused with "in fact no sections at all", while looking at that heading on the card.
The format stays strict, because the level carries meaning: a split child holds its parent's other
sections demoted to `### ` inside one of its own (`parse.FROM_THE_PARENT`). What changed is the
sentence: it names the heading it skipped and the line to write instead.

Through the doors the gate reads: Jira's and GitHub's `get_ticket`, and `spec_verdict`.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.parse import (
    criteria,
    headings_at_another_level,
    parse_ticket_body,
)
from beeverforge.orchestrator.machine import spec_verdict
from tests.test_the_tracker_has_a_read_side import _Gh, _Jira


def _refusal(body: str) -> str:
    return spec_verdict(parse_ticket_body(id="#1", title="t", body=body, repo="o/app"))


def _jira_card(level: int, heading: str):
    def text(words: str) -> dict:
        return {"type": "paragraph", "content": [{"type": "text", "text": words}]}

    description = {"type": "doc", "version": 1, "content": [
        {"type": "heading", "attrs": {"level": level},
         "content": [{"type": "text", "text": heading}]},
        {"type": "bulletList", "content": [
            {"type": "listItem", "content": [text("the file is created")]}]}]}
    issue = {"id": "1", "key": "DAR-7", "fields": {
        "summary": "t", "labels": [], "assignee": None, "description": description,
        "status": {"name": "To Do", "statusCategory": {"key": "new"}}}}
    return _Jira({("GET", "issue/DAR-7"): issue}).get_ticket("DAR-7")


@pytest.mark.parametrize("level", [1, 3, 4, 5, 6])
def test_a_jira_author_who_picked_another_heading_level_is_told_which_heading_was_skipped(level):
    said = spec_verdict(_jira_card(level, "Acceptance criteria"))

    assert f"`{'#' * level} Acceptance criteria`" in said, said
    assert "`## Acceptance criteria`" in said and "Heading 2" in said, said
    assert "no sections at all" not in said, said


def test_level_2_still_passes_and_is_the_only_level_that_opens_a_section():
    assert spec_verdict(_jira_card(2, "Acceptance criteria")) == ""
    assert criteria("### Acceptance criteria\n- a") == []


def test_github_says_the_same_and_keeps_the_authors_words():
    """The line to write is the author's own heading at level 2, not its English name."""
    issue = {"number": 7, "title": "t", "labels": [], "author": {"login": "ana"}, "state": "OPEN",
             "body": "### Critérios de aceite:\n- o arquivo é criado\n"}

    said = spec_verdict(_Gh({"issue": issue}).get_ticket("#7"))

    assert "`### Critérios de aceite:`" in said and "`## Critérios de aceite:`" in said, said


def test_it_is_named_when_the_card_has_other_sections_too():
    """The card has an objective at the right level, and was told to rename THAT to the criteria."""
    said = _refusal("## Objective\nExport it.\n\n### Acceptance criteria\n- a file is sent\n")

    assert "`### Acceptance criteria`" in said, said
    assert "Rename one" not in said, said


def test_a_card_whose_headings_are_all_at_another_level_is_told_so():
    """None of them reads as a criteria heading, and still "no sections" alone denies what is on
    the author's screen."""
    said = _refusal("# Export\n\nText.\n\n### Notes\n- one\n")

    assert "no sections at all" in said, said
    assert "`# Export`" in said and "`### Notes`" in said, said


def test_a_card_with_no_heading_names_none():
    said = _refusal("Just a sentence, and #412 is not a heading.\n")

    assert "no sections at all" in said, said
    assert "another level" not in said, said


def test_a_criteria_section_with_nothing_readable_keeps_its_own_sentence():
    """The right heading is there: what is missing is under it, whatever else the card holds."""
    said = _refusal("# Acceptance criteria\n\n## Acceptance criteria\nIt works.\n")

    assert "nothing under it reads as a criterion" in said, said


@pytest.mark.parametrize("body, found", [
    ("```sh\n# install it\nmake\n```\n# One\n", ["# One"]),
    ("~~~\n# in tildes\n```\n# still inside\n~~~\n### Two\n", ["### Two"]),
    ("````\n```\n# quoted\n```\n# still inside\n````\n# One\n", ["# One"]),
    ("- a step\n  ```\n# inside the step's\n  ```\n# One\n", ["# One"]),
    ("```make``` runs it\n# One\n", ["# One"]),
    ("## Three\n#no space\n####### seven\n", []),
], ids=["fence", "tildes", "four-backticks", "indented", "code-span", "not-another-level"])
def test_a_comment_in_a_code_block_is_not_a_heading(body, found):
    assert headings_at_another_level(body) == found


def test_a_comment_in_the_front_matter_is_not_a_heading():
    body = "---\n# the branch to start from\nbase_branch: main\n---\n# One\n"

    assert headings_at_another_level(body) == ["# One"]


@pytest.mark.parametrize("attrs", ["2", [2]])
def test_a_jira_heading_without_usable_attributes_keeps_its_text_and_the_next_section(attrs):
    from tests.test_a_jira_description_keeps_its_headings_and_bullets import _doc, _h, _ul

    description = _doc(
        _h(None, "Notes") | {"attrs": attrs},
        _h(2, "Acceptance criteria"),
        _ul("the file is created"),
    )
    issue = {"key": "DAR-7", "fields": {"summary": "Export", "description": description}}
    ticket = _Jira({("GET", "issue/DAR-7"): issue}).get_ticket("DAR-7")

    assert ticket.raw.splitlines() == ["Notes", "## Acceptance criteria", "- the file is created"]
    assert len(ticket.acceptance_criteria) == 1
