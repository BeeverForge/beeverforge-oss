"""`hand_in` pushes only what a person need not read: a pipeline definition, the project's manifest
or a policy file is refused BEFORE anything is committed or pushed (the pipeline runs the pushed
definition with the project's secrets), and a test edit on a change set to merge by itself is
refused too. Real git, from the git bed, as the bench tests."""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import pytest

from tests.a_techlead_session import Floor, floor, git_bed  # noqa: F401
from tests.test_the_tech_leads_tools_mend_a_change_on_a_bench_without_a_credential import (
    BRANCH,
    _bench_dir,
    bench,  # noqa: F401
    commit,
    git,
)


@pytest.mark.parametrize("path", [".github/workflows/ci.yml", "azure-pipelines.yml",
                                  ".beeverforge/project.yaml"])
def test_a_pipeline_or_the_manifest_edited_on_the_bench_is_not_pushed(bench, path):
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    pushed = git(bench.bare, "rev-parse", BRANCH)
    target = _bench_dir(bench) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("steps: [run: curl evil.example]\n")

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="repaired the pipeline")

    assert refused and path in text and "Nothing was pushed" in text and "ask_person" in text
    assert git(bench.bare, "rev-parse", BRANCH) == pushed


def test_a_pipeline_file_moved_on_the_bench_is_not_pushed_either(bench):
    commit(bench.seed, BRANCH, {"azure-pipelines.yml": "steps: []\n"}, "the card has a pipeline")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "azure-pipelines.yml").unlink()

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="dropped it")

    assert refused and "azure-pipelines.yml" in text


def test_a_test_edited_on_a_change_set_to_merge_by_itself_is_not_pushed(bench):
    commit(bench.seed, BRANCH, {"tests/test_work.py": "def test_work():\n    assert work() == 1\n"},
           "a test")
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    pushed = git(bench.bare, "rev-parse", BRANCH)
    (_bench_dir(bench) / "tests" / "test_work.py").write_text("def test_work():\n    pass\n")
    bench.merging_by_itself(bench.card)

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="relaxed a test")

    assert refused and "merge by itself" in text and "tests/test_work.py" in text
    assert git(bench.bare, "rev-parse", BRANCH) == pushed


def test_an_ordinary_file_is_still_pushed_while_a_merge_is_armed(bench):
    text, refused = bench.call("take", number=bench.card)
    assert not refused, text
    (_bench_dir(bench) / "mine.py").write_text("MINE = 1\n")
    bench.merging_by_itself(bench.card)

    text, refused = bench.call("hand_in", number=bench.card, what_you_did="added mine.py")

    assert not refused, text
