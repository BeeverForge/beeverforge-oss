# ruff: noqa: F811,F401
"""What is told as corrected on a card is what its builder reads.

WHAT HAPPENED (independent reading of 086667ed6, 2026-12-22). The correction found a section by the
platform's own names and the builder's parser by many more: on a card that says `## Objetivo` or
`## Definition of done` a second section was added below, the receipt said "corrected", and the
builder was given the first, with the old rule. A changed proof was told as "nothing changed". The
paragraph of what exists today was doubled or lost on a card whose lines end another way, or that
holds a code block.

THE RULE. The section the builder reads is the one rewritten, and no other: real cards carry an
`## Acceptance` section of their own beside `## Acceptance criteria`. The receipt is read in the two
texts as the builder reads them."""
import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.product.module import WHAT_EXISTS, card_with_parts, parts_told
from beeverforge.roles.factory_turn import CannotBeAsked
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    CHANGE,
    body_of,
    existing,
    facts,
    notes_on,
)
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (
    _run_order,
    _the_start_check_is_ready,
    git_bed,
    session,
    world,
)

MUST = [{"must": "the last 3 titles are shown", "proof": "test: tests/test_titles.py::test_three"}]
NEW = {"objective": "Show the last 3 titles.", "criteria": MUST, "out_of_scope": ["the search"]}


def _built_from(body: str):
    return parse_ticket_body(id="7", title="Titles", body=body, repo="")


@pytest.mark.parametrize("objective, criteria, scope", [
    ("Objective", "Acceptance criteria", "Out of scope"),
    ("Objetivo", "Critérios de aceitação", "Fora do escopo"),
    ("Goal", "Definition of done", "Non-goals"),
    ("**O que quero:**", "CRITERIOS DE SUCESSO", "Fora de escopo"),
])
def test_the_builder_is_given_what_was_corrected_under_any_name_its_parser_knows(
        objective, criteria, scope):
    card = (f"## {objective}\n\nShow the last 5 titles.\n\n## {criteria}\n\n- [ ] the last 5 titles "
            f"are shown\n\n## {scope}\n\n- the export\n\n## Notes\n\nkept\n\n## Source\n\nx\n")

    after = card_with_parts(None, card, NEW)
    built = _built_from(after)

    assert built.objective == NEW["objective"]
    assert [c.text for c in built.acceptance_criteria] == [MUST[0]["must"]]
    assert built.out_of_scope == NEW["out_of_scope"]
    assert "5 titles" not in after and "the export" not in after, after
    assert after.count("\n## ") + after.startswith("## ") == 5 and "## Notes\n\nkept" in after, after
    told = parts_told(card, after)
    assert all(part in told.split("Left as it was")[0] for part in (
        "the objective", "the criteria", "how each criterion is proven", "what is out of scope"))


def test_a_section_of_another_meaning_is_never_touched():
    """18 open cards of a real product: `## Acceptance criteria`, and an `## Acceptance` after it."""
    theirs = "## Acceptance\n\nAccepted by ana on 2026-12-15.\n"
    card = f"## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] one\n\n{theirs}\n## Source\n\ny\n"

    after = card_with_parts(None, card, NEW)

    assert theirs in after and "- [ ] one" not in after
    assert [c.text for c in _built_from(after).acceptance_criteria] == [MUST[0]["must"]]


@pytest.mark.parametrize("first, second, parts", [
    ("What I want", "Objective", {"context": "shows 3 today"}),
    ("What I want", "Objective", {"objective": "Show the last 3."}),
    ("Objetivo", "Objective", {"objective": "Show the last 3."}),
    ("Objective", "Objective", {"objective": "Show the last 3."}),
    ("Definition of done", "Acceptance criteria", {"criteria": MUST}),
    ("Critérios de aceite", "Acceptance criteria", {"criteria": MUST}),
    ("Non-goals", "Out of scope", {"out_of_scope": ["the search"]})])
