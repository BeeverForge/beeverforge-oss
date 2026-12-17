"""The parts an agreed requirement lacks are named, confirmed by one yes, and filed alone.

SEEN ON A DEPLOYMENT: an agreed requirement lacked two parts, a design record and an API, and
nothing said so: no breakdown had left them out, and no open card waited on their titles, because a
person had decided those waits. The product owner knew which parts they were, having compared the
cards with the requirement, and had no way to say it. The breakdown asked for again found the cards
that exist and created nothing, and a card asked for on its own was refused because the requirement
is agreed. It told the operators twice in one day.

What these pin: the marker names the parts, and one in a shape nobody can read is a lost act, never
the whole breakdown; the question lists what will be filed and what has a card already; the yes, and
nothing before it, writes the parts down; the breakdown files those and nothing else, and one that
files none names each part and why; the catalogue's row takes the same parts.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from beeverforge.product import breaking, unfiled
from beeverforge.product.role import read_answer
from beeverforge.product.triage import Ticket as BoardCard
from tests.test_a_breakdown_ends_with_every_card_on_the_board import (  # noqa: F401
    _a_door_of_this_tests,
    _break_down,
    _front,
    _Live,
    _module,
)
from tests.test_closing_correcting_and_aligning_are_acts_the_role_proposes import (  # noqa: F401
    ADMIN,
    KEY,
    _clean_stage,
    _Project,
    _Req,
    _Role,
    _say,
    _staged,
)

RECORD, API = "Record the decision on completion", "API that says whether completion is available"
SCREEN = "Show the run as complete"
ASKED = f"Faltam duas partes.\n[[QUEBRAR: REQ-0066; falta: {RECORD} | {API}]]"


def _body(number: int = 66) -> str:
    return ("## Objective\n\no\n\n## Acceptance criteria\n\n- [ ] it can be seen\n\n## Source\n\n"
            f"Executes **REQ-{number:04d}** in [a/docs](https://github.com/a/docs) — "
            f"`requirements/{number:04d}.md`.\n")


def _card(number: str, title: str, *, state: str = "open", reason: str = "", of: int = 66):
    return BoardCard(number=number, title=title, body=_body(of), column="Backlog", state=state,
                     state_reason=reason)


class _Books(_Role):
    """The product as the turn sees it, over a board this test keeps."""

    def __init__(self, said: str, *cards, error: str = "", req: _Req | None = None) -> None:
        super().__init__(said, req)
        self.reqs[0].path = "requirements/0066.md"
        self.project, self.cards, self.error = _Project(), cards, error

    def _read_board(self, **_kw):
        return ([], self.error) if self.error else (list(self.cards), "")

    def what_it_lacks(self, requirement, titles):
        from beeverforge.product.module import ProductModule

        return ProductModule.what_it_lacks(self, requirement, titles)


@pytest.fixture
def started(monkeypatch):
    """The breakdown's start, with what the ledger held at that moment."""
    seen = SimpleNamespace(calls=[], held=[], answer=breaking.STARTED)

    def _start(project, number, **kw):
        seen.calls.append(number)
        seen.held.append(unfiled.named(_Project(), number))
        return seen.answer

    monkeypatch.setattr(breaking, "start_now", _start)
    return seen


def _known() -> dict:
    return unfiled.open_fronts(_Project())


# ── 1. the marker names the parts ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("marker, parts", [
    (f"[[QUEBRAR: REQ-0012; falta: {RECORD} | {API}]]", [RECORD, API]),
    (f"[[QUEBRAR: REQ-12; faltam: “{RECORD}”]]", [RECORD]),
    (f"[[quebrar: 12 ; missing: {RECORD} |  | {RECORD.upper()}]]", [RECORD]),
    ("[[QUEBRAR: REQ-0012; falta: The list; and its filter]]", ["The list; and its filter"])])
def test_the_marker_names_the_parts(marker, parts):
    from beeverforge.product.lacking import in_the_marker

    read = read_answer(f"Vou preparar.\n{marker}")
    assert (read.gesture, read.gesture_args["number"]) == ("breakdown", "0012"
                                                           if "0012" in marker else "12")
    assert in_the_marker(read.gesture_args["missing"]) == parts
    assert read.lost_acts == [] and read.text == "Vou preparar."


