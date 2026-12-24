"""A conflict that could not be finished is told as one, never as "the change itself is wrong".

WHAT THE OPERATORS READ on a deployment, about a card whose change was right and had only met another
one on the base: "I need you: the change itself is wrong — repeating it does not change that". The
conflict's hold is of the `code` class, whose one sentence that was.

The note read here is the one the real job writes (the harness of
`test_a_conflict_gets_a_builder_pass_before_anybody_is_called`), and the sentence says what happens
after it: a person finishes the conflict and a person merges, because a job resumed on an open pull
request arms nothing.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.forge.base import Arming, MergeInTheWay, withdraw_before_a_push
from beeverforge.techlead.classify import CODE, UNKNOWN, classify, remedy_for
from tests import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as at_the_merge
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    _a_git_that_knows_nobody,
    git_bed,
    world,
)

THE_CONFLICT = {
    "en": ("conflicts with this change", "could not be finished here",
           "a person finishes it on the pull request's branch, and a person merges it"),
    "pt-BR": ("conflita com esta mudança", "não pôde ser concluído aqui",
              "uma pessoa o conclui na branch do pull request, e uma pessoa faz o merge"),
}
WRONG = {"en": "the change itself is wrong", "pt-BR": "a mudança em si está errada"}


@pytest.fixture
def note(tmp_path, world):  # noqa: F811
    runner, *_ = at_the_merge.the_job(
        tmp_path, world, base_files={"shared.py": at_the_merge.THE_BASES},
        builder=at_the_merge.Builder([at_the_merge.leaves_markers]))
    return runner.run("#41").note


@pytest.mark.parametrize("declared", ["", CODE])
def test_the_hold_of_a_conflict_says_it_is_one_in_each_language(note, declared):
    verdict = classify(note, cause=declared)
    assert verdict.cause == CODE

    for language, words in THE_CONFLICT.items():
        remedy = remedy_for(verdict, language=language)
        assert remedy.action == "escalate" and remedy.teaches_the_verbs
        for said in (remedy.say, remedy.reason):
            assert all(part in said for part in words) and WRONG[language] not in said, said
        assert "`resume`" in remedy.say and "`skip`" in remedy.say


@pytest.mark.parametrize("other", ["validations failed after 2 repair attempt(s)",
                                   "gate-suppression(s) added"])
def test_a_change_that_is_wrong_is_still_told_as_one(other):
    for language, wrong in WRONG.items():
        assert wrong in remedy_for(classify(other), language=language).say


def test_a_stop_of_another_kind_that_quotes_a_conflict_keeps_its_own_sentence(note):
    """A declared cause wins over the words of its note, in the sentence too."""
    said = remedy_for(classify(note, cause="gate")).say

    assert "a check no change to the code settles" in said and THE_CONFLICT["en"][1] not in said


@pytest.mark.parametrize("by", ["Ana Souza", ""])
def test_a_merge_somebody_else_set_is_not_told_as_a_cause_nobody_could_identify(by):
    """The hold's own sentence names who set it, as the push's door writes it. The decision stays
    what it was: a person, with the two verbs."""
    class Forge:
        def auto_merge_armed(self, *, pr):
            return Arming(armed=True, ours=False, by=by)

    with pytest.raises(MergeInTheWay) as held:
        withdraw_before_a_push(Forge(), "https://forge/pr/7")
    verdict = classify(str(held.value))
    assert verdict.cause == UNKNOWN, "what a job already parked on it decides must not move"

    for language, mystery, says in (
            ("en", "could not identify the cause", "says what to do on the forge"),
            ("pt-BR", "não consegui identificar a causa", "o que fazer no forge")):
        remedy = remedy_for(verdict, language=language)
        assert remedy.action == "escalate" and remedy.teaches_the_verbs
        assert says in remedy.say and mystery not in remedy.say and mystery not in remedy.reason
        assert mystery in remedy_for(classify("something else broke"), language=language).say
