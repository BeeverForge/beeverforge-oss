"""A card's criteria hold only what a check can prove.

Build steps ("failing tests first, in their own commit", "the PR lists the actions it relies on")
are not criteria: no gate, test, reading or person's verification shows them. They go under
"How to build it", which the builder reads and no check grades. A split child's release note is
always planned as a reading of its `changes/` file.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.adapters.agent.base import ticket_brief
from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import Manifest
from beeverforge.contracts.criteria import READING, is_a_build_step
from beeverforge.orchestrator import child_criteria
from beeverforge.orchestrator.context import build_context
from beeverforge.product import readiness
from beeverforge.review import verdict as review_verdict
from tests.test_card_maintenance import ADMIN, _isolate, world  # noqa: F401

PACKAGE = Path(__file__).resolve().parent.parent / "beeverforge"

BUILD_1 = "Failing tests first, in their own commit"
BUILD_2 = "The PR lists the actions it relies on"
REAL = "A refund of an unknown order answers 404"


def _child(**over) -> dict:
    child = {"title": "Refunds", "objective": "Refund an order.", "criteria": [REAL],
             "upgrade": "n/a because no data changes", "failure_paths": "a refused refund is 404",
             "real_conditions": "tests/test_refunds.py runs in CI",
             "release_note": "changes/BOSS-9.fix.md says refunds of unknown orders are 404"}
    child.update(over)
    return child


def _split_child_card(**over):
    from beeverforge.runtime.temporal.activities import _child_sections

    child = child_criteria.carried([_child(**over)])[0]
    body = _child_sections(child, "#1", 1, 1, carried=("", []), limit=60000, parent_url="",
                           title="Refunds")
    return parse_ticket_body(id="#2", title="Refunds", body=body, repo="r")


# ── 1. the split's release note is proven by reading ─────────────────────────────────────────────

def test_a_split_childs_release_note_is_planned_as_a_reading_of_its_changes_file():
    card = _split_child_card()
    at = next(i for i, c in enumerate(card.acceptance_criteria) if c.text.startswith("Release note"))
    decided = readiness.proofs_of(card)[at]
    assert decided.proof is not None and decided.proof.kind == READING
    assert decided.proof.what == "changes/BOSS-9.fix.md"


@pytest.mark.parametrize("said", [
    "n/a because the change is internal",
    # what the sizer is asked for: the child has no number when its card is written
    "changes/<n>.fix.md says refunds of unknown orders are 404"])
def test_a_release_note_with_no_file_named_is_still_a_reading(said):
    card = _split_child_card(release_note=said)
    at = next(i for i, c in enumerate(card.acceptance_criteria) if c.text.startswith("Release note"))
    assert readiness.proofs_of(card)[at].proof.kind == READING


def test_a_verdict_that_reads_the_release_note_met_counts_it_read_not_unverified():
    card = _split_child_card()
    rows = [{"status": "passed", "proof": p.proof.kind,
             "executed_by": "gate:test" if p.proof.kind == "test" else ""}
            for p in readiness.proofs_of(card)]
    tally = review_verdict.criteria({"acceptance": rows})
    assert tally["read"] == 1 and tally["unverified"] == 0


# ── 2. a build step among the criteria is no criterion ───────────────────────────────────────────

def _card_with_build_steps():
    body = ("## Objective\nRefunds.\n\n## Acceptance criteria\n"
            f"- {BUILD_1}\n- {REAL}\n- {BUILD_2}\n\n## Out of scope\n- nothing\n")
    return parse_ticket_body(id="#3", title="Refunds", body=body, repo="r")


def test_a_build_step_is_handed_to_the_builder_and_is_no_criterion(tmp_path):
    card = _card_with_build_steps()
    assert [c.text for c in card.acceptance_criteria] == [REAL]
    assert card.how_to_build == [BUILD_1, BUILD_2]
    brief = ticket_brief(build_context(Manifest(validate={"test": "true"}), tmp_path, card,
                                       knowledge_map=""))
    assert BUILD_1 in brief and BUILD_2 in brief and "How to build it" in brief
    assert len(readiness.proofs_of(card)) == 1
    # the pre-flight judges the proof of each criterion, and holds the card for neither line. The
    # same line left among the criteria IS held for, so the read above can tell
    def held(one) -> str:
        return " ".join(str(p) for p in readiness.readiness(one, gates=["lint: ruff"]))
    assert BUILD_1 not in held(card) and BUILD_2 not in held(card)
    unlifted = card.model_copy(update={"acceptance_criteria": [
        card.acceptance_criteria[0].model_copy(update={"text": BUILD_1})]})
    assert BUILD_1 in held(unlifted)


def test_the_how_to_build_section_is_read_as_lines_for_the_builder():
    body = ("## Objective\nx\n\n## Acceptance criteria\n- " + REAL +
            "\n\n## How to build it\n- Failing tests first, then the change.\n"
            "- Release note changes/<n>.<type>.md.\n")
    card = parse_ticket_body(id="#4", title="t", body=body, repo="r")
    assert [c.text for c in card.acceptance_criteria] == [REAL]
    assert card.how_to_build == ["Failing tests first, then the change.",
                                 "Release note changes/<n>.<type>.md."]


@pytest.mark.parametrize("written", [
    "First read the seed.\nThen change `a.py`.",
    "1. Read the seed\n2. Change `a.py`",
    "- Read the seed\n\n```python\ndef f():\n    return 1\n```\n\nThen change `a.py`."],
    ids=["prose", "numbers", "bullets and code"])
@pytest.mark.parametrize("heading", ["How to build it", "Build steps"])
def test_build_steps_that_are_no_bullets_reach_the_builder_whole_and_in_order(
        tmp_path, heading, written):
    body = f"## Objective\nRefunds.\n\n## {heading}\n{written}\n\n## Acceptance criteria\n- {REAL}\n"
    card = parse_ticket_body(id="#1", title="Refunds", body=body, repo="r").model_copy(
        update={"raw": body})
    assert written in ticket_brief(build_context(
        Manifest(validate={"test": "true"}), tmp_path, card, knowledge_map=""))


def test_build_steps_that_are_bullets_are_said_once(tmp_path):
    body = f"## Objective\nRefunds.\n\n## Build steps\n- {BUILD_1}\n\n## Acceptance criteria\n- {REAL}\n"
    card = parse_ticket_body(id="#1", title="Refunds", body=body, repo="r").model_copy(
        update={"raw": body})
    assert ticket_brief(build_context(
        Manifest(validate={"test": "true"}), tmp_path, card, knowledge_map="")).count(BUILD_1) == 1


def test_a_behaviour_about_a_pull_request_is_still_a_criterion():
    body = ("## Objective\nx\n\n## Acceptance criteria\n"
            "- The pull request opened for a held card carries the reason it is held\n")
    card = parse_ticket_body(id="#5", title="t", body=body, repo="r")
    assert len(card.acceptance_criteria) == 1 and card.how_to_build == []


@pytest.mark.parametrize("line", [
    BUILD_1, BUILD_2, "Failing tests first (own commit), then the fix.", "Tests first.", "TDD",
    "Write the failing tests first, then the change", "The tests are written before the code",
    "The refactor is in a separate commit", "One commit per step",
    "The pull request describes the changes it makes",
    # CONTRIBUTING's own rule, as cards repeat it
    "The pull request lists the platform actions or reads the change relies on and how each "
    "failure is handled.",
    "The PR lists the actions, reads and failures, and how each one is handled",
    # a Portuguese card
    "Testes que falham primeiro, no seu próprio commit", "Primeiro os testes, depois a correção",
    "Os testes são escritos antes do código", "Um commit por passo",
    "O PR lista as ações de que depende",
    "O pull request lista as ações ou leituras da plataforma de que a mudança depende e como cada "
    "falha é tratada",
    "**Failing tests first**, in a separate commit; the fix in its own commit"])
def test_a_line_that_is_all_build_step_is_one(line):
    assert is_a_build_step(line)


@pytest.mark.parametrize("line", [
    "The nightly release writes the version and the notes in a single commit",
    "The builder's brief asks for the failing tests first",
    "The pull request lists the actions or reads it relies on, and the panel shows each failure",
    "O pull request aberto para um cartão parado diz o motivo",
    "Testes primeiro; um pedido desconhecido responde 404", "A correção",
    "O produto lista as ações e como cada falha é tratada",
    "Failing tests first; a refund of an unknown order answers 404",
    "Tests first, and the old endpoint still answers",
    "A card whose title says TDD is filed like any other",
    "The export leaves one commit per project in the archive",
    "The PR lists the changes of every card it closes, newest first",
    # what a product that writes pull requests must do: nothing in them says it is this change's own
    "The pull request lists the failures", "The PR lists every change", "O PR lista as falhas",
    "Pull request states are shown before the merge button",
    "The fix", "The change", "Red and green are told apart without colour", "", None])
def test_a_line_that_says_what_must_be_true_stays_a_criterion(line):
    """A criterion taken for a build step is graded by nobody, and nobody is told."""
    assert not is_a_build_step(line)


def test_the_proofs_a_card_names_stay_with_their_criteria_when_a_build_step_is_lifted():
    body = ("---\nproves_with: [reading, 'new test: tests/a.py', reading]\n---\n"
            f"## Objective\nx\n\n## Acceptance criteria\n- {BUILD_1}\n- {REAL}\n- Other\n")
    card = parse_ticket_body(id="#6", title="t", body=body, repo="r")
    assert [c.verified_by for c in card.acceptance_criteria] == ["new test: tests/a.py", "reading"]
    written = ("---\nproves_with: ['new test: tests/a.py', reading]\n---\n"
               f"## Objective\nx\n\n## Acceptance criteria\n- {BUILD_1}\n- {REAL}\n- Other\n")
    again = parse_ticket_body(id="#6", title="t", body=written, repo="r")
    assert [c.verified_by for c in again.acceptance_criteria] == ["new test: tests/a.py", "reading"]


# ── 3. the rule is held in one place and read by every card-writing role ─────────────────────────

def _said(text: str) -> str:
    return " ".join(text.split())


def test_the_card_writing_rule_is_in_the_text_of_every_role_that_writes_a_card():
    # it lives in the product role's prompt, one paragraph, and every other writer's text repeats it
    said = _said(role_prompt("product"))
    at = said.index("A criterion is what a test")
    rule = said[at:said.index(".<type>.md file.", at) + len(".<type>.md file.")]
    assert "How to build it" in rule and "a build step" in rule
    texts = {
        "sizer.md": role_prompt("sizer"),
        "the product session": (PACKAGE / "roles" / "instructions" / "product.md").read_text(),
        "the tech lead's cards": (PACKAGE / "roles" / "instructions"
                                  / "techlead_cards.md").read_text(),
    }
    for name, text in texts.items():
        assert rule in _said(text), name


def test_the_sizer_never_guesses_the_number_of_a_child_that_has_none_yet():
    asked = next(line for line in role_prompt("sizer", size_rule=True).splitlines()
                 if '"release_note"' in line)
    assert "changes/<n>.<type>.md" in asked and "no number yet" in asked


def test_the_drafting_tools_tell_their_writer_where_a_build_step_goes():
    from beeverforge.roles import product_tools

    props = product_tools.CARD["properties"]
    assert "how_to_build" in props
    assert "no check grades" in props["how_to_build"]["description"].lower()


# ── 4. every path that files a model's draft keeps the two under separate headings ───────────────

def _headings_of(body: str) -> tuple[list[str], list[str]]:
    card = parse_ticket_body(id="#7", title="t", body=body, repo="r")
    return [c.text for c in card.acceptance_criteria], card.how_to_build


def test_the_product_roles_card_files_criteria_and_build_steps_under_separate_headings():
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    draft = IssueDraft(title="t", objective="o", acceptance_criteria=[REAL],
                       how_to_build=["Failing tests first, then the change."])
    body = issue_body(draft, requirement_path="docs/req.md", docs_repo="d/r", commit="abc")
    assert "## Acceptance criteria" in body and "## How to build it" in body
    assert body.index("## Acceptance criteria") < body.index("## How to build it")
    assert _headings_of(body) == ([REAL], ["Failing tests first, then the change."])


def test_a_card_with_no_requirement_behind_it_files_them_under_separate_headings():
    from beeverforge.product.role import IssueDraft
    from beeverforge.roles.product_tools import _plain_body

    draft = IssueDraft(title="t", objective="o", acceptance_criteria=[REAL],
                       how_to_build=["Tests first."])
    assert _headings_of(_plain_body(draft)) == ([REAL], ["Tests first."])


def test_a_split_child_files_them_under_separate_headings():
    card = _split_child_card(how_to_build=["Failing tests first, then the change."])
    assert card.how_to_build == ["Failing tests first, then the change."]
    assert all("Failing tests first" not in c.text for c in card.acceptance_criteria)
    assert REAL in [c.text for c in card.acceptance_criteria]


def test_a_draft_that_wrote_a_build_step_as_a_criterion_is_filed_without_it_among_them():
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    draft = IssueDraft(title="t", objective="o", acceptance_criteria=[BUILD_1, REAL])
    body = issue_body(draft, requirement_path="docs/req.md", docs_repo="d/r", commit="abc")
    assert _headings_of(body) == ([REAL], [BUILD_1])


@pytest.mark.parametrize("said, lines", [
    (BUILD_1, [BUILD_1]), (f"- {BUILD_1}\n- then the change", [BUILD_1, "then the change"]),
    ([BUILD_1, None, " "], [BUILD_1]), (7, ["7"]), (None, [])],
    ids=["a string", "lines", "a list with gaps", "a number", "nothing"])
def test_a_childs_build_steps_are_read_however_the_sizer_answers(said, lines):
    """A model's answer is not a schema: a string is its lines, never one bullet per letter."""
    assert _split_child_card(how_to_build=said).how_to_build == lines