def test_a_second_section_of_the_same_meaning_stays_and_is_said(first, second, parts):
    """It is what a person added as often as an older half: taken out, the text was lost, and the
    receipt said the part was left as it was (independent reading of ac095c1e0, N1)."""
    theirs = f"## {second}\n\n- also show the total per team, asked by ana on the card\n"
    card = f"## {first}\n\n- show the last 5\n\n## Notes\n\nn\n\n{theirs}\n## Source\n\ny\n"

    after = card_with_parts(None, card, parts)

    assert theirs in after and after.count("total per team") == 1, after
    said = parts_told(card, after)
    assert f"given it as it is written: `{second}`." in said, said
    again = card_with_parts(None, after, parts)
    assert again == after and f"`{second}`" in parts_told(after, again)


def test_the_section_of_a_classic_card_that_has_an_objective_too_is_said(monkeypatch):
    from beeverforge.product import module

    monkeypatch.setattr(module, "filed_by_the_product_role", lambda _body: "request")
    card = "## O que foi pedido\n\nShow the last 5.\n\n## Objective\n\nShow 5.\n"

    after = card_with_parts(None, card, {"objective": "Show 3."})

    assert "Show the last 5." in after and "Show 3." in after
    assert "as it is written: `O que foi pedido`." in parts_told(card, after)


@pytest.mark.parametrize("ending", ["\r\n", " \n", "\n"], ids=["crlf", "a space", "plain"])
@pytest.mark.parametrize("parts, exists", [
    ({"context": "shows 3 today"}, "shows 3 today"),
    ({"objective": "Show the last 3."}, "shows 5 today")], ids=["given", "kept"])
def test_the_paragraph_is_never_doubled_nor_lost_whatever_ends_its_line(ending, parts, exists):
    card = (f"## Objective\n\nShow the last 5.\n\n{WHAT_EXISTS}\n\nshows 5 today\n\n"
            "## Source\n\ny\n").replace("\n", ending)

    after = card_with_parts(None, card, parts)
    objective = _built_from(after).objective

    assert objective.count(WHAT_EXISTS) == 1 and objective.count("today\n") == 0, objective
    assert objective.rstrip().endswith(exists), objective
    assert ("shows 5 today" in after) is (exists == "shows 5 today"), after


@pytest.mark.parametrize("fence", ["```", "~~~~"])
def test_a_comment_in_a_code_block_does_not_end_the_paragraph(fence):
    old = f"Run it:\n\n{fence}sh\n# five titles\nmake titles N=5\n{fence}\n\nThen look."
    card = f"## Objective\n\nShow.\n\n{WHAT_EXISTS}\n\n{old}\n\n## Source\n\ny\n"
    assert card_with_parts(None, card, {"objective": "Show it."}) == card.replace("Show.", "Show it.")

    after = card_with_parts(None, card, {"context": "Run `make titles N=3`."})

    assert "N=5" not in after and fence not in after and "Then look" not in after, after


@pytest.mark.parametrize("parts, exists", [({"context": "shows 3 today"}, "shows 3 today"),
                                           ({"objective": "Show 3."}, "shows 5 today")])
def test_what_is_no_code_block_hides_nothing_below_it(parts, exists):
    """Three backticks in a sentence (N2 of the same reading)."""
    line = "```make``` builds it. Show 5 titles."
    card = f"## Objective\n\n{line}\n\n{WHAT_EXISTS}\n\nshows 5 today\n\n## Source\n\ny\n"

    after = card_with_parts(None, card, parts)

    assert after.count(WHAT_EXISTS) == 1 and after.count("today\n") == 1 + ("today" in line)
    assert exists in after, after
    changed = parts_told(card, after).partition("Left as it was")[0]
    assert ("the objective" in changed) is ("objective" in parts), changed


@pytest.mark.parametrize("level, refused", [("#", True), ("##", True), ("###", True),
                                            ("####", False)])
def test_a_heading_that_would_end_the_paragraph_is_refused_and_a_smaller_one_is_not(level, refused):
    card = "## Objective\n\nShow.\n"
    given = {"context": f"The API.\n\n{level} In the web\n\nlist"}
    if refused:
        with pytest.raises(ValueError, match="begins another part"):
            card_with_parts(None, card, given)
    else:
        after = card_with_parts(None, card, given)
        assert "list" not in card_with_parts(None, after, {"context": "The API alone."})


FENCED = "`list.tsx` does:\n\n```\nslice(0, 5)\n```"


