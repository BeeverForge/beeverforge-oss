"""Every fact that says that a product's work is held is read by one of the list's sources
(`product/blockers.py::SOURCES`) — or is declared no blocker, with why. A state of a job, a kind of
the ledger or a kind of message added later and read by nobody fails here, by its name.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio

import pytest

from beeverforge.product import blockers
from beeverforge.product.blockers import HANDLED, OTHERS, YOU
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _board,
    _tracker,
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import (
    OPERATOR,
    PARKED_AT,
    UNMET,
    _actor,
    _acts,
    _at_its_merge,
    _card,
    _job,
    _of,
)

LATER = "2026-12-01T09:10:00+00:00"


def _operator():
    return _actor(OPERATOR, floor=True)


# ── the guard ──────────────────────────────────────────────────────────────────────────────────

def test_every_state_of_a_job_that_waits_is_in_the_list(deployment):
    from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES

    card = _card(deployment, "Export the report")
    kinds = {"awaiting_your_merge": "merge_wait", "awaiting_prod_approval": "prod_approval"}
    for state in sorted(ATTENTION_STATES):
        found = _of(deployment, _job(card, state=state, kind=kinds.get(state, "impediment")))
        assert [i.card for i in found.items] == [card], f"no source reads a job that is {state}"
    assert [i.card for i in _of(deployment, _job(card, state="running", wedged=True)).items] == [
        card], "no source reads a job that is stuck"


@pytest.mark.parametrize(("every", "read", "declared"), [
    ("beeverforge.memory.ledger", blockers.LOOPS_READ, blockers.LOOPS_NO_BLOCKER),
    ("beeverforge.memory.messages", blockers.MESSAGES_READ, blockers.MESSAGES_NO_BLOCKER)])
def test_every_kind_that_expects_something_of_somebody_is_read_or_declared(every, read, declared):
    import importlib

    kinds = set(importlib.import_module(every).KINDS)
    missing = kinds - set(read) - set(declared)
    assert not missing, (f"{sorted(missing)}: read it in a source of product/blockers.py, or "
                         "declare it there as no blocker, with why")
    assert not set(read) & set(declared) and set(read) | set(declared) == kinds
    assert set(read.values()) <= set(blockers.SOURCES)
    assert all(len(why.split()) >= 3 for why in declared.values()), "each says why"


def test_every_source_has_a_sentence_for_when_it_cannot_be_read():
    from beeverforge.product.blockers_said import SAID

    for language, words in SAID.items():
        assert {*blockers.SOURCES, "board", "ledger"} <= set(words["unread"]), language


# ── what the factory and the Tech Lead do first ────────────────────────────────────────────────

def _acted(**acting) -> dict:
    return {"doing": "trying_again", "since": "2026-12-01T07:00:00+00:00", "next_at": "",
            "until": "", "tries": 1, **acting}


def test_a_service_that_did_not_answer_is_the_factorys_until_it_gives_up(deployment):
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _job(card, kind="self_healing", acting=_acted(
        who="factory", next_at=LATER, until="2026-12-01T15:00:00+00:00"))).items
    assert item.group == HANDLED and item.who == "The factory" and item.acts == ()
    assert "a service that did not answer" in item.what
    assert "2026-12-01 09:10 UTC" in item.next and "2026-12-01 15:00 UTC" in item.next
    assert item.since == "2026-12-01T07:00:00+00:00", "since the first try, not the last"
    [now] = _of(deployment, _job(card, kind="self_healing", acting=_acted(who="factory"))).items
    assert now.next == "It is trying again now."
    # …and a usage limit keeps its own name
    [limit] = _of(deployment, _job(card, state="paused", kind="rate_limit",
                                   acting=_acted(who="factory", next_at=LATER))).items
    assert "usage limit" in limit.what and limit.group == HANDLED


def test_what_the_factory_gave_up_on_is_the_operators(deployment):
    card = _card(deployment, "Export the report")
    job = _job(card, note="the clone failed", acting=_acted(who="operators", doing="tried",
                                                            tries=14))
    [item] = _of(deployment, job).items
    assert item.group == OTHERS and "14 times" in item.why and "the clone failed" in item.why
    assert item.who == "the factory's operators" and item.forward
    [theirs] = _of(deployment, job, by=_operator()).items
    assert theirs.group == YOU and theirs.forward == ""


def test_a_stop_the_factory_runs_once_more_says_so_before_and_after(deployment):
    """ADR-0065: it is the factory's while it tries, and a person's, with what was tried, after."""
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _job(card, kind="self_healing", acting=_acted(
        who="factory", doing="running_it_again", next_at=LATER))).items
    assert item.group == HANDLED and "runs it once more" in item.what and item.acts == ()
    [item] = _of(deployment, _job(card, note="it stopped", acting=_acted(
        who="person", doing="tried"))).items
    assert item.group == YOU and "already ran it again once" in item.why, item.why
    assert "it stopped" in item.why and item.acts


def test_a_card_that_was_answered_waits_for_a_place_and_for_nobody(deployment):
    card = _card(deployment, "Export the report")
    row = {**_job(card, state="waiting_its_turn", kind="waiting_its_turn", acting=_acted(
        who="factory", doing="waiting_its_turn")), "attention": False, "place": "asked"}
    [item] = _of(deployment, row).items
    assert item.group == HANDLED and item.acts == (), item
    assert "waits for a place" in item.what and "next place free" in item.next


def test_a_card_whose_job_ended_with_no_answer_is_listed_until_somebody_answers(deployment):
    """No job holds it and no clock moves it, so a list of the jobs alone would lose it."""
    from beeverforge.contracts import JobState
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.lifecycle.table import LEFT_UNANSWERED

    card = _card(deployment, "Export the report")
    _tracker(deployment).set_state(f"#{card}", JobState.ON_HOLD)
    moved = transition(deployment, f"#{card}", CardEvent.PARKED, by="the workflow", event_id="e1",
                       facts={"job_state": "on_hold", "note": "n", "ended": True, LEFT_UNANSWERED: {
                           "at": LATER, "why": "which way?", "branch": ""}},
                       tracker=_tracker(deployment))
    assert not moved.refused, moved
    [item] = _of(deployment).items
    assert (item.card, item.source, item.since) == (card, "left", LATER)
    assert "which way?" in item.why and [a["act"] for a in item.acts] == [
        "product_resume_parked", "skip"]
    # …and the job somebody's answer starts is the one that is read
    assert _of(deployment, _job(card, state="running")).items == []


def test_the_tech_leads_pass_on_a_review_is_listed_while_it_runs_and_said_after(deployment):
    card = _card(deployment, "Export the report")
    running = _job(card, state="repairing", kind="merge_wait", working=True,
                   acting=_acted(who="tech_lead", doing="settling_the_review"))
    [item] = _of(deployment, running).items
    assert item.group == HANDLED and item.who == "The Tech Lead" and item.acts == ()
    assert "settling what the review found" in item.what and "comes back to its merge" in item.next
    after = _at_its_merge(card, UNMET)
    after["action"]["acting"] = _acted(who="person", doing="tried")
    [item] = _of(deployment, after).items
    assert item.group == YOU and "already had it corrected once" in item.why
    # a job that plainly runs is nobody's to act on
    assert _of(deployment, _job(card, state="repairing", kind="merge_wait")).items == []


def test_a_stop_somebody_answered_goes_back_by_itself(deployment):
    from beeverforge.memory import store
    from beeverforge.memory.ledger import RESUME_DUE, open_loop

    card = _card(deployment, "Export the report")
    store.write("acme", [open_loop(RESUME_DUE, card, owner="techlead", ts=PARKED_AT)])
    [item] = _of(deployment, _job(card)).items
    assert item.group == HANDLED and item.acts == () and "was answered" in item.next


# ── the waits only a person ends ───────────────────────────────────────────────────────────────

def _close(project, card: str, *, delivered: bool) -> None:
    from beeverforge.product.board import forget_board

    _tracker(project).close_ticket(f"#{card}", "closed by hand", delivered=delivered)
    forget_board()


def test_a_card_closed_without_delivery_is_one_item_with_every_card_that_waits(deployment):
    gone, given = _card(deployment, "Price table"), _card(deployment, "Login")
    waits = [_card(deployment, f"Screen {n}", waits=(gone,)) for n in range(2)]
    behind = _card(deployment, "Menu", waits=(waits[0],))
    _card(deployment, "Logout", waits=(given,))
    assert _of(deployment).items == [], "a card that is open ends the wait by itself"
    _close(deployment, gone, delivered=False)
    _close(deployment, given, delivered=True)
    [item] = _of(deployment).items
    assert (item.key, item.card, item.source, item.group) == (f"wait:{gone}", gone, "queue", YOU)
    assert "2 cards of the queue wait" in item.what and "Price table" in item.what
    assert sorted(item.holds) == sorted([*waits, behind])
    assert [a["params"] for a in item.acts] == [
        {"project": "acme", "number": w, "yes": True} for w in waits]
    assert item.acts[0]["asks"]["field"] == "depends_on" and waits[0] in item.acts[0]["label"]
    assert _of(deployment, by=_actor("somebody")).items[0].who == ADMIN


def test_a_card_the_board_does_not_have_is_asked_for_by_name(deployment, monkeypatch):
    from beeverforge.runtime import predecessors

    card = _card(deployment, "Menu", waits=("999",))
    [item] = _of(deployment).items
    assert item.key == "wait:999" and item.holds == (card,)
    assert item.what.startswith("A card of the queue waits") and "not on the board" in item.what
    # …and one nobody could ask about is not "missing"
    monkeypatch.setattr(predecessors, "read", lambda *_a, **_k: (
        predecessors.Verdict(predecessors.UNREAD, why="no answer"), None))
    found = _of(deployment)
    assert found.items == [] and found.unread == ["queue"]


def test_cards_that_wait_for_one_another_are_one_item(deployment):
    from beeverforge.product.board import forget_board

    one, two = _card(deployment, "One"), _card(deployment, "Two")
    behind = _card(deployment, "Three", waits=(one,))
    for card, waited in ((one, two), (two, one)):
        body = _tracker(deployment).get_ticket(card).raw
        _tracker(deployment).update_body(f"#{card}", f"---\ndepends_on: [{waited}]\n---\n{body}")
    forget_board()
    [item] = _of(deployment).items
    assert item.key == "circle:" + "+".join(sorted((one, two))) and "2 cards wait" in item.what
    assert sorted(item.holds) == sorted((one, two, behind)) and len(item.acts) == 2
    assert f"#{one}" in item.why and f"#{two}" in item.why


def test_a_part_no_breakdown_says_is_missing_is_still_the_requirements(deployment):
    """The board holds the wait, and the ledger kept nothing of it."""
    waits = [_card(deployment, f"Screen {n}", on_title="Price table", requirement=7)
             for n in range(2)]
    [item] = _of(deployment).items
    assert (item.key, item.source) == ("unfiled:7", "parts") and sorted(item.holds) == waits
    assert item.what == "“Price table”, of requirement 7, is not a card yet"
    assert _acts(item)["product_break_down"]["params"]["number"] == 7


def test_the_part_that_is_missing_is_named_with_why_and_several_are_named_and_counted(deployment):
    """SEEN: "4 parts of requirement 8 are not cards yet", over fourteen lines of what each check
    found on each part."""
    from types import SimpleNamespace

    from beeverforge.product import unfiled

    def left(*titles):
        unfiled.record(deployment, 7, [SimpleNamespace(
            ok=False, detail=f"“{t}” was not filed.", front=f"REQ-0007: {t}",
            because="it names no test " * 40) for t in titles])
        [item] = _of(deployment).items
        return item

    one = left("Price table")
    assert one.what == "“Price table”, of requirement 7, is not a card yet"
    assert "it names no test" in one.why and len(one.why) < 420
    many = left("Price table", "Rates", "Menu", "Screen", "Report")
    assert many.what == "5 parts of requirement 7 are not cards yet"
    assert many.why == ("With no card: Price table; Rates; Menu, and 2 more. Whether the product "
                        "already does it is not known from here.")


def test_a_title_two_cards_carry_is_a_persons_to_tell_apart(deployment):
    same = [_card(deployment, "Price table", requirement=7) for _ in range(2)]
    card = _card(deployment, "Screen", on_title="Price table", requirement=7)
    [item] = _of(deployment).items
    assert item.key == "part:price table" and item.holds == (card,)
    assert all(f"#{c}" in item.what for c in same)
    assert _acts(item)["product_correct_split"]["params"]["number"] == card


# ── what is merged and not delivered ───────────────────────────────────────────────────────────

def _recorded(project, card: str, *events) -> None:
    from beeverforge.lifecycle import record

    sink = record.keyed_sink()
    for n, (event, state, ts) in enumerate(events, 1):
        assert record.write(sink, "acme", record.Row(
            card=card, seq=n, event_id=f"{card}-{n}", event=event, by="the workflow", ts=ts,
            facts={"job_state": state}))


def test_a_merged_change_whose_deploy_did_not_end_well_is_the_operators(deployment):
    card = _card(deployment, "Export the report")
    behind = _card(deployment, "Send it", waits=(card,))
    _recorded(deployment, card, ("merged", "merged", "2026-12-01T08:00:00+00:00"),
              ("parked", "on_hold", PARKED_AT))
    [item] = _of(deployment).items
    assert (item.key, item.source, item.group) == (f"card:{card}", "deploys", OTHERS)
    assert "merged and not delivered" in item.what and item.holds == (behind,)
    assert "by itself" in item.next and item.who == "the factory's operators"
    assert _of(deployment, by=_operator()).items[0].group == YOU
    assert _acts(item)["recheck"]["params"] == {"project": "acme", "issue": card}


# ── what only the operators can fix ────────────────────────────────────────────────────────────

def test_a_notice_with_no_answer_is_listed_until_an_operator_answers_it(deployment):
    from beeverforge import actions
    from beeverforge.ops import notice

    card = _card(deployment, "Export the report")
    told = notice.notify(deployment, seen="The registry refuses the image", words="my own words",
                         card=card, conversation="person:ana", by=notice.PRODUCT)
    [item] = _of(deployment).items
    assert (item.key, item.source, item.group) == (f"notice:{told.id}", "notices", OTHERS)
    assert item.why == "The registry refuses the image" and "Export the report" in item.what
    assert "my own words" not in str(item), "somebody's words are not the whole product's to read"
    act = _acts(_of(deployment, by=_operator()).items[0])["notice_answer"]
    assert act["may"] and act["params"]["id"] == told.id
    bad = asyncio.run(actions.perform("notice_answer", by=_operator(), project="acme",
                                      id=told.id, answer="approve"))
    assert not bad.ok and len(_of(deployment).items) == 1, "a word that is no answer answers none"
    out = asyncio.run(actions.perform("notice_answer", by=_operator(), project="acme",
                                      id=told.id, answer="resolved"))
    assert out.ok, out.message
    assert _of(deployment).items == []
    again = asyncio.run(actions.perform("notice_answer", by=_operator(), project="acme",
                                        id=told.id, answer="resolved"))
    assert not again.ok and again.code == "not_found"


def test_a_notice_raised_before_what_was_seen_was_kept_is_listed_all_the_same(deployment):
    from beeverforge.memory import messages
    from beeverforge.ops import notice

    token = notice.token_of("acme", day="2026-12-01", card="", conversation="c", seen="x")
    assert messages.ask("acme", "the whole text, with their words", token=token, approve="a",
                        reject="b", payload="{}")
    [item] = _of(deployment).items
    assert item.source == "notices" and "with their words" not in str(item) and item.why


def _before_what_was_seen_was_kept(*, seen: str, card: str = "", language: str = "en") -> None:
    """A notice as the operators' inbox holds one raised before its record kept what was seen."""
    import json

    from beeverforge.memory import messages
    from beeverforge.ops import notice
    from beeverforge.product.voice import operator_notice_text

    token = notice.token_of("acme", day="2026-12-01", card=card, conversation="c", seen=seen)
    assert messages.ask("acme", operator_notice_text(
        notice.id_of(token), seen=seen, words="my own words", card=card, conversation="c",
        language=language), token=token, approve="a", reject="b",
        payload=json.dumps({"card": card}))


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_an_older_notice_says_what_it_is_about_out_of_the_words_the_operators_were_sent(
        deployment, language):
    """SEEN: five items one under the other, each "the operators were told of something only they
    can fix", and none said what."""
    _before_what_was_seen_was_kept(seen="The report's card could not be written: no test",
                                   language=language)
    [item] = _of(deployment).items
    assert item.why == "The report's card could not be written: no test"
    assert "my own words" not in str(item)


