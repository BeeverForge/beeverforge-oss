"""A CRITERION ANOTHER CARD BUILDS IS THAT CARD'S TO VERIFY (#965).

A card can carry a criterion that needs what another card builds, and nothing here can execute it.
The plan held the merge for a person and, with a lane of one, every other card behind it. Where the
project merges by itself and that is all that holds the merge, the criterion is written into the
other card's acceptance criteria and recorded on this one; only then does the plan let it go.

WHICH criterion and WHICH card are the review's structured answer (`AcceptanceCheck.needs_card`).
That the card exists, is open and is another one is checked here, and nothing is taken on a guess:
a criterion that cannot be deferred holds the merge as before, and the hold says why."""

from __future__ import annotations

import logging

from beeverforge.contracts.run import Deferred, RunResult
from beeverforge.techlead.voice import NARRATION, say

log = logging.getLogger("beeverforge.deferred")


def defer(manifest, result: RunResult, ticket, tracker, *, project=None, profile=None,
          language=None) -> None:
    """Set `result.deferred` to what was written on the other cards, or `result.not_deferred` to
    what stopped it. Writes nothing unless deferring is what lets the merge go by itself. NEVER
    RAISES for a card or a tracker that does not answer."""
    from beeverforge.orchestrator.merge_policy import plan_of, should_auto_merge

    result.deferred, result.not_deferred = [], None
    if manifest.merge_policy != "auto" or not result.proofs:
        return
    plan = plan_of(result)
    open_ = {i for i, _why in plan.not_proven} | {*plan.undecided, *plan.unread}
    wanted = [Deferred(criterion=i + 1, card=card) for i, card in plan.elsewhere if i in open_]
    if not wanted or not should_auto_merge(
            manifest, result.model_copy(update={"deferred": wanted}), profile=profile):
        return
    here = str(ticket.id).strip().lstrip("#")
    # EVERY CARD IS LOOKED AT BEFORE ANY IS WRITTEN
    for one in wanted:
        why = "same" if one.card == here else ""
        if not why:
            try:
                state = str(getattr(tracker.get_ticket(one.card), "state", None) or "open")
                why = "closed" if state.lower() != "open" else _started(project, one.card)
            except Exception as exc:  # noqa: BLE001 — a card that cannot be read is not there
                log.warning("#%s could not be read to defer a criterion to it (%s)", one.card,
                            str(exc)[:160])
                why = "missing"
        if why:
            result.not_deferred = one.model_copy(update={"why": why})
            return
    texts, written = [c.text for c in ticket.acceptance_criteria], []
    for one in wanted:
        try:
            _write_there(tracker, one.card, texts[one.criterion - 1])
            _record_here(tracker, here, say(NARRATION, "job.deferred", language,
                                            criterion=one.criterion, card=one.card))
        except Exception as exc:  # noqa: BLE001 — what is not written is not deferred
            log.warning("criterion %s of #%s could not be deferred to #%s (%s)", one.criterion,
                        here, one.card, str(exc)[:160])
            result.not_deferred = one.model_copy(update={"why": "unwritten"})
            break
        written.append(one)
    # WHAT IS WRITTEN IS SAID, although a later one held the merge: both cards already carry it
    result.deferred = written


def may_be_written(decided_from: dict | None, commit: str | None) -> bool:
    """Whether a reading of `commit` may write a criterion on another card, as the job that asked
    for it says (`defers_at`): a job merges some commits and leaves the others to a person, and
    only it knows which. A job that says nothing leaves it to what the reading itself sees."""
    at = (decided_from or {}).get("defers_at")
    return at is None or commit in at


def _started(project, card: str) -> str:
    """`started` for a card the factory has taken up: its job reads its criteria when it begins, so
    one written after that would be verified by nobody. `unknown` where nothing says: no board, a
    card that is on no column, or a column the platform does not know. RAISES when the board cannot
    be read."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.adapters.board.columns import has_started
    from beeverforge.contracts.refs import board_key

    board = build_board(project) if project is not None else None
    if board is None:
        return "unknown"
    where = board.columns()
    if where is None:
        raise RuntimeError("the board could not be read")
    stage = stage_key(board, where.get(board_key(where, card), ""))
    if not stage:
        return "unknown"
    return "started" if has_started(stage) else ""


def _write_there(tracker, card: str, criterion: str) -> None:
    """Add `criterion` to `card`'s acceptance criteria, every other line as it was. Once."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product import card_text
    from beeverforge.product.authoring import proofs_follow_their_criteria
    from beeverforge.product.module import _with_the_bar

    ticket = tracker.get_ticket(card)
    read = str(getattr(ticket, "raw", "") or getattr(ticket, "body", "") or "")
    had = [c.text for c in parse_ticket_body(id="", title="", body=read,
                                             repo="").acceptance_criteria]
    flat = " ".join(criterion.split()).casefold()
    if any(" ".join(text.split()).casefold() == flat for text in had):
        return
    made, _before = _with_the_bar(read, [*had, criterion])
    card_text.write(tracker, f"#{card}", read, proofs_follow_their_criteria(read, made))


def _record_here(tracker, card: str, words: str) -> None:
    """The line on this card saying where the criterion went. Once."""
    said = tracker.comments(card) or []
    if not any(words in str(getattr(c, "body", "")) for c in said):
        tracker.comment(card, words)
