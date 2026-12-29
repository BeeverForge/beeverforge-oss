"""A job waits for a credential store that cannot be reached, and ends at one that refuses.

THE INCIDENT. A job that had worked for almost three hours read its forge token again while the
deployment's credential store was restarting, which took about 40 seconds. The store's row raised,
the core read that as a refusal, and the job's last step was lost on the first attempt.

WHAT IS HELD HERE, through an installed store (`credential_store.<kind>`) that raises:

  1. a read a job is about to use is tried again, with a growing pause, until the store answers;
  2. past the bound the job stops with a sentence that says the store could not be reached;
  3. a store that refuses (`CredentialRefused`) ends the read at once, in the middle of a wait too;
  4. nothing is used in the credential's place meanwhile: no variable, no expired token, no `gh`;
  5. a token still inside its lifetime is handed out with no wait;
  6. only a job waits: not a page, not a quiet reader, not a thread that runs an event loop, and
     no lock is held through a wait.

No test here waits on real time: the clock and the sleep are the test's.
"""

from __future__ import annotations

import asyncio
import logging
import threading

import pytest
import test_a_forge_token_a_store_rotates_is_read_again as rotating
from temporalio.testing import ActivityEnvironment

from beeverforge import credentials
from beeverforge.adapters.agent import claude_code
from beeverforge.adapters.credential_store import patience
from beeverforge.adapters.credential_store import registry as store
from beeverforge.adapters.credential_store.base import CredentialRefused
from beeverforge.adapters.github_cli import LoginRefused
from beeverforge.adapters.sandbox.stopping import JobStopped, Stop
from beeverforge.api import contract
from beeverforge.runtime.temporal import activities as acts

_a_deployment_with_no_credential = rotating._a_deployment_with_no_credential
addon_store = rotating.addon_store
gh_calls = rotating.gh_calls

BOT, FIRST, SECOND, KIND = rotating.BOT, rotating.FIRST, rotating.SECOND, rotating.KIND
HARNESS = "CLAUDE_CODE_OAUTH_TOKEN"
WAIT_VAR = "BEEVERFORGE_CREDENTIAL_STORE_WAIT"
#: How long the store of the incident was away, in seconds.
A_RESTART = 40


class Clock(rotating.Clock):
    """The test's clock, which a sleep moves on; `slept` is every pause that was asked for."""

    def __init__(self) -> None:
        super().__init__()
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.delenv(WAIT_VAR, raising=False)
    monkeypatch.setattr(credentials, "_now", fake)
    return fake


@pytest.fixture
def in_a_job(clock, monkeypatch):
    """`in_a_job()`: the block a job's thread runs in, its clock and its sleep the test's."""
    monkeypatch.setattr(patience, "_now", clock)
    return lambda: patience.a_job_waits(sleep=clock.sleep)


@pytest.fixture
def away(addon_store, clock, monkeypatch):
    """`away(start, seconds, refuses=False)`: the store raises (or refuses) for that long, from
    `start` seconds into the job, and answers what it holds before and after."""
    held, asked = addon_store
    outage = {"from": 0.0, "until": 0.0, "refuses": False}

    def resolve(self, name):
        asked.append(name)
        if outage["from"] <= clock.now < outage["until"]:
            if outage["refuses"]:
                raise CredentialRefused(f"the rotating store seals {name}")
            raise ConnectionError(f"the credential {name} cannot be read just now")
        return held.get(name)

    monkeypatch.setattr(rotating.RotatingStore, "resolve", resolve)

    def set_it(start: float, seconds: float, *, refuses: bool = False) -> None:
        outage.update({"from": rotating.T0 + start, "until": rotating.T0 + start + seconds,
                       "refuses": refuses})

    return set_it


# ── 1 and 5. the job goes on ─────────────────────────────────────────────────────────────────────

def test_a_push_past_the_tokens_lifetime_waits_out_a_store_that_is_restarting(
        tmp_path, addon_store, clock, in_a_job, away, gh_calls):
    held, asked = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        held[BOT] = SECOND
        away(170 * 60, A_RESTART)
        clock.at(170)
        asked.clear()

        assert rotating._pushed_with(runner) == SECOND
        assert A_RESTART <= sum(clock.slept) <= A_RESTART + 15
        assert clock.slept == sorted(clock.slept) and len(clock.slept) < 10, clock.slept
        assert len(asked) <= 2 * (len(clock.slept) + 1), "asked more than once a pause"
        assert rotating._gh_with(runner, gh_calls) == (SECOND, SECOND)


