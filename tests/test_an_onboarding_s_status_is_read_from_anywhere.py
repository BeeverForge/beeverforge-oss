"""How an onboarding stands is read from any terminal and from the panel, while it runs and after it
is gone: `onboard status` and the `onboard_status` row (#215).

Real here: the command line, the API's door, the registry, the record and its lock, and the
repository that is onboarded. The forge and the box's proof are stood in for.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import click
import pytest
import test_onboard_proposes_a_measured_setup as measured
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.cli import app
from beeverforge.onboarding import job
from beeverforge.onboarding import onboard as ob
from beeverforge.util.filelock import FileLock

wired = measured.wired


@pytest.fixture(autouse=True)
def registered(monkeypatch, tmp_path):
    """The project of the record, as this deployment's registry holds it."""
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    project = measured._project()
    (tmp_path / "registry.yaml").write_text(json.dumps({"projects": {
        project.name: project.model_dump(mode="json", exclude_none=True)}}))
    return project


def _status(*args: str):
    return CliRunner().invoke(app, ["onboard", "status", *args])


def _from_the_panel(**params) -> dict:
    from beeverforge.api.app import app as api

    answered = TestClient(api).post("/api/act/onboard_status", json={"params": params})
    assert answered.status_code == 200, answered.text
    return answered.json()["data"]["onboarding"]


def _job(project, run: str = "r1", **over) -> job.Job:
    return job.Job(project, run, **{
        "repos": ["acme/api", "acme/web"], "steps": ob.STEPS, "context": True, **over})


# ── while it runs ───────────────────────────────────────────────────────────────────────────────

def test_the_panel_and_the_verb_read_a_run_while_it_goes_on(
        wired, registered, monkeypatch, tmp_path):
    """Asked in the middle of the first repository's proof, by the panel and by a terminal."""
    wired[0].update({r: measured._origin(tmp_path, r.split("/")[1])
                     for r in ("acme/api", "acme/web")})
    seen: list[tuple[dict, str]] = []
    prove = ob._prove_in_box

    def proving(*a, **kw):
        seen.append((_from_the_panel(project=registered.name), _status(registered.name).output))
        return prove(*a, **kw)

    monkeypatch.setattr(ob, "_prove_in_box", proving)
    ob.onboard_the_product(registered, repos=["acme/api", "acme/web"], skip_context=True,
                           create_context=lambda _name: None)

    read, printed = seen[0]
    assert read["state"] == "running" and read["elapsed_s"] >= 0
    assert [r["state"] for r in read["repos"]] == ["running", "waiting"]
    first, api, web = printed.splitlines()[:3]
    assert "is running, 0 min so far, 0 of 2 repositories ended" in first
    assert first.endswith("Now: acme/api: proving the box on its own manifest")
    assert api.split() == ["acme/api", "running", "proof"] and web.split() == [
        "acme/web", "waiting"]


def test_the_context_and_the_spend_so_far_are_said(registered):
    with _job(registered).running() as run:
        run.ended("acme/api", ok=True, steps=[], pr="https://forge/1")
        run.context(state=job.RUNNING)
        run.spent(0.5)
        run.spent(None)
        said = _status(registered.name).output.splitlines()

    assert "1 of 2 repositories ended" in said[0]
    assert said[1].split() == ["acme/api", "done", "https://forge/1"]
    assert said[3].split()[-2:] == ["(context)", "running"], said
    assert said[4].strip() == "2 agent passes, US$ 0.50 for the 1 that reported a cost"


# ── after it ────────────────────────────────────────────────────────────────────────────────────

def test_a_repository_that_failed_says_at_which_step_and_why(registered):
    with _job(registered, context=False).running() as run:
        run.ended("acme/api", ok=False, steps=[
            {"step": "read", "state": "failed", "said": "no such repository"},
            {"step": "manifest", "state": "skipped", "said": ""}])
        run.end(job.FAILED, "acme/api was not onboarded")

    out = _status(registered.name)

    assert out.exit_code == 0, "the question was answered"
    assert "failed, after 0 min: acme/api was not onboarded" in out.output.splitlines()[0]
    assert out.output.splitlines()[1].endswith("failed   read: no such repository"), out.output


