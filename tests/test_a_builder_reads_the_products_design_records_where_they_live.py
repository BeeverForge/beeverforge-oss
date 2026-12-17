"""A builder reads the product's design records where they live (T7, READ).

WHAT HAPPENED. A project's design records were declared documents of EVERY builder pass, inlined
newest first under the prompt budget, and the worker logged on every run of one project "the prompt
budget of 160,000 bytes leaves 14 of 45 declared documents out of this pass" — which records a pass
had was the budget's choice, never the card's.

WHAT IS PINNED, for a product whose context repository keeps its design records:

  1. the builder gets them with the product's material it is lent (`product_material.lent_records`);
  2. the records the card, the requirement it executes or the documents it cites name are in the
     prompt WHOLE and FIRST, never cut and never left out by the budget;
  3. every other record is NAMED by title and path, where the builder opens it — none is left out
     without being named, the ones past the reading bound counted;
  4. the review is handed the same: the cited whole, the others named;
  5. a record still in the code repository under a name the context repository holds was moved
     there, and is read once, from there;
  6. a project with no context repository is read exactly as before — the same brief, byte for
     byte — and a manifest that says its records are in the context repository when none were lent
     says so in the log, never silently.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters.agent.base import (
    RECORDS_CITED_HEADING,
    RECORDS_NAMED_HEADING,
    AgentContext,
    fit_documents,
    ticket_brief,
)
from beeverforge.contracts import AgentRunResult, JobState, Manifest
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.orchestrator.context import build_context, review_constraints
from beeverforge.product import records as rec
from beeverforge.runtime import product_material as pm
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.a_product_with_its_context import a_code_repository, a_project

git_bed = the_git_bed.git_bed

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "design_records"
CITED = "design-records/0002-prices-are-cached-for-a-minute.md"
FIRST = "design-records/0001-record-architecture-decisions.md"
THIRD = "design-records/0003-the-api-is-versioned.md"
SOURCE = ("## Source\n\nExecutes **REQ-0004** in `acme/shop-context` — "
          "`requirements/0004-show-the-price-history.md`.\n")


@pytest.fixture
def context(git_bed, tmp_path, monkeypatch):
    repo = the_git_bed.a_served_tree(git_bed, FIXTURE / "context", tmp_path / "context")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(repo))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    return repo


def _card(objective: str = "Show the price history.", *, raw: str = SOURCE,
          docs: tuple[str, ...] = ()) -> Ticket:
    return Ticket(id="#41", title="Show the price history", objective=objective,
                  repo="acme/shop", raw=raw, relevant_docs=list(docs),
                  acceptance_criteria=[AcceptanceCriterion(text="The page shows a week.")])


def _lent(tmp_path, card, *, root: str = "/product"):
    material = pm.lend(a_project(tmp_path, docs_repo="acme/shop-context"), card,
                       cache=RepoCache(root=tmp_path / "cache"))
    material.in_box = root
    return material


# ── 1 to 3. lent, cited whole and first, the others named ──────────────────────────────────────

def test_the_records_the_requirement_cites_are_lent_whole_and_the_others_named(context,
                                                                              tmp_path):
    material = _lent(tmp_path, _card())
    try:
        assert material.records_dir == "design-records"
        lent = pm.lent_records(material, _card())
        assert [r.path for r in lent.cited] == [CITED], "REQ-0004 cites ADR-0002"
        assert [(r.path, r.title) for r in lent.others] == [
            (FIRST, "ADR-0001: Record architecture decisions"),
            (THIRD, "The API is versioned by its path")]
        assert lent.open_at(lent.cited[0]) == f"/product/{CITED}"
    finally:
        pm.give_back(material)


@pytest.mark.parametrize("objective,docs", [
    ("Show the price history, as design record 3 says.", ()),
    ("Show it under 0003-the-api-is-versioned.md's rule.", ()),
    ("Show the price history.", ("docs/pricing.md",)),
])
def test_the_card_and_its_documents_cite_records_too(context, tmp_path, objective, docs):
    (context / "docs" / "pricing.md").write_text("# Pricing\n\nServed as ADR-0003 says.\n")
    subprocess.run(["git", "-C", str(context), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgSign=false", "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(context), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgSign=false", "commit", "-qm", "pricing"], check=True)
    card = _card(objective, raw="", docs=docs)
    material = _lent(tmp_path, card)
    try:
        lent = pm.lent_records(material, card)
        assert [r.path for r in lent.cited] == [THIRD]
    finally:
        pm.give_back(material)


def test_a_product_that_could_not_be_opened_lends_no_records(context, tmp_path):
    material = _lent(tmp_path, _card())
    try:
        material.unread = "this job's box could not open it"
        assert pm.lent_records(material, _card()) is None
    finally:
        pm.give_back(material)


def test_cited_means_cited():
    record = rec.Record(path="design-records/0012-the-cache.md", number=12, title="t", text="")
    for said in ("ADR-0012", "ADR 12", "adr-12", "design record 12", "0012-the-cache.md"):
        assert rec.cites(f"as {said} says", record), said
    for said in ("ADR-0120", "ADR-1", "REQ-0012", "12 cards", "ADR-00123"):
        assert not rec.cites(f"as {said} says", record), said


def _brief(tmp_path, card, lent, *, budget: str | None = None, monkeypatch=None,
           manifest=None) -> tuple[AgentContext, str]:
    if budget is not None:
        monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", budget)
    ctx = build_context(manifest or Manifest(validate={"test": "true"}), tmp_path, card,
                        knowledge_map="", records=lent)
    return ctx, ticket_brief(ctx)


def test_the_brief_carries_the_cited_record_whole_and_first_and_names_every_other(
        context, tmp_path, monkeypatch):
    long_tail = "\n\nA long rationale. " * 1200          # past the 8,000-character cut
    (context / CITED).write_text((context / CITED).read_text() + long_tail)
    subprocess.run(["git", "-C", str(context), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgSign=false", "commit", "-qam", "longer"], check=True)
    card = _card()
    code = tmp_path / "code"
    (code / "docs" / "adr").mkdir(parents=True)
    (code / "docs" / "adr" / "0007-a-code-rule.md").write_text("# ADR-0007: A code rule\n")
    material = _lent(tmp_path, card)
    try:
        lent = pm.lent_records(material, card)
        manifest = Manifest(validate={"test": "true"}, docs={"constraints": "docs/adr/*.md"})
        brief = ticket_brief(build_context(manifest, code, card, knowledge_map="",
                                           records=lent))
        # UNDER A BUDGET THE CITED RECORD ALONE PASSES, it is still kept whole
        monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "20000")
        ctx = build_context(manifest, code, card, knowledge_map="", records=lent)
    finally:
        pm.give_back(material)
    cited = (context / CITED).read_text()
    assert RECORDS_CITED_HEADING in brief and cited in brief, "the cited record is cut or missing"
    assert brief.index(RECORDS_CITED_HEADING) < brief.index(RECORDS_NAMED_HEADING)
    assert brief.index(RECORDS_CITED_HEADING) < brief.index(
        "### Constraints (ADRs — must not be violated)"), "the cited record is not first"
    named = brief[brief.index(RECORDS_NAMED_HEADING):]
    assert f"`/product/{FIRST}` — ADR-0001: Record architecture decisions" in named
    assert f"`/product/{THIRD}` — The API is versioned by its path" in named
    assert "ADR-0001: Record architecture decisions\n\n## Status" not in brief, \
        "a record the card does not cite was inlined"
    fit = fit_documents(ctx)
    assert all(d.path != CITED for d in fit.left_out), "the budget left out a cited record"


def test_every_record_past_the_reading_bound_is_counted(context, tmp_path, monkeypatch):
    monkeypatch.setattr(rec, "RECORDS_MAX", 2)
    card = _card()
    material = _lent(tmp_path, card)
    try:
        lent = pm.lent_records(material, card)
    finally:
        pm.give_back(material)
    assert lent.not_read == 1
    from beeverforge.orchestrator.context import records_index

    assert "…and 1 more under `/product/design-records/`" in records_index(lent)[-1]


# ── 4. the review ──────────────────────────────────────────────────────────────────────────────

def test_the_review_is_handed_the_cited_whole_and_the_others_named(context, tmp_path):
    card = _card()
    material = _lent(tmp_path, card)
    try:
        lent = pm.lent_records(material, card)
    finally:
        pm.give_back(material)
    handed = review_constraints(Manifest(validate={"test": "true"}), tmp_path, records=lent,
                                measure=lambda texts: sum(len(t) for t in texts), budget=1)
    assert handed[0] == (context / CITED).read_text(), "the cited record is not first, whole"
    assert FIRST in handed[-1] and THIRD in handed[-1] and "not shown here" in handed[-1]


# ── 5. a record moved is read once, from where it lives ────────────────────────────────────────

def test_a_code_record_of_a_name_the_context_holds_is_read_from_the_context(context, tmp_path):
    code = tmp_path / "code"
    (code / "docs" / "adr").mkdir(parents=True)
    (code / "docs" / "adr" / Path(CITED).name).write_text("# ADR-0002 (old copy)\n")
    (code / "docs" / "adr" / "0009-only-here.md").write_text("# ADR-0009: Only here\n")
    card = _card()
    material = _lent(tmp_path, card)
    try:
        lent = pm.lent_records(material, card)
    finally:
        pm.give_back(material)
    ctx = build_context(Manifest(validate={"test": "true"},
                                 docs={"constraints": "docs/adr/*.md"}), code, card,
                        knowledge_map="", records=lent)
    texts = ctx.document_texts()
    assert "# ADR-0002 (old copy)\n" not in texts and "# ADR-0009: Only here\n" in texts


# ── 6. no context repository: as before ────────────────────────────────────────────────────────

def test_a_project_with_no_context_repository_is_briefed_byte_for_byte_as_before(tmp_path):
    code = tmp_path / "code"
    (code / "docs" / "adr").mkdir(parents=True)
    for n in range(1, 4):
        (code / "docs" / "adr" / f"000{n}-r.md").write_text(f"# ADR-000{n}\n\nRule {n}.\n")
    manifest = Manifest(validate={"test": "true"}, docs={"constraints": "docs/adr/*.md"})
    card = _card(raw="")
    before = build_context(manifest, code, card, knowledge_map="")
    after = build_context(manifest, code, card, knowledge_map="", records=None, delivery=None)
    assert after == before and after.records_index == [] and after.delivery is None
    brief = ticket_brief(after)
    assert RECORDS_CITED_HEADING not in brief and RECORDS_NAMED_HEADING not in brief
    assert "### Constraints (ADRs — must not be violated)" in brief
    assert pm.lent_records(None, card) is None


def test_a_manifest_whose_records_are_in_the_context_says_so_when_none_were_lent(tmp_path,
                                                                                 caplog):
    caplog.set_level(logging.WARNING)
    build_context(Manifest(validate={"test": "true"}, docs={"records": "context"}), tmp_path,
                  _card(raw=""), knowledge_map="")
    assert any("WITHOUT them" in r.getMessage() for r in caplog.records), \
        "a pass ran without the product's design records and nothing said so"


def test_the_manifest_takes_records_in_the_context_and_nothing_else():
    assert Manifest(validate={"test": "true"}, docs={"records": "context"}).docs.records == \
        "context"
    with pytest.raises(ValueError):
        Manifest(validate={"test": "true"}, docs={"records": "elsewhere"})


# ── the run ────────────────────────────────────────────────────────────────────────────────────

class _Reads:
    def __init__(self) -> None:
        self.brief = ""

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.brief = ticket_brief(context)
        (Path(workspace.path) / "history.py").write_text("DAYS = 7\n")
        return AgentRunResult(ok=True, summary="done", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self.repair_brief = ticket_brief(context)
        (Path(workspace.path) / "history.py").write_text("DAYS = 14\n")
        return AgentRunResult(ok=True, summary="repaired", cost_usd=0.01)


class _Reviewer:
    def __init__(self) -> None:
        self.constraints: list[str] = []

    def review(self, *, sandbox, workspace, review_input):
        from beeverforge.contracts import ReviewResult

        self.constraints = list(review_input.constraints)
        return ReviewResult(decision="approved", score=90, summary="fine")


def test_a_run_is_briefed_and_reviewed_with_the_records_it_was_lent(git_bed, context, tmp_path,
                                                                    monkeypatch):
    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.observability import NullEventSink
    from beeverforge.orchestrator import JobRunner
    from tests.a_product_with_its_context import Forge, Tracker

    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent, reviewer = _Reads(), _Reviewer()
    card = _card()
    runner = JobRunner(tracker=Tracker(card), forge=Forge(), agent=agent,
                       sandbox=WorktreeSandbox(root=tmp_path / "wt"),
                       manifest=Manifest(validate={"test": "true"}), repo_path=repo,
                       reviewer=reviewer, events=NullEventSink(),
                       project=a_project(tmp_path, docs_repo="acme/shop-context"))

    result = runner.run("#41")

    assert result.state is JobState.PR_OPEN, result.note
    assert RECORDS_CITED_HEADING in agent.brief and "sixty seconds" in agent.brief
    assert RECORDS_NAMED_HEADING in agent.brief and FIRST in agent.brief
    assert reviewer.constraints and "sixty seconds" in reviewer.constraints[0]
    assert THIRD in reviewer.constraints[-1]


def _a_runner(tmp_path, repo, *, card, agent, reviewer):
    from beeverforge.adapters.sandbox import WorktreeSandbox
    from beeverforge.observability import NullEventSink
    from beeverforge.orchestrator import JobRunner
    from tests.a_product_with_its_context import Forge, Tracker

    return JobRunner(tracker=Tracker(card), forge=Forge(), agent=agent,
                     sandbox=WorktreeSandbox(root=tmp_path / "wt"),
                     manifest=Manifest(validate={"test": "true"}), repo_path=repo,
                     reviewer=reviewer, events=NullEventSink(),
                     project=a_project(tmp_path, docs_repo="acme/shop-context"))


@pytest.fixture
def opened(git_bed, context, tmp_path, monkeypatch):
    """A card whose run opened its pull request — what a repair pass and a standalone review pass
    start from, each on a FRESH runner, as the worker runs them."""
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    card = _card()
    first = _a_runner(tmp_path, repo, card=card, agent=_Reads(), reviewer=_Reviewer())
    assert first.run("#41").state is JobState.PR_OPEN
    return repo, card


def test_a_repair_pass_is_briefed_and_re_reviewed_with_the_records_it_was_lent(opened,
                                                                               tmp_path):
    """A REPAIR IS A BUILDER'S PASS TOO: it is lent the product's documents, and was handed none
    of its design records — `run()` alone read them. Its brief and the review of what it changed
    carry them, read from where they live."""
    repo, card = opened
    agent, reviewer = _Reads(), _Reviewer()
    runner = _a_runner(tmp_path, repo, card=card, agent=agent, reviewer=reviewer)

    result = runner.repair_ci("#41", "CI failed: test_history broke", pr_url="https://forge/pr/1")

    assert result.state is JobState.PR_OPEN, result.note
    assert RECORDS_CITED_HEADING in agent.repair_brief and "sixty seconds" in agent.repair_brief
    assert RECORDS_NAMED_HEADING in agent.repair_brief and FIRST in agent.repair_brief
    assert reviewer.constraints and "sixty seconds" in reviewer.constraints[0], reviewer.constraints
    assert THIRD in reviewer.constraints[-1]


def test_a_standalone_review_pass_is_handed_the_records_where_they_live(opened, tmp_path):
    """A REVIEW READ AGAIN ON DEMAND was handed the code repository's records only — the product
    was never lent to it. It reads them where they live, as the run's review did."""
    repo, card = opened
    reviewer = _Reviewer()
    runner = _a_runner(tmp_path, repo, card=card, agent=_Reads(), reviewer=reviewer)

    result = runner.review_pr("#41", pr_url="https://forge/pr/1")

    assert result.review is not None, result.note
    assert reviewer.constraints and "sixty seconds" in reviewer.constraints[0], reviewer.constraints
    assert THIRD in reviewer.constraints[-1]


