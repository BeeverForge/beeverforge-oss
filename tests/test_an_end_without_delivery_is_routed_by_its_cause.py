"""An end without delivery is classified once, keeps the builder's finding word for word, and goes
to its owner by its cause.

WHAT WAS BUILT SIDE BY SIDE, AND MET AT THE RUN'S END. One change ended a run that found its card
needs refinement instead of parking it on the project's lane: the card goes back to the backlog
awaiting refinement, and the product owner takes it to its requester. Another gave the builder the
product's documents and a structured way to say what it lacked: what it needed, where it looked,
what would unblock it. Apart, the first recorded a clipped sentence and asked the product owner
about its first three hundred characters, and the second parked. Together they are one design, and
this file holds it:

  * THE CAUSE IS DECIDED IN ONE PLACE (`contracts/refinement.py::classify`), from facts: the
    card's content, a capability the deployment lacks, a broken environment, or a builder that
    gave no reason — and each has one owner;
  * A RUN THAT WAS NOT LENT THE PRODUCT'S DOCUMENTS NEVER BLAMES THE CARD: whatever the builder
    said it lacked, the run parks as an impediment about the RUN, its cause declared, and the
    card is not sent to be rewritten;
  * THE BUILDER'S FINDING IS WHAT THE CARD'S RECORD KEEPS — part by part, word for word, never cut
    to a note's length — and what the product owner's question is built from; a builder that gave
    no reason is said as that; the finding and the agent's last words never both speak;
  * ONE FUNCTION ROUTES BY CAUSE (`runtime/endings.py::route`): the product owner's goes to the
    backlog and the question; the operators' is never recorded as a refinement nor asked of the
    product owner;
  * THE START CHECK'S REFUSAL IS THE CARD'S TOO: back in the backlog awaiting refinement with the
    product owner, never in the column of the parked jobs;
  * "UNCHANGED" COUNTS THE REQUIREMENT: a card whose requirement reads differently to its next run
    starts again; a commit the card pins is one of its own lines; a move of the context
    repository's head that changes neither is no change;
  * THE BUILDER'S REACH IS ASKED OF THE TREE ITS RUN WOULD BE LENT: a document filed after the
    commit a card pins is not within that card's reach.

On the real workflow: `test_the_finding_reaches_the_product_owner_from_the_workflow.py`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState, RefinementFinding, parse_missing_material, refinement
from beeverforge.contracts.run import AgentRunResult, RunResult
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.lifecycle.record import History, Row
from beeverforge.runtime import endings
from beeverforge.runtime import product_material as pm
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.a_product_with_its_context import (
    REQUIREMENT_AT_THE_PIN,
    REQUIREMENT_PATH,
    REWRITTEN,
    a_card,
    a_code_repository,
    a_context_repository,
    a_project,
    a_runner,
    the_forge_serves,
)

git_bed = the_git_bed.git_bed

NEEDED = ("the input each eligibility rule reads, which the decision package does not list for rule "
          "R3: its table B8 stops at rule R2, and the rule catalogue names R3 without an input, so "
          "the mapping the card asks for cannot be completed for that rule without inventing one")
LOOKED = ["documents/decision-package.md (table B8)", "documents/rule-catalogue.md",
          "requirements/0011-map-the-rules-to-the-inputs.md"]
UNBLOCKS = ("the pricing team names the input rule R3 reads, or the card says R3 is out of its "
            "scope")
ADMIN = "po-admin-12"
ASKER = "ana-asked-77"


def _block(**over) -> str:
    body = {"needed": NEEDED, "looked": LOOKED, "unblocks": UNBLOCKS, **over}
    return ("I read the requirement and the documents it cites.\n\n```json\n"
            + json.dumps({"missing_material": body}, indent=1) + "\n```")


FINDING = parse_missing_material(_block())


# ── 1. the cause, decided in one place, and whose it is ─────────────────────────────────────────

def test_the_cause_is_decided_from_facts_in_one_place():
    assert refinement.classify(finding=FINDING, changed_nothing=True) == refinement.CARD_CONTENT
    assert refinement.classify(changed_nothing=True) == refinement.NO_REASON
    assert refinement.classify() == refinement.CARD_CONTENT, "a spec, a size, a scope"
    unread = "the context repository `acme/docs` could not be checked out"
    for finding in (FINDING, None):
        assert refinement.classify(finding=finding, changed_nothing=True,
                                   product_unread=unread) == refinement.ENVIRONMENT
        assert refinement.classify(
            finding=finding, changed_nothing=True, product_unread=unread,
            box_cannot_lend=True) == refinement.PLATFORM_CAPABILITY
    assert refinement.classify(product_unread=unread) == refinement.CARD_CONTENT, (
        "a run that DELIVERED something and was refused for its size is the card's")


def test_each_cause_has_one_owner_and_an_unknown_one_is_the_cards():
    assert {c: refinement.owner_of(c) for c in refinement.CAUSES} == {
        refinement.CARD_CONTENT: refinement.PRODUCT_OWNER,
        refinement.NO_REASON: refinement.PRODUCT_OWNER,
        refinement.PLATFORM_CAPABILITY: refinement.OPERATORS,
        refinement.ENVIRONMENT: refinement.OPERATORS,
        # a wait a door before the lane finds is a decision about what the card waits for, the
        # Tech Lead's (ready-before-the-lane) — never a refinement, never the operators'
        refinement.WAIT: refinement.TECH_LEAD}
    assert refinement.owner_of("") == refinement.owner_of("a-cause-of-a-later-build") == (
        refinement.PRODUCT_OWNER)


def _result(state=JobState.NEEDS_REFINEMENT, **more) -> RunResult:
    return RunResult(ticket_id="#21", state=state, note="x", **more)


def test_only_an_end_the_product_owner_owns_ends_the_job_for_refinement():
    from beeverforge.contracts import DecisionOption, DecisionRequest

    asks_a_decision = DecisionRequest(stage="plan", question="which total?", options=[
        DecisionOption(key="a", label="gross"), DecisionOption(key="b", label="net")])
    assert refinement.goes_to_the_product_owner(_result())
    assert refinement.cause_of(_result()) == refinement.CARD_CONTENT, (
        "an end that declares none — an older box — is the card's content, as it was")
    assert refinement.goes_to_the_product_owner(_result(refinement_cause=refinement.NO_REASON))
    assert not refinement.goes_to_the_product_owner(_result(decision=asks_a_decision)), (
        "a park with a decision is about the run")
    for operators in (refinement.ENVIRONMENT, refinement.PLATFORM_CAPABILITY):
        assert not refinement.goes_to_the_product_owner(_result(refinement_cause=operators))
    assert not refinement.goes_to_the_product_owner(_result(JobState.ON_HOLD))
    assert refinement.cause_of(_result(JobState.ON_HOLD)) == ""


def test_a_findings_parts_are_read_from_whatever_carried_them_and_bounded_as_the_block_was():
    assert refinement.parts_of(FINDING) == {"needed": NEEDED, "looked": LOOKED,
                                            "unblocks": UNBLOCKS, "by": "builder"}
    assert refinement.parts_of(FINDING.model_dump()) == refinement.parts_of(FINDING)
    assert refinement.parts_of(None) is None and refinement.parts_of({"needed": " "}) is None
    assert refinement.parts_of("a sentence") is None
    long = refinement.parts_of({"needed": "x" * 5000, "looked": [f"p{i}" for i in range(20)]})
    assert len(long["needed"]) == refinement.NEEDED_MAX
    assert len(long["looked"]) == refinement.LOOKED_MAX


# ── 2. the machine: every end declares its cause, and a run without the documents is no refinement

class _Lacks:
    """A builder that writes nothing and says what it lacked."""

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return AgentRunResult(ok=True, summary="material is missing", raw_output=_block(),
                              cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        raise AssertionError("a repair pass ran on a card whose material is missing")

    recover = repair


class _ChangesNothing(_Lacks):
    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return AgentRunResult(ok=True, summary="I found nothing to change.", cost_usd=0.01)


@pytest.fixture
def unreadable(tmp_path, monkeypatch):
    """A project whose context repository cannot be read from this deployment."""
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    the_forge_serves(monkeypatch, tmp_path / "no-such-repository")
    return a_project(tmp_path)


@pytest.mark.parametrize("agent", [_Lacks, _ChangesNothing], ids=["a finding", "no reason"])
def test_a_run_that_was_not_lent_the_products_documents_never_blames_the_card(
        git_bed, tmp_path, unreadable, agent):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = a_runner(repo, a_card(pin="0123456789ab"), agent(), tmp_path, project=unreadable)

    result = runner.run("#21")

    assert result.state is JobState.ON_HOLD, (
        f"{result.state}: the card would be sent to be rewritten for a repository this "
        f"deployment could not read")
    assert result.refinement_cause == refinement.ENVIRONMENT
    assert result.hold_cause == "environment", "the Tech Lead would read the note as prose"
    assert not refinement.goes_to_the_product_owner(result)
    assert "could not be read this run" in result.note and "not the card's to fix" in result.note
    assert "could not be checked out" in result.note, "the note does not say why"
    if agent is _Lacks:
        assert result.refinement_finding is not None
        assert result.refinement_finding.needed == NEEDED, "whoever repairs it reads the finding"
        assert NEEDED in result.note
    else:
        assert result.refinement_finding is None and "the builder gave no reason" in result.note


def test_a_box_that_cannot_lend_is_a_capability_the_deployment_lacks(git_bed, tmp_path,
                                                                     monkeypatch):
    from beeverforge.adapters.sandbox import WorktreeSandbox

    class _Plain(WorktreeSandbox):
        lend_read_only = None

    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    context = a_context_repository(git_bed, tmp_path / "context")
    the_forge_serves(monkeypatch, context.path)
    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = a_runner(repo, a_card(pin=context.pin), _Lacks(), tmp_path,
                      project=a_project(tmp_path), sandbox=_Plain(root=tmp_path / "wt"))

    result = runner.run("#21")

    assert result.state is JobState.ON_HOLD
    assert result.refinement_cause == refinement.PLATFORM_CAPABILITY
    assert "cannot open a directory read only" in result.note
    # ONE SENTENCE PER CAUSE: a resume runs in the same kind of box and parks again, so the remedy
    # is a box that can lend, never "make them readable and resume"
    assert "box that can lend" in result.note and "resume" not in result.note.split(
        "This is not the card's to fix")[1]


class _SeesTheBrief(_Lacks):
    """A builder that records what its brief told it of the product's documents, and lacks."""

    def __init__(self) -> None:
        self.saw: dict = {}

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        from beeverforge.adapters.agent.base import ticket_brief

        self.saw = {"product": context.product, "brief": ticket_brief(context)}
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


