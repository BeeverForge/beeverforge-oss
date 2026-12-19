"""An onboarding that stopped goes on from what already has its pull request open: `--resume` skips
it, names it, and does not pay for the backfill twice (#215).

Real here: the repositories, their clones and pushes, the command line, the registry and the run's
record. The forge, the box's proof and the agent are stood in for: no model was asked.
"""

from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace

import pytest
import test_onboard_proposes_a_measured_setup as measured
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.cli import app
from beeverforge.contracts.product import ProductConfig
from beeverforge.onboarding import job
from beeverforge.onboarding import onboard as ob
from beeverforge.product.onboard import proposal_branch

wired = measured.wired
REPOS = ["acme/api", "acme/web"]
CONTEXT = "acme/dsk-context"


def _project():
    return measured._project().model_copy(update={"product": ProductConfig(docs_repo=CONTEXT)})


class _Forge:
    """The pull requests that are open, by repository and branch, and who was asked of them."""

    def __init__(self) -> None:
        self.open: dict[tuple[str, str], str] = {}
        self.state = "open"

    def pr_for_head(self, branch, *, repo):
        return self.open.get((repo, branch), "")

    def pr_status(self, *, pr, repo):
        return self.state


@pytest.fixture
def forge(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    (tmp_path / "registry.yaml").write_text(json.dumps({"projects": {
        "dsk": _project().model_copy(update={"name": "dsk"}).model_dump(
            mode="json", exclude_none=True)}}))
    made = _Forge()
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda *a, **kw: made)
    return made


@pytest.fixture
def ran(monkeypatch):
    """What was onboarded, and the sources each backfill read."""
    seen = SimpleNamespace(repos=[], backfills=[], records=[])

    def source(_project, repo, **_kw):
        seen.repos.append(repo)
        return ob.RepoOutcome(repo=repo, ok=True, proof="proven", pr=f"https://forge/{repo}/new")

    def context(_project, *, sources, records_folder=False, **_kw):
        seen.backfills.append(list(sources))
        seen.records.append(records_folder)
        return ob.ContextOutcome(docs_repo=CONTEXT, ok=True, pr="https://forge/ctx/new",
                                 changed=True, detail="proposed")

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    monkeypatch.setattr(ob, "onboard_product_context", context)
    return seen


def _onboard(**over) -> dict:
    return ob.onboard_the_product(_project(), **{
        "repos": REPOS, "create_context": lambda _name: None, "resume": True, **over})


# ── what is skipped ─────────────────────────────────────────────────────────────────────────────

def test_a_repository_whose_proposal_is_open_is_skipped_and_named(forge, ran):
    forge.open["acme/api", ob.PROPOSED_ON] = "https://forge/api/1"

    document = _onboard()

    assert ran.repos == ["acme/web"] and ran.backfills == [REPOS]
    assert document["skipped"] == ["acme/api"] and document["ok"]
    assert document["detail"].startswith(
        "onboarded 1 repository of dsk, and skipped what has its pull request open: acme/api")
    (api, web) = document["repos"]
    assert api["pr"] == "https://forge/api/1" and api["changed"] is False and web["changed"]
    assert {s["step"]: s["state"] for s in api["steps"]} == {
        "read": "skipped", "manifest": "skipped", "proof": "skipped", "map": "skipped",
        "pull_request": "already"}
    assert ran.records == [True], "the records folder its open manifest names was left out"


def test_the_backfill_is_not_paid_for_again_when_the_context_is_open(forge, ran):
    forge.open[CONTEXT, proposal_branch("dsk")] = "https://forge/ctx/1"

    document = _onboard()

    assert ran.backfills == [] and ran.repos == REPOS
    assert document["skipped"] == [CONTEXT]
    assert document["context"]["pr"] == "https://forge/ctx/1" and document["context"]["ok"]
    assert document["context"]["changed"] is False
    expected = job.read_record(_project())["expected"]
    assert expected["passes"] == 0 and "https://forge/ctx/1" in expected["said"]


def test_the_real_onboarding_s_own_proposal_is_the_one_found(wired, monkeypatch, tmp_path):
    """A run proposes, and the resumed one finds that pull request on the branch it was pushed to."""
    origins, forge, proved = wired
    origins["acme/api"] = measured._origin(tmp_path, "api")
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    given = {"repos": ["acme/api"], "skip_context": True, "create_context": lambda _name: None}
    first = ob.onboard_the_product(measured._project(), **given)
    url = first["repos"][0]["pr"]
    heads = [o["head"] for o in forge.opened]
    monkeypatch.setattr(forge, "pr_for_head", lambda branch, *, repo: (
        url if branch in heads else ""), raising=False)
    monkeypatch.setattr(forge, "pr_status", lambda *, pr, repo: "open", raising=False)
    monkeypatch.setattr(ob, "onboard_source_repo", lambda *a, **k: pytest.fail("it ran again"))

    again = ob.onboard_the_product(measured._project(), resume=True, **given)

    assert url and again["skipped"] == ["acme/api"] and again["repos"][0]["pr"] == url


