"""The release's own pull requests are checked by their contents, not by the model (#1225).

The nightly release opens two pull requests a night, as the release App, and merges each only
when the review passes. Asked of the model, that review depended on what the pull request does
not hold: on 2026-12-13 it answered "inconclusive" because CI had not finished on the head, and on
2026-12-15 the model could not be reached. Both nights stopped on a pull request the release had
written itself. `scripts/nightly_release.py own` reads one from its commits instead: what #881
lets it hold, exactly, and each thing more or less named by its file.

The repository is the bed's (`tests/a_release_s_own_pull_requests.py`), whose version pull
request is written by the release's own `declare` and `release_notes.py assemble`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests import a_release_s_own_pull_requests as made
from tests import the_git_bed

git_bed = the_git_bed.git_bed
NIGHT = made.night()


@pytest.fixture
def repo(git_bed, tmp_path) -> Path:
    return made.a_repository(git_bed, tmp_path / "source")


def _own(repo: Path, head: str, *, base: str = "main", title: str = made.TITLE,
         branch: str = made.BRANCH) -> tuple[str, list[str]]:
    return NIGHT.own_pull_request(title, branch, made.git(repo, "rev-parse", base),
                                  made.git(repo, "rev-parse", head), root=repo)


def test_the_version_pull_request_the_release_writes_holds_nothing_more(repo):
    assert _own(repo, made.BRANCH) == (made.VERSION, [])


def test_a_card_s_fragment_is_found_under_whichever_number_the_assembly_gave_it(repo):
    """The night numbers it by GitHub's link, which a rebase merge's subject contradicts."""
    assert "card's key (#71000)." in made.git(repo, "show", "linked:CHANGELOG.md")
    assert _own(repo, "linked") == (made.VERSION, [])


def test_the_development_version_s_pull_request_holds_nothing_more(repo):
    assert _own(repo, made.NEXT_BRANCH, base=made.BRANCH, title=made.NEXT_TITLE,
                branch=made.NEXT_BRANCH) == (made.NEXT, [])


def test_a_version_pull_request_main_moved_past_is_read_from_its_merge_base(repo):
    """A pull request merged into `main` after the version branch was made is not the version
    pull request's: GitHub compares from the merge base, and so does the check."""
    assert _own(repo, made.BRANCH, base="main-moved") == (made.VERSION, [])


@pytest.mark.parametrize("head, said", [
    ("more/code", "it changes `beeverforge/app.py`, which the release does not write"),
    ("more/dependency",
     "`pyproject.toml` changes more than its version line, or sets it to another version than "
     "0.3.12"),
    ("more/api", "`docs/reference/openapi.json` changes more than `info.version`, or does not set "
                 "it to 0.3.12"),
    ("more/contract",
     "`docs/reference/integration-contract.json` changes more than `release`, or does not set it "
     "to 0.3.12"),
    ("more/older-notes", "`CHANGELOG.md` changes more than one new section above the ones it had"),
    ("more/fragment", "it adds `changes/70907.fix.md`, which the release does not write"),
    ("fewer/notes", "it removes the fragment of #70876, and the new section of `CHANGELOG.md` does "
                    "not carry it"),
    ("fewer/key", "it removes the fragment of ABC-12, and the new section of `CHANGELOG.md` does "
                  "not carry it"),
    ("fewer/api", "it does not change `docs/reference/openapi.json`, where the release writes "
                  "0.3.12"),
    ("fewer/contract",
     "it does not change `docs/reference/integration-contract.json`, where the release writes "
     "0.3.12"),
], ids=lambda value: value if "/" in value and " " not in value else "")
def test_a_version_pull_request_that_holds_more_or_less_is_named_by_what(repo, head, said):
    version, problems = _own(repo, head)
    assert version == made.VERSION
    assert problems == [said]


def test_a_submodule_its_own_gitmodules_says_to_ignore_is_named_all_the_same(repo):
    """The review's checkout stands at the pull request's head, so git reads the pull request's
    `.gitmodules` there, and `ignore = all` in it would leave the submodule out of the list."""
    made.git(repo, "switch", "-q", "--detach", "more/submodule")
    assert _own(repo, "more/submodule")[1] == [
        "it adds `.gitmodules`, which the release does not write",
        "it adds `lib`, which the release does not write"]


def test_a_development_version_s_pull_request_with_notes_is_named_by_them(repo):
    assert _own(repo, "dev/notes", base=made.BRANCH, title=made.NEXT_TITLE,
                branch=made.NEXT_BRANCH)[1] == [
        "it changes `CHANGELOG.md`, which the release does not write"]


