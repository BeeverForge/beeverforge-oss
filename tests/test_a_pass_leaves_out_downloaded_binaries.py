"""#801: a job's pass leaves out binaries and archives it downloaded into the worktree.

A repair pass committed seven pip wheels at the repository root, none part of its change: the agent
had downloaded a gate's tool into the worktree while looking into it, and `JobRunner._commit` ran
`git add -A` over the whole tree. A new, untracked binary or archive at the root that the card
does not name is now left out of the commit, stays on disk, and is named in the job's journal and
in the pull request. A binary the card names, one already tracked, a text script and a nested file
are committed as before.

Every test drives `_commit` against a real repository (copied from the git bed) through a sandbox
that runs the box's commands with `subprocess` in it. No name this run adds to `machine.py` is
imported at module level: this file is also run against the base code.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox.base import Workspace
from tests import the_git_bed

WHEEL = "x-1.0-py3-none-any.whl"
LISTING = Path(__file__).parent / "fixtures" / "git" / "ls-files-others-z.txt"

#: The worker's repository bed (`tests/the_git_bed.py`), this module's fixture as well.
git_bed = the_git_bed.git_bed


class _Sink:
    def __init__(self) -> None:
        self.events: list = []

    def emit(self, event) -> None:
        self.events.append(event)


class _Bot:
    name, email = "beeverforge[bot]", "bot@example.com"


class _RealSandbox:
    def __init__(self, repo: Path) -> None:
        self.repo = repo

    def run(self, *, command: str, **_):
        out = subprocess.run(command, shell=True, cwd=self.repo, capture_output=True, text=True,
                             check=False, env={**os.environ, "HOME": str(self.repo)})
        return out.returncode, out.stdout + out.stderr


def _runner(repo: Path):
    from beeverforge.contracts import Manifest
    from beeverforge.orchestrator import JobRunner

    r = JobRunner.__new__(JobRunner)
    r.sandbox, r.events, r.manifest, r.bot = _RealSandbox(repo), _Sink(), Manifest(), _Bot()
    return r


def _ticket(**fields):
    from beeverforge.contracts import Ticket

    return Ticket(id="#801", title="the job", objective="o", repo="o/r", **fields)


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "HOME": str(repo)}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env=env).stdout.strip()


def _ws(repo: Path) -> Workspace:
    return Workspace(path=repo, host_path=repo, branch="b", base_branch="main")


def _committed(repo: Path) -> list[str]:
    return _git(repo, "show", "--name-only", "--pretty=format:", "HEAD").split("\n")


@pytest.fixture
def repo(tmp_path: Path, git_bed) -> Path:
    """A committed repository with a clean tree, copied from the bed."""
    return the_git_bed.a_card_repository(git_bed, tmp_path / "repo")


def _a_pass_with_a_wheel(repo: Path, wheel: str = WHEEL) -> None:
    (repo / "app.py").write_text("APP = 1\n")
    (repo / wheel).parent.mkdir(parents=True, exist_ok=True)
    (repo / wheel).write_bytes(b"PK\x03\x04\x00\x00wheel")


# ── 1. a new, untracked binary or archive at the root is not committed ──────────────────────────

def test_a_wheel_left_at_the_root_is_not_committed(repo):
    _a_pass_with_a_wheel(repo)

    _runner(repo)._commit(_ws(repo), _ticket())

    files = _committed(repo)
    assert "app.py" in files, files
    assert WHEEL not in files, f"the downloaded wheel was committed: {files}"
    assert (repo / WHEEL).exists(), "the left-out wheel was deleted from the worktree"
    assert f"?? {WHEEL}" in _git(repo, "status", "--porcelain").split("\n")


def test_an_untracked_executable_binary_at_the_root_is_not_committed(repo):
    (repo / "app.py").write_text("APP = 1\n")
    tool = repo / "bandit"
    tool.write_bytes(b"\x7fELF\x02\x01\x01\x00\x00\x00binary")
    tool.chmod(0o755)

    _runner(repo)._commit(_ws(repo), _ticket())

    files = _committed(repo)
    assert "app.py" in files, files
    assert "bandit" not in files, f"the downloaded executable was committed: {files}"
    assert tool.exists()


def test_the_recorded_ls_files_output_is_read_name_by_name():
    from beeverforge.orchestrator.machine import _untracked_root_names

    listing = LISTING.read_bytes().decode()

    assert _untracked_root_names(listing) == ["a name.tar.gz", WHEEL]


# ── 2. the job's notes say which files were left out ────────────────────────────────────────────

def test_the_left_out_files_are_in_the_journal_and_the_pr_body(repo):
    from beeverforge.contracts import JobState, RunResult

    _a_pass_with_a_wheel(repo)
    r = _runner(repo)

    r._commit(_ws(repo), _ticket())

    warnings = [e for e in r.events.events if e.kind == "warning"]
    assert len(warnings) == 1, [e.message for e in r.events.events]
    assert WHEEL in warnings[0].message
    assert "name it in the card" in warnings[0].message, warnings[0].message

    body = r._pr_body(_ticket(), RunResult(ticket_id="#801", state=JobState.PR_OPEN))
    assert "Files left out of the commit" in body, body
    assert f"`{WHEEL}`" in body, body

    (repo / "app.py").write_text("APP = 2\n")
    r._commit(_ws(repo), _ticket())
    assert len([e for e in r.events.events if e.kind == "warning"]) == 1, \
        "a file already reported was reported again"


# ── 3. what is committed today stays committed ──────────────────────────────────────────────────

def test_a_wheel_the_card_names_is_committed(repo):
    _a_pass_with_a_wheel(repo)

    _runner(repo)._commit(_ws(repo), _ticket(in_scope=[f"vendor the `{WHEEL}` at the root"]))

    assert WHEEL in _committed(repo)


def test_a_tracked_zip_the_pass_changed_is_committed(repo):
    (repo / "a.zip").write_bytes(b"PK\x03\x04\x00one")
    _git(repo, "add", "a.zip")
    _git(repo, "commit", "-qm", "a tracked archive")
    (repo / "a.zip").write_bytes(b"PK\x03\x04\x00two")

    _runner(repo)._commit(_ws(repo), _ticket())

    assert "a.zip" in _committed(repo)


def test_an_executable_text_script_is_committed(repo):
    script = repo / "run.sh"
    script.write_text("#!/bin/sh\necho hello\n")
    script.chmod(0o755)

    _runner(repo)._commit(_ws(repo), _ticket())

    assert "run.sh" in _committed(repo)


def test_a_nested_wheel_is_committed(repo):
    nested = "pkg/y-1.0-py3-none-any.whl"
    _a_pass_with_a_wheel(repo, nested)

    _runner(repo)._commit(_ws(repo), _ticket())

    assert nested in _committed(repo)
