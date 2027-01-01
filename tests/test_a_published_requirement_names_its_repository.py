"""A published requirement says which context repository it was read from.

A copy of the publication could not be told apart from one read of another repository, and a
requirement that read the same in both was never published again after the project's context
repository changed, because the state's hash for it had not moved.

Real git repositories read through the product's loader and a real local board; only the address
each repository answers at is made up.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from beeverforge.observability import publication
from beeverforge.observability import requirements_publication as rp
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.test_requirements_are_published import NAME, Clock, Sink, _file, _requirement

git_bed = the_git_bed.git_bed

FIRST, SECOND = "acme/docs", "acme/new-docs"
AT_FIRST, AT_SECOND = "forge.example/acme/docs", "forge.example/acme/new-docs"


def _url(repo: str) -> str:
    return f"https://ana:s3cr3t-token@forge.example/{repo}.git?access_token=qu3ry"


def _context(git_bed, at: Path, numbers: list[int]) -> Path:
    seed = at / "seed"
    (seed / ".beeverforge").mkdir(parents=True)
    (seed / ".beeverforge" / "product.yaml").write_text(
        f"product: {NAME}\nsources: [{NAME}]\n", encoding="utf-8")
    (seed / "requirements").mkdir()
    for n in numbers:
        title = f"Rule {n}"
        (seed / _file(n, title)).write_text(_requirement(n, title), encoding="utf-8")
    return the_git_bed.a_bare_origin(git_bed, seed, at / "origin")


@pytest.fixture
def world(tmp_path, monkeypatch, git_bed):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    (tmp_path / "repo").mkdir()
    origins = {_url(FIRST): _context(git_bed, tmp_path / "first", [7, 8]),
               _url(SECOND): _context(git_bed, tmp_path / "second", [7, 9])}
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None:
                        _url(repo) if repo in (FIRST, SECOND) else repo)
    sync = RepoCache.sync
    monkeypatch.setattr(RepoCache, "sync", lambda self, key, url, branch="":
                        sync(self, key, str(origins.get(url, url)), branch))

    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name=NAME, repo_path=str(tmp_path / "repo"), language="en",
                         tracker=ProviderRef(kind="local", repo=NAME, options={}),
                         product=ProductConfig(docs_repo=FIRST, admins=["ana"])))
    project = registry.get(NAME)
    LocalBoardSetup().create(project=project, owner="", title=NAME, token=None)
    return {"project": project, "sink": Sink(), "clock": Clock()}


def _publish(world) -> list:
    """One round, and the publications it added."""
    before = len(world["sink"].given)
    rp.publish_project(world["project"], sink=world["sink"], clock=world["clock"])
    return world["sink"].given[before:]


def _rows(pubs: list) -> dict[str, dict]:
    return {row.key: row.body for pub in pubs for row in pub.rows}


def _state(world) -> Path:
    from beeverforge.paths import project_memory_dir

    return project_memory_dir(world["project"]) / "requirements.json"


def test_every_row_and_the_header_name_the_repository_and_never_a_credential(world):
    (pub,) = _publish(world)

    assert pub.meta["source"] == AT_FIRST
    assert {key: body["source"] for key, body in _rows([pub]).items()} == {
        "7": AT_FIRST, "8": AT_FIRST}
    said = pub.model_dump_json() + _state(world).read_text()
    assert not [secret for secret in ("s3cr3t", "qu3ry", "ana:") if secret in said]


def test_after_a_change_of_repository_a_requirement_that_reads_the_same_is_published_again(world):
    _publish(world)
    world["project"].product.docs_repo = SECOND

    (pub,) = _publish(world)

    rows = _rows([pub])
    assert sorted(rows) == ["7", "8", "9"]
    assert rows["7"]["source"] == rows["9"]["source"] == pub.meta["source"] == AT_SECOND
    assert rows["8"] == {"number": 8, "removed": True, "source": AT_SECOND}
    assert _publish(world) == []


def test_a_repository_changed_while_a_round_reads_does_not_rename_what_was_read(
        world, monkeypatch):
    from beeverforge.product import filed

    real = filed.filed_by_requirement

    def changed_meanwhile(project):
        project.product.docs_repo = SECOND
        return real(project)

    monkeypatch.setattr(filed, "filed_by_requirement", changed_meanwhile)

    (pub,) = _publish(world)

    assert pub.meta["source"] == AT_FIRST
    assert {body["source"] for body in _rows([pub]).values()} == {AT_FIRST}


def test_a_publication_with_no_rows_still_names_the_repository(world, monkeypatch):
    _publish(world)
    monkeypatch.setattr(RepoCache, "sync", lambda *a, **kw: None)

    (pub,) = _publish(world)

    assert pub.unreadable and pub.rows == []
    assert pub.meta == {"source": AT_FIRST}


def test_the_state_of_the_previous_release_loads_and_everything_is_published_once_more(world):
    (now,) = _publish(world)
    # the shape written before rows named their source: the same bodies without the field
    old = {key: {k: v for k, v in body.items() if k != "source"}
           for key, body in _rows([now]).items()}
    old["3"] = {"number": 3, "removed": True}
    _state(world).write_text(json.dumps({
        "hashes": {key: publication.content_hash(body) for key, body in old.items()},
        "header": publication.content_hash({"readable": True, "accepted": 2, "observed": 0}),
        "last_read": "2026-12-01T09:00:00+00:00"}, sort_keys=True))

    def bounded_round(rows_in_time: int):
        left = iter([True] * (rows_in_time + 1))
        before = len(world["sink"].given)
        rp.publish_round(NAME, read=lambda: rp._read_snapshot(world["project"]),
                         sink=world["sink"], state_path=_state(world), clock=world["clock"],
                         time_left=lambda: next(left, False))
        return sorted(_rows(world["sink"].given[before:]))

    assert bounded_round(1) == ["7"]
    assert bounded_round(2) == ["3", "8"]
    assert bounded_round(2) == []


def test_a_project_with_no_context_repository_is_given_no_source(world):
    world["project"].product.docs_repo = ""

    (pub,) = _publish(world)

    assert pub.unreadable and pub.rows == [] and pub.meta == {}


@pytest.mark.parametrize("url, address", [
    ("https://x-access-token:t0k@Forge.Example/acme/docs.git", "forge.example/acme/docs"),
    ("https://user@forge.example:8443/org/proj/_git/docs?token=t0k#L1",
     "forge.example:8443/org/proj/_git/docs"),
    ("ssh://git:t0k@forge.example/acme/docs.git/", "forge.example/acme/docs"),
    ("git@forge.example:acme/docs.git", "forge.example/acme/docs"),
    ("/srv/context/docs.git", "/srv/context/docs.git"),
    ("https://user:t0/k@forge.example/acme/docs", ""),
    ("https://user:t0?k@forge.example/acme/docs", ""),
    ("https://user:t0#k@forge.example/acme/docs", ""),
    # a password typed without its scheme is not a path, and an address git could not read is none
    ("someone:t0k@forge.example/acme/docs.git", ""),
    ("someone:t0k@forge.example:acme/docs.git", ""),
    ("someone:t0@k@forge.example:acme/docs.git", ""),
    ("/srv/cont@xt/docs.git", ""),
    ("https://user:t0[k@forge.example/acme/docs", ""),
])
def test_an_address_keeps_the_host_and_the_repository_and_nothing_secret(url, address):
    from beeverforge.adapters.forge.base import address_of

    assert address_of(url) == address
