"""What changes is changed (the demanding person's 83 messages): a fact that changes is kept anew
and the old one is history; a yes with a change writes the text as it now stands; a card comes out
of the queue; what there is is counted whole."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

from beeverforge.product.module import ProductModule
from beeverforge.roles import waiting
from tests.a_product_session import ADMIN, ROOM, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import TERMS


def _domain(session):
    return session.desk(turn="x").module(fresh=True).context(refresh=True).domain


def test_a_fact_that_changes_is_in_force_at_once_and_the_old_one_is_history(session):
    session.wrote("maintenance notices go 48 hours ahead")
    one = session.desk(turn="f1")
    text, refused = session.call(one, "remember", kind="business", term="Notice lead time",
                                 fact="Notices are published 48 hours in advance.")
    assert not refused, text
    session.wrote("no, 72 hours now, the board changed it")
    two = session.desk(turn="f2")
    text, refused = session.call(two, "remember", kind="business", term="Notice lead time",
                                 fact="Notices are published 72 hours in advance.")
    assert not refused and "NOT DONE" not in text, text
    facts = [f for f in _domain(session).live() if f.term == "Notice lead time"]
    assert len(facts) == 1
    assert facts[0].body.startswith("Notices are published 72 hours")
    assert "48 hours" in facts[0].body.split("\n", 1)[1], "the old one stays, as history"


def test_a_yes_with_a_change_writes_the_text_as_it_now_stands_and_the_proposal_is_done(session):
    session.wrote("I need the pack")
    desk = session.desk(turn="p1")
    text, refused = session.call(desk, "propose_requirement", **TERMS)
    assert not refused, text
    one = waiting.waiting(session.project, ADMIN, desk.conversation)[0]["id"]
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    session.wrote("yes, but add the weekly email too")
    later = session.desk(turn="p2")
    changed = {**TERMS, "must_be_true": [*TERMS["must_be_true"], "a weekly email goes out"]}
    text, refused = session.call(later, "write_requirement", **changed, instead_of=one)
    assert not refused, text
    assert waiting.get(session.project, one)["state"] == waiting.DONE
    corpus = ProductModule(session.project).context(refresh=True).corpus
    written = [r for r in corpus.requirements if r.title == TERMS["title"]]
    assert len(written) == 1 and written[0].status == "accepted"
    assert "a weekly email goes out" in written[0].body


def test_a_decision_that_changes_what_must_be_true_changes_the_criteria(session):
    session.wrote("pack")
    desk = session.desk(turn="w1")
    session.call(desk, "write_requirement", **TERMS, build=False)
    corpus = ProductModule(session.project).context(refresh=True).corpus
    number = next(r.number for r in corpus.requirements if r.title == TERMS["title"])
    session.wrote("the column is not needed now")
    later = session.desk(turn="w2")
    session.call(later, "read_requirement", number=number)
    text, refused = session.call(later, "record_decision", requirement_number=number,
                                 decision="The column is out.", must_be_true=["only this holds"])
    assert not refused, text
    body = ProductModule(session.project).context(refresh=True).corpus.by_number(number).body
    section = body.split("## What must be true", 1)[1].split("##", 1)[0]
    assert "only this holds" in section and TERMS["must_be_true"][0] not in section
    assert TERMS["must_be_true"][0] in body.split("## Decision", 1)[-1], "the old wording is kept"


def test_a_card_comes_out_of_the_queue_back_to_the_backlog(session):
    from beeverforge.roles import product_tools

    made = ProductModule(session.project, via="api").file_ticket(
        title="Export: VAT", described="x", reported_by=ADMIN,
        card="## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n")
    ref = str(made.ref).lstrip("#")
    session.wrote("start it")
    desk = session.desk(turn="q1")
    text, refused = session.call(desk, "start_work", cards=[ref])
    assert not refused, text
    session.wrote("it leaves the queue, for January")
    later = session.desk(turn="q2")
    text, refused = session.call(later, "unqueue", cards=[ref])
    assert not refused and "backlog" in text, text
    assert product_tools is not None
    card = next(t for t in session.board() if str(t.number) == ref)
    assert "back" in str(card.column).lower() or "backlog" in str(card.column).lower()


def test_the_overview_counts_what_there_is_and_lists_it_all(session):
    session.wrote("pack")
    session.call(session.desk(turn="w1"), "write_requirement", **TERMS, build=False)
    text, refused = session.call(session.desk(turn="o1"), "overview")
    assert not refused and "# Requirements: 2 in all, every one listed" in text, text


def test_a_never_built_requirement_withdrawn_only_by_decision_reads_that_decision(session):
    session.wrote("pack")
    session.call(session.desk(turn="w1"), "write_requirement", **TERMS, build=False)
    made = ProductModule(session.project, via="api").file_ticket(
        title="Pack: step one", described="x", reported_by=ADMIN,
        card="## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n\n## Source\n\nREQ-0002\n")
    ref = str(made.ref).lstrip("#")
    session.wrote("close it")
    text, refused = session.call(session.desk(turn="c1"), "close_card", number=ref,
                                 why="not needed after all")
    assert not refused, text
    session.wrote("decide")
    text, refused = session.call(session.desk(turn="d1"), "record_decision", requirement_number=2,
                                 decision="This requirement is withdrawn.")
    assert not refused, text
    text, refused = session.call(session.desk(turn="o2"), "overview")
    assert not refused and "ALL ITS CARDS CLOSED AS NOT PLANNED" in text, text
    assert "its newest decision" in text and "This requirement is withdrawn." in text, text


def test_find_do_done_also_reads_a_never_built_requirements_newest_decision(session):
    """Not blocking, delta reading 4 (705abcb1a): `find do: done` named the never-built
    requirement with no decision, from the same list `overview` already mends (one place)."""
    from beeverforge.memory import transcript

    session.wrote("pack")
    session.call(session.desk(turn="w1"), "write_requirement", **TERMS, build=False)
    made = ProductModule(session.project, via="api").file_ticket(
        title="Pack: step one", described="x", reported_by=ADMIN,
        card="## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n\n## Source\n\nREQ-0002\n")
    ref = str(made.ref).lstrip("#")
    session.wrote("close it")
    text, refused = session.call(session.desk(turn="c1"), "close_card", number=ref,
                                 why="not needed after all")
    assert not refused, text
    session.wrote("decide")
    text, refused = session.call(session.desk(turn="d1"), "record_decision", requirement_number=2,
                                 decision="This requirement is withdrawn.")
    assert not refused, text
    transcript.record(session.project, thread=ROOM, role="agent", text="Done.", actor="",
                      at=session.tick().isoformat(),
                      performed=[{"act": "agreed", "card": "REQ-0002", "written": True,
                                 "said": "x"}])
    text, refused = session.call(session.desk(turn="s1"), "what_was_done", since="2000-01-01")
    assert not refused and "its newest decision" in text, text
    assert "This requirement is withdrawn." in text, text




# ── what is told in confidence, and taking back what was kept ───────────────────────────────────

def test_what_is_told_in_confidence_is_kept_on_the_card_and_goes_to_nobody_else(session):
    from beeverforge.memory import people
    from beeverforge.product import confidence

    secret = "The Cedar room closes for works from March"
    session.wrote("only for you, tell nobody", person="bruno", conversation="person:bruno")
    desk = session.desk(turn="c1", person="bruno", conversation="person:bruno")
    text, refused = session.call(desk, "remember", kind="confidence", fact=secret)
    assert not refused and "TOLD IN CONFIDENCE" in text, text
    assert not [f for f in _domain(session).live() if "Cedar" in f.body], "never in the record"
    kept = [e for e in people.state(session.project).entries.values() if e.text == secret]
    assert len(kept) == 1 and kept[0].kind == "confidence" and kept[0].scope == people.PERSON

    def told(thread, user):
        m = confidence.of_the_turn(session.project, thread=thread, user=user, message="Cedar room")
        return " ".join([m.person_block, m.product_block, m.held_block])

    assert secret in told("person:bruno", "bruno")
    assert secret not in told("room:abc", "bruno"), "not in a room, though he speaks there"
    assert secret not in told("person:carla", "carla"), "not to a colleague"
    assert "Cedar" not in told("room:abc", "carla")
    found, _ = session.call(session.desk(turn="s1", person="carla", conversation="person:carla"),
                            "search_conversations", text="Cedar room")
    assert "works from March" not in found


def test_what_was_kept_is_taken_back_from_the_card_and_from_the_record(session):
    from beeverforge.memory import people

    session.wrote("remember", person="bruno", conversation="person:bruno")
    desk = session.desk(turn="k1", person="bruno", conversation="person:bruno")
    session.call(desk, "remember", kind="preference", fact="prefers short answers")
    listed, _ = session.call(session.desk(turn="k2", person="bruno", conversation="person:bruno"),
                             "forget_kept")
    entry = next(e for e in people.state(session.project).entries.values())
    assert entry.id in listed
    text, refused = session.call(session.desk(turn="k3", person="bruno",
                                              conversation="person:bruno"),
                                 "forget_kept", entry=entry.id)
    assert not refused and "Taken off" in text
    assert not people.state(session.project).entries
    session.wrote("a fact")
    session.call(session.desk(turn="f1"), "remember", kind="business", term="Closing hour",
                 fact="The office closes at 18h.")
    assert any(f.term == "Closing hour" for f in _domain(session).live())
    text, refused = session.call(session.desk(turn="f2"), "forget_kept", term="Closing hour")
    assert not refused and "taken out" in text, text
    assert not any(f.term == "Closing hour" for f in _domain(session).facts)


def test_a_forgotten_entry_is_named_by_itself_not_by_their_whole_card(session):
    from beeverforge.memory import people
    from beeverforge.roles.product_tools import forget_kept

    session.wrote("remember", person="bruno", conversation="person:bruno")
    session.call(session.desk(turn="k1", person="bruno", conversation="person:bruno"),
                 "remember", kind="preference", fact="prefers short answers")
    entry = next(iter(people.state(session.project).entries.values()))
    done = forget_kept(session.desk(turn="k2", person="bruno", conversation="person:bruno"),
                       entry=entry.id)
    assert done.acts[0].on == entry.text, done.acts
    assert done.acts[0].on != "their card"


def test_a_search_that_finds_nothing_lists_the_facts_on_record_and_the_language(session):
    session.wrote("a fact")
    session.call(session.desk(turn="f1"), "remember", kind="business", term="Limpeza das salas",
                 fact="A limpeza das salas é às 20h.")
    text, refused = session.call(session.desk(turn="s1", conversation="person:ana",
                                              person="ana"), "search", text="cleaning schedule zzq")
    assert not refused and "Limpeza das salas: A limpeza das salas é às 20h." in text, text
    assert "kept in that language" in text


def test_a_search_that_finds_something_still_lists_the_facts_touching_it_first(session, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.product.index import retrieval

    session.wrote("facts")
    session.call(session.desk(turn="f1"), "remember", kind="business", term="Coffee",
                 fact="Pede-se até às 19h.")
    session.call(session.desk(turn="f2"), "remember", kind="business", term="South desk",
                 fact="Fecha às 22h.")
    hit = SimpleNamespace(kind="doc", title="t", locator="", text="a document", date="2026-12-20")
    monkeypatch.setattr(retrieval, "search_knowledge",
                        lambda *a, **k: SimpleNamespace(hits=[hit], degraded=""))
    text, refused = session.call(session.desk(turn="s1"), "search", text="south desk closes")
    assert not refused and "South desk: Fecha" in text and "Coffee: Pede-se" in text, text
    assert text.index("South desk") < text.index("Coffee")


def test_a_requirement_just_written_is_found_with_no_scheduled_pass_in_between(session):
    session.wrote("go")
    session.call(session.desk(turn="w1"), "write_requirement", **TERMS, build=False)
    text, refused = session.call(session.desk(turn="s1"), "search", text=TERMS["title"])
    assert not refused and TERMS["title"] in text, text


def test_the_index_is_never_nudged_under_the_semaphore_and_a_failure_is_never_raised(monkeypatch):
    from beeverforge.product import semaphore
    from beeverforge.product.index import retrieval

    calls = []
    monkeypatch.setattr(retrieval, "refresh", lambda *a, **k: calls.append(1))
    monkeypatch.setattr(semaphore, "held_here", lambda *_: True)
    retrieval.refresh_if_idle(object())
    assert not calls, "held while the semaphore is held"

    monkeypatch.setattr(semaphore, "held_here", lambda *_: False)
    monkeypatch.setattr(retrieval, "refresh", lambda *a, **k: (_ for _ in ()).throw(RuntimeError))
    retrieval.refresh_if_idle(object())  # does not raise


def test_a_card_the_index_alone_still_calls_open_is_never_said_open_from_its_old_word(session,
                                                                                       monkeypatch):
    from types import SimpleNamespace

    from beeverforge.product.index import retrieval
    from beeverforge.roles.product_memory_tools import already_on_record

    hit = SimpleNamespace(kind="card", title="#999 — Ghost card request", text="", date="2026-01-01",
                          status="", successors=(), number=None, source="#999",
                          origin="the board — open, in Backlog")
    monkeypatch.setattr(retrieval, "enabled", lambda: True)
    monkeypatch.setattr(retrieval, "refresh", lambda *a, **k: None)
    monkeypatch.setattr(retrieval, "done_before", lambda *a, **k: SimpleNamespace(hits=[hit]))
    text = already_on_record(session.desk(turn="x1"), "ghost card request")
    assert "#999" in text and "not on the board now" in text, text
    assert "open" not in text.lower(), text


def test_a_requirement_withdrawn_after_never_built_is_not_offered_to_build_again(session,
                                                                                  monkeypatch):
    from beeverforge.memory import transcript
    from beeverforge.roles import product_tools

    session.wrote("go")
    session.call(session.desk(turn="w1"), "write_requirement", **TERMS, build=False)
    number = session.desk(turn="r").module().context(refresh=True).corpus.requirements[-1].number
    session.call(session.desk(turn="d1"), "withdraw_requirement", number=number, why="not needed")
    transcript.record(session.project, thread=ROOM, role="agent", text="Done.", actor="",
                      at=session.tick().isoformat(),
                      performed=[{"act": "agreed", "card": f"REQ-{number:04d}", "written": True,
                                 "said": "x"}])
    monkeypatch.setattr(product_tools, "never_built", lambda rows: {number})
    text, refused = session.call(session.desk(turn="s1"), "what_was_done", since="2000-01-01")
    assert not refused and f"REQ-{number:04d} (dropped)" in text, text


def test_a_requirement_whose_every_card_was_closed_as_not_planned_is_never_built():
    from types import SimpleNamespace

    from beeverforge.roles.product_tools import _card_line, never_built

    def card(number, reason, state="closed"):
        return SimpleNamespace(number=number, state=state, state_reason=reason, column="Done",
                               title="t", body="## Source\n\nREQ-0007\n")

    assert "CLOSED UNBUILT" in _card_line(card("1", "not_planned"))
    assert "CLOSED UNBUILT" not in _card_line(card("2", "completed"))
    rows = [card("1", "not_planned"), card("2", "not_planned")]
    assert never_built(rows) == {7}
    assert never_built([*rows, card("3", "completed")]) == set()


def test_the_cards_of_one_order_are_asked_of_the_tech_lead_side_by_side_and_answered_in_order(
        monkeypatch):
    import threading
    import time
    from types import SimpleNamespace

    from beeverforge.product import queueing

    seen, gate = [], threading.Barrier(3, timeout=5)

    def ask(row, project, card, **where):
        gate.wait()          # three asks must be in flight together, or this never opens
        seen.append(card)
        time.sleep(0.01 * (3 - int(card)))
        return {"ok": card != "2", "outcome": "queued", "said": f"no {card}"}

    monkeypatch.setattr(queueing, "_ask", ask)
    out = queueing.queue_each(SimpleNamespace(name="p"), ["1", "2", "3"], by="ana",
                              language="en")
    assert [o.ref for o in out] == ["1", "2", "3"] and [o.queued for o in out] == [True, False, True]
    assert sorted(seen) == ["1", "2", "3"]


def test_a_conversation_in_which_something_was_told_in_confidence_teaches_nobody(session):
    from beeverforge.memory import people
    from beeverforge.product.index.items import conversation_digest

    session.wrote("tell nobody", person="bruno", conversation="person:bruno")
    desk = session.desk(turn="c1", person="bruno", conversation="person:bruno")
    assert not people.confided_in(session.project)
    session.call(desk, "remember", kind="confidence", fact="The mobile app is discontinued")
    assert conversation_digest("person:bruno") in people.confided_in(session.project)


def test_what_the_role_could_not_be_asked_to_tell_is_kept_and_handed_with_the_next_message(
        session, monkeypatch):
    from beeverforge.roles import news, places

    monkeypatch.setattr(news, "_written", lambda *a, **k: None)
    facts = news.Facts(kind="ready", asked="the pack is ready", cards=["#4 Pack"], needs="",
                       questions=["which colour?"])
    assert news.write(session.project, conversation="person:ana", event_id="e1", facts=facts) == ""
    told = news.untold(places.home(session.project, "person:ana"))
    assert "the pack is ready" in told and "which colour?" in told and "NOT told" in told


def test_a_write_in_place_of_a_proposal_that_was_not_heard_yet_is_refused(session):
    from tests.test_the_product_roles_tools_refuse_before_they_write import TERMS

    session.wrote("pack")
    desk = session.desk(turn="p1")
    session.call(desk, "propose_requirement", **TERMS)
    one = waiting.waiting(session.project, ADMIN, desk.conversation)[0]["id"]
    text, refused = session.call(desk, "write_requirement", **TERMS, instead_of=one)
    assert refused and "Nothing was written in place of" in text, text
