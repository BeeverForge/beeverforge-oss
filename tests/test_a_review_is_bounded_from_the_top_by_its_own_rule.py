"""A declared review's findings are kept from the top at a line boundary, in the repair pass and in
every harness, the "Not read" block and the footer dropped first (BOSS-168)."""

from __future__ import annotations

import pytest

from beeverforge.adapters.agent import base
from beeverforge.contracts import checks
from beeverforge.contracts.checks import FINDINGS_HEADING, MOST_FINDINGS_CHARS, kept_review

PR = "https://github.com/acme/x/pull/2"
NAME = "opus/semantic-review"


def _finding(i: int) -> str:
    return f"{i}. Not met: finding number {i:04d} " + "x" * 60


def _review(findings: int, *, not_read: int = 0, footer: bool = True) -> str:
    lines = ["<!-- marker -->", "## Review — changes requested", "", "Commit: `abc`", ""]
    lines += [_finding(i) for i in range(findings)]
    if not_read:
        lines += ["", "### Not read", *[f"- `src/file_{i}.py` was too large" for i in range(not_read)]]
    if footer:
        lines += ["", "---", "Reviewed by the bot. Rules version 3."]
    return "\n".join(lines) + "\n"


class _Forge:
    def __init__(self, text: str) -> None:
        self.text = text

    def check_findings_why(self, *, pr, name):
        return self.text, ""


def _read(text: str) -> str:
    out, cause = checks._findings_of(_Forge(text), PR, NAME)
    assert not cause
    return out


def test_a_20000_character_review_is_kept_from_its_first_finding_and_drops_the_not_read_block_first():
    text = _review(150, not_read=200)
    assert len(text) > 20_000 - 3_000
    body_only = _review(150, footer=False)
    assert len(body_only) < MOST_FINDINGS_CHARS, "the findings alone fit: only the extras go"
    got = _read(text)
    assert len(got) <= MOST_FINDINGS_CHARS + len(FINDINGS_HEADING) + len(NAME) + 20
    assert "Not read" not in got and "Rules version" not in got
    assert _finding(0) in got and _finding(149) in got
    assert "left out" in got and PR in got


def test_a_review_of_20000_characters_of_findings_is_cut_at_a_line_and_says_how_much_and_where():
    text = _review(230)
    assert len(text) > 20_000
    got = _read(text)
    assert got.startswith(FINDINGS_HEADING)
    assert "Commit: `abc`" in got and _finding(0) in got
    assert PR in got and "characters of the review were left out" in got
    assert len(got) <= MOST_FINDINGS_CHARS + len(FINDINGS_HEADING) + len(NAME) + 20
    shown = got.split("\n\n", 1)[1].rsplit("\n\n[", 1)[0]
    assert text.startswith(shown)
    assert shown.splitlines()[-1] in text.splitlines(), "the cut is at a line boundary"
    left = int(got.rsplit("[", 1)[1].split(" ", 1)[0].replace(",", ""))
    assert left == len(text) - len(shown)


def test_a_5000_character_review_is_handed_byte_for_byte():
    text = _review(50)
    assert 4_000 < len(text) < 5_500
    assert _read(text) == f"{FINDINGS_HEADING} '{NAME}':\n\n{text}"


@pytest.mark.parametrize("text", ["x" * 30_000, "no newline at all " * 2_000, "\n" * 30_000])
def test_a_review_with_no_findings_or_no_newline_is_still_bounded(text):
    got = kept_review(text, limit=MOST_FINDINGS_CHARS, pr=PR)
    assert len(got) <= MOST_FINDINGS_CHARS and "left out" in got


@pytest.mark.parametrize("harness", ["codex", "kimi", "opencode"])
def test_a_14000_character_review_reaches_each_harness_with_its_middle_finding_intact(harness):
    text = _review(143, footer=False)
    assert 13_000 < len(text) < 15_000
    handed = _read(text)  # what the repair pass hands a harness
    shown = base.failures_shown(handed)
    assert _finding(60) in shown and _finding(0) in shown


def test_a_harness_that_bounds_lower_cuts_a_review_only_from_its_end_and_says_so():
    text = _review(400, footer=False)
    shown = base.failures_shown(_read(text))
    assert len(shown) <= base.FAILURES_MAX_CHARS
    assert shown.startswith(FINDINGS_HEADING) and _finding(0) in shown
    assert "left out" in shown
    assert "this was cut here" not in shown, "the middle is never cut"
    assert _finding(399) not in shown
