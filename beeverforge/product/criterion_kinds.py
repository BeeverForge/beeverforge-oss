"""Each criterion's proof, written on the card before it runs — and how the card will end, said.

PROOF AT THE SOURCE. Every acceptance criterion is proven by one of a closed set — a `test`, a
`gate:<name>`, a `reading`, an `after-merge` observation, a `manual-verify` accepted before the
start (`contracts/criteria.py`). Its writer names it (`proves_with`); for a criterion nobody named,
the start check — where the card is already read, before it is sized — decides it
(`readiness.proofs_of`) and writes it on the card THROUGH ITS DOOR, on EVERY card (it was only a
document card's, as `reading`/`check`): an `edited` transition, marked as the platform's own
annotation so it moves nothing on (`action_sessions.moved_on`), whose one comment says each proof
and HOW THE CARD WILL END (`readiness.how_it_ends`) — so a person learns at the start, never at
the end, that they will be asked. The run, the review and the merge read the proofs from the card;
nothing discovers them at the end.
"""

from __future__ import annotations

import logging
import re

from beeverforge.contracts.ticket import TECH_LEAD
from beeverforge.product import card_text
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.product.criterion_kinds")

#: WHO DECIDES A PROOF NOBODY NAMED: the Tech Lead, in the start check — the actor its other
#: start-check decisions write under (what a card waits for, what it delivers), with its voice in
#: the project's language (`voice._PLATFORM_ACTORS`).
BY = TECH_LEAD


def looks_inside_the_run(project, manifest) -> bool | None:
    """Whether a criterion of `project` seen after the merge may name an artefact: the project
    watches a pipeline AND its forge can list what a run of it published
    (`forge/registry.py::lists_what_a_run_published`). None when the forge could not be built to
    ask: not known, which judges nothing and decides as "no". NEVER RAISES."""
    from beeverforge.adapters.forge.registry import lists_what_a_run_published

    if getattr(manifest, "post_merge_deploy", None) is None:
        return False
    return lists_what_a_run_published(project)


def how_it_ends(project, ticket, manifest=None, folders=None) -> str:
    """The card's "how it ends" line, in the project's language: its proofs, the project's merge
    policy and watched pipeline, the requester who verifies by hand. `""` when its proofs are not
    all decided (it does not start). NEVER RAISES: a line that cannot be made is said in the log."""
    from beeverforge.contracts.ticket import requester_of
    from beeverforge.product import readiness

    try:
        folders = folders or readiness.docs_folders(manifest)
        watch = getattr(manifest, "post_merge_deploy", None)
        inside = looks_inside_the_run(project, manifest)
        return readiness.how_it_ends(
            ticket, readiness.proofs_of(ticket, folders, artefacts=inside), artefacts=inside,
            policy=str(getattr(manifest, "merge_policy", "auto") or "auto"),
            requester=str(requester_of(ticket) or ""),
            pipeline=str(getattr(watch, "workflow", "") or ""), folders=folders,
            language=getattr(project, "language", None))
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_HOW_IT_ENDS_UNSAID card=%s (%s)", getattr(ticket, "id", "?"),
                    str(exc)[:160])
        return ""


def proofs_said(proofs: list[str]) -> str:
    """`1 test · 2 reading · 3 after-merge: run` — each criterion's proof, numbered."""
    return " · ".join(f"{i} {p}" for i, p in enumerate(proofs, 1))


#: Why the last plan of a card could not be written, for the door that says so.
WHY_NOT: BoundedDict[tuple[str, str], str] = BoundedDict(256)
#: …and the cards that were TOLD they are held for it: only those are told it is over.
HELD: BoundedDict[tuple[str, str], bool] = BoundedDict(256)


def written_on_the_card(project, card: str, *, tracker, folders=None,
                        manifest=None) -> list[str] | None:
    """Decide the proofs `card`'s criteria do not name and write them on it through its door, the
    door's one comment carrying each proof and how the card will end — on any card. Returns what
    was written (`proves_with`, in order); `[]` when there was NOTHING TO WRITE (every criterion
    already named its proof — a card that does not start either way); `None` — said in the log by
    name (`BEEVERFORGE_CRITERION_KINDS_NOT_WRITTEN`) — when there was something to write and it
    could NOT be (H, #1294): the two must not read alike, or a card starts with no plan at all.
    NEVER RAISES."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product import readiness
    from beeverforge.product.authoring import with_proves_with

    ref = canonical_ref(card)
    folders = folders or readiness.docs_folders(manifest)
    try:
        ticket = tracker.get_ticket(ref)
        proofs = readiness.proofs_to_write(ticket, folders,
                                           artefacts=looks_inside_the_run(project, manifest))
        if not proofs:
            return []
        body = with_proves_with(getattr(ticket, "raw", "") or "", proofs)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.warning("BEEVERFORGE_CRITERION_KINDS_NOT_WRITTEN card=%s (%s) — it runs as it is",
                    ref, str(exc)[:160])
        WHY_NOT[(getattr(project, "name", ""), ref)] = str(exc)[:200]
        return None
    lost: list[str] = []

    def act():
        try:
            card_text.write(tracker, ref, getattr(ticket, "raw", "") or "", body)
        except Exception as exc:  # noqa: BLE001 — the door answers it, nothing is recorded
            lost.append(str(exc)[:160])
            return "not written"
        return None

    from beeverforge.techlead import voice as tl_voice

    note = tl_voice.say(tl_voice.NARRATION, "proofs.decided", getattr(project, "language", None),
                        proofs=proofs_said(proofs),
                        ends=how_it_ends(project, ticket, manifest, folders)).strip()
    try:
        moved = transition(project, ref, CardEvent.EDITED, by=BY, act=act, tracker=tracker,
                           facts={"note": note, "annotated": True})
    except Exception as exc:  # noqa: BLE001 — see the docstring
        lost.append(str(exc)[:160])
        moved = None
    if lost or moved is None or moved.refused or getattr(moved, "answer", None) is not None:
        log.warning("BEEVERFORGE_CRITERION_KINDS_NOT_WRITTEN card=%s (%s) — it runs as it is", ref,
                    (lost[0] if lost else getattr(moved, "refused", "") or "refused"))
        WHY_NOT[(getattr(project, "name", ""), ref)] = (
            lost[0] if lost else getattr(moved, "refused", "") or "refused")
        return None
    log.info("BEEVERFORGE_CRITERION_KINDS_WRITTEN card=%s proofs=%s", ref, ",".join(proofs))
    return proofs


#: THE ANSWER'S OWN STATUS AND WORDS, never a number or a word of the card: a work item 403, a key
#: `SHOP-401` or a field named "Permission granted" is the card's, and its people mend it
_ACCOUNT = re.compile(r"(?:→|failed:|HTTP)\s*40[13]\b|\b(?:forbidden|unauthori[sz]ed|"
                      r"not authori[sz]ed|access denied|tf237111|tf400813|"
                      r"do(?:es)? not have permissions?)\b", re.IGNORECASE)


def refused_for_the_factorys_account(why: str) -> bool:
    """Whether the tracker refused the write for who is writing — the factory's own account may
    not edit the card — which is the operators' to mend, and none of the card's people's."""
    return bool(_ACCOUNT.search(str(why or "")))
