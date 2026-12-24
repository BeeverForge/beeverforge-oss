"""Who authorised a card to start, and when — and how that is taken back before it starts.

THE QUEUE IS THE AUTHORISATION, AND THE CARD'S RECORD IS WHO GAVE IT. A card in the pickup column
may start; nothing else may. What put it there is one transition of its record (`promoted`, ADR-0055
D4): the person, and the time. So there is one source for both, and a second list of approvals that
could disagree with the board does not exist.

IT IS GIVEN TO CARDS, NEVER TO A REQUIREMENT. A person confirms the exact cards they were shown;
a card filed under the same requirement a minute later was not among them, has no such transition,
and is born in the backlog. `authorise` takes card references and refuses anything else.

IT IS GIVEN AHEAD. A card may be authorised while the cards it waits for are still to be delivered:
it stays in the queue and starts when they are (`runtime/predecessors.py`), and no second approval
is asked for then.

AND TAKEN BACK BEFORE THE CARD STARTS (`revoke`). The move to the backlog is recorded, and the
record holds the card even when the board did not take the move: `taken_back` is asked by the
pickup, and `still_queued` once more after the card was checked and before any job of it exists —
a check can take minutes, and a person who changed their mind in them, or closed the card, has
changed it.

NEVER RAISES, and never answers "not taken back" for what could not be read: a read that failed is
said, and the card is not started until the next look.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger("beeverforge.runtime.authorised")

#: The events that put a card in the queue, or keep one that was there: what `standing` reads past.
_QUEUED = "promoted"
_TAKEN_OUT = "reordered"
_IN_THE_QUEUE, _IN_THE_BACKLOG = "todo", "backlog"


@dataclass(frozen=True)
class Authorisation:
    """`by` authorised the card at `at` — as its record says it."""

    by: str
    at: str


@dataclass(frozen=True)
class Given:
    """What came of authorising one card: `ok` and who and when, or why not, in a sentence."""

    card: str
    ok: bool
    by: str = ""
    at: str = ""
    detail: str = ""


@dataclass(frozen=True)
class Revoked:
    """What came of taking an authorisation back. `said` is the sentence the person reads."""

    card: str
    ok: bool
    said: str
    by: str = ""
    at: str = ""


# ── the record ──────────────────────────────────────────────────────────────────────────────────

def of(history) -> Authorisation | None:
    """Who authorised the card whose record is `history`, and when — None when nobody did, or when
    what came after sent it back to the backlog: taken back, refused by a check, skipped, stopped.
    Pure."""
    for row in reversed(getattr(history, "rows", ()) or ()):
        event, after = str(row.event or ""), str(row.after or "")
        if event == _QUEUED or (event == "filed" and after == _IN_THE_QUEUE):
            return Authorisation(by=str(row.by or ""), at=str(row.ts or ""))
        if after == _IN_THE_BACKLOG:
            return None
    return None


def taken_back(history) -> bool:
    """Whether a person took the card out of the queue and THE BOARD DID NOT TAKE THE MOVE: its
    record's last move is that one, and the placement failed. A card whose move landed and that is
    in the queue again was put back by hand on the board, which is its own authorisation. Pure."""
    move = getattr(history, "latest_move", None)
    if move is None or str(move.event or "") != _TAKEN_OUT \
            or str(move.after or "") != _IN_THE_BACKLOG:
        return False
    placed = next((move.outcome(i) for i, name in enumerate(move.effects)
                   if str(name).startswith("place")), "")
    return not placed.startswith("placed")


def _read(project, card: str):
    """The card's record, `None` on a deployment that keeps none. Raises when it cannot be read."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record

    try:
        sink = record.keyed_sink()
    except record.Unrecordable:
        return None
    return record.read(sink, str(getattr(project, "name", "") or ""), canonical_ref(card))


