"""The git the platform starts to READ a person's repository runs as its owner when the platform is
root (#733), as the box's clone, the push and the local forge already do (#688/#707).

WHAT WAS SURVEYED. On the compose stack the worker and the panel are root, a local project's
repository is the person's, and git refuses root there ("detected dubious ownership", exit 128).
The clone, the push and the forge were switched to the owner; every other read answered an empty
commit, date, set or default branch, or None, and the job went on as if git had said so: concepts
published with no source commit, a `--ref` reported as "not in" the repository, an `ls-files`
refused and every file walked, ignored ones too.

WITHOUT ROOT, AND WITH REAL GIT, through the scene of `test_git_runs_as_the_repositorys_owner.py`:
who the process is and who owns a path are `gitowner`'s seams, every git the platform starts runs
for real through a recorder that drops only the change of user, and `setpriv` is a stand-in on
PATH that records the served side and runs it. What only real ownership shows is in
`test_the_platforms_git_reads_as_root_leave_the_repository_to_its_owner.py`, which needs root.

Every platform name is imported inside a function, never at module level: the fail-first proof
runs this file against the code before #733.
"""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import pytest

from tests import test_git_runs_as_the_repositorys_owner as made
from tests import the_git_bed

git_bed = the_git_bed.git_bed
scene = made.scene
own_tmp = made.own_tmp

UID, GID = made.UID, made.GID
CARD = made.CARD
ORIGIN = "https://example.invalid/myapp.git"


# ── what each read is asked, and answers ────────────────────────────────────────────────────────

def _head(s, rev: str = "HEAD") -> str:
    return made._ok(s.repo, "rev-parse", rev)


def _nothing(s) -> None:
    return None


def _an_ignored_file(s) -> None:
    info = s.repo / ".git" / "info"
    info.mkdir(exist_ok=True)
    with open(info / "exclude", "a", encoding="utf-8") as fh:
        fh.write("secret.env\n")
    (s.repo / "secret.env").write_text("TOKEN=x\n")


def _an_untracked_file(s) -> None:
    (s.repo / "new.txt").write_text("new\n")


def _an_origin(s) -> None:
    made._ok(s.repo, "remote", "add", "origin", ORIGIN)


def _a_reference_outside(s) -> None:
    made._commit(s.repo, "notes.md", "see .openfactory/x\n")


def _author_first(s, mp):
    from beeverforge.onboarding import cover
    from beeverforge.orchestrator.machine import JobRunner

    seen: dict = {}

    def covered(project, bundle, source, dark, *, commit, generated_at, repo=""):
        seen["commit"] = commit
        return SimpleNamespace(authored=0, summary=lambda: "nothing was dark")

    mp.setattr(cover, "cover_paths", covered)
    notes: list[str] = []
    runner = SimpleNamespace(repo_path=s.repo, project=None,
                             _emit=lambda ticket, kind, message, **data: notes.append(message))
    report = SimpleNamespace(files=[])
    got = JobRunner._author_first(runner, SimpleNamespace(id="t-1"), s.root / "bundle", report, [])
    assert got == (report, 0)
    return seen["commit"], notes


def _worktree_at(s, mp):
    from beeverforge.factory import _worktree_at

    mp.setenv("BEEVERFORGE_REPO_CACHE", str(s.root / "cache-root"))
    dest = _worktree_at(s.repo, CARD, "myapp@card")
    return (dest / "work.py").read_text()


def _push_door(s, mp):
    from beeverforge.adapters.sandbox.container import ContainerSandbox

    box = ContainerSandbox(image="unused")
    box._repo_path = s.repo
    return box._push_door(None)[0]


def _default_branch(s, mp):
    from beeverforge.adapters.preview import compose

    return compose._default_branch(str(s.repo))


def _preview_checkout(s, mp):
    from beeverforge.adapters.preview import compose

    workdir = s.root / "preview"
    for sub in ("base", "change"):
        (workdir / sub).mkdir(parents=True)
    out: dict = {}
    compose._checkout([compose.TreeSource(repo="myapp", dir="app", source=str(s.repo),
                                          branch=CARD)], out, workdir=str(workdir), fetch=None)
    return out["app"].base_branch, (workdir / "change" / "app" / "work.py").exists()


def _ls_remote(s, mp):
    from beeverforge.preview.demand import ls_remote

    return ls_remote(str(s.repo), CARD)


def _clone_for_proposal(s, mp):
    from beeverforge.onboarding.propose_manifest import clone_for_proposal

    tmp, why = clone_for_proposal(clone_url=str(s.repo))
    return why, bool(tmp and (tmp / "README.md").exists())


def _head_commit(s, mp):
    from beeverforge.knowledge.pipeline import _head_commit

    return _head_commit(s.repo)


