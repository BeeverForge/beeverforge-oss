"""Every act a comment on a card can cause is asked of ONE permission rule first.

SEEN ON A DEPLOYMENT: on a card held because its last run ended without delivering, a person who
may not act on the project wrote an instruction as a comment. The hold was lifted and the queue's
pre-flight ran for them, with no permission asked: that path called the Tech Lead's own ask to
queue, under the Tech Lead's authority. The same person's order to queue a card nobody had started
was refused, and the refusal said who may. Two doors to one act, and only one of them asked.

THE RULE, held here:
  * every act a comment can cause — queue the card, send its change back for another pass, send
    stopped work back to work, answer the question a job asked, merge — reaches the factory through
    one door (`World.act`), which asks one rule (`World.may`) with the act's name first;
  * a refused act changes nothing, and the reply says who may;
  * the Tech Lead's own authority is no act of a comment: the world a comment is answered in has
    no door to it.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from beeverforge.techlead import comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _queued,
    _refined,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import (  # noqa: F401
    _a_worker_that_has_just_started,
    answered_whole,
)

WHO_MAY = "Who may: po-admin-12."
_PROJECT = SimpleNamespace(name="acme", language="en")
MERGE_GATE = {"status": "running", "state": "awaiting_your_merge", "review": {},
              "action": {"kind": "merge_wait", "pr_url": "https://example.test/pr/3",
                         "auto": False}}
STOPPED = {"state": "on_hold", "action": {"kind": "impediment", "note": "no access"}}
ASKING = {"state": "on_hold", "action": {"kind": "decision", "decision": {
    "question": "Where do the digests go?", "options": [{"key": "notes", "label": "the notes"}]}}}


class _Recorded:
    """A world whose one rule answers `refused` for every act, recording what it was asked — and
    whose acts record that they ran."""

    def __init__(self, *, refused: str = WHO_MAY, kind: str = card_state.NOT_STARTED,
                 gate: dict | None = None, orders: comments.Orders | None = None,
                 lifted: bool = False, suggested: str = ""):
        self.asked: list[str] = []
        self.ran: list[str] = []
        self._refused, self._kind, self._gate = refused, kind, gate
        self._orders, self._lifted, self._suggested = orders, lifted, suggested

    def world(self) -> comments.World:
        def ran(name: str, *answer):
            def act(*_args):
                self.ran.append(name)
                return answer
            return act

        def may(pending, act):
            self.asked.append(act)
            return self._refused

        return comments.World(
            state_of=lambda card: SimpleNamespace(kind=self._kind, waiting_on="a person"),
            lifted=lambda card, p: self._lifted,
            reply=lambda prompt, can: ("You want it started.", self._suggested),
            gate_of=lambda card: self._gate,
            orders=lambda pending, need, question, options: self._orders,
            may=may,
            start=ran("start", True, "Queued: number 1."),
            send_back=ran("send_back", True, "Sent back.", 2),
            go_on=ran("go_on", True, ""),
            choose=ran("choose", True, ""),
            merge=ran("merge", True, ""))


def _pending(body: str = "Use the March file and run it again.") -> comments.Pending:
    return comments.Pending(card="12", id="c1", author="rui-stranger", body=body,
                            at="2026-12-14T10:00:00Z")


EVERY_PATH = {
    "a held card's instruction": dict(lifted=True, orders=comments.Orders(go_on=True)),
    "an order to start a card nobody started": dict(suggested="product_ask_queue"),
    "another pass at the merge": dict(kind=card_state.PARKED, gate=MERGE_GATE,
                                      orders=comments.Orders(change=True, merge=True)),
    "a merge": dict(kind=card_state.PARKED, gate={**MERGE_GATE, "review": {
        "decision": "approved", "acceptance": [{"criterion": "one", "status": "passed",
                                                "executed_by": "test"}]}},
                    orders=comments.Orders(merge=True)),
    "stopped work sent back to work": dict(kind=card_state.PARKED, gate=STOPPED,
                                           orders=comments.Orders(go_on=True)),
    "the question a job asked": dict(kind=card_state.PARKED, gate=ASKING,
                                     orders=comments.Orders(option="notes")),
}


@pytest.mark.parametrize("path", list(EVERY_PATH))
def test_every_act_is_asked_of_the_one_rule_and_a_refusal_changes_nothing(path):
    seen = _Recorded(**EVERY_PATH[path])
    said = comments.reply_to(_PROJECT, seen.world(), _pending())

    assert seen.asked, f"{path}: an act was reached with no permission asked"
    assert set(seen.asked) <= set(comments.ACTS), seen.asked
    assert seen.ran == [], f"{path}: refused, and {seen.ran} ran all the same"
    assert WHO_MAY in said.text, (path, said.text)
    assert said.outcome.startswith("not_"), (path, said.outcome)


def test_THE_CARD_a_held_cards_instruction_by_who_may_not_queue_queues_nothing():
    """The card of the check: the comment came after the run that ended, it tells the factory to
    run it again, and its writer may not start work."""
    seen = _Recorded(lifted=True, orders=comments.Orders(go_on=True))
    said = comments.reply_to(_PROJECT, seen.world(), _pending())

    assert seen.asked == [comments.QUEUE] and seen.ran == []
    assert said.outcome == "not_queued"
    assert "the hold is lifted" not in said.text and WHO_MAY in said.text, said.text


def test_the_same_instruction_by_who_may_queues_it_through_the_same_door():
    seen = _Recorded(refused="", lifted=True, orders=comments.Orders(go_on=True))
    said = comments.reply_to(_PROJECT, seen.world(), _pending())

    assert seen.asked == [comments.QUEUE] and seen.ran == ["start"]
    assert said.outcome == "queued" and "Queued: number 1." in said.text, said.text


def test_the_tech_leads_own_ask_is_no_door_of_a_comment():
    """The world a comment is answered in carries the acts its writer may be allowed, and no other:
    the Tech Lead's ask under its own authority is not one of them."""
    fields = {f.name for f in comments.World.__dataclass_fields__.values()}
    assert "ask_queue" not in fields and "may" in fields
    assert {"start", "send_back", "go_on", "choose", "merge"} <= fields


