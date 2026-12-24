"""A change holding a file whose name has a line separator in it (U+2028, a form feed) is taken,
mended and handed in like any other: the bench reads git's lists NUL-separated. Real git, from the
git bed, as the bench tests."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest

from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential import (
    BRANCH,
    _bench_dir,
    bench,  # noqa: F401
    commit,
    git,
)


@pytest.mark.parametrize("name", ["tests/test_a\u2028b.py", "docs/page\x0c1.md"])
def test_a_change_with_such_a_file_is_taken_and_a_conflict_in_it_is_found(bench, name):
    commit(bench.seed, BRANCH, {name: "ONE = 1\n"}, "a file with an odd name")
    commit(bench.seed, "main", {name: "ONE = 'main'\n"}, "the main line changes it too")

    text, refused = bench.call("take", number=bench.card)

    assert not refused, text
    assert f"- bench/{bench.card}/{name}" in text      # the conflict is named whole, not cut at the separator


def test_a_file_with_such_a_name_is_handed_in_after_it_is_mended(bench):
    name = "tests/test_a\u2028b.py"
    commit(bench.seed, BRANCH, {name: "def test_it():\n    assert 1 == 1\n"}, "odd name")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / name).write_text("def test_it():\n    assert 1 == 1\n    assert 2 == 2\n")

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="one more assertion")

    assert not refused, text
    assert git(bench.bare, "show", f"{BRANCH}:{name}").endswith("assert 2 == 2")
