"""A job that parks at its own merge says which pull request it parked on.

The workflow ends a job whose pull request a person merged or closed while it waited, at its next
pass — and it can read only a pull request it was told about. The rebase-conflict hold carried the
branch and not the pull request, so after a person merged it by hand a `resume` ran the whole job
again from `spec_validation`. Driven through `JobRunner._auto_merge` itself, with a box and a forge
that answer what the deployment's did.
"""

from __future__ import annotations

from types import MethodType, SimpleNamespace

import pytest

from beeverforge.contracts import JobState, RunResult, ValidationResult
from beeverforge.orchestrator.machine import JobRunner

PR = "https://github.com/acme/app/pull/12"


def _runner(rebase: str):
    def hold(ticket, owner, reason, state, **extra):
        return RunResult(ticket_id=ticket.id, state=state, note=reason, **extra)

    # THE REAL METHODS THE TWO HOLDS NOW LEAVE THROUGH, bound to a holder that carries what they
    # read: a box that cannot say its branch's commit (the conflict hold has nothing to undo), and
    # a manifest that allows no repair pass (the red-gate hold is reached with no pass made).
    runner = SimpleNamespace(
        sandbox=SimpleNamespace(rebase_onto_base=lambda **_k: rebase,
                                run=lambda **_k: (128, "")),
        forge=SimpleNamespace(push_remote=lambda: "origin"),
        manifest=SimpleNamespace(repair_max_attempts=0, effort_budget_turns=400,
                                 max_cost_usd=None),
        _hold=hold, _emit=lambda *a, **k: None, _set_state=lambda *a, **k: None,
        _in_the_gates_reach=lambda: (),
        _validate=lambda ws, ticket: (
            [], [ValidationResult(name="test", command="pytest", exit_code=1, passed=False,
                                  output_tail="1 failed")]),
        _reported_cost=lambda: None, _turns=0, project=None)
    for name in ("_onto_the_current_base", "_a_conflict_gets_a_builder_pass",
                 "_repair_a_rebase_that_validated_red", "_why_no_more_passes", "_head",
                 "_over_effort", "_over_cost_ceiling", "_unless_stopped", "_starts_over",
                 "_starts_over_with_its_merge_withdrawn", "_withdrew_the_merge",
                 "_the_question_about"):
        setattr(runner, name, MethodType(getattr(JobRunner, name), runner))
    return runner


@pytest.mark.parametrize("rebase", ["conflict", "rebased"])
def test_a_hold_after_the_rebase_names_the_pull_request(rebase):
    ticket = SimpleNamespace(id="10")
    held = JobRunner._auto_merge(_runner(rebase), ticket, None, PR, "main", "beeverforge/10",
                                 RunResult(ticket_id="10", state=JobState.PR_OPEN, pr_url=PR),
                                 None)
    assert held is not None and held.state == JobState.ON_HOLD, held
    assert held.pr_url == PR, f"the {rebase} hold does not say which pull request: {held.note}"


@pytest.mark.parametrize("pr", [PR, None])
def test_a_hold_that_names_its_pull_request_carries_what_follows_its_merge(pr):
    """Through the real `_hold`. A person may merge it while the job is held, and the card is then
    delivered by its watched deploy and its stages — never by the merge, because the hold forgot
    that the project declares any."""
    from beeverforge.contracts.manifest import PostMergeDeploy

    deploy = PostMergeDeploy(workflow="deploy.yml", env="dev")
    runner = SimpleNamespace(
        bot=SimpleNamespace(login=""), _say=lambda *a, **k: "said", _notify=lambda *a, **k: None,
        _say_on_ticket=lambda *a, **k: None, _set_state=lambda *a, **k: None,
        _the_outbox_carried=lambda ws: {}, _charged=lambda result: result,
        _the_job_tries_again=lambda *a, **k: False, _call_a_person=lambda *a, **k: None,
        manifest=SimpleNamespace(environments={"staging": object()}, post_merge_deploy=deploy))
    more = {"pr_url": pr} if pr else {}
    held = JobRunner._hold(runner, SimpleNamespace(id="10"), None, "a conflict",
                           JobState.ON_HOLD, **more)
    if pr:
        assert held.environments == ["staging"] and held.post_merge_deploy == deploy
    else:
        assert held.environments == [] and held.post_merge_deploy is None


