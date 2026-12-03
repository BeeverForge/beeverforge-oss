"""The git calls #733 did not reach run as the checkout's owner, or say why git refused them (#893).

Each call site below is driven for real, as root, against a repository another user owns, through
the seams `test_git_runs_as_the_repositorys_owner.py` sets: every git the platform starts runs
through a recorder that drops only the change of user, and `setpriv` is a stand-in that runs what
it is given. A call is served by its owner when the git it starts in the repository is switched
(`user=`) or names the side git starts there (`--upload-pack`, `--receive-pack`); it is refused,
with its cause and remedy, when the repository has two owners.

What only real ownership shows (files of root's, the owner's work afterwards) is in
`test_git_run_as_root_leaves_the_repository_to_its_owner.py`.

Every platform name is imported inside a function: the fail-first proof runs this file against the
code before this change.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import test_git_runs_as_the_repositorys_owner as made
from tests import the_git_bed

git_bed = the_git_bed.git_bed

UID, GID = made.UID, made.GID


@pytest.fixture
def own_tmp(tmp_path, monkeypatch):
    where = tmp_path / "tmp"
    where.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(where))
    return where


@pytest.fixture
def scene(tmp_path, monkeypatch, git_bed, own_tmp):
    """The person's repository and its bare context repository, and every process started."""
    scene = made.Scene(tmp_path, git_bed)
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("WORKER_SECRET", "planted")
    scene.mp, scene.bed = monkeypatch, git_bed

    def run(argv, **how):
        scene.calls.append(made.Call(list(argv), dict(how)))
        return made._RUN(argv, **{k: v for k, v in how.items()
                                  if k not in ("user", "group", "extra_groups")})

    monkeypatch.setattr(subprocess, "run", run)
    return scene


# ── the call sites ──────────────────────────────────────────────────────────────────────────────
# Each takes the scene and answers what it said, for a person to read.

def _a_fact(s) -> str:
    from beeverforge.product.authoring import record_fact

    got = record_fact(docs_repo="ctx", clone_url=str(s.context), term="Churn", body="Leaving.",
                      said_by="ana", today="2026-01-01")
    assert got.ok or s.refused, got
    return got.detail


def _the_boxs_clone(s) -> str:
    from beeverforge.runtime.boxed_job import BoxConfig, _clone

    cfg = BoxConfig(project="p", issue="1", repo="myapp")
    import beeverforge.runtime.boxed_job as boxed

    s.mp.setattr(boxed, "clone_url", lambda cfg, token=None: str(s.repo))
    try:
        _clone(cfg, s.ws, None)
    except RuntimeError as exc:
        return str(exc)
    assert (s.ws / "README.md").exists()
    return ""


def _a_confirmed_capability(s) -> str:
    from beeverforge.knowledge.flows import Flow
    from beeverforge.product.capabilities import confirm_in_repository

    got = confirm_in_repository(docs_repo="ctx", clone_url=str(s.context), slug="churn",
                                flow=Flow(slug="churn", title="Churn"), confirmed_by="ana",
                                today="2026-01-01")
    assert got.ok or s.refused, got
    return got.detail


def _an_import(s) -> str:
    from beeverforge.product.importing import Brought, land_import

    got = land_import(docs_repo="ctx", clone_url=str(s.context),
                      brought=Brought(name="old", digest="0123abcd" * 8, documents={"notes/a.md": b"# a\n"}),
                      forge=SimpleNamespace(list_branches=lambda repo, prefix="": []), by="ana",
                      today="2026-01-01")
    assert got.ok or s.refused, got
    return got.detail


def _a_first_source(s) -> str:
    from beeverforge.product import before_code, onboard

    s.mp.setattr(onboard, "context_clone_url", lambda project, docs, token=None: str(s.context))
    project = SimpleNamespace(name="myapp", product=SimpleNamespace(
        docs_repo="ctx", declared_docs_branch=""))
    try:
        listed = before_code._list_in_context(project, project, "acme/myapp")
    except before_code.Refused as exc:
        return str(exc)
    assert listed or s.refused
    return ""


class _Forge:
    """The forge port as the proposals ask it: nothing proposed, a pull request opened."""

    def list_branches(self, repo="", *, prefix=""):
        return []

    def pr_for_head(self, head, *, repo=""):
        return ""

    def open_pr(self, *, head, base, title, body, repo=""):
        return f"https://forge.invalid/{repo}/pull/1"


