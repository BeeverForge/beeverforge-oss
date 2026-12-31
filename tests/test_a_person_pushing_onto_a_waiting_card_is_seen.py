"""A card that waits for a person, and a person pushes a commit onto its pull request.

The watch compares the pull request's head with the commit the review read; when they differ and
the newest commits are not the factory's, the verdict is marked out of date ONCE, on the card and
on the board, naming the commit and who made it as git records it (ADR-0003, "the verdict in front
of a person is of what is there"). No pass is used, nothing is read or armed, the branch is left.

PINNED HERE:

  * the activity, with REAL git (a repository in a temporary folder, the commits as `git log` says
    them) and a fake forge: a person's commit is found with its author; the factory's own are not;
    a head that is the one read, or a forge that cannot say, is "cannot tell" and answers nothing;
  * the real `JobWorkflow` in a time-skipping engine: one event however many rounds the watch makes,
    the verdict stale on the board, no pass; nothing written where nobody pushed; a failed lookup
    logged and the watch going on; a job whose history predates the step never asks.
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity

from beeverforge.adapters.forge.base import ChangeRefs, CommitHand
from beeverforge.contracts.checks import CiDecision
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    MergeCheckInput,
    OutsideCommit,
    WhoActsInput,
    WhoseCommitsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead.voice import NARRATION

pytestmark = pytest.mark.owns_its_engine

BOT = ("BeeverForge Bot", "bot@example.com")
JANE = ("Jane Human", "jane@example.com")


# ═══ the activity, on real git ══════════════════════════════════════════════════════════════════

def _git(where: Path, *args: str, who: tuple[str, str] = BOT) -> str:
    env_ = {"GIT_AUTHOR_NAME": who[0], "GIT_AUTHOR_EMAIL": who[1], "GIT_COMMITTER_NAME": who[0],
            "GIT_COMMITTER_EMAIL": who[1], "PATH": "/usr/bin:/bin:/usr/local/bin",
            "HOME": str(where), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    return subprocess.run(["git", *args], cwd=where, env=env_, check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(where: Path, name: str, who: tuple[str, str]) -> str:
    (where / name).write_text(name)
    _git(where, "add", name, who=who)
    _git(where, "commit", "-m", name, who=who)
    return _git(where, "rev-parse", "HEAD", who=who)


class _Forge:
    """A fake forge that answers from what git itself recorded: the commits of the branch, oldest
    first, with their author and committer fields as `git log` prints them."""

    def __init__(self, where: Path, *, fails: bool = False, head: str = ""):
        self.where, self.fails, self.pinned = where, fails, head

    def change_refs(self, *, pr):
        if self.fails:
            raise RuntimeError("the forge did not answer")
        return ChangeRefs(branch="b", base="main", head=self.pinned or _git(self.where, "rev-parse",
                                                                              "HEAD"))

    def commits(self, *, pr):
        rows = _git(self.where, "log", "--reverse", "--format=%H|%an|%ae|%cn|%ce").splitlines()
        return [CommitHand(sha=s, author_name=an, author_email=ae, committer_name=cn,
                           committer_email=ce)
                for s, an, ae, cn, ce in (r.split("|") for r in rows)]


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    return tmp_path


def _asked(monkeypatch, forge, read: str, known=()) -> OutsideCommit | None:
    monkeypatch.setattr(acts, "_forge_for", lambda project: forge)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: type("R", (), {"get": lambda s, n: n})())
    return asyncio.run(acts.a_commit_from_outside(WhoseCommitsInput(
        project="p", pr_url="https://x/pr/1", first_read=read, known=list(known))))


def test_a_commit_a_person_pushed_after_the_one_read_is_named_with_its_git_author(
        repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    theirs = _commit(repo, "b", JANE)
    assert _asked(monkeypatch, _Forge(repo), read) == OutsideCommit(
        commit=theirs, author="Jane Human <jane@example.com>")


def test_the_newest_commit_that_is_not_the_factorys_is_the_one_named(repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    _commit(repo, "b", JANE)
    newest = _commit(repo, "c", ("Joe Other", "joe@example.com"))
    _commit(repo, "d", BOT)
    assert _asked(monkeypatch, _Forge(repo), read).commit == newest


def test_the_factorys_own_commits_after_the_one_read_name_nobody(repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    _commit(repo, "b", BOT)
    assert _asked(monkeypatch, _Forge(repo), read) is None


def test_a_head_that_is_the_one_read_names_nobody(repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    assert _asked(monkeypatch, _Forge(repo), read) is None


def test_a_commit_the_factory_recorded_pushing_is_not_a_persons(repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    mine = _commit(repo, "b", JANE)
    assert _asked(monkeypatch, _Forge(repo), read, known=[mine]) is None


@pytest.mark.parametrize("how", ["the forge fails", "the head is not among the commits",
                                 "the commit read is not among them"])
def test_what_cannot_be_read_is_cannot_tell_and_names_nobody(repo, monkeypatch, how):
    read = _commit(repo, "a", BOT)
    _commit(repo, "b", JANE)
    forge = _Forge(repo, fails=how == "the forge fails",
                   head="f" * 40 if how == "the head is not among the commits" else "")
    asked = "e" * 40 if how == "the commit read is not among them" else read
    assert _asked(monkeypatch, forge, asked) is None


# ═══ the watch, in the engine ═══════════════════════════════════════════════════════════════════

READ_AT, THEIRS = "a" * 40, "b" * 40
GREEN = CiDecision(verdict="success", verified_on_the_forge=True)
_ASKED: list[WhoseCommitsInput] = []
_SAYS: list[WhoActsInput] = []
_ANSWER: list = [None]
_TRIES: list[int] = []


@activity.defn(name="a_commit_from_outside")
async def mock_outside(inp: WhoseCommitsInput) -> OutsideCommit | None:
    _ASKED.append(inp)
    _TRIES.append(activity.info().attempt)
    said = _ANSWER[0]
    if isinstance(said, Exception):
        raise said
    return said


@activity.defn(name="say_who_acts")
async def mock_who_acts(inp: WhoActsInput) -> bool:
    _SAYS.append(inp)
    return True


@activity.defn(name="complete_the_commit")
async def mock_complete(inp: MergeCheckInput) -> str:
    gate._MERGED.append(inp.pr_url)
    return ""


@activity.defn(name="the_commit_it_is_at")
async def mock_at(inp: MergeCheckInput) -> str:
    return READ_AT


MOCKS = [*after.MOCKS, mock_outside, mock_who_acts, mock_complete, mock_at]
PERSON = OutsideCommit(commit=THEIRS, author="Jane Human <jane@example.com>")


@pytest.fixture(autouse=True)
def _a_card_a_person_decides():
    head._fresh.__wrapped__()
    after._ours.__wrapped__()
    _ASKED.clear(), _SAYS.clear(), _TRIES.clear()
    _ANSWER[0] = None
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = GREEN, "blocked", False
    after._FIRST.update(read_commit=READ_AT, read_at=READ_AT)


@pytest.fixture
async def env():
    async for e in after.env.__wrapped__():
        yield e


async def _rounds(env, n: int = 8) -> None:
    for _ in range(n):
        await after._skips(env, after._A_MINUTE)


async def test_a_person_pushing_is_told_once_on_the_card_and_the_board_and_no_pass_is_used(env):
    _ANSWER[0] = PERSON
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await after._the_clock_runs(env, lambda: _SAYS)
        await _rounds(env)             # many rounds of the watch: still the one event

        assert [(s.said, s.why) for s in _SAYS] == [
            ("review.pushed", f"{THEIRS[:10]} by Jane Human <jane@example.com>")]
        stale = (await h.query(JobWorkflow.verdict))["stale"]
        assert THEIRS[:10] in stale and "Jane Human" in stale
        assert head._REPAIRS == [] and head._ADJUSTS == [] and head._READS == []
        assert after._HEALS == [] and after._ASKED == [] and gate._MERGED == []
        assert len(_ASKED) == 1 and _ASKED[0].first_read == READ_AT
        await h.terminate("done")


async def test_a_card_nobody_pushed_to_gets_no_event_while_it_waits(env):
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await _rounds(env)
        assert _ASKED and _SAYS == []
        assert not (await h.query(JobWorkflow.verdict)).get("stale")
        await h.terminate("done")


async def test_the_factorys_own_merge_asks_nothing_and_writes_nothing(env):
    head._AUTO[0], gate._MSTATE[0] = True, "clean"
    after._FIRST.pop("read_at")
    _ANSWER[0] = PERSON
    async with after._worker(env, MOCKS):
        done = await head._merged(await after._start_with(env))
    assert done.state.value == "merged" and gate._MERGED
    assert _ASKED == [] and _SAYS == []


async def test_a_lookup_that_failed_is_logged_writes_nothing_and_the_watch_goes_on(env):
    _ANSWER[0] = RuntimeError("the forge did not answer")
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await _rounds(env)
        assert len(_ASKED) > 1                   # asked again at each round: the watch went on
        assert set(_TRIES) == {1}                # and once in a round, which it does not hold up
        assert _SAYS == [] and not (await h.query(JobWorkflow.verdict)).get("stale")
        _ANSWER[0] = PERSON                      # and the next lookup that works is heard
        await after._the_clock_runs(env, lambda: _SAYS)
        assert [s.said for s in _SAYS] == ["review.pushed"]
        await h.terminate("done")


async def test_a_job_whose_history_predates_the_step_never_asks(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: False
                        if name == wf._A_PERSONS_PUSH_IS_SEEN else real(name))
    _ANSWER[0] = PERSON
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await _rounds(env)
        assert _ASKED == [] and _SAYS == []
        await h.terminate("done")


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_the_card_says_it_in_both_languages(language):
    said = NARRATION["review.pushed"][language].format(why="abc by Jane")
    assert "abc by Jane" in said
