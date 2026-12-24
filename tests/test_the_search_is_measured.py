"""The set of questions that ships with the product's search, and what a run of it says (#1302).

No model: the stand-in below makes the same vector of every text. It is enough to say that the
product's own indexing and search read the whole set; the counts of the real models are CI's
(`python -m beeverforge.product.index.measure`)."""

from __future__ import annotations

import pytest

from beeverforge import doctor
from beeverforge.product.index import measure


class SameVector:
    id = "local:14b5eb39cb4ce566"
    dims = 2

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def test_every_question_names_a_source_the_index_holds_and_opens_where_it_says(tmp_path):
    index = measure.build(tmp_path, embedder=SameVector())
    with index.open() as con:
        held = [(str(row["source"]), str(row["locator"]))
                for row in con.execute("SELECT source, locator FROM items")]
    asked = measure.questions()

    assert 24 <= len(asked) == len({q.id for q in asked})
    for q in asked:
        assert any(source == q.source and (not q.section or locator.startswith(f"§ {q.section}"))
                   for source, locator in held), q.id


def test_a_search_that_did_not_run_by_meaning_fails_by_name():
    measured = measure.measure(None, "the model is gone")

    assert measured.failures() == ["search did NOT run by meaning: the model is gone"]


def test_counts_under_the_floor_fail_and_say_which_questions_were_not_found():
    measured = measure.Measured(
        total=28, top3=10, top8=13, missed3=("a", "b"), missed8=("b",), degraded="",
        embedder="local:14b5eb39cb4ce566", seconds=1.0)

    assert measured.failures() == ["10 of 28 in the first 3 is under the floor of 11 — not found: "
                                   "a, b"]


def _line(why, measured):
    return doctor._search_measure(
        type("P", (), {"search_measure": staticmethod(lambda: (why, measured))}))


@pytest.mark.parametrize("why", ["turned-off", "not-configured", "add-on"])
def test_the_doctor_does_not_judge_a_deployment_that_searches_without_a_model_of_ours(why):
    assert _line(why, None).ok


def test_the_doctor_fails_a_model_that_is_configured_and_cannot_be_used():
    line = _line("model-unusable", None)

    assert not line.ok and line.remedy


@pytest.mark.parametrize("found, ok", [(20, True), (3, False)])
def test_the_doctor_says_the_two_counts_against_their_floors(found, ok):
    line = _line("runs", measure.Measured(
        total=28, top3=found, top8=found, missed3=("a",), missed8=("a",), degraded="",
        embedder="local:14b5eb39cb4ce566", seconds=2.0))

    assert line.ok is ok
    assert f"{found} of 28 in the first 3" in line.message and "floor" in line.message