def test_a_pull_request_that_says_another_version_than_it_writes_is_named_by_each_file(repo):
    version, problems = _own(repo, made.BRANCH, title="The package declares 0.3.13",
                             branch="version/0.3.13")
    assert version == "0.3.13"
    assert problems == [
        "`pyproject.toml` changes more than its version line, or sets it to another version "
        "than 0.3.13",
        "`beeverforge/__init__.py` changes more than its version line, or sets it to another "
        "version than 0.3.13",
        "`docs/reference/openapi.json` changes more than `info.version`, or does not set it to "
        "0.3.13",
        "`docs/reference/integration-contract.json` changes more than `release`, or does not set "
        "it to 0.3.13",
        "the section `CHANGELOG.md` gains is not one section headed `## 0.3.13 (date)`",
    ]


def test_a_pull_request_from_another_branch_than_its_version_s_is_named(repo):
    assert _own(repo, made.BRANCH, branch="fix/the-version")[1] == [
        "its branch is `fix/the-version`, where the release writes `version/0.3.12`"]


@pytest.mark.parametrize("title", ["Fix the version", "The package declares 0.3.12-rc.1",
                                   "The package declares 0.3.12 (#1223)"])
def test_a_title_that_is_not_a_release_s_own_is_said_and_nothing_is_read(title):
    """A candidate's and a hand-made release's pull requests are a maintainer's (#881): only a
    final version and the development version after it are the release's own."""
    def nothing(command: list[str]) -> str:
        raise AssertionError(f"read for a title that is not a release's own: {command}")

    version, problems = NIGHT.own_pull_request(title, "version/x", "a" * 40, "b" * 40, run=nothing)
    assert problems == [f"its title, {title!r}, is not `The package declares x.y.z` or "
                        f"`The package declares x.y.z.dev0`"]


@pytest.mark.parametrize("base, head", [("main", "b" * 40), ("a" * 40, "--output=x"),
                                        ("A" * 40, "b" * 40)])
def test_a_base_or_a_head_that_is_not_a_commit_id_asks_git_nothing(base, head):
    def nothing(command: list[str]) -> str:
        raise AssertionError(f"git was asked: {command}")

    with pytest.raises(NIGHT.Stop, match="have to be commit ids"):
        NIGHT.own_pull_request(made.TITLE, made.BRANCH, base, head, run=nothing)


def test_the_report_says_what_was_read_and_each_thing_it_found():
    verdict, report = NIGHT.own_report(made.VERSION, [])
    assert verdict == "pass"
    assert report.startswith("**Verdict: pass.** One of the release's own pull requests, which "
                             "holds exactly what #881 lists for `0.3.12`")
    assert "without the model" in report and "CI is not read here" in report

    verdict, report = NIGHT.own_report(made.VERSION, ["one thing", "another"])
    assert verdict == "changes_requested"
    assert "This one does not:\n\n- one thing\n- another\n\n" in report

    assert "CHANGELOG.md" not in NIGHT.own_report(made.NEXT, [])[1]


def test_the_command_writes_the_verdict_and_the_report_as_the_review_s_outputs(repo):
    """What the review's step appends to `$GITHUB_OUTPUT`: `key=value` lines, the report one line
    of JSON, as the model's is."""
    done = subprocess.run(
        [sys.executable, str(made.SCRIPT), "own", "--root", str(repo), f"--title={made.TITLE}",
         f"--branch={made.BRANCH}", f"--base={made.git(repo, 'rev-parse', 'main')}",
         f"--head={made.git(repo, 'rev-parse', made.BRANCH)}"],
        capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    verdict, report = done.stdout.splitlines()
    assert verdict == "verdict=pass"
    assert json.loads(report.removeprefix("report=")) == NIGHT.own_report(made.VERSION, [])[1]


def test_the_command_that_cannot_read_a_commit_says_so_and_fails(repo):
    done = subprocess.run(
        [sys.executable, str(made.SCRIPT), "own", "--root", str(repo), f"--title={made.TITLE}",
         f"--branch={made.BRANCH}", "--base=" + "0" * 40,
         f"--head={made.git(repo, 'rev-parse', made.BRANCH)}"],
        capture_output=True, text=True, check=False)
    assert done.returncode == 1
    assert done.stderr.startswith("::error::`git -C ")
    assert "verdict=" not in done.stdout