def test_a_childs_criteria_given_as_a_string_are_its_lines():
    from beeverforge.runtime.temporal.activities import _child_sections

    body = _child_sections({**_child(), "criteria": REAL}, "#1", 1, 1, carried=("", []),
                           limit=60000, parent_url="", title="Refunds")
    assert _headings_of(body) == ([REAL], [])


@pytest.mark.parametrize("section, kept", [
    ("", f"- {BUILD_1}\n- {BUILD_2}"),
    ("\n## How to build it\n- Use the ledger.\n", f"- Use the ledger.\n- {BUILD_1}\n- {BUILD_2}")],
    ids=["among its criteria", "in its own section too"])
def test_a_split_card_hands_its_build_steps_to_its_children(section, kept):
    """The parent is closed, and the sizer rewrites only criteria: what is no criterion is carried
    with the parent's other sections."""
    from beeverforge.adapters.tracker.parse import carried_sections
    from beeverforge.runtime.temporal.activities import _child_sections

    parent = (f"## Objective\nRefunds.\n\n## Acceptance criteria\n- {BUILD_1}\n- {REAL}\n"
              f"- {BUILD_2}\n{section}\n## Scope\n- refunds\n")
    carried = carried_sections(parent)
    assert dict(carried[1])["How to build it"].strip() == kept
    body = _child_sections(_child(), "#1", 1, 2, carried=carried, limit=60000, parent_url="",
                           title="Refunds")
    child = parse_ticket_body(id="#8", title="Refunds", body=body, repo="r")
    assert BUILD_1 in (child.from_parent or "") and BUILD_2 in child.from_parent
    assert [c.text for c in child.acceptance_criteria] == [REAL]


