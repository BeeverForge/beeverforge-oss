"""A section heading is never an acceptance criterion: not counted, not listed, not filed.

SEEN IN A REAL CONFIRMATION: the proposal for a requirement said it had 84 criteria when its
document numbered 72, because the document groups its criteria under sub-headings and the
headings were counted with them.

THE RULE, held where a criterion is decided (`contracts.criteria.is_a_heading`) and read by every
place that counts, lists or files criteria: a Markdown heading, a title in bold or italics alone, and
a line that only introduces what follows (ends in a colon) are labels. A document with no headings
reads exactly as it did.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.parse import criteria as card_criteria
from beeverforge.contracts.criteria import is_a_heading, without_headings
from beeverforge.product.authoring import must_be_true
from beeverforge.product.role import IssueDraft, RequirementDraft

HEADINGS = ["### Exports", "## Imports", "**Reports**", "**Reports:**", "*Audit*", "__Audit__",
            "Exports:", "Things that must hold:", "- **Reports**", "- [ ] ### Exports"]
CRITERIA = ["The export lists every invoice", "A closed month cannot be exported again",
            "Each row names its supplier", "The file opens in a spreadsheet",
            "An empty month produces an empty file", "The total matches the ledger",
            "The export is recorded in the history"]


@pytest.mark.parametrize("line", HEADINGS)
def test_a_heading_is_one(line):
    assert is_a_heading(line)


@pytest.mark.parametrize("line", CRITERIA + ["**Every** row is signed", "Rows of `a: b` stay",
                                              "- [ ] The file is *always* complete", ""])
def test_a_criterion_is_not_one(line):
    assert not is_a_heading(line)


def test_a_card_criterion_that_introduces_sub_bullets_is_still_one():
    body = ("## Acceptance criteria\n\n- The list offers these values:\n  - Kind: new\n  - Region: n\n"
            "- **Group**\n- Done\n")
    assert card_criteria(body) == ["The list offers these values:", "Kind: new", "Region: n", "Done"]
    assert not is_a_heading("The list offers these values:", colon=False)


def _grouped(style: str) -> str:
    groups = {"hash": ["### Export", "### Import", "### Audit"],
              "bold": ["**Export**", "**Import**", "**Audit**"],
              "colon": ["Export:", "Import:", "Audit:"]}[style]
    rows = [f"- {c}" for c in CRITERIA]
    # 3 groups over 7 criteria: 3 + 2 + 2
    body = [groups[0], *rows[:3], "", groups[1], *rows[3:5], "", groups[2], *rows[5:]]
    return "\n".join(body)


@pytest.mark.parametrize("style", ["hash", "bold"])
def test_a_requirement_grouped_under_headings_counts_its_criteria_only(style):
    body = "# Exports\n\n## Why\n\nBecause.\n\n## What must be true\n\n" + _grouped(style) + "\n"
    assert must_be_true(body) == CRITERIA


def test_a_bulleted_heading_in_a_requirement_is_not_counted():
    body = "## What must be true\n\n- **Export**\n- a\n- b\n- **Import**\n- c\n"
    assert must_be_true(body) == ["a", "b", "c"]


def test_a_requirement_without_headings_reads_as_before():
    body = "## What must be true\n\n- [ ] a\n- b\n  wrapped\n* c\n"
    assert must_be_true(body) == ["a", "b wrapped", "c"]


@pytest.mark.parametrize("style", ["hash", "bold", "colon"])
def test_the_proposal_counts_the_criteria_the_model_listed_without_its_headings(style):
    listed = ["Export:" if style == "colon" else "**Export**" if style == "bold" else "### Export",
              *CRITERIA[:3], "**Import**", *CRITERIA[3:]]
    draft = RequirementDraft(title="Exports", must_be_true=listed)
    assert draft.must_be_true == CRITERIA
    assert len(draft.must_be_true) == 7


def test_a_draft_with_no_headings_is_unchanged():
    assert RequirementDraft(must_be_true=CRITERIA).must_be_true == CRITERIA


def test_a_card_is_never_filed_with_a_heading_and_keeps_its_proofs_beside_their_criteria():
    draft = IssueDraft(title="t", acceptance_criteria=["### Export", "a", "**Import**", "b"],
                       proves_with=["", "reading", "", "test"],
                       needs=[[], ["code:x.py"], [], ["card:#3"]])
    assert draft.acceptance_criteria == ["a", "b"]
    assert draft.proves_with == ["reading", "test"]
    assert draft.needs == [["code:x.py"], ["card:#3"]]


def test_a_card_body_does_not_check_a_heading_as_a_criterion():
    body = ("# T\n\n## Acceptance criteria\n\n- **Export**\n- a\n- b\n- __Import__:\n- c\n\n"
            "## Out of scope\n\n- nothing\n")
    assert card_criteria(body) == ["a", "b", "c"]


def test_a_card_whose_every_bullet_is_a_criterion_still_counts_them_all():
    body = "## Acceptance criteria\n\n- [ ] a\n- [ ] b\n- [ ] c\n"
    assert card_criteria(body) == ["a", "b", "c"]


def test_without_headings_keeps_order_and_text():
    assert without_headings(["a", "### h", "b", "h:", "c"]) == ["a", "b", "c"]


# ── a label glued to its numbered criteria in ONE item (seen live) ──────────────────────────────
SEVEN = ["The page title names the month", "The page title names the supplier",
         "A contact row shows a phone number", "A contact row shows an e-mail",
         "A contact row without either is flagged", "The totals match the ledger",
         "The file opens without a warning"]
GLUED = [
    "### Headers\n1. " + SEVEN[0] + "\n2) " + SEVEN[1],
    "**Contact rows**\n3. " + SEVEN[2] + "\n4. " + SEVEN[3] + "\n5. " + SEVEN[4],
    "Final checks:\n6. " + SEVEN[5] + "\n7. " + SEVEN[6],
]
PORTUGUESE = [
    "### Cabeçalhos 1. O título indica o mês 2. O título indica o fornecedor",
    "**Linhas de contacto** 3. Mostra o telefone 4. Mostra o e-mail 5. Assinala as incompletas",
    "Verificações finais:\n6. Os totais batem\n7. O ficheiro abre sem aviso",
]


def test_a_label_glued_to_its_numbered_criteria_is_those_criteria():
    assert without_headings(GLUED) == SEVEN


def test_the_same_glued_on_one_line_in_portuguese_gives_seven():
    got = without_headings(PORTUGUESE)
    assert len(got) == 7
    assert got[0] == "O título indica o mês" and got[2] == "Mostra o telefone"
    assert got[6] == "O ficheiro abre sem aviso"


def test_a_requirement_draft_loses_no_criterion_to_a_glued_label():
    draft = RequirementDraft(title="Exports", must_be_true=[*GLUED, "Another", "And one more"])
    assert draft.must_be_true == [*SEVEN, "Another", "And one more"]
    assert len(RequirementDraft(must_be_true=PORTUGUESE).must_be_true) == 7


def test_a_heading_alone_is_still_dropped():
    assert without_headings(["### Exports", "**Reports**", "Audit:", "a"]) == ["a"]
    assert without_headings(["### 1. Intro", "a"]) == ["a"]


@pytest.mark.parametrize("line", ["Rows are stored as key: value pairs", "Rows hold a # sign",
                                  "The export, see section 3. Then it closes",
                                  "Version 2. The file is signed"])
def test_a_criterion_that_merely_contains_a_colon_or_a_number_is_untouched(line):
    assert without_headings([line]) == [line]


def test_a_single_numbered_criterion_without_a_label_is_untouched():
    one = "1. The export lists every invoice 2. and nothing else"
    assert without_headings([one]) == [one]


def test_a_colon_label_stays_a_criterion_where_the_colon_is_not_a_heading():
    glued = "The list offers these values: 1. new 2. old"
    assert without_headings([glued], colon=False) == [glued]
    own_line = "The list offers these values:\n1. new\n2. old"
    assert without_headings([own_line], colon=False) == [own_line]


def test_text_before_a_number_that_is_no_label_is_never_cut():
    one = "Open the page and wait\n1. second then close it\n2. minutes later"
    assert without_headings([one]) == [one]


def test_a_number_inside_a_criterion_that_does_not_count_on_is_not_a_marker():
    glued = "### Checks 1. Open page 7. Then close it 2. The log is empty"
    assert without_headings([glued]) == ["Open page 7. Then close it", "The log is empty"]


def test_a_criterion_that_lists_inline_after_a_colon_is_one_criterion():
    one = "The status list offers these values: 1. open 2. closed"
    assert without_headings([one]) == [one]
    assert without_headings(["Final checks:\n1. The totals match\n2. The file opens"]) == [
        "The totals match", "The file opens"]