def _the_products_context(s) -> str:
    from beeverforge.onboarding import onboard as onboarding
    from beeverforge.product import onboard

    s.mp.setattr(onboard, "context_clone_url", lambda project, docs, token=None: str(s.context))
    s.mp.setattr(onboard, "context_forge", lambda project: _Forge())
    s.mp.setattr(onboarding, "_backfill", lambda *a, **k: (None, ["docs/a.md"]))
    project = SimpleNamespace(name="myapp", product=SimpleNamespace(docs_repo="ctx"))
    got = onboarding.onboard_product_context(project, sources=["acme/myapp"])
    assert got.ok or s.refused, got
    return got.detail


def _a_seeded_context(s) -> str:
    from beeverforge.adapters.forge import registry
    from beeverforge.adapters.forge.base import RepositoryCreatingForge
    from beeverforge.product import onboard

    empty = s.root / "owned" / "empty.git"
    unborn = the_git_bed.an_unborn_repository(s.bed, empty if s.refused else s.root / "unborn")
    if not s.refused:
        made._RUN(["git", "clone", "-q", "--bare", str(unborn), str(empty)], check=True,
                  capture_output=True)
    s.bare = s.context = empty

    class Creating:
        def create_repository(self, *, name):
            return name, True

        def clone_url(self, name):
            return str(empty)

    assert isinstance(Creating(), RepositoryCreatingForge)
    s.mp.setattr(registry, "build_forge", lambda project: Creating())
    project = SimpleNamespace(name="myapp")
    try:
        onboard.seed_context_repository(project, "ctx", sources=["acme/myapp"])
    except ValueError as exc:
        return str(exc)
    return ""


def _a_proposal(s) -> str:
    from beeverforge.onboarding.propose_manifest import clone_for_proposal, propose

    checkout, why = clone_for_proposal(clone_url=str(s.context))
    if checkout is None:
        return why
    (checkout / "beeverforge.yaml").write_text("project: myapp\n", encoding="utf-8")
    got = propose(checkout=checkout, manifest_path="beeverforge.yaml", repo="ctx",
                  clone_url=str(s.context), base="main", forge=_Forge(), project_name="myapp")
    assert got.ok or s.refused, got
    return got.detail


def _a_published_map(s) -> str:
    from beeverforge.knowledge.pipeline import FAILED, PUBLISHED, publish_dir

    src = s.root / "map"
    src.mkdir()
    (src / "index.md").write_text("# map\n", encoding="utf-8")
    got = publish_dir(src, str(s.context), project=SimpleNamespace(name="myapp"),
                      subpath=Path(".okf/repos/myapp"), message="chore(okf): a map", what="a map")
    # A REFUSAL IS A FAILED PUBLICATION, NEVER A RAISE: the outcome is a word, and the cause is
    # in the log
    assert got == (FAILED if s.refused else PUBLISHED), (got, s.log())
    return ""


def _a_reachability_probe(s) -> str:
    from beeverforge import credentials
    from beeverforge.adapters.forge import registry
    from beeverforge.product import onboard

    s.mp.setattr(registry, "clone_url_for", lambda project, repo, token=None: str(s.context))
    s.mp.setattr(onboard, "_context_token", lambda project: None)
    s.mp.setattr(credentials, "forge_token_for", lambda project: None)
    s.mp.setattr(credentials, "deployment_forge_token", lambda project: None)
    ok, why = onboard.context_reachability(SimpleNamespace(name="myapp"), "ctx")
    assert ok or s.refused, why
    return why


CALLS = {"authoring": _a_fact, "boxed_job": _the_boxs_clone,
         "capabilities": _a_confirmed_capability, "importing": _an_import,
         "before_code": _a_first_source, "onboarding": _the_products_context,
         "seeded": _a_seeded_context, "propose_manifest": _a_proposal,
         "pipeline": _a_published_map, "reachability": _a_reachability_probe}


#: What each call site does to the person's repository, as git subcommands.
REACHES = {"authoring": {"clone", "push"}, "boxed_job": {"clone"},
           "capabilities": {"clone", "push"}, "importing": {"clone", "push"},
           "before_code": {"clone", "push"}, "onboarding": {"clone", "push"},
           "seeded": {"clone", "push"}, "propose_manifest": {"clone", "push"},
           "pipeline": {"clone", "push"}, "reachability": {"ls-remote"}}

#: The call sites that answer a person no sentence, whose refusal is said in the log alone: a map's
#: publication answers an outcome word. Every other call site says the cause and the remedy in the
#: sentence it answers, and that sentence alone is read: the product role's `_git` also logs every
#: refusal whole, so a check of the log would pass over a sentence that says nothing.
SAID_IN_THE_LOG = {"pipeline"}


