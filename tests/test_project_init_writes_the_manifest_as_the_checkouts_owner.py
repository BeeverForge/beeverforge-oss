"""`project init`'s manifest step reads the checkout's branch and writes the manifest as the
checkout's owner, when the platform is root (#732).

WHAT WAS MEASURED. On the compose stack the worker and the panel are root and a local project's
checkout is the person's. The step's `symbolic-ref` was refused for dubious ownership, nothing
looked at the refusal, and the manifest named `main` whatever the checkout was on. Then Python
wrote `.beeverforge/` and `project.yaml` as uid 0, mode 644, into the person's repository
(v0.2.0-rc.2, a checkout of uid 1000 on `main`), which they could not edit or remove.

WITHOUT ROOT, AND WITH REAL GIT. Who the process is, who owns a path, whether the owner can enter a
directory and the change of owner are `gitowner`'s seams, set here as
`test_git_runs_as_the_repositorys_owner.py` sets them. Git runs for real through a recorder that
drops only the change of user. What only real ownership shows is in
`test_project_init_as_root_leaves_the_manifest_to_the_checkouts_owner.py`, which needs root.

Every beeverforge name is imported inside the tests, never at module level: one test here also
holds on the code before #732, and a failed import would fail the whole file.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests import the_git_bed

git_bed = the_git_bed.git_bed

#: The checkout's owner, as far as the platform can tell. No such user exists here.
UID, GID = 4242, 4343
MANIFEST = Path(".beeverforge") / "project.yaml"


def _git(where, *args) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, f"setup: git {' '.join(args)}: {done.stderr}"
    return done.stdout.strip()


def _a_checkout(bed, where: Path) -> Path:
    """A person's checkout on `master`, with commits and no manifest: the bed's card repository,
    its `main` renamed."""
    the_git_bed.a_card_repository(bed, where)
    _git(where, "branch", "-m", "main", "master")
    return where


def _the_step(checkout: Path):
    from beeverforge.actions.catalog import _the_manifest_step
    from beeverforge.contracts.project import Project

    return _the_manifest_step(Project(name="acme", repo_path=str(checkout)), local=False)


@pytest.fixture
def chowns(monkeypatch) -> list[tuple[str, int, int]]:
    """Every change of owner the platform makes, recorded and not made."""
    from beeverforge import gitowner

    made: list[tuple[str, int, int]] = []
    monkeypatch.setattr(gitowner, "_chown", lambda p, uid, gid: made.append((str(p), uid, gid)))
    return made


@pytest.fixture
def calls(monkeypatch) -> list[tuple[list[str], dict]]:
    """Every process started, with its arguments, run for real without the change of user."""
    real = subprocess.run
    seen: list[tuple[list[str], dict]] = []

    def recorder(argv, *args, **kwargs):
        seen.append((list(argv), dict(kwargs)))
        for name in ("user", "group", "extra_groups"):
            kwargs.pop(name, None)
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", recorder)
    return seen


def _root_and_the_owner(monkeypatch, checkout: Path, *, git_dir_group: int = GID) -> None:
    """The process is root; the checkout and everything under it is the owner's, and its git
    directory has `git_dir_group`. Everything else is root's."""
    from beeverforge import gitowner

    top = os.path.realpath(checkout)
    git_dir = os.path.join(top, ".git")

    def ownership(path) -> tuple[int, int]:
        real = os.path.realpath(path)
        if real == git_dir:
            return UID, git_dir_group
        return (UID, GID) if real == top or real.startswith(top + os.sep) else (0, 0)

    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(gitowner, "_ownership", ownership)
    monkeypatch.setattr(gitowner, "_can_enter", lambda owner, directory: True)


def _reads(calls) -> list[tuple[list[str], dict]]:
    return [(argv, kw) for argv, kw in calls if "symbolic-ref" in argv]


def _writes(calls) -> list[tuple[list[str], dict]]:
    """The processes that wrote the manifest: the shell that makes its directory and file."""
    return [(argv, kw) for argv, kw in calls if argv[:2] == ["sh", "-c"] and "cat >" in argv[2]]


def _under(checkout: Path, chowns) -> set[tuple[str, int, int]]:
    """The changes of owner inside the checkout: the call's own empty HOME is elsewhere."""
    top = os.path.realpath(checkout) + os.sep
    return {(os.path.realpath(p), uid, gid) for p, uid, gid in chowns
            if os.path.realpath(p).startswith(top)}


