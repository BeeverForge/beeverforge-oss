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
derived and wants the variable set. AND DOCTOR JUDGES THE WORKER'S ID: a doctor that is not the
worker — the panel's — asks the live worker through the engine (`the_workers_deployment`); with no
answer it cannot know the id, and refuses the setting. No record on disk is read: one the worker
could not overwrite would name an id it no longer uses.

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


def _this_is_the_worker() -> bool:
    """Whether this process is the worker, by the role its service declares (`BEEVERFORGE_ROLE`,
    set by `docker-compose.yml` on both halves)."""
    return (os.environ.get("BEEVERFORGE_ROLE") or "").strip().lower() == "worker"


def _ask_the_worker() -> tuple[str, bool]:
    """The live worker's answer, through the engine (`view.worker_claim_id`). Raises when it gave
    none. Run off any event loop — `doctor` runs in a thread of its own in the panel."""
    import asyncio

    # AN INSTALL WITHOUT THE ENGINE'S CLIENT has no worker to ask: the id is unknown, said as such
    try:
        from beeverforge.runtime.temporal import view as tv
    except ImportError as exc:
        raise RuntimeError(f"the engine's client is not installed here ({exc})") from exc

    async def ask() -> tuple[str, bool]:
        return await tv.worker_claim_id(await tv.connect())

    return asyncio.run(ask())


#: The live worker's last answer, `(when, answer)`, so one `doctor` asks once for every line and
#: project; kept for `_ANSWER_KEPT_FOR` seconds, never longer, so a restarted worker is asked again.
_answer: tuple[float, tuple[str, bool] | None] | None = None
_ANSWER_KEPT_FOR = 30.0


def forget_the_workers_answer() -> None:
    """Drop the kept answer, so the next question goes to the worker."""
    global _answer
    _answer = None


def the_workers_deployment() -> tuple[str, bool] | None:
    """`(id, configured)` — the id the WORKER claims cards as: this process's own when it is the
    worker, else THE LIVE WORKER'S ANSWER, asked through the engine. None when no worker answered:
    the caller must not take its own environment for the worker's, nor a record on disk, which a
    worker that could not overwrite it would leave naming an id it no longer uses."""
    import logging
    import time

    global _answer
    if _this_is_the_worker():
        return deployment_id(), deployment_id_configured()
    now = time.monotonic()
    if _answer is not None and now - _answer[0] < _ANSWER_KEPT_FOR:
        return _answer[1]
    try:
        named, configured = _ask_the_worker()
        said: tuple[str, bool] | None = (named, configured) if named.strip() else None
    except Exception as exc:  # noqa: BLE001 — no answer is an unknown id, said by the caller
        logging.getLogger(__name__).info("the worker did not say which id it claims cards as "
                                         "(%s)", str(exc)[:160])
        said = None
    _answer = (now, said)
    return said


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