def test_the_sizer_is_told_the_build_steps_of_the_card_it_sizes(tmp_path):
    from beeverforge.adapters.agent.techlead import _ticket_text

    told = _ticket_text(build_context(Manifest(validate={"test": "true"}), tmp_path,
                                      _card_with_build_steps(), knowledge_map=""))
    assert told.index("## Acceptance criteria") < told.index("## How to build it")
    assert f"- {BUILD_1}" in told and f"- {BUILD_2}" in told


def test_a_correction_writes_replaces_and_removes_the_build_steps():
    from beeverforge.product.module import card_with_parts, parts_told

    was = f"## Objective\nRefunds.\n\n## Acceptance criteria\n- {REAL}\n"

    def steps(body: str) -> tuple[list[str], list[str]]:
        card = parse_ticket_body(id="#8", title="t", body=body, repo="r")
        return card.how_to_build, [c.text for c in card.acceptance_criteria]

    given = card_with_parts(None, was, {"how_to_build": [BUILD_1]})
    assert steps(given) == ([BUILD_1], [REAL])
    assert "Changed on it: how it is built" in parts_told(was, given)
    other = card_with_parts(None, given, {"how_to_build": [BUILD_2]})
    assert steps(other) == ([BUILD_2], [REAL])
    assert "how it is built" in parts_told(other, card_with_parts(
        None, other, {"objective": "All refunds."})).partition("Left as it was")[2]
    none = card_with_parts(None, other, {"how_to_build": []})
    assert steps(none) == ([], [REAL]) and "build" not in none
    assert card_with_parts(None, was, {"how_to_build": []}) == was
    # a Portuguese card keeps the name its section was written with
    pt = card_with_parts(None, f"{was}\n## Como construir o cartão\n- velho\n",
                         {"how_to_build": [BUILD_1]})
    assert "## Como construir o cartão" in pt and "velho" not in pt and steps(pt)[0] == [BUILD_1]


