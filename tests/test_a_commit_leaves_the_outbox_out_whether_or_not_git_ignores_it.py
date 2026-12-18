"""THE COMMIT THAT LEAVES THE OUTBOX OUT MUST NOT FAIL FOR WHERE THE OUTBOX IS (`machine._commit`).

A card that delivers a document writes it in a folder of its workspace (`delivery.OUTBOX`) that the
code repository's commit must never carry. The commit used to say so with an exclude pathspec,
`git add -A -- . ':(exclude).beeverforge-outbox'`; and git refuses that, with exit 1 and "The
following paths are ignored by one of your .gitignore files", when the excluded path is itself
ignored. A repository that ignores the folder (or a glob that covers it) lost the whole build at
its commit, for a harmless reason. The commit now stages everything and takes the outbox back out
of the index, which is the same for every case: ignored (never staged), not ignored (staged, then
taken out), absent, and tracked-nowhere.

Every test runs REAL `git` in a temporary repository, on the command the machine builds, and judges
by what was staged and committed.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from beeverforge.orchestrator import machine
from beeverforge.product.delivery import OUTBOX
from tests import the_git_bed

git_bed = the_git_bed.git_bed

IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env={**os.environ, **IDENTITY}).stdout


def _repo(git_bed, tmp_path: Path, *, ignore: str | None, outbox: str = "files",
          born: bool = True) -> Path:
    """A repository with one commit, an optional `.gitignore`, and work to commit: a changed code
    file, a new one, and — unless `outbox` is "absent" — a document in the outbox."""
    if born:
        files = {"app.py": "x = 1\n", **({".gitignore": ignore + "\n"} if ignore else {})}
        repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "repo", files)
    else:
        repo = the_git_bed.an_unborn_repository(git_bed, tmp_path / "repo")
        (repo / "app.py").write_text("x = 1\n")
        if ignore is not None:
            (repo / ".gitignore").write_text(ignore + "\n")
    (repo / "app.py").write_text("x = 2\n")
    (repo / "src").mkdir()
    (repo / "src" / "new.py").write_text("y = 1\n")
    if outbox == "files":
        (repo / OUTBOX / "design-records").mkdir(parents=True)
        (repo / OUTBOX / "design-records" / "0001-a-record.md").write_text("# A record\n")
        (repo / OUTBOX / "notes.txt").write_text("note\n")
    elif outbox == "empty":
        (repo / OUTBOX).mkdir()
    return repo


def _commit(repo: Path, add: str) -> subprocess.CompletedProcess:
    """What `_commit` runs: its add, then the commit."""
    return subprocess.run(f"{add} && git commit -qm work", shell=True, cwd=repo,
                          capture_output=True, text=True, env={**os.environ, **IDENTITY})


def _committed(repo: Path) -> list[str]:
    return sorted(_git(repo, "show", "--name-only", "--pretty=format:", "HEAD").split())


CODE = ["app.py", "src/new.py"]


@pytest.mark.parametrize("ignore", [
    f"{OUTBOX}/",           # the folder, as a folder
    f"{OUTBOX}",            # the name, folder or file
    "/.beeverforge-outbox",  # anchored at the root
    ".beeverforge-*",       # a glob that covers it
    "*outbox*",             # another glob
])
def test_an_outbox_the_repository_ignores_is_left_out_and_the_commit_succeeds(git_bed, tmp_path, ignore):
    repo = _repo(git_bed, tmp_path, ignore=ignore)

    done = _commit(repo, machine._leaving_the_outbox_out("git add -A"))

    assert done.returncode == 0, done.stderr
    assert _committed(repo) == CODE


def test_the_old_exclude_is_what_git_refuses_for_an_ignored_outbox(git_bed, tmp_path):
    """The defect, on the same repository: the exclude pathspec exits 1 for an ignored outbox."""
    repo = _repo(git_bed, tmp_path, ignore=f"{OUTBOX}/")
    old = f"git add -A -- . ':(exclude){OUTBOX}'"
    assert _commit(repo, old).returncode == 1


def test_an_outbox_the_repository_does_not_ignore_is_taken_out_of_the_commit(git_bed, tmp_path):
    repo = _repo(git_bed, tmp_path, ignore=None)

    done = _commit(repo, machine._leaving_the_outbox_out("git add -A"))

    assert done.returncode == 0, done.stderr
    assert _committed(repo) == CODE
    assert "?? .beeverforge-outbox/" in _git(repo, "status", "--porcelain"), \
        "the outbox was removed from the workspace, not only from the commit"
    assert (repo / OUTBOX / "design-records" / "0001-a-record.md").is_file()


@pytest.mark.parametrize("outbox", ["absent", "empty"])
@pytest.mark.parametrize("ignore", [None, f"{OUTBOX}/"])
def test_an_outbox_that_is_not_there_or_holds_nothing_commits_the_rest(git_bed, tmp_path, outbox, ignore):
    repo = _repo(git_bed, tmp_path, ignore=ignore, outbox=outbox)

    done = _commit(repo, machine._leaving_the_outbox_out("git add -A"))

    assert done.returncode == 0, done.stderr
    assert _committed(repo) == CODE


def test_the_first_commit_of_a_repository_leaves_the_outbox_out_too(git_bed, tmp_path):
    repo = _repo(git_bed, tmp_path, ignore=None, born=False)

    done = _commit(repo, machine._leaving_the_outbox_out("git add -A"))

    assert done.returncode == 0, done.stderr
    assert _committed(repo) == ["README.md", "app.py", "src/new.py"]


@pytest.mark.parametrize("ignore", [None, f"{OUTBOX}/"])
def test_a_file_left_out_for_being_a_binary_stays_out_beside_the_outbox(git_bed, tmp_path, ignore):
    repo = _repo(git_bed, tmp_path, ignore=ignore)
    (repo / "wheel.whl").write_text("zip\n")

    add = machine._leaving_the_outbox_out(machine._add_leaving_out(["wheel.whl"]))
    done = _commit(repo, add)

    assert done.returncode == 0, done.stderr
    assert _committed(repo) == CODE


def test_nothing_but_the_outbox_changed_leaves_nothing_staged(git_bed, tmp_path):
    """The commit that follows it exits 1 for "nothing to commit", and `_commit` believes that only
    when nothing is staged: the outbox must not be what is staged."""
    repo = _repo(git_bed, tmp_path, ignore=None)
    _git(repo, "checkout", "--", "app.py")
    (repo / "src" / "new.py").unlink()

    done = _commit(repo, machine._leaving_the_outbox_out("git add -A"))

    assert done.returncode == 1
    assert _git(repo, "diff", "--cached", "--name-only") == ""


def test_the_machines_commit_succeeds_in_a_repository_that_ignores_the_outbox(git_bed, tmp_path):
    """The real `_commit`, through a real box, on a repository that ignores the outbox."""
    from types import SimpleNamespace

    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.contracts.ticket import Ticket
    from beeverforge.product.delivery import BOTH, Delivery

    repo = _repo(git_bed, tmp_path, ignore=f"{OUTBOX}/")
    box = WorktreeSandbox(root=tmp_path / "wt")
    ws = SimpleNamespace(path=repo, host_path=repo)
    holder = SimpleNamespace(
        sandbox=box, bot=SimpleNamespace(name="bot", email="bot@example.com"),
        _delivery=Delivery(kind=BOTH, records_dir="design-records"),
        _note_stripped_workflows=lambda ws, ticket: None)
    ticket = Ticket(id="#5", title="A card", objective="Do it.", repo="acme/shop")

    machine.JobRunner._commit(holder, ws, ticket)

    assert _committed(repo) == CODE


def test_a_commit_git_refuses_says_the_end_of_what_git_said(tmp_path):
    """A refusal carries the END of git's words: the reason comes last, after a long list."""
    from types import SimpleNamespace

    from beeverforge.contracts.ticket import Ticket

    class _Box:
        def run(self, *, workspace, command, timeout):
            if "ls-files" in command:
                return 0, ""
            return 128, "\n".join(f"path {n}" for n in range(600)) + "\nfatal: the decisive reason"

    holder = SimpleNamespace(sandbox=_Box(), bot=SimpleNamespace(name="bot", email="b@example.com"),
                             _note_stripped_workflows=lambda ws, ticket: None)
    ticket = Ticket(id="#5", title="A card", objective="Do it.", repo="acme/shop")

    with pytest.raises(RuntimeError) as refused:
        machine.JobRunner._commit(holder, SimpleNamespace(path=tmp_path, host_path=tmp_path), ticket)

    assert "exit 128" in str(refused.value)
    assert str(refused.value).count("fatal: the decisive reason") == 1
    assert "path 0 " not in str(refused.value)
