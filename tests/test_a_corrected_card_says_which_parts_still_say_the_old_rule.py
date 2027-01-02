# ruff: noqa: F811,F401
"""W1 and W2 of the eighth demanding-person run (35f556a). A queued card had its title, objective
and criteria corrected ("10 people" became 8); the paragraph that tells the builder what exists today kept
"greater than 10", on purpose, and the receipt said only "was corrected". The person was told it was
done. Asked for that paragraph, the correction put the new one in and the old one back after it: the
card told the builder both rules.

Now that paragraph is a part like the others (`context`): replaced when it is given, alone or inside
the new objective, never written twice; and the receipt names the parts that changed and the parts
that were left. Nothing here reads what a person or a role wrote."""
import pytest

from beeverforge.product.module import card_with_parts, parts_told
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    CHANGE,
    OLD,
    body_of,
    existing,
    facts,
)
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (
    ADMIN,
    _run_order,
    _the_start_check_is_ready,
    git_bed,
    session,
    world,
)

HEAD = "### What exists today, and where"
RULE = "`form.py` shows it when the number is greater than 10."
NEW = "`form.py` shows it when the number is greater than 8."
CARD = (f"## Objective\n\nMore than 10 people.\n\n{HEAD}\n\n{RULE}\n\n"
        "## Out of scope\n\n- the import\n")
LEFT = "what the builder is told exists today, and where"


def test_the_paragraph_is_replaced_alone_and_every_other_line_stays():
    assert card_with_parts(None, CARD, {"context": NEW}) == CARD.replace(RULE, NEW)


@pytest.mark.parametrize("parts", [
    {"objective": "More than 8 people.", "context": NEW},
    {"objective": f"More than 8 people.\n\n{HEAD}\n\n{NEW}"},
], ids=["as its own part", "inside the objective"])
def test_the_builder_is_told_one_rule_and_never_both(parts):
    after = card_with_parts(None, CARD, parts)
    assert after == CARD.replace("More than 10 people.", "More than 8 people.").replace(RULE, NEW)


def test_a_card_that_has_the_paragraph_more_than_once_is_left_with_the_new_one_only():
    many = CARD.replace(f"{RULE}\n", f"{NEW}\n\n{HEAD}\n\n{RULE}\n\n{HEAD}\n\n{RULE}\n")
    after = card_with_parts(None, many, {"context": NEW})
    assert after.count(HEAD) == 1 and RULE not in after and after.count(NEW) == 1
    kept = card_with_parts(None, many, {"objective": "More than 8 people."})
    assert kept.count(HEAD) == 1 and RULE in kept and NEW in kept, "nothing found is lost unasked"


def test_a_card_with_no_such_paragraph_gains_it_and_keeps_its_objective():
    after = card_with_parts(None, OLD, {"context": NEW})
    assert f"Show the last 5 titles.\n\n{HEAD}\n\n{NEW}\n" in after
    assert "5 suggestions are shown" in after


def test_what_changed_and_what_was_left_are_read_in_the_two_texts():
    said = parts_told(CARD, card_with_parts(None, CARD, {"objective": "More than 8 people."}),
                      retitled=True)
    changed, left = said.split("Left as it was: ")
    assert "the title, the objective" in changed and LEFT not in changed
    assert LEFT in left and "what is out of scope" in left and "criteria" not in said
    assert LEFT in parts_told(CARD, card_with_parts(None, CARD, {"context": NEW})).split("Left")[0]
    assert parts_told(CARD, CARD) == "already said that: nothing on it changed."


def _corrects(ref, seen, **parts):
    def plan(_turn, call):
        call("look", do="card", number=ref)
        text, refused = call("correct_card", card=ref, **parts)
        assert not refused, text
        seen.append(text)
        return "Done."
    return plan


def _with_the_paragraph(world, monkeypatch):
    monkeypatch.setattr("tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has.OLD",
                        OLD.replace("titles.\n", f"titles.\n\n{HEAD}\n\n{RULE}\n"))
    return existing(world, n=1)[0]


def test_the_receipt_and_the_answer_name_the_paragraph_that_was_left(world, facts, monkeypatch):
    ref, seen = _with_the_paragraph(world, monkeypatch), []
    world.lead.plans.append(_corrects(ref, seen, objective="Show the last 3 titles."))
    _run_order(world, order=CHANGE)
    assert RULE in body_of(world, ref)
    for told in (facts[0], seen[0]):
        assert LEFT in told.split("Left as it was: ")[1].split(". ")[0]
    assert RULE in seen[0], "whoever corrects it reads the card as it now stands"


def test_given_the_paragraph_nothing_on_the_card_says_the_old_rule(world, facts, monkeypatch):
    ref, seen = _with_the_paragraph(world, monkeypatch), []
    world.lead.plans.append(_corrects(ref, seen, objective="Show the last 3 titles.", context=NEW))
    _run_order(world, order=CHANGE)
    body = body_of(world, ref)
    assert NEW in body and RULE not in body and body.count(HEAD) == 1
    assert LEFT in facts[0].split("Changed on it: ")[1].split("Left as it was")[0]


def test_a_correction_that_changes_nothing_is_never_told_as_one(world, facts, monkeypatch):
    ref, seen = _with_the_paragraph(world, monkeypatch), []
    world.lead.plans.append(_corrects(ref, seen, context=RULE))
    _run_order(world, order=CHANGE)
    assert "nothing on it changed" in facts[0] and "was corrected" not in facts[0]


def test_an_order_may_correct_how_a_card_is_built(world, facts, monkeypatch):
    ref, seen = _with_the_paragraph(world, monkeypatch), []
    world.lead.plans.append(_corrects(ref, seen, how_to_build=["Failing tests first"]))
    _run_order(world, order=CHANGE)
    assert "## How to build it\n\n- Failing tests first" in body_of(world, ref)
    assert "how it is built" in facts[0].split("Changed on it: ")[1].split("Left as it was")[0]


@pytest.mark.parametrize("language, said", [("en", "Of what exists today it said before"),
                                            ("pt-BR", "Sobre o que já existe hoje dizia antes")])
def test_the_note_on_the_card_keeps_what_the_paragraph_said(language, said):
    from beeverforge.product.voice import correction_note

    note = correction_note(kind="request", actor=ADMIN, language=language,
                           parts_were={"context": RULE})
    assert said in note and RULE in note


def test_both_roles_may_give_the_paragraph():
    from beeverforge.roles import techlead_tools
    from beeverforge.roles.tools.card import PARTS

    takes = {t.name: t.takes["properties"] for t in (*PARTS, *techlead_tools.TOOLS)}
    assert "context" in takes["change_card"] and "context" in takes["correct_card"]
