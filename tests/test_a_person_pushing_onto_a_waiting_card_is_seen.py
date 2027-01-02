"""A card that waits for a person, and a person pushes a commit onto its pull request.

The watch compares the pull request's head with the commit the review read; when they differ and
the newest commits are not the factory's, the verdict is marked out of date ONCE, on the card and
on the board, naming the commit and who made it as git records it (ADR-0003, "the verdict in front
of a person is of what is there"). No pass is used, nothing is read or armed, the branch is left.

PINNED HERE:

  * the activity, with REAL git (a repository in a temporary folder, the commits as `git log` says
    them) and a fake forge: a person's commit is found with its author, pushed on top of what was
    read or in its place; the factory's own are not; what cannot be told is logged;
  * the real `JobWorkflow` in a time-skipping engine: one event however many rounds the watch makes,
    the verdict stale on the board, no pass; nothing written where nobody pushed; a failed lookup
    logged and the watch going on; a history recorded before the step replays and never asks;
  * BOTH TOGETHER, with the result the real `JobRunner` hands back on a project whose merge is a
    person's: the first tests filled `read_commit` and `read_at` by hand, which that road leaves
    empty, and so passed over a watch that never looked.
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

import asyncio
import functools
import logging
import os
import re
import subprocess
import unicodedata
from itertools import groupby, product
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
import test_walking_skeleton as skeleton
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.adapters.forge.base import ChangeRefs, CommitHand
from beeverforge.adapters.forge.local import LocalForge
from beeverforge.conformance.contract import (
    every_commit_of_a_change_is_listed_oldest_first_with_who_made_it,
)
from beeverforge.contracts import (
    AcceptanceCriterion,
    Manifest,
    RunResult,
    Ticket,
    ValidationResult,
)
from beeverforge.contracts.bot import BotIdentity
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.run import PassAccount
from beeverforge.orchestrator.only_the_factory_pushed import made_by
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    MergeCheckInput,
    OutsideCommit,
    ReviewPassInput,
    RunJobInput,
    WhoActsInput,
    WhoseCommitsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow, _the_commit_it_read
from beeverforge.techlead.voice import NARRATION
from tests import the_git_bed

pytestmark = pytest.mark.owns_its_engine
git_bed = the_git_bed.git_bed

#: the factory as it commits where a deployment names no other (`credentials.bot_identity`)
BOT = ("BeeverForge Bot", "beeverforge-bot@localhost")
JANE = ("Jane Human", "jane@example.com")


# ═══ the activity, on real git ══════════════════════════════════════════════════════════════════

def _git(where: Path, *args: str, who: tuple[str, str] = BOT,
         committed_by: tuple[str, str] | None = None, index: Path | None = None) -> str:
    by = committed_by or who
    env_ = {**os.environ, **({"GIT_INDEX_FILE": str(index)} if index else {}), "GIT_AUTHOR_NAME": who[0], "GIT_AUTHOR_EMAIL": who[1],
            "GIT_COMMITTER_NAME": by[0], "GIT_COMMITTER_EMAIL": by[1]}
    return subprocess.run(["git", *args], cwd=where, env=env_, check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(where: Path, name: str, who: tuple[str, str]) -> str:
    (where / name).write_text(name)
    _git(where, "add", name, who=who)
    _git(where, "commit", "-m", name, who=who)
    return _git(where, "rev-parse", "HEAD")


class _Forge:
    """A fake forge that answers from what git itself recorded: the commits of `branch` that are
    not its base's, oldest first, with their author and committer as `git log` prints them."""

    def __init__(self, where: Path, branch: str = "HEAD", *, fails: bool = False, head: str = ""):
        self.where, self.branch, self.fails, self.pinned = where, branch, fails, head
        self.says_its_head = True
        #: GitHub accepts an update of the branch and makes the commit afterwards: with `late`, the
        #: commit `_coming` shows from the next look of the watch on, not to who asked for it
        self.late, self.misses_a_read, self._coming = False, False, ""

    def change_refs(self, *, pr):
        if self._coming:
            self._shows()
        if self.fails:
            raise RuntimeError("the forge did not answer")
        return ChangeRefs(branch="b", base="main",
                          head=self.pinned or _git(self.where, "rev-parse", self.branch))

    def commits(self, *, pr):
        rows = _git(self.where, "log", "--reverse", "--topo-order",
                    "--format=%H|%an|%ae|%cn|%ce", f"main..{self.branch}").splitlines()
        return [CommitHand(sha=s, author_name=an, author_email=ae, committer_name=cn,
                           committer_email=ce)
                for s, an, ae, cn, ce in (r.split("|") for r in rows)]

    def pr_head_sha(self, *, pr):
        if self.misses_a_read:
            self.misses_a_read = False
            return ""
        return _git(self.where, "rev-parse", self.branch) if self.says_its_head else ""

    def _shows(self):
        _git(self.where, "update-ref", f"refs/heads/{self.branch}", self._coming)
        self._coming = ""

    def update_branch(self, *, pr):
        """The base merged in as a hosted forge does it: made for the account that asked, and
        committed by the forge itself, which is not the identity the factory commits as."""
        # in an index of its own, and not by `git merge-tree --write-tree`, which git has since 2.38
        index = Path(_git(self.where, "rev-parse", "--absolute-git-dir")) / "index-of-the-forge"
        _git(self.where, "read-tree", "-i", "-m", "--aggressive",
             _git(self.where, "merge-base", "main", self.branch), self.branch, "main", index=index)
        tree = _git(self.where, "write-tree", index=index)
        made = _git(self.where, "commit-tree", tree, "-p", self.branch, "-p", "main", "-m", "up",
                    who=("the-app[bot]", "1+the-app[bot]@users.noreply.example.com"),
                    committed_by=("The Forge", "noreply@example.com"))
        self._coming = made
        if not self.late:
            self._shows()
        return True


