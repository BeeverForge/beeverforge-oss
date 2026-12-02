"""#746 — a pull request that went to people can be sent back for a pass, and a wrong resume
choice says so.

WHAT WAS WRONG (0.2.0.dev0, `merge_policy: auto`, `review_mode: blocking`). A job whose pull
request went to people parks in the merge watch on a person's decision (`awaiting_action`, options
`resume` and `skip`). Nothing could then send that pull request back for a pass:

  · `act adjust` was refused as "not waiting on a merge", because only the merge gate heard it;
  · `act resume -P choice=<instructions>` was refused as "not parked waiting for anybody" — about a
    job that IS parked — because `_signal_parked` folded every engine error into that sentence,
    the decision-option check included.

WHAT IS PROVEN HERE, through the real catalog rows and the real `view` seam, with a fake engine
handle that answers each query by its name (no engine, no Docker, no sleeps):

  · a wrong or missing answer to a parked question is refused as what it is, with its remedy, and
    the remedy names `adjust` only where the park hears it;
  · the workflow's handler stores an adjust at a park that hears one, and only there;
  · the seam delivers `adjust` to such a park, sealed, and refuses it past the project's budget.

The workflow half, on the real `JobWorkflow` in a time-skipping engine, is
`test_a_person_gated_pull_request_hears_an_adjust.py`.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.actions import catalog

PR = "https://x/pr/1"
QUESTION = {"options": [{"key": "resume"}, {"key": "skip"}]}


def _park(**extra) -> dict:
    return {"kind": "impediment", "state": "blocked", "note": "held by 'required review'",
            "decision": QUESTION, **extra}


class _Engine:
    """A client whose handle answers each query by its name, and records every signal."""

    def __init__(self, **answers) -> None:
        self.answers, self.signalled = answers, []

    def get_workflow_handle(self, wf_id, *a, **k):
        outer = self

        class _H:
            id = wf_id

            async def query(self, q, *a, **k):
                return outer.answers.get(getattr(q, "__name__", None) or str(q))

            async def signal(self, _what, *a, args=(), **k):
                outer.signalled.append(list(args))

        return _H()


@pytest.fixture
def engine(monkeypatch):
    holder: dict = {}

    async def _connected():
        return holder["engine"], None

    monkeypatch.setattr(catalog, "_connected", _connected)
    monkeypatch.setattr(catalog, "_project", lambda p: (SimpleNamespace(name="acme"), None))

    def use(e: _Engine) -> _Engine:
        holder["engine"] = e
        return e

    return use


def _resume(choice: str):
    return asyncio.run(catalog._resume(project="acme", issue="7", by="ana", choice=choice))


# ── 1. a wrong answer to a parked question says what it is ──────────────────────────────────────

def test_a_wrong_resume_choice_on_a_parked_job_says_it_is_not_one_of_the_options(engine):
    e = engine(_Engine(awaiting_action=_park()))
    out = _resume("please fix the button")

    assert out.code == "conflict", out
    assert "'please fix the button' is not one of this park's options: resume, skip" in \
        out.message, out.message
    assert "question on the ticket" in out.message, out.message
    assert "not parked" not in out.message, out.message
    assert e.signalled == [], "a wrong answer was delivered"


def test_the_wrong_choice_refusal_names_adjust_only_where_the_park_hears_it(engine):
    engine(_Engine(awaiting_action=_park(hears_adjust=True, pr_url=PR, adjust_passes=2,
                                         adjusts_left=1)))
    hears = _resume("please fix the button")
    assert hears.code == "conflict" and "`adjust`" in hears.message, hears.message

    engine(_Engine(awaiting_action=_park()))
    deaf = _resume("please fix the button")
    assert deaf.code == "conflict" and "adjust" not in deaf.message, (
        f"the refusal names an action the park would refuse: {deaf.message}")

    engine(_Engine(awaiting_action=_park(hears_adjust=True, pr_url=PR, adjust_passes=2,
                                         adjusts_left=0)))
    spent = _resume("please fix the button")
    assert "adjust" not in spent.message, (
        f"the refusal names a pass the budget would refuse: {spent.message}")


def test_a_bare_resume_on_a_question_is_refused_as_parked(engine):
    e = engine(_Engine(awaiting_action=_park()))
    out = _resume("")

    assert out.code == "conflict", out
    assert "this park asks a question" in out.message, out.message
    assert "not parked" not in out.message, out.message
    assert e.signalled == []


def test_a_job_that_is_not_parked_is_still_said_to_be_not_parked(engine):
    engine(_Engine())
    out = _resume("resume")
    assert out.code == "conflict" and "not parked waiting for anybody" in out.message


# ── 2. the workflow stores an adjust at a park that hears it ────────────────────────────────────

def test_a_person_gated_decision_park_stores_an_adjust():
    from beeverforge.runtime.temporal.workflow import JobWorkflow

    wf = JobWorkflow()
    wf._merge_wait = None
    wf._paused = _park(hears_adjust=True, pr_url=PR)
    asyncio.run(wf.human_merge_gate("adjust", "move the button", "ana", "seal"))
    assert wf._gate == {"answer": "adjust", "instruction": "move the button", "by": "ana",
                        "seal": "seal"}

    deaf = JobWorkflow()
    deaf._merge_wait = None
    deaf._paused = _park()
    asyncio.run(deaf.human_merge_gate("adjust", "move the button", "ana", "seal"))
    assert deaf._gate is None, "a park that never said it hears an adjust stored one"

    merge = JobWorkflow()
    merge._merge_wait = None
    merge._paused = _park(hears_adjust=True, pr_url=PR)
    asyncio.run(merge.human_merge_gate("merge", "", "ana", "seal"))
    assert merge._gate is None, "a park on a question stored a merge"


# ── 3. the seam delivers it, sealed, and the catalog confirms with the pull request ─────────────

def test_adjust_reaches_a_job_parked_on_a_person_gated_decision(engine):
    from beeverforge import gate_seal
    from beeverforge.runtime.temporal import view as tv

    e = engine(_Engine(awaiting_merge=None,
                       awaiting_action=_park(hears_adjust=True, pr_url=PR, adjust_passes=2,
                                             adjusts_left=2)))
    out = asyncio.run(catalog._adjust(project="acme", issue="7", instruction="move the button",
                                      by="ana"))

    assert out.ok, out
    assert out.data.get("pr_url") == PR, out.data
    assert len(e.signalled) == 1, e.signalled
    answer, instruction, by, seal = e.signalled[0]
    assert (answer, instruction, by) == ("adjust", "move the button", "ana")
    assert gate_seal.refusal(seal, gate_seal.MERGE_GATE, tv.job_id("acme", "7"),
                             answer, instruction, by) == ""

    deaf = engine(_Engine(awaiting_merge=None, awaiting_action=_park()))
    refused = asyncio.run(catalog._adjust(project="acme", issue="7",
                                          instruction="move the button", by="ana"))
    assert refused.code == "conflict" and "waiting on a person's decision" in refused.message
    assert deaf.signalled == []


def test_an_adjust_past_the_budget_at_a_person_gated_park_is_refused_before_the_signal(engine):
    from beeverforge.runtime.temporal import view as tv

    park = _park(hears_adjust=True, pr_url=PR, adjust_passes=2, adjusts_left=0)
    spent = _Engine(awaiting_merge=None, awaiting_action=park)
    with pytest.raises(tv.AdjustsSpent) as caught:
        asyncio.run(tv.answer_merge_gate(spent, "acme", "7", answer="adjust", instruction="x",
                                         by="ana"))
    assert caught.value.passes == 2 and spent.signalled == [], "the doomed answer was delivered"

    e = engine(_Engine(awaiting_merge=None, awaiting_action=park))
    out = asyncio.run(catalog._adjust(project="acme", issue="7", instruction="x", by="ana"))
    assert out.code == "conflict", out
    assert "the 2 extra passes this project allows" in out.message, out.message
    assert "a person decides now" in out.message, out.message
    assert "waiting on a person's decision" not in out.message, out.message
    assert e.signalled == []