def test_the_bare_form_is_the_whole_breakdown_as_it_was():
    read = read_answer("Vou preparar.\n[[QUEBRAR: REQ-0012]]")
    assert (read.gesture, read.gesture_args) == ("breakdown", {"number": "0012"})


@pytest.mark.parametrize("marker", [
    "[[QUEBRAR: REQ-0012; falta: ]]", "[[QUEBRAR: REQ-0012; falta: | ; ]]",
    f"[[QUEBRAR: REQ-0012; {RECORD}]]", f"[[QUEBRAR: REQ-0012 {RECORD}]]",
    f"[[QUEBRAR: REQ-0012; falta {RECORD}]]", "[[QUEBRAR: REQ-0012; ]]",
    f"[[QUEBRAR: falta: {RECORD}]]"])
def test_parts_said_in_a_shape_nobody_reads_are_a_lost_act_and_never_the_whole_breakdown(marker):
    read = read_answer(f"Vou preparar.\n{marker}")
    assert read.gesture == "" and read.gesture_args == {}
    assert read.lost_acts == ["break"] and "[[" not in read.text


# ── 2. the question, and the yes that writes the parts down ──────────────────────────────────────

def test_the_question_lists_the_parts_and_writes_nothing_before_the_yes(started):
    asked = _say(_Books(ASKED, _card("7", SCREEN)), "falta o registro e a API no 66")

    assert f"- {RECORD}\n- {API}" in asked, asked
    assert "Só essas partes" in asked and "nada do que já está no quadro muda" in asked
    assert _staged()["kind"] == "breakdown" and _staged()["missing"] == [RECORD, API]
    assert _known() == {} and started.calls == []


def test_the_yes_writes_the_parts_down_and_then_starts_the_breakdown(started):
    role = _Books(ASKED, _card("7", SCREEN))
    _say(role, "falta o registro e a API no 66")
    done = _say(role, "sim")

    assert started.calls == [66] and started.held == [[RECORD, API]], "started before it was kept"
    assert done.startswith("Comecei a quebrar o requisito 66"), done
    assert all(title in said for title, said in zip((RECORD, API), _known()[66], strict=True))


def test_a_no_writes_nothing_down(started):
    role = _Books(ASKED, _card("7", SCREEN))
    _say(role, "falta o registro e a API no 66")
    _say(role, "não")
    assert _known() == {} and started.calls == []


def test_the_parts_known_before_are_listed_too_and_stay(started):
    """Nothing but what the question lists is filed, so a part an earlier breakdown left out is in
    the list, and what the checks found against it is kept."""
    from beeverforge.product.authoring import WriteResult

    unfiled.record(_Project(), 66, [WriteResult(ok=False, detail="no", front="The export",
                                                because="refused", found="over the limit")])
    role = _Books(ASKED, _card("7", SCREEN))
    asked = _say(role, "falta o registro e a API no 66")
    assert "- The export" in asked
    _say(role, "sim")

    kept = {e["front"]: e for e in unfiled.left_out(_Project())[66]}
    assert list(kept) == ["The export", RECORD, API]
    assert kept["The export"]["found"] == "over the limit"
    assert started.held == [["The export", RECORD, API]]


def test_a_breakdown_already_running_is_said_and_the_parts_stay_for_the_next(started):
    started.answer = breaking.RUNNING
    role = _Books(ASKED, _card("7", SCREEN))
    _say(role, "falta o registro e a API no 66")
    done = _say(role, "sim")

    assert done.startswith("O requisito 66 já está sendo quebrado"), done
    assert "peça a quebra de novo" in done and unfiled.named(_Project(), 66) == [RECORD, API]


def test_asking_again_lists_the_parts_still_waiting_for_their_breakdown(started):
    """The yes files those alone, so a question about the whole requirement would not be true."""
    unfiled.name(_Project(), 66, [API], language="pt-BR")
    asked = _say(_Books("Vou preparar.\n[[QUEBRAR: REQ-0066]]", _card("7", SCREEN)), "quebra o 66")
    assert f"- {API}" in asked and _staged()["missing"] == [API]