class _AzureLikeForge(_Forge):
    """One that names who PUSHED each commit, in the committer's fields, and nothing of its author
    (`azure_devops.AzureDevOpsForge.commits`), and says which identity it pushes as. The commits of
    one push, here those of one pusher in a row, come newest first."""

    me: str | None = "id-of-the-factory"

    def commits(self, *, pr):
        made = [CommitHand(sha=c.sha, committer_name=c.committer_name,
                           committer_email=c.committer_email, committer_login=(
                               "id-of-the-factory" if c.committer_email == BOT[1] else "id-of-jane"))
                for c in super().commits(pr=pr)]
        return [c for _by, push in groupby(made, key=lambda c: c.committer_login)
                for c in reversed(list(push))]

    def whoami(self):
        return self.me


@pytest.mark.parametrize("fake", [_Forge, _AzureLikeForge])
def test_the_fakes_keep_the_rule_every_forge_is_asked(repo, fake):
    """`conformance/contract.py` asks the real adapters the same."""
    _commit(repo, "a", BOT)

    def push(by):
        return _commit(repo, "b", (by, JANE[1]))

    every_commit_of_a_change_is_listed_oldest_first_with_who_made_it(SimpleNamespace(
        head=_git(repo, "rev-parse", "HEAD"), push=push, person=JANE[0], pr="https://x/pr/1",
        forge=lambda: fake(repo)))


@pytest.fixture
def repo(git_bed, tmp_path):
    where = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "forge")
    _git(where, "switch", "-q", "-c", "beeverforge/12")
    return where


def _of(monkeypatch, forge) -> None:
    monkeypatch.setattr(acts, "_forge_for", lambda project: forge)
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: type("R", (), {"get": lambda s, n: n})())


def _asked(monkeypatch, forge, read: str, known=()) -> OutsideCommit | None:
    _of(monkeypatch, forge)
    return asyncio.run(acts.a_commit_from_outside(WhoseCommitsInput(
        project="p", pr_url="https://x/pr/1", first_read=read, known=list(known))))


