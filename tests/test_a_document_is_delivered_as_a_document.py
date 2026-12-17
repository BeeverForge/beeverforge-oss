"""A document is delivered as a document (builder-has-the-product, rule 2).

WHAT HAPPENED. The builder's role knew only code: its output was "the code change", done with TDD,
"done when every criterion has a passing test". A card whose deliverable is a document in the
repository — an ADR proposal, a rule-to-input mapping, an analysis written under `docs/` — had no
way to be done right: no instruction to write the document, to check each criterion by reading it,
or to write the gaps the card allows as open points. One such card said in its own criteria that
missing evidence must be listed as unavailable and never guessed, and the builder still wrote
nothing.

What is pinned:

  1. the builder's role has a section for a document deliverable — write it where the card says,
     check every criterion by reading, write an allowed gap as an explicit open point (what is
     missing, where it was looked for), never invent, never stop; TDD for code, not prose; the
     gates still run — and "Done when" says how a document is done;
  2. a document card is told apart by its declared deliverable, a prose file under the project's
     documentation folders (the manifest's own included), or an ADR it asks for — and a code card
     that merely cites an ADR is not one;
  3. the brief of a document card points the builder at that section, and the prompt the harness
     is handed carries both the pointer and the section;
  4. a run that writes the document with its open points is a delivery, not "changed nothing".
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.agent.base import DOCUMENT_SECTION, AgentContext, ticket_brief
from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, JobState, Manifest, Ticket
from beeverforge.orchestrator.context import build_context
from beeverforge.product.readiness import docs_folders, document_in_the_repository
from tests import the_git_bed
from tests.a_product_with_its_context import a_card, a_code_repository, a_runner, pushed_paths

git_bed = the_git_bed.git_bed


def _card(title: str, objective: str = "Write it down.", *, deliverable: str | None = None,
          criteria: tuple[str, ...] = ("It is written.",)) -> Ticket:
    return Ticket(id="#7", title=title, objective=objective, repo="acme/shop",
                  deliverable=deliverable,
                  acceptance_criteria=[AcceptanceCriterion(text=c) for c in criteria])


# ── 1. the role ──────────────────────────────────────────────────────────────────────────────────

def _section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}")
    rest = text[start + 3:]
    return rest[:rest.index("\n## ")] if "\n## " in rest else rest


def test_the_builders_role_has_a_section_for_a_document_deliverable():
    role = role_prompt("executor")
    assert f"## {DOCUMENT_SECTION}" in role, "the brief points at a section the role does not have"
    section = " ".join(_section(role, DOCUMENT_SECTION).split())
    for said in ("where the card says", "by reading the document against it", "open point",
                 "where you looked", "Never invent", "never stop for it",
                 "TDD applies to code, not to prose", "gates still run"):
        assert said in section, f"the document section no longer says {said!r}"


def test_done_when_says_how_a_document_is_done():
    done = " ".join(_section(role_prompt("executor"), "Done when").split())
    assert "passing test" in done and "for a document" in done and "read against it" in done


def test_the_role_says_the_output_may_be_a_document():
    head = role_prompt("executor").split("\n## ", 1)[0]
    assert "a document when the card's deliverable is one" in head


# ── 2. what a document card is ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("card,why", [
    (_card("Map the rules", deliverable="document"), "declares its deliverable a document"),
    (_card("Map the rules", "Write the mapping in docs/analysis/rule-inputs.md."),
     "`docs/analysis/rule-inputs.md`"),
    (_card("Analyse the override", criteria=("./docs/override.md lists every case.",)),
     "`docs/override.md`"),
    (_card("ADR proposal: the plan lifecycle"), "architecture decision record"),
    (_card("The plan lifecycle", "Record the decision as an ADR."),
     "architecture decision record"),
])
def test_a_document_card_is_told_apart(card, why):
    assert why in document_in_the_repository(card)


@pytest.mark.parametrize("card", [
    _card("Fix the totals", "The totals add up."),
    _card("Retry the upload as ADR-0012 says", "Uploads retry."),
    _card("Add the endpoint", "Serve the rules.", criteria=("src/rules.py serves them.",)),
])
def test_a_code_card_is_not_one(card):
    assert document_in_the_repository(card) == ""


def test_the_manifests_own_documentation_folders_count():
    manifest = Manifest(validate={"test": "true"},
                        docs={"constraints": "architecture/decisions/*.md",
                              "guidelines": ["handbook/style.md"]})
    folders = docs_folders(manifest)
    assert folders[0] == "docs" and "architecture/decisions" in folders and "handbook" in folders
    card = _card("Decide the cache", "Write architecture/decisions/0042-cache.md.")
    assert "architecture/decisions/0042-cache.md" in document_in_the_repository(card, folders)
    assert document_in_the_repository(card) == "", "only a folder the project declares counts"


# ── 3. the brief, and the prompt the harness is handed ───────────────────────────────────────────

def test_the_brief_of_a_document_card_points_at_the_roles_section(tmp_path):
    card = _card("Map the rules", "Write the mapping in docs/analysis/rule-inputs.md.")
    ctx = build_context(Manifest(validate={"test": "true"}), tmp_path, card)
    assert "docs/analysis/rule-inputs.md" in ctx.document
    brief = ticket_brief(ctx)
    assert "## This card's deliverable is a document" in brief
    assert f"“{DOCUMENT_SECTION}”" in brief and "open point" in brief


def test_the_brief_of_a_code_card_says_nothing_about_documents(tmp_path):
    ctx = build_context(Manifest(validate={"test": "true"}), tmp_path,
                        _card("Fix the totals", "The totals add up."))
    assert ctx.document == "" and "deliverable is a document" not in ticket_brief(ctx)


def test_the_executor_prompt_carries_the_pointer_and_the_section():
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

    card = _card("ADR proposal: the plan lifecycle")
    prompt = ClaudeCodeAdapter()._executor_prompt(
        AgentContext(ticket=card, document=document_in_the_repository(card)))
    assert f"## {DOCUMENT_SECTION}" in prompt
    assert "## This card's deliverable is a document" in prompt


# ── 4. a document with its open points is a delivery ─────────────────────────────────────────────

class _WritesTheDocument:
    """A builder that writes the document the card asks for, with the gap it allows as an open
    point, and changes no code."""

    def __init__(self) -> None:
        self.document = ""

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.document = context.document
        target = workspace.path / "docs" / "analysis" / "rule-inputs.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# Rules and their inputs\n\n| rule | input |\n|---|---|\n| R1 | age |\n\n"
                          "## Open points\n\n- R3: no input is named for it in the decision "
                          "package (looked in documents/decision-package.md, table B8).\n")
        return AgentRunResult(ok=True, summary="wrote docs/analysis/rule-inputs.md; one open "
                                               "point: R3", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True)


def test_a_run_that_writes_the_document_with_open_points_is_a_delivery(git_bed, tmp_path):
    repo = a_code_repository(git_bed, tmp_path / "repo")
    agent = _WritesTheDocument()
    card = a_card(objective="Write the mapping in docs/analysis/rule-inputs.md; a rule with no "
                            "input is an open point.")
    runner = a_runner(repo, card, agent, tmp_path)

    result = runner.run("#21")

    assert "docs/analysis/rule-inputs.md" in agent.document, "the brief did not say what it is"
    assert result.state is JobState.PR_OPEN, result.note
    assert "changed nothing" not in (result.note or "")
    assert pushed_paths(repo, result.branch) == ["docs/analysis/rule-inputs.md"]
