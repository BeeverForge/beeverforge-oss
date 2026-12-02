"""A read of a person's repository that git cannot make says why, with the remedy, instead of
answering an empty commit, date, set, default branch or None (#733).

Two ways a read comes back empty in a repository. `gitowner` refuses it: two owners, a git
directory of root's group, a directory the owner cannot enter, no `setpriv`; that is set here by
making `owner_of` raise for the scene's repository. Or git itself fails inside a repository it
recognises; that is set by answering every git the platform starts with exit 128 and words of its
own. Neither needs root.

Every platform name is imported inside a function: the fail-first proof runs this file against the
code before #733.
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

import pytest

from tests import test_git_runs_as_the_repositorys_owner as made
from tests import test_the_platforms_git_reads_run_as_the_repositorys_owner as reads
from tests import the_git_bed

git_bed = the_git_bed.git_bed
scene = made.scene
own_tmp = made.own_tmp

REASON = "the repository's owner, uid 4242, cannot enter /somewhere"
REMEDY = "let that user enter it (`chmod o+x /somewhere`)"


def _refused_at(s, monkeypatch, remedy: str = REMEDY) -> None:
    """`gitowner` refuses the scene's repository, by path or by `file://` URL; nothing else."""
    from beeverforge import gitowner

    owned = os.path.realpath(s.repo)
    real = gitowner.owner_of

    def owner_of(path):
        if path and os.path.realpath(str(path)).startswith(owned):
            raise gitowner.Refused(REASON, remedy)
        return real(path)

    monkeypatch.setattr(gitowner, "owner_of", owner_of)


def _diagnosis(s, monkeypatch):
    from tests.test_the_sparse_cache_and_the_diagnosis_clone_as_the_owner import _a_checkout

    return _a_checkout(s, monkeypatch, "diagnosis")


def _conversation(s, monkeypatch):
    from tests.test_the_sparse_cache_and_the_diagnosis_clone_as_the_owner import _a_checkout

    return _a_checkout(s, monkeypatch, "conversation")


def _sparse(s, monkeypatch):
    from beeverforge.runtime.repo_cache import SparseRepoCache

    cache = SparseRepoCache(root=s.root / "sparse")
    return cache.sync("myapp", str(s.repo), ""), cache.failure


#: Every read of the person's repository, and the clones that read it as a source.
CALLS = {**{name: read.call for name, read in reads.READS.items()},
         "diagnosis": _diagnosis, "conversation": _conversation, "sparse_cache": _sparse}


def _said(s, monkeypatch, caplog, call) -> str:
    """All the call said: what it raised or answered, and what it logged."""
    caplog.set_level(logging.INFO)
    try:
        got = call(s, monkeypatch)
    except Exception as exc:  # what was raised is what was said
        got = exc
    return f"{got}\n{caplog.text}"


@pytest.mark.parametrize("name", sorted(CALLS))
def test_each_refused_read_says_its_cause_and_remedy(scene, monkeypatch, caplog, name):
    reads.READS[name].setup(scene) if name in reads.READS else None
    _refused_at(scene, monkeypatch)
    scene.calls.clear()

    said = _said(scene, monkeypatch, caplog, CALLS[name])

    assert REASON in said and REMEDY in said, said
    assert "is not in" not in said
    assert [c.argv for c in scene.calls if reads._opens(c, scene.owned)] == []


def test_a_refused_repository_is_never_walked_for_a_copy(scene, monkeypatch):
    """The walk copied what `.gitignore` keeps out (a `.env`): a refusal raises, and nothing is
    listed."""
    from beeverforge.actions.catalog import _what_to_copy

    reads._an_ignored_file(scene)
    _refused_at(scene, monkeypatch)
    monkeypatch.setattr(os, "walk", lambda *a, **k: pytest.fail("the refused tree was walked"))

    with pytest.raises(ValueError, match="cannot enter"):
        _what_to_copy(scene.repo)


def test_a_refused_preview_clone_says_its_cause_and_remedy(scene, monkeypatch):
    """With its base branch named, the clone is the first read of the person's repository."""
    from beeverforge.adapters.preview import compose

    _refused_at(scene, monkeypatch)
    workdir = scene.root / "preview"
    source = compose.TreeSource(repo="myapp", dir="app", source=str(scene.repo),
                                base_branch="main")

    with pytest.raises(compose._Refusal) as refused:
        compose._checkout([source], {}, workdir=str(workdir), fetch=None)

    assert REASON in str(refused.value) and REMEDY in str(refused.value)
    assert not (workdir / "base" / "app").exists()


def test_a_refused_sparse_sync_is_logged_with_its_cause(scene, monkeypatch, caplog):
    """The log line kept the last 160 characters, and a refusal's cause is at its start."""
    _refused_at(scene, monkeypatch, remedy=f"{REMEDY}, {'and then once more ' * 12}the-last-step")
    caplog.set_level(logging.WARNING)

    _sparse(scene, monkeypatch)

    logged = [r.getMessage() for r in caplog.records if "sparse sync failed" in r.getMessage()]
    assert logged and REASON in logged[0] and "the-last-step" in logged[0], logged


