"""What the refreshes left behind, remembered from one to the next: when it is normal, and when the
operators are told.

A refresh describes what its time allows and leaves the rest for the next one, so descriptions
behind after a round are normal: a backlog of thirty modules at two a round takes fifteen rounds,
and every round it is smaller. What is NOT normal is a number that does not go down — the same
modules undescribed round after round because the agent refuses them, or answers what cannot be
read, or no module owns the files a description cites, or no agent is configured at all — and a
number that grows, merges invalidating more than the rounds can describe. Each round said it only
in a gap of the bundle's manifest, which nobody reads.

So the bundle's manifest keeps a memory (`OkfManifest.behind`): each area behind, why and for how
many rounds, and how many rounds in a row their number did not go down. A round with nothing behind
clears it. When the number has not gone down for `STUCK_ROUNDS` rounds in a row, the operators are
told once, with the numbers and the reason per area, and not again until a round with nothing
behind ends the episode. The memory travels with the bundle, so it holds across workers and
restarts, where a notice remembered in a process would be said again by the next one.
"""

from __future__ import annotations

from collections.abc import Mapping

from beeverforge.knowledge.contracts import Behind, BehindArea

#: Rounds in a row the number behind may fail to go down before the operators are told.
STUCK_ROUNDS = 3

# Why an area is behind, as the memory records it — the notice says each in words
# (`runtime/ready.py::descriptions_behind_said`).
#: the agent's pass for it failed (an error, or a refusal)
REFUSED = "refused"
#: the agent answered, and its answer could not be read
UNREADABLE = "unreadable"
#: a description cites files no module of the map owns, so nothing can describe them again
UNOWNED = "unowned"
#: no agent is configured on this deployment to write a description
NO_AGENT = "no-agent"
#: the round's time, or its budget, ran out before it was reached
WAITING = "waiting"

REASONS = (REFUSED, UNREADABLE, UNOWNED, NO_AGENT, WAITING)


def remember(memory: Behind | None, now: Mapping[str, str], *,
             at: str) -> tuple[Behind | None, bool]:
    """The memory after a round that left `now` (`area → why`) behind, and whether the operators
    are to be told now. `at` is the round's `generated_at`."""
    if not now:
        return None, False
    before = memory.modules if memory is not None else {}
    shrank = memory is not None and len(now) < len(before)
    streak = 0 if shrank else (memory.not_shrinking if memory is not None else 0) + 1
    areas = {area: BehindArea(why=why, rounds=before[area].rounds + 1 if area in before else 1,
                              since=before[area].since if area in before else at)
             for area, why in sorted(now.items())}
    told = memory.told if memory is not None else False
    tell = streak >= STUCK_ROUNDS and not told
    return Behind(modules=areas, not_shrinking=streak, told=told or tell), tell


def by_reason(memory: Behind) -> dict[str, list[tuple[str, int]]]:
    """`why → [(area, rounds)]`, in `REASONS` order, the longest behind first."""
    out: dict[str, list[tuple[str, int]]] = {}
    for area, entry in memory.modules.items():
        out.setdefault(entry.why, []).append((area, entry.rounds))
    order = {why: i for i, why in enumerate(REASONS)}
    return {why: sorted(out[why], key=lambda a: (-a[1], a[0]))
            for why in sorted(out, key=lambda w: (order.get(w, len(order)), w))}


__all__ = ["NO_AGENT", "REASONS", "REFUSED", "STUCK_ROUNDS", "UNOWNED", "UNREADABLE", "WAITING",
           "by_reason", "remember"]
