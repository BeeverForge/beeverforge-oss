"""#96: an Azure DevOps description's list items and list ends read as the parser reads them.

`_HtmlToMarkdown` (via `description_text`) follows the rules `JiraTracker._text` follows: the `- `
goes on the item's first text line whatever block opens the item, and a list ends on a blank line.
"""
from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.azure_devops import description_text
from beeverforge.adapters.tracker.parse import criteria

_MEASURED = ("<h2>Acceptance criteria</h2><ol><li><p>a</p></li><li>b<ul><li>c</li></ul></li></ol>"
             "<p>after</p>")


@pytest.mark.parametrize("html", [
    "<ul><li><p>a</p></li></ul>",
    "<ul><li><div>a</div></li></ul>",
    "<ul><li><span>a</span></li></ul>",
    "<ul>\n<li>\n<p>a</p>\n</li>\n</ul>",
])
def test_a_list_item_opened_by_a_block_reads_as_a_dash_and_its_text_on_one_line(html):
    assert description_text(html) == "- a"


def test_a_paragraph_after_a_list_is_not_read_into_its_last_criterion():
    body = description_text("<h2>Acceptance criteria</h2><ul><li>a</li><li>b</li></ul>"
                            "<p>Note that this was agreed</p>")

    assert body == "## Acceptance criteria\n- a\n- b\n\nNote that this was agreed"
    assert criteria(body) == ["a", "b"]


def test_the_measured_description_reads_as_the_person_wrote_it():
    body = description_text(_MEASURED)

    assert body == "## Acceptance criteria\n- a\n- b\n- c\n\nafter"
    assert criteria(body) == ["a", "b", "c"]


def test_a_nested_list_does_not_end_the_outer_one():
    assert description_text("<ul><li>a<ul><li>b</li></ul></li><li>c</li></ul>") == "- a\n- b\n- c"
