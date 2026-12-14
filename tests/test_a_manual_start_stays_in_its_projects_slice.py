"""A start by key cannot work a card another project's board owns."""

import asyncio

import pytest

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.project import Project, ProviderRef


@pytest.mark.parametrize("durable", [False, True])
@pytest.mark.parametrize("held", [False, None])
def test_a_start_refuses_an_outside_or_unreadable_slice(
    monkeypatch, tmp_path, durable, held
):
    from beeverforge import factory, paths
    from beeverforge.adapters import board as boards
    from beeverforge.adapters.tracker import registry

    project = Project(name="api", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="jira", repo="DAR",
                                          options={"scope_jql": 'labels = "api"'}))
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    monkeypatch.setattr(boards, "build_board", lambda *a, **kw: type(
        "Board", (), {"holds": lambda self, ref: held})())
    monkeypatch.setattr(registry, "build_tracker", lambda *a, **kw: pytest.fail(
        "the tracker must not be changed or read after the slice refused"))
    monkeypatch.setattr(factory, "resolve_box_image", lambda *a, **kw: "image")
    monkeypatch.setattr(paths, "project_log_dir", lambda p: tmp_path)
    launched = []

    async def connected():
        return None, None

    async def durable_start(*args, **kwargs):
        launched.append("durable")
        return catalog.done("started")

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_start_durable", durable_start)
    monkeypatch.setattr("subprocess.Popen", lambda *a, **kw: launched.append("local"))
    outcome = asyncio.run(catalog._start(
        project="api", issue="DAR-2", by=Actor(id="ana", display="Ana", via="panel"),
        sandbox="worktree", durable=durable))
    assert not outcome.ok
    assert launched == []
