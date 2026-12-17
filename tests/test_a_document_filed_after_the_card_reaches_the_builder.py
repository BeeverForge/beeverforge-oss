"""A document filed after a card was written reaches the builder; the role can say what a run was
lent (K5 of the call of 2026-12-11).

WHAT HAPPENED. A source package was filed in the product's documents at 11:22; the card's run had
started at 11:00. The role said "I cannot tell whether this run will read it… the next attempt will
find it". With the card's pin — the builder was lent the documents AT THE COMMIT THE CARD PINS — the
next attempt would NOT have found it either: every run of that card was lent the same old tree.

THE RULE PINNED HERE. The pin fixes the REQUIREMENT the card executes, not the product's library:

  1. a run is lent the product's documents as they are when it starts (the head), so a document
     filed after the card was written is there;
  2. the requirement at the card's pin stays the authority: its text is what the brief carries,
     and the brief says when the file in the lent tree has moved on from it — a requirement too
     long to inline is lent at the pin beside the tree, and the brief names that copy;
  3. readiness asks the same tree the run is lent; what a start door compares stays the
     requirement at the pin;
  4. the run records what it was lent — the commit and when — and the role's view of the card says
     it, so it can answer "this run started before that document was filed: it does not have it;
     the next one will".
"""

from __future__ import annotations

import subprocess

import pytest

from beeverforge.adapters.agent.base import AgentContext, ticket_brief
from beeverforge.runtime import product_material as pm
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.a_product_with_its_context import (
    REQUIREMENT_AT_THE_PIN,
    REWRITTEN,
    a_card,
    a_context_repository,
    a_project,
    the_forge_serves,
)

git_bed = the_git_bed.git_bed

FILED_LATER = "documents/source-package.md"


