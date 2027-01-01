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

A CLAIM NEVER OUTLIVES ITS WORK SILENTLY (#750). A card held by a job that is gone is unpickable for
every other deployment sharing the board, and no clock decides ownership here, so it would stay
held for ever. So:

- the job releases its own claim at its one exit (`JobWorkflow.run`), on every ending but a park
  a person is answering — on hold, needs refinement, blocked — which keeps the card;
- a stopped job, whose workflow is terminated and runs no code, is released by its worker
  (`ClaimReleaseWorkflow`), as is a closed card;
- a card the same deployment starts again with a fresh run (a person moved it back to the pickup
  column) has its old claim released by the new job, which claims it again in its own name;
- at boot the worker releases every claim it holds for a job that is gone — its run not running
  in its namespace, and its card not parked on a person, as the card's journal says
  (`claim_kept`) — naming the run each names (`release_orphans`), and `doctor` lists such claims
  before anybody asks;
- an operator releases any claim by hand (`claim_release`), audited with its previous holder.

ONLY ITS OWN, everywhere but that last row: a release names the holder it expects — deployment
and run — and a claim another deployment, or another run of this one, holds is never touched
(`base.release_card`).
"""

from __future__ import annotations

import logging
import os

from beeverforge.adapters.forge.base import (
    Claimed,
    ClaimVanished,
    HeldBy,
    Holder,
    Released,
    claim_card,
    claim_holder_of,
    claims_held,
    release_card,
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
    """`(the repository the claim is made in, the card inside it)` — the repository the card's REF
    names, `""` for the project's default (C-18), so a qualified card is claimed where its change
    lives. A card of the platform's own board is claimed in the project's own repository whichever
    its change is in: its number is the project's, and a sibling project's card of that number, in
    the other repository, is another card (#1288)."""
    from beeverforge.runtime.card_repo import _is_default_repo, as_spelled

    repo, bare = as_spelled(project, card)
    return ("" if _is_default_repo(project, repo) else repo), bare


def claim(project, card: str, holder: Holder, *, forge) -> Claimed | HeldBy:
    """Claim `card` of `project` for `holder` through `forge`. Raises `ClaimFailed` for anything
    that is neither a claim this deployment holds nor one another holds.

    A CLAIM RELEASED BETWEEN THE REFUSED CREATE AND THE HOLDER'S READ (a boot's release, an
    operator's) is asked for ONCE more; the second answer stands."""
    repo, bare = _where(project, card)
    try:
        return claim_card(forge, bare, holder, repo=repo)
    except ClaimVanished:
        return claim_card(forge, bare, holder, repo=repo)


def holder_of(project, card: str, *, forge) -> Holder | None:
    """Who holds `card`'s claim, or None when nobody does. Raises when it could not be read."""
    repo, bare = _where(project, card)
    return claim_holder_of(forge, bare, repo=repo)


def release(project, card: str, me: Holder | None, *, forge) -> Released | HeldBy | None:
    """Release `card`'s claim of `project` as `me` — only its own (`base.release_card`); `me=None`
    is the operator's release, whatever the holder."""
    repo, bare = _where(project, card)
    return release_card(forge, bare, me, repo=repo)


def release_any(project, card: str, *, forge) -> Released | HeldBy | None:
    """THE OPERATOR'S RELEASE, whatever the holder — only the audited `claim_release` row calls
    this; every other release names the holder it expects (`release`)."""
    return release(project, card, None, forge=forge)


def held_by(project, deployment: str, *, forge) -> list[tuple[str, Holder]]:
    """The claims of `project`'s own repository that `deployment` holds: `(card, holder)`, the
    holder naming the run that took each — the run a release then names. Raises when the claims
    could not be listed. ONLY THE PROJECT'S DEFAULT REPOSITORY: a card qualified with another
    repository (`acme/web#9`) is claimed there, and is released by its job's own exit or by
    `claim_release`; nothing in the registry lists every repository a board routes to."""
    return [(card, holder) for card, holder in claims_held(forge, repo="")
            if holder.deployment == deployment]


async def claim_kept(client, project, card: str, holder: Holder) -> bool | None:
    """Whether `holder`'s claim on `card` is still its job's to keep: True, False when it is a job
    that is gone (released at boot, listed by doctor), None when that could not be told — never
    read as gone (lesson §2).

    KEPT WHILE ITS RUN RUNS: the card's `JobWorkflow` is running and its chain began with the run
    the claim names (`view.chain_of`). Only a workflow id's LATEST run can be running, so a claim
    naming another run is a job that is gone — the running one claims in its own name.

    AND KEPT WHILE ITS JOB IS PARKED ON A PERSON: the job ended on hold, needs refinement or blocked
    (`contracts.state.KEEPS_ITS_CLAIM`) and kept the claim at its exit. That ending is read from
    the CARD'S JOURNAL (`query.last_ending`), the line the job's own exit wrote
    (`record_outcome`) — not from the engine, which forgets a closed job after its retention
    window, so a card parked for a week would be read as gone at the worker's next restart.

    A CANCELLED JOB IS NO PARK, though it is journalled `on_hold` (`A_CANCELLED_JOB`): its exit
    released its claim, so a claim it left behind is one whose release failed — gone, and freed."""
    import asyncio

    from temporalio.service import RPCError, RPCStatusCode

    from beeverforge.contracts.state import A_CANCELLED_JOB, KEEPS_ITS_CLAIM
    from beeverforge.observability.query import last_ending
    from beeverforge.runtime.temporal import view as tv

    log = logging.getLogger(__name__)
    try:
        described = await tv.job_handle(client, project.name, card).describe()
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            log.info("whether %s#%s has a job running could not be read (%s)", project.name, card,
                     str(exc)[:160])
            return None
        described = None
    except Exception as exc:  # noqa: BLE001 — unread is None, said here
        log.info("whether %s#%s has a job running could not be read (%s)", project.name, card,
                 str(exc)[:160])
        return None
    if described is not None and tv.status_label(described.status) == "running":
        return tv.chain_of(described) == holder.run
    try:
        ended, why = await asyncio.to_thread(last_ending, project, card)
    except OSError as exc:
        log.info("the journal of %s#%s could not be read (%s)", project.name, card, str(exc)[:160])
        return None
    return ended in {state.value for state in KEEPS_ITS_CLAIM} and why != A_CANCELLED_JOB


async def orphans(project, deployment: str, *, forge, client) -> list[tuple[str, Holder]]:
    """The claims of `project` that `deployment` holds for a job that is gone (`claim_kept`
    False): `(card, holder)`. A claim whose job could not be read is not one: it is kept. Raises
    when the claims could not be listed."""
    import asyncio

    held = await asyncio.to_thread(held_by, project, deployment, forge=forge)
    return [(card, holder) for card, holder in held
            if await claim_kept(client, project, card, holder) is False]


async def release_orphans(client) -> list[str]:
    """AT THE WORKER'S BOOT, beside its polling: release every claim this deployment holds for a job
    that is gone — its run not running in this namespace, and its card not parked on a person
    (`claim_kept`) — one `BEEVERFORGE_CLAIM_RELEASED_AT_BOOT` line each; `project#card` for each
    released. Only projects that share their board are read; a project whose claims could not be
    listed is said and skipped, and a claim the forge refuses to release is one
    `BEEVERFORGE_CLAIM_NOT_RELEASED_AT_BOOT` line: the others are still tried.

    EACH RELEASE NAMES THE HOLDER IT LISTED, deployment AND run (`base.release_card` matches it
    exactly, and the forge's delete is conditional on the claim it read): a job of this deployment
    that claimed the card again between the listing and the release holds it under another run,
    and its claim is never removed."""
    import asyncio

    from beeverforge.registry import ProjectRegistry

    log = logging.getLogger(__name__)
    me = deployment_id()
    released: list[str] = []
    for project in ProjectRegistry().list():
        if not shared_board(project):
            continue
        try:
            from beeverforge.runtime.temporal.activities import _forge_for

            forge = _forge_for(project)
            for card, holder in await orphans(project, me, forge=forge, client=client):
                try:
                    said = await asyncio.to_thread(release, project, card, holder, forge=forge)
                except Exception as exc:  # noqa: BLE001 — one refusal must not keep the others held
                    log.warning("BEEVERFORGE_CLAIM_NOT_RELEASED_AT_BOOT %s#%s held by %s was not "
                                "released (%s) — doctor lists it, and `claim_release` frees it",
                                project.name, card, holder, str(exc)[:200])
                    continue
                if isinstance(said, Released):
                    log.warning("BEEVERFORGE_CLAIM_RELEASED_AT_BOOT %s#%s held by %s, a job that "
                                "is gone — released", project.name, card, said.holder)
                    released.append(f"{project.name}#{card}")
        except Exception as exc:  # noqa: BLE001 — a forge that does not answer must not stop a boot
            log.warning("the claims %s holds in %s could not be reconciled at boot (%s) — doctor "
                        "lists them, and `claim_release` frees one", me, project.name,
                        str(exc)[:200])
    return released


def orphans_now(project) -> list[str] | None:
    """For `doctor`: the cards of `project` whose claim THE WORKER'S deployment holds for a job
    that is gone (`claim_kept`) — None when that could not be told (no worker answered its id, the
    engine or the forge did not answer). Run off any event loop."""
    import asyncio

    known = the_workers_deployment()
    if known is None:
        return None
    try:
        from beeverforge.runtime.temporal import view as tv
        from beeverforge.runtime.temporal.activities import _forge_for

        async def ask() -> list[str]:
            return [card for card, _ in await orphans(project, known[0],
                                                      forge=_forge_for(project),
                                                      client=await tv.connect())]

        return asyncio.run(ask())
    except Exception as exc:  # noqa: BLE001 — unread is None, said by doctor
        logging.getLogger(__name__).info("the claims of %s could not be listed (%s)",
                                         project.name, str(exc)[:160])
        return None
