"""A decision a person dictates is in the requirement's register word for word, however long
(#978): the classic turn cut it at 400 characters with nobody told."""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from tests.a_product_session import git_bed, session  # noqa: F401

AGREED = 1


def test_a_decision_of_2400_characters_is_in_the_register_character_for_character(session):
    decision = " ".join(f"Criterion {n} is proven by the test of card {n}, run on its own."
                        for n in range(1, 40))[:2400].rstrip()
    session.wrote(f"record this: {decision}")

    text, refused = session.call(session.desk(turn="m1"), "record_decision",
                                 requirement_number=AGREED, decision=decision)

    corpus = session.desk().module(fresh=True).context(refresh=True).corpus
    assert not refused, text
    assert len(decision) > 2300 and decision in corpus.by_number(AGREED).body
