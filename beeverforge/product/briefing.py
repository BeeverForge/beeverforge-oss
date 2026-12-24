"""What holds a live job, and who is quoted the tech-lead's diagnosis as it wrote it: the two
definitions the card's state, the parked cards and the roles' tools read."""

from __future__ import annotations

#: Stopped, and waiting on a person to move — the jobs the tech-lead diagnoses.
PARKED = ("on_hold", "needs_refinement")
#: At a gate a person holds: a merge, a release to production.
AT_A_GATE = ("awaiting_your_merge", "awaiting_prod_approval")


def held_at(row: dict) -> str:
    """THE ONE DEFINITION OF A LIVE JOB HELD ON A PERSON, and of what holds it: `ladder.need_kind`'s
    word — `decision`, `merge`, `approval`, `rate_limit`, `wedged`, `impediment` — or "" for a job
    that is not held. Held is the engine's own flags (`ladder.waits_on_a_person`) or a state of
    `PARKED` or `AT_A_GATE`.

    SEEN ON A DEPLOYMENT: the card's state counted a job at its merge as held, the list a resume
    answers counted only `PARKED`, and "it is done" on a card at its merge read the first, handed
    the card to the second and was told the card was not stopped. The card's state
    (`card_state`), that list (`parked.parked_of`) and every act that sends a held card on read
    this, and what each does with the gate is its own."""
    from beeverforge.floor.ladder import need_kind, waits_on_a_person

    if not (waits_on_a_person(row) or str(row.get("state") or "") in (*PARKED, *AT_A_GATE)):
        return ""
    return need_kind(row)


def raw_for(person, *, private: bool) -> bool:
    """Whether the tech-lead's diagnosis is quoted as it wrote it: ONLY to an engineer of the
    product, and only in a conversation that is theirs alone (ADR-0052 D10). In a room everyone
    reads the reply; a client, an admin and a person nobody could name get the translated one."""
    from beeverforge.product.speaker import ENGINEER

    return bool(private) and getattr(person, "role", "") == ENGINEER