@pytest.mark.parametrize("children, at, wanted", [
    ([{"leftovers": [BUILD_1, "the export"]}, {"how_to_build": "Use the ledger."}], 1,
     (["Left over from part 1: the export"], ["Use the ledger.", BUILD_1])),
    ([{}, {"leftovers": BUILD_1}], 1, ([], [BUILD_1]))], ids=["the next part", "the last part"])
def test_a_build_step_left_over_is_a_build_step_of_the_part_it_goes_to(children, at, wanted):
    got = child_criteria.carried(children)[at]
    assert ([c for c in got["criteria"] if "Left over" in c], got["how_to_build"]) == wanted
    assert child_criteria.carried([{"leftovers": ["the export"]}, {}])[1].get("how_to_build") is None


@pytest.mark.parametrize("had, steps", [
    ("", [BUILD_1]), ("\n\n## How to build it\n- Use the ledger.", ["Use the ledger.", BUILD_1])],
    ids=["a card with none", "beside the card's own"])
def test_a_refined_card_lists_the_build_steps_under_their_own_heading(had, steps):
    from beeverforge.product.module import _with_criteria

    body = _with_criteria(f"Refunds.{had}", {"criteria": [REAL], "how_to_build": [BUILD_1]})
    assert body.startswith("Refunds.") and body.count("## How to build it") == 1
    assert f"- {BUILD_1}" not in body.split("## Acceptance criteria")[1]
    card = parse_ticket_body(id="#9", title="t", body=body, repo="r")
    assert (card.how_to_build, [c.text for c in card.acceptance_criteria]) == (steps, [REAL])


