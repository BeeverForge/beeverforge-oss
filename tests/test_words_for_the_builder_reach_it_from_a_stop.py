"""#1279 — an instruction given at a stop that can hand it to the builder is handed to it.

The product page's answer to a park, which the product role and the tech lead give too, wrote the
instruction on the card and resumed: at a stop with an open pull request no builder ran, and the
job stopped again having read nothing. Where the park hears `adjust`, the words are one pass on
that pull request. The park itself is proven on the real workflow in
`test_a_person_gated_pull_request_hears_an_adjust`.
"""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.product import adjust, parked, release
from beeverforge.product.authoring import WriteResult
from beeverforge.product.module import ProductModule
from beeverforge.product.voice import parked_said
from beeverforge.runtime.temporal import view

PROJECT = SimpleNamespace(name="p", language="en")


def test_an_instruction_at_a_park_that_hears_adjust_goes_to_the_builder(monkeypatch):
    rows = [{"project": "p", "issue": "12", "status": parked.LIVE, "state": "on_hold",
             "action": {"kind": "impediment", "state": "on_hold", "hears_adjust": True}}]
    monkeypatch.setattr(parked, "_jobs", lambda: rows)
    module = ProductModule.__new__(ProductModule)
    module.project = PROJECT
    monkeypatch.setattr(module, "_resume_refused", lambda *a, **k: None)
    sent: list[tuple] = []
    monkeypatch.setattr(module, "send_back", lambda number, **k: (
        sent.append((number, k["instruction"])), adjust.Sent(ok=True, ref=f"#{number}"))[1])
    monkeypatch.setattr(parked, "resume", lambda *a, **k: sent.append(("resumed",)) or "")

    result = module.resume_parked("12", actor="ana", instruction="keep both columns")

    assert result.ok, result
    assert sent == [("12", "keep both columns")], sent


def test_such_a_park_is_a_gate_to_send_the_change_back_from_and_not_one_to_accept_at(monkeypatch):
    async def client():
        return None

    async def no_merge_gate(*_a):
        return None

    async def park(*_a):
        return {"pr_url": "https://x/pr/1", "adjust_passes": 1, "adjusts_left": 2}

    monkeypatch.setattr(release, "_client", client)
    monkeypatch.setattr(view, "merge_gate", no_merge_gate)
    monkeypatch.setattr(view, "release_gate", no_merge_gate)
    monkeypatch.setattr(view, "park_gate", park)

    assert adjust.pass_gate_of(PROJECT, "12").open
    assert not adjust.gate_of(PROJECT, "12").open


def test_at_a_stop_no_builder_runs_from_the_answer_promises_no_reader(monkeypatch):
    rows = [{"project": "p", "issue": "12", "status": parked.LIVE, "state": "on_hold",
             "action": {"kind": "impediment", "state": "on_hold", "builds_nothing": True}}]
    monkeypatch.setattr(parked, "_jobs", lambda: rows)
    module = ProductModule.__new__(ProductModule)
    module.project = PROJECT
    monkeypatch.setattr(module, "_resume_refused", lambda *a, **k: None)
    monkeypatch.setattr(module, "_the_park_refused", lambda *a, **k: None)
    monkeypatch.setattr(module, "_card_body", lambda *a: "")
    monkeypatch.setattr(module, "_the_body_refused", lambda *a: None)
    monkeypatch.setattr(module, "_resumed_through_the_door", lambda number, body, **k: WriteResult(
        ok=True, ref=f"#{number}", detail="read by the next attempt"))

    result = module.resume_parked("12", actor="ana", instruction="keep both columns")

    assert result.ok
    assert result.detail == parked_said("sent_unread", ref="12", language="en")
