"""At its start the worker releases the claims it holds for jobs that are gone. One release the
forge refuses leaves the others to be tried, and the worker takes its work while they run. A new
job that asks for a card while its old claim is being released still ends up holding it, or
leaving it to whoever took it."""

from __future__ import annotations

import asyncio
import logging

import pytest
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.forge.base import Claimed, ClaimFailed, HeldBy, Holder
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime import claims
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal import schedule
from beeverforge.runtime.temporal.io import ClaimInput
from tests.test_a_card_is_claimed_once_on_every_forge import AzureRepos, _local
from tests.test_a_claim_never_outlives_its_job import env, shared  # noqa: F401 — fixtures
from tests.test_an_openfactory_0_7_deployments_temporal_work_is_picked_up import (
    _boot_faked,
    _decided_upgrade,
    _Worker,
)


@pytest.mark.owns_its_engine
async def test_a_release_the_forge_refuses_is_named_and_the_others_are_still_released(
        env, shared, monkeypatch, caplog):  # noqa: F811
    caplog.set_level(logging.INFO)
    forge = shared.forge(None)
    for card in ("11", "12", "13"):
        forge.claim(card, Holder(deployment="deploy-a", run=f"r{card}"))
    unclaim, tried = forge.unclaim, []

    def refusing(card, holder, **kwargs):
        tried.append(card)
        if card == "12":
            raise ClaimFailed("the forge said no " + "x" * 5000)
        return unclaim(card, holder, **kwargs)

    forge.unclaim = refusing
    monkeypatch.setattr(act, "_forge_for", lambda project, **_how: forge)

    released = await claims.release_orphans(env.client)

    assert tried == ["11", "12", "13"], "the refused one is meant to be in the middle"
    assert released == ["p#11", "p#13"]
    assert [shared.holder(card) is None for card in ("11", "12", "13")] == [True, False, True]
    [refused] = [r.getMessage() for r in caplog.records
                 if "BEEVERFORGE_CLAIM_NOT_RELEASED_AT_BOOT" in r.getMessage()]
    assert "p#12" in refused and "the forge said no" in refused
    assert len(refused) < 600, "the forge's words are cut"


def _a_worker_that_boots(monkeypatch, *, release, polls):
    """`worker.main()` with its engine faked, `release` as the claims' reconcile and `polls` as
    what each of its workers does once it runs."""
    worker = _boot_faked(monkeypatch)
    monkeypatch.setattr(schedule, "decide_former", _decided_upgrade, raising=False)
    monkeypatch.setattr(claims, "release_orphans", release)
    monkeypatch.setattr(_Worker, "run", polls)
    return worker


async def test_the_worker_polls_while_a_release_is_unfinished_and_cancels_it_when_it_stops(
        monkeypatch):
    begun, never = asyncio.Event(), asyncio.Event()
    seen: list[str] = []

    async def release(client, **kwargs):
        begun.set()
        try:
            await never.wait()
        except asyncio.CancelledError:
            seen.append("release cancelled")
            raise

    async def polls(self):
        await begun.wait()
        seen.append("polling")

    worker = _a_worker_that_boots(monkeypatch, release=release, polls=polls)
    await asyncio.wait_for(worker.main(), timeout=10)

    assert seen[0] == "polling"
    assert seen[-1] == "release cancelled" and seen.count("release cancelled") == 1, (
        "the worker ended and left its reconcile running")


async def test_a_reconcile_that_fails_while_the_worker_polls_is_logged_and_stops_nothing(
        monkeypatch, caplog):
    polling, failed = asyncio.Event(), asyncio.Event()

    async def release(client, **kwargs):
        await polling.wait()
        failed.set()
        raise RuntimeError("the registry would not be read")

    async def polls(self):
        polling.set()
        await failed.wait()

    worker = _a_worker_that_boots(monkeypatch, release=release, polls=polls)
    await asyncio.wait_for(worker.main(), timeout=10)

    assert [r for r in caplog.records if r.levelno == logging.ERROR
            and "the registry would not be read" in r.getMessage()]


# ── a claim released while a new job asks for the card ───────────────────────────────────────

CLAIM = "refs/beeverforge/claims/10"
EARLIER = Holder(deployment="deploy-a", run="the-earlier-run")
NEW = Holder(deployment="deploy-a", run="the-new-run")
OTHER = Holder(deployment="deploy-b", run="their-run")