def test_a_commit_a_person_pushed_after_the_one_read_is_named_with_its_git_author(
        repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    theirs = _commit(repo, "b", JANE)
    assert _asked(monkeypatch, _Forge(repo), read) == OutsideCommit(
        commit=theirs, author="Jane Human (jane at example.com)")


def test_the_newest_commit_that_is_not_the_factorys_is_the_one_named(repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    _commit(repo, "b", JANE)
    newest = _commit(repo, "c", ("Joe Other", "joe@example.com"))
    _commit(repo, "d", BOT)
    assert _asked(monkeypatch, _Forge(repo), read).commit == newest


def test_a_second_push_of_the_person_whose_commit_was_read_is_theirs_too(repo, monkeypatch):
    """A person pushed, asked for a new review, and pushed again: the commit read is theirs, so
    it is no measure of who the factory is."""
    _commit(repo, "a", BOT)
    read = _commit(repo, "b", JANE)
    again = _commit(repo, "c", JANE)
    assert _asked(monkeypatch, _Forge(repo), read).commit == again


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


@pytest.mark.parametrize("how", ["amended", "rebased", "squashed"])
def test_a_push_that_replaces_the_commit_that_was_read_is_named_with_who_made_it(
        repo, monkeypatch, how):
    """The factory stays the author of a commit somebody amends or rebases: who made it what it
    is now is its committer."""
    _commit(repo, "a", BOT)
    read = _commit(repo, "b", BOT)
    if how == "amended":
        _git(repo, "commit", "--amend", "-m", "mine", "--no-edit", who=JANE)
    elif how == "rebased":
        _git(repo, "rebase", "-q", "--force-rebase", "main", who=JANE)
    else:
        _git(repo, "reset", "-q", "--soft", "main", who=JANE)
        _git(repo, "commit", "-m", "both", who=JANE)
    now = _git(repo, "rev-parse", "HEAD")
    assert now != read
    assert _asked(monkeypatch, _Forge(repo), read, known=[read]) == OutsideCommit(
        commit=now, author="Jane Human (jane at example.com)")


def test_a_branch_the_factory_itself_put_on_a_new_base_names_nobody_until_a_person_pushes(
        repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    _git(repo, "commit", "--amend", "-m", "on the new base")
    left = _git(repo, "rev-parse", "HEAD")
    assert _asked(monkeypatch, _Forge(repo), read, known=[read, left]) is None
    theirs = _commit(repo, "b", JANE)
    assert _asked(monkeypatch, _Forge(repo), read, known=[read, left]).commit == theirs


def test_a_branch_replaced_after_an_update_the_forge_did_not_name_is_told(repo, monkeypatch):
    """The update a hosted forge makes is a merge on top: it takes the place of nothing, so it is
    not what left the commit that was read out of the branch."""
    _commit(repo, "a", BOT)
    read = _commit(repo, "b", BOT)
    _git(repo, "reset", "-q", "--soft", "main", who=JANE)
    _git(repo, "commit", "-m", "both", who=JANE)
    now = _git(repo, "rev-parse", "HEAD")
    assert _asked(monkeypatch, _Forge(repo), read, known=[read, ""]) == OutsideCommit(
        commit=now, author="Jane Human (jane at example.com)")


def test_a_push_beneath_an_update_the_forge_did_not_name_is_the_one_named(repo, monkeypatch):
    """Somebody pushes between the watch's look and the factory's own update of the branch: the
    merge the forge made is the head, and the commit to name is the one beneath it."""
    read = _commit(repo, "a", BOT)
    theirs = _commit(repo, "b", JANE)
    _git(repo, "switch", "-q", "main")
    _commit(repo, "base", JANE)
    _git(repo, "switch", "-q", "beeverforge/12")
    forge = _Forge(repo, "beeverforge/12")
    forge.update_branch(pr="1")
    assert forge.pr_head_sha(pr="1") != theirs
    assert _asked(monkeypatch, forge, read, known=[read, ""]) == OutsideCommit(
        commit=theirs, author="Jane Human (jane at example.com)")


def test_a_forge_that_names_only_who_pushed_has_them_named(repo, monkeypatch):
    read = _commit(repo, "a", BOT)
    _commit(repo, "b", BOT)
    assert _asked(monkeypatch, _AzureLikeForge(repo), read) is None
    _commit(repo, "c", JANE)
    theirs = OutsideCommit(commit=_commit(repo, "d", JANE), author="Jane Human (jane at example.com)")
    assert _asked(monkeypatch, _AzureLikeForge(repo), read) == theirs
    assert _asked(monkeypatch, _AzureLikeForge(repo), "e" * 40) == theirs    # in its place


#: what anybody can set with `git config user.name` before they push, and what the card then says
HOSTILE = "@everyone **look**\u202e `x` [here](https://www.evil.example/a) #12 {code}" + "a" * 400


@pytest.mark.parametrize("hand", ["name", "email", "login"])
def test_the_words_of_who_pushed_mention_link_and_format_nothing_and_are_bounded(hand):
    told = made_by(CommitHand(sha="1", **{f"author_{hand}": HOSTILE}),
                   BotIdentity(name=BOT[0], email=BOT[1]))
    assert told.startswith("at everyone look x [here] https www evil.example a 12 code")
    assert len(told) <= 80 and told.isprintable() and not set(told) & set("@*`()#<>{}/:")


@pytest.mark.parametrize("name, told", [
    ("GH-12", "GH 12"), ("ABC-12", "ABC 12"), ("x gh-7 y", "x gh 7 y"), ("A_B2-34", "A_B2 34"),
    ("ABC\u200b-12", "ABC 12"), ("ABC@-12", "ABC at 12"), ("Ana-Maria 2-b", "Ana-Maria 2-b")])
def test_a_name_shaped_as_the_key_of_a_card_refers_to_none(name, told):
    """GitHub links `GH-12`, and a tracker its own keys, `ABC-12`: letters, a hyphen, a number."""
    bot = BotIdentity(name=BOT[0], email=BOT[1])
    assert made_by(CommitHand(sha="1", author_name=name), bot) == told
    assert made_by(CommitHand(sha="1", author_email=name), bot) == told


@pytest.mark.parametrize("name, told", [
    ("&commat;ana", "commat ana"), ("&#64;ana", "64 ana"), ("&num;12", "num 12"),
    ("\uff20ana \uff0312", "ana 12"), ("[~ana] $x$ ^y^ %z =w= ?", "[ ana] x y z w"),
    ("_urgent_", "urgent"), ("__urgent__ a_b", "urgent a_b"), ("-x- +y+ a--b", "x y a b"),
    ("Jos\u00e9 \u0141, Jr. O\u2019Neil", "Jos\u00e9 \u0141, Jr. O\u2019Neil"),
    ("\u5f20\u4f1f", "\u5f20\u4f1f"), ("Jose\u0301", "Jose\u0301")])
def test_only_the_signs_a_name_is_written_with_are_kept(name, told):
    """An entity a tracker draws as `@` or `#`, and any other sign, goes; letters of any script and
    their accents stay."""
    bot = BotIdentity(name=BOT[0], email=BOT[1])
    assert made_by(CommitHand(sha="1", author_name=name), bot) == told


def test_no_printable_sign_outside_the_list_reaches_the_card():
    """Every sign of every script, one at a time: what is not listed is never repeated."""
    signs = [c for c in map(chr, range(0x110000)) if unicodedata.category(c)[0] in "PS"]
    bot = BotIdentity(name=BOT[0], email=BOT[1])
    told = {c for at in range(0, len(signs), 40) for c in made_by(
        CommitHand(sha="1", author_name="".join(signs[at:at + 40])), bot)}
    assert told - set("unknown at ") <= set("'\u2019.,+_-[]")


@pytest.mark.parametrize("name", ["_www.evil.example", "__www.evil.example", "+WWW.evil.example",
                                  "_urgent_ -www.evil.example-", "xwww.evil.example"])
def test_an_address_behind_another_sign_is_posted_as_none(name):
    bot = BotIdentity(name=BOT[0], email=BOT[1])
    for hand in ("author_name", "author_email"):
        assert "www." not in made_by(CommitHand(sha="1", **{hand: name}), bot).lower()


def test_no_mix_of_the_signs_kept_writes_an_address_a_key_or_emphasis():
    """What one sign leaves when it goes is read as well: every mix of five of these."""
    bot = BotIdentity(name=BOT[0], email=BOT[1])
    refers = re.compile(r"www\.|[a-z0-9]-[0-9]|(?<![a-z0-9])[_+-]|[_+-](?![a-z0-9])")
    for mix in product(("www", "a", "1", ".", "_", "-", "+", "[", "@", " "), repeat=5):
        told = made_by(CommitHand(sha="1", author_name="".join(mix)), bot)
        assert told == "unknown" or not refers.search(told), (mix, told)


@pytest.mark.parametrize("email", ["-@some-account", "_@ana", "jane@example.com", "@ana"])
def test_no_address_is_posted_as_one_whatever_its_shape(email):
    told = made_by(CommitHand(sha="1", author_name="Jane", author_email=email),
                   BotIdentity(name=BOT[0], email=BOT[1]))
    assert told.startswith("Jane (") and not set(told) & set("@<>")


def test_an_ordinary_hand_is_told_as_git_has_it():
    bot = BotIdentity(name=BOT[0], email=BOT[1])
    assert made_by(CommitHand(sha="1", author_name="Zoë O'Neil-Łu", author_email="z+a@x.example"),
                   bot) == "Zoë O'Neil-Łu (z+a at x.example)"
    assert made_by(CommitHand(sha="1", author_login="the-app[bot]"), bot) == "the-app[bot]"


@pytest.fixture
def local(repo, tmp_path):
    """The real local forge, with the pull request of the branch `repo` stands on."""
    read = _commit(repo, "a", BOT)
    forge = LocalForge("p", str(repo), db_path=tmp_path / "board.db")
    return forge, forge.open_pr(head="beeverforge/12", base="main", title="t", body=""), read


def test_the_local_forge_names_a_person_who_committed_onto_the_branch(local, repo, monkeypatch):
    forge, pr, read = local
    _of(monkeypatch, forge)

    def asked():
        return asyncio.run(acts.a_commit_from_outside(WhoseCommitsInput(
            project="p", pr_url=pr, first_read=read)))

    _commit(repo, "b", BOT)
    assert asked() is None      # the factory's own, on top of what was read
    theirs = _commit(repo, "c", JANE)
    assert asked() == OutsideCommit(commit=theirs, author="Jane Human (jane at example.com)")


def test_the_local_forge_lists_a_pull_requests_own_commits_oldest_first_merged_or_not(
        local, repo):
    forge, pr, read = local
    odd = ("Jane\u2028Human", "")      # a separator `str.splitlines` would cut the row at
    theirs = _git(repo, "-c", "user.useConfigOnly=false", "commit-tree", "HEAD^{tree}", "-p",
                  "HEAD", "-m", "x", who=odd, committed_by=BOT)
    _git(repo, "reset", "-q", "--hard", theirs)
    want = [CommitHand(sha=read, author_name=BOT[0], author_email=BOT[1], committer_name=BOT[0],
                       committer_email=BOT[1]),
            CommitHand(sha=theirs, author_name=odd[0], committer_name=BOT[0],
                       committer_email=BOT[1])]
    assert forge.commits(pr=pr) == want
    forge.merge_pr(pr=pr)
    assert forge.commits(pr=pr) == want
    assert forge.commits(pr="999") is None


@pytest.mark.parametrize("how", [
    "the forge fails", "the head is not among the commits", "its commits cannot be listed",
    "the commit read is gone and the newest is the factory's",
    "only who pushed is named, and not who the factory is",
    "an update of the branch that could not be named"])
def test_what_cannot_be_read_is_cannot_tell_names_nobody_and_is_logged(
        repo, monkeypatch, caplog, how):
    read, known = _commit(repo, "a", BOT), []
    forge = _Forge(repo, fails=how == "the forge fails",
                   head="f" * 40 if how == "the head is not among the commits" else "")
    if how == "the commit read is gone and the newest is the factory's":
        read = "e" * 40
    else:
        _commit(repo, "b", JANE)
    if how == "its commits cannot be listed":
        forge.commits = lambda *, pr: None
    if how == "only who pushed is named, and not who the factory is":
        forge = _AzureLikeForge(repo)
        forge.me = None
    if how == "an update of the branch that could not be named":
        known = [""]
    with caplog.at_level(logging.WARNING):
        assert _asked(monkeypatch, forge, read, known=known) is None
    assert "https://x/pr/1" in caplog.text and "cannot be told" in caplog.text


def test_where_no_commit_can_be_listed_the_factorys_own_move_is_not_logged(
        repo, monkeypatch, caplog):
    """A forge that lists no commits. The head the factory itself left there is no question; one
    it did not leave is, and its line in the log is the only place that push shows."""
    read = _commit(repo, "a", BOT)
    left = _commit(repo, "b", BOT)
    forge = _Forge(repo)
    forge.commits = lambda *, pr: None
    with caplog.at_level(logging.WARNING):
        assert _asked(monkeypatch, forge, read, known=[read, left]) is None
        assert "cannot be told" not in caplog.text
        _commit(repo, "c", JANE)
        assert _asked(monkeypatch, forge, read, known=[read, left]) is None
    assert "cannot be told" in caplog.text


# ═══ the watch, in the engine ═══════════════════════════════════════════════════════════════════

READ_AT, THEIRS = "a" * 40, "b" * 40
GREEN = CiDecision(verdict="success", verified_on_the_forge=True)
_ASKED: list[WhoseCommitsInput] = []
_SAYS: list[WhoActsInput] = []
_ANSWER: list = [None]
#: the next tries at the card that its tracker does not take
_NOT_TOLD: list = [0]


@activity.defn(name="a_commit_from_outside")
async def mock_outside(inp: WhoseCommitsInput) -> OutsideCommit | None:
    _ASKED.append(inp)
    said = _ANSWER[0]
    if isinstance(said, Exception):
        raise said
    return said


@activity.defn(name="say_who_acts")
async def mock_who_acts(inp: WhoActsInput) -> bool:
    _SAYS.append(inp)
    _NOT_TOLD[0] -= 1
    return _NOT_TOLD[0] < 0


@activity.defn(name="complete_the_commit")
async def mock_complete(inp: MergeCheckInput) -> str:
    gate._MERGED.append(inp.pr_url)
    return ""


@activity.defn(name="the_commit_it_is_at")
async def mock_at(inp: MergeCheckInput) -> str:
    return READ_AT


MOCKS = [*after.MOCKS, mock_outside, mock_who_acts, mock_complete, mock_at]
PERSON = OutsideCommit(commit=THEIRS, author="Jane Human (jane at example.com)")


@pytest.fixture(autouse=True)
def _a_card_a_person_decides():
    head._fresh.__wrapped__()
    after._ours.__wrapped__()
    _ASKED.clear(), _SAYS.clear()
    _ANSWER[0], _NOT_TOLD[0] = None, 0
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = GREEN, "blocked", False
    # AS THE REAL RUN LEAVES IT where a person merges: `read_commit` None and `read_at` ""
    after._FIRST.update(validated_head=READ_AT)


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
            ("review.pushed", f"{THEIRS[:10]} · Jane Human (jane at example.com)")]
        stale = (await h.query(JobWorkflow.verdict))["stale"]
        assert THEIRS[:10] in stale and "Jane Human" in stale
        assert head._REPAIRS == [] and head._ADJUSTS == [] and head._READS == []
        assert after._HEALS == [] and after._ASKED == [] and gate._MERGED == []
        assert len(_ASKED) == 1 and _ASKED[0].first_read == READ_AT
        await h.terminate("done")


@pytest.mark.parametrize(("fails", "tries"), [(2, 3), (99, wf._TELLS_OF_A_PUSH)])
async def test_a_card_whose_tracker_did_not_take_the_line_is_told_at_a_later_round(
        env, fails, tries):
    """The verdict is out of date from the first look; the card hears of it once its tracker
    answers, and a tracker that never does is not asked for ever."""
    _ANSWER[0], _NOT_TOLD[0] = PERSON, fails
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await after._the_clock_runs(env, lambda: len(_SAYS) >= tries)
        await _rounds(env)
        assert [(s.said, s.why) for s in _SAYS] == [
            ("review.pushed", f"{THEIRS[:10]} · Jane Human (jane at example.com)")] * tries
        assert len(_ASKED) == 1
        await h.terminate("done")
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(await h.fetch_history())


async def test_a_card_nobody_pushed_to_gets_no_event_while_it_waits(env):
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await _rounds(env)
        assert _ASKED and _SAYS == []
        assert not (await h.query(JobWorkflow.verdict)).get("stale")
        await h.terminate("done")


async def test_a_job_whose_history_is_long_looks_once_an_hour_and_still_sees_the_push(
        env, monkeypatch):
    """Each look is events of a history that has a ceiling, and a card may wait for days."""
    monkeypatch.setattr(wf, "_A_LONG_HISTORY", 0)
    # unsandboxed, so that the workflow reads the bound this sets
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS,
                      workflow_runner=UnsandboxedWorkflowRunner()):
        h = await after._start_with(env)
        await _rounds(env, 50)                  # under an hour of rounds, one each two minutes
        assert len(_ASKED) == 1
        await _rounds(env, 30)
        assert len(_ASKED) == 2
        _ANSWER[0] = PERSON
        await _rounds(env, 65)
        assert [s.said for s in _SAYS] == ["review.pushed"] and len(_ASKED) == 3
        await h.terminate("done")
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter,
                   workflow_runner=UnsandboxedWorkflowRunner()
                   ).replay_workflow(await h.fetch_history())


