"""BOSS-119 — a review comment is cut only when the prompt budget is reached (ADR-0056)."""

from __future__ import annotations

from a_forge_with_threads import PR, ForgeWithThreads, Thread

from beeverforge.adapters.forge.base import ReviewComment
from beeverforge.review import threads

BODY = "r" * 6000


def test_a_6000_character_comment_is_carried_whole_by_brief_of():
    carried = threads.brief_of([ReviewComment(author="ana", body=BODY, path="a.py", line=3)])
    assert BODY in carried.words and "cut here" not in carried.words and carried.left_out == 0


def test_a_6000_character_comment_is_carried_whole_beside_a_request():
    forge = ForgeWithThreads(Thread("T1", [("ana", BODY)]))
    carried = threads.beside("boom", lambda: forge, PR)
    assert BODY in carried.words and "cut here" not in carried.words
    assert [t.id for t in carried.given] == ["T1"]
    again = threads.beside("boom", lambda: forge, PR, whole=threads.MAX_CHARS)
    assert BODY in again.words


def test_at_the_budget_the_comment_is_cut_with_its_mark_and_the_rest_counted(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "5000")
    carried = threads.brief_of([ReviewComment(author="ana", body=BODY),
                                ReviewComment(author="rui", body=BODY),
                                ReviewComment(author="eva", body="small")])
    assert "cut here" in carried.words and carried.left_out >= 1 and "more were not carried" in carried.words
    assert len(carried.words.encode()) <= 5000

    long = threads.brief_of([ReviewComment(author="log", body="y" * 50000),
                             ReviewComment(author="ana", body="the real request")])
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "9000")
    long = threads.brief_of([ReviewComment(author="log", body="y" * 50000),
                             ReviewComment(author="ana", body="the real request")])
    assert "cut here" in long.words and [c.author for c in long.carried] == ["log", "ana"]


def test_with_no_budget_the_ceilings_of_before_stand(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "off")
    carried = threads.brief_of([ReviewComment(author="ana", body=BODY)])
    assert "cut here" in carried.words and BODY not in carried.words


def test_a_read_that_fails_is_still_said_and_a_thread_cut_in_the_middle_is_not_given(monkeypatch):
    forge = ForgeWithThreads(Thread("T1", [("ana", "x")]))
    forge.broken.add("list")
    down = threads.beside("boom", lambda: forge, PR)
    assert "could not be read" in down.words and down.given == ()

    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "3000")
    big = ForgeWithThreads(Thread("LONG", [("ana", "x" * 5000)]), Thread("U", [("ana", "rename")]))
    carried = threads.beside("boom", lambda: big, PR)
    assert [t.id for t in carried.given] == ["U"] and "Thread LONG" not in carried.words