def test_a_runner_composed_while_the_store_is_away_waits_for_its_credentials(
        tmp_path, addon_store, clock, in_a_job, away):
    held, _ = addon_store
    held[BOT] = FIRST
    away(0, A_RESTART)
    with in_a_job():
        assert rotating._pushed_with(rotating._runner(tmp_path)) == FIRST


def test_the_agents_own_token_is_waited_for_too(addon_store, clock, in_a_job, away, monkeypatch):
    held, _ = addon_store
    held[HARNESS] = "fictitious-harness-token"
    monkeypatch.delenv("BEEVERFORGE_AGENT_TOKENS", raising=False)
    away(0, A_RESTART)
    with in_a_job():
        assert [t["token"] for t in claude_code._load_agent_token_pool()] == [held[HARNESS]]
        # …and the look for a refused name, which is asked quietly, does not read one here
        away(clock.now - rotating.T0, A_RESTART)
        assert claude_code._refused_credentials() == {}


def test_a_token_inside_its_lifetime_is_pushed_with_no_wait(
        tmp_path, addon_store, clock, in_a_job, away):
    held, asked = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        away(10 * 60, 20 * 60)
        clock.at(10)
        asked.clear()
        for _ in range(10):
            assert rotating._pushed_with(runner) == FIRST
    assert clock.slept == [] and len(asked) <= 2


def test_a_read_that_failed_just_before_the_lifetime_ended_does_not_delay_the_next(
        tmp_path, addon_store, clock, in_a_job, away):
    """The minute between two failed reads ends with the lifetime: past it nothing is held, so the
    store that is back is asked, not waited for."""
    held, _ = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        away(59 * 60 + 30, 20)
        clock.now = rotating.T0 + 59 * 60 + 30
        assert rotating._pushed_with(runner) == FIRST
        held[BOT] = SECOND
        clock.at(60)
        assert rotating._pushed_with(runner) == SECOND
    assert clock.slept == []


def test_a_store_that_comes_back_between_the_two_asks_of_one_read_is_still_waited_for(
        tmp_path, addon_store, clock, in_a_job, monkeypatch):
    """One read of the pair asks it twice when the first ask fails. A store that is back for the
    second was read as one that holds nothing, which ends the job instead of asking again."""
    held, asked = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        held[BOT] = SECOND
        clock.at(70)
        asked.clear()

        def resolve(self, name):
            asked.append(name)
            if len(asked) == 1:
                raise ConnectionError("cannot be read just now")
            return held.get(name)

        monkeypatch.setattr(rotating.RotatingStore, "resolve", resolve)
        assert rotating._pushed_with(runner) == SECOND


# ── 2 and 4. the bound, and nothing in the credential's place ────────────────────────────────────

def test_past_the_bound_the_push_says_the_store_could_not_be_reached(
        tmp_path, addon_store, clock, in_a_job, away, gh_calls, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "fictitious-ambient-login")
    held, _ = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        away(70 * 60, 86400)
        clock.at(70)
        monkeypatch.setenv(BOT, "ghs_fictitious_variable")
        with pytest.raises(LoginRefused) as said:
            runner.forge.push_remote()

        assert "could not be reached" in str(said.value) and "refused" not in str(said.value)
        assert f"{KIND}:{BOT}" in str(said.value) and FIRST not in str(said.value)
        assert sum(clock.slept) == 300
        # the wait is not made again by every call after it
        clock.slept.clear()
        assert runner.forge._gh(["pr", "list", "--repo", "acme/widgets"]).returncode != 0
        assert clock.slept == [] and gh_calls == []


def test_a_token_read_again_after_a_wait_ran_out_is_waited_for_in_the_next_outage(
        tmp_path, addon_store, clock, in_a_job, away):
    held, _ = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        away(70 * 60, 10 * 60)
        clock.at(70)
        with pytest.raises(LoginRefused, match="could not be reached"):
            runner.forge.push_remote()
        clock.at(90)                    # the store is back, and the token is read again quietly
        assert rotating._pushed_with(runner) == FIRST

        held[BOT] = SECOND
        away(160 * 60, A_RESTART)
        clock.at(160)
        clock.slept.clear()
        assert rotating._pushed_with(runner) == SECOND
        assert sum(clock.slept) >= A_RESTART


