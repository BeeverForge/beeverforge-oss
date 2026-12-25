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
    """What holds pickup for these cards. A card of another repository of the product starts on
    that repository's box proof, and one of the project's own on the project's (`scan_todo`): each
    card is asked of its own gate, and each gate once (#1620). The reason was said to the log
    alone: the Tech Lead was told that nothing was built, guessed, and reported a fault of the
    platform.

    A HOLD OF SOME CARDS IS NOT A HOLD OF THE QUEUE. Only when every card is held is it a person's
    to end: with one that is not, what keeps THAT one is still the Tech Lead's to find.

    With no card known to be of another repository it is `of`'s own answer. Never raises."""
    of_card = {card: _repository_of(project, card) for card in map(str, cards)}
    if not any(of_card.values()):
        return of(project)
    if whole := of(project, box=False):
        return whole
    held: dict[str, str] = {}
    for repo in {r for r in of_card.values() if r is not None}:
        if why := _gate_of(project, repo):
            held[repo] = why
    if not held:
        return None
    causes = []
    for repo, why in sorted(held.items()):
        named = ", ".join(_shown(c) for c, r in of_card.items() if r == repo)
        where = f"`{_without_secret(repo)}`" if repo else "the project's own repository"
        causes.append(f"{named} of {where}: the box of that repository is not proved: {why}")
    return Held("; ".join(causes), "", by_a_person=all(r in held for r in of_card.values()))


def _repository_of(project, card: str) -> str | None:
    """The other repository of the product this card belongs to, "" for the project's own, None when
    it could not be read."""
    from beeverforge.runtime.card_repo import _is_default_repo, _ref_repo

    try:
        repo, _bare = _ref_repo(project, card.lstrip("#"))
        return "" if not repo or _is_default_repo(project, repo) else repo
    except Exception as exc:  # noqa: BLE001 — said; an unread card is not called held
        log.info("could not read which repository card %s of %s belongs to (%s)", card,
                 getattr(project, "name", "?"), str(exc)[:120])
        return None


def _gate_of(project, repo: str) -> str:
    """Why the box of `repo` ("" the project's own) is not proved, "" when it is or was not read."""
    from beeverforge.box_prove import gate_reason
    from beeverforge.runtime.temporal.io import default_sandbox

    try:
        return gate_reason(project, sandbox=default_sandbox(), **({"repo": repo} if repo else {})) \
            or ""
    except Exception as exc:  # noqa: BLE001 — said; the stop is told without it
        log.info("could not read whether the box of %s of %s is proved (%s)",
                 _without_secret(repo) or "the project's own repository",
                 getattr(project, "name", "?"), str(exc)[:120])
        return ""


def _shown(card: str) -> str:
    from beeverforge.contracts.refs import ref_label

    return ref_label(card)


def _without_secret(repo: str) -> str:
    from beeverforge.runtime.card_repo import _without_userinfo

    return _without_userinfo(repo)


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
    if not held.by_a_person:
        return (f"Some of them are HELD, which only a person may end and nothing you can mend: "
                f"{held.cause}. That does not hold the others: find out what does.")
    return (f"Pickup is HELD, so this is no fault of the platform and nothing you can mend: "
            f"{held.cause}." + (f" It ends with {held.command}." if held.command else "")
            + " Only a person may do it.")
