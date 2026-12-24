# ruff: noqa: F811,F401
"""An admin moves a criterion between the cards of one requirement: the answer to each correction
names the criteria of the requirement no card carries any more, and refuses nothing."""
import pytest

from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    CHANGE,
    body_of,
    existing,
)
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (
    git_bed,
    session,
    world,
)

PROMISE = "the seed holds"      # what the agreed requirement of this world says must be true
OTHER = "the pack is one PDF"
CARD = ("## Source\n\nExecutes **REQ-0001** in `acme/docs`.\n\nNothing in this issue may go beyond that requirement.\n\n## Objective\n\nClose the month.\n\n"
        "## Acceptance criteria\n\n- [ ] a month with no line gives an empty pack\n")


@pytest.mark.parametrize("language, said", [
    ("en", "No card carries these criteria of the requirement any more"),
    ("pt-BR", "Nenhum cartão leva mais estes critérios do requisito")])
def test_a_criterion_taken_from_its_only_card_is_named_and_one_moved_is_not(world, language, said):
    first, second = existing(world, queued=False)
    module = ProductModule(world.project.model_copy(update={"language": language}), via="api")

    for ref in (first, second):     # both execute the requirement
        head = body_of(world, ref).split("## Source")[0]
        module._tracker().update_body(ref, head + CARD)

    def correct(ref, *musts):
        forget_board()
        done = module.correct_card(ref, actor=CHANGE["by"], parts={
            "criteria": [{"must": m, "proof": "test"} for m in musts]})
        assert done.ok, done
        return f"{done.detail} {done.also}"

    assert said not in correct(first, PROMISE, OTHER)
    taken = correct(first, OTHER)
    assert said in taken and PROMISE in taken
    assert PROMISE not in body_of(world, first), "it never refuses"
    assert said not in correct(second, PROMISE)
    # …and once another card carries it, taking it from one of the two loses nothing
    correct(first, PROMISE)
    assert said not in correct(first, OTHER)
