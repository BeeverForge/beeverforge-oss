"""Every door that starts a job writes the same thing on it (#1435, #1467).

The box axis is open to add-ons, and the workflow learns an add-on's box only from what the job
carries: the poll stamped it and the other three doors did not, so their jobs raised `unknown box`
in the workflow. And the panel's button stamped the image its OWN process resolved, where only the
worker is told `BEEVERFORGE_SANDBOX_IMAGE`: the card started in `beeverforge-python`.

The box is a stranger's installed row, read through the entry points; the engine is a fake that
keeps what it was handed.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio

import pytest

from beeverforge import actions, factory
from beeverforge.adapters.sandbox.registry import installed_box_traits
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal import starter
from beeverforge.runtime.temporal.io import JobParams, RunJobInput, StartJobsInput
from tests import stranger_addon
from tests.test_a_job_keeps_the_branch_prefix_it_started_with import poller  # noqa: F401
from tests.test_a_project_runs_only_as_many_cards_as_its_lane import button  # noqa: F401
from tests.test_a_projects_lane_is_its_own_and_nothing_bypasses_it import (  # noqa: F401
    command_line,
    start,
)
from tests.test_the_box_hands_its_outcomes_back import deployment  # noqa: F401

_RESOLVE = factory.resolve_box_image
_RESOLVED = act._resolved_image  # noqa: SLF001
_OF_THE_WORKER = "registry.example/sandbox:main"
_IMAGE = "BEEVERFORGE_SANDBOX_IMAGE"
_DOORS = ["poll", "button", "start", "command line"]


@pytest.fixture
def started(request, monkeypatch):
    """`started(door, box)`: one job started through `door` on `box`, as `(its params, its
    project)`. The doors' fixtures stub the image's resolver: the real one is put back."""

    def _the_real_resolver():
        monkeypatch.setattr(factory, "resolve_box_image", _RESOLVE)
        monkeypatch.setattr(starter, "resolve_box_image", _RESOLVE)
        monkeypatch.setattr(act, "_resolved_image", _RESOLVED)

    def _poll(box):
        fake = request.getfixturevalue("poller")
        _the_real_resolver()
        asyncio.run(act.start_jobs(StartJobsInput(project="acme", issues=["7"], sandbox=box)))
        return fake.engine.params[0], fake.project

    def _button(box):
        client = request.getfixturevalue("button")(["1"], [], "1")
        _the_real_resolver()
        asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="demo"))
        from beeverforge.registry import ProjectRegistry

        return client.launched[0][1], ProjectRegistry().get("demo")

    def _by_name(box):
        client = request.getfixturevalue("start")([], language="pt-BR")
        _the_real_resolver()
        asyncio.run(actions.perform("start", by=actions.SYSTEM, project="tar", issue="58",
                                    durable=True, sandbox=box))
        from beeverforge.registry import ProjectRegistry

        return client.launched[0][1], ProjectRegistry().get("tar")

    def _command_line(box):
        client = request.getfixturevalue("command_line")([], argv=["58", "--sandbox", box])
        _the_real_resolver()
        asyncio.run(starter.main())
        return client.launched[0][1], starter.ProjectRegistry().get("acme")

    def _start(door: str, box: str):
        monkeypatch.setenv("BEEVERFORGE_SANDBOX", box)
        return {"poll": _poll, "button": _button, "start": _by_name,
                "command line": _command_line}[door](box)

    return _start


@pytest.mark.parametrize("box", ["acme", "acme_cloud"])
@pytest.mark.parametrize("door", _DOORS)
def test_a_job_on_an_addons_box_carries_its_traits_and_the_language(
        door, box, started, tmp_path, monkeypatch):
    stranger_addon.installed(tmp_path / "addon", monkeypatch)

    params, project = started(door, box)

    assert isinstance(params, JobParams) and params.sandbox == box
    assert params.traits() == installed_box_traits(box)     # raised `unknown box` without it
    assert params.language == str(project.language or "")
    assert params.language or door == "button"      # its project declares none


@pytest.mark.parametrize("skips", [True, False])
@pytest.mark.parametrize("door", _DOORS)
def test_every_door_says_whether_the_deadline_ends_a_stopped_job(door, skips, started, monkeypatch):
    from beeverforge.contracts import tech_lead

    for where in (tech_lead, starter):
        monkeypatch.setattr(where, "deadline_skips", lambda project: skips)

    assert started(door, "container")[0].deadline_skips is skips


@pytest.mark.parametrize("door", _DOORS)
def test_every_door_runs_its_first_pass_in_the_workers_image(door, started, monkeypatch):
    """The panel and the command line are not told the image; the worker is."""
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")
    if door == "poll":
        monkeypatch.setenv(_IMAGE, _OF_THE_WORKER)     # this door IS the worker
    else:
        monkeypatch.delenv(_IMAGE, raising=False)
    params, project = started(door, "container")
    monkeypatch.setenv(_IMAGE, _OF_THE_WORKER)         # …and the pass runs on it

    ran_in = act._image_of_the_pass(project, RunJobInput(  # noqa: SLF001
        project=params.project, issue=params.issue, sandbox=params.sandbox, image=params.image))

    assert ran_in == _OF_THE_WORKER
    assert params.image == (_OF_THE_WORKER if door == "poll" else "")


def test_a_door_keeps_the_image_the_project_declares():
    from beeverforge.contracts.project import BoxConfig, Project, ProviderRef
    from beeverforge.runtime.temporal.stamp import image_the_registry_names

    project = Project(name="p", repo_path="/nowhere", box=BoxConfig(image="registry.example/own:7"),
                      tracker=ProviderRef(kind="local", repo="p"))
    assert image_the_registry_names(project) == "registry.example/own:7"
