"""The tech lead's diagnosis and the sparse cache get a checkout of a repository another user owns,
when the platform is root (#733).

WHAT WAS SEEN. On one full job on a compose stack (for #707) the tech lead's diagnosis ran without
a checkout, its clone refused twice, and the sparse cache's sync failed once: git refuses root a
repository another user owns, and neither clone named the side that serves it. The log cut git's
reason off, because a `CalledProcessError`'s text holds no stderr.

The sparse cache is a PARTIAL clone: the blobs come later, at the checkout, by a fetch git starts
itself from `origin`. So the served command reaches that fetch too, in memory, through the
environment, and never into the master's `.git/config`, where it would name a home that is gone.

The scene is `test_git_runs_as_the_repositorys_owner.py`'s. Every platform name is imported inside
a function: the fail-first proof runs this file against the code before #733.
"""

from __future__ import annotations

import logging
import os

from tests import test_git_runs_as_the_repositorys_owner as made
from tests import test_the_platforms_git_reads_run_as_the_repositorys_owner as reads
from tests import the_git_bed

git_bed = the_git_bed.git_bed
scene = made.scene
own_tmp = made.own_tmp

UID, GID = made.UID, made.GID
SERVED = f"--reuid {UID} --regid {GID} --clear-groups git-upload-pack"


def _a_checkout(s, monkeypatch, which: str, url: str = ""):
    """The tech lead's checkout of the scene's repository, as `which` makes it: `(had one, its
    README)`."""
    import beeverforge.adapters.forge.registry as registry
    import beeverforge.credentials as credentials
    from beeverforge.techlead import conversation, diagnosis

    monkeypatch.setattr(registry, "clone_url_for", lambda project, repo, token=None: url
                        or str(s.repo))
    monkeypatch.setattr(credentials, "forge_token_for", lambda project: "")
    monkeypatch.setattr(credentials, "deployment_forge_token", lambda project: "")
    module = {"diagnosis": diagnosis, "conversation": conversation}[which]
    monkeypatch.setattr(module, "repo_of", lambda project: "someone/myapp")
    project = type("P", (), {"name": "myapp"})()
    tmp, cloned = (diagnosis._checkout(project, "the ref") if which == "diagnosis"
                   else conversation.clone_repo(project))
    readme = tmp / "README.md"
    return cloned, readme.read_text() if readme.exists() else ""


def test_the_diagnosis_gets_a_checkout_of_a_repository_owned_by_another_user(scene, monkeypatch):
    made._root_and_the_owner(scene, monkeypatch)

    for which in ("diagnosis", "conversation"):
        scene.calls.clear()
        assert _a_checkout(scene, monkeypatch, which) == (True, "# app\n"), which
        clone, = (c for c in scene.calls if "clone" in c.argv)
        assert reads._served(clone), f"the {which} clone named no command for the served side"
    assert scene.log().count(SERVED) == 2


def test_a_failed_tech_lead_clone_logs_gits_reason_whole(scene, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    gone = scene.root / ("a-very-long-directory-name-" * 6) / "gone"

    for which in ("diagnosis", "conversation"):
        assert _a_checkout(scene, monkeypatch, which, url=str(gone)) == (False, ""), which

    said = [r.getMessage() for r in caplog.records]
    assert len([m for m in said if "does not exist" in m]) == 2, said


def test_git_s_words_are_redacted_before_they_reach_the_log(scene, monkeypatch, caplog):
    """Git's stderr may name the URL it was given, credential and all."""
    import subprocess

    caplog.set_level(logging.INFO)
    url = "https://x-access-token:s3cr3t@forge.invalid/nobody/gone.git"
    words = f"fatal: unable to access '{url}/': Could not resolve host: forge.invalid"
    monkeypatch.setattr(subprocess, "run", lambda argv, **how: subprocess.CompletedProcess(
        argv, 128, "", words + "\n"))

    for which in ("diagnosis", "conversation"):
        assert _a_checkout(scene, monkeypatch, which, url=url)[0] is False

    assert "s3cr3t" not in caplog.text
    assert caplog.text.count("https://***@forge.invalid/nobody/gone.git/': Could not resolve "
                             "host: forge.invalid") == 2, caplog.text


def _sparse(scene):
    from beeverforge.runtime.repo_cache import SparseRepoCache

    cache = SparseRepoCache(root=scene.root / "sparse")
    return cache, cache.sync("myapp", str(scene.repo), "")


def _filters(scene) -> None:
    """A repository that serves filters, so the clone is partial and its blobs come later."""
    made._ok(scene.repo, "config", "uploadpack.allowFilter", "true")


def test_the_sparse_cache_serves_a_repository_owned_by_another_user(scene, monkeypatch):
    _filters(scene)
    made._root_and_the_owner(scene, monkeypatch)

    cache, served = _sparse(scene)

    assert served is not None, cache.failure
    assert (served / "README.md").read_text() == "# app\n"
    assert cache.partial is True, "the clone was whole, so no blob came by a later fetch"
    reached = [c for c in scene.calls if reads._opens(c, scene.owned)]
    assert reached and all(reads._served(c) for c in reached), [c.argv for c in reached]
    # the ls-remote, the clone, and at least one fetch of blobs that git started itself
    assert scene.log().count(SERVED) >= len(reached) + 1, scene.log()
    master = scene.root / "sparse" / ".masters" / "myapp"
    config = (master / ".git" / "config").read_text()
    assert "uploadpack" not in config.lower() and "setpriv" not in config


def test_the_sparse_cache_refreshes_a_repository_owned_by_another_user(scene, monkeypatch):
    _filters(scene)
    made._root_and_the_owner(scene, monkeypatch)
    cache, first = _sparse(scene)
    assert first is not None, cache.failure
    made._commit(scene.repo, "later.py", "LATER = True\n")

    cache, served = _sparse(scene)

    assert served is not None, cache.failure
    assert (served / "later.py").read_text() == "LATER = True\n"


def test_the_sparse_cache_not_root_is_what_it_was(scene, monkeypatch):
    _filters(scene)
    monkeypatch.setattr(os, "geteuid", lambda: 1000)

    cache, served = _sparse(scene)

    assert served is not None and (served / "README.md").exists(), cache.failure
    assert not [c for c in scene.calls if reads._served(c) or "user" in c.how]
    assert not [c for c in scene.calls
                if any(str(v).startswith("remote.origin.uploadpack")
                       for v in (c.how.get("env") or {}).values())]