def _an_empty_mount(tmp_path):
    """A box that answers a path for what it was lent where NOTHING of it is: what a daemon that
    does not share the worker's filesystem mounts, and what a box whose user cannot read the
    lender's files sees."""
    from beeverforge.adapters.sandbox import WorktreeSandbox

    nothing = tmp_path / "what-the-daemon-mounted"
    nothing.mkdir()

    class _MountsNothing(WorktreeSandbox):
        def lend_read_only(self, host_dir):
            return str(nothing)

    return _MountsNothing(root=tmp_path / "wt")


def test_what_was_lent_is_opened_from_inside_the_box_before_the_brief_says_it_is_there(
        git_bed, tmp_path, monkeypatch, caplog):
    """The lender exported it and the box answered a path, and neither knows whether the agent's
    own user can open what is at that path. The run finds out, and says so: the brief, the journal
    and the log say the documents could not be read this run — and the card is never blamed."""
    from beeverforge.observability import InMemoryEventSink

    caplog.set_level(logging.WARNING)
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    context = a_context_repository(git_bed, tmp_path / "context")
    the_forge_serves(monkeypatch, context.path)
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent, events = _SeesTheBrief(), InMemoryEventSink()
    runner = a_runner(repo, a_card(pin=context.pin), agent, tmp_path,
                      project=a_project(tmp_path), sandbox=_an_empty_mount(tmp_path),
                      events=events)

    result = runner.run("#21")

    assert agent.saw["product"].root == "", "the brief names a folder the box cannot open"
    assert "The product's documents could not be read this run" in agent.saw["brief"]
    assert "could not open what it was lent" in agent.saw["brief"]
    assert REQUIREMENT_AT_THE_PIN.strip().splitlines()[-1] in agent.saw["brief"], (
        "the requirement the platform read is still the builder's to work from")
    assert "BEEVERFORGE_PRODUCT_MATERIAL_UNREAD" in caplog.text
    assert any(e.kind == "warning" and "could not be read this run" in e.message
               for e in events.events), "the journal does not say it"
    assert result.state is JobState.ON_HOLD and result.refinement_cause == refinement.ENVIRONMENT
    assert "could not open what it was lent" in result.note