@pytest.mark.parametrize(("said", "who"), [
    ('{"mergedBy": {"login": "hermes"}}', "hermes"),
    ('{"mergedBy": null}', ""),
    ("not json", ""),
])
def test_github_names_who_merged_a_pull_request(monkeypatch, said, who):
    """Who ended it is what the note on the card names; a forge that cannot say answers `""`."""
    import subprocess

    from beeverforge.adapters.forge.github import GitHubForge

    asked: list[list[str]] = []

    def gh(self, args, *a, **k):
        asked.append(args)
        return subprocess.CompletedProcess(["gh", *args], 0, said, "")

    monkeypatch.setattr(GitHubForge, "_gh", gh)
    assert GitHubForge("acme/app", token="t").pr_ended_by(pr=PR) == who
    assert asked and "mergedBy" in asked[0], asked


class _Rest:
    """The Azure DevOps REST client, answering the two pull-request routes by method and path."""

    def __init__(self, routes: dict[tuple[str, str], dict]):
        self.routes = routes
        self.calls: list[tuple[str, str]] = []

    def call(self, method, path, **_kw):
        self.calls.append((method, path))
        if (method, path) not in self.routes:
            raise AssertionError(f"an unrouted Azure DevOps route: {method} {path}")
        return self.routes[(method, path)]


@pytest.mark.parametrize(("data", "full", "who"), [
    ({"status": "completed", "closedBy": {"displayName": "Hermes F", "uniqueName": "h@x"}},
     {}, "Hermes F"),
    ({"status": "abandoned", "closedBy": {"uniqueName": "h@x"}}, {}, "h@x"),
    ({"status": "active", "closedBy": {"displayName": "Hermes F"}}, {}, ""),
    ({"status": "completed", "repository": {"id": "repo-id"}},
     {"closedBy": {"displayName": "Hermes F"}}, "Hermes F"),
    ({"status": "completed", "repository": {"id": "repo-id"}},
     {"autoCompleteSetBy": {"displayName": "Hermes F"}}, "Hermes F"),
])
def test_azure_devops_names_who_completed_or_abandoned_a_pull_request(data, full, who):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    routes = {("GET", "git/pullrequests/12"): data}
    if full:
        routes[("GET", "git/repositories/repo-id/pullrequests/12")] = full
    client = _Rest(routes)
    forge = AzureReposForge("r", organization="o", project="p", token="t")
    forge._client = lambda: client
    assert forge.pr_ended_by(pr="https://dev.azure.com/o/p/_git/r/pullrequest/12") == who
    if full:
        assert ("GET", "git/repositories/repo-id/pullrequests/12") in client.calls


@pytest.mark.parametrize(("login", "who", "mine"), [
    ("beever[bot]", "Beever[bot]", True),
    ("beever[bot]", "hermes", False),
    ("", "beever[bot]", None),
])
def test_the_activity_says_whether_the_factory_merged_it(monkeypatch, login, who, mine):
    """Whose account ended it is known only where the deployment names its bot's login."""
    import asyncio

    from temporalio.testing import ActivityEnvironment

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import MergeCheckInput

    monkeypatch.setenv("BEEVERFORGE_BOT_LOGIN", login)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda name: name))
    monkeypatch.setattr(acts, "_forge_for", lambda project: SimpleNamespace(
        pr_ended_by=lambda pr: who))
    said = asyncio.run(ActivityEnvironment().run(
        acts.pr_ended_by, MergeCheckInput(project="p", pr_url=PR)))
    assert said == {"who": who, "by_the_factory": mine}
