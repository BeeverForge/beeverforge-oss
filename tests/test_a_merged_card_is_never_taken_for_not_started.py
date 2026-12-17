"""A merged card is never taken for "not started" — the record is not the only fact.

SEEN ON A DEPLOYMENT: `settle_stranded` moved two cards to the Backlog as "no job: it is not
started". Both were delivered pull requests merged weeks before, whose own deploy run had failed:
they sat in Needs Action under the platform's note "The live deploy failed … once the deploy is
green, moving this card to Done is what delivers it". They were merged before the lifecycle record
existed, so the record held no merge row, and `card_state.of` fell through to "not started" on a
silent record. `recheck_held` did not see them either: it read only the record.

THE CLAIMS:
  1. A card's real state uses every fact before "not started": the tracker's state, the platform's
     own notes on the card, and the pull request of its branch on the forge. What the facts do not
     settle is UNKNOWN, never a guess.
  2. `settle_stranded` lists what it would move and why, and writes nothing unless `apply=true`; a
     card that is merged, or unknown, is never moved — it is listed with what holds it, or with
     what could not be read.
  3. `recheck_held` finds a card its deploy holds from the same facts, a card older than the record
     included, and delivers it when a later green run of the watched pipeline contains its merge —
     from wherever it sits, the Backlog included, with the proof on the card.
"""
# ruff: noqa: F811 — the bed's fixtures are imported by name

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    DEPLOY,
    ROOM,
    _history,
    _said_on,
    _where,
    board,
    deployment,
    told,
    tracker,
)
from tests.test_a_merged_change_is_delivered_by_a_later_green_deploy import MERGE, _Forge, _run

#: The platform's own note on such a card, as an older version wrote it — word for word.
OLD_NOTE = ("The live deploy failed: the change has not reached the last stage this project "
            "declares, so nothing is delivered and nobody is told it is ready. Once the deploy is "
            "green, moving this card to Done is what delivers it.")
PR_URL = "https://forge.example/acme/pull/23"


def _a_card(tracker, board, *, column: str = "Needs Tech Intervention", note: str = "") -> str:
    ref = tracker.create_ticket(title="Monthly report", body="x").lstrip("#")
    board.set_column(issue=ref, issue_url="", name=column)
    if note:
        tracker.comment(ref, note)
    return ref


@pytest.fixture
def factory(deployment, tracker, board, told, monkeypatch):
    """No job anywhere; the forge says what `pull` holds — `{ref: (status, url)}`, or None for a
    forge that could not be asked — and its pipeline is the double `state.forge`."""
    from beeverforge.actions import catalog

    pulls: dict = {}
    state = SimpleNamespace(forge=None, unreadable=False)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    monkeypatch.setattr(card_state, "pull_request_of", lambda project, ref: (
        None if state.unreadable else pulls.get(ref, ("", ""))))

    def forge_and_manifest(name):
        return deployment, SimpleNamespace(post_merge_deploy=DEPLOY, base_branch="main",
                                           environments=None), state.forge

    monkeypatch.setattr(catalog, "_forge_and_manifest", forge_and_manifest)
    return SimpleNamespace(project=deployment, tracker=tracker, board=board, pulls=pulls,
                           state=state, told=told)


def _act(name, **params):
    from beeverforge import actions

    by = actions.Actor(id="op", display="op", via="cli", admin=True, scopes=None)
    return asyncio.run(actions.perform(name, by=by, project=ROOM, **params))


# ── 1. every fact before "not started" ────────────────────────────────────────────────────────

def test_the_live_card_with_no_record_a_merged_pull_request_and_the_note_is_merged(factory):
    ref = _a_card(factory.tracker, factory.board, note=OLD_NOTE)
    factory.pulls[ref] = ("merged", PR_URL)
    assert not [r for r in _history(ref).rows if r.event == "merged"], "the live shape"

    state = card_state.of(factory.project, ref)

    assert state.kind == card_state.MERGED and state.started and not state.stranded, state


def test_the_platforms_note_alone_says_merged_when_the_forge_cannot_be_asked(factory):
    ref = _a_card(factory.tracker, factory.board, note=OLD_NOTE)
    factory.state.unreadable = True
    state = card_state.of(factory.project, ref)
    assert state.kind == card_state.MERGED and not state.stranded, state


