"""The Tech Lead's reply on a card never names a column the board does not show.

SEEN ON A LIVE CHECK: asked where a card stood a second after its pull request was merged by hand,
the reply said the card "continues in Needs Tech Intervention" while it was In review. The prompt
had the right column; the model's free words were not checked against the board.

THE RULE, held here: where the card is, and what its record says happened on it (merged, by whom,
delivered), is written under the reply by the platform; a column the reply sets apart in quotation
marks that is not the card's own is said as the card's own; and the prompt keeps the answer to the
card it is on.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.adapters.board import columns
from beeverforge.lifecycle import record, story
from beeverforge.techlead import comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    deployment,
)

WRONG = "O cartão continua em «Needs Tech Intervention»."


def _world(said: str, *, lines=(), prompts=None, column="In review") -> comments.World:
    def reply(prompt, can):
        if prompts is not None:
            prompts.append(prompt)
        return said, ""

    return comments.World(
        state_of=lambda card: SimpleNamespace(kind="ended", column=column),
        lifted=lambda card, pending: False, reply=reply,
        record_lines=lambda card, language: list(lines),
        column_names=columns.column_names)


def _ask(deployment, world, body="Em que ponto está o #7?"):
    pending = comments.Pending(card="7", id="c1", author=ASKER, body=body, at="")
    return comments.reply_to(deployment, world, pending).text


def test_a_column_the_board_does_not_show_is_said_as_the_boards(deployment):
    said = _ask(deployment, _world(WRONG))

    assert "Needs Tech Intervention" not in said
    assert "continua em «In review»" in said


def test_the_boards_column_is_said_under_the_reply_by_the_platform(deployment):
    said = _ask(deployment, _world("Está tudo certo.", column="In review"))

    assert said.endswith("«In review».") and "#7" in said.split("\n\n")[-1]


def test_the_english_line_is_in_english(deployment):
    said = _ask(deployment, _world("It is fine."), body="Where is #7 now?")

    assert "On the board, #7 is in «In review»." in said


def test_the_record_is_said_under_the_reply_with_who_merged(deployment):
    said = _ask(deployment, _world("Foi integrado.", lines=["- Mergeado por um operador."]))

    assert "- Mergeado por um operador." in said  # a line the platform did not write is kept


def test_a_line_the_reply_already_says_is_not_said_twice(deployment):
    said = _ask(deployment, _world("Mergeado por um operador.", lines=["- Mergeado por um operador."]))

    assert said.count("Mergeado por um operador.") == 1


def test_a_column_that_is_the_cards_own_is_left_alone(deployment):
    said = _ask(deployment, _world("Continua em «In review».", column="In review"))

    assert said.count("«In review»") == 2      # its own words and the platform's line


def test_a_column_set_apart_in_straight_quotes_is_corrected_too(deployment):
    said = _ask(deployment, _world('It is in "Done" now.'), body="Where is #7?")

    assert '"Done"' not in said and '"In review"' in said


def test_a_card_with_no_known_column_is_not_given_one(deployment):
    said = _ask(deployment, _world(WRONG, column=""))

    assert "Needs Tech Intervention" in said and "On the board" not in said


def test_the_lines_that_could_not_be_read_do_not_stop_the_reply(deployment):
    def broken(card, language):
        raise RuntimeError("no record")

    world = _world("Está parado.")
    world = comments.World(state_of=world.state_of, lifted=world.lifted, reply=world.reply,
                           record_lines=broken, column_names=columns.column_names)

    assert "Está parado." in _ask(deployment, world)


def test_the_prompt_keeps_the_answer_to_the_card_it_is_on(deployment):
    prompts: list[str] = []
    _ask(deployment, _world("ok", prompts=prompts))

    assert "Answer about #7 alone" in prompts[0]


def test_the_records_merge_names_who_merged_it_when_it_is_recorded():
    row = SimpleNamespace(event="merged", by="the factory", facts={"merged_by": "an operator"})
    plain = SimpleNamespace(event="merged", by="the factory", facts={})
    named = story.key_lines(record.History(rows=(row,)), card="7", language="en")
    unnamed = story.key_lines(record.History(rows=(plain,)), card="7", language="en")

    assert "- Merged by an operator, by hand." in named and "- Merged." in unnamed
    assert "- A mudança foi integrada por an operator, à mão." in story.key_lines(record.History(rows=(row,)), card="7",
                                                    language="pt-BR")
