"""A card claimed before its job works it, when deployments share one board (#749).

WHY. Two deployments, each with its own engine namespace, may register one project and its board
to add capacity. Inside one namespace the job's workflow id (`beeverforge-{project}-{issue}`)
refuses a second start; across two it refuses nothing, and the card leaves the pickup column only
at the job's first state, by a plain write. A board move that fails (a spent GraphQL budget) leaves
the card where it was, and the other deployment re-picks it on every tick: two jobs, one branch.

WHAT. A project that opts in (`Project.shared_board`) has every job claim its card FIRST, before
it moves or writes anything, through its forge's row (`adapters/forge/base.ClaimingForge`): a
create in the card's own repository that only one deployment can win. The deployment that wins
works the card; the other ends `claimed_elsewhere`, and its scans leave the card out.

WHO. A deployment is named by `deployment_id`: `BEEVERFORGE_DEPLOYMENT` when it is set — the
name its JSON log lines already carry — else its engine namespace and task queue. ASKED ON THE
WORKER ONLY (the claim activity, the scan): whoever starts a job stamps whether it claims
(`JobParams.shared_board`), never as whom, so a panel or a CLI run with another environment cannot
claim a card under a name the worker does not answer to. Two deployments on two engines that both
use the namespace `default` derive the SAME id, so `doctor` refuses a shared board whose id is
derived and wants the variable set.

ON THE ENGINE ONLY. The claim is the durable job's first step; a card worked without the engine
(the panel's non-durable `start`, `beeverforge run`, `beeverforge poll`) would claim nothing, so a
shared board refuses those doors (`refused_without_the_engine`).

WHAT IS NOT HERE: releasing a claim. A claim stays after its job ends, so a card its holder ran is
held by it until the claim is released; a card the same deployment starts again (a resume, a card
moved back to the queue) finds its own claim and is `Claimed`.
"""

from __future__ import annotations

import os

from beeverforge.adapters.forge.base import (
    Claimed,
    HeldBy,
    Holder,
    claim_card,
    claim_holder_of,
)
from beeverforge.observability.logs import DEPLOYMENT_VARIABLE


def deployment_id() -> str:
    """This deployment's stable id: `BEEVERFORGE_DEPLOYMENT` when set, else
    `<engine namespace>/<task queue>`."""
    named = (os.environ.get(DEPLOYMENT_VARIABLE) or "").strip()
    if named:
        return named
    from beeverforge.runtime.temporal import TASK_QUEUE

    space = (os.environ.get("TEMPORAL_NAMESPACE") or "").strip() or "default"
    return f"{space}/{TASK_QUEUE}"


def deployment_id_configured() -> bool:
    """Whether the id comes from configuration (`BEEVERFORGE_DEPLOYMENT`), not derived."""
    return bool((os.environ.get(DEPLOYMENT_VARIABLE) or "").strip())


def shared_board(project) -> bool:
    """Whether `project` claims each card before working it (`Project.shared_board`)."""
    return getattr(project, "shared_board", False) is True


def refused_without_the_engine(project) -> str:
    """The sentence a door that works a card WITHOUT the engine says for a project that shares its
    board, `""` for one that does not. Such a door claims nothing, so it could work a card another
    deployment holds; the remedy is the durable path, whose job claims first."""
    if not shared_board(project):
        return ""
    return (f"{project.name} shares its board with another deployment (shared_board), and only a "
            f"durable job claims a card before working it — start the card durably, on the "
            f"engine, or turn shared_board off if no other deployment works this board")


def _where(project, card: str) -> tuple[str, str]:
    """`(the repository the claim is made in, the card inside it)` — the card's own repository,
    `""` for the project's default (C-18), so a qualified card is claimed where its change lives."""
    from beeverforge.runtime.card_repo import _is_default_repo, _ref_repo

    repo, bare = _ref_repo(project, card)
    return ("" if _is_default_repo(project, repo) else repo), bare


def claim(project, card: str, holder: Holder, *, forge) -> Claimed | HeldBy:
    """Claim `card` of `project` for `holder` through `forge`. Raises `ClaimFailed` for anything
    that is neither a claim this deployment holds nor one another holds."""
    repo, bare = _where(project, card)
    return claim_card(forge, bare, holder, repo=repo)


def holder_of(project, card: str, *, forge) -> Holder | None:
    """Who holds `card`'s claim, or None when nobody does. Raises when it could not be read."""
    repo, bare = _where(project, card)
    return claim_holder_of(forge, bare, repo=repo)