def test_a_box_that_opens_what_it_was_lent_is_told_where_it_is(git_bed, tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    context = a_context_repository(git_bed, tmp_path / "context")
    the_forge_serves(monkeypatch, context.path)
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _SeesTheBrief()
    runner = a_runner(repo, a_card(pin=context.pin), agent, tmp_path, project=a_project(tmp_path))

    result = runner.run("#21")

    assert agent.saw["product"].root and "checked out READ ONLY at" in agent.saw["brief"]
    assert result.state is JobState.NEEDS_REFINEMENT
    assert result.refinement_cause == refinement.CARD_CONTENT


def test_the_file_the_box_is_asked_to_open_is_the_requirement_else_the_first_lent(
        git_bed, tmp_path, monkeypatch):
    cache = RepoCache(root=tmp_path / "cache")
    context = a_context_repository(git_bed, tmp_path / "context")
    the_forge_serves(monkeypatch, context.path)
    project = a_project(tmp_path)
    for card_, expected in ((a_card(pin=context.pin), REQUIREMENT_PATH),
                            (a_card(cites=None, requirement_path="not/there.md"),
                             "documents/decision-package.md")):
        material = pm.lend(project, card_, cache=cache)
        try:
            assert pm.a_file_of(material) == expected
        finally:
            pm.give_back(material)
    assert pm.a_file_of(pm.ProductMaterial(docs_repo="acme/docs")) == ""


def test_a_finding_with_the_documents_in_reach_is_the_cards_content(git_bed, tmp_path,
                                                                    monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    context = a_context_repository(git_bed, tmp_path / "context")
    the_forge_serves(monkeypatch, context.path)
    repo = a_code_repository(git_bed, tmp_path / "repo")
    runner = a_runner(repo, a_card(pin=context.pin), _Lacks(), tmp_path,
                      project=a_project(tmp_path))

    result = runner.run("#21")

    assert result.state is JobState.NEEDS_REFINEMENT
    assert result.refinement_cause == refinement.CARD_CONTENT
    assert refinement.goes_to_the_product_owner(result)
    assert "not the card's to fix" not in result.note


def test_a_spec_the_gate_refuses_declares_the_cards_content(git_bed, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    result = a_runner(repo, a_card(criteria=()), _Lacks(), tmp_path).run("#21")

    assert result.state is JobState.NEEDS_REFINEMENT
    assert result.refinement_cause == refinement.CARD_CONTENT


# ── 3. the record keeps the finding part by part, and every sentence is built from it ──────────

def card(ref: str = "67", **more) -> Ticket:
    base = {"id": ref, "title": "Map the rules to the inputs",
            "objective": "The pricing team sees which input each eligibility rule reads",
            "repo": "acme", "acceptance_criteria": [AcceptanceCriterion(text="every rule mapped")],
            "raw": "## Objective\n\nThe pricing team sees which input each rule reads\n"}
    base.update(more)
    return Ticket(**base)


def row(seq: int, event: str, facts: dict) -> Row:
    return Row(card="67", seq=seq, event_id=f"e{seq}", event=event, by="the job", facts=facts,
               ts="2026-12-08T10:00:00+00:00")


NOTE = ("the agent finished its pass and changed nothing on `beeverforge/67`, so “Map the rules to "
        f"the inputs” has no change delivered: {FINDING.text}")


def _stamped(**more) -> dict:
    return endings.stamp(endings.REFINEMENT, NOTE, endings.digest(card()),
                         at="2026-12-08T10:00:00+00:00", **more)


def _held(**more) -> endings.Held:
    history = History(rows=(row(1, "refused", {endings.ENDED: _stamped(**more)}),))
    return endings.judge("67", history, card(), thread=[])


def test_the_record_keeps_the_finding_part_by_part_whole_beside_a_reason_it_may_cut():
    assert len(NOTE) > endings.REASON_LIMIT, "this note fits the record's reason: it proves nothing"
    said = _stamped(finding=FINDING, cause=refinement.CARD_CONTENT)

    assert said["finding"] == {"needed": NEEDED, "looked": LOOKED, "unblocks": UNBLOCKS,
                               "by": "builder"}
    assert said["cause"] == refinement.CARD_CONTENT
    assert len(said["reason"]) == endings.REASON_LIMIT and UNBLOCKS not in said["reason"]
    [read] = endings.streak(History(rows=(row(1, "refused", {endings.ENDED: said}),)))
    assert read.finding == said["finding"] and read.cause == refinement.CARD_CONTENT


def test_a_row_written_before_findings_reads_as_it_always_did():
    plain = endings.stamp(endings.REFINEMENT, "x", "d1", at="2026-12-08T10:00:00+00:00")
    assert set(plain) == {"outcome", "reason", "at", "digest", "by"}
    [read] = endings.streak(History(rows=(row(1, "refused", {endings.ENDED: plain}),)))
    assert read.finding is None and read.cause == "" and read.requirement == ""


def test_the_question_is_built_from_the_findings_parts_word_for_word():
    asked = endings.question("67", NOTE, finding=FINDING, cause=refinement.CARD_CONTENT,
                             language="en")

    assert asked.startswith("#67 needs refining before the factory can build it. Its last run "
                            "could not deliver it without material it did not have.")
    assert f"It needed: “{NEEDED}”." in asked
    assert "It looked in: " + ", ".join(f"`{p}`" for p in LOOKED) + "." in asked
    assert f"What would unblock it: “{UNBLOCKS}”." in asked
    assert asked.rstrip().endswith("so that a run can do it?")
    assert "changed nothing on `beeverforge/67`" not in asked, (
        "the note's own sentence speaks beside the finding it carries")
    assert asked.count(NEEDED) == 1


def test_the_same_question_from_the_mapping_a_park_or_an_activity_carried():
    assert endings.question("67", NOTE, finding=FINDING.parts(), language="en") == (
        endings.question("67", NOTE, finding=FINDING, language="en"))


def test_a_finding_that_looked_nowhere_and_names_nothing_that_unblocks_it_is_still_said():
    bare = parse_missing_material('```json\n{"missing_material": {"needed": "the rule table"}}\n```')
    asked = endings.question("67", "x", finding=bare, language="en")
    assert "It needed: “the rule table”. It looked in: nowhere it could name." in asked
    assert "What would unblock it" not in asked


def test_a_builder_that_gave_no_reason_is_asked_about_as_that():
    note = ("the agent finished its pass and changed nothing on `beeverforge/67`, and the builder "
            "gave no reason, so “Map the rules” has no change delivered and no pull request. Its "
            "last words: “I found nothing to change.”")
    asked = endings.question("67", note, cause=refinement.NO_REASON, language="en")

    assert "Its last run changed nothing, and the builder gave no reason" in asked
    assert "What it left: “" in asked and "I found nothing to change." in asked
    assert "or is what it asks for already true?" in asked
    assert "material it did not have" not in asked


def test_an_end_with_no_finding_quotes_what_was_found_whole():
    reason = ("It cannot start yet: " + "the criterion “the panels align” names no check this "
              "project can run; " * 9 + "name the check.")
    assert endings.REASON_LIMIT < len(reason) < endings.SAID_LIMIT
    run = endings.question("67", reason, language="en")
    check = endings.question("67", reason, found_by=endings.START_CHECK, language="en")
    assert f"Its last run found: “{reason}”." in run
    assert f"The start check found: “{reason}”." in check


def test_a_refinement_that_came_back_twice_puts_the_finding_to_the_admins_whole():
    asked = endings.question("67", NOTE, finding=FINDING, twice=True, language="en")
    assert asked.startswith("#67 came back needing refinement twice")
    assert NEEDED in asked and UNBLOCKS in asked and all(place in asked for place in LOOKED)
    assert "A product admin decides" in asked


def test_a_door_that_turns_the_card_away_says_the_finding_part_by_part():
    held = _held(finding=FINDING, cause=refinement.CARD_CONTENT)
    text = endings.said(held, language="en")

    assert text.startswith("Not started: this card is awaiting refinement with the product owner. "
                           "Its last run, on 2026-12-08, found: the builder could not deliver it "
                           "without material it did not have.")
    assert NEEDED in text and UNBLOCKS in text and all(place in text for place in LOOKED)
    assert "Nothing on the card changed since." in text
    assert "changed nothing on `beeverforge/67`" not in text


def test_the_board_and_the_roles_say_what_the_builder_needed():
    held = _held(finding=FINDING)
    said = endings.said_awaiting(held.quoted, language="en")
    assert said.startswith("awaiting refinement with the product owner since 2026-12-08: the "
                           "builder could not deliver it without material it did not have.")
    assert NEEDED in said and UNBLOCKS in said


def test_the_start_checks_refusal_is_said_as_the_start_checks():
    held = _held(found_by=endings.START_CHECK)
    assert "The start check, on 2026-12-08, found: “" in endings.said(held, language="en")
    assert "Its last run" not in endings.said(held, language="en")


def test_the_finding_is_framed_in_the_projects_language_around_the_builders_own_words():
    asked = endings.question("67", NOTE, finding=FINDING, language="pt-BR")
    assert "precisa de refinamento antes de a fábrica poder construí-lo" in asked
    assert f"Precisava de: “{NEEDED}”." in asked and f"O que destravaria: “{UNBLOCKS}”." in asked
    held = _held(finding=FINDING)
    assert f"Precisava de: “{NEEDED}”" in endings.said(held, language="pt-BR")
    assert NEEDED in endings.said(held, language="pt-PT")


# ── 4. on real parts: the local board, the SQLite store a deployment runs ───────────────────────

@pytest.fixture
def deployment(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.add(Project(name="acme", repo_path=str(tmp_path), language="en", lane=1,
                         tracker=ProviderRef(kind="local", repo="acme", options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=[ADMIN])))
    project = registry.get("acme")
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    yield project
    forget_board()


def _tracker(project):
    from beeverforge.adapters.tracker.registry import build_tracker

    return build_tracker(project)


def _board(project):
    from beeverforge.adapters.board import build_board

    return build_board(project)


def _column(project, ref: str) -> str:
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.contracts.refs import canonical_ref

    board = _board(project)
    return stage_key(board, (board.columns() or {}).get(canonical_ref(ref), ""))


BODY = ("## Objective\n\nThe pricing team sees which input each rule reads\n\n"
        "## Acceptance criteria\n\n- every rule is mapped\n")


def _queued(project, title: str = "Map the rules to the inputs") -> str:
    ref = _tracker(project).create_ticket(title=title, body=BODY, requester=ASKER)
    _board(project).set_column(issue=ref, issue_url="", name="TO-DO")
    return ref.lstrip("#")


def _comments(project, ref: str) -> list[str]:
    return [c.body for c in _tracker(project).comments(ref) or []]


def _ended(project, ref: str) -> list[dict]:
    from beeverforge.lifecycle import record

    rows = record.read(record.keyed_sink(), project.name, ref).rows
    return [r.facts[endings.ENDED] for r in rows if endings.ENDED in r.facts]


@pytest.fixture
def asked(monkeypatch) -> list[dict]:
    from beeverforge.runtime.temporal import asks

    calls: list[dict] = []

    def _ask_first(project, tracker, ticket, questions, **kw):
        calls.append({"questions": questions, **kw})
        return asks.Asked(outcome=asks.ASKED, asked=1)

    monkeypatch.setattr(asks, "ask_first", _ask_first)
    return calls


def _asking(project) -> endings.Asking:
    return endings.Asking(comment=_tracker(project).comment,
                          now=lambda: "2026-12-10T10:00:00+00:00",
                          event_id=lambda name: f"{name}-1")


def _routed(project, ref: str, **more) -> endings.Routed:
    said = {"cause": refinement.CARD_CONTENT, "reason": NOTE, "finding": FINDING,
            "tracker": _tracker(project), "event_id": "refused-1", "box_said": False,
            "asking": _asking(project), **more}
    return endings.route(project, ref, **said)


def test_the_product_owners_end_goes_to_the_backlog_with_the_finding_and_the_question(
        deployment, asked):
    ref = _queued(deployment)

    done = _routed(deployment, ref)

    assert done.owner == refinement.PRODUCT_OWNER and done.awaiting and done.asked == "asked"
    assert _column(deployment, ref) == "backlog"
    [stamped] = _ended(deployment, ref)
    assert stamped["finding"]["needed"] == NEEDED and stamped["finding"]["looked"] == LOOKED
    assert stamped["finding"]["unblocks"] == UNBLOCKS and stamped["cause"] == "card-content"
    [note] = _comments(deployment, ref)
    assert "awaiting refinement with the product owner" in note
    assert NEEDED in note and UNBLOCKS in note, "the door's one comment cut the finding"
    [call] = asked
    assert call["trigger"] == "refinement" and call["park"] is False and call["group"] == "gate"
    assert call["once"] is True
    [question] = call["questions"]
    assert question == endings.question(ref, NOTE, finding=FINDING, language="en")


def test_an_end_whose_cause_is_the_operators_is_never_put_to_the_product_owner(
        deployment, asked, caplog):
    ref = _queued(deployment)

    with caplog.at_level(logging.WARNING, logger="beeverforge.endings"):
        done = _routed(deployment, ref, cause=refinement.ENVIRONMENT)

    assert done.owner == refinement.OPERATORS and not done.awaiting
    assert asked == [], "a person was asked to rewrite a card that was never the problem"
    assert _column(deployment, ref) == "todo" and _ended(deployment, ref) == []
    assert _comments(deployment, ref) == []
    assert endings.NOT_THE_PRODUCT_OWNERS in caplog.text and f"acme {ref}" in caplog.text


def test_a_caller_that_put_its_own_question_records_and_asks_nobody(deployment, asked):
    ref = _queued(deployment)

    done = _routed(deployment, ref, asking=None)

    assert done.awaiting and asked == [] and done.asked.startswith("not asked")


def test_a_refinement_that_comes_back_twice_unchanged_goes_to_the_admins_with_the_finding(
        deployment, asked):
    ref = _queued(deployment)
    _routed(deployment, ref)
    _board(deployment).set_column(issue=ref, issue_url="", name="TO-DO")

    done = _routed(deployment, ref, event_id="refused-2")

    assert done.twice
    assert asked[-1]["asked_of"] == (ADMIN,)
    assert "came back needing refinement twice" in asked[-1]["questions"][0]
    assert NEEDED in asked[-1]["questions"][0]


def test_the_box_handing_back_a_refusal_records_the_finding_and_the_cause(deployment):
    from beeverforge.contracts.run import HandedBack
    from beeverforge.lifecycle import handed_back

    ref = _queued(deployment)
    result = RunResult(ticket_id=ref, state=JobState.NEEDS_REFINEMENT, note=NOTE,
                       refinement_finding=FINDING, refinement_cause=refinement.CARD_CONTENT,
                       handed_back=[HandedBack(state=JobState.NEEDS_REFINEMENT, reason=NOTE)])

    handed_back.apply(deployment, ref, result, event_id="run-1", tracker=_tracker(deployment))

    [stamped] = _ended(deployment, ref)
    assert stamped["finding"] == FINDING.parts() and stamped["cause"] == "card-content"
    assert _column(deployment, ref) == "backlog"


def test_a_refusal_whose_cause_is_the_operators_is_a_park_never_a_refinement_on_the_record(
        deployment):
    from beeverforge.contracts.run import HandedBack
    from beeverforge.lifecycle import handed_back

    ref = _queued(deployment)
    result = RunResult(ticket_id=ref, state=JobState.NEEDS_REFINEMENT, note=NOTE,
                       refinement_finding=FINDING, refinement_cause=refinement.ENVIRONMENT,
                       handed_back=[HandedBack(state=JobState.NEEDS_REFINEMENT, reason=NOTE)])

    [moved] = handed_back.apply(deployment, ref, result, event_id="run-1",
                                tracker=_tracker(deployment))

    assert moved.event.value == "parked" and _ended(deployment, ref) == []
    assert _column(deployment, ref) != "backlog"
    # NOTHING RECORDS IT ON THE CARD AS A REFINEMENT (ADR-0055): the park's own state is on hold
    assert moved.facts["job_state"] == JobState.ON_HOLD.value


def test_the_run_end_activity_routes_the_finding_it_was_handed(deployment, asked, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _queued(deployment)
    monkeypatch.setattr(acts, "_tracker_for", lambda project: _tracker(project))

    said = asyncio.run(acts.end_for_refinement(HoldSyncInput(
        project="acme", issue=ref, state="needs_refinement", note=NOTE,
        finding=FINDING.parts(), cause=refinement.CARD_CONTENT)))

    assert said == "asked" and _column(deployment, ref) == "backlog"
    [stamped] = _ended(deployment, ref)
    assert stamped["finding"]["needed"] == NEEDED
    assert NEEDED in asked[0]["questions"][0] and UNBLOCKS in asked[0]["questions"][0]


def test_the_run_end_activity_never_asks_the_product_owner_about_the_operators_cause(
        deployment, asked, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import HoldSyncInput

    ref = _queued(deployment)
    monkeypatch.setattr(acts, "_tracker_for", lambda project: _tracker(project))

    said = asyncio.run(acts.end_for_refinement(HoldSyncInput(
        project="acme", issue=ref, state="needs_refinement", note=NOTE,
        finding=FINDING.parts(), cause=refinement.PLATFORM_CAPABILITY)))

    assert said.startswith("not asked") and asked == [] and _ended(deployment, ref) == []


# ── 5. the start check's refusal is the card's too: the backlog, never Needs Action ────────────

REFUSAL = ("It cannot start yet: the criterion “the panels align on a narrow screen” needs a "
           "browser, and this project runs no check in one — add a check that opens the page, or "
           "mark the criterion for a person to verify.")


def test_a_card_the_start_check_refuses_goes_back_to_the_product_owner_in_the_backlog(
        deployment, asked):
    from beeverforge.runtime.temporal import activities as acts

    ref = _queued(deployment)
    tracker = _tracker(deployment)

    acts._return_unready(deployment, tracker, tracker.get_ticket(ref), REFUSAL, "en")

    assert _column(deployment, ref) == "backlog", (
        "a card that is not ready sat in the column of the parked jobs, with no job behind it")
    [stamped] = _ended(deployment, ref)
    assert stamped["outcome"] == endings.REFINEMENT and stamped["cause"] == "card-content"
    assert stamped["found_by"] == endings.START_CHECK
    [note] = _comments(deployment, ref)
    assert note.startswith("_Back in the backlog, awaiting refinement with the product owner")
    assert REFUSAL in note
    [call] = asked
    assert call["park"] is False and call["group"] == "gate" and call["once"] is True
    assert f"The start check found: “{REFUSAL}”." in call["questions"][0]


def test_the_card_it_refused_is_not_started_again_unchanged_and_says_the_start_check_found_it(
        deployment, asked):
    from beeverforge.runtime.temporal import activities as acts

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    acts._return_unready(deployment, tracker, tracker.get_ticket(ref), REFUSAL, "en")
    _board(deployment).set_column(issue=ref, issue_url="", name="TO-DO")

    admitted = asyncio.run(acts.not_unchanged_since_it_ended(
        deployment, [ref], {}, tracker=tracker, board=_board(deployment)))

    assert admitted == [] and _column(deployment, ref) == "backlog"
    assert "The start check, on " in _comments(deployment, ref)[-1]


def test_a_question_that_already_reached_nobody_is_not_put_a_second_time(deployment, asked):
    from beeverforge.runtime.temporal import activities as acts

    ref = _queued(deployment)
    tracker = _tracker(deployment)

    acts._return_unready(deployment, tracker, tracker.get_ticket(ref), REFUSAL, "en", ask=False)

    assert _column(deployment, ref) == "backlog" and asked == []
    assert len(_comments(deployment, ref)) == 1, "one refusal, one sentence on the card"


# ── 6. one order at every start door: how the card last ended, before what it waits for ────────

def test_the_poller_asks_how_a_card_that_waits_last_ended(monkeypatch, tmp_path):
    """On the poller's own world: card 2 waits for card 1, which is open. The question of how a
    card last ended is put about BOTH — it was put only about the card that waits for nothing,
    after the wait had taken the other out."""
    from beeverforge.runtime.temporal import activities as acts
    from tests.test_a_card_waits_for_the_cards_it_depends_on import _floor, _world
    from tests.test_a_card_waits_for_the_cards_it_depends_on import _scan as _poll

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    _world(monkeypatch, tmp_path, cards=[("1", []), ("2", ["1"])], lane=2)
    _floor(monkeypatch, 2)
    asked: list[list[str]] = []

    async def _nothing_held(project, admitted, read, **_kw):
        asked.append(list(admitted))
        return list(admitted)

    monkeypatch.setattr(acts, "not_unchanged_since_it_ended", _nothing_held)

    assert _poll() == ["1"], "the card that waits started beside its prerequisite"
    assert asked == [["1", "2"]]


def test_a_card_awaiting_refinement_that_also_waits_is_told_the_one_stronger_reason(
        deployment, asked, monkeypatch):
    """It was told only that it waits, sat in the queue, and was turned away the day its
    prerequisite landed. The manual scan, on real parts: one comment, the refinement's."""
    from beeverforge import actions
    from beeverforge.product.authoring import with_depends_on
    from tests.test_the_action_layer import _AsyncReturns, _FakeTemporalClient

    prerequisite = _queued(deployment, "Build the rule catalogue")
    tracker = _tracker(deployment)
    waits = tracker.create_ticket(
        title="Map the rules to the inputs", requester=ASKER,
        body=with_depends_on(BODY, [f"#{prerequisite}"], by=ASKER,
                             at="2026-12-08T09:00:00+00:00",
                             because="the catalogue comes first")).lstrip("#")
    _board(deployment).set_column(issue=waits, issue_url="", name="TO-DO")
    assert [str(d).lstrip("#") for d in tracker.get_ticket(waits).depends_on] == [prerequisite], (
        "this card waits for nothing: the test proves nothing")
    assert _routed(deployment, waits, asking=None).awaiting
    _board(deployment).set_column(issue=waits, issue_url="", name="TO-DO")
    before = len(_comments(deployment, waits))
    engine = _FakeTemporalClient(running=[f"beeverforge-acme-{prerequisite}"])
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(engine))
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "3")

    done = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="acme"))

    assert done.ok, done.message
    assert done.data["turned_away"] == [waits] and engine.launched == []
    said = _comments(deployment, waits)[before:]
    assert len(said) == 1 and "awaiting refinement with the product owner" in said[0], said
    assert _column(deployment, waits) == "backlog"


# ── 7. "unchanged" counts the requirement the next run would be handed ─────────────────────────

@pytest.fixture
def context(git_bed, tmp_path, monkeypatch):
    ctx = a_context_repository(git_bed, tmp_path / "context")
    the_forge_serves(monkeypatch, ctx.path)
    return ctx


@pytest.fixture
def cache(tmp_path):
    return RepoCache(root=tmp_path / "cache")


def _commit(repo, message: str) -> str:
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgSign=false", "commit", "-qm", message],
                   check=True, capture_output=True)
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def test_the_commit_a_card_pins_is_one_of_its_own_lines(context):
    """A card aligned to a revised requirement has its Source line rewritten with the new commit:
    that alone makes it read differently to its next run."""
    assert endings.digest(a_card(pin=context.pin)) != endings.digest(a_card(pin=context.head))
    assert endings.digest(a_card(pin=context.pin)) == endings.digest(a_card(pin=context.pin))


def test_the_requirement_is_digested_as_the_next_run_would_be_handed_it(context, cache,
                                                                        tmp_path):
    project = a_project(tmp_path)
    pinned = pm.requirement_digest(project, a_card(pin=context.pin), cache=cache)
    at_head = pm.requirement_digest(project, a_card(), cache=cache)

    assert pinned and at_head and pinned != at_head, (
        "the head rewrote the requirement after the pin: the two runs read different texts")
    assert pm.requirement_digest(project, a_card(pin=context.head), cache=cache) == at_head
    assert REWRITTEN not in REQUIREMENT_AT_THE_PIN


def test_a_move_of_the_head_that_leaves_the_requirement_alone_changes_nothing(context, cache,
                                                                              tmp_path):
    project = a_project(tmp_path)
    before = {pin: pm.requirement_digest(project, a_card(pin=pin), cache=cache)
              for pin in (context.pin, "")}
    (context.path / "documents" / "an-unrelated-note.md").write_text("Nothing about the rules.\n")
    _commit(context.path, "an unrelated note")

    assert {pin: pm.requirement_digest(project, a_card(pin=pin), cache=cache)
            for pin in (context.pin, "")} == before


def test_a_requirement_revised_at_the_head_moves_the_digest_of_a_card_that_pins_nothing(
        context, cache, tmp_path):
    project = a_project(tmp_path)
    unpinned, pinned = a_card(), a_card(pin=context.pin)
    before = (pm.requirement_digest(project, unpinned, cache=cache),
              pm.requirement_digest(project, pinned, cache=cache))
    (context.path / REQUIREMENT_PATH).write_text(REQUIREMENT_AT_THE_PIN + "\nRule R3 reads age.\n")
    _commit(context.path, "the requirement, revised")

    assert pm.requirement_digest(project, unpinned, cache=cache) != before[0]
    assert pm.requirement_digest(project, pinned, cache=cache) == before[1], (
        "a card that pins a commit is lent that commit: its requirement did not move")


def test_nothing_to_compare_is_never_a_digest(context, cache, tmp_path):
    project = a_project(tmp_path)
    assert pm.requirement_digest(project, a_card(cites=None, requirement_path="x.md").model_copy(
        update={"raw": "## Objective\n\nno source here\n"}), cache=cache) == ""
    assert pm.requirement_digest(a_project(tmp_path, docs_repo=""), a_card(), cache=cache) == ""
    gone = a_card(requirement_path="requirements/0099-not-there.md", cites=99)
    assert pm.requirement_digest(project, gone, cache=cache) == ""


def _history_with(requirement: str) -> History:
    said = endings.stamp(endings.REFINEMENT, "x", endings.digest(card()), requirement=requirement,
                         at="2026-12-08T10:00:00+00:00")
    return History(rows=(row(1, "refused", {endings.ENDED: said}),))


def test_a_card_whose_requirement_was_revised_is_not_unchanged():
    history = _history_with("the-text-as-it-ended")

    assert endings.judge("67", history, card(), thread=[],
                         requirement="the-text-as-it-ended") is not None
    assert endings.judge("67", history, card(), thread=[],
                         requirement="the-text-revised") is None, (
        "a card whose requirement was revised must be allowed to run again")


def test_a_requirement_that_cannot_be_read_just_now_is_never_a_change():
    assert endings.judge("67", _history_with("the-text-as-it-ended"), card(), thread=[],
                         requirement="") is not None
    assert endings.judge("67", _history_with(""), card(), thread=[],
                         requirement="whatever-it-reads-now") is not None


def test_the_door_reads_the_requirement_only_for_a_card_an_ending_recorded_one_for(monkeypatch):
    read: list = []
    monkeypatch.setattr(endings, "requirement_now",
                        lambda project, ticket, **_: read.append(ticket.id) or "the-text-revised")
    project = SimpleNamespace(name="acme-req", language="en")
    tracker = SimpleNamespace(comments=lambda ref: [])

    assert endings.held_for(project, card(), tracker=tracker,
                            history=_history_with("")) is not None
    assert read == [], "the context repository was read for a card that recorded no requirement"
    assert endings.held_for(project, card(), tracker=tracker,
                            history=_history_with("the-text-as-it-ended")) is None
    assert read == ["67"]


def test_a_board_of_held_cards_brings_the_documents_up_once(monkeypatch, tmp_path):
    from beeverforge.lifecycle import record

    synced: list = []
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path))
    monkeypatch.setattr(RepoCache, "_sync",
                        lambda self, project, *_: synced.append(project) or tmp_path)

    def digest(project, ticket, *, cache=None):
        (cache or RepoCache()).sync("acme-docs", "url")
        return "the-text-as-it-ended"

    monkeypatch.setattr(pm, "requirement_digest", digest)
    histories = {ref: _history_with("the-text-as-it-ended") for ref in ("67", "68", "69")}
    monkeypatch.setattr(record, "keyed_sink", lambda: object())
    monkeypatch.setattr(record, "cards", lambda sink, name: histories)
    project = SimpleNamespace(name="acme-req", language="en")
    tracker = SimpleNamespace(comments=lambda ref: [])

    found = endings.awaiting_in(project, {ref: card() for ref in histories}, tracker=tracker)

    assert set(found) == set(histories)
    assert synced == ["acme-docs"], "each card of the board brought the documents up again"


