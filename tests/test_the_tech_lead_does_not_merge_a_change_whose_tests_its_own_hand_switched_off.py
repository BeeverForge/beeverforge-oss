"""A test switched off by a line of configuration (an ignore added to the test options), and an
expected-result file under a test folder, are the Tech Lead's edit of the tests as much as a test
file is: `hand_in` records them, writes them on the card, and `merge` refuses them. Real git, from
the git bed, as the bench tests."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest

from beeverforge.roles import limits
from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential import (
    _bench_dir,
    bench,  # noqa: F401
    commit,
)

PYPROJECT = "[tool.pytest.ini_options]\naddopts = '-q'\n"


def _merge(bench):
    bench.stopped_at_the_merge(bench.card)
    bench.call("read_change", number=bench.card)
    return bench.call("merge", number=bench.card, why="green", checked=["read the change"])


def test_a_test_switched_off_in_the_configuration_is_recorded_and_blocks_its_merge(bench):
    commit(bench.seed, "beeverforge/1", {"pyproject.toml": PYPROJECT}, "the options")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\naddopts = '-q --ignore=tests/test_total.py'\n")

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="made the run green")
    assert not refused, text

    row = limits.rows(bench.desk("after"), bench.card)[-1]
    assert row["loosens"] and "pyproject.toml" in row["loosens"][0]
    said = [c.body for c in bench.session.desk().module()._tracker().comments(bench.card, limit=30)]
    assert any("loosens the project's own checks" in b for b in said)
    text, refused = _merge(bench)
    assert refused and "loosens" in text and "pyproject.toml" in text
    assert not bench.acts("merge")


def test_an_expected_result_file_under_a_test_folder_counts_as_a_test(bench):
    commit(bench.seed, "beeverforge/1", {"tests/expected/report.json": '{"total": 4}\n'}, "a result")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "tests" / "expected" / "report.json").write_text('{"total": 3}\n')

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="aligned the result")
    assert not refused, text

    row = limits.rows(bench.desk("after"), bench.card)[-1]
    assert row["tests"] == ["tests/expected/report.json"]
    text, refused = _merge(bench)
    assert refused and "tests/expected/report.json" in text and not bench.acts("merge")


@pytest.mark.parametrize("path", ["src/app.py", "docs/tests-we-run.md", "pyproject.toml"])
def test_a_file_outside_a_test_folder_is_not_one(path):
    assert not limits.is_a_test(path)