async def test_the_factorys_own_merge_asks_nothing_and_writes_nothing(env):
    head._AUTO[0], gate._MSTATE[0] = True, "clean"
    after._FIRST["read_commit"] = READ_AT
    _ANSWER[0] = PERSON
    async with after._worker(env, MOCKS):
        done = await head._merged(await after._start_with(env))
    assert done.state.value == "merged" and gate._MERGED
    assert _ASKED == [] and _SAYS == []


async def test_a_lookup_that_failed_is_logged_writes_nothing_and_the_watch_goes_on(env, caplog):
    _ANSWER[0] = RuntimeError("the forge did not answer")
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        with caplog.at_level(logging.WARNING):
            await _rounds(env)
        said = [r.getMessage() for r in caplog.records
                if "whether a person pushed onto" in r.getMessage()]
        assert said and after.PR in said[0] and "the forge did not answer" in said[0]
        assert len(_ASKED) > 1                   # asked again at each round: the watch went on
        assert _SAYS == [] and not (await h.query(JobWorkflow.verdict)).get("stale")
        _ANSWER[0] = PERSON                      # and the next lookup that works is heard
        await after._the_clock_runs(env, lambda: _SAYS)
        assert [s.said for s in _SAYS] == ["review.pushed"]
        await h.terminate("done")


