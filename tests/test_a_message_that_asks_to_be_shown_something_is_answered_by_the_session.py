"""On a project whose product role is a session, the session answers every message, the ones that
only ask to be shown something too (ADR-0061).

THE CHECK. "How are we doing?" was taken by a list of words before anybody asked which role answers
the project (`engine.reads_only`, at the door), and answered with a sentence of the platform's: a
count of requirements, to a person in the middle of a conversation with somebody who knew what they
meant.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import contextlib
import uuid

import pytest

from beeverforge.product import cap, door, engine
from beeverforge.product.module import ProductModule
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import TurnInput
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.a_scripted_session import Scripted, on_a_session

SHOWN = ("status", "how are we doing", "como estamos?", "who are you", "quem é você?",
         "do the triage of the board", "faz a triagem do quadro")
READS = [said for said in SHOWN if engine.reads_only(said)]


class _Engine:
    """The durable engine, as far as the door's first call goes: what was enqueued is kept."""

    def __init__(self) -> None:
        self.arrivals: list = []

    async def start_workflow(self, *_a, start_signal_args=(), **_k):
        self.arrivals += start_signal_args

    def get_workflow_handle(self, _id):
        raise RuntimeError("nobody says where it stands")


def _message(text: str, project) -> engine.Message:
    return engine.Message(project=project.name, conversation=f"person:{ADMIN}", speaker=ADMIN,
                          text=text, id=uuid.uuid4().hex, direct=True)


def test_the_words_the_door_knows_are_among_the_ones_tried_here():
    assert {"status", "who are you", "quem é você?", "faz a triagem do quadro"} <= set(READS)




@pytest.mark.parametrize("said", READS)
async def test_a_classic_projects_is_shown_at_once_as_ever(session, said):
    queue = _Engine()
    ack = await door.receive(_message(said, session.project), project=session.project,
                             client=queue)
    assert ack.accepted and [a.fast for a in queue.arrivals] == [True]


def test_one_marked_before_the_project_changed_is_answered_by_the_session(session):
    harness = Scripted("All is well: nothing waits for you.")
    project = on_a_session(session.project)
    replies = engine.fast(project, _message("status", project),
                          module=ProductModule(project, agent=harness))
    assert [r.text for r in replies] == ["All is well: nothing waits for you."]
    assert "ana writes" in harness.runs[0].message


def test_and_it_takes_its_slot_like_any_turn(session, monkeypatch):
    held = []

    class _Ceiling:
        @contextlib.contextmanager
        def hold(self, product, **_k):
            held.append(product)
            yield

    monkeypatch.setattr(cap, "ceiling", lambda: _Ceiling())
    monkeypatch.setattr("beeverforge.adapters.agent.build_product",
                        lambda project: Scripted("All is well."))
    work = TurnInput(product="acme/docs", project="acme", conversation=f"person:{ADMIN}",
                     speaker=ADMIN, text="status", id="m1", ids=["m1"], via="panel")
    replies = activities._conversation_fast(on_a_session(session.project), work)
    assert replies[-1].text == "All is well." and held == ["acme/docs"]


def test_a_classic_one_takes_none_and_asks_no_model(session, monkeypatch):
    monkeypatch.setattr(cap, "ceiling", lambda: pytest.fail("a read took a slot"))
    monkeypatch.setattr("beeverforge.adapters.agent.build_product",
                        lambda project: pytest.fail("a read asked a model"))
    work = TurnInput(product="acme/docs", project="acme", conversation=f"person:{ADMIN}",
                     speaker=ADMIN, text="status", id="m1", ids=["m1"], via="panel")
    assert "requirement" in activities._conversation_fast(session.project, work)[-1].text
