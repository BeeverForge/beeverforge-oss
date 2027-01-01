from beeverforge.product import action_sessions as sessions
from beeverforge.product import techlead_asks as asks


def test_an_answer_of_1500_characters_is_kept_whole():
    text = "word " * 300
    assert sessions._kept(text) == text.strip()


def test_a_tech_lead_question_of_1500_characters_is_kept_whole():
    text = "word " * 300
    assert asks._kept(text) == text.strip()


def test_a_text_past_the_bound_ends_with_a_mark_and_keeping_it_again_changes_nothing():
    for mod, limit in ((sessions, sessions.MAX_ANSWER), (asks, asks.MAX_TEXT)):
        once = mod._kept("x" * (limit * 2))
        assert len(once) == limit and once.endswith(mod.CUT_MARK)
        assert mod._kept(once) == once


def test_an_entry_the_previous_release_cut_is_shown_as_it_was():
    old = "y" * 600
    assert sessions._kept(old) == old
    assert asks._kept(old[:400]) == old[:400]
