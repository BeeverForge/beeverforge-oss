"""The product owner answers "is anything blocked?" from the list the page shows, opens the first
answer of the day with what is in the person's hands, and writes down what somebody outside has to
do the moment it is told (`product/blockers_told.py`, `role.OUTSIDE_MARKER`).

SEEN ON A DEPLOYMENT: the person in charge of a product asked whether anything was missing and was
told that nothing was, while two of its cards were stopped for an answer of theirs.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beeverforge.memory import transcript
from beeverforge.product import blockers, blockers_told, clock, outside
from beeverforge.product.role import read_answer, taken_outside
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_every_blocker_of_a_product_is_one_list import ADMIN, _card, _job

NOW = datetime(2027, 3, 4, 9, 0, tzinfo=UTC)


@pytest.fixture
def turn(deployment, monkeypatch):
    """A turn of the product owner: `(jobs, who asks, what was said before) -> the section`."""
    monkeypatch.setattr(clock, "current", lambda: NOW)

    def made(*jobs, who: str = ADMIN, before=(), conversation: str = "conv", mounts=()) -> str:
        from beeverforge.product import parked

        monkeypatch.setattr(parked, "_jobs", lambda: None if None in jobs else list(jobs))
        monkeypatch.setattr(blockers, "_with_their_reviews", lambda _p, rows: rows)
        monkeypatch.setattr(transcript, "rows_of", lambda _p, _t: list(before))
        return "\n".join(blockers_told.for_the_role(SimpleNamespace(
            project=deployment, _facts_for=who, _facts_via="panel", _conversation=conversation,
            mounts=lambda: list(mounts))))

    return made


def _said(when: str, role: str = "agent") -> dict:
    return {"role": role, "ts": when, "text": "…"}


def test_the_prompt_says_what_holds_the_product_and_whose_each_thing_is(deployment, turn):
    stopped = _card(deployment, "Export the report")
    _card(deployment, "Send it by mail", waits=(stopped,))
    outside.needed(deployment, what="open the firewall", who="the network team", by="x")
    said = turn(_job(stopped))
    assert "# What is holding work now" in said and "answer from THIS list alone" in said
    [mine] = [x for x in said.splitlines() if x.startswith("- [waits for THE PERSON")]
    assert "Export the report" in mine and "Cards behind it: 1" in mine
    assert "Nothing else starts until it moves" in mine and "On the page they can: “" in mine
    [theirs] = [x for x in said.splitlines() if x.startswith("- [waits for SOMEBODY ELSE")]
    assert "open the firewall" in theirs and "Who acts: the network team" in theirs


def test_nothing_is_blocked_only_when_everything_was_read(turn):
    assert "Nothing is holding work now." in turn()
    unread = turn(None)
    assert "Nothing is holding work now." not in unread
    assert "COULD NOT BE READ, so never say that nothing is blocked" in unread


def test_the_first_answer_of_the_day_opens_with_what_is_theirs(deployment, turn):
    opens = "THIS IS YOUR FIRST ANSWER OF THE DAY"
    stopped = _job(_card(deployment, "Export the report"))
    yesterday, today = _said("2027-03-03T18:00:00+00:00"), _said("2027-03-04T08:00:00+00:00")
    assert opens in turn(stopped) and opens in turn(stopped, before=[yesterday])
    assert opens in turn(stopped, before=[_said("2027-03-04T08:00:00+00:00", role="person")])
    assert opens not in turn(stopped, before=[yesterday, today]), "it was said this morning"
    assert opens not in turn(stopped, conversation=""), "no conversation, no first answer"
    assert opens not in turn(stopped, who="somebody"), "nothing in the list is theirs"
    assert opens not in turn()


def test_the_day_is_the_products_own(deployment, turn, monkeypatch):
    """23:30 of the evening before, in UTC, is already this morning where the product is."""
    from zoneinfo import ZoneInfo

    monkeypatch.setattr(clock, "zone_of", lambda _p: (ZoneInfo("Asia/Tokyo"), "Asia/Tokyo"))
    late = _said("2027-03-03T23:30:00+00:00")
    assert "FIRST ANSWER" not in turn(_job(_card(deployment, "Export it")), before=[late])


def test_the_list_is_bounded_and_says_how_many_it_left_out(deployment, turn):
    for n in range(blockers_told.TOLD + 3):
        outside.needed(deployment, what=f"action number {n} " + "x" * 400, by="x")
    said = turn()
    assert said.count("\n- [") == blockers_told.TOLD and "…and 3 more, on the Needs Business Review list" in said
    assert len(said) < 6_000


def test_a_repository_this_turn_could_not_mount_is_in_the_list(turn):
    said = turn(mounts=[SimpleNamespace(repo="a/b", path="", why="refused")])
    assert "- [" in said and "Nothing is holding" not in said


def test_nobody_but_the_person_answered_is_named(deployment, turn):
    said = turn(_job(_card(deployment, "Export the report")), who="somebody")
    assert "waits for SOMEBODY ELSE" in said and ADMIN not in said


def test_a_list_that_broke_is_said_as_not_looked_at_and_a_pass_for_nobody_has_none(
        deployment, monkeypatch):
    def broke(*_a, **_k):
        raise RuntimeError("the store is away")

    monkeypatch.setattr(blockers, "now", broke)
    said = "\n".join(blockers_told.for_the_role(SimpleNamespace(
        project=deployment, _facts_for=ADMIN, mounts=lambda: [])))
    assert "could not look just now; never that nothing is" in said
    assert blockers_told.for_the_role(SimpleNamespace(project=deployment)) == []


def test_the_turn_carries_it_after_the_conversation_and_reads_it_once(deployment, monkeypatch):
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule

    reads = []
    monkeypatch.setattr(blockers, "now",
                        lambda *_a, **_k: reads.append(1) or blockers.Read(items=[], unread=[]))
    module = ProductModule(deployment, agent=SimpleNamespace(name="x"), context=ProductContext(
        link=ProductLink(active=True, docs_repo="acme/docs")))
    monkeypatch.setattr(module, "_workspace", lambda: (None, None))
    assert module._role().blocked == [], "a pass that answers nobody"
    module._facts_for = ADMIN
    role = module._role()
    assert module._role().blocked is role.blocked and reads == [1]
    for lean in (False, True):
        role.lookup_written, role.mounted = lean, {"facts": ".facts", "docs": "docs"}
        prompt = role._prompt("ask", "## Question\nIs anything blocked?",
                              conversation="SAID BEFORE", audience="client", briefed=True)
        assert prompt.index("SAID BEFORE") < prompt.index("# What is holding work now") \
            < prompt.index("## Question"), lean


# ── what somebody outside has to do, written down by either role ────────────────────────────────

@pytest.mark.parametrize("body, read", [
    ("open the firewall; the data centre; the network team; #12",
     {"what": "open the firewall", "where": "the data centre", "who": "the network team",
      "card": "#12", "requirement": ""}),
    ("open the firewall; the data centre; the network team; REQ-0007",
     {"what": "open the firewall", "where": "the data centre", "who": "the network team",
      "card": "", "requirement": "0007"}),
    ("open the firewall; the data centre; the network team; nada",
     {"what": "open the firewall", "where": "the data centre", "who": "the network team",
      "card": "", "requirement": ""}),
    ("open the firewall", {"what": "open the firewall", "where": "", "who": "", "card": "",
                           "requirement": ""}),
])
def test_the_marker_is_read_and_leaves_the_reply(body, read):
    found, rest = taken_outside(f"Understood.\n[[DE_FORA: {body}]]")
    assert found == [read] and rest.strip() == "Understood."
    answer = read_answer(f"Understood.\n[[DE_FORA: {body}]]")
    assert answer.outside == [read] and not answer.lost_acts and "[[" not in answer.text


def test_a_reply_writes_it_down_once_and_ends_with_the_text_to_send(deployment):
    from beeverforge.product.engine import _write_what_is_outside

    ex = SimpleNamespace(project=deployment, user=ADMIN, lang="en")
    answer = SimpleNamespace(text="Understood.", outside=[
        {"what": "open the firewall", "where": "", "who": "the network team", "card": "#12",
         "requirement": ""}])
    [line] = _write_what_is_outside(ex, answer)
    [kept] = outside.waiting(deployment)
    assert kept.card == "12" and kept.who == "the network team"
    assert answer.text.startswith("Understood.\n\n") and kept.forward(deployment, language="en") in line in answer.text
    assert _write_what_is_outside(ex, SimpleNamespace(text="", outside=[])) == []


def test_one_that_was_not_recorded_is_said_so(deployment, monkeypatch):
    from beeverforge.memory import store

    monkeypatch.setattr(store, "write", lambda *_a, **_k: 0)
    [line] = outside.written(deployment, [{"what": "open the firewall"}], by="x", language="en")
    assert "not" in line and "open the firewall" not in line


def test_the_tech_lead_writes_it_down_too_and_one_it_cannot_read_is_not_claimed(deployment):
    from beeverforge.techlead.conversation import write_what_is_outside

    text, [line] = write_what_is_outside(
        deployment, "I have no access to it.\n[[DE_FORA: approve the pipeline; the pipelines page; "
                    "the platform team; #9]]")
    [kept] = outside.waiting(deployment)
    assert text == "I have no access to it." and kept.forward(deployment, language="en") in line and kept.card == "9"
    for broken in ("[[DE_FORA: ]]", "[[DE_FORA]]", "[[DE_FORA: approve it"):
        text, [line] = write_what_is_outside(deployment, f"Noted.\n{broken}")
        assert text == "Noted." and "write down what somebody outside has to do" in line, broken
    assert len(outside.waiting(deployment)) == 1
    assert write_what_is_outside(deployment, "Nothing here.") == ("Nothing here.", [])


def test_both_roles_are_told_the_marker():
    from beeverforge.product import acts

    assert "[[DE_FORA:" in acts.always("facts") and "acts/outside.md" in acts.always("facts")
    assert "NOT for what the factory's operators fix" in acts.files()["acts/outside.md"]


# ── a request closed as done is still a request that was recorded ─────────────────────────────

def _recorded_then_done(project, card: str):
    one, _new = outside.needed(project, what="open the VPN port so the page can be checked",
                               who="the network team", by="ana", card=card)
    outside.done(project, one.id, by="rui")
    return one


def test_THE_DEFECT_a_request_marked_done_is_still_told_to_the_role(deployment, turn):
    card = _card(deployment, "Check the page")
    _recorded_then_done(deployment, card)

    said = turn()

    assert "Nothing is holding work now." in said, "it is closed, so it holds nothing"
    [line] = [x for x in said.splitlines() if "The request to the network team" in x]
    assert "open the VPN port" in line and "recorded on 2" in line and "marked done on 2" in line
    assert "by" in line and "MARKED DONE" in said


def test_a_request_still_waiting_is_not_said_as_closed(deployment, turn):
    card = _card(deployment, "Check the page")
    outside.needed(deployment, what="open the VPN port", who="the network team", by="ana",
                   card=card)

    assert "marked done" not in turn()


def test_the_history_of_a_card_holds_its_open_and_its_closed_requests(deployment):
    card = _card(deployment, "Check the page")
    other = _card(deployment, "Another")
    closed = _recorded_then_done(deployment, card)
    waiting, _ = outside.needed(deployment, what="renew the certificate", by="ana", card=card)
    outside.needed(deployment, what="something else", by="ana", card=other)

    found = outside.history(deployment, card=card)

    assert [(o.id, o.closed) for o in found] == [(closed.id, True), (waiting.id, False)]
    assert (found[0].by, found[0].done_by) == ("ana", "rui") and found[0].done_at
    said = outside.told(deployment, [card])
    assert len(said) == 2 and "marked done" in said[0] and "still waits" in said[1]
    assert outside.told(deployment, ["#999"]) == []


def test_asked_where_the_card_is_the_reply_carries_what_was_asked_outside(deployment):
    from beeverforge.product import engine

    card = _card(deployment, "Check the page")
    _recorded_then_done(deployment, card)
    ex = SimpleNamespace(project=deployment, text=f"Where is #{card}?", lang="en",
                         module=SimpleNamespace())

    said = engine._the_boards_facts(ex, "I see no sign of it.")

    assert "marked done" in said and "network team" in said, said
    said = engine._what_was_asked_outside(ex)
    assert len(said) == 1
    assert engine._what_was_asked_outside(
        SimpleNamespace(project=deployment, text="Thanks.", lang="en")) == []
