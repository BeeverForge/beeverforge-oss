"""A context repository whose seed push git refuses its owner is said, cause and remedy, in the
step a person reads (#893), not a raw `gitowner.Refused` and not a push that failed for nothing.

Real git and the real `gitowner` decide, through the scene of
`test_the_remaining_git_calls_run_as_the_checkouts_owner.py`: the process is root, the bare context
repository has no commit yet and belongs to a person, and only the change of user is dropped. The
probe and the clone are served by its owner. By the push its git directory has root's group, which
`gitowner` refuses: the one way a push is refused after its clone of the same repository was not.

Every platform name is imported inside a function: the fail-first proof runs this file against the
code before this change.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from tests import test_git_runs_as_the_repositorys_owner as made
from tests import test_the_remaining_git_calls_run_as_the_checkouts_owner as remaining
from tests import the_git_bed

git_bed = the_git_bed.git_bed
own_tmp = remaining.own_tmp
scene = remaining.scene


def _git(argv: list) -> str:
    from beeverforge import gitpin

    return gitpin.subcommand(argv[1:]) if argv[:1] == ["git"] else ""


def _an_unborn_context(s) -> Path:
    """A bare repository with no commit yet, the person's, as `forge.clone_url` names it."""
    unborn = the_git_bed.an_unborn_repository(s.bed, s.root / "unborn")
    empty = s.root / "owned" / "empty.git"
    made._RUN(["git", "clone", "-q", "--bare", str(unborn), str(empty)], check=True,
              capture_output=True)
    s.bare = empty
    return empty


def _roots_group_after_the_clone(s, monkeypatch) -> None:
    """The person's repository as `gitowner` reads it: its owner's until the clone has run, then
    with its git directory in group 0."""
    from beeverforge import gitowner

    before = gitowner._ownership

    def ownership(path):
        uid, gid = before(path)
        cloned = any(_git(c.argv) == "clone" for c in s.calls)
        return (uid, 0) if cloned and uid else (uid, gid)

    monkeypatch.setattr(gitowner, "_ownership", ownership)


def test_a_refused_push_of_the_seed_is_said_in_the_step_a_person_reads(scene, monkeypatch):
    from beeverforge import registry
    from beeverforge.actions import catalog
    from beeverforge.adapters.forge import registry as forges

    made._root_and_the_owner(scene, monkeypatch)
    empty = _an_unborn_context(scene)
    _roots_group_after_the_clone(scene, monkeypatch)

    class Creating:
        def create_repository(self, *, name):
            return name, False

        def clone_url(self, name):
            return str(empty)

    class Registry:
        def get(self, name):
            return SimpleNamespace(name=name)

    monkeypatch.setattr(registry, "ProjectRegistry", Registry)
    monkeypatch.setattr(forges, "build_forge", lambda project: Creating())

    step = catalog._the_context_step("myapp")

    said = step["said"]
    assert step["state"] == "failed", step
    assert "the context repository myapp-context could not be written" in said, said
    assert "group 0" in said and "chgrp -R" in said, said
    # the refusal is the push's: the clone before it was served by the owner, and no push started
    clones = [c for c in scene.calls if _git(c.argv) == "clone"]
    assert clones and all(made._options(c) for c in clones), [c.argv for c in clones]
    assert not [c for c in scene.calls if _git(c.argv) == "push"]
    nothing = made._RUN(["git", "-C", str(empty), "rev-parse", "-q", "--verify", "main"],
                        capture_output=True, text=True, check=False)
    assert nothing.returncode != 0, "the push was refused, and main has a commit"