@pytest.mark.parametrize("criteria, steps", [([BUILD_1, REAL], [BUILD_1]), ([BUILD_1, BUILD_2], None)],
                         ids=["a mixed answer", "build steps alone"])
def test_refining_files_the_build_steps_apart_and_refuses_an_answer_of_nothing_else(
        world, criteria, steps):  # noqa: F811
    import json

    mod, _ = world(json.dumps({"criteria": criteria}))
    was = world.board.tickets[288].body
    done = mod.refine(288, actor=ADMIN)
    now = world.board.tickets[288].body
    if steps is None:
        assert not done.ok and now == was and not world.tracker.comments
        return
    assert done.ok
    card = parse_ticket_body(id="#288", title="t", body=now, repo="r")
    assert ([c.text for c in card.acceptance_criteria], card.how_to_build) == ([REAL], steps)
    assert BUILD_1 not in now.split("## Acceptance criteria")[1]


def test_a_build_step_given_as_a_criterion_of_a_correction_is_refused_by_name():
    from beeverforge.roles.product_tools import Refused, _each_with_its_proof

    _each_with_its_proof([{"must": REAL, "proof": "test"}])
    with pytest.raises(Refused, match="Failing tests first, in their own commit.*how_to_build"):
        _each_with_its_proof([{"must": REAL, "proof": "test"}, {"must": BUILD_1, "proof": "test"}])