def test_a_notice_about_a_card_that_is_over_holds_nothing_and_is_not_listed(deployment):
    """SEEN: a card delivered in the afternoon, still listed for the notice of that morning."""
    from beeverforge.product.board import forget_board

    card = _card(deployment, "Export the report")
    _before_what_was_seen_was_kept(seen="It was never queued", card=card)
    assert len(_of(deployment).items) == 1
    _tracker(deployment).close_ticket(card, "delivered")
    forget_board()
    assert _of(deployment).items == []


def test_a_notice_holds_no_card_by_itself(deployment):
    """WHAT HOLDS A CARD IS ITS OWN ITEM: a notice about a card that runs was the first of the
    list, with the sixty cards that wait for that card behind it."""
    card = _card(deployment, "Export the report")
    _card(deployment, "Send the report", waits=(card,))
    _before_what_was_seen_was_kept(seen="It was never queued", card=card)
    [item] = _of(deployment).items
    assert item.card == card and item.holds == ()


def test_a_part_that_became_a_card_is_not_missing_and_an_older_one_says_its_title(deployment):
    """A breakdown's record stands until the next one; the part may be a card by another way
    since. One recorded before the titles were kept has its title in its sentence alone."""
    import json

    from beeverforge.memory import store
    from beeverforge.memory.ledger import UNFILED, open_loop
    from beeverforge.product import unfiled

    store.write("acme", [open_loop(UNFILED, "7", owner=unfiled.OWNER, ts="2026-11-01T09:00:00",
                                   context={"fronts": json.dumps([
                                       "“Price table” did not pass the automatic review.",
                                       "“Rates of the mo” was not filed.",
                                       "I could not open the cards of this requirement."])})])
    [item] = _of(deployment).items
    assert item.what.startswith("3 parts") and "Price table; Rates of the mo" in item.why
    _card(deployment, "Rates of the month", requirement=7)
    [item] = _of(deployment).items
    assert item.what.startswith("2 parts") and "Rates" not in item.why


