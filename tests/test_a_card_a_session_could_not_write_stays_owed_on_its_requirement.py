"""What a requirement asked for and got no card for is kept on it, and leaves with the card that
covers it (#1276, ADR-0061, `roles/owed.py`).

A card refused after the person's yes was said in one reply and written nowhere: the next day
nothing showed that a part of what they agreed to had no card. The other way round, a part an old
breakdown could not file stayed listed for ever once a session wrote it under a better title.

THE RECORD IS THE CLASSIC BREAKDOWN'S (`product/unfiled.py`), read here where a person reads it: the
requirement's row, the list of what waits, and the text the next writer of its cards is given.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import logging

import pytest

from beeverforge.product import blockers, unfiled
from beeverforge.product.authoring import WriteResult
from beeverforge.product.module import ProductModule
from beeverforge.roles import owed
from beeverforge.roles.tools import PARTS as tools_parts_tuple
from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401

AGREED = 1
LINES = {"title": "Closing pack: collect the ledger lines",
         "objective": "Finance gets every ledger line of the month in one place.",
         "criteria": [{"must": "collecting a month with 3 lines returns 3 lines", "proof": "test"}]}
CSV = {"title": "Closing pack: write the CSV",
       "objective": "Finance receives the collected lines as one CSV file.",
       "criteria": [{"must": "the CSV of 3 lines has 3 rows and a header", "proof": "test"}],
       "builds_on": [1]}
MAIL = {"title": "Closing pack: send it by mail",
        "objective": "Finance receives the pack on the first day of the month.",
        "criteria": [{"must": "the pack of March is sent on 1 April", "proof": "test"}]}
TERMS = {"title": "Monthly closing pack", "why": "Finance closes the month by hand today.",
         "must_be_true": ["closing the month produces one pack with every ledger line"]}


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _fails_on(monkeypatch, *titles: str, detail: str = "") -> None:
    """The board does not take these cards: it raises, or refuses with `detail`."""
    real = ProductModule._file_one

    def file_one(self, draft, *args, **kwargs):
        if draft.title in titles:
            if detail:
                return WriteResult(ok=False, detail=detail)
            raise RuntimeError("the tracker went away")
        return real(self, draft, *args, **kwargs)

    monkeypatch.setattr(ProductModule, "_file_one", file_one)


def _owed(session: Session, number: int = AGREED) -> dict[str, dict]:
    return {one["front"]: one for one in unfiled.left_out(session.project).get(number, [])}


def _became(session: Session, number: int = AGREED) -> dict[str, dict]:
    return {one["front"]: one for one in unfiled.outcomes(session.project).get(number, [])}


def _waits(session: Session) -> str:
    """The list of what waits, as the page and the role read it, of the parts with no card."""
    from beeverforge.actions.base import PRODUCT, Actor

    found = blockers.now(session.project, language="en", repositories={},
                         by=Actor(id=ADMIN, via="panel", scopes=frozenset({PRODUCT})))
    return "\n".join(f"{one.what} {one.why}" for one in found.items
                     if one.key.startswith("unfiled:"))


def _write(session: Session, *cards: dict, turn: str = "m1", **given) -> str:
    text, refused = session.call(session.desk(turn=turn), "write_cards", cards=list(cards),
                                 **{"requirement_number": AGREED, **given})
    assert not refused, text
    return text


# ── what was refused is owed ────────────────────────────────────────────────────────────────────

def test_a_card_that_could_not_be_written_is_owed_with_its_reason_where_the_requirement_is(
        session, monkeypatch):
    _fails_on(monkeypatch, CSV["title"], detail="the board is full")
    text = _write(session, LINES, CSV, MAIL)

    assert _owed(session) == {CSV["title"]: {"front": CSV["title"], "why": "the board is full"}}
    assert unfiled.open_fronts(session.project) == {
        AGREED: [f"NOT written: “{CSV['title']}”: the board is full."]}
    assert "“Closing pack: write the CSV”, of requirement 1, is not a card yet" in _waits(session)
    assert "the board is full" in _waits(session)
    assert ("STILL WITH NO CARD, and kept on REQ-0001 until one covers it: “Closing pack: write "
            "the CSV”.") in text
    read, _ = session.call(session.desk(turn="m2"), "read_requirement", number=AGREED)
    assert "## Its parts that still have no card" in read
    assert "- “Closing pack: write the CSV”: the board is full" in read


def test_a_card_nobody_gave_a_reason_for_and_the_one_built_on_it_each_say_theirs(session,
                                                                                monkeypatch):
    _fails_on(monkeypatch, LINES["title"])
    text = _write(session, LINES, CSV)
    assert {front: one["why"] for front, one in _owed(session).items()} == {
        LINES["title"]: "what keeps the product's records did not answer. Ask me for them again "
                        "in a few minutes.",
        CSV["title"]: f"it is built on “{LINES['title']}”, which was not written"}
    assert f"it is built on “{LINES['title']}”, which was not written" in text


def test_nothing_is_owed_when_every_card_was_written_and_nothing_is_said_of_it(session):
    text = _write(session, LINES, CSV)
    read, _ = session.call(session.desk(turn="m2"), "read_requirement", number=AGREED)
    assert _owed(session) == {} and "STILL WITH NO CARD" not in text
    assert "still have no card" not in read


def test_a_fault_that_could_not_be_filed_is_no_part_of_the_requirement_it_breaks(session,
                                                                                 monkeypatch):
    monkeypatch.setattr(ProductModule, "file_defect", lambda *a, **k: WriteResult(
        ok=False, detail="the board is full"))
    text = _write(session, MAIL, fault=True)
    assert "ONLY 0 OF 1" in text and _owed(session) == {}


def test_a_board_that_cannot_take_a_new_card_safely_leaves_every_one_owed(session, monkeypatch):
    monkeypatch.setattr(ProductModule, "_born_in_the_queue", lambda *a, **k: WriteResult(
        ok=False, detail="this board starts every new card"))
    text, refused = session.call(session.desk(), "write_cards", cards=[LINES, CSV],
                                 requirement_number=AGREED)
    assert refused and text.startswith("Nothing was written: this board starts every new card")
    assert {front: one["why"] for front, one in _owed(session).items()} == {
        LINES["title"]: "this board starts every new card",
        CSV["title"]: "this board starts every new card"}
    # …and a list that stands on no requirement is owed to none
    _text, refused = session.call(session.desk(turn="m2"), "write_cards", cards=[MAIL])
    assert refused and set(unfiled.left_out(session.project)) == {AGREED}


def test_a_record_that_does_not_take_it_costs_no_card_and_is_said_in_the_log(session, monkeypatch,
                                                                             caplog):
    monkeypatch.setattr(unfiled, "record", lambda *a, **k: (_ for _ in ()).throw(
        OSError("the disk is full")))
    _fails_on(monkeypatch, CSV["title"])
    with caplog.at_level(logging.ERROR):
        text = _write(session, LINES, CSV)
    assert "- #1 Closing pack: collect" in text and "STILL WITH NO CARD" not in text
    assert "BEEVERFORGE_ROLE_OWED_NOT_KEPT project=acme req=1" in caplog.text


# ── the cards that go with a proposal's yes ─────────────────────────────────────────────────────

def _the_role_writes_the_cards(session: Session) -> None:
    """`cards.author: product`: the proposal carries its cards, and the yes files them."""
    cards = session.project.cards.model_copy(update={"author": "product"})
    session.project = session.project.model_copy(update={"cards": cards})


def _proposed(session: Session, *cards: dict):
    _the_role_writes_the_cards(session)
    session.wrote("finance closes the month by hand, we need a closing pack")
    desk = session.desk(turn="m1")
    text, refused = session.call(desk, "propose_requirement", **TERMS, cards=list(cards))
    assert not refused, text
    return desk


def test_a_card_the_board_refused_after_the_yes_is_owed_on_the_requirement_just_agreed(
        session, monkeypatch):
    desk = _proposed(session, LINES, MAIL)
    _fails_on(monkeypatch, MAIL["title"], detail="the board is full")
    _after, did = session.yes(desk)
    assert did["outcome"] == "done", did
    assert _owed(session, 2) == {MAIL["title"]: {"front": MAIL["title"],
                                                "why": "the board is full"}}


def test_the_reason_is_in_the_products_language(session, monkeypatch):
    session.project = session.project.model_copy(update={"language": "pt-BR"})
    _the_role_writes_the_cards(session)
    session.wrote("o financeiro fecha o mês à mão, precisamos de um pacote de fecho")
    desk = session.desk(turn="m1")
    session.call(desk, "propose_requirement", **TERMS, cards=[LINES, CSV])
    _fails_on(monkeypatch, LINES["title"], detail="o quadro está cheio")
    _after, did = session.yes(desk, "sim")
    why = f"depende de “{LINES['title']}”, que não foi escrito"
    assert _owed(session, 2)[CSV["title"]]["why"] == why
    assert f"NÃO escrito: “{CSV['title']}”: {why}." in did["said"], did["said"]




def _breaks(*_a, **_k):
    raise AttributeError("'NoneType' object has no attribute 'by_number'")




def test_a_refusal_after_the_check_is_kept_once_as_the_writer_of_the_cards_said_it(session,
                                                                                  monkeypatch):
    desk = _proposed(session, LINES)
    monkeypatch.setattr(ProductModule, "_born_in_the_queue", lambda *a, **k: WriteResult(
        ok=False, detail="this board starts every new card"))
    session.yes(desk)
    assert _owed(session, 2) == {LINES["title"]: {
        "front": LINES["title"], "why": "this board starts every new card"}}


@pytest.mark.parametrize("refusal, position, said", [
    ("NOTHING was written:\n- card 1 “A”: no proof\n- card 12 “B”: too long", 1,
     "card 1 “A”: no proof"),
    ("NOTHING was written:\n- card 1 has no `title`\n- card 1, criterion 2: give `must`", 1,
     "card 1 has no `title` card 1, criterion 2: give `must`"),
    ("NOTHING was written:\n- card 2 “B”: too long", 1, ""),
    ("The board could not be read just now.", 1, "The board could not be read just now."),
    ("", 1, "")])
def test_each_card_is_owed_with_what_the_refusal_says_of_it(refusal, position, said):
    assert owed._said_of(refusal, position) == said


# ── and it leaves with the card that covers it ──────────────────────────────────────────────────

def _left_by_a_breakdown(session: Session, *titles: str, number: int = AGREED) -> None:
    unfiled.record(session.project, number, [WriteResult(
        ok=False, front=title, because="its proof was missing", found="criterion 1 has no proof",
        detail=f"“{title}” was not filed") for title in titles])


def test_a_part_written_again_under_its_own_title_leaves_the_list(session, monkeypatch):
    with monkeypatch.context() as broken:
        _fails_on(broken, CSV["title"], detail="the board is full")
        _write(session, LINES, CSV)
    assert list(_owed(session)) == [CSV["title"]]
    text = _write(session, {**CSV, "builds_on": []}, turn="m2")
    assert _owed(session) == {} and _waits(session) == "" and "STILL WITH NO CARD" not in text
    assert _became(session)[CSV["title"]]["outcome"] == "filed"


def test_a_part_the_session_writes_under_another_title_leaves_the_list(session):
    _left_by_a_breakdown(session, "Monthly file for the auditors", "Closing pack: send it by mail")
    assert "2 parts of requirement 1" in _waits(session)

    text = _write(session, {**LINES, "completes": "Monthly file for the auditors"})

    assert list(_owed(session)) == ["Closing pack: send it by mail"]
    assert "auditors" not in _waits(session) and "send it by mail" in _waits(session)
    assert _became(session)["Monthly file for the auditors"] | {"at": ""} == {
        "front": "Monthly file for the auditors", "at": "", "outcome": "filed", "ref": "#1"}
    # …and the other is as the breakdown left it, with its own cause and what was found
    assert _owed(session)["Closing pack: send it by mail"] == {
        "front": "Closing pack: send it by mail", "why": "its proof was missing",
        "found": "criterion 1 has no proof"}
    assert "until one covers it: “Closing pack: send it by mail”." in text


def test_the_writer_of_the_cards_is_told_how_to_say_which_part_one_is():
    for tool in tools_parts_tuple:
        cards = tool.takes["properties"].get("cards")
        if tool.name in ("write_cards", "propose_requirement"):
            assert "still missing" in cards["items"]["properties"]["completes"]["description"]


def test_the_part_said_in_other_words_is_that_part_and_words_of_none_take_nothing_off(session):
    _left_by_a_breakdown(session, "Monthly file for the external auditors")
    text = _write(session, {**LINES, "completes": "a discount for students"})
    assert list(_owed(session)) == ["Monthly file for the external auditors"]
    assert "until one covers it: “Monthly file for the external auditors”." in text

    _write(session, {**MAIL, "completes": "The monthly file the external auditors get"}, turn="m2")
    assert _owed(session) == {}


def test_a_card_that_only_resembles_a_part_is_taken_for_none(session):
    """The export of one kind of file is not the export of the other: merged by its words, a part
    would be built by nobody."""
    _left_by_a_breakdown(session, "Closing pack: write the PDF")
    text = _write(session, {**CSV, "builds_on": []})
    assert list(_owed(session)) == ["Closing pack: write the PDF"]
    assert "“Closing pack: write the PDF”. If a card you wrote is one of these" in text


def test_a_card_already_there_covers_the_part_it_is_said_to_and_is_not_written_twice(session):
    _left_by_a_breakdown(session, "Monthly file of the ledger lines for the auditors")
    _write(session, LINES)
    assert len(session.board()) == 1 and len(_owed(session)) == 1
    text = _write(session, {**LINES, "completes": "Monthly file of the ledger lines for the "
                                                  "auditors"}, turn="m2")
    assert "(it was already on the board)" in text and len(session.board()) == 1
    assert _owed(session) == {}
    [became] = _became(session).values()
    assert became["outcome"] == "covered" and became["ref"] == "#1"
    assert became["criterion"] == "collecting a month with 3 lines returns 3 lines"


def test_a_part_refused_again_stays_once_with_the_newer_cause(session, monkeypatch):
    _left_by_a_breakdown(session, "Monthly file for the auditors", "Another part")
    _fails_on(monkeypatch, LINES["title"], detail="the board is full")
    text = _write(session, {**LINES, "completes": "Monthly file for the auditors"})
    assert {front: one["why"] for front, one in _owed(session).items()} == {
        "Another part": "its proof was missing", "Monthly file for the auditors":
        "the board is full"}
    assert "“Monthly file for the auditors”; “Another part”" in text
    assert LINES["title"] not in text.partition("STILL WITH NO CARD")[2]


def test_the_cards_that_waited_for_the_part_by_its_name_wait_for_its_card(session):
    """The list of what waits names a part while a card waits for it, whatever the record says: a
    part written under another title was still "not a card yet" there."""
    from beeverforge.contracts.waiting import section

    _left_by_a_breakdown(session, "Monthly file for the auditors")
    _write(session, MAIL)
    tracker = session.desk().module(fresh=True)._tracker()
    tracker.update_body("1", tracker.get_ticket("1").raw + section("Monthly file for the auditors"))
    from beeverforge.product.board import forget_board

    forget_board()
    assert "Monthly file for the auditors" in _waits(session)
    _write(session, {**LINES, "completes": "Monthly file for the auditors"}, turn="m2")
    forget_board()
    assert _waits(session) == ""
    assert "## Waiting on" not in tracker.get_ticket("1").raw
    assert [str(x).lstrip("#") for x in tracker.get_ticket("1").depends_on] == ["2"]


# ── the record itself, for cards written apart from a breakdown ─────────────────────────────────

def _card(front: str, **how) -> WriteResult:
    return WriteResult(**{"ok": True, "ref": "#7", "front": front, **how})


def test_a_breakdown_that_ended_whole_is_answered_by_the_first_card_that_lands(session):
    """It names no part, so no card could ever carry its title."""
    unfiled.record(session.project, AGREED, [WriteResult(ok=False, detail="nothing held up")])
    unfiled.record(session.project, AGREED, [WriteResult(
        ok=False, front="A", detail="“A” was not filed")], whole=False)
    assert [one["front"] for one in unfiled.left_out(session.project)[AGREED]] == ["", "A"]
    unfiled.record(session.project, AGREED, [_card("B")], whole=False)
    assert list(_owed(session)) == ["A"]


def test_what_became_of_the_parts_before_is_kept_beside_the_new(session):
    _left_by_a_breakdown(session, "A", "B", "C")
    unfiled.record(session.project, AGREED, [_card("A")])       # …a breakdown: B and C unanswered
    unfiled.record(session.project, AGREED, [_card("B", ref="#8")], whole=False)
    assert {front: one["outcome"] for front, one in _became(session).items()} == {
        "A": "filed", "B": "filed", "C": "not_answered"}
    assert list(_owed(session)) == ["C"]


def test_the_cause_of_a_part_is_not_written_over_by_a_card_that_is_not_it(session):
    """Told "the last breakdown did not answer for it", a person no longer knows what refused it."""
    _left_by_a_breakdown(session, "A", "B")
    unfiled.record(session.project, AGREED, [WriteResult(
        ok=False, front="A", because="the board is full", detail="“A” was not filed")], whole=False)
    unfiled.record(session.project, AGREED, [_card("B")], whole=False)
    assert [(one["front"], one["outcome"], one.get("why", ""))
            for one in unfiled.outcomes(session.project)[AGREED]] == [
        ("A", "not_filed", "the board is full"), ("B", "filed", "")]
    assert _owed(session)["A"]["why"] == "the board is full"


def test_a_part_a_person_named_keeps_its_mark_while_other_cards_are_written(session):
    unfiled.name(session.project, AGREED, ["A part they named"], language="en")
    unfiled.record(session.project, AGREED, [_card("Another")], whole=False)
    assert unfiled.named(session.project, AGREED) == ["A part they named"]


# ── one card more on a requirement that has some ────────────────────────────────────────────────

def test_one_card_is_added_to_an_agreed_requirement_that_has_cards_and_nothing_else_moves(session):
    """"One is missing for the mail": one new card that cites it, its document byte for byte as it
    was, and none of the others written again, open or delivered."""
    _write(session, LINES, CSV)
    tracker = session.desk().module(fresh=True)._tracker()
    tracker.close_ticket("1", reason="delivered")
    from beeverforge.product.board import forget_board

    forget_board()
    corpus = session.desk().module(fresh=True).context()
    before = corpus.corpus.by_number(AGREED)
    document = (before.status, before.body, before.path)

    text = _write(session, MAIL, turn="m2")
    assert "- #3 Closing pack: send it by mail" in text
    cards = {t.number: t for t in session.board()}
    assert [t.title for t in cards.values()] == [LINES["title"], CSV["title"], MAIL["title"]]
    assert "REQ-0001" in next(t for t in cards.values() if t.title == MAIL["title"]).body
    after = session.desk().module(fresh=True).context().corpus.by_number(AGREED)
    assert (after.status, after.body, after.path) == document
    # …and the whole list sent again writes none of them twice
    forget_board()
    text = _write(session, LINES, CSV, MAIL, turn="m3")
    assert text.count("(it was already on the board)") == 3, text
    assert len(session.board()) == 3
