"""WHY PICKUP IS HELD, as the idle stop says it (`wakes.stops(held=...)`).

SEEN IN USE. A project's cards waited in the queue and the Tech Lead was told "nothing was built for
12 minutes", could not see why, queued the cards that were queued already, and reported a fault of
the platform. The log said: "pickup is held — the box has never been proven". Three things hold it,
and each is ended by a person with a command of their own: the project is switched off, its box was
never proved (or its proof ran out), or the poller is paused.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass

log = logging.getLogger("beeverforge.roles")


@dataclass(frozen=True)
class Held:
    """Why pickup is held, and the command that ends it."""

    cause: str
    command: str
    #: only a person may end it: the Tech Lead has nothing to do about it
    by_a_person: bool = True


def of(project, *, box: bool = True) -> Held | None:
    """What holds this project's pickup, or None when nothing does or it could not be read. Never
    raises. Without `box`, whose proof can take minutes to read, only what answers at once."""
    name = str(getattr(project, "name", "") or "")
    if not getattr(project, "enabled", True):
        return Held("the project is switched off, so nothing is picked up",
                    f"`beeverforge act enable -p {name}`")
    try:
        from beeverforge.box_prove import gate_reason
        from beeverforge.runtime.temporal.io import default_sandbox

        if why := gate_reason(project, sandbox=default_sandbox()) if box else "":
            return Held(f"its box is not proved: {why}", "")
    except Exception as exc:  # noqa: BLE001 — said; the idle stop is told without it
        log.info("could not read whether the box of %s is proved (%s)", name, str(exc)[:120])
    paused = _the_poller_is_paused()
    if paused:
        return Held(f"the poller is paused ({paused})", "`beeverforge poller resume`")
    return None


def of_the_cards(project, cards: Iterable[str]) -> Held | None:
    """What holds the first of `cards` that belongs to another repository of the product: that
    repository's box, when it is not proved (#1620). Such a card starts on its own repository's
    proof, never on the project's (`scan_todo`), and the reason was said to the log alone: the Tech
    Lead was told that nothing was built, guessed, and reported a fault of the platform. A card of
    the project's own repository asks nothing here: `of` answered for it. None when none is held or
    it could not be read. Never raises."""
    name = str(getattr(project, "name", "") or "")
    try:
        from beeverforge.box_prove import gate_reason
        from beeverforge.contracts.refs import ref_label
        from beeverforge.runtime.card_repo import _is_default_repo, _ref_repo, _without_userinfo
        from beeverforge.runtime.temporal.io import default_sandbox

        asked: dict[str, str | None] = {}
        for card in cards:
            repo, _bare = _ref_repo(project, str(card).lstrip("#"))
            if not repo or _is_default_repo(project, repo):
                continue
            if repo not in asked:
                asked[repo] = gate_reason(project, sandbox=default_sandbox(), repo=repo)
            if asked[repo]:
                return Held(f"{ref_label(card)} belongs to `{_without_userinfo(repo)}`, and the "
                            f"box of that repository is not proved: {asked[repo]}", "")
    except Exception as exc:  # noqa: BLE001 — said; the stop is told without it
        log.info("could not read whether the box of a queued card's repository of %s is proved "
                 "(%s)", name, str(exc)[:120])
    return None


def _the_poller_is_paused() -> str:
    """The note of a paused poller, "" when it runs or could not be read."""
    from beeverforge.floor import reading
    from beeverforge.runtime.temporal.standing import from_a_thread

    async def asked() -> dict:
        got = await reading.gather(want=("intake",))
        return got.intake or {}

    try:
        intake = from_a_thread(asked)
    except Exception as exc:  # noqa: BLE001 — an unread poller is not a paused one
        log.info("could not read whether the poller is paused (%s)", str(exc)[:120])
        return ""
    return str(intake.get("note") or "paused") if intake.get("known") and not intake.get("on") \
        else ""


def said(held: Held) -> str:
    return (f"Pickup is HELD, so this is no fault of the platform and nothing you can mend: "
            f"{held.cause}." + (f" It ends with {held.command}." if held.command else "")
            + " Only a person may do it.")