def test_as_root_the_branch_is_read_and_the_manifest_left_to_the_checkouts_owner(
        monkeypatch, tmp_path, git_bed, chowns, calls):
    from beeverforge.actions.base import STEP_DONE

    checkout = _a_checkout(git_bed, tmp_path / "acme")
    spelled = tmp_path / "through-a-link"
    spelled.symlink_to(checkout)
    _root_and_the_owner(monkeypatch, checkout)

    step, base_branch = _the_step(spelled)

    assert step["state"] == STEP_DONE, step
    assert base_branch == "master"
    assert "base_branch: master" in (checkout / MANIFEST).read_text()
    (argv, kw), = _reads(calls)
    assert (kw.get("user"), kw.get("group")) == (UID, GID), "the branch was read as root"
    assert argv[argv.index("-C") + 1] == os.path.realpath(checkout)
    (argv, kw), = _writes(calls)
    assert (kw.get("user"), kw.get("group")) == (UID, GID), "the manifest was written as root"
    assert _under(checkout, chowns) == set(), "root wrote the manifest and handed it over"


def test_as_root_a_linked_manifest_directory_is_written_only_by_the_owner(
        monkeypatch, tmp_path, git_bed, chowns, calls):
    """The review of #826: `.beeverforge` made a link to a directory only root may write. Root
    writing and handing over would have created, and then given the person, a file there. The
    write is the owner's, so the link reaches only what the owner could write already."""
    from beeverforge.actions.base import STEP_DONE

    checkout = _a_checkout(git_bed, tmp_path / "acme")
    roots = tmp_path / "roots-only"
    roots.mkdir()
    (checkout / ".beeverforge").symlink_to(roots)
    _root_and_the_owner(monkeypatch, checkout)

    step, _ = _the_step(checkout)

    assert step["state"] == STEP_DONE, step
    (argv, kw), = _writes(calls)
    assert (kw.get("user"), kw.get("group")) == (UID, GID), "root wrote through the link"
    assert chowns == [] or all(not os.path.realpath(p).startswith(os.path.realpath(roots))
                               for p, _u, _g in chowns), "root handed over a file outside"


def test_a_manifest_already_there_is_already_there_whatever_the_read_says(
        monkeypatch, tmp_path, git_bed):
    """The review of #826: every step asks first whether its result is there. A re-run on a
    committed manifest whose branch read git refuses is `already`, as it was before #732."""
    from beeverforge.actions.base import STEP_ALREADY

    checkout = _a_checkout(git_bed, tmp_path / "acme")
    (checkout / ".beeverforge").mkdir()
    (checkout / MANIFEST).write_text("base_branch: master\n")
    _git_refuses_the_read(monkeypatch, "fatal: detected dubious ownership in repository")

    step, base_branch = _the_step(checkout)

    assert step["state"] == STEP_ALREADY, step
    assert base_branch == "main"
    assert (checkout / MANIFEST).read_text() == "base_branch: master\n"


def _detached(bed, where: Path) -> Path:
    _a_checkout(bed, where)
    _git(where, "checkout", "-q", "--detach")
    return where


def _plain(_bed, where: Path) -> Path:
    where.mkdir(parents=True)
    return where


