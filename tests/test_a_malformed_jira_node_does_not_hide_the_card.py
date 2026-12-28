"""A malformed ADF node must not keep a reader from seeing the rest of the card."""

import pytest

from tests.test_a_jira_description_keeps_its_headings_and_bullets import (
    _doc,
    _h,
    _li,
    _ol,
    _p,
    _t,
    _ul,
)
from tests.test_the_tracker_has_a_read_side import _Jira


@pytest.mark.parametrize("block, lines", [
    (_ul() | {"content": 42}, [""]),
    (_ol(_li() | {"content": 3}, "still here"), ["- still here", ""]),
    ({"type": "codeBlock", "content": True}, []),
    (_p("Keep ", {"type": [], "content": [_t("this")]}, " text"), ["Keep this text"]),
], ids=["list", "item", "code", "inline"])
def test_a_jira_card_keeps_readable_text_and_criteria_around_a_malformed_node(block, lines):
    description = _doc(_p("Before"), block, _h(2, "Acceptance criteria"), _ul("the file is created"))
    issue = {"key": "DAR-7", "fields": {"summary": "Export", "description": description}}
    ticket = _Jira({("GET", "issue/DAR-7"): issue}).get_ticket("DAR-7")

    assert ticket.raw.splitlines() == [
        "Before", *lines, "## Acceptance criteria", "- the file is created",
    ]
    assert len(ticket.acceptance_criteria) == 1
