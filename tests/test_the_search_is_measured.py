"""The set of questions that ships with the product's search, and what a run of it says (#1302).

No model: the stand-in below makes the same vector of every text. It is enough to say that the
product's own indexing and search read the whole set; the counts of the real models are CI's
(`scripts/search_measure.py`)."""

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


def _measured(*, source: int, place: int):
    def count(found):
        missed = tuple(f"q{n}" for n in range(28 - found))
        return measure.Count(28, missed, missed)

    return measure.Measured(source=count(source), place=count(place), degraded="",
                            embedder="local:14b5eb39cb4ce566", seconds=2.0)


def test_a_failed_floor_says_which_count_fell_and_the_questions():
    floors = measure.FLOORS["local:14b5eb39cb4ce566"]
    low = floors[measure.AT_THE_PLACE][0] - 1

    failures = _measured(source=28, place=low).failures()

    assert failures[0].startswith(f"at the place: {low} of 28 in the first 3 is under")
    assert "q0, q1" in failures[0] and not any(f.startswith("by source") for f in failures)


def _line(why, measured):
    return doctor._search_measure(
        type("P", (), {"search_measure": staticmethod(lambda: (why, measured))}))


@pytest.mark.parametrize("why", ["turned-off", "not-configured", "add-on"])
def test_the_doctor_does_not_judge_a_deployment_that_searches_without_a_model_of_ours(why):
    assert _line(why, None).ok


def test_the_doctor_fails_a_model_that_is_configured_and_cannot_be_used():
    line = _line("model-unusable", None)

    assert not line.ok and line.remedy


@pytest.mark.parametrize("found, ok", [(28, True), (3, False)])
def test_the_doctor_says_both_counts_against_their_floors(found, ok):
    line = _line("runs", _measured(source=found, place=found))

    assert line.ok is ok
    assert f"{found} of 28 in the first 3" in line.message and "floor" in line.message
    assert "opens at the right section" in line.message or not ok
