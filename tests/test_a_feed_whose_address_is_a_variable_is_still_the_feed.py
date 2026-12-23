"""A repository's `nuget.config` may give the private feed's address as a variable (`%NAME%`), set in
the box's image or the machine's environment: the feed is then the one that variable says, and the
commands the framework runs for the project are handed its credential like any other. Read as a
literal, it was no feed at all, and the restore of the box's proof was refused with no credential."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
import the_git_bed
from the_git_bed import a_repository_with_files

from beeverforge.adapters import azure_devops
from beeverforge.adapters.credential import package_feeds as pf
from beeverforge.adapters.sandbox import container, worktree
from beeverforge.adapters.sandbox.base import Workspace

git_bed = the_git_bed.git_bed

TOKEN = "eyJh.the-minted-token.sig"
FEED = "https://pkgs.dev.azure.com/acme/_packaging/Ledger/nuget/v3/index.json"
NAME = "NuGetPackageSourceCredentials_ledger"
IDENTITY = {"identity": "workload"}


def _repo(tmp_path: Path, address: str) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "nuget.config").write_text(
        '<configuration><packageSources><clear /><add key="nuget.org" '
        'value="https://api.nuget.org/v3/index.json" />'
        f'<add key="ledger" value="{address}" /></packageSources></configuration>')
    return root


@pytest.fixture(autouse=True)
def identity(monkeypatch):
    monkeypatch.setattr(azure_devops, "_workload_mint",
                        lambda client_id="": (TOKEN, time.time() + 3600))


def test_an_address_that_is_a_variable_is_the_address_it_holds(tmp_path):
    root = _repo(tmp_path, "%LEDGER_FEED_URL%")  # the one spelling NuGet itself expands

    assert [(f.name, f.url) for f in pf.feeds_of(root, {"LEDGER_FEED_URL": FEED})] == [
        ("ledger", FEED)]


def test_a_variable_nobody_set_or_one_set_to_another_service_is_no_private_feed(tmp_path):
    root = _repo(tmp_path, "%LEDGER_FEED_URL%")

    assert pf.feeds_of(root, {}) == [] and pf.feeds_of(root) == []
    assert pf.feeds_of(root, {"LEDGER_FEED_URL": "https://evil.example/index.json"}) == []


def test_the_worktree_box_reads_the_variable_in_the_machines_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_FEED_URL", FEED)
    root = _repo(tmp_path, "%LEDGER_FEED_URL%")
    box = worktree.WorktreeSandbox(root=tmp_path, feeds=pf.PackageFeeds(IDENTITY))

    with pf.handed_to(box):
        handed = pf.for_a_command(box, Workspace(path=root, branch="b", base_branch="main"))

    assert list(handed) == [NAME]


def test_the_container_box_reads_the_variable_in_its_image(tmp_path, monkeypatch):
    root = _repo(tmp_path, "%LEDGER_FEED_URL%")
    asked: list[list[str]] = []

    def host(cmd, timeout=120, env=None):
        asked.append(cmd)
        return 0, json.dumps(["PATH=/usr/bin", f"LEDGER_FEED_URL={FEED}"])

    monkeypatch.setattr(container, "_host", host)
    box = container.ContainerSandbox(image="img", feeds=pf.PackageFeeds(IDENTITY))

    with pf.handed_to(box):
        handed = pf.for_a_command(box, Workspace(path=Path("/workspace"), host_path=root,
                                                 branch="b", base_branch="main"))
        pf.for_a_command(box, Workspace(path=Path("/workspace"), host_path=root,
                                        branch="b", base_branch="main"))

    assert list(handed) == [NAME]
    assert len(asked) == 1 and asked[0][:3] == ["docker", "image", "inspect"], (
        "the image is asked once, not at every command")


def test_an_image_that_cannot_be_read_leaves_the_variable_unknown(tmp_path, monkeypatch):
    root = _repo(tmp_path, "%LEDGER_FEED_URL%")
    monkeypatch.setattr(container, "_host", lambda *a, **k: (1, "no such image"))
    box = container.ContainerSandbox(image="img", feeds=pf.PackageFeeds(IDENTITY))

    with pf.handed_to(box):
        assert pf.for_a_command(box, Workspace(path=Path("/workspace"), host_path=root,
                                               branch="b", base_branch="main")) == {}


def test_the_proof_of_the_box_asks_the_feed_the_variable_names(tmp_path, monkeypatch, git_bed):
    from beeverforge import box_prove
    from beeverforge.contracts import Manifest
    from beeverforge.contracts.project import Project, ProviderRef

    root = a_repository_with_files(git_bed, tmp_path / "ledger", {
        "nuget.config": '<configuration><packageSources><add key="ledger" '
                        'value="%LEDGER_FEED_URL%" /></packageSources></configuration>'})
    monkeypatch.setenv("LEDGER_FEED_URL", FEED)
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    where = ProviderRef(kind="github", repo="acme/ledger")
    project = Project(name="ledger", repo_path="/r", tracker=where, forge=where,
                      box={"feeds": IDENTITY})

    with box_prove.box_probes(project, "", repo_path=root, sandbox="worktree",
                              manifest=Manifest(validate={"test": "true"})) as live:
        ask = live.package_feeds()

    assert [(f.name, f.url) for f in ask.feeds] == [("ledger", FEED)]