async def test_a_verdict_of_no_commit_anybody_can_name_is_logged_and_never_asked_of(env, caplog):
    after._FIRST["validated_head"] = ""
    with caplog.at_level(logging.WARNING):
        async with after._worker(env, MOCKS):
            h = await after._start_with(env)
            await _rounds(env)
            assert _ASKED == [] and _SAYS == []
            await h.terminate("done")
    assert "which commit this review read is not known" in caplog.text


async def test_a_session_tech_leads_reading_is_measured_from_the_commit_it_names(env):
    after._FIRST.update(read_at="c" * 40)
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await _rounds(env)
        assert _ASKED[0].first_read == "c" * 40 and READ_AT in _ASKED[0].known
        await h.terminate("done")


async def test_a_pass_that_changed_nothing_leaves_the_verdict_out_of_date(env):
    """A check goes red on the person's commit and the repair finds nothing to change: the branch
    is as the person left it, which is not as the review read it."""
    _ANSWER[0] = PERSON
    after._REPAIRS_SAY.append({"code_changed": False, "ci": GREEN})
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await after._the_clock_runs(env, lambda: _SAYS)
        gate._CI[0] = gate.RED
        await after._the_clock_runs(env, lambda: head._REPAIRS)
        await _rounds(env)
        assert THEIRS[:10] in ((await h.query(JobWorkflow.verdict)).get("stale") or "")
        assert len(_SAYS) == 1
        await h.terminate("done")


