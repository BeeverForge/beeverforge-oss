"""What the product role is handed is the state read now, and the platform's own sentences are
facts for the role (record 0068): the role tells them in its words, or nothing is said."""
# ruff: noqa: F811 — fixtures imported by name
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import events
from beeverforge.roles import news, pickup_held
from beeverforge.roles.pickup_held import Held
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ORDER,
    _its_activity,
    _run_order,
    _the_start_check_is_ready,
    card,
    world,
    writes,
)


def _handed_to_the_role(world, monkeypatch, held) -> str:
    monkeypatch.setattr(pickup_held, "of", lambda project: held)
    world.product.plans.append("Ready.")
    world.run(writes(card()), build=True)
    return world.product.runs[0].message


def test_the_news_is_handed_where_the_cards_stand_and_that_pickup_is_held(world, monkeypatch):
    said = _handed_to_the_role(world, monkeypatch,
                               Held("the poller is paused (until the Features close)", ""))
    assert "is in the queue, place 1 of 1" in said
    assert "PICKUP IS HELD" in said and "poller is paused" in said
    assert "started by itself" not in said and "they started" not in said


def test_the_news_does_not_say_that_held_pickup_is_not_when_nothing_holds_it(world, monkeypatch):
    said = _handed_to_the_role(world, monkeypatch, None)
    assert "is in the queue, place 1 of 1" in said and "PICKUP IS HELD" not in said
    assert "what stands in the queue has not begun" in said


def test_a_hand_over_that_wrote_no_card_is_a_fact_for_the_role(world):
    order = {**ORDER, "id": "n1", "actor": ADMIN}
    world.product.plans.append("Nothing was needed there.")
    _run_order(world, lambda _turn, call: call("no_card_for", because="no card is needed")
               and "Done.", order=order)
    assert world.told == [(world.told[0][0], "Nothing was needed there.")]
    assert "wrote no card" in world.product.runs[0].message
    assert "analisou" not in world.told[0][1]


def test_when_the_role_cannot_tell_a_hand_over_nothing_is_said(world):
    from beeverforge.contracts.run import AgentRunResult

    world.product.plans.append(AgentRunResult(ok=False, summary="limit", raw_output=""))
    _run_order(world, lambda _turn, call: call("no_card_for", because="no card is needed")
               and "Done.", order={**ORDER, "id": "n2", "actor": ADMIN})
    assert world.told == []


@pytest.fixture()
def told(monkeypatch):
    said = []
    monkeypatch.setattr(events, "_tell", lambda project, *, id, conversation, text, asks="": (
        said.append(text), True)[1])
    return said


def _the_role_says(monkeypatch, text: str) -> list:
    handed = []

    def write(project, *, conversation, event_id, facts):
        handed.append(facts)
        return text

    monkeypatch.setattr(news, "write", write)
    return handed


def test_a_document_read_is_a_fact_the_role_tells_in_its_words(world, told, monkeypatch):
    handed = _the_role_says(monkeypatch, "Já li o documento novo.")
    assert events.document_ingested(world.project, name="docs/policy.md", key="d1")
    assert told == ["Já li o documento novo."]
    assert handed[0].kind == "event" and "policy.md" in handed[0].asked


def test_a_document_read_is_never_told_by_the_platform_when_the_role_is_silent(
        world, told, monkeypatch):
    _the_role_says(monkeypatch, "")
    assert not events.document_ingested(world.project, name="docs/policy.md", key="d2")
    assert told == []
    # …and it is kept as handed, so it is not handed again
    assert not events.document_ingested(world.project, name="docs/policy.md", key="d2")


def test_a_card_that_left_the_list_is_a_fact_the_role_tells(world, told, monkeypatch):
    handed = _the_role_says(monkeypatch, "O 117 já não vai ser feito.")
    events.card_moved(world.project, card="117", notice="will_not_be_built", event_id="e1")
    assert told == ["O 117 já não vai ser feito."]
    assert "117" in handed[0].asked and not handed[0].owed


@pytest.mark.parametrize("notice", ["pass_ready", "pass_unchanged"])
def test_the_end_of_a_pass_somebody_asked_for_is_owed_to_them(world, told, monkeypatch, notice):
    handed = _the_role_says(monkeypatch, "Feito: a mais nova vem primeiro.")
    assert events.card_moved(world.project, card="117", notice=notice, event_id="p1",
                             pass_number=1, instruction="a mais nova primeiro",
                             answer="Qual das duas?") == "told"
    assert told == ["Feito: a mais nova vem primeiro."] and handed[0].owed