def test_a_pass_never_hands_on_the_records_another_card_was_lent(opened, tmp_path, monkeypatch):
    """ONE RUNNER, TWO CARDS: the records are read for the card the pass is about, or none — never
    the ones a previous pass of this runner was lent."""
    from beeverforge.runtime import product_material as pm

    repo, card = opened
    reviewer = _Reviewer()
    runner = _a_runner(tmp_path, repo, card=card, agent=_Reads(), reviewer=reviewer)
    runner._lent_records = "the records another card was lent"
    monkeypatch.setattr(pm, "lend", lambda project, ticket, **_k: None)

    runner.review_pr("#41", pr_url="https://forge/pr/1")

    assert getattr(runner, "_lent_records", None) is None


def test_records_in_the_context_are_records_to_the_conformance_report(tmp_path):
    from beeverforge.policy.conformance import check

    def warned(manifest) -> bool:
        return any("no docs.constraints" in i.message for i in check(manifest, tmp_path).issues)

    assert warned(Manifest(validate={"test": "true"}))
    assert not warned(Manifest(validate={"test": "true"}, docs={"records": "context"}))


# ── 8. an unreadable context repository is never "no records folder" ─────────────────────────

def test_a_card_asking_for_a_record_of_an_unreadable_context_cannot_be_decided():
    """UNREADABLE IS NOT NONE: with the context repository unread, "where does the product keep its
    records" has no answer, and a card that asks for a design record cannot be decided as code."""
    from beeverforge.product import delivery

    asks = _card("Write a design record for the price cache.")
    with pytest.raises(delivery.Undecided) as said:
        delivery.delivery_of(asks, context=True, records_dir="",
                             unread="`acme/shop-context` could not be cloned")
    assert "`acme/shop-context` could not be cloned" in str(said.value)
    plain = _card("Show the price history.")
    assert delivery.delivery_of(plain, context=True, records_dir="",
                                unread="`acme/shop-context` could not be cloned").kind == "code"
    assert delivery.delivery_of(asks, context=True, records_dir="").kind == "code", \
        "a context repository read and keeping no records is still code"


class _MustNotRun(_Reads):
    def __init__(self) -> None:
        super().__init__()
        self.ran = False

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.ran = True
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


def test_a_run_whose_context_cannot_be_read_holds_a_card_that_asks_for_a_record(
        git_bed, context, tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(tmp_path / "gone.git"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _MustNotRun()
    runner = _a_runner(tmp_path, repo, card=_card("Write a design record for the price cache."),
                       agent=agent, reviewer=_Reviewer())

    result = runner.run("#41")

    assert result.state is JobState.ON_HOLD, result.note
    assert "what this card delivers cannot be decided" in (result.note or ""), result.note
    assert "could not be read" in (result.note or "") and not agent.ran


def test_a_run_whose_context_cannot_be_read_still_builds_a_card_that_asks_for_none(
        git_bed, context, tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(tmp_path / "gone.git"))
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _MustNotRun()
    runner = _a_runner(tmp_path, repo, card=_card(), agent=agent, reviewer=_Reviewer())

    result = runner.run("#41")

    assert result.state is JobState.PR_OPEN and agent.ran, result.note