def test_a_merged_pull_request_alone_says_merged(factory):
    ref = _a_card(factory.tracker, factory.board)
    factory.pulls[ref] = ("merged", PR_URL)
    state = card_state.of(factory.project, ref)
    assert state.kind == card_state.MERGED and PR_URL in state.why, state


def test_what_the_facts_do_not_settle_is_unknown_never_not_started(factory):
    ref = _a_card(factory.tracker, factory.board)
    factory.state.unreadable = True
    state = card_state.of(factory.project, ref)
    assert state.kind == card_state.UNKNOWN and not state.stranded, state
    assert "forge" in state.why, state.why


def test_a_card_every_fact_says_nobody_started_is_not_started(factory):
    ref = _a_card(factory.tracker, factory.board)
    state = card_state.of(factory.project, ref)
    assert state.kind == card_state.NOT_STARTED and state.stranded, state


def test_a_closed_card_is_closed_never_not_started(factory):
    ref = _a_card(factory.tracker, factory.board)
    factory.tracker.close_ticket(ref, "delivered")
    state = card_state.of(factory.project, ref)
    assert state.kind == card_state.CLOSED and not state.stranded, state


# ── 2. settle_stranded lists first, and never moves a merged or unknown card ────────────────────

def test_settle_stranded_lists_and_moves_nothing_unless_asked_to_apply(factory):
    merged = _a_card(factory.tracker, factory.board, note=OLD_NOTE)
    factory.pulls[merged] = ("merged", PR_URL)
    nobody = _a_card(factory.tracker, factory.board)

    dry = _act("settle_stranded")

    assert dry.ok and dry.data["applied"] is False, dry.message
    assert [c["ref"] for c in dry.data["moved"]] == [nobody], dry.data
    assert _where(nobody)[2] == "needs_action", "a dry run moved a card"
    stays = {c["ref"]: c for c in dry.data["stays"]}
    assert stays[merged]["kind"] == card_state.MERGED, stays

    done = _act("settle_stranded", apply=True)

    assert done.ok and done.data["applied"] is True and [c["ref"] for c in done.data["moved"]] \
        == [nobody], done.message
    assert _where(nobody)[2] == "backlog" and _where(merged)[2] == "needs_action"


def test_settle_stranded_never_moves_a_card_it_could_not_settle_and_says_what_it_could_not_read(
        factory):
    ref = _a_card(factory.tracker, factory.board)
    factory.state.unreadable = True
    out = _act("settle_stranded", apply=True)
    assert out.ok and out.data["moved"] == [], out.message
    [stays] = out.data["stays"]
    assert stays["kind"] == card_state.UNKNOWN and "forge" in stays["why"], stays
    assert _where(ref)[2] == "needs_action"


# ── 3. recheck_held finds it from the same facts, and delivers it with the proof ────────────────

def test_recheck_held_finds_a_card_older_than_the_record_and_delivers_it(factory):
    ref = _a_card(factory.tracker, factory.board, note=OLD_NOTE)
    factory.pulls[ref] = ("merged", PR_URL)
    factory.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})

    out = _act("recheck_held")

    assert out.ok and out.data["delivered"] == [ref], out.message
    assert _where(ref)[0] == "closed", "the card is Done and closed as delivered"
    said = " ".join(_said_on(factory.tracker, ref))
    assert "contains the merge of this card" in said and "https://ci.example/runs/4" in said
    latest = _history(ref).latest_move
    assert latest.event == "delivered" and latest.facts["deploy"]["merge_sha"] == MERGE


def test_recheck_held_leaves_a_merged_card_no_green_run_contains_and_says_why(factory):
    ref = _a_card(factory.tracker, factory.board, note=OLD_NOTE)
    factory.pulls[ref] = ("merged", PR_URL)
    factory.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): False})
    out = _act("recheck_held")
    assert out.ok and out.data["delivered"] == [] and ref in out.message, out.message
    assert _where(ref)[0] == "open"