@pytest.mark.parametrize("reviewed", [True, False])
async def test_a_hand_merge_after_a_pass_names_what_the_newest_review_read_and_the_newest_checks(
        env, reviewed):
    """A repair pushed and ran the gates on what it left, and where a review runs it read that: the
    commit that went in is measured against those two, never against the first run's."""
    mended = "d" * 40

    @activity.defn(name="review_pr")
    async def reads_the_repair(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state="pr_open", pr_url=inp.pr_url,
                         code_changed=False, review=head.READ, read_commit=mended)

    @activity.defn(name="the_commit_it_is_at")
    async def went_in(inp: MergeCheckInput) -> str:
        return mended

    gate._CI[0] = gate.RED
    after._REPAIRS_SAY.append({"ci": GREEN, "validated_head": mended, "agent_passes": [
        PassAccount(kind="CI repair", words="fixed", head=mended)]})
    mocks = [*(m for m in MOCKS if m not in (after.mock_review, mock_at)), reads_the_repair,
             went_in]
    async with after._worker(env, mocks):
        h = await after._start_with(env, review=reviewed)
        await after._the_clock_runs(env, lambda: head._READS if reviewed else head._REPAIRS)
        await _rounds(env)
        gate._MERGED.append(after.PR)
        done = await head._merged(h)
    assert done.merged_by_hand, done
    if reviewed:
        assert f"{mended[:10]}, is the one the review read, and the checks ran on it too" \
            in done.note, done.note
    else:
        assert f"the review read {READ_AT[:10]}, and the checks ran on {mended[:10]}" \
            in done.note, done.note