def test_a_world_that_names_no_rule_lets_no_act_through():
    world = comments.World(state_of=lambda card: SimpleNamespace(kind=card_state.NOT_STARTED),
                           lifted=lambda card, p: True,
                           reply=lambda prompt, can: ("", ""),
                           orders=lambda *a: comments.Orders(go_on=True),
                           start=lambda pending: pytest.fail("queued with no rule asked"))
    done = world.act(_pending(), comments.QUEUE)
    assert done.refused and not done.ok


# ── the live world ─────────────────────────────────────────────────────────────────────────────

def _asked_for_the_queue(monkeypatch) -> list[tuple[str, str]]:
    import beeverforge.product.techlead_asks as asks

    asked: list[tuple[str, str]] = []

    async def fake_ask(world, card, *, by):
        asked.append((card, by))
        return {"ok": True, "said": "Queued."}

    monkeypatch.setattr(asks, "ask_queue", fake_ask)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    return asked


@pytest.fixture
def told_to_run_it_again(monkeypatch):
    from beeverforge.adapters.agent import registry
    from beeverforge.contracts.run import AgentRunResult

    def ask(*, sandbox, workspace, prompt, phase):
        return AgentRunResult(ok=True, summary='{"go_on": true}')

    monkeypatch.setattr(registry, "build_asker",
                        lambda project, role="techlead": SimpleNamespace(name="stub", ask=ask))


def _on_a_held_card(deployment, monkeypatch, author: str):
    ref = _queued(deployment)
    _refined(deployment, ref)
    tracker = _tracker(deployment)
    tracker.say(ref, "Use the spreadsheet in the shared folder and run it again.", author=author)
    asked = _asked_for_the_queue(monkeypatch)
    world = comments.live_world(deployment, tracker, reply=lambda prompt, can: ("unused", ""))
    [out] = answered_whole(deployment, tracker, world=world)
    return ref, asked, out


def test_live_who_may_not_start_work_lifts_nothing_and_is_told_who_may(
        deployment, monkeypatch, told_to_run_it_again):
    """The card's requester is not a product admin: their words go to the card's next run, and
    queuing it is somebody else's — named."""
    _ref, asked, out = _on_a_held_card(deployment, monkeypatch, ASKER)
    assert asked == [] and out["outcome"] == "not_queued", out
    assert ADMIN in out["text"] and "the hold is lifted" not in out["text"], out["text"]


def test_live_a_product_admin_s_instruction_queues_it_in_their_name(
        deployment, monkeypatch, told_to_run_it_again):
    ref, asked, out = _on_a_held_card(deployment, monkeypatch, ADMIN)
    assert asked == [(ref, ADMIN)] and out["outcome"] == "queued", out