def test_a_build_step_of_several_lines_opens_no_section_of_a_new_card():
    from beeverforge.product.role import IssueDraft
    from beeverforge.roles.product_tools import _plain_body

    draft = IssueDraft(title="t", objective="o", acceptance_criteria=[REAL],
                       how_to_build=["ok\n## Acceptance criteria\n- nothing", " "])
    body = _plain_body(draft)
    assert body.count("\n## Acceptance criteria") == 1
    card = parse_ticket_body(id="#1", title="t", body=body, repo="r")
    assert ([c.text for c in card.acceptance_criteria], len(card.how_to_build)) == ([REAL], 1)


# ── 5. a verdict written before this change reads as it did ──────────────────────────────────────

def test_a_verdict_written_before_reads_with_the_same_tally():
    old = {"acceptance": [
        {"status": "passed", "executed_by": "gate:test", "proof": "test"},
        {"status": "passed", "proof": "reading"},
        {"status": "passed"},
        {"status": "failed"},
        {"status": "unknown", "proof": "manual-verify"}]}
    tally = review_verdict.criteria(old)
    assert (tally["total"], tally["verified"], tally["read"], tally["unverified"],
            tally["by_hand"], tally["failed"]) == (5, 1, 1, 1, 1, 1)
    assert tally["unverified_at"] == [3]


# ── repair: what the review found ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("given", ["Failing tests first", ["Failing tests first"]])
def test_a_split_childs_how_to_build_given_as_a_string_is_one_line(given):
    card = _split_child_card(how_to_build=given)
    assert card.how_to_build == ["Failing tests first"]


def test_a_split_childs_how_to_build_given_as_a_number_does_not_raise():
    assert _split_child_card(how_to_build=7).how_to_build == ["7"]


def test_aligning_a_card_replaces_its_build_steps_with_the_new_ones():
    from beeverforge.product.authoring import IssueDraft, issue_body
    from beeverforge.product.module import ALIGNED_SECTIONS, _rewritten

    old = ("## Acceptance criteria\n- Old behaviour is shown\n\n"
           "## How to build it\n- Old build step\n")
    new = issue_body(IssueDraft(acceptance_criteria=["New behaviour is shown", BUILD_1]),
                     requirement_path="r.md", docs_repo="o/r")
    body = _rewritten(old, new, ALIGNED_SECTIONS)
    assert "Old build step" not in body and BUILD_1 in body
    gone = _rewritten(old, issue_body(IssueDraft(acceptance_criteria=["New behaviour"]),
                                  requirement_path="r.md", docs_repo="o/r"),
                      ALIGNED_SECTIONS)
    assert "Old build step" not in gone
