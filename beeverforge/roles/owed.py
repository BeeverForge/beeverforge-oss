"""WHAT A REQUIREMENT IS STILL OWED AFTER A SESSION WROTE CARDS FOR IT (#1276, ADR-0061).

SAID ONCE AND WRITTEN NOWHERE. A card refused after the person's yes was one sentence in one reply,
and the next day nothing said that a part of what they agreed to had no card. The classic breakdown
keeps each one where the requirement is shown (`product/unfiled.py`); what a session files is kept
there too, in the same record, so the requirement, the list of what waits and the next writer of its
cards read it in the same place.

A PART LEAVES THE LIST WITH THE CARD THAT COVERS IT, whatever that card is called: the one it says
it `completes`, or the one whose title it has. A card that only resembles a part is taken for none
(one merged by mistake is a part nobody builds): its writer is told what is still listed and says.
Cards that waited for the part by its name wait for that card from then on.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace

from beeverforge.contracts.waiting import as_titled
from beeverforge.product.authoring import WriteResult
from beeverforge.roles.door_says import say

log = logging.getLogger("beeverforge.roles")


@dataclass(frozen=True)
class _Front:
    """A card as the record of parts reads one: its title, and the part it says it is."""

    title: str
    completes: str


def _front(card) -> _Front:
    """A card of a list, as a tool was given it or as it is drafted."""
    held = card if isinstance(card, dict) else vars(card)
    return _Front(" ".join(str(held["title"]).split()),
                  " ".join(str(held.get("completes") or "").split()))


def became(title: str, *, language, ref: str = "", existed: bool = False, why: str = "",
           found: str = "") -> WriteResult:
    """What became of one card, as a breakdown says it of a front."""
    if ref:
        return WriteResult(ok=True, ref=ref, existed=existed, front=title)
    why = why or say("unanswered", language)
    return WriteResult(ok=False, front=title, because=why, found=found,
                       detail=say("card.not", language, title=title, why=f": {why}"))


def none_written(module, requirement, cards: list, *, why: str, refusal: str = "") -> None:
    """A list that was refused whole: every card of it is a part with no card, each with what the
    refusal says of it."""
    language = getattr(module.project, "language", None)
    keep_owed(module, requirement, cards,
              [became(_front(card).title, language=language, why=why,
                      found=_said_of(refusal, n)) for n, card in enumerate(cards, 1)])


def not_started(project, number: int, *, why: str) -> None:
    """THE WORK OF AN AGREED REQUIREMENT THAT COULD NOT BE STARTED, kept where the requirement is
    shown, as a breakdown that ended whole keeps it: the requirement stands, the whole of it has no
    card yet, and the next breakdown is of the whole requirement. NEVER RAISES: the agreement stands
    and the log says that the record did not take it."""
    from beeverforge.product import unfiled

    try:
        unfiled.record(project, int(number), [WriteResult(ok=False, because=why, detail=why)])
    except Exception:  # noqa: BLE001 — said in the log; the requirement stands either way
        log.exception("BEEVERFORGE_ROLE_OWED_NOT_KEPT project=%s req=%s",
                      getattr(project, "name", "?"), number)


def _said_of(refusal: str, position: int) -> str:
    """What the refusal of a list says of its card `position` (`product_tools.checked_cards` writes
    one line a problem); the whole of it when it names no card."""
    lines = [line[2:] for line in refusal.splitlines() if line.startswith("- card ")]
    mine = [line for line in lines if re.match(rf"card {position}\b", line)]
    return " ".join(mine) if lines else refusal


def keep_owed(module, requirement, cards: list,
              results: list[WriteResult]) -> tuple[str, ...]:
    """What became of `cards`, one result each, put where a breakdown puts it, and the titles of
    the parts of the requirement that still have no card. NEVER RAISES: the cards stand, and a
    record that did not take it is said in the log."""
    from beeverforge.product import lacking, unfiled
    from beeverforge.product.module import _parts_missing, _the_waiting_are_settled

    number, project = int(requirement.number), module.project
    fronts = [_front(card) for card in cards]
    try:
        board = module._read_board(whole=True)[0] or []
        missing = _parts_missing(module, number, board, path=getattr(requirement, "path", ""))
        part = _the_part_each_is(project, requirement, fronts, [title for title, _, _ in missing])
        results = [replace(one, part=part.get(at, ""),
                           criterion=lacking.quote(board, one.ref, part[at])
                           if one.existed and at in part else "")
                   for at, one in enumerate(results)]
        unfiled.record(project, number, results, whole=False)
        if any(one.ok for one in results):
            _the_waiting_are_settled(
                module, requirement, board, missing,
                [card.model_copy(update={"completes": part.get(at, "")})
                 for at, card in enumerate(cards)],
                [front.title for front in fronts], results,
                tracker=module._tracker(), board=module._board())
    except Exception:  # noqa: BLE001 — the cards stand; only the record of what is missing failed
        log.exception("BEEVERFORGE_ROLE_OWED_NOT_KEPT project=%s req=%s",
                      getattr(project, "name", "?"), number)
        return ()
    there = {as_titled(one.part) for one in results if one.ok}
    return tuple(dict.fromkeys([
        *(title for title, _, _ in missing if as_titled(title) not in there),
        *(one.part or one.front for one in results if not one.ok)]))


def parts_with_no_card(module, requirement, board: list) -> str:
    """The parts of a requirement that have no card, as its writer reads them: each with why, and
    what the checks found. "" for none."""
    from beeverforge.product.module import _parts_missing

    missing = _parts_missing(module, int(requirement.number), board,
                             path=getattr(requirement, "path", ""))
    return "".join(["\n\n## Its parts that still have no card (the card that covers one says so "
                    "with `completes`)\n\n" if missing else "",
                    "\n".join(f"- “{title}”" + (f": {why}" if why else "")
                              for title, why, _cards in missing)])


def _the_part_each_is(project, requirement, fronts: list[_Front],
                      missing: list[str]) -> dict[int, str]:
    """`{the position of a card: the part of `missing` it is}`, one card for each part: by what it
    says it `completes`, word for word or in other words, or by its own title."""
    from beeverforge.product import lacking

    if not missing:
        return {}
    part = lacking.answers(fronts, missing)
    said = {front.completes: at for at, front in enumerate(fronts)
            if front.completes and at not in part}
    again = lacking.rewordings(
        said, [title for title in missing if title not in part.values()],
        ignore=lacking.domain_of(project, int(requirement.number), requirement.title))
    return part | {said[words]: title for words, title in again.items()}
