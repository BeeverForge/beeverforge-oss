"""The product role's session gives no answer: the operators' notice is opened (#437) and the
person is told the team knows; the next answered turn closes it. A usage limit, which lifts by
itself, opens none. The notice used to be opened by the classic turn alone."""
from __future__ import annotations

import pytest

from beeverforge.ops import impediment
from beeverforge.product import voice
from tests.test_a_conversation_is_one_session_that_goes_on import World

KEY = "ghp_" + "a1B2" * 9


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch)
    made.opened, made.closed = [], []
    monkeypatch.setattr(impediment, "report", lambda project, cause, detail="", **k:
                        made.opened.append((cause, detail, k)) or "#7")
    monkeypatch.setattr(impediment, "resolved", lambda project, cause, evidence="", **k:
                        made.closed.append(cause) or True)
    return made


def _answer(world, text: str) -> str:
    reply, _ex = world.asks(text, ident=text)
    return reply if isinstance(reply, str) else reply.text


def test_a_failed_answer_opens_the_notice_and_the_next_answer_closes_it(world):
    world.plans({"fails": True, "say": f"API Error: refused for {KEY}"})
    text = _answer(world, "Is the export ready?")

    [(cause, detail, how)] = world.opened
    assert cause == impediment.PRODUCT_CANNOT_ANSWER and how == {"recheck": True}
    assert "API Error" in detail and KEY not in detail
    assert text == voice.cannot_answer(alerted=True, language="pt-PT") and world.closed == []

    world.plans({"say": "Yes, since Monday."})
    assert _answer(world, "And now?") == "Yes, since Monday."
    assert world.closed == [impediment.PRODUCT_CANNOT_ANSWER] and len(world.opened) == 1


def test_a_usage_limit_has_its_own_line_and_opens_none(world):
    world.plans({"fails": True, "say": "You've hit your usage limit · resets 10:30pm (UTC)"})

    assert "10:30pm (UTC)" in _answer(world, "Is the export ready?")
    assert world.opened == []