def standing(project, card: str) -> Authorisation | None:
    """`of`, read for `card` now. Raises when its record cannot be read: "nobody authorised it" is
    not an answer to give for that."""
    history = _read(project, card)
    return None if history is None else of(history)


# ── the pickup's two questions ──────────────────────────────────────────────────────────────────

def held_back(project, card: str) -> str:
    """Why `card`, in the queue, is not started for its authorisation — `""` when it may be."""
    try:
        history = _read(project, card)
    except Exception as exc:  # noqa: BLE001 — not known is not "nobody took it back"
        log.warning("BEEVERFORGE_AUTHORISATION_UNREAD %s#%s — its record could not be read (%s): "
                    "it is not started this time", getattr(project, "name", "?"), card,
                    str(exc)[:160])
        return "whether its authorisation still stands could not be read"
    return ("its authorisation was taken back, and the board has not taken the move yet"
            if history is not None and taken_back(history) else "")


def _closed(project, card: str, tracker=None) -> bool | None:
    """Whether the card's tracker says it is closed — None when it did not answer, said here."""
    from beeverforge.runtime.start_scope import tracker_of
    from beeverforge.util.causes import describe_whole

    try:
        if tracker is None:
            tracker = tracker_of(project)
        ticket = tracker.get_ticket(str(card).lstrip("#"))
    except Exception as exc:  # noqa: BLE001 — not read is not "still open"
        log.warning("BEEVERFORGE_AUTHORISATION_UNREAD %s#%s — the card could not be read again "
                    "before it started (%s): it is not started this time",
                    getattr(project, "name", "?"), card,
                    " ".join(describe_whole(exc, limit=300).split()))
        return None
    return str(getattr(ticket, "state", None) or "open").lower() == "closed"


def not_open(project, card: str, *, tracker=None) -> str:
    """Why a start by name of `card` does not go on, said to the person who asked — `""` when the
    card is open. Asked after the card was checked, which takes its time. A card nobody queued may
    be started by name, so the queue is not asked about."""
    from beeverforge.contracts.refs import ref_label

    closed = _closed(project, card, tracker)
    if closed is False:
        return ""
    return _words(project)["card_unread" if closed is None else "closed"].format(
        card=ref_label(card))


def still_queued(project, card: str, *, board=None, tracker=None) -> str:
    """Why `card` is not started after all, asked once more before any job of it exists — `""` when
    it is still open, still in the queue and nobody took it back. Read from the card and the board,
    so a person who closed or moved it on the vendor's own screen while it was being checked is
    heard too: on some boards a closed card stays in its column."""
    why = held_back(project, card) or _left_the_queue(project, card, board)
    if why:
        return why
    closed = _closed(project, card, tracker)
    if closed is None:
        return "the card could not be read again before it started"
    return "it was closed while it was being checked" if closed else ""


def _left_the_queue(project, card: str, board=None) -> str:
    """Why the board no longer has `card` in the queue — `""` when it does, or names no queue."""
    from beeverforge.adapters.board import build_polled_board
    from beeverforge.adapters.board.base import _polled_column
    from beeverforge.contracts.in_part import why_in_part
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.util.causes import describe_whole

    try:
        board = board if board is not None else build_polled_board(project)
        column = _polled_column(project, board) if board is not None else None
        if not column:
            return ""           # no board, or one that names no queue: there is nothing to ask
        want = canonical_ref(card).upper()
        found = board.items_in_status(column)
        queued = {canonical_ref(ref).upper() for ref in found}
        if want not in queued and (why := why_in_part(found)):
            raise RuntimeError(why)
    except Exception as exc:  # noqa: BLE001 — a board that did not answer is asked at the next look
        log.warning("BEEVERFORGE_AUTHORISATION_UNREAD %s#%s — the queue could not be read again "
                    "before it started (%s): it is not started this time",
                    getattr(project, "name", "?"), card,
                    # THE END IS KEPT: a `gh` failure opens with its whole query (#1466)
                    " ".join(describe_whole(exc, limit=300).split()))
        return "the queue could not be read again before it started"
    return "" if want in queued else "it was taken out of the queue while it was being checked"