#: A lone fence above the platform's heading, and one that quotes it: where the objective ends is
#: not known in either (independent readings of 5b8b929ad and 5dd9ded82, R1, S2 and S3).
UNCLEAR = {
    "a block left open": f"```\nnobody closed this\n\n{WHAT_EXISTS}\n\nshows 5",
    "one closed with another fence": f"```sh\nmake\n~~~\n\n{WHAT_EXISTS}\n\nshows 5",
    "a block left open above it": (f"Show 5 titles:\n\n```\nmake all\n\n{WHAT_EXISTS}\n\n{FENCED}"),
    "one left open on each side": (f"Show 5 titles:\n\n```\nmake all\n\n{WHAT_EXISTS}\n\nx\n\n```\nslice"),
    "a block that quotes it": (f"A card has:\n\n```md\n{WHAT_EXISTS}\n<found>\n```\n\nand 5 titles."),
    "a block left open below it": (f"Show 5.\n\n{WHAT_EXISTS}\n\n```sh\n# five\nrun\n```\n\nthen\n\n```\nend")}


@pytest.mark.parametrize("card", UNCLEAR.values(), ids=UNCLEAR)
def test_parts_that_cannot_be_told_apart_are_asked_for_together(card):
    card = f"## Objective\n\n{card}\n\n## Source\n\ny\n"

    for alone in ({"objective": "Show 3."}, {"context": "new"}):
        with pytest.raises(ValueError, match="give `objective` and `context` together"):
            card_with_parts(None, card, alone)
    after = card_with_parts(None, card, {"objective": "Show 3.", "context": "new"})
    assert after == f"## Objective\n\nShow 3.\n\n{WHAT_EXISTS}\n\nnew\n\n## Source\n\ny\n"
    # …and nothing else on it waits for them
    assert "- a list" in card_with_parts(None, card, {"out_of_scope": ["a list"]})


@pytest.mark.parametrize("language, said", [
    ("en", "Given the objective and what exists today together"),
    ("pt-BR", "Com o objetivo e o que existe hoje dados juntos")])
def test_the_persons_door_refuses_it_in_their_language(world, language, said):
    from beeverforge.product.board import forget_board
    from beeverforge.product.module import ProductModule

    ref = existing(world, queued=False, n=1)[0]
    module = ProductModule(world.project.model_copy(update={"language": language}), via="api")
    body = (body_of(world, ref).split("## Source")[0] + "## Source\n\nREQ-0001\n\n## Objective\n\n"
            + UNCLEAR["a block that quotes it"] + "\n")
    module._tracker().update_body(ref, body)
    forget_board()

    done = module.correct_card(ref, actor=CHANGE["by"], parts={"context": "new"})

    assert not done.ok and done.refusal == "not_valid" and said in done.detail, done
    assert body_of(world, ref) == body


@pytest.mark.parametrize("above", ["```\nmake all", "```make``` builds it.\n\n```", "~~~\nx"])
def test_a_heading_after_a_block_nobody_closed_is_refused_in_the_paragraph(above):
    with pytest.raises(ValueError, match="begins another part"):
        card_with_parts(None, "## Objective\n\nx\n", {"context": f"{above}\n\n### In the web"})


def test_a_line_of_code_within_a_sentence_opens_no_block():
    """Taken for a fence, it made a pair with the lone one below, and hid what is between them."""
    said = "```make``` builds it.\n\n### In the web\n\n```\nslice(0, 5)"

    with pytest.raises(ValueError, match="begins another part"):
        card_with_parts(None, "## Objective\n\nx\n", {"context": said})


def test_the_platforms_own_heading_is_refused_even_in_a_block():
    with pytest.raises(ValueError, match="begins another part"):
        card_with_parts(None, "## Objective\n\nx\n",
                        {"context": f"As in:\n\n```\n{WHAT_EXISTS}\n```"})


TWICE = ("## Source\n\nREQ-0001\n\n## Objective\n\nShow titles.\n\n## Critérios de aceite\n\n- [ ] 5 "
         "titles are shown\n\n## Acceptance criteria\n\n- [ ] 7 titles are shown\n")


@pytest.mark.parametrize("language, said", [
    ("en", "The card also speaks of this under “Acceptance criteria”"),
    ("pt-BR", "O cartão também fala disso em “Acceptance criteria”")])
