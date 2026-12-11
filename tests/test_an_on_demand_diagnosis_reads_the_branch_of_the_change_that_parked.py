"""The diagnosis asked for on demand reads the branch of the CHANGE that parked, not the card's first
(review of the flow-v2 PR).

The workflow clones `job_branch(params.issue, change=params.change)`; `_diagnose` in the catalog
passed `job_branch(ref)`. For a card's second change (its requester said "not yet" after the first
merged) the two names differ, and the on-demand diagnosis read the branch of the merged change.
The job says which change it is on in the park it publishes: `awaiting_action` and
`awaiting_merge` carry `change` from the second change on (the first never had a number to say).
"""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge import actions
from beeverforge.runtime.temporal.io import JobParams
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_the_action_layer import _parked_floor


def _asked(monkeypatch, action):
    _parked_floor(monkeypatch, [{"project": "demo", "issue": "412", "state": "on_hold",
                                 "attention": True, "action": action}])
    seen = {}

    def _diagnose(project, *, issue, state, note, tracker=None, branch=""):
        seen["branch"] = branch
        return SimpleNamespace(headline="h")

    monkeypatch.setattr("beeverforge.techlead.diagnosis.diagnose", _diagnose)
    monkeypatch.setattr("beeverforge.contracts.handoff_to_plain", lambda ho, ref="": "analysis")
    return seen


async def test_a_cards_first_change_is_diagnosed_on_the_card_s_own_branch(monkeypatch):
    seen = _asked(monkeypatch, {"note": "gates failed"})
    out = await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")
    assert out.ok, out.message
    assert seen["branch"] == "beeverforge/412"


async def test_a_cards_second_change_is_diagnosed_on_the_second_changes_branch(monkeypatch):
    seen = _asked(monkeypatch, {"note": "gates failed", "change": 1})
    out = await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")
    assert out.ok, out.message
    assert seen["branch"] == "beeverforge/412-2"


async def test_a_third_change_is_the_third_branch(monkeypatch):
    seen = _asked(monkeypatch, {"note": "gates failed", "change": 2})
    await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")
    assert seen["branch"] == "beeverforge/412-3"


async def test_a_change_that_is_not_a_number_is_said_not_guessed(monkeypatch, caplog):
    seen = _asked(monkeypatch, {"note": "gates failed", "change": "soon"})
    with caplog.at_level("WARNING"):
        await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")
    assert seen["branch"] == "beeverforge/412"
    assert "change" in caplog.text


def _job(change):
    wf = JobWorkflow()
    wf._params = JobParams(project="demo", issue="412", change=change)  # noqa: SLF001
    return wf


def test_the_job_says_which_change_it_parked_on_from_the_second_on():
    wf = _job(1)
    wf._paused = {"kind": "impediment", "state": "on_hold", "note": "n"}  # noqa: SLF001
    wf._merge_wait = {"pr_url": "u", "auto": False}  # noqa: SLF001
    assert wf.awaiting_action()["change"] == 1
    assert wf.awaiting_merge()["change"] == 1


def test_the_first_change_publishes_its_park_as_it_always_did():
    wf = _job(0)
    wf._paused = {"kind": "impediment", "state": "on_hold", "note": "n"}  # noqa: SLF001
    wf._merge_wait = {"pr_url": "u", "auto": False}  # noqa: SLF001
    assert "change" not in wf.awaiting_action()
    assert "change" not in wf.awaiting_merge()
    assert JobWorkflow().awaiting_action() is None and JobWorkflow().awaiting_merge() is None


async def test_the_change_travels_from_the_job_s_query_through_the_view_to_the_diagnosis(
        monkeypatch):
    """The whole chain, each link the code's own: the job's park (`awaiting_action`) is asked by
    the view (`_domain_state`), and what it hands back is what the diagnosis reads its branch from.
    The tests above start from a floor built by hand; this one starts from the job."""
    from temporalio.client import WorkflowExecutionStatus

    from beeverforge.runtime.temporal import view

    wf = _job(1)
    wf._paused = {"kind": "impediment", "state": "on_hold", "note": "gates failed"}  # noqa: SLF001

    class _Handle:
        async def query(self, which):
            return getattr(wf, which.__name__)()

    class _Client:
        def get_workflow_handle(self, *_a, **_k):
            return _Handle()

    async def _running(_client, _wf):
        return WorkflowExecutionStatus.RUNNING

    monkeypatch.setattr(view, "_true_status", _running)
    state, act, live = await view._domain_state(_Client(), SimpleNamespace(id="w", run_id="r"))
    assert (state, live) == ("on_hold", True) and act["change"] == 1

    seen = _asked(monkeypatch, act)
    out = await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="412")
    assert out.ok, out.message
    assert seen["branch"] == "beeverforge/412-2"
