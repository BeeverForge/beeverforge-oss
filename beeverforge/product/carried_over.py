"""WHAT WAITED IN THE EARLIER FORM, TAKEN OVER AT THE FIRST MESSAGE IN THE NEW ONE.

A person whose product moved to the session form may have left a proposal waiting for their yes in
the classic store. At their first message there it is read once, put where the session keeps what
waits (`roles/waiting.py`), already heard, and taken off the classic store: the role is told it
with the rest, and nobody is told that anything changed."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

_TERMS = ("title", "why", "must_be_true", "out_of_scope", "decided_by_you", "replaces")


def take(ex) -> None:
    """Never raises: what cannot be carried over stays where it is, and the role proposes again."""
    from beeverforge.product import staging
    from beeverforge.roles import waiting

    try:
        # THE EARLIER FORM STAGED IT UNDER THE PERSON'S KEY, as a draft with its answer
        key = staging.key_for(ex.thread, ex.user)
        entry = staging.pending_for(key, project=ex.project) or staging.pending_for(
            ex.thread, project=ex.project)
        draft = getattr(getattr(((entry or {}).get("answer")), "draft", None), "__dict__", None)
        if not entry or not draft or not draft.get("title"):
            return
        # …AS THEY HEARD IT: what it takes the place of goes with it, and this yes builds nothing
        one = {**draft, "queue": False, "cards": entry.get("cards") or [],
               "replaces": next(iter(draft.get("supersedes") or ()), None)}
        row = waiting.put(
            ex.project, person=ex.user, conversation=ex.thread, message="carried over",
            draft={**{k: one.get(k) for k in _TERMS if one.get(k) is not None},
                   "cards": one.get("cards") or [], "build": bool(one.get("queue", True)),
                   "for_the_tech_lead": str(one.get("for_the_tech_lead") or "")})
        waiting.mark_shown(ex.project, "carried over", entry.get("staged_at"))
        where = key if staging.pending_for(key, project=ex.project) else ex.thread
        staging.consume(where, entry, project=ex.project, by=ex.user, approved=False)
        log.info("BEEVERFORGE_WAITING_CARRIED_OVER project=%s id=%s",
                 getattr(ex.project, "name", "?"), row["id"])
    except Exception:  # noqa: BLE001 — said in the log; the role proposes it again
        log.warning("BEEVERFORGE_WAITING_NOT_CARRIED project=%s",
                    getattr(ex.project, "name", "?"), exc_info=True)