def _only_a_head(_bed, where: Path) -> Path:
    """A `.git` holding a `HEAD` and nothing else: git calls it no repository, and so did the step
    before #732. The suite fakes a checkout this way where only the text of `HEAD` is read."""
    (where / ".git").mkdir(parents=True)
    (where / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    return where


@pytest.mark.parametrize(("make", "branch"), [
    (_a_checkout, "master"), (_plain, "main"), (_detached, "main"), (_only_a_head, "main")],
    ids=["a checkout on master", "a directory that is no repository", "a detached HEAD",
         "a .git git does not recognise"])
def test_without_root_the_manifest_step_is_what_it_was(tmp_path, git_bed, chowns, make, branch):
    checkout = make(git_bed, tmp_path / "acme")

    step, base_branch = _the_step(checkout)

    assert step["state"] == "done", step
    assert base_branch == branch
    written = checkout / MANIFEST
    assert f"base_branch: {branch}" in written.read_text()
    assert chowns == [], "a change of owner was attempted without root"
    assert written.stat().st_uid == os.geteuid()


def test_a_refused_owner_is_a_failed_manifest_step_with_its_cause_and_remedy(
        monkeypatch, tmp_path, git_bed, chowns, calls):
    """Said whole: a path this long takes the refusal past the 300 characters a broad failure is
    cut to (#704)."""
    from beeverforge import gitowner
    from beeverforge.actions.base import STEP_FAILED

    checkout = _a_checkout(git_bed, tmp_path / ("a-checkout-whose-path-is-long-" * 5)
                           / ("acme-" * 30))
    _root_and_the_owner(monkeypatch, checkout, git_dir_group=0)
    with pytest.raises(gitowner.Refused) as refused:
        gitowner.owner_of(str(checkout))
    assert len(str(refused.value)) > 300, "setup: the refusal is short enough to survive a cut"

    step, _ = _the_step(checkout)

    assert step["state"] == STEP_FAILED, step
    assert step["said"] == f"manifest: {refused.value}", step
    assert "its git directory has group 0" in step["said"], step
    assert f"chgrp -R {GID} {os.path.realpath(checkout / '.git')}" in step["said"], step
    assert not (checkout / ".beeverforge").exists()
    assert _reads(calls) == [], "git was started in the checkout as root"


def _git_refuses_the_read(monkeypatch, refusal: str) -> None:
    real = subprocess.run

    def refuses(argv, *args, **kwargs):
        if "symbolic-ref" in argv:
            return subprocess.CompletedProcess(argv, 128, stdout="", stderr=refusal + "\n")
        return real(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", refuses)


def test_a_branch_read_git_refuses_is_a_failed_manifest_step_never_main(monkeypatch, tmp_path,
                                                                        git_bed):
    from beeverforge.actions.base import STEP_FAILED

    checkout = _a_checkout(git_bed, tmp_path / "acme")
    refusal = f"fatal: detected dubious ownership in repository at '{checkout}'"
    _git_refuses_the_read(monkeypatch, refusal)

    step, _ = _the_step(checkout)

    assert step["state"] == STEP_FAILED, step
    assert refusal in step["said"], step
    assert "branch the checkout is on could not be read" in step["said"], step
    assert "run `beeverforge project init` again" in step["said"], step   # the remedy
    assert not (checkout / MANIFEST).exists(), "a manifest naming `main` was written"


def test_a_linked_worktree_is_a_repository_too(monkeypatch, tmp_path, git_bed):
    """Its git directory has a `commondir` and no `objects/` of its own (#732)."""
    from beeverforge.actions.base import STEP_FAILED

    main = _a_checkout(git_bed, tmp_path / "acme")
    linked = tmp_path / "linked"
    _git(main, "worktree", "add", "-q", str(linked), the_git_bed.CARD_BRANCH)
    refusal = f"fatal: detected dubious ownership in repository at '{linked}'"
    _git_refuses_the_read(monkeypatch, refusal)

    step, _ = _the_step(linked)

    assert step["state"] == STEP_FAILED, step
    assert refusal in step["said"], step
    assert not (linked / MANIFEST).exists(), "a manifest naming `main` was written"



def test_a_write_the_owner_cannot_make_is_a_failed_step_with_its_remedy(
        monkeypatch, tmp_path, git_bed, chowns, calls):
    """The review of #826: an empty `.beeverforge/` an earlier release left owned by root. The
    owner cannot write into it; the step says so whole, with the way out, never cut at 300."""
    from beeverforge.actions.base import STEP_FAILED

    checkout = _a_checkout(git_bed, tmp_path / ("a-long-path-" * 20) / "acme")
    _root_and_the_owner(monkeypatch, checkout)
    recorded = subprocess.run

    def the_owner_is_refused(argv, *args, **kwargs):
        if argv[:2] == ["sh", "-c"] and "cat >" in argv[2]:
            return subprocess.CompletedProcess(argv, 1, stdout="",
                                               stderr="sh: cannot create: Permission denied\n")
        return recorded(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", the_owner_is_refused)

    step, _ = _the_step(checkout)

    assert step["state"] == STEP_FAILED, step
    assert "could not be written as the checkout's owner" in step["said"], step
    assert "Permission denied" in step["said"], step
    assert f"chown -R {UID}:{GID}" in step["said"], step
    assert "run `beeverforge project init` again" in step["said"], step