def test_a_problem_card_and_the_repository_it_is_about_are_one_item(deployment):
    from beeverforge.ops import impediment

    # THE PROCESS REMEMBERS WHAT IT FILED (`impediment._LAST`), by project and cause: a test of the
    # same worker that filed this cause for `acme` before would leave this report answering "".
    impediment._LAST.pop(f"{deployment.name}|{impediment.PRODUCT_NO_CODE}", None)
    impediment._FILED.pop(f"{deployment.name}|{impediment.PRODUCT_NO_CODE}", None)
    assert impediment.report(deployment, impediment.PRODUCT_NO_CODE, "a detail")
    from beeverforge.product.board import forget_board

    forget_board()
    [item] = _of(deployment).items
    assert (item.key, item.source) == ("cannot:product-no-code", "problems")
    assert "cannot open the product's code" in item.what and item.group == OTHERS
    found = blockers.of(deployment, jobs=[], language="en", by=_operator(), repositories={
        impediment.PRODUCT_NO_CODE: "fatal: no such repository",
        impediment.PRODUCT_CORPUS_UNREADABLE: "no manifest"})
    assert sorted((i.key, i.source) for i in found.items) == [
        ("cannot:product-corpus-unreadable", "repositories"),
        ("cannot:product-no-code", "problems")]
    # what git said is said to everybody who asks why, scrubbed: the product's people ask the roles
    assert "no manifest" in str(found.items) and "no manifest" in str(blockers.of(
        deployment, jobs=[], by=_actor(), repositories={
            impediment.PRODUCT_CORPUS_UNREADABLE: "no manifest"}).items)


