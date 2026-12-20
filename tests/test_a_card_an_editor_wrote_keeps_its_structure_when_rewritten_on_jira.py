"""A card an editor wrote keeps its headings and lists when the factory rewrites it on Jira (#95).

`JiraTracker._text` reads a `heading` node as a `## ` line and a list item as a `- ` line, and
`_adf` wrote every line back as a `paragraph`. So the first rewrite of a card (a refine, a
correction, an edit on the panel) turned its headings and bullets into literal `## Objective` and
`- item` text. `_adf` now draws those lines as the nodes `_text` reads them from.

TWO PROPERTIES, and neither may cost the other: a document of headings and lists survives read,
write, read with the same nodes, and any body at all still reads back byte-identical.
"""

from __future__ import annotations

import itertools

import pytest

from beeverforge.adapters.tracker.jira import JiraTracker
from tests.test_a_jira_description_keeps_its_headings_and_bullets import (
    KAN_4_DESCRIPTION,
    _doc,
    _h,
    _li,
    _ol,
    _p,
    _ul,
)
from tests.test_the_tracker_has_a_read_side import _Jira

_read = JiraTracker._text
_write = JiraTracker._adf
_EMPTY = _p()

#: A card as Jira's editor stores one, with the empty paragraph it keeps after a list (KAN-4).
EDITORS = _doc(
    _h(2, "Objective"), _p("Export the report."), _EMPTY,
    _h(2, "Acceptance criteria"), _ul("a file is sent", "it opens"), _EMPTY,
    _h(3, "Notes"), _p("Agreed on Monday."))


def _shape(doc: dict) -> list:
    """Each block's type, a heading's level, and the number of items of a list."""
    return [(b["type"], (b.get("attrs") or {}).get("level"),
             len(b["content"]) if b["type"] == "bulletList" else None) for b in doc["content"]]


class _Site(_Jira):
    """One issue whose description is whatever was last written to it."""

    def __init__(self, description: dict) -> None:
        super().__init__({})
        self.description = description

    def _call(self, method: str, path: str, payload: dict | None = None) -> dict:
        assert path == "issue/DAR-7", path
        if method == "PUT":
            self.description = payload["fields"]["description"]
            return {}
        return {"key": "DAR-7", "fields": {
            "summary": "t", "description": self.description,
            "status": {"name": "To Do", "statusCategory": {"key": "new"}}}}


def test_a_card_read_changed_and_written_back_keeps_its_headings_and_lists():
    """Through the tracker's own doors: `get_ticket`, a change to one criterion, `update_body`."""
    site = _Site(EDITORS)
    body = site.get_ticket("DAR-7").raw

    site.update_body("DAR-7", body.replace("it opens", "it opens in a spreadsheet"))

    assert site.description["content"] == [
        _h(2, "Objective"), _p("Export the report."), _EMPTY,
        _h(2, "Acceptance criteria"), _ul("a file is sent", "it opens in a spreadsheet"), _EMPTY,
        _h(3, "Notes"), _p("Agreed on Monday.")]
    ticket = site.get_ticket("DAR-7")
    assert [c.text for c in ticket.acceptance_criteria] == [
        "a file is sent", "it opens in a spreadsheet"]


def test_read_write_read_gives_the_same_document():
    once = _write(_read(EDITORS))

    assert once == EDITORS
    assert _write(_read(once)) == once


def test_the_recorded_editor_document_keeps_its_heading_and_its_lists():
    """KAN-4, recorded from a live site. Its numbered and nested items are bullets of one level,
    which is how they are read; its table is its cells' text, as before."""
    written = _write(_read(KAN_4_DESCRIPTION))

    assert _shape(written)[:4] == [
        ("heading", 2, None), ("bulletList", None, 3), ("paragraph", None, None),
        ("bulletList", None, 3)]
    assert _read(written) == _read(KAN_4_DESCRIPTION)


@pytest.mark.parametrize("level", [1, 2, 3, 4, 5, 6])
def test_a_heading_line_is_a_heading_of_its_level(level):
    assert _write("#" * level + " Title")["content"] == [_h(level, "Title")]


def test_a_wrapped_item_holds_its_tail():
    """The line under a bullet is the bullet's (`parse._continues_the_item`), and stays in it."""
    body = "- given a file\n  when it is sent\nthen it opens\n- b\n\nAfter."

    assert _write(body)["content"] == [
        _ul(_li("given a file", "  when it is sent", "then it opens"), "b"), _EMPTY, _p("After.")]
    assert _read(_write(body)) == body


@pytest.mark.parametrize("body", [
    "#412 is not a heading",
    "##",
    "## ",
    "####### seven",
    "- ",
    "-no space",
    "* a\n* b",
    "1. a\n2. b",
], ids=lambda b: b.splitlines()[0])
def test_a_line_that_is_neither_is_sent_as_it_is(body):
    assert _write(body)["content"] == [_p(line) for line in body.splitlines()]


@pytest.mark.parametrize("body", [
    "```sh\n# install it\n- not a list\n```",
    "---\n# the branch\ndepends_on:\n- DAR-1\n---",
], ids=["code", "front-matter"])
def test_code_and_front_matter_are_not_formatting(body):
    """A shell comment must not become a title on the card, nor the front matter a list."""
    assert _write(body)["content"] == [_p(line) for line in body.splitlines()]


def test_a_list_with_a_heading_right_under_it_is_sent_as_it_is():
    """No document says it: a list reads back with a blank line after it, and this body has none."""
    body = "- a\n- b\n## Next"

    assert _write(body)["content"] == [_p("- a"), _p("- b"), _h(2, "Next")]


#: One line of each kind the two rules tell apart.
_LINES = ("", "text", "## H", "- a", "- [ ] b", "- ", "  tail", "  - nested", "   ", "```", "---",
          "1. n", "> q")


def test_every_body_reads_back_byte_identical():
    """Every body of four of those lines, 28,561 of them: what is written reads back as written."""
    for lines in itertools.product(_LINES, repeat=4):
        body = "\n".join(lines)
        assert _read(_write(body)) == body.strip(), repr(body)


def test_no_node_is_one_jira_refuses():
    """The ADF schema's own rules: a text node is never empty, a list has an item, and an item
    opens with a paragraph."""
    def check(node: dict) -> None:
        if node["type"] == "text":
            assert node["text"]
        if node["type"] in ("bulletList", "listItem"):
            assert node["content"]
        if node["type"] == "listItem":
            assert node["content"][0]["type"] == "paragraph" and node["content"][0]["content"]
        for child in node.get("content") or []:
            check(child)

    for lines in itertools.product(_LINES, repeat=3):
        check(_write("\n".join(lines)))


def test_numbered_items_written_by_an_editor_come_back_as_bullets():
    """The read draws every item as `- ` (#751), so the number is not there to write back."""
    assert _write(_read(_doc(_ol("a", "b"))))["content"] == [_ul("a", "b")]