def test_an_ending_is_stamped_with_the_requirement_as_the_next_run_would_read_it(monkeypatch):
    monkeypatch.setattr(endings, "requirement_now", lambda project, ticket: "the-text-as-it-ended")
    tracker = SimpleNamespace(get_ticket=lambda ref: card())
    said = endings.stamp_for(SimpleNamespace(name="acme"), "67", tracker=tracker,
                             outcome=endings.SKIPPED, reason="skipped")
    assert said["requirement"] == "the-text-as-it-ended"


# ── 8. the builder's reach is asked of the tree its run would be lent ──────────────────────────

def _citing(text: str, *, pin: str = "") -> Ticket:
    return a_card(pin=pin, criteria=(text,))


def test_a_document_filed_after_the_commit_a_card_pins_is_within_that_cards_reach(
        context, cache, tmp_path):
    """AMENDED 2026-12-11 (K5): the pin fixes the requirement, not the library. The builder is lent
    the documents as they are when its run starts — the head — so a document filed after the card
    was written is in its reach, and the start check, asking the same tree, says so. Material the
    repository does not hold is still refused."""
    from beeverforge.product.readiness import UNCITED_MATERIAL, readiness

    (context.path / "documents" / "pricing-workbook.md").write_text("| C4 | age |\n")
    _commit(context.path, "the pricing workbook, filed after the card was written")
    project = a_project(tmp_path)
    cites = "Each rule reads the input given in table C4 of the pricing workbook."

    def kinds(ticket) -> list[str]:
        reach = pm.reach_for(project, ticket, cache=cache)
        return [p.kind for p in readiness(ticket, builder_reach=lambda _p: False,
                                          product_reach=reach)]

    assert kinds(_citing(cites)) == [], "a card that pins nothing is lent the head, where it is"
    assert kinds(_citing(cites, pin=context.pin)) == [], "a card that pins is lent the head too"
    assert kinds(_citing("Each rule reads the input given in table Z9 of the tariff sheet.",
                         pin=context.pin)) == [UNCITED_MATERIAL]
    assert kinds(_citing("Each rule reads the input given in table B8 of the decision package.",
                         pin=context.pin)) == []


