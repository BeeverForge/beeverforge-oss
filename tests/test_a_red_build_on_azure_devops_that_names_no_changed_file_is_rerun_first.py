# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from tests import test_a_failed_build_on_azure_devops_is_run_again_before_the_card_parks as ado
from tests.test_the_forge_can_read_a_foreign_repository import ado_forge

STAMP = "2026-12-01T10:00:00.0000000Z"


#: What the failing step printed: one test of many, in a file the card never touched.
CHANCE = [f"{STAMP} [xUnit.net] ACM.Api.Tests.BasketTests.A_new_id_is_not_listed [FAIL]",
          f"{STAMP}   at BasketTests.cs:line 88",
          f"{STAMP} Failed: 1, Passed: 40, Skipped: 0",
          f"{STAMP} ##[error]Cmd.exe exited with code '1'."]


CHANGED = [{"changeType": "edit", "item": {"path": "/src", "isFolder": True}},
           {"changeType": "edit", "item": {"path": "/src/Pricing.cs"}},
           {"changeType": "add", "item": {"path": "/tests/PricingTests.cs"}}]


def _service(log: list[str], changes: list[dict] = CHANGED, *, whole: bool = True):
    """The service's answers for one pull request whose only blocking build is red."""
    service = ado._Service()  # noqa: SLF001 — the stateful evaluation its sibling file keeps
    pr = {**ado.PR_DATA, "lastMergeSourceCommit": {"commitId": "b" * 40},
          "lastMergeTargetCommit": {"commitId": "a" * 40}}
    comments: list[object] = []
    forge = ado_forge({
        "GET git/pullrequests/7": pr,
        "GET policy/evaluations": service.evaluations,
        f"PATCH policy/evaluations/{ado._id('unit-tests')}": service.requeue,  # noqa: SLF001
        "GET build/builds/100/timeline": {"records": [
            {"type": "Job", "name": "validate", "result": "failed", "log": {"id": 15}},
            {"type": "Task", "name": "Tests on SQL", "result": "failed", "log": {"id": 10}}]},
        "GET build/builds/100/logs/10": {"count": len(log), "value": log},
        "GET git/repositories/example-repo/diffs/commits": {
            "allChangesIncluded": whole, "changes": changes},
    }, repo="example-repo")
    # EVERY CLIENT THE ROW BUILDS IS THE FAKE ONE, another repository's included: left alone, a read
    # of the card's own repository would build a real client and leave this machine
    forge._client_for = lambda *_a, **_k: forge.fake  # noqa: SLF001
    forge.review_pr = lambda *, pr, event, body: comments.append(body)  # the words, not the route
    return service, forge, comments