def test_whoever_reads_the_queue_reads_what_holds_it_and_only_when_it_was_read(world, monkeypatch):
    """Asked what a card needed to go, the role had no way to see that building was off: it told the
    operators that the person wanted it switched on, which nobody had said. NOTHING IS
    SAID OF A HOLD THAT WAS NOT READ: "nothing holds pickup" was said with the poller paused and the
    engine silent. And the box's proof is not asked for here: it can take minutes."""
    from beeverforge import box_prove
    from beeverforge.floor import reading
    from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import existing

    existing(world, queued=True, n=1)
    session = world.session
    intake = {"known": True, "on": False, "note": "until the features close"}

    async def gathered(want=()):
        return SimpleNamespace(intake=intake)

    proofs = []

    monkeypatch.setattr(reading, "gather", gathered)
    monkeypatch.setattr(box_prove, "gate_reason", lambda *_a, **_k: proofs.append(1) or "")

    def read(tool: str) -> str:
        said, refused = session.call(session.desk(turn=tool), tool)
        assert not refused and "The queue now, in the order the cards start: #" in said, said
        return said

    for tool in ("overview", "order_of_work"):
        intake.update(known=True, on=False)
        assert "PICKUP IS HELD: the poller is paused (until the features close)." in read(tool)
        for known, on in ((True, True), (False, False)):        # …it runs, and it was not read
            intake.update(known=known, on=on)
            assert "pickup" not in read(tool).lower(), (tool, known)
    assert proofs == [], "the proof of the box was asked for in the middle of a conversation"


def test_the_queue_is_read_with_what_each_card_is_now(world):
    """`look` `do: queue` gave numbers alone, and the role named the cards by what it remembered:
    "the last 5 bookings", for a card that says 8 (the eleventh hard conversation, Z4)."""
    from beeverforge.adapters.board import build_board
    from beeverforge.product.module import ProductModule
    from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import existing

    queued, left, first = existing(world, n=3)
    assert build_board(world.project).set_column(issue=left, issue_url="", name="Backlog")
    ProductModule(world.project, via="api")._tracker().update_title(queued, "The last 8 titles")
    ProductModule(world.project, via="api")._tracker().update_body(
        queued, f"---\ndepends_on: ['#{first}']\n---\nx")
    session = world.session

    read, refused = session.call(session.desk(turn="q"), "order_of_work")

    assert read.index(f"\n- #{first}: ") < read.index(f"\n- #{queued}: "), "not as they start"
    assert not refused and read.count(f"\n- #{queued}: The last 8 titles") == 1, read
    assert f"#{left}:" not in read, "a card that is not in the queue was named in it"
    whole, _ = session.call(session.desk(turn="o"), "overview")
    assert whole.count("The last 8 titles") == 1, "the overview names it twice"


ASKED = "person:ana"


def _tries(project):
    """What puts a card's change in front of whoever asked, or the room, and where each says it."""
    url = "https://preview.example/117"
    return (
        (ASKED, url, lambda: events.ready_to_try(project, card="117", pr_url="p1",
                                                 preview_url=url)),
        (ASKED, "117", lambda: events.went_in(project, card="117", pr_url="p1")),
        (ASKED, url, lambda: events.to_try_at_the_stage(project, card="117", where=url, run="r")),
        (ASKED, url, lambda: events.preview_up(project, card="117", url=url)),
        (events.room_of(project), url, lambda: events.tried_it_right(project, card="117", run="r",
                                                                     where=url)),
    )


@pytest.fixture()
def asked_by_ana(monkeypatch):
    monkeypatch.setattr(events, "requester_conversation", lambda project, card, rows=None: ASKED)
    monkeypatch.setattr(events, "requester_of", lambda project, card, rows=None: (ASKED, "x"))
    monkeypatch.setattr(events, "_card_url", lambda project, card: "https://cards.example/117")


@pytest.mark.parametrize("which", range(5), ids=["ready", "merged", "staged", "preview", "tried"])
def test_a_change_to_try_is_a_fact_the_role_tells_once(world, told, asked_by_ana, monkeypatch,
                                                       which):
    handed = _the_role_says(monkeypatch, "Já podes ver.")
    where, address, happens = _tries(world.project)[which]
    happens()
    happens()
    assert told == ["Já podes ver."] and len(handed) == 1
    assert handed[0].kind == "event" and address in handed[0].asked


@pytest.mark.parametrize("which", range(5), ids=["ready", "merged", "staged", "preview", "tried"])
def test_a_change_to_try_is_kept_when_the_role_could_not_be_asked(world, told, asked_by_ana,
                                                                   monkeypatch, which):
    monkeypatch.setattr(news, "_written", lambda *a, **k: None)
    where, address, happens = _tries(world.project)[which]
    happens()
    assert told == []
    assert address in news.untold(world.project, where)


def test_the_room_is_not_said_to_know_what_the_role_did_not_tell_it(world, told, asked_by_ana,
                                                                    monkeypatch):
    """Their "it worked" is answered "I have told the room" only when the room was told."""
    _the_role_says(monkeypatch, "")
    for _ in range(2):
        assert events.tried_it_right(world.project, card="117", run="r").startswith("not said")
    assert told == []