def test_a_resumed_run_the_worker_gave_up_still_names_what_it_skipped(forge, ran, monkeypatch):
    forge.open["acme/api", ob.PROPOSED_ON] = "https://forge/api/1"
    gone = threading.Event()
    asked = forge.pr_for_head

    def pr_for_head(branch, *, repo):
        found = asked(branch, repo=repo)
        if found:
            gone.set()  # the worker gives the run up as its first repository is left alone
        return found

    monkeypatch.setattr(forge, "pr_for_head", pr_for_head)

    document = _onboard(abandoned=gone)

    assert document["ok"] is False and ran.repos == [], document["detail"]
    assert document["skipped"] == ["acme/api"], document


# ── what is not ─────────────────────────────────────────────────────────────────────────────────

def test_a_proposal_that_merged_is_not_open(forge, ran):
    forge.open["acme/api", ob.PROPOSED_ON] = "https://forge/api/1"
    forge.state = "merged"

    assert _onboard()["skipped"] == [] and ran.repos == REPOS


def test_a_second_onboarding_that_does_not_resume_runs_as_it_did(forge, ran):
    forge.open["acme/api", ob.PROPOSED_ON] = "https://forge/api/1"
    forge.open[CONTEXT, proposal_branch("dsk")] = "https://forge/ctx/1"

    document = _onboard(resume=False)

    assert ran.repos == REPOS and ran.backfills == [REPOS] and document["skipped"] == []


def test_a_forge_that_could_not_be_asked_skips_nothing(forge, ran, monkeypatch):
    def gone(*_a, **_kw):
        raise RuntimeError("HTTP 503")

    monkeypatch.setattr(forge, "pr_for_head", gone)

    assert _onboard()["skipped"] == [] and ran.repos == REPOS and ran.backfills == [REPOS]


# ── the doors ───────────────────────────────────────────────────────────────────────────────────

def test_the_command_resumes_and_prints_what_it_skipped(forge, ran):
    forge.open["acme/api", ob.PROPOSED_ON] = "https://forge/api/1"

    out = CliRunner().invoke(app, ["onboard", "dsk", "--source", "acme/web", "--resume", "--yes"])

    assert out.exit_code == 0 and ran.repos == ["acme/web"], out.output
    assert "skipped — its pull request is open: https://forge/api/1" in out.output


def test_the_command_that_asks_first_says_a_pull_request_that_is_open_is_left_alone(forge, ran):
    resumed = CliRunner().invoke(app, ["onboard", "dsk", "--resume"])
    plain = CliRunner().invoke(app, ["onboard", "dsk"])

    assert resumed.exit_code == 2 and plain.exit_code == 2, (resumed.output, plain.output)
    assert "not where one is already open: `--resume` leaves those alone" in resumed.output
    assert "already open" not in plain.output and ran.repos == []


def test_the_worker_is_told_to_resume(forge, ran, monkeypatch):
    from beeverforge.runtime.temporal.activities import _do_onboard

    started: list = []

    class _Engine:
        async def start_workflow(self, _name, arg, **_options):
            started.append(arg)

    async def connected():
        return _Engine(), None

    monkeypatch.setattr(catalog, "_connected", connected)
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True)
    out = asyncio.run(actions.perform("onboard", by=by, project="dsk", resume=True))
    forge.open["acme/api", ob.PROPOSED_ON] = "https://forge/api/1"

    assert out.ok and started[0].resume is True, out.message
    assert _do_onboard(started[0])["skipped"] == ["acme/api"]
    refused = asyncio.run(actions.perform("onboard", by=by, project="dsk", resume="yes"))
    assert not refused.ok and "takes resume as true or false" in refused.message


def test_a_run_that_stopped_says_how_to_go_on(forge, monkeypatch):
    with pytest.raises(KeyboardInterrupt):
        with job.Job(_project(), "r1", repos=REPOS, steps=ob.STEPS, context=True).running():
            raise KeyboardInterrupt
    path = job._folder(_project()) / "r1.json"
    said = json.loads(path.read_text())
    path.write_text(json.dumps({**said, "state": "running", "ended": ""}))

    assert "with `resume` to skip what has its pull request open" in job.read_record(_project())["detail"]
