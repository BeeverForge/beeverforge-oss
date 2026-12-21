"""What a fixed bound cuts is said to whoever reads the rest (#1298).

`docs/reference/limits.md` listed seven bounds that cut in silence where a pass, a review or a
person acts on what is left: a repair's failures on three harnesses, a long comment as the Tech Lead
reads it, a declared document in a review, the project's size rule, the ninth card a card's text
names, the plan of a card with more than twenty criteria, and a sheet's columns. No bound moved. The
work goes on another way, or the cut is said in what its reader is handed, and each test here reads
exactly that: the prompt, the reply's order, the notes.
"""
from __future__ import annotations

import ast
import io
import logging
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import base
from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.contracts import Manifest, Ticket
from beeverforge.orchestrator import context as documents
from beeverforge.orchestrator import size_rule
from beeverforge.runtime import card_state, ready, rehearsal
from beeverforge.runtime.temporal import activities
from beeverforge.techlead import comments
from beeverforge.util.cut import first_of
from tests import test_a_card_is_rehearsed_before_the_lane as bed
from tests import test_the_reviewer_is_handed_the_projects_guidelines as reviewed
from tests.test_a_question_on_a_card_is_answered_never_carried_out import _Recorded, _reply
from tests.test_agent_harness import _ctx, _FakeSandbox, _ws
from tests.test_office_documents_are_read import S, _read, _zip, xlsx
from tests.the_tree_read_once import parsed

git_bed, world = bed.git_bed, bed.world


def test_a_text_that_fits_is_handed_as_it_is_and_one_that_does_not_gives_both_lengths():
    assert first_of("abcd", 4, "this rule") == "abcd"
    assert first_of("abcde" * 1000, 4, "this rule", "Open it.") == (
        "abcd\n\n[... this rule was cut here: 5,000 characters in total, the first 4 shown. "
        "Open it.]")


# ── what a repair pass must fix ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("harness", ["codex", "kimi", "opencode"])
def test_a_repair_is_handed_the_end_of_what_failed_and_told_of_the_cut(harness):
    failures = ("$ make lint  (exit 1)\nthe first gate broke\n" + "noise\n" * 5000
                + "$ make test  (exit 1)\nthe last gate broke")
    box = _FakeSandbox(run_out="fixed", last_message="fixed")

    HARNESSES[harness]().repair(sandbox=box, workspace=_ws(), context=_ctx(), failure_log=failures)

    handed = "\n".join(box.commands)
    assert "the first gate broke" in handed and "the last gate broke" in handed
    assert f"this was cut here: {len(failures):,} characters in total" in handed


def test_a_long_log_is_cut_around_its_error_lines():
    log = "setup\n" * 4000 + "##[error]Process completed with exit code 2.\n" + "cleanup\n" * 4000
    shown = base.failures_shown(log)
    assert "##[error]Process completed" in shown and "this log was cut here" in shown
    assert len(shown) <= base.FAILURES_MAX_CHARS
    assert base.failures_shown("pytest: 2 failed") == "pytest: 2 failed"


def test_a_long_log_without_error_lines_is_cut_within_the_bound_and_says_so():
    log = "setup\n" * 4000 + "cleanup\n" * 4000
    shown = base.failures_shown(log)
    assert shown.startswith("setup\n") and shown.endswith("cleanup\n")
    assert f"this was cut here: {len(log):,} characters in total" in shown
    assert len(shown) <= base.FAILURES_MAX_CHARS


# ── a person's comment ──────────────────────────────────────────────────────────────────────────

def test_a_comment_longer_than_its_quote_is_said_to_be_cut_and_its_writer_is_told():
    long, short = _Recorded(card_state.NOT_STARTED, held=False), _Recorded(
        card_state.NOT_STARTED, held=False)

    _reply(long, "Why is this here? " + "x" * comments.QUOTED)
    _reply(short, "Why is this here?")

    [prompt] = long.prompts
    quoted, _, orders = prompt.partition("COMMENT>>>")
    assert f"the first {comments.QUOTED:,} shown" in quoted
    assert "only the beginning of the comment" in orders and "Say so in your reply" in orders
    assert "was cut here" not in short.prompts[0] and "only the beginning" not in short.prompts[0]


