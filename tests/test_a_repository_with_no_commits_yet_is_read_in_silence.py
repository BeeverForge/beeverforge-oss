"""A repository with no commit yet has no HEAD to read, and that is the truth, not a fault (#733).

`git init` and nothing committed: `rev-parse HEAD` and `log -1` exit 128 inside a repository git
recognises. Before #733 the stamps read that as an empty commit or date and said nothing; #733's
`gitowner.failed_read` took any failure in a repository for one to mend, and warned the person to
"mend what git names" in a repository that only had no commit yet. Here each stamp that reads HEAD
answers empty and warns nobody, as `onboarding/history.py` already says "no commits yet".

Also here: the product loader's HEAD read says why when git cannot be started at all, as it did
before #733.

Every platform name is imported inside a function: the fail-first proof runs this file against the
code before this change.
"""

from __future__ import annotations

import logging
import subprocess
from types import SimpleNamespace

import pytest

from tests import test_the_platforms_git_reads_run_as_the_repositorys_owner as reads
from tests import the_git_bed

git_bed = the_git_bed.git_bed

#: The stamps that read HEAD, and the empty answer each gives for a repository with no commit.
STAMPS = {
    "head_commit": "",
    "git_head": "",
    "map_size": (2, ""),
    "loader_head": "",
    "commit_date": "",
}


@pytest.mark.parametrize("name", sorted(STAMPS))
def test_a_repository_with_no_commits_yet_is_an_empty_answer_with_no_warning(
        git_bed, tmp_path, monkeypatch, caplog, name):
    repo = the_git_bed.an_unborn_repository(git_bed, tmp_path / "myapp")
    caplog.set_level(logging.INFO)

    got = reads.READS[name].call(SimpleNamespace(repo=repo), monkeypatch)

    assert got == STAMPS[name]
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []


#: What a HEAD read says in a repository whose branch has no commit yet; said here by a fake.
UNBORN_WORDS = ("fatal: ambiguous argument 'HEAD': unknown revision or path not in the working "
                "tree.")


def _unborn_words_from(monkeypatch, failing) -> None:
    """Each git call `failing` picks fails with the words of a branch with no commit; the others
    run for real."""
    run = subprocess.run

    def unborn_words(argv, **how):
        if list(argv[:1]) == ["git"] and failing(list(argv)):
            return subprocess.CompletedProcess(list(argv), 128, "", UNBORN_WORDS + "\n")
        return run(argv, **how)

    monkeypatch.setattr(subprocess, "run", unborn_words)


def _with_commits(git_bed, tmp_path, monkeypatch):
    """`main` has commits, and only the stamp's own `rev-parse HEAD` fails: the probe finds a
    HEAD that resolves."""
    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "myapp")
    _unborn_words_from(monkeypatch, lambda argv: argv[-2:] == ["rev-parse", "HEAD"])
    return repo


def _the_probe_fails_too(git_bed, tmp_path, monkeypatch):
    """No commit yet, but every git fails, the probe as well: nothing says it is only that."""
    repo = the_git_bed.an_unborn_repository(git_bed, tmp_path / "myapp")
    _unborn_words_from(monkeypatch, lambda argv: True)
    return repo


@pytest.mark.parametrize("shape", [_with_commits, _the_probe_fails_too],
                         ids=["with_commits", "the_probe_fails_too"])
def test_a_failed_head_read_where_the_branch_is_not_unborn_is_still_said(
        git_bed, tmp_path, monkeypatch, caplog, shape):
    """The silence is for a branch with no commit yet, never for a HEAD read that fails in a
    repository whose HEAD resolves, or where git cannot say, whatever words git used."""
    from beeverforge.knowledge.pipeline import _head_commit

    repo = shape(git_bed, tmp_path, monkeypatch)
    caplog.set_level(logging.INFO)

    assert _head_commit(repo) == ""
    assert "mend what git names" in caplog.text and "unknown revision" in caplog.text, caplog.text


def test_a_head_read_that_fails_otherwise_in_a_repository_with_no_commits_is_still_said(
        git_bed, tmp_path, monkeypatch, caplog):
    """No commit yet silences only git's words for it: another failure there is still a fault."""
    from beeverforge.knowledge.pipeline import _head_commit

    repo = the_git_bed.an_unborn_repository(git_bed, tmp_path / "myapp")
    run = subprocess.run

    def corrupt(argv, **how):
        if list(argv[:1]) == ["git"] and list(argv[-2:]) == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(list(argv), 128, "", "fatal: index file corrupt\n")
        return run(argv, **how)

    monkeypatch.setattr(subprocess, "run", corrupt)
    caplog.set_level(logging.INFO)

    assert _head_commit(repo) == ""
    assert "index file corrupt" in caplog.text and "mend what git names" in caplog.text


def test_the_loader_says_why_when_git_cannot_be_started(tmp_path, monkeypatch, caplog):
    from beeverforge.product.loader import _head

    run = subprocess.run

    def no_git(argv, **how):
        if list(argv[:1]) == ["git"]:
            raise FileNotFoundError(2, "No such file or directory", "git")
        return run(argv, **how)

    monkeypatch.setattr(subprocess, "run", no_git)
    caplog.set_level(logging.INFO)

    assert _head(tmp_path) == ""
    assert "No such file or directory" in caplog.text and "install git" in caplog.text, \
        caplog.text
