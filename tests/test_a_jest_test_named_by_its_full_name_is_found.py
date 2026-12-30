"""A JavaScript test named by Jest's full name is found where it is written.

Jest prints a test as its describe titles and its own title joined by spaces, and a builder names
it so (`a.test.js::Outer group Inner group falls back to page 1`). The titles are on different
lines of the file, so the name is looked for as the chain they make, at the head of a real git
repository: a title that is not written, or is written under other describes, is not there.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge.contracts import AcceptanceCheck, Manifest, ReviewResult, RunResult
from beeverforge.contracts.handover import in_the_file, look, looked
from beeverforge.contracts.run import NamedTest, ValidationResult
from beeverforge.orchestrator import merge_policy
from tests import the_git_bed
from tests.a_techlead_session import CLEAR

git_bed = the_git_bed.git_bed

JEST = """\
describe('Outer group', () => {
  describe('Inner group', () => {
    it('falls back to page 1', () => {
      expect(1).toBe(1);
    });
  });
  test.only("sits beside the inner group", () => {});
});

describe('Other group', () => {
  it('is somewhere else', () => {});
});
"""


LAYOUTS = r"""describe('list', () => {
  it( // keep this case separate
    'opens an empty list', () => {},
  );
  it(
    // 'a comment is not a title'
    'opens a saved list', () => {},
  );
  it('returns []', () => {});
  it('calls close()', () => {});
  it('doesn\'t fail', () => {});
  it(
    'has a title on the line after the call',
    () => {},
  );
  describe(
    "a group named below",
    () => {
      it('is inside it', () => {});
    },
  );
});
"""


@pytest.fixture
def repo(git_bed, tmp_path: Path) -> Path:
    def build(where: Path, env) -> None:
        def git(*args: str) -> None:
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                           cwd=where, check=True, capture_output=True)

        where.mkdir(parents=True, exist_ok=True)
        git("init", "-q")
        (where / "a.test.js").write_text(JEST)
        (where / "layouts.test.js").write_text(LAYOUTS)
        (where / "plain.test.js").write_text("it('lonely title', () => {});\n")
        git("add", ".")
        git("commit", "-q", "-m", "x")

    return git_bed.copy("jest-titles", tmp_path / "repo", build)


def _found(repo: Path, *names: str) -> list[bool]:
    out = subprocess.run(["bash", "-c", look(list(names))], cwd=repo, capture_output=True,
                         text=True, check=True).stdout
    answer = looked(out, len(names))
    assert answer is not None
    return answer


def test_the_name_with_the_describe_titles_joined_by_spaces_is_found(repo):
    assert _found(
        repo,
        "a.test.js::Outer group Inner group falls back to page 1",
        "a.test.js::Outer group sits beside the inner group",
        "a.test.js::Other group is somewhere else",
        "plain.test.js::lonely title",
    ) == [True, True, True, True]


@pytest.mark.parametrize("title", [
    "returns []", "calls close()", "doesn't fail", "has a title on the line after the call",
    "a group named below is inside it"])
def test_a_title_is_found_whatever_it_ends_in_and_however_it_is_laid_out(repo, title):
    assert _found(repo, f"layouts.test.js::list {title}") == [True]


def test_line_comments_before_a_jest_title_leave_the_call_open(repo):
    assert _found(
        repo,
        "layouts.test.js::list opens an empty list",
        "layouts.test.js::list opens a saved list",
        "layouts.test.js::list a comment is not a title",
    ) == [True, True, False]


def test_a_title_that_differs_only_in_its_end_is_missing(repo):
    assert _found(repo, "layouts.test.js::list returns [1]", "layouts.test.js::list calls open()",
                  "layouts.test.js::list returns") == [False, False, False]


def test_a_joined_name_whose_test_title_is_not_in_the_file_is_missing(repo):
    assert _found(repo, "a.test.js::Outer group Inner group never written") == [False]
    assert _found(repo, "a.test.js::Outer group Inner group falls back to page 2") == [False]


def test_a_joined_name_whose_test_title_is_under_other_describes_is_missing(repo):
    assert _found(repo, "a.test.js::Other group Inner group falls back to page 1",
                  "a.test.js::Outer group falls back to page 1",
                  "a.test.js::Inner group falls back to page 1") == [False, False, False]


def test_the_names_that_were_read_before_are_read_the_same(repo):
    assert in_the_file("a.test.js::Outer group > Inner group > falls back to page 1")[1][-1] == (
        "falls back to page 1")
    assert in_the_file("a.test.js::Outer group › falls back")[1][-1] == "falls back"
    assert in_the_file("tests/test_x.py::TestA::test_b[case]") == ("tests/test_x.py", ["test_b"])
    assert _found(repo, "a.test.js::Outer group > Inner group > falls back to page 1",
                  "a.test.js::Outer group › Inner group › falls back to page 1",
                  "a.test.js::Outer group > Inner group > not written") == [True, True, False]


def _result(found: bool) -> RunResult:
    gate = [ValidationResult(name="test", command="npx jest", exit_code=0, passed=True)]
    return RunResult(**{**CLEAR, "criteria": ["a", "b"], "proofs": ["test", "test"],
                        "validations": gate, "tests_changed": True,
                        "review": ReviewResult(decision="approved", score=90, summary="",
                                               evidence_checked=True, acceptance=[
                                                   AcceptanceCheck(criterion="1. a", status="passed"),
                                                   AcceptanceCheck(criterion="2. b", status="passed")]),
                        "named_tests": [NamedTest(criterion=1, test="a.test.js::X y z",
                                                  found=found, collected=True),
                                        NamedTest(criterion=2, test="a.test.js::X y w",
                                                  found=found, collected=True)]})


def test_a_card_proven_by_joined_names_with_green_gates_and_an_approved_review_is_merged(repo):
    names = ["a.test.js::Outer group Inner group falls back to page 1",
             "a.test.js::Outer group sits beside the inner group"]
    found = all(_found(repo, *names))
    manifest = Manifest(merge_policy="auto")
    assert merge_policy.should_auto_merge(manifest, _result(found)) is True
    assert merge_policy.should_auto_merge(manifest, _result(False)) is False