# ── a declared document, in a review ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("budget", ["160000", "off"])
def test_a_reviewer_is_told_that_a_document_was_cut_and_where_the_rest_is(tmp_path, monkeypatch,
                                                                        budget):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", budget)
    reviewed._write(tmp_path, "docs/long.md", "x" * documents._MAX_DOC_CHARS + "TAIL")
    reviewed._write(tmp_path, "docs/short.md", "a short rule")

    long, short = documents.review_guidelines(
        reviewed._manifest(guidelines=["docs/long.md", "docs/short.md"]), tmp_path)

    assert "this document was cut here: 8,004 characters in total, the first 8,000 shown" in long
    assert "`docs/long.md`, as the base branch has it" in long and "TAIL" not in long
    assert short == "a short rule"


def test_every_caller_of_fit_is_a_review_that_says_the_cut():
    tree = parsed(Path(__file__).resolve().parent.parent / "beeverforge/orchestrator/context.py")
    callers = {
        node.name for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for child in ast.walk(node)
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
        and child.func.id == "_fit"}
    assert callers == {"review_constraints", "review_guidelines"}


# ── the project's size rule ─────────────────────────────────────────────────────────────────────

def test_a_size_rule_cut_for_the_brief_says_so_and_where_the_rest_is(tmp_path):
    (tmp_path / "size.md").write_text("One outcome. " * 400 + "And no migration.")
    manifest = Manifest(validate={"test": "true"}, docs={"size_rule": "size.md"})

    block = size_rule.rule_block(size_rule.read_size_rule(manifest, tmp_path).rule)

    assert "this rule was cut here: 5,217 characters in total, the first 4,000 shown" in block
    assert "The rest binds too: read it in `size.md`" in block


# ── the ninth card a card's text names ──────────────────────────────────────────────────────────

@pytest.mark.the_door
def test_the_ninth_card_a_card_names_is_told_to_the_tech_lead_and_can_hold_it(world, caplog):
    named = [bed._tracker(world).create_ticket(title=f"Rates {n}", body="## Objective\n\nrates\n",
                                               author=bed.ASKER).lstrip("#") for n in range(9)]
    said = "It uses the rates of " + ", ".join(f"#{n}" for n in named) + "."
    ref = bed.queued(world, criteria=(bed.ROUNDING, said))
    last = f"#{named[-1]}"
    world.model.answer = bed.answer(
        bed.step(1),
        waits=[{"card": f"#{n}", "waits": False, "because": said} for n in named[:-1]],
        missing=[{"criterion": 2, "needed": "the last rates", "kind": "dependency", "card": last}])

    with caplog.at_level(logging.WARNING):
        out = bed.door(world, ref)

    [prompt] = world.model.prompts
    _, _, apart = prompt.partition("## Numbers this card names that were not looked up")
    assert f"1 more than are looked up: {last}" in apart
    assert not out.ok, "the card started before the ninth card its text names"
    ticket = bed._tracker(world).get_ticket(ref)
    assert last in ticket.depends_on and ticket.waits_decided.by == "tech-lead"
    assert "BEEVERFORGE_WAITS_NAMED_NOT_LOOKED_UP" in caplog.text


