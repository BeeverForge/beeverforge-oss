"""Each agent pass of an onboarding is said as it starts and as it ends, with its cost (#215).

The backfill's passes are the longest part of an onboarding and they said nothing while they ran: an
hour of silence that nothing told from a hung process. Real here: the repositories, their clones,
the survey, the backfill, the journal and the run's record. The agent and the forge are stood in
for: no model was asked.
"""

from __future__ import annotations

import json

import pytest
import test_the_backfill_is_metered as metered
import test_the_backfill_reads_every_source as sources

from beeverforge.onboarding import job
from beeverforge.onboarding import onboard as ob
from beeverforge.onboarding.spend import BACKFILL_ROLE, Pass, Spend, announced
from beeverforge.paths import events_file

wired = sources.wired
sink = metered.sink


class _Agent(metered._Agent):
    """Answers as the metered one does, and reads the run's record in the middle of each pass."""

    def __init__(self, result=metered.RESULT) -> None:
        super().__init__(result)
        self.read: list[dict] = []

    def ask(self, **kw):
        self.read.append(job.read_record(sources._project()))
        return super().ask(**kw)


def _onboarded(wired, monkeypatch, tmp_path, agent) -> tuple[dict, list[str], list[dict]]:
    """The run's document, what its terminal was told, and its journal's passes."""
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    metered._harness_present(monkeypatch, agent)
    monkeypatch.setattr(ob, "onboard_source_repo", lambda _project, repo, **_kw: ob.RepoOutcome(
        repo=repo, ok=True, proof="proven"))
    told: list[str] = []
    with ob.in_this_shell(lambda kind, text: told.append(f"{kind}: {text}")):
        document = ob.onboard_the_product(sources._project(), repos=["acme/api", "acme/web"],
                                          create_context=lambda _name: None)
    events = [json.loads(line) for line in
              events_file(sources._project(), ob.ONBOARDING).read_text().splitlines()]
    return document, told, [e["data"] for e in events if "agent_pass" in (e.get("data") or {})]


def test_a_pass_is_read_while_it_runs_and_its_cost_when_it_ends(wired, sink, monkeypatch, tmp_path):
    agent = _Agent()

    _, told, journaled = _onboarded(wired, monkeypatch, tmp_path, agent)

    assert agent.read[0]["doing"] == "acme/api: agent pass 1, the documents, started"
    assert "start: acme/api: agent pass 1, the documents, started" in told
    assert any(t.startswith("start: acme/api: agent pass 1, the documents, ended after ")
               and t.endswith("US$ 0.50") for t in told), told
    assert [(p["repo"], p["agent_pass"], p["state"], p["cost_usd"]) for p in journaled][:2] == [
        ("acme/api", 1, "started", None), ("acme/api", 1, "ended", 0.5)]
    assert {p["repo"] for p in journaled} == {"acme/api", "acme/web"}


def test_the_record_adds_up_what_every_pass_cost(wired, sink, monkeypatch, tmp_path):
    """As the run goes, and the same sum the metrics hold."""
    agent = _Agent()

    _onboarded(wired, monkeypatch, tmp_path, agent)

    spend = job.read_record(sources._project())["spend"]
    made = len(agent.prompts)
    assert made > 2 and spend == {"passes": made, "priced": made, "cost_usd": 0.5 * made}
    assert spend["cost_usd"] == sum(
        r.cost_usd for r in sink.rows if (r.kind, r.role) == ("agent_run", BACKFILL_ROLE))
    assert [r["spend"]["passes"] for r in agent.read] == list(range(made))


def test_a_concept_s_pass_is_said_as_one(wired, sink, monkeypatch, tmp_path):
    _, told, _ = _onboarded(wired, monkeypatch, tmp_path, _Agent())

    assert "start: acme/api: agent pass 2, a concept, started" in told, told


def test_a_pass_whose_cost_is_not_known_is_counted_and_not_priced(
        wired, sink, monkeypatch, tmp_path):
    agent = _Agent(metered.UNPRICED)

    _, told, _ = _onboarded(wired, monkeypatch, tmp_path, agent)

    assert job.read_record(sources._project())["spend"] == {
        "passes": len(agent.prompts), "priced": 0, "cost_usd": 0.0}
    assert any("ended after" in t and t.endswith("cost not reported") for t in told), told


def test_a_pass_that_raised_is_said_failed_and_not_left_started(sink):
    heard: list[Pass] = []

    def dies(_prompt):
        raise RuntimeError("the harness went away")

    with pytest.raises(RuntimeError):
        announced(dies, Spend("dsk", "acme/api"), "the documents", heard.append)("p")

    assert [p.state for p in heard] == ["started", "failed"]
