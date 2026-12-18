"""A red build on Azure DevOps can be run again before the card parks.

WHAT IT COST. The merge watch has two cheaper moves before it parks a card on a red blocking
check: a re-run before an agent is paid for, and a re-run after an agent pass that pushed nothing.
Both ask the forge row for `rerun_failed`, and only the GitHub row had one. On Azure DevOps the
answer was `None`, so nothing ran again: one test of 1,106 failed by chance, the builder judged it
chance on both repair attempts and pushed nothing, and both attempts were spent on the SAME failed
build until the card parked, holding the project's lane.

On this host a pull request's builds are branch-policy evaluations, and a failed one is run again
by re-queueing its evaluation (`PATCH policy/evaluations/{id}`, api-version 7.1-preview.1). Every
evaluation below is in Microsoft's documented `PolicyEvaluationRecord` shape.
"""

from __future__ import annotations

import logging
import uuid

import pytest

from beeverforge.adapters.azure_devops import AzureDevOpsError
from beeverforge.adapters.forge.azure_devops import POLICY_API_VERSION
from beeverforge.adapters.forge.base import Reran, RerunRefused, rerun_failed_of
from beeverforge.contracts import JobState
from beeverforge.contracts.checks import ASK, REPAIR, decide
from beeverforge.contracts.checks import read as read_checks
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import CiRepairInput
from tests import test_a_red_check_the_diff_does_not_touch_is_rerun_before_an_agent_is_paid as pre
from tests.test_the_forge_can_read_a_foreign_repository import ado_forge

on_the_worker = pre.on_the_worker

PROJECT_ID = "0d1f6c2e-3a54-4a0e-9a47-5b6f0c1e2d33"
REPO = {"id": "5e0a7e55-6a5e-4d1b-8a4b-3f7a4d1c9e21", "name": "example-repo",
        "project": {"id": PROJECT_ID, "name": "example-project"}}
PR_DATA = {"pullRequestId": 7, "status": "active", "mergeStatus": "succeeded",
           "sourceRefName": "refs/heads/feature/x", "targetRefName": "refs/heads/main",
           "repository": REPO}
PR = "https://dev.azure.com" + "/acme/example-project/_git/example-repo/pullrequest/7"
FIRST = CiRepairInput(project="p", issue="12", pr_url=PR, sandbox="worktree", attempt=1)
SECOND = CiRepairInput(project="p", issue="12", pr_url=PR, sandbox="worktree", attempt=2)

BUILD = "0609b952-1397-4640-95ec-e00a01b2c241"
STATUS = "cbdc66da-9728-4af8-aada-9a5a32e4a226"
REVIEWERS = "fa4e907d-c16b-4a4c-9dfa-4906e5d171dd"
WORK_ITEMS = "40e92b44-2fe1-4dd6-b3d8-74a9c21d0c6e"


def _evaluation(type_id, status, *, name, blocking=True, evaluation_id="auto"):
    """One `policy/evaluations` record, as Microsoft documents it."""
    record = {
        "artifactId": f"vstfs:///CodeReview/CodeReviewId/{PROJECT_ID}/7",
        "status": status,
        "configuration": {"isBlocking": blocking, "isEnabled": True,
                          "type": {"id": type_id, "displayName": "x"},
                          "settings": {"displayName": name}},
    }
    if evaluation_id == "auto":
        evaluation_id = str(uuid.uuid5(uuid.NAMESPACE_URL, name))
    if evaluation_id:
        record["evaluationId"] = evaluation_id
    return record


def _id(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, name))


def _forge(evaluations, *, raises=None):
    routes = {"GET git/pullrequests/7": PR_DATA,
              "GET policy/evaluations": {"value": evaluations}}
    for ev in evaluations:
        if ev.get("evaluationId"):
            routes[f"PATCH policy/evaluations/{ev['evaluationId']}"] = {}
    return ado_forge(routes, raises, repo="example-repo")


def _requeued(forge):
    return [p.rsplit("/", 1)[-1] for m, p, _b, _q in forge.fake.calls if m == "PATCH"]


# ═══ the row re-queues the builds that failed, and only those ═══════════════════════════════════