def _fetch_bundle(s, mp):
    from beeverforge.knowledge.pipeline import fetch_bundle

    got = fetch_bundle(str(s.repo), subpath=Path(".okf/repos/myapp"))
    return got.path, got.unreadable


def _ignored_by_git(s, mp):
    from beeverforge.knowledge.generator import ignored_by_git

    return ignored_by_git(s.repo)


def _git_head(s, mp):
    from beeverforge.cli import _git_head

    return _git_head(s.repo)


def _map_size(s, mp):
    import beeverforge.knowledge as knowledge
    from beeverforge.onboarding.onboard import _map_size

    seen: dict = {}

    def build(checkout, *, commit, generated_at):
        seen["commit"] = commit
        return SimpleNamespace(module_map=SimpleNamespace(modules=["one", "two"]))

    mp.setattr(knowledge, "build_bundle", build)
    return _map_size(s.repo), seen.get("commit")


def _loader_head(s, mp):
    from beeverforge.product.loader import _head as loader_head

    return loader_head(s.repo)


def _commit_date(s, mp):
    from beeverforge.product.documents.record import commit_date

    return commit_date(s.repo, "README.md")


def _changed_paths(s, mp):
    from beeverforge.knowledge.gate import changed_paths

    return changed_paths(s.repo)


def _history(s, mp):
    from beeverforge.onboarding.history import read_history

    got = read_history(s.repo)
    return got.head, got.unavailable


def _tracked(s, mp):
    from beeverforge.certify.pack import _tracked

    return _tracked(s.repo / "README.md")


def _outside_references(s, mp):
    from beeverforge.onboarding.migrate_folder import outside_references

    return outside_references(s.repo)


def _what_to_copy(s, mp):
    from beeverforge.actions.catalog import _what_to_copy

    return _what_to_copy(s.repo)


class Read(NamedTuple):
    """One read of the person's repository: what is set up first, the call, and what it must
    answer when git runs as the owner."""

    setup: Callable
    call: Callable
    answer: Callable


def _date(s, got) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", got or ""))


READS = {
    "author_first": Read(_nothing, _author_first,
                         lambda s, got: got == (_head(s), ["knowledge gate: nothing was dark"])),
    "worktree_at": Read(_nothing, _worktree_at, lambda s, got: got == the_git_bed.WORK),
    "push_door": Read(_an_origin, _push_door, lambda s, got: got == ORIGIN),
    "default_branch": Read(_nothing, _default_branch, lambda s, got: got == "main"),
    "preview_checkout": Read(_nothing, _preview_checkout, lambda s, got: got == ("main", True)),
    "ls_remote": Read(_nothing, _ls_remote, lambda s, got: got == _head(s, CARD)),
    "clone_for_proposal": Read(_nothing, _clone_for_proposal, lambda s, got: got == ("", True)),
    "head_commit": Read(_nothing, _head_commit, lambda s, got: got == _head(s)),
    "fetch_bundle": Read(_nothing, _fetch_bundle, lambda s, got: got == (None, "")),
    "ignored_by_git": Read(_an_ignored_file, _ignored_by_git,
                           lambda s, got: got == frozenset({"secret.env"})),
    "git_head": Read(_nothing, _git_head, lambda s, got: got == _head(s)),
    "map_size": Read(_nothing, _map_size, lambda s, got: got == (2, _head(s))),
    "loader_head": Read(_nothing, _loader_head, lambda s, got: got == _head(s)),
    "commit_date": Read(_nothing, _commit_date, _date),
    "changed_paths": Read(_an_untracked_file, _changed_paths, lambda s, got: got == ["new.txt"]),
    "history": Read(_nothing, _history, lambda s, got: got == (_head(s), "")),
    "tracked": Read(_nothing, _tracked, lambda s, got: got is True),
    "outside_references": Read(_a_reference_outside, _outside_references,
                               lambda s, got: got == ["notes.md"]),
    "what_to_copy": Read(_an_ignored_file, _what_to_copy,
                         lambda s, got: "README.md" in got and "secret.env" not in got),
}

every_read = pytest.mark.parametrize("name", sorted(READS))


# ── which git calls open the person's repository ────────────────────────────────────────────────

def _under(word, owned) -> bool:
    return str(word).startswith("/") and any(
        Path(os.path.realpath(str(word))).is_relative_to(os.path.realpath(o)) for o in owned)


def _opens(call, owned) -> bool:
    """Whether git opens a repository of `owned`: the directory it runs in, or the source a clone,
    a fetch or an ls-remote reads. A path written down as a value (`remote set-url`) opens
    nothing."""
    from beeverforge import gitpin

    argv = call.argv
    if argv[:1] != ["git"]:
        return False
    at = [argv[i + 1] for i, w in enumerate(argv[:-1]) if w == "-C"]
    if any(_under(w, owned) for w in (*at, call.how.get("cwd") or "")):
        return True
    reading = gitpin.subcommand(argv) in ("clone", "fetch", "ls-remote")
    return reading and any(_under(w, owned) for w in argv)


