"""A criterion is read without its checkbox, once, where the card is parsed — and the writers that
put the checkbox back still give the card back as it was.

THE DEFECT. Every card the platform files writes its criteria as `- [ ] …`, and the ticket parser
kept the box in `AcceptanceCriterion.text`. Each reader that quoted a criterion then quoted its
markup: a person whose breakdown was refused read "its proof: 1 “[ ] c”" (in pt-BR), because
`readiness._proofs_named` quotes the text as it is. Three readers had each learned to take the box
off on their own (the queue's candidates, the rehearsal, the split's comparison) and every other
one had not.

What these tests pin:

- the parser reads a criterion without its box, ticked or not, and a scenario's opening line too;
- a card the platform files reads back the very criteria it was written with;
- the refusal of a criterion that names no proof quotes the criterion, not `[ ] `;
- the writers that write the checkbox back give a card back unchanged when its criteria are
  handed back unchanged — each box as the card wrote it, and no box on a card that had none.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.parse import criteria, parse_ticket_body
from beeverforge.product import readiness
from beeverforge.product.authoring import issue_body
from beeverforge.product.module import _with_the_bar, _with_the_listed_bar
from beeverforge.product.role import IssueDraft

BOXED = """## Objective

Export the monthly report.

## Acceptance criteria

- [ ] The September report downloads as a CSV
- [x] Each entry is one line
- [X] The totals close the file
- Nobody is asked to log in again
- [ ] Scenario: a month with no entries
  Given a month with no entries
  When the report is downloaded
  Then the CSV holds the header alone
"""


def _texts(body: str) -> list[str]:
    return [c.text for c in parse_ticket_body(id="#1", title="t", body=body,
                                              repo="").acceptance_criteria]


def test_a_criterion_is_read_without_its_checkbox_ticked_or_not():
    assert _texts(BOXED) == [
        "The September report downloads as a CSV",
        "Each entry is one line",
        "The totals close the file",
        "Nobody is asked to log in again",
        "Scenario: a month with no entries\nGiven a month with no entries\n"
        "When the report is downloaded\nThen the CSV holds the header alone",
    ]
    assert criteria(BOXED) == _texts(BOXED), "the platform's one reading of a body's criteria"


def test_a_box_with_nothing_after_it_is_left_as_it_was_written():
    """There is no criterion to quote in its place: the gate reads what is there."""
    assert _texts("## Acceptance criteria\n\n- [ ]\n- [ ] a real one\n") == ["[ ]", "a real one"]


def _filed(criteria_: list[str], *, proven: bool = True) -> str:
    draft = IssueDraft(title="Export the report", objective="The monthly report downloads.",
                       acceptance_criteria=criteria_,
                       proves_with=["test"] * len(criteria_) if proven else [], cites=4)
    return issue_body(draft, requirement_path="requirements/0004-report.md", docs_repo="a/docs",
                      docs_url="", commit="")


def _surgered(body: str) -> str:
    """`body` as any section surgery hands a card back (`module._with_section`): byte for byte, its
    own ending included."""
    return body


def test_a_card_the_platform_files_reads_back_the_criteria_it_was_written_with():
    written = ["The September report downloads as a CSV", "Each entry is one line"]

    body = _filed(written)

    assert "- [ ] The September report downloads as a CSV" in body, body
    assert _texts(body) == written


def test_the_refusal_of_a_criterion_that_names_no_proof_quotes_the_criterion_not_its_box():
    body = _filed(["c"], proven=False)
    card = parse_ticket_body(id="#9", title="t", body=body, repo="")
    assert not (card.acceptance_criteria[0].verified_by or "").strip(), body

    [problem] = [p for p in readiness.readiness(card, written=True)
                 if p.kind == readiness.NO_PROOF_NAMED]

    assert problem.refs == ("1 “c”",), problem.refs
    for language in ("en", "pt-BR", "pt-PT"):
        said = readiness.said(problem, language)
        assert "1 “c”" in said and "[ ]" not in said, (language, said)


def test_the_bar_written_back_keeps_each_box_as_the_card_wrote_it():
    """`_with_the_bar` writes a person's criteria over the card's: handed back the criteria the card
    reads, it gives the card back as it was — every box, ticked or not."""
    body = _filed(["first", "second"]).replace("- [ ] second", "- [x] second")
    assert _texts(body) == ["first", "second"]

    after, before = _with_the_bar(body, _texts(body))

    assert before == ["first", "second"]
    assert after == _surgered(body), after


def test_the_bar_written_on_a_card_with_no_boxes_writes_none():
    body = "## Objective\n\nx\n\n## Acceptance criteria\n\n- first\n- second\n"

    after, _ = _with_the_bar(body, ["first", "a new one"])

    assert "- first\n- a new one" in after and "[ ]" not in after, after


def test_a_new_criterion_on_a_card_written_with_boxes_gets_one():
    body = _filed(["first"])

    after, _ = _with_the_bar(body, ["first", "a new one"])

    assert "- [ ] first\n- [ ] a new one" in after, after
    assert _texts(after) == ["first", "a new one"]


def test_a_criterion_handed_back_with_its_box_is_not_boxed_twice():
    """A page drawn before the box left the text hands `[ ] first` back."""
    body = _filed(["first"])

    after, _ = _with_the_bar(body, ["[ ] first"])

    assert after == _surgered(body), after


def test_the_listed_bar_handed_back_the_cards_criteria_gives_the_card_back():
    body = _filed(["first", "second"])

    assert _with_the_listed_bar(body, _texts(body)) == _surgered(body)


# ── saved unchanged, a card is what it was ──────────────────────────────────

CARD = """## Objective