def test_a_failed_blocking_build_is_requeued_and_named():
    forge = _forge([_evaluation(BUILD, "rejected", name="unit-tests")])
    got = rerun_failed_of(forge, PR)
    assert isinstance(got, Reran) and list(got) == ["unit-tests"], got
    assert _requeued(forge) == [_id("unit-tests")]
    patch = next(c for c in forge.fake.calls if c[0] == "PATCH")
    assert patch[2] is None, "the re-queue carried a body the documentation does not describe"


def test_the_route_is_the_preview_one():
    """A plain `7.1` answers 400 on this route (see `POLICY_API_VERSION`)."""
    seen = {}
    forge = _forge([_evaluation(BUILD, "rejected", name="unit-tests")])
    real = forge.fake.call

    def spy(method, path, **kw):
        if method == "PATCH":
            seen["api_version"] = kw.get("api_version")
        return real(method, path, **kw)

    forge.fake.call = spy
    rerun_failed_of(forge, PR)
    assert seen["api_version"] == POLICY_API_VERSION


def test_a_broken_build_policy_is_requeued_like_a_rejected_one():
    forge = _forge([_evaluation(BUILD, "broken", name="unit-tests")])
    assert list(rerun_failed_of(forge, PR)) == ["unit-tests"]


@pytest.mark.parametrize("status", ["approved", "running", "queued", "notApplicable"])
def test_a_build_that_is_green_or_still_running_is_not_requeued(status):
    """A re-queue cancels a running build and starts another: a running one is left to finish."""
    forge = _forge([_evaluation(BUILD, status, name="unit-tests")])
    got = rerun_failed_of(forge, PR)
    assert isinstance(got, Reran) and list(got) == [] and got.left == []
    assert _requeued(forge) == []


@pytest.mark.parametrize("type_id", [REVIEWERS, WORK_ITEMS, STATUS])
def test_a_policy_that_is_not_a_build_is_not_requeued(type_id):
    """A reviewer or a work-item rule is about the pull request; a new build cannot change it."""
    forge = _forge([_evaluation(type_id, "rejected", name="a rule")])
    got = rerun_failed_of(forge, PR)
    assert list(got) == [] and got.left == []
    assert _requeued(forge) == []


def test_an_optional_build_policy_is_not_requeued():
    forge = _forge([_evaluation(BUILD, "rejected", name="nightly-lint", blocking=False)])
    assert list(rerun_failed_of(forge, PR)) == []
    assert _requeued(forge) == []


def test_only_the_failed_one_of_several_policies_is_requeued():
    forge = _forge([_evaluation(BUILD, "rejected", name="unit-tests"),
                    _evaluation(BUILD, "approved", name="lint"),
                    _evaluation(BUILD, "running", name="docs"),
                    _evaluation(REVIEWERS, "rejected", name="Minimum reviewers")])
    assert list(rerun_failed_of(forge, PR)) == ["unit-tests"]
    assert _requeued(forge) == [_id("unit-tests")]


def test_nothing_failing_answers_an_empty_reran():
    forge = _forge([])
    got = rerun_failed_of(forge, PR)
    assert isinstance(got, Reran) and list(got) == [] and got.left == []


def test_a_failed_build_with_no_evaluation_id_is_left_not_requeued():
    forge = _forge([_evaluation(BUILD, "rejected", name="unit-tests", evaluation_id="")])
    got = rerun_failed_of(forge, PR)
    assert list(got) == [] and got.left == ["unit-tests"]
    assert _requeued(forge) == []


# ═══ a refusal is a refusal, in the service's words ═════════════════════════════════════════════

def test_a_refusal_by_the_service_surfaces_in_its_words():
    ev = _evaluation(BUILD, "rejected", name="unit-tests")
    path = f"PATCH policy/evaluations/{ev['evaluationId']}"
    forge = _forge([ev], raises={path: AzureDevOpsError(
        f"PATCH policy/evaluations/{ev['evaluationId']} → 403 Forbidden: "
        "TF401027: You need the Git 'PullRequestContribute' permission", status=403)})
    got = rerun_failed_of(forge, PR)
    assert isinstance(got, RerunRefused), f"a refusal was read as {got!r}"
    assert "TF401027" in str(got) and "unit-tests" in str(got), str(got)