def _served(call) -> list[str]:
    return [w for w in call.argv if w.startswith("--upload-pack=")]


def _ran(s, monkeypatch, name):
    read = READS[name]
    read.setup(s)
    made._root_and_the_owner(s, monkeypatch)
    s.calls.clear()
    got = read.call(s, monkeypatch)
    opened = [c for c in s.calls if _opens(c, s.owned)]
    assert opened, "the read never opened the repository, so it proves nothing"
    return got, opened


@every_read
def test_every_switched_read_succeeds_with_git_run_as_the_owner(scene, monkeypatch, own_tmp,
                                                               name):
    got, opened = _ran(scene, monkeypatch, name)

    assert READS[name].answer(scene, got), got
    for done in opened:
        if done.how.get("user") is not None:
            assert (done.how["user"], done.how["group"], done.how["extra_groups"]) == (UID, GID, [])
            assert done.how["cwd"] == "/" and "WORKER_SECRET" not in done.how["env"]
            continue
        word, = _served(done)
        command = shlex.split(word.partition("=")[2])
        assert command[:2] == ["env", "-i"]
        assert command[-6:] == ["--reuid", str(UID), "--regid", str(GID), "--clear-groups",
                                "git-upload-pack"]
    assert scene.log().count(f"--reuid {UID} --regid {GID} --clear-groups git-upload-pack") >= len(
        [c for c in opened if _served(c)])


@every_read
def test_no_switched_read_starts_git_in_the_repository_as_root(scene, monkeypatch, name):
    _, opened = _ran(scene, monkeypatch, name)

    as_root = [c.argv for c in opened if c.how.get("user") != UID and not _served(c)]
    assert as_root == []


@every_read
def test_not_root_every_read_answers_as_it_did(scene, monkeypatch, name):
    """Held on the code before #733 too: nothing is switched, and the answer is the same."""
    read = READS[name]
    read.setup(scene)
    monkeypatch.setattr(os, "geteuid", lambda: 1000)

    got = read.call(scene, monkeypatch)

    assert read.answer(scene, got), got
    assert not [c for c in scene.calls if "user" in c.how or _served(c)]


def test_run_git_starts_git_as_the_owner_at_the_real_path(scene, monkeypatch, own_tmp):
    from beeverforge import gitowner

    made._root_and_the_owner(scene, monkeypatch)
    link = scene.root / "link"
    link.symlink_to(scene.repo)

    done = gitowner.run_git(link, ["rev-parse", "HEAD"], options=["-c", "core.quotePath=false"],
                            timeout=30)

    assert done.returncode == 0 and done.stdout.strip() == _head(scene)
    call, = scene.calls
    assert call.argv == ["git", "-c", "core.quotePath=false", "-C", str(scene.repo), "rev-parse",
                         "HEAD"]
    assert (call.how["user"], call.how["group"], call.how["cwd"]) == (UID, GID, "/")
    assert call.how["timeout"] == 30 and call.how["check"] is False
    assert list(own_tmp.iterdir()) == []


def test_run_git_not_root_is_the_call_it_was(scene, monkeypatch):
    from beeverforge import gitowner

    monkeypatch.setattr(os, "geteuid", lambda: 1000)

    done = gitowner.run_git(scene.repo, ["rev-parse", "HEAD"], timeout=30)

    assert done.stdout.strip() == _head(scene)
    call, = scene.calls
    assert call.argv == ["git", "-C", str(scene.repo), "rev-parse", "HEAD"]
    assert {k for k in call.how} == {"capture_output", "text", "input", "timeout", "check"}


def test_run_git_lets_a_refusal_through(scene, monkeypatch):
    from beeverforge import gitowner

    made._root_and_the_owner(scene, monkeypatch, git_dirs=(0, 0))

    with pytest.raises(gitowner.Refused, match="two owners"):
        gitowner.run_git(scene.repo, ["rev-parse", "HEAD"], timeout=30)
    assert scene.calls == []


def test_the_worktree_of_a_ref_is_handed_to_the_owner_before_git_adds_it(scene, monkeypatch):
    """No entry of root's lands in the person's `.git/worktrees`: git adds it as the owner, into
    a directory that is already theirs."""
    from beeverforge import gitowner

    given = []
    made._root_and_the_owner(scene, monkeypatch)
    handed = gitowner.hand_to_the_owner_of
    monkeypatch.setattr(gitowner, "hand_to_the_owner_of",
                        lambda path, d: given.append((Path(path), Path(d))) or handed(path, d))

    assert _worktree_at(scene, monkeypatch) == the_git_bed.WORK

    dest = scene.root / "cache-root" / "worktrees" / "myapp@card"
    assert given == [(scene.repo, dest)]
    add, = (c for c in scene.calls if "add" in c.argv)
    assert add.how.get("user") == UID