def test_the_cards_that_wait_for_a_part_are_said_to_get_its_number(started):
    from beeverforge.contracts.waiting import section

    waits = _card("7", SCREEN)
    waits = waits.model_copy(update={"body": waits.body + section(API)})
    asked = _say(_Books(ASKED, waits), "falta o registro e a API no 66")
    assert "quadro muda; só #7 passa a esperar" in asked, asked


def test_parts_that_could_not_be_written_down_start_nothing(started, monkeypatch):
    """Started all the same, the breakdown would be the whole one, and would file nothing."""
    role = _Books(ASKED, _card("7", SCREEN))
    _say(role, "falta o registro e a API no 66")
    monkeypatch.setattr("beeverforge.memory.store.write", lambda name, rows: 0)
    done = _say(role, "sim")

    assert started.calls == [] and "não comecei" in done, done


# ── 3. a part that has its card ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("card", [_card("9", API.upper()),
                                  _card("9", API, state="closed", reason="completed")])
def test_a_part_with_a_card_already_is_said_and_not_written_down(started, card):
    role = _Books(ASKED, _card("7", SCREEN), card)
    asked = _say(role, "falta o registro e a API no 66")

    assert f"“{API}”" in asked and "#9" in asked and f"- {API}" not in asked, asked
    assert _staged()["missing"] == [RECORD]


@pytest.mark.parametrize("card", [_card("9", API, state="closed", reason="not_planned"),
                                  _card("9", API, of=70)])
def test_a_card_given_up_or_of_another_requirement_does_not_carry_the_part(started, card):
    _say(_Books(ASKED, _card("7", SCREEN), card), "falta o registro e a API no 66")
    assert _staged()["missing"] == [RECORD, API]


def test_nothing_is_asked_when_every_part_named_has_its_card(started):
    asked = _say(_Books(ASKED, _card("8", RECORD), _card("9", API)), "falta o registro e a API")

    assert _staged() is None and "#8" in asked and "#9" in asked and RECORD in asked, asked


def test_a_board_nobody_could_read_is_said_and_is_not_a_board_without_the_card(started):
    asked = _say(_Books(ASKED, error="down"), "falta o registro e a API no 66")
    assert "Não consegui ler o quadro" in asked and _staged()["missing"] == [RECORD, API]


def test_a_requirement_with_no_card_is_broken_down_whole(started):
    """Filing the parts named alone would leave the rest of it without cards, in silence."""
    role = _Books(ASKED)
    asked = _say(role, "falta o registro e a API no 66")
    assert "ainda não tem nenhum card" in asked and "missing" not in _staged(), asked
    _say(role, "sim")
    assert started.calls == [66] and _known() == {}


# ── 4. the breakdown files those parts and nothing else ──────────────────────────────────────────

BOOKS = SimpleNamespace(name="books")


def _named(*titles):
    unfiled.name(BOOKS, 66, titles, language="en")


def _told(results) -> str:
    from beeverforge.product import confirm

    return confirm.breakdown_told(SimpleNamespace(name="books", language="en"), 66, results,
                                  asked_for=True, module=SimpleNamespace(), language="en")


def test_the_breakdown_files_the_parts_named_and_nothing_else(tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN))
    _named(RECORD, API)
    results, asked, _ = _break_down(tmp_path, monkeypatch, live, [
        _front("Another idea of the writer"), _front(API), _front("The record", completes=RECORD)])

    assert sorted(t.title for t in live.cards.values()) == sorted([SCREEN, API, "The record"])
    assert [(t, why) for t, why, _cards in asked["missing"]] == [(RECORD, ""), (API, "")]
    assert asked["only_missing"] is True
    assert [r.part for r in results] == [API, RECORD] and all(r.ok for r in results)
    assert live.writes == [] and unfiled.open_fronts(BOOKS) == {}


def test_a_breakdown_nobody_named_parts_for_is_not_held_to_a_list(tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN))
    results, asked, _ = _break_down(tmp_path, monkeypatch, live, [_front("One"), _front("Two")])
    assert [r.ok for r in results] == [True, True] and "only_missing" not in asked


