"""A project's `pickup_priority` is read and set through the action catalogue, and reported.

The setting lives in the registry beside the project's other settings, and is changed the way they
are: one row, `pickup_priority`, the administrator's (an installation row), audited by `perform`
like every other. It answers the list in force. The project's read model (`/api/projects`) and
`doctor` both say it, so whoever wonders why a card jumped the queue can find the reason.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from beeverforge import actions

ADMIN = actions.Actor(id="rob", via="panel", admin=True)


@pytest.fixture
def held(tmp_path, monkeypatch):
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry

    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    ProjectRegistry().add(Project(name="acme", repo_path="https://github.com/o/r.git"))
    return path


def _act(by=ADMIN, **params):
    params.setdefault("project", "acme")
    return asyncio.run(actions.perform("pickup_priority", by=by, **params))


def _held():
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get("acme").pickup_priority


def test_a_project_has_no_priority_by_default(held):
    assert _held() == []


def test_set_writes_the_list_in_order_and_answers_it(held):
    out = _act(labels=["urgent", "bug"])

    assert out.ok, out
    assert _held() == ["urgent", "bug"]
    assert out.data["project"] == "acme"
    assert out.data["pickup_priority"] == ["urgent", "bug"]


def test_asked_without_labels_it_answers_the_list_and_changes_nothing(held):
    _act(labels=["urgent"])
    before = held.read_bytes()

    out = _act()

    assert out.ok and out.data["pickup_priority"] == ["urgent"], out
    assert held.read_bytes() == before


def test_an_empty_list_clears_it(held):
    _act(labels=["urgent"])

    out = _act(labels=[])

    assert out.ok and out.data["pickup_priority"] == [], out
    assert _held() == []


def test_labels_are_trimmed_and_a_repeat_in_another_case_is_dropped(held):
    out = _act(labels=["  urgent ", "", "Bug", "URGENT", "bug"])

    assert out.data["pickup_priority"] == ["urgent", "Bug"], out
    assert _held() == ["urgent", "Bug"]


def test_a_comma_separated_string_is_the_shells_spelling_of_the_same_list(held):
    out = _act(labels="urgent, bug")

    assert out.ok and _held() == ["urgent", "bug"], out


def test_a_label_that_is_not_text_is_refused_and_nothing_is_written(held):
    before = held.read_bytes()

    out = _act(labels=["urgent", 3])

    assert out.code == actions.INVALID, out
    assert held.read_bytes() == before


def test_an_unknown_project_is_refused_with_the_roster(held):
    out = _act(project="acmee", labels=["urgent"])

    assert out.code == actions.NOT_FOUND and "acme" in out.message, out


def test_it_is_the_administrators_row(held):
    from beeverforge.actions import catalog

    spec = catalog.CATALOG["pickup_priority"]
    assert spec.installation and spec.needs_admin
    assert spec.required == ("project",) and spec.optional == ("labels",)

    out = _act(by=actions.Actor(id="eve", via="panel", admin=False), labels=["urgent"])
    assert out.code == actions.DENIED and _held() == [], out

    scoped = actions.Actor(id="bot", via="panel", admin=True, scopes=frozenset({"floor"}))
    out = _act(by=scoped, labels=["urgent"])
    assert out.code == actions.DENIED and _held() == [], out


def test_the_change_is_audited_with_who_asked_and_the_labels(held, caplog):
    with caplog.at_level(logging.INFO, logger="beeverforge.actions"):
        _act(labels=["urgent"])

    line = next(r.getMessage() for r in caplog.records if "action=pickup_priority" in
                r.getMessage())
    assert "by=" in line and "rob" in line and "urgent" in line, line


def test_the_shell_verb_runs_the_row(held):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    set_ = CliRunner().invoke(app, ["project", "pickup-priority", "acme", "urgent", "bug"])
    assert set_.exit_code == 0, set_.output
    assert _held() == ["urgent", "bug"]

    shown = CliRunner().invoke(app, ["project", "pickup-priority", "acme"])
    assert shown.exit_code == 0 and "urgent" in shown.output, shown.output
    assert _held() == ["urgent", "bug"]

    cleared = CliRunner().invoke(app, ["project", "pickup-priority", "acme", "--clear"])
    assert cleared.exit_code == 0, cleared.output
    assert _held() == []


def test_the_shell_verb_reads_a_comma_as_the_row_does(held):
    """The row reads `urgent,bug` as two labels, and so does the verb: a person who types the
    spelling the row's own help names must not store one label called `urgent,bug`."""
    from typer.testing import CliRunner

    from beeverforge.cli import app

    out = CliRunner().invoke(app, ["project", "pickup-priority", "acme", "urgent,bug", "chore"])

    assert out.exit_code == 0, out.output
    assert _held() == ["urgent", "bug", "chore"]


# ── it is reported ──────────────────────────────────────────────────────────────────────────────

def test_the_projects_read_model_carries_it(held, monkeypatch):
    from beeverforge.api import app as panel
    from beeverforge.api import read_models

    _act(labels=["urgent"])
    monkeypatch.setattr(panel, "_box_health", lambda p: None)

    rows = panel.list_projects()

    assert rows[0]["pickup_priority"] == ["urgent"], rows
    assert read_models.ProjectsRead.model_validate(rows).root[0].pickup_priority == ["urgent"]


def test_doctor_says_the_pickup_order_of_each_project(held):
    from beeverforge import doctor
    from beeverforge.registry import ProjectRegistry
    from tests.test_doctor_checks_the_product_link import _probes

    _act(labels=["urgent", "bug"])
    assert doctor.probes_for(ProjectRegistry().get("acme")).pickup_priority() == ["urgent", "bug"]

    report = doctor.diagnose(_probes(pickup_priority=lambda: ["urgent", "bug"]))
    document = doctor.as_document(report, project="acme")
    line = next(c for c in document["checks"] if c["id"] == "pickup_priority")
    assert line["result"] == "ok" and "urgent" in line["detail"] and "bug" in line["detail"]

    plain = doctor.as_document(doctor.diagnose(_probes(pickup_priority=lambda: [])),
                               project="acme")
    line = next(c for c in plain["checks"] if c["id"] == "pickup_priority")
    assert line["result"] == "ok" and "board order" in line["detail"], line