The report downloads.

## Acceptance criteria

- [x] the report downloads as a CSV
      in under two seconds
- [ ] one line for each entry
- and the total, in a line with no box
- [x] Scenario: an empty month
  Given a month with no entry
  When the report is asked for
  Then it downloads with its header alone

## Out of scope

- The yearly report.
"""


def _as_the_page_sends(body: str) -> list[str]:
    """A bar edited in one field, a criterion per line, comes back with a line for each step."""
    return [line for text in _texts(body) for line in text.splitlines()]


@pytest.mark.parametrize("handed", [_texts, _as_the_page_sends], ids=["whole", "a line each"])
@pytest.mark.parametrize("write", [lambda b, c: _with_the_bar(b, c)[0], _with_the_listed_bar],
                         ids=["the bar", "a split's"])
def test_criteria_saved_unchanged_leave_the_card_exactly_as_it_was(write, handed):
    """A tick on a criterion written on two lines was lost, a criterion with no box gained one, and
    each step of a ticked scenario came back as a criterion of its own."""
    assert write(CARD, handed(CARD)) == CARD


@pytest.mark.parametrize("handed", [_texts, _as_the_page_sends], ids=["whole", "a line each"])
@pytest.mark.parametrize("write", [lambda b, c: _with_the_bar(b, c)[0], _with_the_listed_bar],
                         ids=["the bar", "a split's"])
def test_a_criterion_that_stays_keeps_what_the_card_wrote_when_another_changes(write, handed):
    said = [c for c in handed(CARD) if c != "one line for each entry"] + ["a new one"]

    after = write(CARD, said)

    assert after == CARD.replace("- [ ] one line for each entry\n", "").replace(
        "header alone\n", "header alone\n- [ ] a new one\n")
    assert len(_texts(after)) == 4


def test_the_order_handed_back_is_the_order_written():
    body = "## Acceptance criteria\n\n- [x] first\n- [ ] second\n"

    assert _with_the_bar(body, ["second", "first"])[0] == (
        "## Acceptance criteria\n\n- [ ] second\n- [x] first\n")


def test_a_criterion_written_twice_keeps_each_its_own_tick():
    body = "## Acceptance criteria\n\n- [x] same\n- [ ] same\n"

    assert _with_the_bar(body, ["same", "same"])[0] == body
    assert _with_the_bar(body, ["same"])[0] == "## Acceptance criteria\n\n- [x] same\n"


def test_a_new_scenario_is_written_as_one_criterion():
    body = "## Acceptance criteria\n\n- [x] first\n"
    scenario = "Given a month\nWhen it is asked for\nThen it downloads"

    after, _ = _with_the_bar(body, ["first", scenario])

    assert _texts(after) == ["first", scenario], after


def test_the_form_is_handed_each_criterion_with_its_box():
    """THE FORM IS A WRITER: the page writes the fields back and opens as a form only when that is
    the card's whole text. Handed the criteria without their boxes, it never was."""
    from beeverforge.adapters.tracker.parse import form_fields

    body = "## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] one\n- [x] two\n- three\n"

    assert form_fields(body)["criteria"] == ["[ ] one", "[x] two", "three"]
    assert _texts(body) == ["one", "two", "three"]
    assert form_fields(CARD)["criteria"][3].startswith("[x] Scenario: an empty month\nGiven a month")
