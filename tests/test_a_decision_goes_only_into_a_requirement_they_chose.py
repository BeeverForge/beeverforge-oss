"""A decision goes into an agreed requirement only when the person's message names it, or after the
platform showed them what would be written into which requirement and they said yes (#1276).

SEEN IN REHEARSAL. In the room: "@po qd se ordena por lugares e se volta atras no browser a ordem
perde-se. é um bug, regista". The session judged it a change and not a bug, and in that same turn,
with no yes, wrote a decision into an agreed requirement nobody had named, and filed a card. The
classic role filed the fault and touched no requirement. "Regista" on a bug report registers the
bug: what the role thinks changes a requirement, it says and asks.

The model that reads confirmations is stood in for, and says "approve" unless a test says
otherwise: what these prove holds when it reads the message wrong.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from tests.a_product_session import Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED

BUG = ("@po qd se ordena por lugares e se volta atras no browser a ordem perde-se. é um bug, "
       "regista")
RULE = "The order by seats is kept when the person goes back in the browser."


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _decisions(session: Session) -> str:
    req = session.desk().module(fresh=True).context().corpus.by_number(AGREED)
    return str(getattr(req, "body", "") or getattr(req, "text", "") or req)


def _decide(session: Session, desk, decision: str = RULE):
    return session.call(desk, "record_decision", requirement_number=AGREED, decision=decision)








SAID = "a ordem por lugares fica guardada ao voltar atrás"