@pytest.mark.the_door
def test_in_shadow_the_ninth_card_a_card_names_is_a_decided_wait_and_holds_it(world, caplog):
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    registry.remove("acme")
    registry.add(world.project.model_copy(update={"door": "shadow"}))
    world.project = registry.get("acme")
    named = [bed._tracker(world).create_ticket(title=f"Rates {n}", body="## Objective\n\nrates\n",
                                               author=bed.ASKER).lstrip("#") for n in range(9)]
    said = "It uses the rates of " + ", ".join(f"#{n}" for n in named) + "."
    ref = bed.queued(world, criteria=(bed.ROUNDING, said))
    last = f"#{named[-1]}"
    world.model.answer = bed.answer(
        bed.step(1),
        waits=[{"card": f"#{n}", "waits": False, "because": said} for n in named[:-1]],
        missing=[{"criterion": 2, "needed": "the last rates", "kind": "dependency", "card": last}])

    with caplog.at_level(logging.WARNING):
        out = bed.door(world, ref)

    [prompt] = world.model.prompts
    _, _, apart = prompt.partition("## Numbers this card names that were not looked up")
    assert f"1 more than are looked up: {last}" in apart
    assert not out.ok and out.kind == "waits", (
        "in shadow the card started before the ninth card its text names")
    ticket = bed._tracker(world).get_ticket(ref)
    assert last in ticket.depends_on and ticket.waits_decided.by == "tech-lead"
    assert "BEEVERFORGE_WAITS_NAMED_NOT_LOOKED_UP" in caplog.text


def test_a_card_that_names_few_is_told_nothing_more():
    assert base.waits_section(["#4"]) == base.waits_section(["#4"], [])
    assert base.waits_section([], []) == []
    assert "that are open" not in "\n".join(base.waits_section([], ["#9"]))


def test_a_card_it_waits_for_already_takes_no_turn_of_the_lookup():
    """Eight declared waits and one new name: the new one is the only question, so it is asked."""
    project = SimpleNamespace(forge=SimpleNamespace(repo="o/app"),
                              tracker=SimpleNamespace(repo="o/app"))
    refs = [f"#{n}" for n in range(1, 10)]
    card = Ticket(id="#134", title="Totals", objective=f"It uses the rates of {', '.join(refs)}.",
                  repo="o/app", depends_on=refs[:8], waits_unread=["the new rates"])

    assert [ref for ref, _ in activities._named_and_undecided(project, card)] == ["#9"]
    assert activities._waits_not_looked_up(project, card) == []


# ── a card with more criteria than a plan has steps ─────────────────────────────────────────────

@pytest.mark.the_door
def test_a_card_of_twenty_two_criteria_is_verified_by_a_plan_of_each(world):
    ref = bed.queued(world, criteria=[f"Total {n} is rounded." for n in range(1, 23)])
    world.model.answer = bed.answer(*(bed.step(n) for n in range(1, 23)))

    out = bed.door(world, ref)

    assert out.ok, out
    assert len(ready.latest(world.project, ref).steps) == 22


def test_a_step_left_out_is_said_to_the_builder_and_a_dump_is_still_bounded():
    entries = [{"criterion": n} for n in (1, 2) for _ in range(15)] + [{"criterion": 900}] * 50

    kept, left_out = rehearsal.steps_kept(entries, criteria=2)

    assert len(kept) == rehearsal.STEPS_MAX and len(left_out) == 60
    [note] = rehearsal.parse({"plan": kept, "missing": rehearsal.said_left_out([2, 2])}).notes
    assert "2 more step(s) were planned than are handed on, for criteria 2" in note.text
    assert rehearsal.said_left_out([]) == []


# ── a sheet's columns ───────────────────────────────────────────────────────────────────────────

def test_a_sheet_wider_than_is_read_says_how_many_columns_were():
    def sheet(*refs):
        cells = "".join(f'<c r="{ref}1"><v>7</v></c>' for ref in refs)
        return _zip({"xl/workbook.xml": _part("xl/workbook.xml"),
                     "xl/_rels/workbook.xml.rels": _part("xl/_rels/workbook.xml.rels"),
                     "xl/worksheets/sheet1.xml": f"<worksheet {S}><sheetData><row r=\"1\">{cells}"
                                                 f"</row></sheetData></worksheet>"})

    wide, narrow = _read("w.xlsx", sheet("A", "BH", "BJ")), _read("n.xlsx", sheet("A", "BH"))

    assert ["only the first 60 of 62 columns were read" in n for n in wide.notes] == [True]
    assert not narrow.notes, "column 60 is read"


def _part(name: str) -> bytes:
    return zipfile.ZipFile(io.BytesIO(xlsx([["1"]]))).read(name)