def test_a_card_a_part_builds_on_is_its_wait_and_is_left_as_it_is(tmp_path, monkeypatch):
    """The positions the writer gave are of its whole answer: they still name the same fronts."""
    live = _Live(_card("7", SCREEN))
    _named(API)
    results, _, _ = _break_down(tmp_path, monkeypatch, live, [
        _front("Another idea"), _front("The screen", 1, already_on_board="7"), _front(API, 2)])

    assert live.get_ticket(live.titled(API)).depends_on == ["#7"]
    assert [(r.ok, r.existed) for r in results] == [(True, True), (True, False)]
    assert "7" not in live.writes and "7" not in live.comments_on


def test_a_front_a_part_needs_that_nobody_named_is_said_and_never_filed(tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN))
    _named(API)
    results, _, _ = _break_down(tmp_path, monkeypatch, live, [
        _front("The store", already_on_board="999"), _front(API, 1)])

    assert sorted(t.title for t in live.cards.values()) == sorted([SCREEN, API])
    said = _told(results)
    assert "'The store'" in said and "not among the parts" in said and API in said, said
    assert live.get_ticket(live.titled(API)).waits_unread == ["The store"]
    # …and the next round, told of it, still files only what the person confirmed
    _named("The export")
    _, asked, _ = _break_down(tmp_path, monkeypatch, live, [_front("The store"),
                                                            _front("The export")])
    assert [t for t, _w, _c in asked["missing"]] == ["The export"]
    assert "The store" not in [t.title for t in live.cards.values()]


def test_a_part_the_writer_left_out_is_asked_for_again_and_then_told_to_the_operators(
        tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN))
    _named(RECORD, API)
    results, _, _ = _break_down(tmp_path, monkeypatch, live, [_front(API)], rounds_left=1)
    [left] = [r for r in results if not r.ok]
    assert (left.front, left.retry) == (RECORD, True) and unfiled.named(BOOKS, 66) == [RECORD]

    results, asked, _ = _break_down(tmp_path, monkeypatch, live, [_front("Nothing of it")])
    assert [t for t, _w, _c in asked["missing"]] == [RECORD]
    [left] = results
    assert not left.ok and left.notice and RECORD in _told(results)


@pytest.mark.parametrize("ends", ["the writer answers nothing", "the board starts new cards"])
def test_one_that_files_none_names_each_part_and_why(tmp_path, monkeypatch, ends):
    from beeverforge.product.authoring import NOT_WAITING, WriteResult

    live = _Live(_card("7", SCREEN))
    _named(RECORD, API)
    mod, requirement = _module(tmp_path, monkeypatch, live, [], read_board=live.read)
    ok = ends != "the writer answers nothing"
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(
        issues_for=lambda **kw: SimpleNamespace(ok=ok, error="cut short", issues=[_front(API)])))
    if ok:
        monkeypatch.setattr(mod, "_born_in_the_queue", lambda *a, **k: WriteResult(
            ok=False, refusal=NOT_WAITING, detail="a new card would start by itself."))
    results = mod.file_issues(requirement, actor="<@U1>", tracker=live, board=None)
    said = _told(results)

    assert f"'{RECORD}'" in said and f"'{API}'" in said and "already split" not in said, said
    assert ("a new card would start by itself" if ok else "could not") in said
    unfiled.record(BOOKS, 66, results)
    assert [e["front"] for e in unfiled.left_out(BOOKS)[66]] == [RECORD, API], "the parts were lost"


def test_a_part_an_existing_card_turns_out_to_deliver_is_named_with_the_card(
        tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN))
    _named(API)
    results, _, _ = _break_down(tmp_path, monkeypatch, live, [
        _front("The screen", already_on_board="7", completes=API)])
    said = _told(results)

    assert f"“{API}”" in said and "#7" in said and "already split" not in said, said
    assert len(live.cards) == 1 and unfiled.open_fronts(BOOKS) == {}


def test_a_part_that_got_its_card_after_the_yes_is_not_drafted_again(tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN), _card("8", API))
    _named(API)
    results, asked, _ = _break_down(tmp_path, monkeypatch, live, [_front("Again")])

    assert asked == {} and [(r.ref, r.existed, r.part) for r in results] == [("#8", True, API)]
    assert unfiled.open_fronts(BOOKS) == {} and API in _told(results)


