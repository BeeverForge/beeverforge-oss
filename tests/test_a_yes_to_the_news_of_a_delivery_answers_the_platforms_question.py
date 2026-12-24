"""A bare yes closes a delivery only where the last thing asked was whether it works (#1292).

SEEN IN A REVIEW. A session told of a delivery in its own words, in the place of the platform's
question: "The ledger lines are in the product now. Shall I plan the PDF export next?". The person
said yes, and the delivery was closed as working, by code.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from datetime import UTC, datetime

from beeverforge.memory import store, transcript
from beeverforge.memory.ledger import ACCEPTANCE, fold
from beeverforge.product import events, followup, last_asked
from beeverforge.product.speaker import sealed
from tests.a_product_session import ADMIN, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_a_session_answers_what_the_platform_asked import _asked_whether_it_works
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board

NEWS = "The ledger lines are in the product now."
ASKS = {code: followup.acceptance_question(None, language=code) for code in ("en", "pt-BR")}


def told(session: Session, news: str, *, ident: str = f"{events.DELIVERED}-1") -> None:
    """A delivery announced in the room, under its event's id, with `news`."""
    text, refused = session.call(session.desk(turn="card"), "write_cards", cards=[CARD],
                                 fault=True, requirement_number=AGREED)
    assert not refused, text
    _asked_whether_it_works(session, str(AGREED), issues=str(_board(session)[-1].number),
                            requester=sealed(ADMIN))
    session.clock = max(session.clock, datetime.now(UTC))
    mark = last_asked.mark(last_asked.ACCEPTANCE, str(AGREED))
    assert transcript.record(session.project, thread=ROOM, role="agent", text=news,
                             message_id=ident, at=session.tick().isoformat(), asks=mark)
    session.rows.append({"ticket": ROOM, "role": "agent", "ts": session.clock.isoformat(),
                         "extra": {"text": news, "id": ident, "asks": mark}})


def the_delivery(session: Session) -> str:
    [one] = [x for x in fold(store.read(session.project.name)) if x.kind == ACCEPTANCE]
    return "open" if one.waiting else one.outcome






