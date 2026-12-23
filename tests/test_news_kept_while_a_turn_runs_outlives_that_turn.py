# ruff: noqa: F811,F401
"""person.md, finding M (delta reading, cb14ac577): work a hand-over wrote can end WHILE a turn of
the PERSON'S holds the session — the news then waits (`roles/news.py`, `untold.jsonl`) for the
session to be free again. It must reach the NEXT message, never be thrown away under the turn that
was already composing its own answer when the news arrived."""
from __future__ import annotations

import threading

from beeverforge.product import engine
from beeverforge.product.module import ProductModule
from beeverforge.roles import news, places
from tests.a_scripted_session import Scripted
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ADMIN,
    ORDER,
    ROOM,
    _run_order,
    _the_start_check_is_ready,
    card,
    git_bed,
    handed,
    session,
    world,
    writes,
)

HERE = "room:news-outlives-turn"


def _say(world, harness, text: str):
    at = world.session.wrote(text, person=ADMIN, conversation=HERE)
    message = engine.Message(project="acme", conversation=HERE, speaker=ADMIN, text=text,
                             id=f"m-{at:%H%M%S%f}", at=at.isoformat(), context={})
    return engine.turn(world.project, message, module=ProductModule(world.project, agent=harness))


def test_work_that_ends_while_a_turn_runs_is_told_on_the_next_message(handed, monkeypatch):
    """The Tech Lead's hand-over ends ON THE WORKER while a person's turn holds the session; that
    turn's own answer was already written before the news came, so it cannot carry it — but the
    NEXT message must, not find `untold.jsonl` already deleted."""
    monkeypatch.setattr(news, "WAIT_S", 1)
    order = {**ORDER, "said": "the login page is slow", "asked_in": HERE, "channel": HERE}
    handed.product.plans.append("Here is the answer about something else.")

    def runs_the_hand_over_mid_turn(_turn, _call):
        # the Tech Lead's activity, ON THE WORKER, ends while THIS turn still holds the session
        t = threading.Thread(target=lambda: _run_order(
            handed, writes(card("Login: fast")), order=order, conversation=HERE, room=HERE))
        t.start()
        t.join()
        return "Here is the answer about something else."

    harness = Scripted(runs_the_hand_over_mid_turn)
    _say(handed, harness, "what about something else?")
    home = places.home(handed.project, HERE)
    assert news.untold(home), "the news arrived, and the turn that was already answering kept it"
    harness2 = Scripted("ok")
    _say(handed, harness2, "anything else?")
    given = harness2.runs[0].message
    assert "Login: fast" in given or "login page" in given.lower(), (
        "work finished while their turn ran was never told, to this message or any other")