@pytest.fixture
def context(git_bed, tmp_path, monkeypatch):
    """The context repository with one more commit after the requirement's rewording: a document
    a person filed after the card was written."""
    ctx = a_context_repository(git_bed, tmp_path / "context")
    (ctx.path / FILED_LATER).write_text("# Source package\n\nThe rules, as the team keeps them.\n")
    subprocess.run(["git", "-C", str(ctx.path), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgSign=false", "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(ctx.path), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgSign=false", "commit", "-qm", "the source package, filed"],
                   check=True, capture_output=True)
    the_forge_serves(monkeypatch, ctx.path)
    head = subprocess.run(["git", "-C", str(ctx.path), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    return ctx, head


@pytest.fixture
def cache(tmp_path):
    return RepoCache(root=tmp_path / "cache")


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    return tmp_path / "logs"


# ── 1 and 2. the head's tree, the pin's requirement ────────────────────────────────────────────

def test_a_document_filed_after_the_card_was_written_is_lent_to_its_run(context, cache, tmp_path,
                                                                        state):
    ctx, head = context
    material = pm.lend(a_project(tmp_path), a_card(pin=ctx.pin), cache=cache)
    try:
        assert material.unread == ""
        assert material.commit == head, "the run was lent the pin's tree, not the documents now"
        assert (material.host_dir / FILED_LATER).is_file()
    finally:
        pm.give_back(material)


def test_the_requirement_at_the_pin_is_the_authority_and_the_brief_says_the_file_moved_on(
        context, cache, tmp_path, state):
    ctx, _head = context
    material = pm.lend(a_project(tmp_path), a_card(pin=ctx.pin), cache=cache)
    try:
        assert material.requirement_text == REQUIREMENT_AT_THE_PIN
        assert material.at_the_pin and material.pinned == ctx.pin[:12]
        assert material.requirement_moved
        material.in_box = "/opt/beeverforge-product"
        brief = ticket_brief(AgentContext(ticket=a_card(pin=ctx.pin),
                                          product=material.for_the_brief()))
        assert REQUIREMENT_AT_THE_PIN.strip().splitlines()[0] in brief
        assert REWRITTEN not in brief
        assert "has moved on" in brief and ctx.pin[:12] in brief
    finally:
        pm.give_back(material)


def test_a_requirement_unchanged_since_the_pin_says_nothing_of_moving(context, cache, tmp_path,
                                                                     state):
    ctx, head = context
    material = pm.lend(a_project(tmp_path), a_card(pin=head), cache=cache)
    try:
        assert not material.requirement_moved
        material.in_box = "/opt/beeverforge-product"
        brief = ticket_brief(AgentContext(ticket=a_card(pin=head),
                                          product=material.for_the_brief()))
        assert "has moved on" not in brief
    finally:
        pm.give_back(material)


def test_a_long_requirement_that_moved_on_is_lent_at_the_pin_beside_the_tree(context, cache,
                                                                              tmp_path, state,
                                                                              monkeypatch):
    ctx, _head = context
    monkeypatch.setattr(pm, "REQUIREMENT_INLINE_MAX", 50)
    material = pm.lend(a_project(tmp_path), a_card(pin=ctx.pin), cache=cache)
    try:
        assert material.requirement_text == "" and material.requirement_at_the_pin
        copy = material.host_dir / material.requirement_at_the_pin
        assert copy.read_text() == REQUIREMENT_AT_THE_PIN
        material.in_box = "/opt/beeverforge-product"
        brief = ticket_brief(AgentContext(ticket=a_card(pin=ctx.pin),
                                          product=material.for_the_brief()))
        assert f"/opt/beeverforge-product/{material.requirement_at_the_pin}" in brief
    finally:
        pm.give_back(material)


# ── 3. readiness asks the same tree; the start door compares the pin ───────────────────────────

def test_readiness_finds_a_document_filed_after_the_pin(context, tmp_path, state):
    ctx, _head = context
    reach = pm.reach_for(a_project(tmp_path), a_card(pin=ctx.pin),
                         cache=RepoCache(root=tmp_path / "cache2"))
    assert reach is not None and reach(FILED_LATER)


def test_what_a_start_door_compares_is_still_the_requirement_at_the_pin(context, cache,
                                                                        tmp_path, state):
    ctx, head = context
    project = a_project(tmp_path)
    at_the_pin = pm.requirement_digest(project, a_card(pin=ctx.pin), cache=cache)
    at_the_head = pm.requirement_digest(project, a_card(pin=head), cache=cache)
    assert at_the_pin and at_the_head and at_the_pin != at_the_head


# ── 4. what the run was lent is recorded, and the role's view of the card says it ──────────────

def test_the_run_records_what_it_was_lent_and_when(context, cache, tmp_path, state):
    ctx, head = context
    project = a_project(tmp_path)
    material = pm.lend(project, a_card(pin=ctx.pin), cache=cache)
    pm.give_back(material)

    lent = pm.last_lent(project, "#21")

    assert lent is not None and lent["commit"] == head and lent["at"]
    assert lent["pinned"] == ctx.pin[:12]


def test_the_roles_view_of_the_card_says_what_its_last_run_was_lent(context, cache, tmp_path,
                                                                    state):
    from beeverforge.product.model import lent_line

    ctx, head = context
    project = a_project(tmp_path)
    pm.give_back(pm.lend(project, a_card(pin=ctx.pin), cache=cache))

    line = lent_line(pm.last_lent(project, "#21"))

    assert head[:12] in line and "filed after" in line and "next run" in line


def test_what_is_recorded_is_bounded(state, tmp_path, monkeypatch):
    project = a_project(tmp_path)
    monkeypatch.setattr(pm, "LENT_KEPT", 3)
    for n in range(6):
        pm.record_lent(project, f"#{n}", commit=f"{n:040d}", pinned="", requirement="")
    assert pm.last_lent(project, "#0") is None and pm.last_lent(project, "#5") is not None


def test_the_cards_file_the_role_reads_carries_the_line():
    """The card's file in the role's facts (`model._render_card`) says what its last run was lent,
    and the read model puts it there for every card of the board (`_one_member`)."""
    import inspect

    from beeverforge.product import model

    lent = {"commit": "a" * 40, "at": "2026-12-11T11:00:00+00:00", "pinned": "", "requirement": ""}
    card = {"ref": "21", "title": "Map the rules", "lent": lent}
    text = model._render_card("shop", card, [], [], model.Names())  # noqa: SLF001

    assert model.lent_line(lent) in text
    assert 'card["lent"] = lent' in inspect.getsource(model._one_member)  # noqa: SLF001