def test_a_refusal_for_one_build_does_not_hide_the_one_that_was_requeued():
    one, two = (_evaluation(BUILD, "rejected", name="unit-tests"),
                _evaluation(BUILD, "rejected", name="integration"))
    forge = _forge([one, two], raises={
        f"PATCH policy/evaluations/{two['evaluationId']}":
            AzureDevOpsError("PATCH policy/evaluations/x → 404 Not Found: gone", status=404)})
    got = rerun_failed_of(forge, PR)
    assert isinstance(got, RerunRefused)
    assert "integration" in str(got) and "gone" in str(got)
    assert "re-queued unit-tests" in str(got), str(got)
    assert _requeued(forge) == [one["evaluationId"], two["evaluationId"]]


def test_evaluations_that_cannot_be_read_are_a_refusal_not_nothing_to_rerun():
    forge = ado_forge({"GET git/pullrequests/7": PR_DATA}, {
        "GET policy/evaluations": AzureDevOpsError("GET policy/evaluations → 500", status=500)},
        repo="example-repo")
    got = rerun_failed_of(forge, PR)
    assert isinstance(got, RerunRefused) and "could not be read" in str(got)


# ═══ the card's repair path, on a forge shaped like Azure DevOps ════════════════════════════════
#
# The REAL adapter, its HTTP client replaced by a stateful fake: the policy evaluations answer what
# the service would (a re-queue makes the build `queued`, and the test later lets it finish green or
# red), so what the watch reads after the re-run is the NEW run's result and never the old red.

class _Service:
    """One blocking build policy whose status moves as the service's would."""

    def __init__(self, *, refuse=None):
        self.status = "rejected"
        self.build_id = 100
        self.requeues = 0
        self.refuse = refuse

    def evaluations(self, _params):
        ev = _evaluation(BUILD, self.status, name="unit-tests")
        ev["context"] = {"buildId": self.build_id}
        return {"value": [ev]}

    def requeue(self, _params):
        if self.refuse:
            raise self.refuse
        self.requeues += 1
        self.status = "queued"
        return {"status": "queued"}

    def finishes(self, status):
        self.status = status
        self.build_id += 1


def _azure_forge(service, *, log="FAILED tests/integration/test_queue.py::test_it - Timeout"):
    ev_id = _id("unit-tests")
    routes = {"GET git/pullrequests/7": PR_DATA,
              "GET policy/evaluations": service.evaluations,
              f"PATCH policy/evaluations/{ev_id}": service.requeue}
    forge = ado_forge(routes, repo="example-repo")
    forge.comments = []
    # The build's own log and the diff are other routes of the adapter, covered by their own tests;
    # what is under test is the choice made between the checks, the re-run and the agent.
    forge.failed_ci_logs = lambda *, pr, **_k: log if service.status == "rejected" else ""
    forge.pr_diff = lambda *, pr, **_k: pre.DIFF
    forge.review_pr = lambda *, pr, event, body: forge.comments.append(body)
    return forge


def test_a_red_build_is_run_again_once_before_any_repair_pass_is_spent(on_the_worker):
    """The incident: the failing test is in a file the change does not touch, so on the first repair
    attempt the build is queued again and no agent is paid for.

    Red before the Azure row had `rerun_failed`: the agent was launched on the first attempt."""
    service = _Service()
    forge = _azure_forge(service)
    agents = on_the_worker(forge)
    got = acts._run_ci_repair(FIRST, "run-r1")  # noqa: SLF001
    assert service.requeues == 1, "the red build was not queued again"
    assert agents == [], f"an agent was paid for a build that failed by chance: {agents}"
    assert got.state is JobState.PR_OPEN and got.code_changed is False
    assert len(forge.comments) == 1 and "unit-tests" in forge.comments[0], forge.comments


def test_a_rerun_that_goes_green_is_read_green_and_no_agent_pass_is_paid(on_the_worker):
    """After the re-queue the watch reads the NEW run: pending while it runs (never the old red),
    then green, which is neither a repair nor a question for a person: the verdict is `success`.

    Red before the fix: nothing was queued again, the read was red, and an agent was launched."""
    service = _Service()
    forge = _azure_forge(service)
    agents = on_the_worker(forge)
    acts._run_ci_repair(FIRST, "run-r1")  # noqa: SLF001
    assert decide(read_checks(forge, PR)).action not in (REPAIR, ASK), (
        "the watch still reads the old red right after the re-queue")
    service.finishes("approved")
    green = decide(read_checks(forge, PR))
    assert green.verdict == "success" and green.action not in (REPAIR, ASK), green
    assert agents == [] and service.requeues == 1


