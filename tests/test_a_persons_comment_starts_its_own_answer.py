# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from beeverforge.techlead import comment_watch, comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import ASKER, BODY, _tracker

PR = "https://github.com/acme/app/pull/15"


@pytest.fixture(autouse=True)
def _a_worker_that_has_just_started(monkeypatch):
    from beeverforge.ops import notice
    from beeverforge.runtime.temporal import card_comments

    comment_watch.forget()
    notice._reset_for_tests()
    monkeypatch.setattr(card_comments, "_STARTED", None)
    card_comments._HELD_TOLD.clear()
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    yield
    comment_watch.forget()


def _card(project, title: str = "A monthly report", requester: str = ASKER) -> str:
    return _tracker(project).create_ticket(title=title, body=BODY, requester=requester).lstrip("#")


def _only(look) -> comments.Pending:
    [one] = look.comments
    return one


def answered_whole(project, tracker, *, world=None) -> list[dict]:
    """Every new comment taken from its reading to its reply, as the workflow's steps do it."""
    look = comment_watch.new(project, tracker)
    out = []
    for one in look.comments:
        comments.acknowledge(project, tracker, one.card, one.id)
        got = comments.answer(project, tracker, one.card, one.id, world=world)
        if got["state"] == comments.DONE:
            comments.post_reply(project, tracker, one.card, one.id, got["text"], got["outcome"])
        out.append({**got, "card": one.card, "id": one.id})
    comment_watch.taken(project, look)
    return out


def _replies(tracker, card: str) -> list[str]:
    return [c.body for c in tracker.comments(card) if comments.is_a_reply(c.body)]


MET = {"decision": "approved", "evidence_checked": True, "acceptance": [
    {"criterion": f"criterion {n}", "status": "passed", "executed_by": "test"} for n in (1, 2, 3)]}


UNMET = {**MET, "acceptance": [*MET["acceptance"][:2],
                               {"criterion": "criterion 3", "status": "unknown"}]}


def _merge_gate(*, review=UNMET, **action) -> dict:
    return {"status": "running", "state": "awaiting_your_merge", "review": review,
            "action": {"kind": "merge_wait", "pr_url": PR, "auto": False, **action}}


def _at_a_gate(monkeypatch, gate: dict, *, model: str | None, why: str = ""):
    """The card's job waits for a person at `gate`. Stood in for: the engine's gate, the model and
    the engine's own side of the two doors. Returns what each was asked."""
    from beeverforge.actions import catalog
    from beeverforge.adapters.agent import registry
    from beeverforge.contracts.run import AgentRunResult
    from beeverforge.product import adjust

    seen = SimpleNamespace(model=[], sent=[], answered=[], gate=gate)

    class _Harness:
        name = "stub"

        def ask(self, *, sandbox, workspace, prompt, phase):
            seen.model.append(prompt)
            return AgentRunResult(ok=model is not None, summary=model or "")

    async def answer_gate(*, project, issue, by, answer, instruction=""):
        seen.answered.append((answer, issue, by.id))
        return {"pr_url": PR}, None

    monkeypatch.setattr(registry, "build_asker", lambda project, role="techlead": _Harness())
    monkeypatch.setattr(adjust, "pass_gate_of", lambda project, card: adjust.Gate(
        card=card, pr_url=PR, passes=5, left=4, why=why))
    monkeypatch.setattr(adjust, "send_back", lambda project, card, *, instruction, by, merged:
                        seen.sent.append((card, instruction, by)) or "")
    monkeypatch.setattr(catalog, "_answer_gate", answer_gate)
    return seen


def _live(project, tracker, seen) -> comments.World:
    from dataclasses import replace

    return replace(comments.live_world(project, tracker),
                   state_of=lambda card: SimpleNamespace(kind=card_state.PARKED,
                                                         waiting_on="a merge"),
                   gate_of=lambda card: seen.gate)


#: A comment seen on a card held at its merge, answered after 66 minutes with three commands to
#: type — by somebody who may do the act and had said exactly what to do.
STEPS = (
    "Please address review criterion 3 on the pull request. First check whether an existing test "
    "already exercises this scenario under another name, and if it does, cite it. If it is "
    "missing, have the gap built: I authorise the fix to be queued immediately. The test must show "
    "the three reads: before the change, during it and after it. Then re-review, and merge when "
    "all criteria pass.")