# ── the two acts ────────────────────────────────────────────────────────────────────────────────

def authorise(project, cards, *, actor: str, via: str = "api", board=None,
              keys=()) -> list[Given]:
    """AUTHORISE EXACTLY `cards` TO START, in the order given — one answer per card, with who and
    when as its record holds them. Whatever each waits for, it goes in the queue and waits there.

    THE QUEUE'S OWN DOOR (`ProductModule.promote`): its gate — a product admin, or nobody — its
    record, its placement and its order. What is refused here is only what is not a card: a
    requirement, a title, a phrase. Those name cards that may not exist yet, and an approval is for
    the ones a person was shown. `keys` are the project keys of the board's cards
    (`refs.project_keys`), which a board keyed `REQ` needs: its `REQ-5` is a card."""
    from beeverforge.contracts.refs import canonical_ref, is_card_ref
    from beeverforge.product.module import ProductModule

    asked = list(dict.fromkeys(str(c).strip() for c in cards if str(c).strip()))
    named = {canonical_ref(c): c for c in asked if is_card_ref(c, keys)}
    words = _words(project)
    out = [Given(card=c, ok=False, detail=words["not_a_card"].format(given=c))
           for c in asked if not is_card_ref(c, keys)]
    if not named:
        return out
    results = ProductModule(project, via=via).promote(list(named), actor=actor, board=board)
    if not any(r.ref for r in results):
        # REFUSED FOR THE WHOLE LIST — the gate, or a board that is not there
        why = results[0].detail if results else words["nothing"]
        return out + [Given(card=c, ok=False, detail=why) for c in named]
    for result in results:
        card = canonical_ref(result.ref)
        if not result.ok:
            out.append(Given(card=card, ok=False, detail=result.detail))
            continue
        try:
            found = standing(project, card)
        except Exception as exc:  # noqa: BLE001 — it is queued; only who and when are not read back
            log.warning("BEEVERFORGE_AUTHORISATION_UNREAD %s#%s is queued, and its record could "
                        "not be read back (%s)", getattr(project, "name", "?"), card,
                        str(exc)[:160])
            found = None
        out.append(Given(card=card, ok=True, by=found.by if found else actor,
                         at=found.at if found else ""))
    return out


def revoke(project, card: str, *, actor: str, via: str = "api", tracker=None, board=None,
           state=None) -> Revoked:
    """TAKE BACK `card`'s authorisation before it starts: out of the queue and back in the backlog,
    recorded with who and when. The other cards of the queue keep their places, and what waits for
    this one goes on waiting.

    REFUSED for whoever may not authorise; for a card a job already holds — that is `stop`, which
    tells the job; for one that is not in the queue; and while whether a job holds it cannot be
    read. `state` is the card's real state when the caller has it (`card_state.of`)."""
    from beeverforge.contracts.refs import canonical_ref, ref_label
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.module import may_act, unauthorized_message
    from beeverforge.runtime import card_state

    ref = canonical_ref(card)
    words, shown = _words(project), ref_label(ref)

    def no(key: str) -> Revoked:
        return Revoked(card=ref, ok=False, said=words[key].format(card=shown))

    if not may_act(project, actor, via=via):
        return Revoked(card=ref, ok=False, said=unauthorized_message(project))
    state = state or card_state.of(project, ref, board=board, tracker=tracker)
    if state.live:
        return no("started")
    if state.kind == card_state.UNREADABLE:
        return no("unreadable")
    if state.stage != _IN_THE_QUEUE:
        return no("unreadable" if not state.stage else "not_queued")
    moved = transition(project, ref, CardEvent.REORDERED, by=actor,
                       why="its authorisation to start was taken back", tracker=tracker,
                       board=board)
    if moved.refused:
        return Revoked(card=ref, ok=False, said=str(moved.refused))
    landed = moved.outcome("place").startswith("placed")
    if not landed and not moved.recorded:
        return no("not_taken")          # neither the board nor the record holds it: nothing does
    # THE FACTORY MAY HAVE TAKEN IT IN THE SAME SECOND: asked again, so a person is never told a
    # card will not start while its job is starting
    after = card_state.of(project, ref, board=board, tracker=tracker)
    if after.live:
        return no("started")
    log.info("BEEVERFORGE_AUTHORISATION_TAKEN_BACK %s#%s by %s", getattr(project, "name", "?"),
             ref, actor)
    at = ""
    try:
        history = _read(project, ref)
        at = str(getattr(getattr(history, "latest_move", None), "ts", "") or "")
    except Exception as exc:  # noqa: BLE001 — it is taken back; only the time is not read back
        log.info("when %s was taken back could not be read (%s)", ref, str(exc)[:120])
    return Revoked(card=ref, ok=True, by=actor, at=at,
                   said=words["taken_back" if landed else "taken_back_unplaced"].format(
                       card=shown))


