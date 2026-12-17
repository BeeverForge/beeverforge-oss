"""An answer about ONE card is told that card's story, once, in the person's words, and nothing of
the cards beside it.

SEEN ON A LIVE CHECK, asked where a card stood: (1) the merge was said twice, because the record
holds it twice (the door's settle and the note); (2) the failed deliveries of other cards were
listed, which nobody asked about, because the facts the model was handed held the whole factory;
(3) the review's verdict reached the person as the platform's own word, "flagged".

THE RULE, held on the FACTS, never on the model's obedience:
  * one event is said once: the same kind, the same commit or the same minute;
  * for a question about one card, the facts hold that card, and the cards it waits for;
  * the review's word is said from the voice's catalogue, in the person's language.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.lifecycle import story
from beeverforge.lifecycle.record import History
from beeverforge.product import blockers_told
from beeverforge.techlead import conversation
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import _card, _job
from tests.test_the_two_lists_are_answered_from_their_own_facts import told  # noqa: F401


def _row(event, ts="2026-12-15T18:55:26", **facts):
    return SimpleNamespace(event=event, ts=ts, by="the factory", why="", facts=facts)


# ── 1. one event is said once ───────────────────────────────────────────────────────────────────

def test_a_merge_the_record_holds_twice_is_said_once_with_who_merged_it():
    rows = (_row("merged", ts="2026-12-15T18:55:26"),
            _row("merged", ts="2026-12-15T18:55:39", merged_by="an operator"))
    one = story.key_lines(History(rows=rows), card="7", language="en")

    assert one == ["What the record says happened on #7:", "- Merged by an operator, by hand."]


def test_the_same_commit_is_the_same_merge_whatever_the_minute():
    rows = (_row("merged", ts="2026-12-15T18:55:26", sha="abc"),
            _row("merged", ts="2026-12-15T19:40:00", sha="abc"))

    assert story.key_lines(History(rows=rows), card="7", language="en").count("- Merged.") == 1


def test_two_merges_at_other_times_and_commits_are_two_events():
    rows = (_row("merged", ts="2026-12-15T10:00:00", sha="a"),
            _row("merged", ts="2026-12-15T18:55:00", sha="b"))

    assert story.key_lines(History(rows=rows), card="7", language="en").count("- Merged.") == 2


def test_the_account_the_product_owner_retells_tells_one_merge_once():
    rows = (_row("merged", ts="2026-12-15T18:55:26"), _row("merged", ts="2026-12-15T18:55:39"))

    assert story.account(History(rows=rows), card="7").count("merged") <= 1


# ── 3. the review's word is a person's word ─────────────────────────────────────────────────────

@pytest.mark.parametrize("language,stance,said", [
    ("en", "flagged", "approved, with points for a person to check"),
    ("pt-BR", "flagged", "aprovado, com pontos para uma pessoa conferir"),
    ("en", "rejected", "rejected"), ("pt-BR", "rejected", "reprovado"),
    ("en", "unread", "not read"), ("pt-BR", "approved", "aprovado")])
def test_the_reviews_word_is_said_in_the_persons_language(language, stance, said):
    lines = story.key_lines(History(rows=(_row("pr_opened", review=stance),)), card="7",
                            language=language)

    assert any(said in line for line in lines), lines
    assert not any(f": {stance}." in line for line in lines if stance != said)


def test_a_word_the_catalogue_does_not_know_is_never_said_as_it_is():
    lines = story.key_lines(History(rows=(_row("pr_opened", review="x_internal_enum"),)),
                            card="7", language="en")
    account = story.account(History(rows=(_row("pr_opened", review="flagged"),)), card="7")

    assert "x_internal_enum" not in " ".join(lines) and "not recorded" in " ".join(lines)
    assert "flagged" not in account and "points for a person to check" in account


# ── 2. an answer about one card holds that card alone ───────────────────────────────────────────

def test_the_product_owners_facts_for_a_card_hold_that_card_and_not_the_others(
        deployment, told):
    stopped = [_card(deployment, f"Stopped card {n}") for n in range(4)]
    jobs = [_job(c) for c in stopped]
    mine, other = stopped[1], stopped[3]

    said = told(f"Where is #{mine}?", *jobs)

    assert f"#{mine}" in said and "card #" not in said.replace(f"card #{mine}", "")
    assert "Stopped card 3" not in said and f"card #{other}" not in said
    assert "THIS IS YOUR FIRST ANSWER OF THE DAY" not in said


def test_a_card_nothing_holds_is_said_so_and_the_other_cards_are_not_listed(deployment, told):
    stopped = [_card(deployment, f"Stopped card {n}") for n in range(2)]
    free = _card(deployment, "Free card")

    said = told(f"What happened on #{free}?", *[_job(c) for c in stopped])

    assert f"Nothing on the Needs Business Review list holds #{free}" in said
    assert "Stopped card" not in said


def test_a_question_that_asks_for_the_list_still_gets_the_whole_list(deployment, told):
    stopped = [_card(deployment, f"Stopped card {n}") for n in range(3)]

    said = told("What is blocked? And where is #1?", *[_job(c) for c in stopped])

    assert sum(line.startswith("- ") for line in said.splitlines()) >= 3


def test_the_tech_leads_facts_for_a_comment_hold_the_card_and_what_it_waits_for(monkeypatch):
    jobs = [{"issue": n} for n in ("12", "13", "14", "15")]
    ticket = SimpleNamespace(id="12", depends_on=["#14"], waits_unread=[])
    monkeypatch.setattr(conversation, "tracker_for",
                        lambda project: SimpleNamespace(get_ticket=lambda ref: ticket))

    kept = conversation.jobs_about(SimpleNamespace(name="acme"), jobs, "12")

    assert [j["issue"] for j in kept] == ["12", "14"]


def test_a_card_whose_waits_could_not_be_read_keeps_its_own_job_and_no_other(monkeypatch):
    def broken(project):
        raise OSError("tracker down")

    monkeypatch.setattr(conversation, "tracker_for", broken)

    kept = conversation.jobs_about(SimpleNamespace(name="acme"),
                                   [{"issue": "12"}, {"issue": "13"}], "12")

    assert [j["issue"] for j in kept] == ["12"]


def test_the_tech_lead_is_asked_about_the_card_the_comment_is_on(deployment, monkeypatch):
    from beeverforge.runtime import card_state
    from beeverforge.techlead import comments
    from tests.test_a_card_that_stopped_unchanged_is_not_started_again import ASKER, _tracker
    from tests.test_a_persons_comment_starts_its_own_answer import answered_whole

    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    seen = {}

    def ask(project, prompt, **kw):
        seen.update(kw)
        return conversation.Answer("It is fine.")

    monkeypatch.setattr(conversation, "answer", ask)
    tracker = _tracker(deployment)
    ref = tracker.create_ticket(title="A card", body="## Objective\n\nx\n",
                                requester=ASKER).lstrip("#")
    tracker.say(ref, "Where is it now?", author=ASKER)

    answered_whole(deployment, tracker, world=comments.live_world(deployment, tracker))

    assert seen.get("about_card") == ref


def test_a_neighbour_the_card_waits_for_is_in_its_facts_and_a_stranger_is_not(
        deployment, told, monkeypatch):
    stopped = [_card(deployment, f"Stopped card {n}") for n in range(3)]
    mine, near, far = stopped
    jobs = [_job(c) for c in stopped]
    told("Thanks.", *jobs)                     # the fixture's patches are in place
    module = SimpleNamespace(project=deployment, _facts_for="u", _facts_via="panel",
                             _conversation="conv", _question=f"Where is #{mine}?",
                             mounts=lambda: [], _product_model=None,
                             waits_held=lambda number: [f"#{near}"])
    from tests.test_every_blocker_of_a_product_is_one_list import _actor

    monkeypatch.setattr(blockers_told, "_reader", lambda m: _actor())
    said = "\n".join(blockers_told.for_the_role(module))

    assert f"#{near}" in said and f"#{far}" not in said


def test_the_tech_leads_run_is_handed_the_jobs_of_the_card_alone(monkeypatch, tmp_path):
    from beeverforge.adapters import agent as agents

    jobs = [{"issue": "12", "title": "mine"}, {"issue": "13", "title": "a neighbour that failed"}]
    seen = {}
    monkeypatch.setattr(conversation, "gather_jobs", lambda project: list(jobs))
    monkeypatch.setattr(conversation, "tracker_for", lambda project: SimpleNamespace(
        get_ticket=lambda ref: SimpleNamespace(id="12", depends_on=[], waits_unread=[])))
    monkeypatch.setattr(conversation, "comment_digest", lambda jobs: "")
    monkeypatch.setattr(conversation, "clone_repo", lambda project: (tmp_path, False))
    monkeypatch.setattr(conversation, "_record_chat_spend", lambda *a, **k: None)
    monkeypatch.setattr(conversation, "judging_worktree", lambda *a, **k: None, raising=False)

    class _Agent:
        def chat(self, **kw):
            seen.update(kw)
            return SimpleNamespace(text="ok", result="ok")

    monkeypatch.setattr(agents, "build_techlead", lambda project: _Agent())
    monkeypatch.setattr(conversation, "answer_text", lambda res: "ok")
    monkeypatch.setattr(conversation, "_spent", lambda res: None)
    project = SimpleNamespace(name="acme", language="en")

    conversation.answer(project, "Where is it?", about_card="12")
    scoped = seen["context"]
    conversation.answer(project, "Where is it?")

    assert "mine" in scoped and "a neighbour that failed" not in scoped
    assert "a neighbour that failed" in seen["context"]