def test_how_long_a_run_took_is_its_own_and_not_the_time_since(registered):
    with _job(registered).running() as run:
        run.said["started"] = "2026-01-02T03:00:00+00:00"
        run.end(job.DONE, "onboarded")
        run.said["ended"] = "2026-01-02T07:05:30+00:00"
        run._write()

    assert _from_the_panel(project=registered.name)["elapsed_s"] == 4 * 3600 + 5 * 60 + 30
    assert "is done, after 4h 05m: onboarded" in _status(registered.name).output


def test_an_older_run_is_asked_for_by_its_id(registered):
    for run in ("r1", "r2"):
        with _job(registered, run).running() as one:
            one.end(job.DONE, f"this was {run}")

    assert "this was r2" in _status(registered.name).output
    assert "this was r1" in _status(registered.name, "r1").output
    unknown = _status(registered.name, "r9")
    assert unknown.exit_code == 2 and "no onboarding 'r9'" in unknown.output


def test_a_project_never_onboarded_is_an_answer_and_not_a_refusal(registered):
    out = _status(registered.name)

    assert out.exit_code == 0 and "no onboarding" in out.output and "on record" in out.output
    assert _from_the_panel(project=registered.name) is None


def test_a_record_written_before_the_passes_were_counted_is_read(registered):
    with _job(registered).running() as run:
        del run.said["spend"], run.said["expected"]
        run.end(job.DONE, "onboarded")

    read = _status(registered.name)

    assert read.exit_code == 0 and "acme/api" in read.output, (read.output, read.exception)
    assert "agent pass" not in read.output


def test_a_reader_who_cannot_open_the_lock_does_not_call_the_run_stopped(registered, monkeypatch):
    def refused(_self, *, timeout):
        raise PermissionError(13, "Permission denied")

    with _job(registered).running():
        with monkeypatch.context() as outside:
            outside.setattr(FileLock, "held_here", lambda _self: False)
            outside.setattr(FileLock, "acquire", refused)
            assert job.read_record(registered)["state"] == "running"


# ── who may ask, and the command it stands beside ───────────────────────────────────────────────

def test_reading_it_takes_no_authority_and_starts_nothing(registered, monkeypatch):
    monkeypatch.setattr(ob, "onboard_the_product", lambda *a, **k: pytest.fail("it ran"))
    reader = actions.Actor(id="ana", display="Ana", via="panel", admin=False)

    out = asyncio.run(actions.perform("onboard_status", by=reader, project=registered.name))

    assert out.ok, out.message
    assert asyncio.run(actions.perform("onboard", by=reader, project=registered.name)).ok is False


def test_the_reference_says_each_row_s_rules_in_its_own_paragraph():
    """Written into the middle of `onboard`'s, the paragraph said the read asks for no authority
    and then that it is for an admin."""
    reference = Path(__file__).resolve().parents[1] / "docs" / "reference" / "the-front-end-api.md"
    paragraphs = [" ".join(p.split()) for p in reference.read_text("utf-8").split("\n\n")]

    status, = [p for p in paragraphs if p.startswith("`onboard_status` (")]
    onboard, = [p for p in paragraphs if "`data.repos` holds each `{repo, ok, pr, existed" in p]

    assert "It asks for no authority" in status
    assert "for an admin" not in status and "no_code_yet" not in status, status
    assert onboard.endswith("The row is the floor's, for an admin."), onboard


def test_the_onboarding_itself_is_asked_for_as_it_was(registered, monkeypatch):
    """`status` is a word of the command only where a project's name would be, and first."""
    asked: list[str] = []
    monkeypatch.setattr("beeverforge.cli._get_project", lambda name: asked.append(name) or registered)
    monkeypatch.setattr(ob, "repositories", lambda *_a: [])

    for args in ([registered.name, "--yes"], ["--yes", registered.name], ["--yes", "status"]):
        assert "names no repository" in CliRunner().invoke(app, ["onboard", *args]).output

    assert asked == [registered.name, registered.name, "status"]
    # unstyled: where the terminal is said to have colours, the words are apart by their codes
    told = click.unstyle(CliRunner().invoke(app, ["onboard", "--help"]).output)
    assert "onboard status <project>" in " ".join(told.split())