def test_a_breakdown_that_never_answered_for_the_parts_keeps_them_for_the_next(tmp_path):
    """Refused whole, or running before they were named: the next one is still of those alone."""
    from beeverforge.product.authoring import WriteResult

    _named(RECORD, API)
    unfiled.record(BOOKS, 66, [WriteResult(ok=False, detail="the requirements are unreadable")])
    assert unfiled.named(BOOKS, 66) == [RECORD, API]
    assert [e["front"] for e in unfiled.left_out(BOOKS)[66]] == [RECORD, API]
    unfiled.record(BOOKS, 66, [WriteResult(ok=True, ref="#9", front=API),
                               WriteResult(ok=False, detail="no", front="The store")])
    assert unfiled.named(BOOKS, 66) == [RECORD]
    assert [e["front"] for e in unfiled.left_out(BOOKS)[66]] == ["The store", RECORD]


def test_the_breakdown_after_one_that_answered_for_the_parts_is_the_whole_one(
        tmp_path, monkeypatch):
    """A part nobody can write would otherwise keep every other part of it off the board for good."""
    live = _Live(_card("7", SCREEN))
    _named(RECORD)
    _break_down(tmp_path, monkeypatch, live, [_front("Nothing of it")])
    results, asked, _ = _break_down(tmp_path, monkeypatch, live, [_front("New"), _front(RECORD)])

    assert [t for t, _w, _c in asked["missing"]] == [RECORD] and "only_missing" not in asked
    assert [r.ok for r in results] == [True, True]


def test_the_breakdown_of_an_agreement_is_of_the_whole_requirement(tmp_path, monkeypatch):
    """Its text may have changed since the parts were named, and nobody asked for those alone."""
    live = _Live(_card("7", SCREEN))
    _named(RECORD)
    mod, requirement = _module(tmp_path, monkeypatch, live, [_front("What it says now")],
                               read_board=live.read)
    results = mod.file_issues(requirement, actor="<@U1>", tracker=live, board=None,
                              asked_for=False)
    assert [r.front for r in results] == ["What it says now"] and results[0].ok


def test_parts_nobody_can_read_file_nothing_rather_than_everything(tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN))
    mod, requirement = _module(tmp_path, monkeypatch, live, [_front("All")], read_board=live.read)

    def down(_name, *, strict=False, **_kw):
        """As the store answers one it cannot read: empty, unless the caller asks to be told."""
        if strict:
            raise RuntimeError("down")
        return []

    monkeypatch.setattr("beeverforge.memory.store.read", down)
    [result] = mod.file_issues(requirement, actor="<@U1>", tracker=live, board=None)
    assert not result.ok and "filed nothing" in _told([result]) and len(live.cards) == 1


def test_a_requirement_left_with_no_card_is_broken_down_whole_whatever_was_named(
        tmp_path, monkeypatch):
    _named(API)
    results, asked, _ = _break_down(tmp_path, monkeypatch, _Live(), [_front("One"), _front(API)])
    assert [r.ok for r in results] == [True, True] and "only_missing" not in asked


def test_a_part_whose_only_card_was_given_up_is_filed(tmp_path, monkeypatch):
    live = _Live(_card("7", SCREEN), _card("9", API, state="closed", reason="not_planned"))
    _named(API)
    results, asked, _ = _break_down(tmp_path, monkeypatch, live, [_front(API)])
    assert [t for t, _w, _c in asked["missing"]] == [API]
    assert [(r.ok, r.existed) for r in results] == [(True, False)]


def test_the_writer_is_told_that_a_person_confirmed_these_parts_alone():
    from beeverforge.product.role import _missing_section

    said = _missing_section([(RECORD, "", ())], only=True)
    assert RECORD in said and "and no other" in said and "earlier breakdown" not in said
    assert "earlier breakdown" in _missing_section([(RECORD, "", ())])


def test_the_part_travels_to_the_panel_with_the_others():
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.confirm import breakdown_outcome
    from beeverforge.runtime.temporal.activities import _breakdown_row

    row = _breakdown_row(WriteResult(ok=True, ref="#7", existed=True, front=API, part=API))
    said = breakdown_outcome([row], number=66, project=SimpleNamespace(name="b", language="en"))
    assert API in said and "#7" in said and "already split" not in said, said


