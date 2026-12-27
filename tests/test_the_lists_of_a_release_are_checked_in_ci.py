"""A release's notes end with every issue closed and every pull request merged since the release
before, and CI holds both lists to git and to GitHub.

The semantic review of a release's own pull request is shown neither the history of `main` nor what
GitHub links to it. On a trial of 2026-12-27 it answered "not known" for that reason, and a review
that is not a pass stops the night. So the job `release-lists` reads both again. These tests run the
job's own step, in a real repository, with a `gh` that answers from a file.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests import the_git_bed

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release-note.yml"
SCRIPTS = ("nightly_release.py", "release_notes.py")

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt",
                                reason="the step is a bash command, and its `gh` a script")

git_bed = the_git_bed.git_bed

#: `gh api <path>`, answered from the file `GH_ANSWERS` names, and a 404 for anything else.
GH = f"""#!{sys.executable}
import json, os, sys
answers = json.load(open(os.environ["GH_ANSWERS"], encoding="utf-8"))
if sys.argv[1] != "api" or sys.argv[2] not in answers:
    sys.exit("gh: Not Found (HTTP 404): " + " ".join(sys.argv[1:]))
print(json.dumps(answers[sys.argv[2]]))
"""

LISTS = """### Issues closed since v0.7.0

- #9531 A page installs the wrong version (pull request #9532)

### Merged since v0.7.0

