"""Whoever builds a tracker to read or change a card hands it the project's credential: a worker
whose only credential is in its own variables has no login for the tracker to fall back on."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.lifecycle import started
from beeverforge.product import forget, shared_files
from beeverforge.runtime import endings
from beeverforge.runtime.temporal import activities

_BOT = "bot-token"


def _stamp(project):
    endings.stamp_for(project, "2", tracker=None, outcome="skipped", reason="not wanted")


def _start(project):
    started.started_by(project, "2")


def _edit(project):
    shared_files._edited(project, "2", by="ana", rewrite=lambda body: body, note="")


def _forget(project):
    with pytest.raises(RuntimeError):
        forget._closed_cards(SimpleNamespace(project=project))


def _launch(project):
    assert activities._tracker_for_the_card(project, "2") is None


@pytest.mark.parametrize("reader", [_stamp, _start, _edit, _forget, _launch],
                         ids=["ending", "start", "edit", "forget", "remote box"])
def test_the_tracker_is_built_with_the_projects_credential(reader, tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOT_TOKEN", _BOT)
    monkeypatch.setattr(activities, "_runner_view", lambda project, issue: (project, ""))
    built: list[str | None] = []

    def build(project, *, token=None, **_kw):
        built.append(token)
        raise RuntimeError("the tracker is not what this is about")

    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker", build)
    project = Project(name="demo", repo_path=str(tmp_path), language="en", tracker=ProviderRef(
        kind="github", repo="o/demo", options={}))

    reader(project)

    assert built == [_BOT]