def test_every_door_of_a_correction_says_what_stays_on_the_card(world, language, said):
    """The product role answered "corrected", and its builder was given 3 and 7 (R2)."""
    from beeverforge.product.board import forget_board
    from beeverforge.product.module import ProductModule

    ref = existing(world, queued=False, n=1)[0]
    head = body_of(world, ref).split("## Source")[0]
    project = world.project.model_copy(update={"language": language})
    module = ProductModule(project, via="api")
    module._tracker().update_body(ref, head + TWICE)
    forget_board()

    done = module.correct_card(ref, actor=CHANGE["by"], criteria=["3 titles are shown"])

    assert done.ok and said in done.also and not done.detail, done
    assert said in notes_on(world, ref) and "5 titles" in notes_on(world, ref)
    assert "7 titles" in body_of(world, ref) and "5 titles" not in body_of(world, ref)


ASKED = ("## What was asked\n\nShow 5 titles.\n\n## Objective\n\nShow 3 titles.\n\n"
         "## Acceptance criteria\n\n- [ ] 5 titles are shown\n")


def test_what_was_corrected_is_never_said_to_be_left_alone(world):
    """The request's text was corrected, and "I did not change that part" was said of it, on the
    card for good; the objective, which was left alone, was not named (S1 of 5dd9ded82)."""
    from beeverforge.product import confirm
    from beeverforge.product.board import forget_board
    from beeverforge.product.module import ProductModule

    ref = existing(world, queued=False, n=1)[0]
    module = ProductModule(world.project, via="api")
    module._tracker().update_body(ref, body_of(world, ref).split("## Source")[0] + ASKED)
    forget_board()

    said = str(confirm._confirm_correct(world.project, {"number": ref, "text": "Show 2 titles."},
                                        module=module, user=CHANGE["by"], lang="en"))

    assert "also speaks of this under “Objective”" in said and "What was asked" not in said, said
    assert "previous text is kept" in said, said          # what a residue in `detail` took away
    assert "“Objective”. I did not change" in notes_on(world, ref)
    assert "Show 2 titles." in body_of(world, ref) and "Show 5" not in body_of(world, ref)


@pytest.mark.parametrize("before, after, named", [
    (ASKED, ASKED.replace("Show 3", "Show 2"), []),
    ("**Type:** x\n" + TWICE, "**Type:** x\n" + TWICE.replace("Show titles.", "Show names."), []),
    (TWICE, TWICE.replace("5 titles", "3 titles"), ["Acceptance criteria"]),
    (TWICE, TWICE.replace("7 titles", "3 titles"), ["Critérios de aceite"]),
    (TWICE, TWICE.replace("5 titles", "3 titles").replace("7 titles", "3 titles"), []),
    (TWICE, TWICE, ["Acceptance criteria"])], ids=["a card of nobody's kind", "another part changed", "the first",
                              "the second", "both", "nothing"])
def test_what_stays_is_read_in_the_two_texts(before, after, named):
    from beeverforge.product.module import also_on_it

    assert also_on_it(before, after) == named


def test_the_action_says_what_was_done_and_what_stays():
    from beeverforge.actions.catalog import _write_outcome
    from beeverforge.product.authoring import WriteResult

    stays = "The card also speaks of this under “Objective”."
    assert _write_outcome(WriteResult(ok=True, ref="#1", also=stays), did="corrected #1").message == (
        f"corrected #1 — #1. {stays}")
    assert _write_outcome(WriteResult(ok=True, ref="#1", detail="2 criteria went.", also=stays),
                          did="corrected #1").message == f"2 criteria went. {stays}"


def test_a_door_that_sends_the_card_to_work_leaves_one_bar():
    """`with_the_answer` and the parked card's own door tell nobody what else is on the card."""
    from beeverforge.product.module import _with_the_bar

    after, before = _with_the_bar(TWICE, ["3 titles are shown"], alone=True)

    assert before == ["5 titles are shown"]
    assert "3 titles" in after and "5 titles" not in after and "7 titles" not in after, after
    theirs = TWICE.replace("Critérios de aceite", "Definition of done")
    after, _before = _with_the_bar(theirs, ["3 titles are shown"], alone=True)
    assert [c.text for c in _built_from(after).acceptance_criteria] == ["3 titles are shown"]