@pytest.mark.parametrize("stopped", [{"did_not_complete": True}, {"pause_reason": "a usage limit"}])
@pytest.mark.parametrize("went", [READ_AT, "d" * 40])
async def test_a_second_review_that_stopped_does_not_hide_the_one_that_read_the_commit(
        env, stopped, went):
    """A review read the first commit, a repair pushed another and the review of it stopped: the
    note of a hand merge still names the commit that was read, and never one only looked at."""
    mended = "d" * 40

    @activity.defn(name="review_pr")
    async def stops(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(
            ticket_id=inp.issue, state="pr_open", pr_url=inp.pr_url, code_changed=False,
            read_commit=mended, review=type(head.READ)(
                decision="rejected", score=0, summary="the review stopped", **stopped))

    @activity.defn(name="the_commit_it_is_at")
    async def went_in(inp: MergeCheckInput) -> str:
        return went

    gate._CI[0] = gate.RED
    after._REPAIRS_SAY.append({"ci": GREEN, "validated_head": mended, "agent_passes": [
        PassAccount(kind="CI repair", words="fixed", head=mended)]})
    mocks = [*(m for m in MOCKS if m not in (after.mock_review, mock_at)), stops, went_in]
    async with after._worker(env, mocks):
        h = await after._start_with(env)
        await after._the_clock_runs(env, lambda: head._READS)
        await _rounds(env)
        gate._MERGED.append(after.PR)
        done = await head._merged(h)
    assert done.merged_by_hand, done
    assert "no review read it" not in done.note, done.note
    if went == READ_AT:
        assert f"{READ_AT[:10]}, is the one the review read" in done.note, done.note
    else:
        assert f"the review read {READ_AT[:10]}, and the checks ran on {mended[:10]}" \
            in done.note, done.note


async def test_after_a_pass_the_watch_measures_from_the_head_the_new_review_read(env):
    """A repair pushed on a card a person merges, and the platform read what it left: that reading's
    own commit is where the watch measures from, and the repair's push is nobody else's."""
    @activity.defn(name="review_pr")
    async def reads_the_repair(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state="pr_open", pr_url=inp.pr_url,
                         code_changed=False, review=head.READ, read_commit="d" * 40)

    gate._CI[0] = gate.RED
    after._REPAIRS_SAY.append({"ci": GREEN, "agent_passes": [
        PassAccount(kind="CI repair", words="fixed", head="d" * 40)]})
    mocks = [*(m for m in MOCKS if m is not after.mock_review), reads_the_repair]
    async with after._worker(env, mocks):
        h = await after._start_with(env)
        await after._the_clock_runs(env, lambda: head._READS)
        _ASKED.clear()
        await _rounds(env)
        assert {a.first_read for a in _ASKED} == {"d" * 40} and _SAYS == []
        await h.terminate("done")


async def test_a_history_recorded_before_the_step_replays_and_never_asks(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched

    def _answers(says: bool):
        return lambda name: says if name == wf._A_PERSONS_PUSH_IS_SEEN else real(name)

    _ANSWER[0] = PERSON
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", _answers(False))
        async with after._worker(env, MOCKS):
            h = await after._start_with(env)
            await _rounds(env)
            assert _ASKED == [] and _SAYS == []
            await h.terminate("done")
        before = await h.fetch_history()

    replayer = Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter)
    await replayer.replay_workflow(before)
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", _answers(True))    # the step without its marker
        with pytest.raises(Exception) as caught:
            await replayer.replay_workflow(before)
    assert "determinis" in str(caught.value).lower() or "TMPRL1100" in str(caught.value), (
        f"the ungated replay failed for another reason: {caught.value!r}")


async def test_checks_a_pass_ran_on_a_commit_it_cannot_name_are_not_said_to_be_the_last_ones(env):
    gate._CI[0] = gate.RED
    after._REPAIRS_SAY.append({
        "ci": GREEN, "code_changed": True, "validated_head": "",
        "validations": [ValidationResult(name="test", command="true", exit_code=0, passed=True)]})
    async with after._worker(env, MOCKS):
        h = await after._start_with(env, review=False)
        await after._the_clock_runs(env, lambda: head._REPAIRS)
        await _rounds(env)
        gate._MERGED.append(after.PR)
        done = await head._merged(h)
    assert done.merged_by_hand and f"checks ran on {READ_AT[:10]}" not in done.note, done.note
    assert "not known" in done.note, done.note


async def test_a_hand_merge_recorded_before_the_note_named_its_commits_replays(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched

    def _answers(says: bool):
        return lambda name: says if name == wf._THE_MERGE_NAMES_ITS_COMMITS else real(name)

    with monkeypatch.context() as m:
        m.setattr(tw, "patched", _answers(False))
        async with after._worker(env, MOCKS):
            h = await after._start_with(env)
            await _rounds(env)
            gate._MERGED.append(after.PR)
            done = await head._merged(h)
        assert done.merged_by_hand and "commit that went in" not in done.note, done.note
        before = await h.fetch_history()

    replayer = Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter)
    await replayer.replay_workflow(before)
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", _answers(True))    # the read-back without its marker
        with pytest.raises(Exception) as caught:
            await replayer.replay_workflow(before)
    assert "determinis" in str(caught.value).lower() or "TMPRL1100" in str(caught.value), (
        f"the ungated replay failed for another reason: {caught.value!r}")


async def test_a_job_that_was_told_of_a_push_replays_its_own_history(env):
    _ANSWER[0] = PERSON
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await after._the_clock_runs(env, lambda: _SAYS)
        await _rounds(env, 2)
        await h.terminate("done")
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(await h.fetch_history())


# ═══ both together: the real run, the real watch, the real look, on one repository ═══════════════

class _Card:
    """A card of a project whose merge is a person's (`Manifest`'s own default) and whose Tech Lead
    is no session, built by the real `JobRunner` in a real worktree and pushed to a real origin."""

    def __init__(self, where: Path, monkeypatch) -> None:
        self.where, self.origin, self.made = where, where / "origin.git", None
        self.runner = skeleton._runner(
            where / "repo",
            skeleton.FakeTracker(Ticket(
                id="12", title="add feature", objective="add a feature", repo="o/app",
                acceptance_criteria=[AcceptanceCriterion(text="the feature exists")])),
            Manifest(validate={"test": "true"}), where, reviewer=skeleton.FakeReviewer())
        self.forge = _Forge(self.origin, "beeverforge/12")
        _of(monkeypatch, self.forge)

    def activities(self) -> list:
        @activity.defn(name="run_job")
        async def run_job(inp: RunJobInput) -> RunResult:
            self.made = await asyncio.to_thread(self.runner.run, "12")
            return self.made

        ours = {"run_job", "a_commit_from_outside", "update_pr_branch"}
        return [*(m for m in MOCKS
                  if getattr(m, "__temporal_activity_definition").name not in ours),
                run_job, acts.a_commit_from_outside, acts.update_pr_branch]

    def tip(self) -> str:
        return _git(self.origin, "rev-parse", "beeverforge/12")

    def a_person_pushes(self, *, amend: bool = False) -> str:
        theirs = self.where / "theirs"
        _git(self.where, "clone", "-q", "-b", "beeverforge/12", str(self.origin), str(theirs))
        (theirs / "mine.py").write_text("MINE = 1\n")
        _git(theirs, "add", "mine.py")
        _git(theirs, "commit", "-m", "mine", *(["--amend"] if amend else []), who=JANE)
        _git(theirs, "push", "-q", "--force", "origin", "beeverforge/12")
        return _git(theirs, "rev-parse", "HEAD")

    def the_base_moves(self) -> None:
        repo = self.where / "repo"
        _commit(repo, "other.py", JANE)
        _git(repo, "push", "-q", "origin", "main")


@pytest.fixture
def card(git_bed, tmp_path, monkeypatch):
    the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "forge")
    return _Card(tmp_path / "forge", monkeypatch)


