"""What only real ownership can show for the platform's reads of a person's repository (#733):
run as root, each one answers what the repository holds, and leaves nothing of root's in it.

Every read of `test_the_platforms_git_reads_run_as_the_repositorys_owner.py`, and the tech lead's
and the sparse cache's checkouts, made for real, as root, on a repository chowned to a user that
is not root, with the machine's own `setpriv`. What a read is set up with is made by root and then
given to the owner, as a person's own files are.

These need root, and are skipped with a reason otherwise. They start no container.
"""

from __future__ import annotations

import os

import pytest

from tests import test_git_run_as_root_leaves_the_repository_to_its_owner as as_root
from tests import test_the_platforms_git_reads_run_as_the_repositorys_owner as reads
from tests import the_git_bed

pytestmark = pytest.mark.skipif(
    os.geteuid() != 0, reason="needs root: only root can give a repository to another user")

git_bed = the_git_bed.git_bed
open_root = as_root.open_root
scene = as_root.scene


@reads.every_read
def test_every_read_answers_as_root_and_leaves_nothing_of_roots(scene, monkeypatch, name):
    read = reads.READS[name]
    read.setup(scene)
    as_root._give(scene.repo)

    got = read.call(scene, monkeypatch)

    assert read.answer(scene, got), got
    assert as_root._roots(scene.repo) == []


@pytest.mark.parametrize("which", ["diagnosis", "conversation"])
def test_the_tech_lead_gets_a_checkout_as_root(scene, monkeypatch, which):
    from tests.test_the_sparse_cache_and_the_diagnosis_clone_as_the_owner import _a_checkout

    assert _a_checkout(scene, monkeypatch, which) == (True, "# app\n")
    assert as_root._roots(scene.repo) == []


def test_the_sparse_cache_serves_as_root(scene, monkeypatch):
    from beeverforge.runtime.repo_cache import SparseRepoCache

    as_root._owners_git(scene.repo, "config", "uploadpack.allowFilter", "true")
    cache = SparseRepoCache(root=scene.root / "sparse")

    served = cache.sync("myapp", str(scene.repo), "")

    assert served is not None, cache.failure
    assert (served / "README.md").read_text() == "# app\n" and cache.partial is True
    assert as_root._roots(scene.repo) == []
