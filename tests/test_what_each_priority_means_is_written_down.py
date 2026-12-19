"""What each priority label means is written down, where a contributor and an agent find it (#914).

Since 2026-12-03 the repository has no milestones: `main` is released every night, so no issue
waits for a version, and every open issue carries one priority label, `p0` to `p5`. The order of
work is read from that label. A label nobody defined is a guess: two people, or two agents, would
label the same issue differently, and `p0` in particular has one meaning the label's name does
not say: it is every issue that blocks the BEP.

`docs/PRIORITIES.md` is that definition. These guards hold what a reader must find there, and the
two places that send a reader to it, because a page nobody links is not read.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "PRIORITIES.md"
LABELS = ("p0", "p1", "p2", "p3", "p4", "p5")


def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def _said() -> str:
    """The page as one line: a sentence is found wherever the page wraps it."""
    return " ".join(_page().split())


def _rows() -> dict[str, list[str]]:
    """The table of the six priorities: each label, and the cells that follow it."""
    rows: dict[str, list[str]] = {}
    for line in _page().splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.startswith("|") and re.fullmatch(r"`p[0-5]`", cells[0]):
            rows[cells[0].strip("`")] = cells[1:]
    return rows


def test_the_page_has_one_row_for_each_priority_in_order_and_each_says_what_it_covers():
    rows = _rows()
    assert tuple(rows) == LABELS, tuple(rows)
    for label, cells in rows.items():
        assert len(cells) == 2, (label, cells)                    # its name, and when it applies
        assert cells[0] and len(cells[1]) > 30, (label, cells)


def test_p0_is_every_issue_that_blocks_the_bep_and_it_is_always_first():
    page = _said()
    assert "**`p0` is every issue that blocks the BEP, and it is always first.**" in page
    assert _rows()["p0"][0] == "blocks the BEP"
    # where a reader with access looks, and that a closed issue there blocks nothing
    assert "Open-Factory-Digital/openfactory-enterprise" in page
    assert "An issue there that is closed blocks nothing." in page


def test_the_page_gives_the_two_searches_that_check_a_dependency_and_what_they_do_not_prove():
    """Review of #915: only the repository's name was held. The BEP writes a core issue two ways,
    `beeverforge-oss#<n>` and `CORE#<n>`, and a search that finds a mention has proven nothing."""
    page = _page()
    assert page.count("gh search issues --repo Open-Factory-Digital/openfactory-enterprise "
                      "--state open") == 2
    assert '"beeverforge-oss#<n>"' in page and '"CORE#<n>"' in page
    assert "a mention is not a dependency" in _said()


def test_the_label_goes_when_the_reason_goes():
    """Review of #915. A `p0` nobody removes keeps an issue first after the BEP stopped waiting."""
    assert "**The label goes when the reason goes.**" in _said()


def test_who_cannot_read_the_bep_s_repository_never_sets_or_removes_p0():
    """The BEP's repository is private. An agent or a contributor that cannot read it would guess,
    and a guessed `p0` puts an issue before every other one."""
    assert "**Who cannot read that repository never adds or removes `p0`.**" in _said()


def test_six_questions_choose_a_priority_and_the_first_yes_decides():
    page = _page()
    assert "the first yes decides" in page
    asked = re.findall(r"(?m)^(\d)\. \*\*.+?\*\* → `(p[0-5])`", page)
    assert asked == [(str(at), label) for at, label in enumerate(LABELS, start=1)], asked


def test_the_page_says_what_does_not_change_a_priority():
    page = _said().lower()
    for said in ("its age", "its kind", "its size"):
        assert said in page, said


def test_the_labels_of_a_plan_and_of_a_hotfix_do_not_set_a_priority():
    """Review of #915."""
    said = _said()
    assert "**The labels `critical-path` and `epic`.** They record a plan." in said
    assert "**The label `hotfix`.** It says how a fix ships" in said


def test_inside_one_priority_a_factory_follows_the_board():
    """Review of #915: the page said a factory takes cards "in the same order" as a person, the
    older issue first. It does not: `beeverforge/runtime/pickup_order.py` breaks every tie by
    board order."""
    said = _said()
    assert "board order breaks every tie" in said
    assert "in the same order" not in said
    assert "A person takes the older issue first" in said


def test_there_are_no_milestones_and_the_release_process_no_longer_speaks_of_one():
    assert "**There are no milestones.**" in _said()
    releasing = " ".join((ROOT / "docs" / "RELEASING.md").read_text(encoding="utf-8").split())
    assert "A milestone, where one is used" not in releasing
    assert "uses no milestones" in releasing and "[PRIORITIES.md](PRIORITIES.md)" in releasing


def test_a_factory_is_told_how_to_take_cards_in_this_order():
    assert "beeverforge project pickup-priority <project> p0 p1 p2 p3 p4 p5" in _page()


@pytest.mark.parametrize("document, link", [
    ("CONTRIBUTING.md", "docs/PRIORITIES.md"),
    ("docs/README.md", "PRIORITIES.md"),
])
def test_a_contributor_and_an_agent_are_sent_to_the_page(document: str, link: str):
    text = (ROOT / document).read_text(encoding="utf-8")
    assert f"]({link})" in text, f"{document} does not link {link}"


def test_contributing_says_the_rule_in_one_paragraph():
    text = " ".join((ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8").split())
    assert "## Issues and their priority" in text
    assert "`p0` is every issue that blocks the BEP" in text


def test_a_small_finding_goes_to_one_list_and_a_split_issue_closes_with_its_last_part():
    """#1338. On 2026-12-19, 31 of the 380 open issues were delivered and never closed, and 100
    were `p4` or `p5`: the page said how to label an issue, and not what is worth one, nor when
    one closes."""
    said = _said()
    assert "**A finding that would be `p4` or `p5` is a comment on #1336, not an issue.**" in said
    assert "**An issue split into parts closes with its last part.**" in said
    # the six questions are where a finding is labelled: they say it before the issue is opened
    assert "**When the answer is `p4` or `p5`, do not open the issue**" in said
    # the issues closed that day are not lost, and the list itself is not work
    assert "gh issue list --state closed --label parked" in _page()
    assert "Today that is two: #881" in said and "and #1336, the list of small findings" in said


def test_contributing_and_the_review_rule_say_where_a_small_finding_goes():
    """#1338. A contributor reads CONTRIBUTING.md, and the factory's roles read `review.md`."""
    contributing = " ".join((ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8").split())
    assert "is a comment on #1336, not an issue" in contributing
    assert "is closed when its last part merges" in contributing
    review = (ROOT / ".beeverforge" / "guidelines" / "review.md").read_text(encoding="utf-8")
    assert "is a comment on #1336" in " ".join(review.split())