def test_a_rerun_that_is_red_again_spends_a_repair_pass_and_is_not_run_a_second_time(
        on_the_worker):
    """The chance failure was not chance: the new run is red too, and the second attempt reaches an
    agent as before. The same head is not queued again by that attempt."""
    service = _Service()
    forge = _azure_forge(service)
    agents = on_the_worker(forge, changed=True)
    acts._run_ci_repair(FIRST, "run-r1")  # noqa: SLF001
    service.finishes("rejected")
    got = acts._run_ci_repair(SECOND, "run-r2")  # noqa: SLF001
    assert len(agents) == 1, f"the second attempt did not reach an agent: {agents}"
    assert service.requeues == 1, "the same commit was queued again by the second attempt"
    assert got.code_changed is True


@pytest.mark.parametrize("refusal", [
    AzureDevOpsError("PATCH policy/evaluations/x \u2192 403 Forbidden: TF401027: no permission",
                     status=403),
    AzureDevOpsError("PATCH policy/evaluations/x \u2192 404 Not Found: gone", status=404),
])
def test_a_refused_rerun_falls_back_to_the_agent_and_says_why(on_the_worker, caplog, refusal):
    """The service refuses the re-queue (no permission, a policy removed meanwhile): the job does
    not fail, today's repair pass runs, and the worker log and the pull request carry the service's
    words."""
    service = _Service(refuse=refusal)
    forge = _azure_forge(service)
    agents = on_the_worker(forge)
    with caplog.at_level(logging.WARNING):
        got = acts._run_ci_repair(FIRST, "run-r1")  # noqa: SLF001
    assert len(agents) == 1 and got.state is JobState.PR_OPEN
    words = str(refusal).split("\u2192 ", 1)[1].split(": ", 1)[-1]
    warned = " ".join(r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)
    assert words in warned, warned
    assert len(forge.comments) == 1 and words in forge.comments[0], forge.comments


def test_a_requeue_the_service_answers_with_the_old_red_is_said_in_the_log(caplog):
    forge = _forge([_evaluation(BUILD, "rejected", name="unit-tests")])
    forge.fake.routes[f"PATCH policy/evaluations/{_id('unit-tests')}"] = {"status": "rejected"}
    with caplog.at_level(logging.WARNING):
        got = rerun_failed_of(forge, PR)
    assert list(got) == ["unit-tests"]
    assert "BEEVERFORGE_RERUN_STILL_RED" in caplog.text


def test_only_the_builds_whose_log_was_read_are_requeued_and_the_rest_are_left():
    """`failed_ci_logs` reads the first two failed builds; a third red build's log was never read,
    so it is not run again (it may name a changed file) and is answered as left.

    Red before the selection was shared: all three were re-queued."""
    evaluations = []
    for n, name in enumerate(("unit", "integration", "e2e"), start=1):
        ev = _evaluation(BUILD, "rejected", name=name)
        ev["context"] = {"buildId": 100 + n}
        evaluations.append(ev)
    forge = _forge(evaluations)
    got = rerun_failed_of(forge, PR)
    assert list(got) == ["unit", "integration"], got
    assert list(got.left) == ["e2e"], got.left
    assert _requeued(forge) == [_id("unit"), _id("integration")]


def test_a_pass_that_pushed_nothing_runs_the_red_build_again_once(on_the_worker):
    """The second entry, `_rerun_after_a_pass_that_changed_nothing`, with the Azure row: the first
    attempt's own re-run is spent, the agent's pass changes nothing, and the build is re-queued
    once more before the watch reads it.

    Red before the Azure row had `rerun_failed`: nothing was re-queued after the pass."""
    service = _Service()
    forge = _azure_forge(service)
    agents = on_the_worker(forge, changed=False)
    acts._run_ci_repair(SECOND, "run-r2")  # noqa: SLF001
    assert len(agents) == 1, f"the second attempt did not reach an agent: {agents}"
    assert service.requeues == 1, "the build was not queued again after a pass that pushed nothing"
    assert any("unit-tests" in c for c in forge.comments), forge.comments
