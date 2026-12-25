"""The role's tools over what a person says about themselves, their word on a delivery, and the
product's search (#1276, ADR-0061).

`remember` keeps a fact on the person's own card, from their own conversation and on their words;
`answer_open_question` takes their word on a delivery, the second yes, closing the question the
factory asked, only on words that plainly say it works or that it does not; `search` reads the product's index and says when it could
not run by meaning. No model is asked: a search is stood in for, a delivery is answered in words the
lexical reading settles.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from beeverforge.memory import people
from beeverforge.product.index import search as index_search
from beeverforge.roles import own_work
from tests.a_product_session import ADMIN, OUTSIDER, git_bed, session  # noqa: F401

PRIVATE = "person:ana"


def _delivered(session, requirement: int = 1, *, where: str = "room") -> None:
    """The factory asked, when the requirement was delivered: did it work?"""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, open_loop
    from beeverforge.product.followup import OWNER

    row = open_loop(ACCEPTANCE, str(requirement), owner=OWNER, ts="2026-12-18T10:00:00+00:00",
                    about=where, context={"asked_by": ADMIN, "conversation": where})
    assert loop_store.write(session.project.name, [row])


def _answered(session, desk, *, works: bool, words: str = ""):
    """The delivery the platform asked about, answered by its id; None when nothing is asked."""
    from beeverforge.roles import open_questions

    asked = [x for x in open_questions.open_now(desk).items if x.kind == "delivery"]
    return session.call(desk, "answer_open_question", id=asked[0].id if asked else "Q-none",
                        answer="yes" if works else "no")


# ── remember ────────────────────────────────────────────────────────────────────────────────────

def test_what_a_person_tells_about_themselves_is_kept_on_their_own_card(session):
    session.wrote("please always answer me in Portuguese, short", conversation=PRIVATE)
    desk = session.desk(conversation=PRIVATE)
    text, refused = session.call(desk, "remember", fact="Wants answers in Portuguese, short.")
    assert not refused and "Kept on their card as a preference" in text
    assert [(a.act, a.written) for a in desk.acts()] == [("noted", True)]
    # THEY READ WHAT WAS KEPT, word for word, and whose card it is on: theirs to correct
    from beeverforge.roles.door_says import did

    assert did(desk.acts()[0], "en") == (
        "It was kept on your card: “Wants answers in Portuguese, short.”.")
    card = people.card_of(session.project, people.person_digest(PRIVATE, ADMIN))
    assert [(e.kind, e.text) for e in card] == [("preference", "Wants answers in Portuguese, short.")]
    assert card[0].origin_kind == people.PRIVATE and card[0].by == ADMIN


def test_said_in_a_room_nothing_is_kept_on_a_card(session):
    session.wrote("please always answer me in Portuguese")
    text, refused = session.call(session.desk(), "remember", fact="Wants Portuguese.")
    assert refused and "Do not say it was remembered" in text
    assert people.live(session.project, scope=people.PERSON) == []


def test_nothing_is_kept_of_a_person_who_wrote_nothing(session):
    """In a turn of the factory's own there is nobody whose word it would be."""
    text, refused = session.call(session.desk(conversation=PRIVATE), "remember",
                                 fact="Wants Portuguese.")
    assert refused and "no message here to answer" in text
    assert people.live(session.project, scope=people.PERSON) == []


def test_the_same_fact_twice_is_not_said_to_be_newly_kept(session):
    session.wrote("call me Ana, not Ms Silva", conversation=PRIVATE)
    given = {"fact": "Prefers to be called Ana."}
    session.call(session.desk(conversation=PRIVATE, turn="a"), "remember", **given)
    text, refused = session.call(session.desk(conversation=PRIVATE, turn="b"), "remember",
                                 **given)
    assert not refused and text.startswith("Nothing new was kept")


# ── their word on a delivery ────────────────────────────────────────────────────────────────────────

def test_a_person_who_says_it_works_closes_the_question_the_factory_asked(session):
    _delivered(session)
    session.wrote("funcionou, obrigada")
    desk = session.desk()
    text, refused = _answered(session, desk, works=True, words="funcionou")
    assert not refused and "REQ-0001 is closed as working" in text
    assert [(a.act, a.on, a.written) for a in desk.acts()] == [("acceptance", "REQ-0001", True)]
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, waiting

    assert [x for x in waiting(loop_store.read(session.project.name), owner="product")
            if x.kind == ACCEPTANCE] == []








def test_a_delivery_nobody_is_waiting_on_is_not_closed(session):
    session.wrote("funcionou")
    text, refused = _answered(session, session.desk(), works=True, words="funcionou")
    assert refused and "No question Q-none is open for ana" in text
    assert "No open question for them." in text


def test_a_delivery_asked_in_somebody_elses_private_conversation_is_not_answered_here(session):
    _delivered(session, where="person:bruno")
    session.wrote("funcionou")
    text, refused = _answered(session, session.desk(), works=True, words="funcionou")
    assert refused and "No open question for them." in text


def test_the_word_on_a_delivery_is_looked_for_in_what_they_wrote(session):
    _delivered(session)
    session.wrote("funcionou", person=OUTSIDER)
    text, refused = _answered(session, session.desk(), works=True)
    assert refused and "no message here to answer" in text


# ── search ──────────────────────────────────────────────────────────────────────────────────────

def _hit(**more) -> index_search.Hit:
    base = dict(id="d1", grp="g", kind="document", source="context", title="Closing pack",
                text="The pack is a CSV\nwith every line.", date="2026-12-01", date_from="",
                origin="x", audience="internal", status="live", locator="documents/pack.md")
    return index_search.Hit(**{**base, **more})


def _found(hits, degraded=""):
    return index_search.Found(query=index_search.Query(text="pack"), hits=hits, degraded=degraded)


def test_a_search_lists_what_the_index_found_and_says_when_it_ran_without_meaning(session,
                                                                                  monkeypatch):
    monkeypatch.setattr("beeverforge.product.index.retrieval.search_knowledge",
                        lambda project, *, text, limit: _found([_hit()], "meaning not searched"))
    text, refused = session.call(session.desk(), "search", text="pack")
    assert not refused
    assert "- [document] Closing pack (documents/pack.md) 2026-12-01" in text
    assert "The pack is a CSV with every line." in text and "Note: meaning not searched" in text


def test_a_search_that_finds_nothing_says_it_and_never_that_the_product_holds_nothing_when_off(
        session, monkeypatch):
    monkeypatch.setattr("beeverforge.product.index.retrieval.search_knowledge",
                        lambda project, *, text, limit: _found([], "the search is turned off"))
    text, refused = session.call(session.desk(), "search", text="pack")
    assert not refused and text.startswith(
        "Nothing found in the documents, the requirements and the cards.\n\nNote: the search is turned "
        "off.")




def test_a_search_with_no_words_is_refused(session):
    text, refused = session.call(session.desk(), "search", text="  ")
    assert refused and "Say what to look for" in text


def test_a_person_who_asks_what_is_kept_about_them_is_shown_all_of_it(session):
    """The newest forty were listed, and nothing said that there were more."""
    session.wrote("what do you keep about me?", conversation=PRIVATE)
    me = people.person_digest(PRIVATE, ADMIN)
    told = [f"Prefers the report number {n}." for n in range(45)]
    for fact in told:
        assert own_work.keep_on_their_card(session.project, fact, "preference", ADMIN, PRIVATE)
    assert len(people.card_of(session.project, me)) == len(told)
    text, refused = session.call(session.desk(conversation=PRIVATE), "forget_kept")
    assert not refused and [fact for fact in told if fact not in text] == []
