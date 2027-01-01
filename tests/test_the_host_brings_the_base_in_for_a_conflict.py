"""The base a conflict is resolved against is fetched by the host, and the host says which commit
it is (#1303, `adapters/sandbox/host_base.py`).

The merge step read `FETCH_HEAD` in the job's repository. The job can write that file, and a box
whose rebase runs in a repository of the host's own (#382) leaves nothing there. Real git on both
boxes, as the push's own tests (#11) drive them; no docker.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import subprocess

import pytest

from tests.test_a_push_replaces_only_what_the_workspace_saw import (  # noqa: F401
    _commit,
    _container,
    _git,
    _worktree,
    frozen,
    remote,
    repo,
)


@pytest.fixture(params=["worktree", "container"])
def job(request, tmp_path, remote):
    """`(box, workspace, the repository the job works in)`, one commit of the card on it, and the
    base moved on the remote since."""
    if request.param == "worktree":
        box, ws = _worktree(tmp_path, remote)
        where = ws.path
    else:
        box, ws, where = _container(tmp_path, remote)
    _commit(where, "the card's")
    person = tmp_path / "a-person"
    subprocess.run(["git", "clone", "-q", str(remote), str(person)], check=True)
    _commit(person, "merged meanwhile")
    _git(person, "push", "-q", "origin", "HEAD:main")
    return box, ws, where


def test_the_tip_and_the_commit_the_branch_stands_on_are_answered(job, remote):
    box, ws, where = job
    stood_on = _git(where, "rev-parse", "HEAD~1")
    refs = _git(where, "for-each-ref")

    tip, under = box.bring_the_base(workspace=ws, base="main", remote_url=str(remote))

    assert tip == _git(remote, "rev-parse", "main") and under == stood_on != tip
    assert _git(where, "show", f"{tip}:merged meanwhile.txt") == "merged meanwhile"
    assert _git(where, "for-each-ref") == refs, "a ref of the job's repository was written"


def test_what_the_job_wrote_in_its_repository_decides_nothing(job, remote, tmp_path):
    """Its configuration could send the fetch, and the credential with it, to another repository;
    its `FETCH_HEAD` could name a commit that hides what a pass did."""
    box, ws, where = job
    decoy = tmp_path / "decoy.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(remote), str(decoy)], check=True)
    _git(decoy, "update-ref", "refs/heads/main", "main~1")
    _git(where, "config", f"url.{decoy}.insteadOf", str(remote))
    mine = _git(where, "rev-parse", "HEAD")
    fetched = _git(where, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD")
    with open(fetched, "w") as f:
        f.write(f"{mine}\t\tbranch 'main' of {remote}\n")

    tip, _ = box.bring_the_base(workspace=ws, base="main", remote_url=str(remote))

    assert tip == _git(remote, "rev-parse", "main")


def test_a_base_that_cannot_be_read_is_said_in_gits_words(job, remote):
    box, ws, _ = job
    with pytest.raises(RuntimeError, match="git fetch exited 128.*no-such-base"):
        box.bring_the_base(workspace=ws, base="no-such-base", remote_url=str(remote))


def test_the_container_box_is_frozen_while_the_host_reads_it(tmp_path, remote, frozen):
    box, ws, _ = _container(tmp_path, remote)
    frozen.clear()

    box.bring_the_base(workspace=ws, base="main", remote_url=str(remote))

    assert frozen == ["pause", "unpause"]


def test_the_fetch_starts_no_gc_among_the_jobs_objects(job, tmp_path, monkeypatch):
    """The host's repository names the branch and the base alone: a `gc` started from it would
    throw away what only the job's own repository holds, before the job pushes."""
    box, ws, where = job
    orphan = _git(where, "commit-tree", "-m", "kept by no ref of the host's", "HEAD^{tree}")
    _git(where, "repack", "-q")  # a pack already, so the fetch's own makes one too many
    eager = tmp_path / "eager"
    eager.write_text("[gc]\n\tauto = 1\n\tautoPackLimit = 1\n\tautoDetach = false\n"
                     "\tpruneExpire = now\n[maintenance]\n\tauto = true\n\tautoDetach = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(eager))

    box.bring_the_base(workspace=ws, base="main")  # no address: the door that reads this setting

    assert _git(where, "cat-file", "-t", orphan) == "commit"