def test_the_reach_and_the_lending_resolve_the_same_commit(context, cache, tmp_path):
    project = a_project(tmp_path)
    # AMENDED 2026-12-11 (K5): every run is lent the head, whatever the card pins
    for pin, lent in ((context.pin, context.head), ("", context.head),
                      ("0123456789ab", context.head)):
        assert pm.lent_commit(project, a_card(pin=pin), cache=cache) == lent
    material = pm.lend(project, a_card(pin=context.pin), cache=cache)
    try:
        assert material.commit == pm.lent_commit(project, a_card(pin=context.pin), cache=cache)
    finally:
        pm.give_back(material)


def test_many_cards_are_asked_on_one_read_of_the_context_repository(context, tmp_path,
                                                                    monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    synced: list = []
    real = RepoCache.sync

    def counting(self, *a, **kw):
        synced.append(a)
        return real(self, *a, **kw)

    monkeypatch.setattr(RepoCache, "sync", counting)
    per_card = pm.reaches(a_project(tmp_path))

    for pin in (context.pin, "", context.head):
        assert per_card(a_card(pin=pin))("documents/rule-catalogue.md")
    assert len(synced) == 1


# ── 9. the board shows the finding as data, and a former build's park hands its own over ───────

def test_the_board_hands_the_page_the_findings_parts_its_cause_and_who_found_it():
    from beeverforge.product import board_view

    ticket = SimpleNamespace(number="67", title="Map the rules to the inputs", body="",
                             column="Backlog", state="open")
    [found] = endings.streak(History(rows=(row(1, "refused", {endings.ENDED: _stamped(
        finding=FINDING, cause=refinement.CARD_CONTENT)}),)))
    board = board_view.compose(SimpleNamespace(name="acme"), tickets=[ticket],
                               stages={"Backlog": "backlog"}, verdicts={}, todo=[],
                               sessions={}, language="en", awaiting={"67": found})

    [shown] = board["columns"]["backlog"]
    awaiting = shown["awaiting_refinement"]
    assert awaiting["parts"] == {"needed": NEEDED, "looked": LOOKED, "unblocks": UNBLOCKS,
                                 "by": "builder"}
    assert awaiting["cause"] == "card-content" and awaiting["found_by"] == "run"
    assert NEEDED in awaiting["said"]


class _ParkedEngine:
    """An engine with one job a former build parked as needs refinement, its park carrying the
    builder's finding: it answers `awaiting_action` until it is skipped."""

    def __init__(self, ref: str, payload: dict):
        self.wf = f"beeverforge-acme-{ref}"
        self.parked: dict | None = payload
        self.signals: list = []

    async def list_workflows(self, _query: str):
        if self.parked is not None:
            yield SimpleNamespace(id=self.wf)

    def get_workflow_handle(self, wf_id, **_kw):
        engine = self

        class _Handle:
            async def query(self, *_a, **_kw):
                return engine.parked

            async def signal(self, name, *, args=()):
                engine.signals.append((wf_id, name, list(args)))
                engine.parked = None

        return _Handle()


def test_a_former_builds_park_hands_its_own_finding_to_the_record_and_the_question(
        deployment, asked, monkeypatch):
    from beeverforge import actions
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.NEEDS_REFINEMENT)
    parked = _ParkedEngine(ref, {
        "kind": "impediment", "state": "needs_refinement", "note": NOTE, "decision": None,
        "parked_at": "2026-12-08T10:00:00+00:00", "refinement_finding": FINDING.model_dump()})
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))

    done = asyncio.run(actions.perform("end_refinement_parks",
                                       by=actions.Actor(id="cli", via="cli", admin=True)))

    assert done.ok, done.message
    [ended] = done.data["ended"]
    assert ended["card"] == ref and ended["marked"] and ended["needed"] == NEEDED
    [stamped] = _ended(deployment, ref)
    assert stamped["finding"] == FINDING.parts()
    assert NEEDED in asked[0]["questions"][0] and UNBLOCKS in asked[0]["questions"][0]
    assert _column(deployment, ref) == "backlog" and len(parked.signals) == 1