def test_a_section_heading_in_a_code_block_is_refused_and_a_comment_is_not():
    """A card's sections are read by the line alone: `## Usage` in a block began another one, and
    the rest of the paragraph stayed on the card after it was replaced (N6)."""
    card = "## Objective\n\nShow.\n"
    with pytest.raises(ValueError, match="in a code block too"):
        card_with_parts(None, card, {"context": "It says:\n\n```md\n## Usage\nrun with 5\n```"})
    given = {"context": "Run:\n\n```sh\n# five\nmake N=5\n```"}
    after = card_with_parts(None, card, given)
    assert card_with_parts(None, after, given) == after
    assert "N=5" not in card_with_parts(None, after, {"context": "Run `make`."})


def test_a_card_with_no_objective_keeps_being_asked_what_its_title_says():
    after = card_with_parts(None, "## Notes\n\nn\n", {"context": NEW["objective"]}, "Show titles")

    assert _built_from(after).objective == f"Show titles\n\n{WHAT_EXISTS}\n\n{NEW['objective']}"
    told = parts_told("## Notes\n\nn\n", after, title="Show titles")
    assert "the objective" not in told.split("Left as it was")[0], told


@pytest.mark.parametrize("heading", ["What was asked", "O que foi pedido"])
def test_a_card_the_classic_pens_wrote_is_corrected_in_its_own_section(heading, monkeypatch):
    from beeverforge.product import module

    monkeypatch.setattr(module, "filed_by_the_product_role", lambda _body: "request")
    card = f"## {heading}\n\nShow the last 5.\n\n## Source\n\ny\n"

    after = card_with_parts(None, card, {"objective": "Show the last 3."})

    assert after == card.replace("last 5", "last 3")
    assert "the objective" in parts_told(card, after)


def test_nothing_out_of_scope_on_a_card_that_says_nothing_of_it_writes_nothing():
    card = "## Objective\n\nShow.\n\n## Source\n\ny\n"
    assert card_with_parts(None, card, {"out_of_scope": []}) == card


def test_a_changed_proof_alone_is_told_as_the_change_it_is():
    was = card_with_parts(None, "## Objective\n\nShow.\n", {"criteria": [
        {"must": MUST[0]["must"], "proof": "test"}]})
    now = card_with_parts(None, was, {"criteria": MUST})

    told = parts_told(was, now)

    assert "how each criterion is proven" in told.split("Left as it was")[0], told
    assert "the criteria" in told.split("Left as it was")[1], told


def _corrects(ref, answers, **parts):
    def plan(_turn, call):
        call("look", do="card", number=ref)
        answers.append(call("correct_card", card=ref, **parts))
        return "Done."
    return plan


def test_a_correction_that_changes_nothing_leaves_no_note_and_one_that_does_leaves_it(world, facts):
    ref, answers = existing(world, n=1)[0], []
    said = "Corrected at the request of ana."
    same = _built_from(body_of(world, ref)).objective
    world.lead.plans.append(_corrects(ref, answers, objective=same))
    _run_order(world, order=CHANGE)
    assert "nothing on it changed" in answers[0][0]
    assert said not in notes_on(world, ref)

    world.lead.plans.append(_corrects(ref, answers, objective="Show the last 3 titles."))
    _run_order(world, order={**CHANGE, "id": "o2"})
    assert notes_on(world, ref).count(said) == 1


def test_the_tech_lead_is_told_why_a_paragraph_cannot_be_written(world, facts):
    ref, answers = existing(world, n=1)[0], []
    before = body_of(world, ref)
    world.lead.plans.append(_corrects(ref, answers, context="The API.\n\n### In the web\n\nlist"))
    with pytest.raises(CannotBeAsked):          # it wrote nothing, and the order says so
        _run_order(world, order=CHANGE)
    assert answers[0][1] and "begins another part of the card" in answers[0][0], answers
    assert body_of(world, ref) == before


def test_every_door_of_a_correction_refuses_that_paragraph_and_changes_nothing(world):
    from beeverforge.product.module import ProductModule

    ref = existing(world, n=1)[0]
    before = body_of(world, ref)
    said = ProductModule(world.project, via="api").correct_card(
        ref, actor=CHANGE["by"], parts={"context": "The API.\n\n## In the web\n\nlist"})
    assert not said.ok and "begins another part of the card" in said.detail, said
    assert body_of(world, ref) == before
