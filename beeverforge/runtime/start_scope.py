"""Refuse a manual start before it can touch another project's card."""

from __future__ import annotations

import logging
from typing import cast

log = logging.getLogger("beeverforge.start_scope")


def refusal(project, ref: str) -> str:
    """A reason not to start, or an empty string after both reads succeed."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import Scoped, StartScoped
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import axis_refusal, tracker_token_for
    from beeverforge.factory import bot_token_provider_for
    from beeverforge.product.voice import (
        card_belongs_elsewhere,
        card_outside_the_slice,
        card_start_credential_refused,
        card_start_unreadable,
    )
    from beeverforge.runtime.card_repo import runs_elsewhere

    try:
        if why := axis_refusal(project, "tracker"):
            return card_start_credential_refused(ref=ref, why=why,
                                                 language=getattr(project, "language", None))
        token = tracker_token_for(project)
        provider = None if token else bot_token_provider_for(project, "tracker")
        board = build_board(project, token=token, token_provider=provider)
        if callable(getattr(board, "start_holds", None)):
            inside = cast(StartScoped, board).start_holds(ref)
        elif callable(getattr(board, "holds", None)):
            inside = cast(Scoped, board).holds(ref)
        else:
            inside = True
        if inside is False:
            named = getattr(board, "scope_named", None)
            return card_outside_the_slice(ref=ref, project=project.name,
                                          within=named() if callable(named) else "",
                                          language=getattr(project, "language", None))
        if inside is not True:
            raise RuntimeError("the board could not determine the card's scope")
        tracker = build_tracker(project, token=token, token_provider=provider)
        ticket = tracker.get_ticket(ref)
        home = runs_elsewhere(project, getattr(ticket, "belongs_to", None))
        if home:
            here = ((project.forge.repo if project.forge else None)
                    or project.tracker.repo or project.name)
            return card_belongs_elsewhere("start", ref=ref, home=home, here=here,
                                          language=getattr(project, "language", None))
    except Exception as exc:  # noqa: BLE001 — unreadable is never permission to start
        log.warning("cannot check whether %s belongs to %s: %s", ref, project.name, exc)
        return card_start_unreadable(ref=ref, project=project.name,
                                     language=getattr(project, "language", None))
    return ""
