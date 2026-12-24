"""Refuse a manual start before it can touch another project's card."""

from __future__ import annotations

import logging
from typing import cast

from beeverforge.adapters.abilities import BOARD

log = logging.getLogger("beeverforge.start_scope")


def tracker_of(project):
    """The project's tracker with the pickup's credential: what a start reads its card with."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import tracker_token_for
    from beeverforge.factory import bot_token_provider_for

    token = tracker_token_for(project)
    return build_tracker(project, token=token,
                         token_provider=None if token else bot_token_provider_for(project,
                                                                                  "tracker"))


def refusal(project, ref: str) -> str:
    """A reason not to start, or an empty string after both reads succeed."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board.base import Scoped, StartScoped
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import axis_refusal, tracker_token_for
    from beeverforge.factory import bot_token_provider_for
    from beeverforge.product.voice import (
        card_outside_the_slice,
        card_start_credential_refused,
        card_start_unreadable,
    )
    from beeverforge.runtime import card_repo

    try:
        if why := axis_refusal(project, "tracker"):
            return card_start_credential_refused(ref=ref, why=why,
                                                 language=getattr(project, "language", None))
        token = tracker_token_for(project)
        provider = None if token else bot_token_provider_for(project, "tracker")
        board = build_board(project, token=token, token_provider=provider)
        if callable(BOARD.ask(board, "start_holds")):
            inside = cast(StartScoped, board).start_holds(ref)
        elif callable(BOARD.ask(board, "holds")):
            inside = cast(Scoped, board).holds(ref)
        else:
            inside = True
        if inside is False:
            named = BOARD.ask(board, "scope_named")
            return card_outside_the_slice(ref=ref, project=project.name,
                                          within=named() if callable(named) else "",
                                          language=getattr(project, "language", None))
        if inside is not True:
            raise RuntimeError("the board could not determine the card's scope")
        tracker = build_tracker(project, token=token, token_provider=provider)
        ticket = tracker.get_ticket(ref)
        held = card_repo.not_run_here(project, getattr(ticket, "belongs_to", None))
        if held is not None:
            return card_repo.said(project, held, ref=ref, door="start")
    except Exception as exc:  # noqa: BLE001 — unreadable is never permission to start
        log.warning("cannot check whether %s belongs to %s: %s", ref, project.name, exc)
        return card_start_unreadable(ref=ref, project=project.name,
                                     language=getattr(project, "language", None))
    return ""