# ── 5. the same on the catalogue's row ───────────────────────────────────────────────────────────

@pytest.fixture
def row(monkeypatch):
    """`product_break_down`, with the engine's part recorded."""
    from beeverforge.actions import catalog
    from beeverforge.product import module as module_

    seen = SimpleNamespace(started=[], role=_Books("", _card("7", SCREEN)))

    async def on_the_worker(*, project, number, by, asked_for):
        seen.started.append(unfiled.named(_Project(), number))
        return [{"ok": True, "ref": "#12", "front": RECORD, "part": RECORD}]

    monkeypatch.setattr(catalog, "_product_module",
                        lambda project, by=None: (seen.role, _Project(), None))
    monkeypatch.setattr(catalog, "_broken_down_on_the_worker", on_the_worker)
    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)

    def run(**kw):
        from beeverforge.actions.base import Actor

        return asyncio.run(catalog._product_break_down(
            project="books", number="66", by=Actor(id=ADMIN, display=ADMIN, via="cli"),
            **{"yes": True, **kw}))

    seen.run = run
    return seen


@pytest.mark.parametrize("missing", [[RECORD, API], f"{RECORD}\n\n  {API}\n"])
def test_the_row_takes_the_parts_as_a_list_or_one_per_line(row, missing):
    out = row.run(missing=missing)
    assert out.ok and row.started == [[RECORD, API]]


@pytest.mark.parametrize("missing", [{"title": RECORD}, [RECORD, 7], [RECORD, " "], " \n ", "|"])
def test_parts_the_row_cannot_read_are_refused_and_nothing_starts(row, missing):
    out = row.run(missing=missing)
    assert not out.ok and out.code == "invalid" and "missing" in out.message
    assert row.started == [] and _known() == {}


@pytest.mark.parametrize("missing", [None, "", []])
def test_a_row_with_no_parts_is_the_whole_breakdown(row, missing):
    assert row.run(missing=missing).ok and row.started == [[]]
    assert row.run().ok


def test_the_row_writes_nothing_down_without_the_yes(row):
    assert not row.run(missing=[RECORD], yes=False).ok and _known() == {}


def test_the_row_says_a_part_that_has_its_card_and_starts_nothing_when_all_have(row):
    row.role = _Books("", _card("8", RECORD))
    out = row.run(missing=[RECORD, API])
    assert out.ok and "#8" in out.message and row.started == [[API]]

    from beeverforge.product.authoring import WriteResult

    unfiled.record(_Project(), 66, [WriteResult(ok=True, ref="#12", front=API, part=API)])
    out = row.run(missing=[RECORD])
    assert out.ok and "#8" in out.message and len(row.started) == 1 and _known() == {}


def test_the_row_starts_nothing_when_the_parts_could_not_be_written_down(row, monkeypatch):
    monkeypatch.setattr("beeverforge.memory.store.write", lambda name, rows: 0)
    out = row.run(missing=[RECORD])
    assert not out.ok and row.started == []


def test_the_row_declares_the_parts():
    from beeverforge import actions

    spec = actions.CATALOG["product_break_down"]
    assert "missing" in spec.optional and "one per line" in spec.params["missing"]


# ── 6. the role knows the form, and every sentence is in every language ──────────────────────────

def test_the_acts_file_says_how_parts_are_named_and_the_grammar_points_at_it():
    from beeverforge.product import acts

    said = acts.procedure("break")
    assert "[[QUEBRAR: REQ-NNNN; falta: <title> | <title>]]" in said
    assert "[[QUEBRAR: REQ-NNNN]]" in said and "falta:" in acts.grammar("facts")


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_sentences_exist_in_every_language(language):
    from beeverforge.product import voice

    for said in (
            voice.missing_confirmation(number=66, title="Runs", parts=[RECORD],
                                       carried=[(API, "#9")], unread=True, language=language),
            voice.parts_have_cards([(RECORD, "#8"), (API, "#9")], number=66, language=language)):
        assert RECORD in said and API in said and "#9" in said and "{" not in said, said
    assert json.dumps(voice.parts_kept(language=language))
