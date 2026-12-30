"""What an onboarding's agent passes may cost is said and approved before the first one, and what
they did cost is said at the end (#215).

Real here: the command line, the API's door, the registry, the metrics store on disk the estimate
is read from, the backfill and the run's record. The agent and the forge are stood in for: no model
was asked.
"""

from __future__ import annotations

import asyncio
import json

import pytest
import test_the_backfill_is_metered as metered
import test_the_backfill_reads_every_source as sources
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.cli import app
from beeverforge.onboarding import firstrun, job
from beeverforge.onboarding import onboard as ob
from beeverforge.onboarding.spend import BACKFILL_ROLE, expected

wired = sources.wired
sink = metered.sink
REPOS = ["acme/api", "acme/web"]


@pytest.fixture(autouse=True)
def registered(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    project = sources._project()
    other = project.model_copy(update={"name": "other"})
    (tmp_path / "registry.yaml").write_text(json.dumps({"projects": {
        p.name: p.model_dump(mode="json", exclude_none=True) for p in (project, other)}}))
    return project


@pytest.fixture
def on_record(monkeypatch):
    """What this deployment recorded, `{project: [(role, cost)]}`; a None instead of the rows is a
    store that cannot be read."""
    rows: dict[str, list | None] = {}
    monkeypatch.setattr(firstrun, "runs_on_record", lambda name: (
        None if rows.get(name, []) is None
        else [{"role": role, "cost_usd": cost} for role, cost in rows.get(name, [])]))
    return rows


# ── the estimate ────────────────────────────────────────────────────────────────────────────────

def test_the_range_is_what_this_project_s_backfill_passes_did_cost(registered, on_record):
    on_record["other"] = [(BACKFILL_ROLE, 90.0)]
    on_record[registered.name] = [(BACKFILL_ROLE, 0.5), (BACKFILL_ROLE, 2.0),
                                  (BACKFILL_ROLE, None), ("executor", 40.0)]

    costs = expected(registered, REPOS)

    assert (costs.passes, costs.usd_low, costs.usd_high) == (12, 1.0, 24.0)
    assert costs.sentence().startswith("up to 12 agent passes, US$ 1.00 to 24.00 (")
    assert f"measured from the 2 this deployment recorded for {registered.name}" in costs.basis
    assert "unless its own manifest asks for another number" in costs.basis


def test_a_first_onboarding_is_measured_by_the_other_projects(registered, on_record):
    on_record["other"] = [(BACKFILL_ROLE, 0.25)]

    costs = expected(registered, REPOS)

    assert (costs.usd_low, costs.usd_high) == (0.5, 3.0) and "its other projects" in costs.basis


@pytest.mark.parametrize("rows,why", [
    ([(BACKFILL_ROLE, None)], "no backfill pass with a cost is on record here yet"),
    (None, "records of cost could not be read")])
def test_a_cost_nobody_can_tell_is_said_unknown_and_never_free(registered, on_record, rows, why):
    on_record[registered.name] = rows

    said = expected(registered, REPOS).sentence()

    assert "12 agent passes, cost unknown" in said and why in said and "US$" not in said


def test_the_records_are_read_from_the_store_this_deployment_writes(
        registered, monkeypatch, tmp_path):
    """The same row a pass leaves, through the same sink, and back."""
    from beeverforge.onboarding.spend import Spend

    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    Spend(registered.name, "acme/api").note(metered.RESULT)

    assert expected(registered, REPOS).usd_low == 1.0


# ── the consent ─────────────────────────────────────────────────────────────────────────────────

def test_without_the_yes_the_repositories_and_the_cost_are_said_and_nothing_starts(
        registered, on_record, monkeypatch):
    on_record[registered.name] = [(BACKFILL_ROLE, 0.5)]
    monkeypatch.setattr(ob, "onboard_the_product", lambda *a, **k: pytest.fail("it started"))

    out = CliRunner().invoke(app, ["onboard", registered.name, "--source", "acme/web"])

    assert out.exit_code == 2
    assert "pull request on: acme/api, acme/web" in out.output
    assert "The agent passes: up to 12 agent passes, US$ 1.00 to 6.00" in out.output
    assert "re-run with --yes to approve both" in out.output


def test_the_yes_a_script_gives_approves_both_as_it_did(registered, on_record, monkeypatch):
    asked: list[dict] = []
    monkeypatch.setattr(ob, "onboard_the_product", lambda _project, **kw: asked.append(kw) or {
        "project": registered.name, "run": "r1", "ok": True, "changed": False, "proposed": False,
        "repos": [], "context": None, "detail": "onboarded",
        "spend": {"passes": 3, "priced": 3, "cost_usd": 1.5}})

    out = CliRunner().invoke(app, ["onboard", registered.name, "--yes"])

    assert out.exit_code == 0 and asked[0]["approved_by"], out.output
    assert "in total: 3 agent passes, US$ 1.50" in out.output


def test_a_screen_asks_for_the_estimate_and_nothing_starts(registered, on_record, monkeypatch):
    from beeverforge.api.app import app as api

    on_record[registered.name] = [(BACKFILL_ROLE, 0.5)]
    monkeypatch.setattr("beeverforge.actions.catalog._connected",
                        lambda: pytest.fail("the engine was asked to start it"))

    said = TestClient(api).post("/api/act/onboard", json={"params": {
        "project": registered.name, "sources": ["acme/web"], "estimate": True}}).json()

    assert said["data"]["state"] == "estimated" and said["data"]["repositories"] == REPOS
    assert said["data"]["expected"]["usd_high"] == 6.0 and "Nothing was started" in said["message"]


def test_a_word_that_is_not_true_or_false_never_starts_the_spending(registered, monkeypatch):
    monkeypatch.setattr(ob, "onboard_the_product", lambda *a, **k: pytest.fail("it started"))
    shell = actions.Actor(id="ops", display="ops", via="cli", admin=True)

    with ob.in_this_shell(lambda *_a: None):
        out = asyncio.run(actions.perform("onboard", by=shell, project=registered.name,
                                          estimate="true"))

    assert not out.ok and "takes estimate as true or false" in out.message, out.message


# ── the run ─────────────────────────────────────────────────────────────────────────────────────

class _Agent(metered._Agent):
    """Reads the run's record as the first pass starts."""

    first: dict | None = None

    def ask(self, **kw):
        self.first = self.first or job.read_record(sources._project())
        return super().ask(**kw)


def _run(monkeypatch, agent, **over) -> tuple[dict, list[str]]:
    metered._harness_present(monkeypatch, agent)
    monkeypatch.setattr(ob, "onboard_source_repo", lambda _project, repo, **_kw: ob.RepoOutcome(
        repo=repo, ok=True, proof="proven"))
    told: list[str] = []
    with ob.in_this_shell(lambda _kind, text: told.append(text)):
        document = ob.onboard_the_product(sources._project(), **{
            "repos": REPOS, "create_context": lambda _name: None, "approved_by": "ana", **over})
    return document, told


def test_the_estimate_and_who_approved_it_are_on_record_before_the_first_pass(
        wired, sink, on_record, monkeypatch):
    on_record["dsk"] = [(BACKFILL_ROLE, 0.5)]
    agent = _Agent()

    _, told = _run(monkeypatch, agent)

    assert agent.first["expected"]["approved_by"] == "ana"
    assert agent.first["expected"]["usd_high"] == 6.0 and agent.first["spend"]["passes"] == 0
    assert told[0].startswith("the agent passes: up to 12 agent passes, US$ 1.00 to 6.00")


def test_the_total_is_said_at_the_end(wired, sink, on_record, monkeypatch):
    agent = _Agent()

    document, _ = _run(monkeypatch, agent)

    made = len(agent.prompts)
    assert document["spend"] == {"passes": made, "priced": made, "cost_usd": 0.5 * made}
    assert f"({made} agent passes, US$ {0.5 * made:.2f} in total)" in document["detail"]
    said = job.lines(job.read_record(sources._project()))
    assert said[-1].startswith("  expected before the first: up to 12 agent passes")


def test_an_onboarding_that_leaves_the_context_for_later_expects_no_pass(
        registered, on_record, monkeypatch):
    document, told = _run(monkeypatch, _Agent(), skip_context=True)

    assert told[0].startswith("the agent passes: no agent pass, because the context repository")
    assert "agent pass" not in document["detail"]