def test_the_setting_is_not_published_as_a_credential():
    published, settings = contract.credential_and_environment_names()
    assert WAIT_VAR in settings and WAIT_VAR not in published


def test_past_the_bound_a_first_read_stops_the_job_with_the_same_sentence(
        addon_store, clock, in_a_job, away, monkeypatch):
    monkeypatch.setenv(HARNESS, "fictitious-variable")
    monkeypatch.setenv(WAIT_VAR, "90")
    away(0, 86400)
    with in_a_job():
        for waited in (90, 0):
            clock.slept.clear()
            with pytest.raises(RuntimeError, match="could not be reached") as said:
                store.stored(HARNESS)
            assert "refused" not in str(said.value) and "ConnectionError" in str(said.value)
            assert sum(clock.slept) == waited
        away(0, 0)
        assert store.stored(HARNESS) == "fictitious-variable", "a store that is back is asked"


@pytest.mark.parametrize(("raw", "bound"), [("0", 0), ("3600", 3600), ("3601", 300), ("-1", 300),
                                            ("inf", 300), ("nan", 300), ("soon", 300)])
def test_the_bound_is_a_setting_and_an_unusable_one_is_said(
        addon_store, clock, in_a_job, away, monkeypatch, caplog, raw, bound):
    monkeypatch.setenv(WAIT_VAR, raw)
    away(0, 1e9)
    with in_a_job(), pytest.raises(RuntimeError, match="could not be reached"):
        store.stored(HARNESS)
    assert sum(clock.slept) == bound
    assert (f"{WAIT_VAR}={raw!r} is not a number" in caplog.text) is (bound == 300)


# ── 3. a refusal ends the read ───────────────────────────────────────────────────────────────────

def test_a_store_that_refuses_is_not_waited_for(
        tmp_path, addon_store, clock, in_a_job, away):
    held, _ = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        away(70 * 60, 86400, refuses=True)
        clock.at(70)
        with pytest.raises(LoginRefused, match="was refused"):
            runner.forge.push_remote()
        assert store.lookup(BOT).refused and store.stored(BOT) is None
    assert clock.slept == []


def test_a_store_that_comes_back_refusing_ends_the_wait(
        tmp_path, addon_store, clock, in_a_job, away, monkeypatch):
    held, _ = addon_store
    held[BOT] = FIRST
    with in_a_job():
        runner = rotating._runner(tmp_path)
        away(70 * 60, 86400)
        clock.at(70)

        def sleep(seconds):
            away(70 * 60, 86400, refuses=True)
            Clock.sleep(clock, seconds)

        monkeypatch.setattr(clock, "sleep", sleep)
        with in_a_job(), pytest.raises(LoginRefused, match="was refused"):
            runner.forge.push_remote()
    assert len(clock.slept) == 1


# ── 6. who waits ─────────────────────────────────────────────────────────────────────────────────

def test_outside_a_job_an_expired_tokens_push_names_the_store_that_is_away(
        tmp_path, addon_store, clock, away):
    held, _ = addon_store
    held[BOT] = FIRST
    runner = rotating._runner(tmp_path)
    away(70 * 60, 86400)
    clock.at(70)
    with pytest.raises(LoginRefused, match="could not be reached"):
        runner.forge.push_remote()
    assert clock.slept == []


def test_a_quiet_reader_and_an_event_loop_never_wait_inside_a_job(
        addon_store, clock, in_a_job, away):
    away(0, 86400)

    async def on_the_loop():
        return store.lookup(BOT)

    with in_a_job():
        assert store.lookup(BOT, quiet=True).failed
        assert store.refusals((BOT,))
        assert asyncio.run(on_the_loop()).failed
    assert clock.slept == []