def test_the_operators_command_ends_a_park_as_the_cause_the_park_declared(
        deployment, asked, monkeypatch):
    """A builder that gave no reason is asked about as that (`question_no_reason`): the command
    that ends a former build's parks records the cause the park carried, never card-content."""
    from beeverforge import actions
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.NEEDS_REFINEMENT)
    parked = _ParkedEngine(ref, {
        "kind": "impediment", "state": "needs_refinement", "note": NOTE, "decision": None,
        "parked_at": "2026-12-08T10:00:00+00:00", "refinement_finding": None,
        "refinement_cause": refinement.NO_REASON})
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))

    done = asyncio.run(actions.perform("end_refinement_parks",
                                       by=actions.Actor(id="cli", via="cli", admin=True)))

    assert done.ok and len(done.data["ended"]) == 1, done.message
    [stamped] = _ended(deployment, ref)
    assert stamped["cause"] == refinement.NO_REASON


def test_the_operators_command_tells_no_credential_the_parks_note_quotes(
        deployment, asked, monkeypatch, caplog):
    """The note goes on the card, in its record, to the product owner and in the answer: read back
    from each."""
    from beeverforge import actions
    from tests.test_the_action_layer import _AsyncReturns

    secret = "Sw0rdfish-for-the-forge"
    note = f"nothing was changed: https://deploy:{secret}@forge.example/acme/shop.git was refused"
    ref = _queued(deployment)
    _tracker(deployment).set_state(ref, JobState.NEEDS_REFINEMENT)
    parked = _ParkedEngine(ref, {
        "kind": "impediment", "state": "needs_refinement", "note": note, "decision": None,
        "parked_at": "2026-12-08T10:00:00+00:00", "refinement_finding": None})
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))

    done = asyncio.run(actions.perform("end_refinement_parks",
                                       by=actions.Actor(id="cli", via="cli", admin=True)))

    [ended], [stamped] = done.data["ended"], _ended(deployment, ref)
    told = [str(done.data), done.message, json.dumps(stamped), str(asked),
            *_comments(deployment, ref), caplog.text]
    assert [said for said in told if secret in said] == []
    assert "[credential withheld]" in ended["finding"] and "[credential withheld]" in str(stamped)