# ── the sentences ───────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "not_a_card": "“{given}” is not a card, so nothing was authorised by it: an authorisation "
                      "is for the exact cards you are shown, never for cards filed later.",
        "nothing": "Nothing was authorised.",
        "closed": "{card} is closed, so it was not started. Reopen it to start it.",
        "card_unread": "Whether {card} is still open could not be read just now, so it was not "
                       "started. Try again in a moment.",
        "started": "{card} has already started, so its authorisation cannot be taken back: ask for "
                   "the work on it to be stopped instead.",
        "not_queued": "{card} is not in the queue, so there is no authorisation to take back.",
        "unreadable": "Whether {card} has started could not be read just now, so nothing was "
                      "changed. Try again in a moment.",
        "not_taken": "The board did not take {card} out of the queue, so its authorisation still "
                     "stands. Try again in a moment.",
        "taken_back": "{card} will not start: its authorisation was taken back and it is in the "
                      "backlog. The other cards keep their places.",
        "taken_back_unplaced": "{card} will not start: its authorisation was taken back. The board "
                               "still shows it in the queue and the move is tried again by itself.",
    },
    "pt-BR": {
        "not_a_card": "“{given}” não é um cartão, então nada foi autorizado por ele: uma "
                      "autorização vale para os cartões exatos que você viu, nunca para cartões "
                      "criados depois.",
        "nothing": "Nada foi autorizado.",
        "closed": "O {card} está fechado, então não foi iniciado. Reabra o cartão para iniciá-lo.",
        "card_unread": "Não consegui ler agora se o {card} continua aberto, então ele não foi "
                       "iniciado. Tente de novo daqui a pouco.",
        "started": "O {card} já começou, então a autorização dele não pode ser retirada: peça para "
                   "parar o trabalho nele.",
        "not_queued": "O {card} não está na fila, então não há autorização para retirar.",
        "unreadable": "Não consegui ler agora se o {card} já começou, então nada foi alterado. "
                      "Tente de novo daqui a pouco.",
        "not_taken": "O quadro não tirou o {card} da fila, então a autorização dele continua "
                     "valendo. Tente de novo daqui a pouco.",
        "taken_back": "O {card} não vai começar: a autorização dele foi retirada e ele está no "
                      "backlog. Os outros cartões mantêm seus lugares.",
        "taken_back_unplaced": "O {card} não vai começar: a autorização dele foi retirada. O "
                               "quadro ainda o mostra na fila, e a mudança é tentada de novo "
                               "sozinha.",
    },
}


def _words(project) -> dict[str, str]:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, getattr(project, "language", None))


__all__ = ["Authorisation", "Given", "Revoked", "authorise", "held_back", "not_open", "of",
           "revoke", "standing", "still_queued", "taken_back"]