def _reaching(scene) -> list:
    """The git calls that read or write the person's repository: those that run in it, and every
    clone, fetch, ls-remote, pull or push, which these call sites make of nothing else (a push to
    `origin` names no path)."""
    from beeverforge import gitpin

    return [c for c in scene.calls if c.argv[:1] == ["git"] and (
        (c in made._about_the_owned(scene) and gitpin.subcommand(c.argv[1:]) != "remote")
        or gitpin.subcommand(c.argv[1:]) in ("clone", "fetch", "ls-remote", "push", "pull"))]


def _served(scene) -> list:
    return [c for c in _reaching(scene) if c.how.get("user") == UID or made._options(c)]


@pytest.mark.parametrize("name", sorted(CALLS))
def test_each_call_is_served_by_the_owner(scene, monkeypatch, name):
    from beeverforge import gitpin

    made._root_and_the_owner(scene, monkeypatch)
    scene.context, scene.refused = scene.bare, False

    CALLS[name](scene)

    assert [c.argv for c in _reaching(scene) if c not in _served(scene)] == []
    done = {gitpin.subcommand(c.argv[1:]) for c in _served(scene)}
    assert REACHES[name] <= done, f"the call never did {REACHES[name] - done}: it proves nothing"


@pytest.mark.parametrize("name", sorted(CALLS))
def test_each_call_says_why_when_git_refuses_the_owner(scene, monkeypatch, caplog, name):
    made._root_and_the_owner(scene, monkeypatch, git_dirs=(0, 0))
    scene.context, scene.refused = scene.repo, True
    caplog.set_level(logging.INFO)

    said = CALLS[name](scene)

    read = caplog.text if name in SAID_IN_THE_LOG else said
    assert "two owners" in read and "chown -R" in read, read
    assert made._about_the_owned(scene) == []


def test_a_history_clone_of_the_owners_repository_asks_for_no_partial_clone(scene, monkeypatch):
    """A partial clone's blobs are fetched later from `origin`, by whoever reads the clone, and
    that is root: so a repository served by its owner is cloned whole."""
    from beeverforge.onboarding.propose_manifest import clone_for_proposal

    made._root_and_the_owner(scene, monkeypatch)

    checkout, why = clone_for_proposal(clone_url=str(scene.repo), history=True)

    assert checkout is not None, why
    clones = [c.argv for c in scene.calls if c.argv[:1] == ["git"] and "clone" in c.argv]
    assert clones and not [w for argv in clones for w in argv if w.startswith("--filter")]
    assert not [w for argv in clones for w in argv if w == "--depth"]


def test_a_call_that_names_its_own_served_side_or_no_local_path_is_left_alone(
        scene, monkeypatch):
    from beeverforge import gitowner

    made._root_and_the_owner(scene, monkeypatch)
    own = ["clone", "--upload-pack=x", "--", str(scene.repo), "/tmp/there"]
    remote = ["clone", "--", "https://example.invalid/a.git", "/tmp/there"]
    local_add = ["add", "--", str(scene.repo)]
    for args in (own, remote, local_add, ["status"]):
        with gitowner.serving(args) as served:
            assert served == args
    with gitowner.serving(["push", "--", "origin", "HEAD:main"], str(scene.repo)) as served:
        assert served[:2] == ["push", served[1]] and served[1].startswith("--receive-pack=")
        assert served[2:] == ["--", "origin", "HEAD:main"]
    with gitowner.serving(["-c", "a=b", "clone", "--", str(scene.repo), "x"]) as served:
        assert served[:3] == ["-c", "a=b", "clone"] and served[3].startswith("--upload-pack=")


def test_the_preview_adapters_docstring_names_the_git_call_that_skips_host():
    from beeverforge.adapters.preview import compose

    assert "_owners_read" in (compose.__doc__ or "")


def test_a_refused_push_of_a_proposal_says_why(scene, monkeypatch):
    """The clone was made elsewhere, so the push is the first call that reaches the repository."""
    from beeverforge.onboarding.propose_manifest import propose

    made._root_and_the_owner(scene, monkeypatch, git_dirs=(0, 0))
    checkout = scene.root / "elsewhere"
    made._RUN(["git", "clone", "-q", str(scene.cache), str(checkout)], check=True)
    (checkout / "beeverforge.yaml").write_text("project: myapp\n", encoding="utf-8")

    got = propose(checkout=checkout, manifest_path="beeverforge.yaml", repo="ctx",
                  clone_url=str(scene.repo), base="main", forge=_Forge(), project_name="myapp")

    assert not got.ok
    assert "two owners" in got.detail and "chown -R" in got.detail, got.detail