@pytest.fixture(params=["github", "azure devops", "local"])
def a_forge(request, shared, tmp_path):  # noqa: F811
    """`(forge, release)` of each forge that keeps claims: the card's claim is there, held by the
    earlier job, and `release()` takes it away as somebody else would."""
    if request.param == "github":
        forge, release = shared.forge(None), lambda: shared.refs.pop(CLAIM)
    elif request.param == "azure devops":
        repos = AzureRepos()
        forge, release = repos.azure(), lambda: repos.refs.pop(CLAIM)
    else:
        forge = _local(tmp_path)
        other = _local(tmp_path)   # another caller of the same board
        release = lambda: other.unclaim("10", EARLIER)  # noqa: E731
    forge.claim("10", EARLIER)
    return forge, release


def _released_before_the_read(forge, release, *, then_taken_by: Holder | None = None):
    """`forge` whose first holder read finds the claim released since the create was refused."""
    read, reads = forge.claim_holder, []

    def claim_holder(card, **kwargs):
        reads.append(card)
        if len(reads) > 1:
            return read(card, **kwargs)
        release()
        found = read(card, **kwargs)
        if then_taken_by:
            forge.claim(card, then_taken_by)
        return found

    forge.claim_holder = claim_holder
    return read


def _claim_for_the_new_job(forge):
    return claims.claim(ProjectRegistry().get("p"), "10", NEW, forge=forge)


def test_a_claim_released_while_it_was_asked_for_is_claimed_by_this_job(a_forge):
    read = _released_before_the_read(*a_forge)

    assert _claim_for_the_new_job(a_forge[0]) == Claimed(holder=NEW)
    assert read("10") == NEW


def test_a_claim_taken_by_another_deployment_meanwhile_is_answered_held(a_forge):
    read = _released_before_the_read(*a_forge, then_taken_by=OTHER)

    assert _claim_for_the_new_job(a_forge[0]) == HeldBy(holder=OTHER)
    assert read("10") == OTHER


def test_a_claim_gone_at_every_read_is_asked_twice_and_then_refused(a_forge):
    forge, _release = a_forge
    reads: list[str] = []
    forge.claim_holder = lambda card, **kwargs: reads.append(card)

    with pytest.raises(ClaimFailed):
        _claim_for_the_new_job(forge)
    assert len(reads) == 2


def test_a_claim_refused_for_want_of_permission_is_not_asked_again(shared):  # noqa: F811
    repos = AzureRepos()
    repos.refuse = "403: TF401027: You need the Git 'GenericContribute' permission"

    with pytest.raises(ClaimFailed, match="TF401027"):
        _claim_for_the_new_job(repos.azure())
    assert len(repos.bodies) == 1


async def _the_new_job_claims(monkeypatch, forge) -> str:
    monkeypatch.setattr(act, "_forge_for", lambda project, **_how: forge)
    return await ActivityEnvironment().run(
        act.claim_card, ClaimInput(project="p", issue="10", run=NEW.run))


def _a_release_that_fails(shared, forge, *, leaving: Holder | None):  # noqa: F811
    """`forge` whose release raises, with `leaving` as the card's claim when it does."""

    def unclaim(card, holder, **kwargs):
        if leaving != holder:
            shared.refs.pop(CLAIM)
            if leaving:
                forge.claim(card, leaving)
        raise ClaimFailed("the forge did not release it")

    forge.unclaim = unclaim


async def test_a_release_that_fails_on_a_claim_already_gone_leaves_the_job_holding_its_own(
        shared, monkeypatch):  # noqa: F811
    forge = shared.forge(None)
    forge.claim("10", EARLIER)
    _a_release_that_fails(shared, forge, leaving=None)

    assert await _the_new_job_claims(monkeypatch, forge) == ""
    assert shared.holder() == NEW


async def test_a_release_that_fails_on_a_claim_still_there_works_the_card_under_it(
        shared, monkeypatch):  # noqa: F811
    forge = shared.forge(None)
    forge.claim("10", EARLIER)
    _a_release_that_fails(shared, forge, leaving=EARLIER)

    assert await _the_new_job_claims(monkeypatch, forge) == ""
    assert shared.holder() == EARLIER


async def test_a_release_that_fails_on_a_card_another_deployment_took_leaves_it_to_them(
        shared, monkeypatch):  # noqa: F811
    forge = shared.forge(None)
    forge.claim("10", EARLIER)
    _a_release_that_fails(shared, forge, leaving=OTHER)

    assert await _the_new_job_claims(monkeypatch, forge) == str(OTHER)
    assert shared.holder() == OTHER
