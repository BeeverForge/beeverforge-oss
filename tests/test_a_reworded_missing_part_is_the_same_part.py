"""A missing part recorded by the platform and the product owner's reworded title for it are one
part, not two.

SEEN ON A DEPLOYMENT: the platform recorded a part a breakdown left out under its own title; the
product owner, naming the part, wrote it in other words; parts were compared by their exact words,
so the question listed two titles for one piece of work and the yes could file it twice.

What these pin: a title that rewords the one recorded updates that part (the person's wording is
kept, and the record keeps the identity of the first); a title that is another part stays another
part; the cards that wait on the first wording are still those of the part; and records written
before there was an identity read as they always did.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts import waiting
from beeverforge.product import lacking, unfiled
from beeverforge.product.authoring import WriteResult
from tests.test_a_breakdown_ends_with_every_card_on_the_board import (  # noqa: F401
    _a_door_of_this_tests,
)
from tests.test_a_person_names_the_parts_an_agreed_requirement_lacks import (  # noqa: F401
    _Books,
    _card,
    _Project,
)
from tests.test_closing_correcting_and_aligning_are_acts_the_role_proposes import (  # noqa: F401
    _clean_stage,
)

RECORDED = "REQ-0066: Revised per-level decision tables checked against the config"
REWORDED = "Validate revised level decision tables against the configuration"
OTHER = "API that says whether completion is available"


def _recorded(title: str = RECORDED) -> None:
    unfiled.record(_Project(), 66, [WriteResult(ok=False, detail="no", front=title,
                                                because="refused")])


def _lacks(*titles: str, cards=()):
    role = _Books("", *cards)
    return role.what_it_lacks(role.reqs[0], list(titles))


def test_a_reworded_title_is_the_part_already_recorded(_clean_stage):
    _recorded()

    assert _lacks(REWORDED).parts == (REWORDED,)
    assert _lacks(RECORDED).parts == (RECORDED,), "the same words are still the same part"


def test_naming_it_in_other_words_keeps_one_part_in_the_record(_clean_stage):
    _recorded()
    unfiled.name(_Project(), 66, [REWORDED], language="en")

    assert [e["front"] for e in unfiled.left_out(_Project())[66]] == [REWORDED]
    assert unfiled.named(_Project(), 66) == [REWORDED]
    assert len(unfiled.open_fronts(_Project())[66]) == 1


def test_another_part_is_another_part(_clean_stage):
    _recorded()

    assert sorted(_lacks(OTHER).parts) == sorted([RECORDED, OTHER])
    unfiled.name(_Project(), 66, [OTHER], language="en")
    assert sorted(e["front"] for e in unfiled.left_out(_Project())[66]) == sorted(
        [RECORDED, OTHER])


def test_the_cards_that_wait_on_the_first_wording_wait_on_the_part(_clean_stage):
    from beeverforge.product.module import _parts_missing

    _recorded()
    unfiled.name(_Project(), 66, [REWORDED], language="en")
    waits = _card("7", "Show the run as complete")
    waits = waits.model_copy(update={"body": waits.body + waiting.section(RECORDED)})
    role = _Books("", waits)

    found = _parts_missing(role, 66, [waits], path="requirements/0066.md")

    assert [(title, cards) for title, _why, cards in found] == [(REWORDED, ("#7",))]


def test_a_record_written_before_parts_had_an_identity_reads_as_it_did(_clean_stage):
    _recorded()
    [(sentence, entry)] = unfiled._open(_Project())[66]

    assert "key" not in entry and unfiled._entry(entry) == entry
    assert sentence and unfiled.left_out(_Project())[66] == [entry]


@pytest.mark.parametrize("named, recorded, same", [
    ([REWORDED], [RECORDED], True),
    ([OTHER], [RECORDED], False),
    ([REWORDED, OTHER], [RECORDED], True),
    ([REWORDED], [RECORDED, OTHER], True)])
def test_rewordings_pair_only_what_says_the_same(named, recorded, same):
    pairs = lacking.rewordings(named, recorded)

    assert (REWORDED in pairs) is same
    assert OTHER not in pairs


def test_what_became_of_the_part_is_known_by_both_wordings(_clean_stage):
    _recorded()
    unfiled.name(_Project(), 66, [REWORDED], language="en")
    unfiled.record(_Project(), 66, [WriteResult(ok=True, ref="#9", front=REWORDED, part=REWORDED)])

    [outcome] = unfiled.outcomes(_Project())[66]

    assert (outcome["front"], outcome["outcome"], outcome["ref"]) == (REWORDED, "filed", "#9")
    assert outcome["key"] == waiting.as_titled(RECORDED)
    assert unfiled.open_fronts(_Project()) == {}


# ── a wrong merge loses a part: only what is specific to a part says it is the same part ──────────

DOMAIN = lacking.domain_of(None, 66, "Questionnaire level decision tables")
EXPORT = "REQ-0066: Export the questionnaire level decision tables as a spreadsheet"
NOTIFY = "REQ-0066: Notify the reviewer when a questionnaire level decision table changes"
ARCHIVE = "REQ-0066: Archive superseded questionnaire level decision tables nightly"


def test_two_distinct_parts_that_share_the_id_and_the_domain_words_stay_two():
    assert lacking.rewordings([NOTIFY], [EXPORT], ignore=DOMAIN) == {}
    assert lacking.rewordings([ARCHIVE], [NOTIFY, EXPORT], ignore=DOMAIN) == {}
    assert lacking.rewordings([EXPORT], [ARCHIVE], ignore=DOMAIN) == {}


def test_a_genuine_rewording_is_still_one_part():
    reworded = "Spreadsheet export of the decision tables per questionnaire level (REQ-0066)"

    assert lacking.rewordings([reworded], [EXPORT, NOTIFY], ignore=DOMAIN) == {reworded: EXPORT}
    one_word_changed = EXPORT.replace("Export", "Download")
    assert lacking.rewordings([one_word_changed], [EXPORT], ignore=DOMAIN) == {}, (
        "one of two own words changed is not a clear majority")
    three = "REQ-0066: Export the questionnaire level decision tables as a spreadsheet file daily"
    changed = three.replace("daily", "weekly")
    assert lacking.rewordings([changed], [three], ignore=DOMAIN) == {changed: three}


def test_a_title_whose_only_shared_words_are_the_id_and_the_domain_is_a_new_part():
    only_domain = "REQ-0066: Questionnaire level decision tables"
    for recorded in (EXPORT, NOTIFY, ARCHIVE):
        assert lacking.rewordings([only_domain], [recorded], ignore=DOMAIN) == {}
        assert lacking.rewordings([recorded], [only_domain], ignore=DOMAIN) == {}
    assert lacking.rewordings(["REQ-0066 spreadsheet decision tables"],
                              ["REQ-0066 spreadsheet export decision tables"],
                              ignore=DOMAIN) == {}, "fewer than two own words is nobody's rewording"


def test_a_recorded_part_is_taken_by_one_title_only():
    first = "Spreadsheet export of the decision tables per questionnaire level"
    second = "Export the decision tables per questionnaire level as a spreadsheet"

    pairs = lacking.rewordings([first, second], [EXPORT], ignore=DOMAIN)

    assert list(pairs.values()) == [EXPORT] and len(pairs) == 1


def test_a_merge_is_said_beside_the_title_so_it_can_be_seen_and_corrected(_clean_stage):
    from beeverforge.product import voice

    _recorded()
    assert _lacks(REWORDED).reworded == ((REWORDED, RECORDED),)
    for language, said in (("en", "(the part recorded as “"), ("pt-BR", "(a parte registrada como “")):
        asked = voice.missing_confirmation(number=66, title="T", parts=[REWORDED, OTHER],
                                           reworded=[(REWORDED, RECORDED)], language=language)
        assert asked.count(said) == 1 and f"- {REWORDED} {said}{RECORDED}”)" in asked

    unfiled.name(_Project(), 66, [REWORDED], language="en")
    unfiled.record(_Project(), 66, [WriteResult(ok=True, ref="#9", front=REWORDED, part=REWORDED)])
    outcome = unfiled.outcomes_said(_Project(), 66, language="en")
    assert f"“{REWORDED}” (the part recorded as “{RECORDED}”): filed as #9." in outcome
    assert unfiled.outcomes_said(_Project(), 66, language="pt-BR").count("a parte registrada") == 1
