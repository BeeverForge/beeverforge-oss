"""Everything that holds a product's work is one list, read from the facts each time it is asked
(`product/blockers.py`): one item per cause, in the group of who acts on it now, whole for a person
with product access only — and "nothing is blocked" is never said over a source nobody could read.

SEEN ON A DEPLOYMENT: a card stopped for three days held the project's only lane, parts of eight
requirements were never cards, ninety cards waited on titles no card has, and the product owner's
own list said nothing needed anybody.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from beeverforge.product import blockers
from beeverforge.product.blockers import HANDLED, OTHERS, YOU
from beeverforge.product.blockers_said import SAID
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _board,
    _tracker,
    deployment,
)

OPERATOR = "olga"
PARKED_AT, STARTED = "2026-12-01T09:00:00+00:00", "2026-12-01T08:00:00+00:00"


def _actor(who: str = ADMIN, *, floor: bool = False):
    """A person with product access only; `floor`: one the installation lets run the floor."""
    from beeverforge.actions.base import FLOOR, PRODUCT, Actor

    return Actor(id=who, display=who, via="panel", admin=True,
                 scopes=frozenset({PRODUCT, *([FLOOR] if floor else [])}))


def _card(project, title: str, *, waits: tuple[str, ...] = (), on_title: str = "",
          requirement: int = 0, column: str = "TO-DO") -> str:
    from beeverforge.contracts import waiting
    from beeverforge.product.board import forget_board

    body = (f"---\ndepends_on: [{', '.join(waits)}]\n---\n" if waits else "") + (
        f"## Objective\n\n{title}\n\n## Acceptance criteria\n\n- it can be seen\n") + (
        f"\n## Source\n\nREQ-{requirement:04d}\n" if requirement else "") + (
        waiting.section(on_title))
    ref = _tracker(project).create_ticket(title=title, body=body)
    _board(project).set_column(issue=ref, issue_url="", name=column)
    forget_board()
    return str(ref).lstrip("#")


def _job(card: str, *, state: str = "on_hold", kind: str = "impediment", review=..., wedged=False,
         **action) -> dict:
    row = {"project": "acme", "issue": card, "state": state, "status": "running",
           "start_time": STARTED, "title": "", "workflow_id": f"beeverforge-acme-{card}",
           "attention": state not in ("running", "merging", "repairing"), "wedged": wedged,
           "action": None if wedged else {"kind": kind, "state": state, "parked_at": PARKED_AT,
                                          **action}}
    return row if review is ... else {**row, "review": review}


def _of(project, *jobs, by=None, language: str = "en"):
    return blockers.of(project, jobs=list(jobs), language=language, by=by or _actor())


def _acts(item) -> dict[str, dict]:
    return {a["act"]: a for a in item.acts}


# ── the contract ───────────────────────────────────────────────────────────────────────────────

def test_a_stopped_card_is_one_item_with_what_it_holds_and_how_it_ends(deployment):
    stopped = _card(deployment, "Export the report")
    behind = _card(deployment, "Send the report", waits=(stopped,))
    last = _card(deployment, "Archive the report", waits=(behind,))
    found = _of(deployment, _job(stopped, note="the checks failed twice"))
    [item] = found.items
    assert (item.key, item.group, item.card, item.source) == (
        f"card:{stopped}", YOU, stopped, "jobs")
    assert "Export the report" in item.what and item.why == "the checks failed twice"
    assert item.holds == (behind, last) and item.lane is True, "the project's only lane"
    assert item.since == PARKED_AT and item.who == "You" and item.next == ""
    resume, skip = _acts(item)["product_resume_parked"], _acts(item)["skip"]
    assert resume["params"] == {"project": "acme", "number": stopped}
    assert resume["asks"] == {"field": "instruction", "label": "What should it do now?"}
    assert resume["may"] is True and resume["who_may"] == ""
    assert skip["confirm"] and skip["may"] is False and skip["who_may"], "nobody was named"
    assert found.unread == [] and found.counts == {"you": 1, "handled": 0, "others": 0}


def test_every_act_is_a_row_of_the_catalogue_with_its_own_parameters(deployment):
    from beeverforge.actions.catalog import CATALOG

    cards = [_card(deployment, f"Card {n}") for n in range(6)]
    found = _of(deployment, _job(cards[0]), _job(
        cards[1], decision={"question": "Which?", "options": [{"key": "a", "label": "The first"}]}),
        _job(cards[2], state="awaiting_your_merge", kind="merge_wait", auto=False, review={}),
        _job(cards[3], state="awaiting_prod_approval"), _job(cards[4], state="running",
                                                             wedged=True))
    acts = [a for item in found.items for a in item.acts]
    assert {a["act"] for a in acts} == {"product_resume_parked", "skip", "resume", "merge",
                                        "product_adjust", "product_release", "stop"}
    for act in acts:
        spec = CATALOG[act["act"]]
        given = set(act["params"]) | ({act["asks"]["field"]} if act["asks"] else set())
        assert set(act) == {"act", "params", "label", "confirm", "asks", "may", "who_may"}
        assert set(spec.required) <= given <= {*spec.required, *spec.optional}, act
        assert act["label"] and (act["confirm"] or act["asks"]), act


# ── who it waits for ───────────────────────────────────────────────────────────────────────────

MET = {"decision": "approve", "evidence_checked": True, "acceptance": [
    {"criterion": "it can be seen", "status": "passed", "executed_by": "test"}]}
UNMET = {"decision": "reject", "acceptance": [{"criterion": "it can be seen",
                                               "status": "failed"}]}


def _at_its_merge(card: str, review) -> dict:
    return _job(card, state="awaiting_your_merge", kind="merge_wait", auto=False, review=review)


def test_a_change_the_review_did_not_find_whole_is_the_product_admins_to_decide(deployment):
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _at_its_merge(card, UNMET)).items
    assert item.group == YOU and "1 of its 1 criteria not met" in item.why
    assert _acts(item)["product_adjust"]["may"] is True
    assert _acts(item)["merge"]["may"] is False, "the gate stays whoever merges'"


def test_a_whole_change_waits_for_who_merges_and_gives_the_text_to_send(deployment):
    deployment = deployment.model_copy(update={"admins": [OPERATOR]})
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _at_its_merge(card, MET)).items
    assert item.group == OTHERS and item.who == OPERATOR
    assert "Export the report" in item.forward and "acme" in item.forward
    [mine] = _of(deployment, _at_its_merge(card, MET), by=_actor(OPERATOR, floor=True)).items
    assert mine.group == YOU and mine.forward == ""
    # …and one whose review read the change before its last pass is not a whole one
    [stale] = _of(deployment, _at_its_merge(card, {**MET, "stale": "a pass changed it"})).items
    assert stale.group == YOU and "no review that could be read" in stale.why


def test_a_review_nobody_could_read_is_said_and_is_not_a_whole_change(deployment):
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _at_its_merge(card, None)).items
    assert "could not be read" in item.why and item.group == YOU


def test_what_the_factory_tries_again_by_itself_is_being_handled(deployment):
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _job(card, state="paused", kind="rate_limit",
                                  wakes_at="2026-12-01T10:30:00+00:00")).items
    assert item.group == HANDLED and item.who == "The factory" and item.acts == ()
    assert "2026-12-01 10:30 UTC" in item.next


def test_a_reader_who_may_decide_nothing_is_told_who_does(deployment):
    card = _card(deployment, "Export the report")
    [item] = _of(deployment, _job(card), by=_actor("somebody")).items
    assert item.group == OTHERS and item.who == ADMIN and item.forward


# ── one cause is one item ──────────────────────────────────────────────────────────────────────

def _ask(project, card: str, question: str, *, requester: str = "") -> str:
    from beeverforge.product import action_sessions

    return action_sessions.open_session(project, ticket=_tracker(project).get_ticket(card),
                                        to_person=[question], requester=requester,
                                        marker=f"m-{card}", asked_at=PARKED_AT)


def test_a_parked_card_and_the_conversation_about_it_are_one_item_with_its_thread(deployment):
    card = _card(deployment, "Export the report")
    thread = _ask(deployment, card, "Monthly or weekly?")
    [item] = _of(deployment, _job(card, note="needs an answer")).items
    assert item.thread == thread and item.group == YOU and item.why == "Monthly or weekly?"
    # …and the conversation alone, when no job is behind it any more
    [item] = _of(deployment).items
    assert (item.key, item.thread, item.source) == (f"card:{card}", thread, "asked")
    assert item.holds == (), "a card does not wait behind itself"


def test_a_question_put_to_somebody_else_is_said_and_its_words_are_not(deployment):
    card = _card(deployment, "Export the report")
    _ask(deployment, card, "Is the margin 12%?", requester="ana")
    [item] = _of(deployment, by=_actor("somebody")).items
    assert item.group == OTHERS and item.who == "ana" and item.thread == ""
    assert "12%" not in str(item)
    [hers] = _of(deployment, by=_actor("ana")).items
    assert hers.group == YOU and hers.thread and "12%" in hers.why


def test_the_parts_that_never_became_cards_are_one_item_with_every_card_behind_them(deployment):
    from beeverforge.product import unfiled

    unfiled.record(deployment, 7, [
        SimpleNamespace(ok=False, detail="“Price table” was not filed.", front="Price table",
                        because="it names no test"),
        SimpleNamespace(ok=False, detail="“Rates” was not filed.", front="Rates", because="")])
    waits = [_card(deployment, f"Screen {n}", on_title="Price table", requirement=7)
             for n in range(3)]
    then = _card(deployment, "Menu", waits=(waits[0],))
    [item] = _of(deployment).items
    assert (item.key, item.requirement, item.source) == ("unfiled:7", "7", "unfiled")
    assert item.what.startswith("2 parts of requirement 7")
    assert item.why == "Missing: Price table; Rates."
    assert sorted(item.holds) == sorted([*waits, then])
    act = _acts(item)["product_break_down"]
    assert act["params"] == {"project": "acme", "number": 7, "yes": True} and act["confirm"]


def test_what_holds_the_most_comes_first(deployment):
    alone, wide = _card(deployment, "Alone"), _card(deployment, "Wide")
    for n in range(2):
        _card(deployment, f"Behind {n}", waits=(wide,))
    _ask(deployment, alone, "Alone?")
    _ask(deployment, wide, "Wide?")
    assert [i.card for i in _of(deployment).items] == [wide, alone]
    # …and a lane that is held before any of them
    held = _card(deployment, "Held")
    assert [i.card for i in _of(deployment, _job(held)).items] == [held, wide, alone]


# ── what could not be read ─────────────────────────────────────────────────────────────────────

def test_nothing_is_blocked_is_said_only_when_everything_was_read(deployment, monkeypatch):
    found = _of(deployment)
    assert found.nothing and blockers.said(found, language="en") == "Nothing is blocked."
    found = blockers.of(deployment, jobs=None, language="en", by=_actor())
    assert found.unread == ["jobs"] and not found.nothing
    text = blockers.said(found, language="en")
    assert "Nothing is blocked" not in text and "engine could not be asked" in text


def test_one_source_that_fails_never_hides_another(deployment, monkeypatch):
    from beeverforge.memory import store
    from beeverforge.product import board

    card = _card(deployment, "Export the report")

    def down(*_a, **_k):
        raise OSError("no store")

    monkeypatch.setattr(store, "read", down)
    monkeypatch.setattr(board, "read_board", lambda *_a, **_k: ([], "the board did not answer"))
    found = _of(deployment, _job(card))
    assert [i.card for i in found.items] == [card]
    assert sorted(found.unread) == ["board", "ledger"]
    assert "Nothing is blocked" not in blockers.said(found, language="en")


# ── the row ────────────────────────────────────────────────────────────────────────────────────

def test_the_row_answers_the_whole_list_to_a_person_with_product_access_only(
        deployment, monkeypatch):
    from beeverforge import actions
    from beeverforge.product import parked

    card = _card(deployment, "Export the report")
    monkeypatch.setattr(parked, "_jobs", lambda: [_job(card)])
    monkeypatch.setattr(blockers, "unreadable", lambda _project: {})
    out = asyncio.run(actions.perform("product_blockers", by=_actor(), project="acme"))
    assert out.ok, out.message
    assert set(out.data) >= {"items", "unread", "unread_said", "counts"}
    assert [i["card"] for i in out.data["items"]] == [card]
    assert out.data["counts"]["you"] == 1 and "1 for you" in out.message


def test_the_sentences_exist_in_every_language_with_the_same_places():
    import re

    def shape(table):
        return {k: shape(v) if isinstance(v, dict) else sorted(set(re.findall(r"{\w+}", v)))
                for k, v in table.items()}

    assert shape(SAID["en"]) == shape(SAID["pt-BR"])
