"""A card set aside whose change was then mended on its own branch starts when it is queued again.

WHAT WAS SEEN (a trial deployment, 2026-12-17). A card was set aside, its change was corrected on
its branch with new commits, and it was put back in the queue. Every start door answered "nothing
on this card changed since its last run ended without delivering anything" and moved it back to the
backlog: the rule compared the card's text with the text at the ending, and the mending was on the
branch, not in the text.

THE RULE. A commit on the card's branch after its newest ending is a change, like a new text. The
rule's own purpose is kept: a card that failed is not started again in a loop with nothing new, so
a branch with no commit after the ending, no branch at all, and a branch that could not be read
(never a guess) still hold the card, with the same sentence.
"""

from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.lifecycle.record import History, Row
from beeverforge.runtime import endings, ready
from tests import the_git_bed

git_bed = the_git_bed.git_bed

ENDED_AT = "2026-12-08T10:00:00+00:00"


def card() -> Ticket:
    return Ticket(id="67", title="Write the pricing rules analysis", repo="acme",
                  objective="An analysis of the pricing rules",
                  acceptance_criteria=[AcceptanceCriterion(text="every rule is listed")],
                  raw="## Objective\n\nAn analysis of the pricing rules\n")


def set_aside() -> History:
    """The card's record: queued, run, set aside by a person."""
    stamp = endings.stamp(endings.SKIPPED, "set aside to correct its change",
                          endings.digest(card()), at=ENDED_AT)
    return History(rows=(
        Row(card="67", seq=1, event_id="e1", event="promoted", by="a", facts={}, ts=ENDED_AT),
        Row(card="67", seq=2, event_id="e2", event="skipped", by="a", facts={endings.ENDED: stamp},
            ts=ENDED_AT)))


def test_a_commit_on_the_branch_after_the_card_was_set_aside_starts_it():
    assert endings.judge("67", set_aside(), card(), thread=[],
                         branch_tip=lambda: "2026-12-09T08:00:00+00:00") is None


def test_the_same_card_with_nothing_new_anywhere_is_still_held_with_the_same_sentence():
    quiet = endings.judge("67", set_aside(), card(), thread=[])
    assert quiet is not None
    sentence = endings.said(quiet, language="en")
    assert sentence.startswith("Not started: nothing on this card changed since its last run "
                               "ended without delivering anything")

    for tip in ("2026-12-08T09:59:00+00:00",   # the run's own last commit, before it ended
                ENDED_AT,                       # the same instant is not after it
                "",                             # the card has no branch
                None,                           # the branch could not be read: never a guess
                "not a time"):
        held = endings.judge("67", set_aside(), card(), thread=[], branch_tip=lambda tip=tip: tip)
        assert held is not None and endings.said(held, language="en") == sentence


def test_the_door_reads_the_branch_of_the_card_through_its_own_reader(monkeypatch):
    """`held_for` reaches the branch through `ready.branch_tip_time`, so the doors (pickup, start by
    name, the ask to queue) all see what `judge` sees."""
    asked = []
    monkeypatch.setattr(ready, "branch_tip_time",
                        lambda project, ticket: asked.append(ticket.id) or
                        "2026-12-09T08:00:00+00:00")
    tracker = SimpleNamespace(comments=lambda ref: [])
    project = SimpleNamespace(name="acme")

    assert endings.held_for(project, card(), tracker=tracker, history=set_aside()) is None
    assert asked == ["67"]


def test_a_branch_whose_reader_raises_is_no_change_and_the_card_stays_held(monkeypatch):
    def raises(project, ticket):
        raise RuntimeError("the forge is down")

    monkeypatch.setattr(ready, "branch_tip_time", raises)
    tracker = SimpleNamespace(comments=lambda ref: [])

    assert endings.held_for(SimpleNamespace(name="acme"), card(), tracker=tracker,
                            history=set_aside()) is not None


# ── the reader, against a real repository ───────────────────────────────────────────────────────

def _git(*args, cwd, date=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.org",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.org"}
    if date:
        env["GIT_COMMITTER_DATE"] = date
        env["GIT_AUTHOR_DATE"] = date
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)


@pytest.fixture
def remote(tmp_path, git_bed):
    """A repository whose bare origin holds the card's branch with one commit, a day before the
    card was set aside."""
    work = the_git_bed.a_repository_with_files(git_bed, tmp_path / "work", {"a.txt": "a\n"})
    bare = tmp_path / "origin.git"
    _git("clone", "-q", "--bare", str(work), str(bare), cwd=tmp_path)
    _git("checkout", "-q", "-b", "sdlc/67", cwd=work)
    _git("commit", "-q", "--allow-empty", "-m", "run", cwd=work, date="2026-12-08T09:00:00+00:00")
    _git("push", "-q", str(bare), "sdlc/67", cwd=work)
    return bare, work


def test_the_tip_time_is_the_commit_time_of_the_cards_branch(remote):
    bare, work = remote

    def tip() -> datetime:     # one git writes UTC as `Z`, another as `+00:00`
        return datetime.fromisoformat(ready.tip_time_of(str(bare), "sdlc/67"))

    assert tip() == datetime(2026, 12, 8, 9, tzinfo=UTC)
    _git("commit", "-q", "--allow-empty", "-m", "mend", cwd=work, date="2026-12-09T08:00:00+00:00")
    _git("push", "-q", str(bare), "sdlc/67", cwd=work)
    assert tip() == datetime(2026, 12, 9, 8, tzinfo=UTC)


def test_a_card_with_no_branch_has_no_tip_and_an_unreadable_remote_is_unknown(remote, tmp_path):
    bare, _ = remote

    assert ready.tip_time_of(str(bare), "sdlc/99") == ""
    assert ready.tip_time_of(str(tmp_path / "nowhere.git"), "sdlc/67") is None


def test_a_mended_branch_lifts_the_hold_and_an_unmended_one_does_not_end_to_end(remote):
    bare, work = remote

    def tip():
        return ready.tip_time_of(str(bare), "sdlc/67")

    assert endings.judge("67", set_aside(), card(), thread=[], branch_tip=tip) is not None
    _git("commit", "-q", "--allow-empty", "-m", "mend", cwd=work, date="2026-12-09T08:00:00+00:00")
    _git("push", "-q", str(bare), "sdlc/67", cwd=work)
    assert endings.judge("67", set_aside(), card(), thread=[], branch_tip=tip) is None
