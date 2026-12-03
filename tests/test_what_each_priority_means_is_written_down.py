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
