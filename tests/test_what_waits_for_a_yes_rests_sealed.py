"""What the role proposes is still the conversation until somebody says yes to it, so it rests
sealed with that conversation's key (ADR-0070)."""

from __future__ import annotations

import json

import pytest

from beeverforge.memory import sealed
from beeverforge.roles import places, waiting
from beeverforge.roles.desk import Shelf
from tests.test_what_a_person_says_rests_sealed import ANA, PHRASE, _on_disk, books  # noqa: F401

WORD = "pumpernickel"
DRAFT = {"title": PHRASE, "why": f"they said {PHRASE}", "must_be_true": [PHRASE]}


def _draft(project) -> str:
    return waiting.put(project, person="ana", conversation=ANA, message="m1", draft=DRAFT,
                       heard={"texts": [[1, PHRASE, False]]})["id"]


def _shelf(project) -> Shelf:
    return Shelf(places.shelf(project), project)


def _proposal(project) -> int:
    return _shelf(project).propose(by="ana", conversation=ANA, turn="m1", **DRAFT, cards=[DRAFT],
                                   decided_by_you=[PHRASE], out_of_scope=[PHRASE],
                                   for_the_tech_lead=PHRASE, replaces=None)


def test_a_draft_that_waits_is_in_no_file_and_is_read_as_proposed(books, tmp_path):  # noqa: F811
    one = _draft(books)

    assert _on_disk(tmp_path, WORD) == []
    waiting.mark_shown(books, "m1")
    assert _on_disk(tmp_path, WORD) == []
    row = waiting.get(books, one)
    assert row["draft"] == DRAFT and row["heard"]["texts"][0][1] == PHRASE and row["shown"]
    assert [r["draft"] for r in waiting.waiting(books, "ana", ANA)] == [DRAFT]
    assert [r["draft"] for r in waiting.others(books, "bruno", "books")] == [DRAFT]
    rows, whole = waiting.of_person(books, "ana")
    assert whole and [r["draft"] for r in rows] == [DRAFT]

    waiting.to_be_heard_again(books, one, message="m2", heard={"texts": [[1, PHRASE, True]]})
    assert _on_disk(tmp_path, WORD) == []
    assert waiting.get(books, one)["heard"]["texts"][0][2] is True
    waiting.settle(books, one, waiting.DROPPED, "they refused it")
    assert _on_disk(tmp_path, WORD) == []
    assert waiting.get(books, one)["state"] == waiting.DROPPED


def test_a_proposals_terms_are_in_no_file_and_are_read_as_proposed(books, tmp_path):  # noqa: F811
    number = _proposal(books)
    _shelf(books).settle(number, requirement=7, agreed_by="ana")

    assert _on_disk(tmp_path, WORD) == []
    kept = _shelf(books).proposals()[number]          # another process
    assert {n: kept[n] for n in DRAFT} == DRAFT and kept["cards"] == [DRAFT]
    assert kept["for_the_tech_lead"] == PHRASE and kept["decided_by_you"] == [PHRASE]
    assert (kept["requirement"], kept["agreed_by"]) == (7, "ana")


def test_a_row_written_before_is_still_read(books, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    one, number = _draft(books), _proposal(books)
    stored = json.loads((places.shelf(books) / "waiting" / f"{one}.json").read_text())
    assert stored["draft"] == DRAFT
    monkeypatch.delenv(sealed.SWITCH_ENV)

    assert waiting.get(books, one)["draft"] == DRAFT
    assert _shelf(books).proposals()[number]["title"] == PHRASE


def test_after_its_key_is_gone_nothing_of_it_opens_and_the_number_stays(books):  # noqa: F811
    one, number = _draft(books), _proposal(books)
    assert waiting.get(books, one)["draft"] == DRAFT

    assert sealed.forget(books, ANA)

    assert waiting.get(books, one) is None
    assert waiting.waiting(books, "ana", ANA) == []
    assert waiting.of_person(books, "ana") == ([], False)
    kept = _shelf(books).proposals()[number]
    assert kept["title"] == "" and kept["must_be_true"] == [] and kept["cards"] == []
    assert PHRASE not in json.dumps(kept)
    assert _shelf(books).propose(by="ana", conversation="books", turn="m2", title="t") == number + 1


def test_with_no_installation_key_nothing_is_not_said_to_be_there(books, monkeypatch):  # noqa: F811
    one = _draft(books)
    _proposal(books)

    monkeypatch.setenv(sealed.SECRET_NAME, "short")

    for read in (lambda: waiting.get(books, one), lambda: waiting.waiting(books, "ana", ANA),
                 lambda: _shelf(books).proposals()):
        with pytest.raises(sealed.NoInstallationKey):
            read()


def test_a_deleted_conversation_leaves_neither(books, tmp_path):  # noqa: F811
    _draft(books)
    _proposal(books)

    places.forget(books, ANA, docs=tmp_path / "docs")
    sealed.forget(books, ANA)

    assert waiting.of_person(books, "ana")[0] == []
    assert _shelf(books).proposals() == {}
    assert _on_disk(tmp_path, WORD) == []