- #9532 The page installs the candidate, issue #9531
- `{direct}` A commit pushed with no pull request
"""


def _job() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["release-lists"]


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _commit(repo: Path, subject: str) -> str:
    _git(repo, "commit", "-q", "--allow-empty", "-m", subject)
    return _git(repo, "rev-parse", "HEAD")


class Release:
    """`main` with two merges since v0.7.0, and the branch of 0.7.1 that starts from the second."""

    def __init__(self, bed: the_git_bed.Bed, where: Path) -> None:
        self.repo = the_git_bed.a_repository_with_files(bed, where / "repo", {
            "CHANGELOG.md": "# Changelog\n\n## 0.7.0 (2026-10-20)\n\nOlder notes.\n",
            **{f"scripts/{name}": (ROOT / "scripts" / name).read_text(encoding="utf-8")
               for name in SCRIPTS}})
        self.main = _git(self.repo, "branch", "--show-current")
        _git(self.repo, "tag", "v0.7.0")
        merge = _commit(self.repo, "The page installs the candidate (#9532)")
        direct = _commit(self.repo, "A commit pushed with no pull request")
        self.lists = LISTS.format(direct=direct[:7])
        self.answers = {
            f"repos/o/r/commits/{merge}/pulls?per_page=100": [
                {"number": 9532, "title": "The page installs the candidate",
                 "body": "Closes #9531.", "merged_at": "2026-10-21T01:00:00Z",
                 "base": {"ref": "main"}}],
            f"repos/o/r/commits/{direct}/pulls?per_page=100": [],
            "repos/o/r/issues/9531": {"title": "A page installs the wrong version"},
        }
        self.tools = where / "bin"
        self.tools.mkdir()
        (self.tools / "gh").write_text(GH, encoding="utf-8")
        (self.tools / "gh").chmod(0o755)
        # the step says `python3`: the interpreter that runs this suite, not the machine's
        python = self.tools / "python3"
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        python.chmod(0o755)

    def notes(self, text: str, branch: str = "version/0.7.1") -> None:
        """The version pull request's commit, with `text` as the end of its notes."""
        _git(self.repo, "switch", "-q", "-C", branch, self.main)
        (self.repo / "CHANGELOG.md").write_text(
            f"# Changelog\n\n## 0.7.1 (2026-10-21)\n\n### Fixes\n\n- A line (#9531).\n\n{text}\n"
            f"## 0.7.0 (2026-10-20)\n\nOlder notes.\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _commit(self.repo, "The package declares 0.7.1")

    def bash(self, script: str, **given: str) -> subprocess.CompletedProcess[str]:
        answers = self.tools / "answers.json"
        answers.write_text(json.dumps(self.answers), encoding="utf-8")
        env = {**os.environ, "PATH": f"{self.tools}{os.pathsep}{os.environ['PATH']}",
               "GH_ANSWERS": str(answers), "GITHUB_REPOSITORY": "o/r", **given}
        for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
            env.pop(name, None)
        return subprocess.run(["bash", "-e", "-c", script], cwd=self.repo, env=env,
                              capture_output=True, text=True, timeout=60)

    def check(self, branch: str = "version/0.7.1", into: str = "main",
              head: str = "HEAD") -> subprocess.CompletedProcess[str]:
        """The job's step, for the pull request whose head is `head`, in the checkout as it is."""
        [step] = [one for one in _job()["steps"] if "run" in one]
        return self.bash(step["run"], BRANCH=branch, INTO=into,
                         BASE=_git(self.repo, "rev-parse", self.main),
                         HEAD=_git(self.repo, "rev-parse", head))


@pytest.fixture
def release(git_bed, tmp_path) -> Release:
    return Release(git_bed, tmp_path)


def test_notes_that_list_what_merged_pass(release):
    release.notes(release.lists)

    done = release.check()

    assert done.returncode == 0, done.stderr
    assert "exactly what merged since v0.7.0" in done.stdout


def test_what_main_took_after_the_pull_request_started_is_the_next_version_s(release):
    release.notes(release.lists)
    _git(release.repo, "switch", "-q", release.main)
    _commit(release.repo, "Merged while the pull request waits (#9540)")
    # the merge commit GitHub builds, which `actions/checkout` hands over
    _git(release.repo, "switch", "-q", "--detach")
    _git(release.repo, "merge", "-q", "--no-ff", "version/0.7.1", "-m", "the merge")

    done = release.check(head="version/0.7.1")

    assert done.returncode == 0, f"it asks for a merge the release does not carry: {done.stderr}"


def test_a_check_run_again_after_the_tag_still_reads_from_the_release_before(release):
    release.notes(release.lists)
    _git(release.repo, "tag", "v0.7.1")

    done = release.check()

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("old, new, said", [
    ("- #9532 The page installs the candidate, issue #9531\n", "",
     "+- #9532 The page installs the candidate, issue #9531"),
    ("### Merged since v0.7.0\n\n", "### Merged since v0.7.0\n\n- #9999 Nobody merged this\n",
     "-- #9999 Nobody merged this"),
    ("A page installs the wrong version", "Something else", "-- #9531 Something else"),
    ("(pull request #9532)", "(pull request #9533)", "(pull request #9533)"),
    ("since v0.7.0\n\n- #9531", "since v0.6.0\n\n- #9531", "-### Issues closed since v0.6.0"),
])
def test_a_line_that_is_missing_added_or_changed_fails_and_is_named(release, old, new, said):
    assert release.lists.count(old) == 1
    release.notes(release.lists.replace(old, new))

    done = release.check()

    assert done.returncode == 1, done.stdout
    assert said in done.stderr, done.stderr


def test_notes_with_no_list_or_with_one_twice_fail(release):
    release.notes("")
    assert release.check().returncode == 1

    release.notes(f"{release.lists}\n{release.lists}")
    assert release.check().returncode == 1


def test_a_version_with_no_section_fails(release):
    release.notes(release.lists)

    done = release.check(branch="version/0.7.2")

    assert done.returncode == 1
    assert "no section for 0.7.2" in done.stderr


@pytest.mark.parametrize("branch, into", [
    ("version/0.7.2.dev0", "main"),             # assembles no notes
    ("version/0.8.0rc1", "main"),
    ("version/0.7.1", "release/0.7"),           # carries what a person picked
    ("the-page-installs-the-candidate", "main"),
    ("0.7.1", "main"),
])
def test_a_pull_request_that_is_no_final_made_from_main_passes_at_once(release, branch, into):
    release.answers.clear()                     # nothing is asked of GitHub

    done = release.check(branch=branch, into=into)

    assert done.returncode == 0, done.stderr
    assert "no list to check" in done.stdout


def test_the_job_runs_on_every_pull_request_with_a_token_that_only_reads():
    """Kept as a YAML read: only GitHub decides whether a job runs, with which token and on which
    commits. A job skipped on a release would leave its lists unchecked and tell nobody."""
    job = _job()
    assert "if" not in job
    assert job["permissions"] == {"contents": "read", "issues": "read", "pull-requests": "read"}
    [checkout] = [one for one in job["steps"] if str(one.get("uses", "")).startswith("actions/")]
    assert checkout["with"] == {"fetch-depth": 0}, "the merge commit, with the whole history"
    [step] = [one for one in job["steps"] if "run" in one]
    assert "if" not in step
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}",
                           "BRANCH": "${{ github.head_ref }}", "INTO": "${{ github.base_ref }}",
                           "BASE": "${{ github.event.pull_request.base.sha }}",
                           "HEAD": "${{ github.event.pull_request.head.sha }}"}


def test_the_notes_made_by_hand_as_the_document_says_pass(release):
    """docs/RELEASING.md, "The version pull request": the list is read, then handed over."""
    _git(release.repo, "switch", "-q", "-c", "version/0.7.1")
    done = release.bash(
        "python3 scripts/nightly_release.py merged 0.7.1 --base main > ../merged.json\n"
        "python3 scripts/release_notes.py assemble 0.7.1 --date 2026-10-21 "
        "--merged ../merged.json")
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith(release.lists), done.stdout
    _git(release.repo, "add", "-A")
    _commit(release.repo, "The package declares 0.7.1")

    done = release.check()

    assert done.returncode == 0, done.stderr