def test_a_park_about_the_run_is_never_ended_as_a_refinement_by_the_operators_command(
        deployment, asked, monkeypatch):
    """A park that only CARRIES the needs-refinement state while its declared cause is the
    operators' is theirs to resume: the command that ends a former build's refinements leaves it."""
    from beeverforge import actions
    from tests.test_the_action_layer import _AsyncReturns

    ref = _queued(deployment)
    parked = _ParkedEngine(ref, {
        "kind": "impediment", "state": "needs_refinement", "note": NOTE, "decision": None,
        "parked_at": "2026-12-08T10:00:00+00:00", "refinement_finding": FINDING.model_dump(),
        "refinement_cause": refinement.ENVIRONMENT})
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(parked))

    done = asyncio.run(actions.perform("end_refinement_parks",
                                       by=actions.Actor(id="cli", via="cli", admin=True)))

    assert done.ok and done.data["ended"] == [] and "nothing to do" in done.message
    assert parked.signals == [] and asked == [] and _ended(deployment, ref) == []


# ── 10. the builder's finding has one shape wherever it is carried ─────────────────────────────

def test_the_finding_is_one_shape_on_the_result_the_input_and_the_record():
    from beeverforge.runtime.temporal.io import HoldSyncInput

    assert isinstance(FINDING, RefinementFinding)
    carried = HoldSyncInput(project="p", issue="1", finding=FINDING.parts(), cause="card-content")
    assert refinement.parts_of(carried.finding) == _stamped(finding=FINDING)["finding"]
    old = HoldSyncInput(project="p", issue="1")
    assert old.finding is None and old.cause == "", "an input recorded before the fields"