def test_no_lock_is_held_through_the_wait(tmp_path, addon_store, clock, in_a_job, away,
                                          monkeypatch):
    """Another thread of the job, or a page, that asks for the same token meanwhile is answered."""
    held, _ = addon_store
    held[BOT] = FIRST
    answered: list[str] = []

    def another_thread(runner):
        try:
            runner.forge.push_remote()
        except LoginRefused as exc:
            answered.append(str(exc))

    with in_a_job():
        runner = rotating._runner(tmp_path)
        away(70 * 60, A_RESTART)
        clock.at(70)

        def sleep(seconds):
            if not answered:
                asker = threading.Thread(target=another_thread, args=(runner,), daemon=True)
                asker.start()
                asker.join(timeout=10)  # returns at once: ten seconds is a deadlock's
                assert not asker.is_alive(), "the wait holds the token's lock"
            Clock.sleep(clock, seconds)

        monkeypatch.setattr(clock, "sleep", sleep)
        with in_a_job():
            assert rotating._pushed_with(runner) == FIRST
    assert answered and "could not be reached" in answered[0]


def test_the_wait_is_said_once_and_its_end_too(addon_store, clock, in_a_job, away, caplog):
    held, _ = addon_store
    held[BOT] = FIRST
    caplog.set_level(logging.INFO)
    away(0, A_RESTART)
    with in_a_job():
        assert store.stored(BOT) == FIRST
    said = [r.getMessage() for r in caplog.records if "asked again" in r.getMessage()]
    assert len(said) == 1 and WAIT_VAR in said[0], said
    assert any("answers again" in r.getMessage() for r in caplog.records)
    assert any(r.exc_info for r in caplog.records), "what the store raised is lost"
    assert FIRST not in caplog.text and "treated as a refusal" not in caplog.text


# ── the entry points a job runs in ───────────────────────────────────────────────────────────────

def test_a_jobs_activity_waits_and_one_that_is_not_a_jobs_does_not(
        addon_store, clock, in_a_job, away, monkeypatch):
    held, _ = addon_store
    held[BOT] = FIRST
    monkeypatch.setattr(acts, "_sleeps_hearing_the_stop",
                        lambda seconds, step="": clock.sleep(seconds))

    def run(**kw):
        away(clock.now - rotating.T0, A_RESTART)
        return ActivityEnvironment().run(
            acts._heartbeat_while, lambda: store.lookup(BOT), "acme#1", **kw)

    assert asyncio.run(run()).failed and clock.slept == []
    assert asyncio.run(run(stop=Stop())).value == FIRST and clock.slept


def test_a_stop_ends_the_wait_and_a_timed_out_attempt_keeping_its_work_does_not(monkeypatch):
    slept: list[float] = []
    now = [0.0]

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(acts.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(acts.time, "sleep", sleep)
    stop = Stop()
    held = acts._THE_STOP.set(stop)
    try:
        stop.request("this attempt ran past its time limit", keep=True)
        with stop.keeping() as keep:
            assert keep
            acts._sleeps_hearing_the_stop(4, "read a credential")
        assert slept == [4]
        with pytest.raises(JobStopped, match="read a credential"):
            acts._sleeps_hearing_the_stop(4, "read a credential")
        assert slept == [4]
    finally:
        acts._THE_STOP.reset(held)


@pytest.mark.parametrize("entry", ["the box program", "the attended driver"])
def test_a_job_outside_the_worker_waits_too(addon_store, clock, in_a_job, away, monkeypatch,
                                            entry):
    """A remote box's program and `beeverforge run` hold a job from its first credential on."""
    from beeverforge import cli
    from beeverforge.runtime import boxed_job, job_branch

    held, _ = addon_store
    held[BOT] = FIRST
    away(0, A_RESTART)
    monkeypatch.setattr(patience, "_sleep", clock.sleep)
    read: list[str | None] = []

    class Read(Exception):
        """The first credential was read; the rest of the job is not this test's."""

    def reads(*a, **kw):
        read.append(store.stored(BOT))
        raise Read

    if entry == "the box program":
        monkeypatch.setattr(boxed_job, "config_from_env", reads)
        monkeypatch.setattr(boxed_job, "_emit", lambda result: None)
        boxed_job.main()
    else:
        monkeypatch.setattr(job_branch, "for_a_new_job", reads)
        with pytest.raises(Read):
            cli._drive_one(None, "1", sandbox="worktree", image="")
    assert read == [FIRST] and clock.slept