def test_a_merged_card_moved_to_the_backlog_is_delivered_from_there_when_named(factory):
    """The way back for the two cards: they were moved to the Backlog, where no needs-action read
    looks. Named, a merged card a later green run contains is delivered from wherever it sits."""
    ref = _a_card(factory.tracker, factory.board, column="Backlog", note=OLD_NOTE)
    factory.pulls[ref] = ("merged", PR_URL)
    factory.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})

    out = _act("recheck_held", cards=ref)

    assert out.ok and out.data["delivered"] == [ref], out.message
    assert _where(ref)[0] == "closed"
    assert "contains the merge of this card" in " ".join(_said_on(factory.tracker, ref))


def test_a_named_card_whose_record_holds_its_merge_is_always_answered_and_delivered(factory):
    """THE LIVE SHAPE OF THE TWO CARDS: their record DOES hold the merge and the watch's park, and
    then a re-queue moved them to the Backlog — so the record no longer reads them as held by their
    deploy, and the facts' path skipped them because their record holds a merge. Named, they were
    in no list of the answer at all. A card named in `cards` is always answered, and a merged one a
    later green run contains is delivered from wherever it sits."""
    from beeverforge.lifecycle import CardEvent, transition
    from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (
        _merged_and_held,
    )

    ref = _a_card(factory.tracker, factory.board)
    _merged_and_held(ref, "failure")
    moved = transition(factory.project, ref, CardEvent.REORDERED, by="op",
                       why="moved to the backlog", columns={"to": "Backlog"},
                       tracker=factory.tracker, board=factory.board)
    assert not moved.refused, moved
    factory.board.set_column(issue=ref, issue_url="", name="Backlog")
    rows = [r.event for r in _history(ref).rows]
    assert "merged" in rows and rows[-1] == "reordered", rows
    factory.pulls[ref] = ("merged", PR_URL)
    factory.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})

    out = _act("recheck_held", cards=ref)

    assert out.ok and out.data["delivered"] == [ref], out.message
    assert _where(ref)[0] == "closed"


def test_a_named_card_no_read_settles_is_answered_never_left_out(factory):
    """Whatever a named card turns out to be, the answer names it."""
    from beeverforge.lifecycle import CardEvent, transition
    from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (
        _merged_and_held,
    )

    ref = _a_card(factory.tracker, factory.board)
    _merged_and_held(ref, "failure")
    transition(factory.project, ref, CardEvent.REORDERED, by="op", why="moved to the backlog",
               columns={"to": "Backlog"}, tracker=factory.tracker, board=factory.board)
    factory.pulls[ref] = ("merged", PR_URL)
    factory.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): False})

    out = _act("recheck_held", cards=ref)

    assert out.ok and f"#{ref}" in out.message, out.message
    assert out.data["delivered"] == [] and _where(ref)[0] == "open"


def test_a_backlog_card_with_no_proof_is_never_delivered(factory):
    """The door's narrow exception is the proof itself: a card in the Backlog whose merge no green
    run contains — or that has no merged pull request — is left where it is."""
    ref = _a_card(factory.tracker, factory.board, column="Backlog")
    factory.state.forge = _Forge([_run(4, "c4", "success")], contains={(MERGE, "c4"): True})
    out = _act("recheck_held", cards=ref)
    assert out.ok and out.data["delivered"] == [], out.message
    assert _where(ref)[0] == "open" and _where(ref)[2] == "backlog"


def test_the_door_delivers_from_the_backlog_only_with_the_proof(factory):
    """The door's one exception: a delivery that carries a later green run's proof that it contains
    the card's merge is taken from the Backlog; the same delivery without it is refused there."""
    from beeverforge.lifecycle import CardEvent, transition

    bare = _a_card(factory.tracker, factory.board, column="Backlog")
    refused = transition(factory.project, bare, CardEvent.DELIVERED, by="the platform",
                         why="no proof", tracker=factory.tracker, board=factory.board)
    assert refused.refused and _where(bare)[0] == "open", refused

    proven = _a_card(factory.tracker, factory.board, column="Backlog")
    moved = transition(factory.project, proven, CardEvent.DELIVERED, by="the platform",
                       why="a later green deploy contains the merge of this card",
                       facts={"deploy": {"status": "success", "run": "4", "run_sha": "c4",
                                         "run_url": "https://ci.example/runs/4",
                                         "merge_sha": MERGE}},
                       tracker=factory.tracker, board=factory.board)
    assert not moved.refused and _where(proven)[0] == "closed", moved