def test_a_refused_ref_checkout_reaches_the_proof_whole(tmp_path, monkeypatch):
    """`box prove --ref` cut the cause at 200 characters, and a refusal's remedy is at its end."""
    from typer.testing import CliRunner

    import beeverforge.factory as factory
    from beeverforge import gitowner
    from beeverforge.cli import app
    from tests.test_a_manifest_can_be_proven_before_it_is_merged import _deployment

    _deployment(tmp_path, monkeypatch)
    remedy = f"{REMEDY}, {'and then once more ' * 12}the-last-step-of-the-remedy"

    def refused(*a, **k):
        raise gitowner.Refused(REASON, remedy)

    monkeypatch.setattr(factory, "resolve_repo_path", refused)

    result = CliRunner().invoke(app, ["box", "prove", "demo", "--ref", "feat/x"])

    assert result.exit_code == 2
    assert "cannot enter" in result.output and "the-last-step-of-the-remedy" in result.output


# ── git's own failure, inside a repository ──────────────────────────────────────────────────────

WORDS = "fatal: the words git said about this repository"

#: Each read's remedy when git itself failed: the fixed words of the caller's sentence.
FAILED = {
    "author_first": "as the repository's owner",
    "head_commit": "as the repository's owner",
    "git_head": "as the repository's owner",
    "map_size": "as the repository's owner",
    "loader_head": "as the repository's owner",
    "commit_date": "as the repository's owner",
    "ignored_by_git": "as the repository's owner",
    "tracked": "as the repository's owner",
    "outside_references": "as the repository's owner",
    "history": "as the repository's owner",
    "changed_paths": "as the repository's owner",
    "default_branch": "as the repository's owner",
    "what_to_copy": "as the repository's owner",
    "push_door": "register the project's forge URL",
}


def _git_fails(monkeypatch) -> None:
    run = subprocess.run

    def failing(argv, **how):
        if list(argv[:1]) == ["git"] and "clone" not in argv:
            empty = "" if how.get("text") else b""
            err = WORDS + "\n"
            return subprocess.CompletedProcess(list(argv), 128, empty,
                                               err if how.get("text") else err.encode())
        return run(argv, **how)

    monkeypatch.setattr(subprocess, "run", failing)


@pytest.mark.parametrize("name", sorted(FAILED))
def test_a_failed_read_inside_a_repository_says_gits_words_and_a_remedy(scene, monkeypatch,
                                                                         caplog, name):
    reads.READS[name].setup(scene)
    _git_fails(monkeypatch)

    said = _said(scene, monkeypatch, caplog, CALLS[name])

    assert WORDS in said and FAILED[name] in said, said


def test_a_failed_read_where_there_is_no_repository_is_the_empty_answer_it_was(
        tmp_path, monkeypatch, caplog):
    """No repository has nothing to say: the stamps stay empty, and nobody is warned."""
    from beeverforge.knowledge.pipeline import _head_commit
    from beeverforge.product.documents.record import commit_date

    caplog.set_level(logging.INFO)
    plain = tmp_path / "plain"
    plain.mkdir()

    assert _head_commit(plain) == "" and commit_date(Path(plain), "x") == ""
    assert "repository's owner" not in caplog.text


# ── a git that does not answer, inside a repository ─────────────────────────────────────────────

#: The reads whose empty answer is survivable, and the preview's default branch.
HUNG = ("author_first", "commit_date", "default_branch", "git_head", "head_commit",
        "ignored_by_git", "loader_head", "map_size")


def _git_hangs(monkeypatch) -> None:
    run = subprocess.run

    def hanging(argv, **how):
        if list(argv[:1]) == ["git"] and "clone" not in argv:
            raise subprocess.TimeoutExpired(list(argv), how.get("timeout") or 1)
        return run(argv, **how)

    monkeypatch.setattr(subprocess, "run", hanging)


@pytest.mark.parametrize("name", HUNG)
def test_a_read_that_times_out_inside_a_repository_says_so_and_a_remedy(scene, monkeypatch,
                                                                        caplog, name):
    reads.READS[name].setup(scene)
    _git_hangs(monkeypatch)

    said = _said(scene, monkeypatch, caplog, CALLS[name])

    assert "did not answer within" in said and "as the repository's owner" in said, said


def test_a_read_that_times_out_where_there_is_no_repository_is_the_empty_answer_it_was(
        tmp_path, monkeypatch, caplog):
    from beeverforge.knowledge.pipeline import _head_commit

    caplog.set_level(logging.INFO)
    plain = tmp_path / "plain"
    plain.mkdir()
    _git_hangs(monkeypatch)

    assert _head_commit(plain) == ""
    assert "did not answer" not in caplog.text