def test_the_factorys_own_board_is_read_once_and_never_taken_for_empty(deployment):
    from types import SimpleNamespace

    from beeverforge.contracts.project import FactoryBoard, ProviderRef
    from beeverforge.ops import impediment

    elsewhere = deployment.model_copy(update={"factory_board": FactoryBoard(
        tracker=ProviderRef(kind="local", repo="factory", options={}))})
    title = impediment.title_for("acme", impediment.PRODUCT_CANNOT_WRITE)
    cards = [SimpleNamespace(ref="1", title=title, state="open"),
             SimpleNamespace(ref="2", title=impediment.title_for("other", "x"), state="open")]
    tracker = SimpleNamespace(list_tickets=lambda **_k: cards)
    assert impediment.still_open(elsewhere, tracker=tracker) == [
        (impediment.PRODUCT_CANNOT_WRITE, "1")]
    with pytest.raises(RuntimeError):
        impediment.still_open(elsewhere, tracker=SimpleNamespace(list_tickets=lambda **_k: None))


def test_a_repository_that_answers_is_not_asked_again_and_one_that_does_not_is(
        deployment, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.runtime import repo_cache
    from beeverforge.techlead import sight

    blockers._ANSWERED.clear()
    asked, says = [], ["fatal: could not read"]
    ctx = SimpleNamespace(link=SimpleNamespace(kind="ok"), available=True, reason="", docs_path="")
    monkeypatch.setattr(sight, "_product_context", lambda _p: ctx)
    monkeypatch.setattr(repo_cache, "does_not_answer", lambda url: asked.append(url) or says[0])
    found = blockers.unreadable(deployment)
    assert list(found) == ["product-no-code"] and "could not read" in found["product-no-code"]
    says[0] = ""
    assert blockers.unreadable(deployment) == {} and len(asked) == 2
    assert blockers.unreadable(deployment) == {} and len(asked) == 2, "it answered a moment ago"
    blockers._ANSWERED.clear()
    ctx.available, ctx.reason = False, "no manifest"
    assert blockers.unreadable(deployment)["product-corpus-unreadable"] == "no manifest"
    ctx.link.kind = "off"
    assert blockers.unreadable(deployment) == {}, "a product nobody enabled holds nothing"


def test_a_question_put_on_a_card_holds_it_until_its_requester_answers(deployment):
    from beeverforge.lifecycle import loops

    card = _card(deployment, "Export the report")
    behind = _card(deployment, "Send it", waits=(card,))
    loops.ask(deployment, card, about="q1", context={"requester": "ana", "asked_at": PARKED_AT,
                                                     "question": "Monthly?"})
    [item] = _of(deployment).items
    assert (item.key, item.source, item.who) == (f"card:{card}", "on_the_card", "ana")
    assert item.group == OTHERS and item.holds == (behind,) and item.forward
    assert _of(deployment, by=_actor("ana")).items[0].group == YOU