async def test_a_new_review_by_the_real_reviewer_names_the_commit_it_read(card):
    """On a card whose merge is a person's, where the run's own review names none."""
    made = await asyncio.to_thread(card.runner.run, "12")
    assert not made.auto_merge and made.read_commit is None
    theirs = card.a_person_pushes()

    again = await asyncio.to_thread(
        functools.partial(card.runner.review_pr, "12", pr_url=made.pr_url))

    assert again.review is not None and _the_commit_it_read(again) == theirs == card.tip()


@pytest.mark.parametrize("amend", [False, True], ids=["on top", "in its place"])
async def test_on_an_ordinary_card_whose_merge_is_a_persons_a_push_is_told_once(env, card, amend):
    async with after._worker(env, card.activities()):
        h = await after._start_with(env)
        await _rounds(env)
        assert card.made.read_commit is None and card.made.read_at == "" and not card.made.auto_merge
        assert _SAYS == [] and not (await h.query(JobWorkflow.verdict)).get("stale")

        theirs = card.a_person_pushes(amend=amend)
        await after._the_clock_runs(env, lambda: _SAYS)
        await _rounds(env)
        assert [(s.said, s.why) for s in _SAYS] == [
            ("review.pushed", f"{theirs[:10]} · Jane Human (jane at example.com)")]
        assert theirs[:10] in (await h.query(JobWorkflow.verdict))["stale"]
        assert card.tip() == theirs, "the branch is not as the person left it"
        assert head._REPAIRS == [] and head._ADJUSTS == [] and head._READS == []
        await h.terminate("done")


@pytest.mark.parametrize("named, late, misses", [
    (True, False, False), (False, False, False), (True, True, False), (True, True, True),
], ids=["named", "not named", "made after it was accepted", "and the head before it was not read"])
async def test_the_factorys_own_update_of_the_branch_is_nobodys_push(env, card, named, late, misses):
    """The watch brings a branch that fell behind up to date. The forge commits that merge as
    itself, so nothing git records says it is the factory's: the job does, by the commit it left,
    or by having made one the forge could not name."""
    card.forge.says_its_head, card.forge.late = named, late
    async with after._worker(env, card.activities()):
        h = await after._start_with(env)
        await _rounds(env, 2)
        was = card.tip()
        card.the_base_moves()
        card.forge.misses_a_read = misses
        gate._MSTATE[0] = "behind"
        await after._the_clock_runs(env, lambda: card.tip() != was)
        gate._MSTATE[0] = "blocked"
        await _rounds(env)
        assert _SAYS == [] and not (await h.query(JobWorkflow.verdict)).get("stale")

        theirs = card.a_person_pushes()          # …and a push on top of it still is a person's
        await after._the_clock_runs(env, lambda: _SAYS)
        assert [s.why[:10] for s in _SAYS] == [theirs[:10]]
        await h.terminate("done")


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_the_card_says_it_in_both_languages(language):
    said = NARRATION["review.pushed"][language].format(why="abc by Jane")
    assert "abc by Jane" in said
