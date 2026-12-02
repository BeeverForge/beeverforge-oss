"""A Jira description keeps what its attrs-only inline nodes say (#97).

`JiraTracker._text` read only `text` nodes, so a mention, a link card, an emoji, a date or a status
gave nothing, and a list item made only of a link card read as a bare `-`: `criteria() == []` and
`unread_criteria_lines() == ['-']`. Every assertion is on the string `_text` returns or on what
`parse` reads from it.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.jira import JiraTracker
from beeverforge.adapters.tracker.parse import criteria, unread_criteria_lines


def doc(*blocks):
    return {"type": "doc", "version": 1, "content": list(blocks)}


def para(*inlines):
    return {"type": "paragraph", "content": list(inlines)}


def text(value):
    return {"type": "text", "text": value}


def node(kind, **attrs):
    return {"type": kind, "attrs": attrs}


def criteria_doc(*inlines):
    return doc({"type": "heading", "attrs": {"level": 2}, "content": [text("Acceptance criteria")]},
               {"type": "bulletList", "content": [
                   {"type": "listItem", "content": [para(*inlines)]}]})


def test_a_mention_reads_as_its_name():
    d = doc(para(text("notify "), node("mention", id="1", text="@Ana")))
    assert JiraTracker._text(d) == "notify @Ana"


def test_an_inline_card_reads_as_its_url():
    d = doc(para(text("see "), node("inlineCard", url="https://x.test/a")))
    assert JiraTracker._text(d) == "see https://x.test/a"


def test_an_emoji_reads_as_its_text_else_its_short_name():
    assert JiraTracker._text(doc(para(node("emoji", text="👍", shortName=":+1:")))) == "👍"
    assert JiraTracker._text(doc(para(node("emoji", shortName=":+1:")))) == ":+1:"


def test_a_date_reads_as_an_iso_date_in_utc():
    d = doc(para(node("date", timestamp="1700000000000")))
    assert JiraTracker._text(d) == "2023-11-14"


def test_a_status_reads_as_its_text():
    assert JiraTracker._text(doc(para(node("status", text="IN PROGRESS")))) == "IN PROGRESS"


def test_an_item_made_of_an_inline_card_is_a_criterion_of_its_url():
    body = JiraTracker._text(criteria_doc(node("inlineCard", url="https://x.test/a")))
    assert body == "## Acceptance criteria\n- https://x.test/a"
    assert criteria(body) == ["https://x.test/a"]
    assert unread_criteria_lines(body) == []


def test_an_item_that_renders_empty_is_neither_a_criterion_nor_an_unread_line():
    body = JiraTracker._text(criteria_doc({"type": "unknownInline"}))
    assert "-" not in body
    assert criteria(body) == []
    assert unread_criteria_lines(body) == []


@pytest.mark.parametrize("kind", ["mention", "inlineCard", "emoji", "date", "status"])
@pytest.mark.parametrize("attrs", [None, {}, {"text": 5, "url": 5, "shortName": 5,
                                              "timestamp": 5}, "x", {"timestamp": "soon"},
                                   {"timestamp": "9" * 40}])
def test_a_node_whose_attr_is_missing_or_the_wrong_type_gives_nothing(kind, attrs):
    n = {"type": kind}
    if attrs is not None:
        n["attrs"] = attrs
    assert JiraTracker._text(doc(para(text("a"), n, text("b")))) == "ab"


def test_a_date_is_read_in_utc_whatever_the_machines_zone(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "Pacific/Auckland")
    time.tzset()
    try:
        d = doc(para(node("date", timestamp="1700000000000")))  # 2023-11-14T22:13Z
        assert JiraTracker._text(d) == "2023-11-14"
    finally:
        monkeypatch.undo()
        time.tzset()
