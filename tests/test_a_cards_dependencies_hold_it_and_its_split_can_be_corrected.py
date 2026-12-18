"""A card's dependencies hold it, and its split can be corrected without touching the requirement
(lot 3, slice S2; #1015 and #1025, queue side).

THE DEFECT, MEASURED ON CARD #53. Its acceptance criterion named other cards ("works once #47 and
#48 are delivered"); the card declared no `depends_on`, so the queue started it before them and it
was built on nothing. The product role wrote `builds_on` as prose only (`## Waiting on`), which the
queue never reads, and a card of a requirement could not be corrected at all without revising the
requirement first, which moved the functional baseline for a change in how the work is split.

WHAT THESE TESTS PIN:

  1. a breakdown writes `depends_on` in the fence of every card that builds on a card it filed,
     and keeps the prose for a base that was not filed;
  2. the pickup holds a card on the cards its `depends_on` names — never on a card its text only
     names, which is decided at its start (#1025, `test_a_wait_is_a_decision_never_a_mention.py`) —
     starts a chain queued in the wrong order in dependency order, says on the card which card it
     waits for, and REPORTS, never waits for ever, a wait on a card closed without delivery or not
     found;
  3. `correct_split` moves a criterion, adds a dependency, and refuses to drop a criterion no other
     card of the requirement carries, writing the old text in a comment, refused once the factory
     has the card, and sending a change of promise to the requirement;
  4. the catalogue row is the one door, reachable from the panel and the CLI.
"""
# ruff: noqa: F811 — imported fixtures are used as arguments

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.adapters.tracker.base import TicketComment
from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from tests.test_card_maintenance import _isolate, world  # noqa: F401, F811 — fixtures
from tests.test_the_product_role_lives_outside_slack import (  # noqa: F401, F811 — fixtures
    _actor,
    resolvable_product,
)

# ── 1. a breakdown writes depends_on ─────────────────────────────────────────────────────────────


def test_a_front_that_builds_on_a_filed_front_writes_depends_on_in_its_fence(tmp_path, monkeypatch):
    from tests.test_a_refused_front_files_its_dependents_as_waiting import (
        EXPORT,
        HISTORY,
        STORAGE,
        _breakdown,
        _front,
    )

    _, tracker, _ = _breakdown(tmp_path, monkeypatch,
                               [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 1, 2)])

    def waits(title):
        return parse_ticket_body(id="", title=title, body=tracker.body_of(title),
                                 repo="acme/api").depends_on

    assert waits(STORAGE) == []
    assert waits(HISTORY) == ["#1000001"]
    assert waits(EXPORT) == ["#1000001", "#1000002"]
    assert "## Waiting on" not in tracker.body_of(HISTORY), "a filed base needs no prose warning"


def test_a_front_on_a_refused_one_keeps_the_prose_and_declares_only_what_was_filed(
        tmp_path, monkeypatch):
    from tests.test_a_refused_front_files_its_dependents_as_waiting import (
        EXPORT,
        HISTORY,
        STORAGE,
        _breakdown,
        _front,
    )

    _, tracker, _ = _breakdown(tmp_path, monkeypatch,
                               [_front(STORAGE), _front(HISTORY, 1), _front(EXPORT, 1, 2)],
                               refused={STORAGE})

    history = tracker.body_of(HISTORY)
    export = tracker.body_of(EXPORT)
    assert "## Waiting on" in history and STORAGE in history
    assert parse_ticket_body(id="", title="", body=history, repo="a/b").depends_on == []
    assert parse_ticket_body(id="", title="", body=export, repo="a/b").depends_on == ["#1000001"]
    assert "## Waiting on" in export


def test_the_fence_keeps_the_requester_beside_depends_on():
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    body = issue_body(IssueDraft(title="t", objective="o", acceptance_criteria=["c"], cites=3),
                      requirement_path="r/0003.md", docs_repo="a/docs", requester="@ana",
                      depends_on=["#12"])
    parsed = parse_ticket_body(id="", title="t", body=body, repo="a/b")

    assert parsed.depends_on == ["#12"] and parsed.requester == "@ana"


# ── 2. the pickup honours the waits ──────────────────────────────────────────────────────────────


def _floor(monkeypatch, slots: int) -> None:
    async def free():
        return slots

    monkeypatch.setattr(acts, "_floor_free", free)


class _Said(list):
    """The comments posted, as the tracker port reads them back."""

    reads = 0

    def thread(self, ref):
        self.reads += 1
        return [TicketComment(author="bot", body=b) for r, b in self if r == ref]


def _world(monkeypatch, tmp_path, *, cards, elsewhere=None, running=(), language="en",
           unreachable=()):
    """A product whose pickup column holds `cards` — `(ref, depends_on, criteria)` — in that order.
    `elsewhere` are cards NOT in the column, by ref: a `Ticket`, or None for one the tracker does
    not know."""
    import beeverforge.adapters.board as board_pkg
    from beeverforge import box_prove
    from beeverforge.contracts.project import Project, ProviderRef

    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path))
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path)
    project = Project(name="dsk", repo_path=str(tmp_path), language=language,
                      tracker=ProviderRef(kind="github", repo="acme/api",
                                          options={"board_owner": "acme", "board_number": "1"}),
                      forge=ProviderRef(kind="github", repo="acme/api"),
                      lane=5,  # wide: these rows are about the order, not about the lane
                      hold_overlap=False)  # …nor about areas (#1163)
    tickets = {ref: Ticket(id=ref, title=f"Card {ref}", objective="x", repo="acme/api",
                           state="open", depends_on=list(waits),
                           acceptance_criteria=[AcceptanceCriterion(text=c) for c in criteria])
               for ref, waits, criteria in cards}
    said = _Said()
    reads: list[str] = []

    class _Board:
        def items_in_status(self, status):
            return [ref for ref, *_ in cards]

    class _Tracker:
        def get_ticket(self, ref):
            reads.append(ref)
            if ref in tickets:
                return tickets[ref]
            if ref in unreachable:
                raise RuntimeError("API rate limit exceeded")
            found = (elsewhere or {}).get(ref)
            if found is None:
                raise KeyError(ref)
            return found

        def comment(self, ref, body):
            said.append((ref, body))

        def comments(self, ref, *, limit=0):
            return said.thread(ref)

    class _Engine:
        async def list_workflows(self, query):
            for ref in running:
                yield SimpleNamespace(id=f"beeverforge-dsk-{ref}")

    monkeypatch.setattr(board_pkg, "build_board", lambda *a, **kw: _Board())
    monkeypatch.setattr(acts, "_tracker_for", lambda p: _Tracker())
    monkeypatch.setattr(acts, "engine_client", lambda: _Engine())
    monkeypatch.setattr(acts, "ProjectRegistry",
                        type("R", (), {"get": lambda self, n: project,
                                       "list": lambda self: [project]}))
    monkeypatch.setattr("beeverforge.credentials.tracker_token_for", lambda p: "tok")
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **k: None)
    acts._WAITS_SAID.clear()
    return said, reads


def _scan() -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(acts.scan_todo(ScanInput(project="dsk", board_owner="acme",
                                                board_number="1", pickup_status="TO-DO")))


def test_a_chain_of_three_queued_in_the_wrong_order_starts_in_dependency_order(
        monkeypatch, tmp_path):
    cards = [("3", ["2"], []), ("2", ["1"], []), ("1", [], [])]
    _world(monkeypatch, tmp_path, cards=cards)
    _floor(monkeypatch, 3)

    assert _scan() == ["1"]

    # the first has started: its job runs, and the second is still held by it
    _world(monkeypatch, tmp_path, cards=cards[:2], running=["1"])

    assert _scan() == []


def test_a_declared_dependency_wins_over_what_the_criteria_mention(monkeypatch, tmp_path):
    cards = [("5", ["1"], ["unrelated to #2"]), ("2", [], ["x"]), ("1", [], ["y"])]
    _world(monkeypatch, tmp_path, cards=cards)
    _floor(monkeypatch, 3)

    assert _scan() == ["2", "1"]


def test_a_card_naming_itself_is_not_held_by_itself(monkeypatch, tmp_path):
    _world(monkeypatch, tmp_path, cards=[("7", [], ["as #7 asked, it works"])])
    _floor(monkeypatch, 1)

    assert _scan() == ["7"]


def test_the_board_says_which_card_a_card_waits_for_once(monkeypatch, tmp_path):
    said, _ = _world(monkeypatch, tmp_path,
                     cards=[("53", ["47", "48"], ["after #47 and #48 are delivered"]),
                            ("47", [], ["a"]), ("48", [], ["b"])])
    _floor(monkeypatch, 3)

    _scan()
    reads_after_the_first = said.reads
    _scan()

    assert said.reads == reads_after_the_first, "a wait already said was looked up again"
    on_53 = [body for ref, body in said if ref == "53"]
    assert len(on_53) == 1, f"the wait was said {len(on_53)} times: {on_53}"
    assert "#47" in on_53[0] and "#48" in on_53[0], on_53[0]
    assert [ref for ref, _ in said] == ["53"], "a card that waits on nothing was commented on"

    # a worker that restarted still does not say it twice: the thread is read
    acts._WAITS_SAID.clear()
    _scan()

    assert len([1 for ref, _ in said if ref == "53"]) == 1


def test_the_wait_is_said_in_the_projects_language(monkeypatch, tmp_path):
    said, _ = _world(monkeypatch, tmp_path, language="pt-BR",
                     cards=[("2", ["1"], []), ("1", [], [])])
    _floor(monkeypatch, 2)

    _scan()

    assert said and "#1" in said[0][1] and "espera" in said[0][1].lower(), said


def test_a_wait_on_a_card_closed_without_delivery_holds_with_the_reason_said(
        monkeypatch, tmp_path):
    """It started, and was built without what it needed: a withdrawn prerequisite ends no wait. A
    person says what the card waits for now (`correct_split`), and the factory never does."""
    gone = Ticket(id="9", title="Dropped", objective="x", repo="acme/api", state="closed",
                  state_reason="not_planned")
    said, _ = _world(monkeypatch, tmp_path, cards=[("5", ["9"], [])], elsewhere={"9": gone})
    _floor(monkeypatch, 2)

    assert _scan() == [], "a card started without the prerequisite somebody withdrew"
    assert len(said) == 1 and said[0][0] == "5"
    assert "#9" in said[0][1] and "without being delivered" in said[0][1].lower(), said


def test_a_wait_on_a_card_that_is_not_found_holds_with_the_reason_said(monkeypatch, tmp_path):
    said, _ = _world(monkeypatch, tmp_path, cards=[("5", ["404"], ["it follows #404"])])
    _floor(monkeypatch, 2)

    assert _scan() == []
    assert len(said) == 1 and "#404" in said[0][1] and "not found" in said[0][1].lower(), said


def test_a_card_waiting_on_a_card_open_in_the_backlog_is_held_there(monkeypatch, tmp_path):
    """card #53 again: B was moved alone to TO-DO while A, which it builds on, was still open in
    Backlog — in no column the scan reads and not running — and B started on nothing. A breakdown's
    cards start in Backlog, so this is the shape of every breakdown that is queued piecemeal."""
    before = Ticket(id="9", title="Front", objective="x", repo="acme/api", state="open")
    said, _ = _world(monkeypatch, tmp_path, cards=[("5", ["9"], [])], elsewhere={"9": before})
    _floor(monkeypatch, 2)

    assert _scan() == [], "B started beside a prerequisite nobody has delivered"
    assert len(said) == 1 and said[0][0] == "5" and "#9" in said[0][1], said


def test_a_card_starts_when_the_backlog_card_it_waited_for_is_delivered(monkeypatch, tmp_path):
    done = Ticket(id="9", title="Front", objective="x", repo="acme/api", state="closed",
                  state_reason="completed")
    said, _ = _world(monkeypatch, tmp_path, cards=[("5", ["9"], [])], elsewhere={"9": done})
    _floor(monkeypatch, 2)

    assert _scan() == ["5"] and said == []


def test_a_card_that_could_not_be_asked_about_holds_the_scan_and_is_not_called_dead(
        monkeypatch, tmp_path, caplog):
    """A rate limit says nothing about the card: it is not reported dead, and nothing is said on
    the card, but the card that waits on it does not start this scan. Starting it would bring card
    #53 back exactly when the forge is under load; the next scan asks again."""
    import logging

    said, _ = _world(monkeypatch, tmp_path, cards=[("5", ["9"], [])], unreachable=("9",))
    _floor(monkeypatch, 2)

    with caplog.at_level(logging.WARNING):
        assert _scan() == [], "a card started beside a prerequisite nobody could read"
    assert said == [], "a card that could not be read was said to be open or dead"
    assert any("BEEVERFORGE_PICKUP_WAIT_UNREAD" in r.getMessage() for r in caplog.records)

    # the next scan reads it again: once it answers delivered, the card starts
    done = Ticket(id="9", title="Front", objective="x", repo="acme/api", state="closed",
                  state_reason="completed")
    _world(monkeypatch, tmp_path, cards=[("5", ["9"], [])], elsewhere={"9": done})
    assert _scan() == ["5"]


def test_an_unread_prerequisite_beside_an_open_one_says_only_the_open_one(monkeypatch, tmp_path):
    before = Ticket(id="8", title="Front", objective="x", repo="acme/api", state="open")
    said, _ = _world(monkeypatch, tmp_path, cards=[("5", ["8", "9"], [])],
                     elsewhere={"8": before}, unreachable=("9",))
    _floor(monkeypatch, 2)

    assert _scan() == []
    assert len(said) == 1 and "#8" in said[0][1] and "#9" not in said[0][1], said


def test_a_dead_wait_is_said_once_and_a_delivered_prerequisite_is_not_a_dead_wait(
        monkeypatch, tmp_path):
    done = Ticket(id="8", title="Done", objective="x", repo="acme/api", state="closed",
                  state_reason="completed")
    gone = Ticket(id="9", title="Dropped", objective="x", repo="acme/api", state="closed",
                  state_reason="duplicate")
    said, _ = _world(monkeypatch, tmp_path, cards=[("5", ["8", "9"], [])],
                     elsewhere={"8": done, "9": gone})
    _floor(monkeypatch, 2)

    assert _scan() == []
    assert _scan() == []

    assert len(said) == 1, said
    assert "#9" in said[0][1] and "#8" not in said[0][1], said


def test_a_comment_that_cannot_be_posted_never_stops_the_scan(monkeypatch, tmp_path, caplog):
    import logging

    said, _ = _world(monkeypatch, tmp_path, cards=[("2", ["1"], []), ("1", [], [])])

    class _Mute:
        def get_ticket(self, ref):
            return Ticket(id=ref, title="t", objective="x", repo="acme/api", state="open",
                          depends_on=["1"] if ref == "2" else [])

        def comment(self, ref, body):
            raise RuntimeError("the forge refused")

        def comments(self, ref, *, limit=0):
            return []

    monkeypatch.setattr(acts, "_tracker_for", lambda p: _Mute())
    _floor(monkeypatch, 2)

    with caplog.at_level(logging.WARNING):
        assert _scan() == ["1"]

    assert any("BEEVERFORGE_PICKUP_WAIT_UNSAID" in r.getMessage() for r in caplog.records)


def test_what_a_card_names_is_read_by_one_pure_function_and_only_to_ask_the_judge():
    """`named_in` finds the cards a card's text names — never itself, never a URL fragment or a
    word — and only to choose what the Tech Lead is asked at the card's start (#1025): no door
    waits on what it finds."""
    from beeverforge.runtime.waits import named_in, waits_of

    named = Ticket(id="9", title="as #9 said", objective="x", repo="acme/api",
                   acceptance_criteria=[AcceptanceCriterion(text=t) for t in (
                       "needs #3 and acme/web#4", "see https://x/y#5 and C#7", "#3 again")])
    assert [ref for ref, _ in named_in(named, repo="acme/api")] == ["#3"]
    assert [ref for ref, _ in named_in(named, repo="acme/web")] == ["#3", "acme/web#4"]
    assert named_in(Ticket(id="9", title="t", objective="x", repo="acme/api")) == []
    assert waits_of(named) == []


# ── 3. correct_split ─────────────────────────────────────────────────────────────────────────────

A, B, C = "every notice says what to do next", "the closing is posted on day 5", "totals match"
ADMIN = "U0ADMIN"


@pytest.fixture
def split(monkeypatch, world):
    """Requirement 6 asks for A and B; card 700 carries both, card 701 carries its own C."""
    from beeverforge.product.corpus import Corpus, Requirement
    from tests import test_card_maintenance as base

    def corpus():
        body = ("# REQ-0006 — Closing\n\n## What must be true\n\n"
                f"- [ ] {A}\n- [ ] {B}\n\n## Out of scope\n\nnothing\n")
        return Corpus(requirements=[
            Requirement(number=4, slug="old", path="0004-old.md", title="Old",
                        status="superseded", superseded_by=6),
            Requirement(number=6, slug="closing", path="0006-closing.md", title="Closing",
                        status="accepted", body=body)])

    monkeypatch.setattr(base, "_corpus", corpus)
    world.board.tickets.clear()
    world.board._add(700, "First half", base._card_body(objective="o", cites=6, criteria=[A, B]))
    world.board._add(701, "Second half", base._card_body(objective="o", cites=6, criteria=[C]))
    world.board._add(702, "Old promise", base._card_body(objective="o", cites=4, criteria=[A]))
    world.board._add(703, "Typed by hand", "## Objective\n\nwritten on the board\n")
    from beeverforge.product.authoring import _FROM_A_REQUEST, issue_body
    from beeverforge.product.role import IssueDraft

    world.board._add(704, "Asked for", "## Objective\n\nx\n\n"
                     + next(iter(_FROM_A_REQUEST.values())) + " someone.\n")
    world.board._add(705, "With a fence", issue_body(
        IssueDraft(title="t", objective="o", acceptance_criteria=["fenced"], cites=6),
        requirement_path="requisitos/0006-closing.md", docs_repo="a/docs", requester="@ana"))
    return world


def _criteria_of(world, number):
    return [re.sub(r"^\[[ xX]\]\s*", "", c.text) for c in parse_ticket_body(
        id=str(number), title="", body=world.board.tickets[number].body,
        repo="a/b").acceptance_criteria]


def test_dropping_a_criterion_no_other_card_carries_is_refused_and_writes_nothing(split):
    mod, _ = split()

    res = mod.correct_split(700, actor=ADMIN, criteria=[A])

    assert res.ok is False and res.refusal, res
    assert B in res.detail, "the refusal does not say which criterion would be lost"
    assert split.tracker.bodies == [] and split.tracker.comments == []


def test_a_criterion_moves_from_one_card_to_another_and_the_old_text_is_kept(split):
    mod, _ = split()
    taken = mod.correct_split(701, actor=ADMIN, criteria=[C, B])
    left = mod.correct_split(700, actor=ADMIN, criteria=[A])

    assert taken.ok and left.ok, (taken, left)
    assert _criteria_of(split, 701) == [C, B] and _criteria_of(split, 700) == [A]
    note = next(body for ref, body in split.tracker.comments if ref.lstrip("#") == "700")
    assert B in note and ADMIN in note, "the comment does not keep the old text and who changed it"


def test_a_criterion_is_the_same_whatever_its_case_spacing_or_checkbox(split):
    mod, _ = split()

    assert mod.correct_split(701, actor=ADMIN,
                             criteria=[C, f" - [ ]  {B.upper()} "]).ok
    assert mod.correct_split(700, actor=ADMIN, criteria=[A]).ok


def test_a_criterion_nobody_can_place_is_refused_as_ambiguous(split):
    """700 carries B only in its own words: dropping a criterion that matches none of the
    requirement's, while one of the requirement's is carried by no card, cannot be told apart from
    dropping that one."""
    from tests.test_card_maintenance import _card_body

    split.board.tickets[700] = split.board.tickets[700].model_copy(update={"body": _card_body(
        objective="o", cites=6, criteria=[A, "closing is posted by day five"])})
    mod, _ = split()

    res = mod.correct_split(700, actor=ADMIN, criteria=[A])

    assert res.ok is False and "ambiguous" in res.detail.lower(), res
    assert split.tracker.bodies == []


def test_a_dependency_is_added_and_read_back_by_the_queue(split):
    mod, _ = split()

    res = mod.correct_split(701, actor=ADMIN, depends_on=["#700"])

    assert res.ok, res
    body = split.board.tickets[701].body
    assert parse_ticket_body(id="701", title="", body=body, repo="a/b").depends_on == ["#700"]
    assert _criteria_of(split, 701) == [C], "adding a dependency touched the criteria"
    note = next(body for ref, body in split.tracker.comments if ref.lstrip("#") == "701")
    assert "#700" in note


def test_a_dependency_on_itself_a_missing_card_or_a_cycle_is_refused(split):
    mod, _ = split()
    assert mod.correct_split(701, actor=ADMIN, depends_on=["#700"]).ok

    for bad in (["#701"], ["#9999"], ["#700", "#701"]):
        assert mod.correct_split(701, actor=ADMIN, depends_on=bad).ok is False, bad
    assert "itself" in mod.correct_split(701, actor=ADMIN, depends_on=["#701"]).detail
    cycle = mod.correct_split(700, actor=ADMIN, depends_on=["#701"])

    assert cycle.ok is False and "#701" in cycle.detail


def test_another_repositorys_card_is_not_taken_for_this_boards_card_of_the_same_number(split):
    """`other/repo#700` is not `#700`: `canon` kept only the number, so the check passed a wait on
    a card of another repository for the card of this board that shares its number — and the cycle
    check walked the wrong graph."""
    from beeverforge.contracts.project import ProviderRef

    mod, _ = split()
    mod.project = mod.project.model_copy(update={"tracker": ProviderRef(kind="github",
                                                                         repo="a/b")})

    res = mod.correct_split(701, actor=ADMIN, depends_on=["other/repo#700"])

    assert res.ok is False and "other/repo#700" in res.detail and "not on the board" in res.detail
    assert mod.correct_split(701, actor=ADMIN, depends_on=["a/b#700"]).ok, \
        "the default repository's own qualified spelling is this board's card"


def test_the_verification_split_is_written_beside_the_criteria(split):
    mod, _ = split()

    res = mod.correct_split(700, actor=ADMIN, verified_by={A: "the e2e suite", B: "a person"})

    assert res.ok, res
    body = split.board.tickets[700].body
    assert "the e2e suite" in body and "a person" in body
    assert _criteria_of(split, 700) == [A, B]
    assert mod.correct_split(700, actor=ADMIN, verified_by={"never asked": "x"}).ok is False


def test_a_correction_that_changes_nothing_writes_nothing(split):
    mod, _ = split()

    res = mod.correct_split(700, actor=ADMIN, criteria=[A, B])

    assert res.ok and res.existed
    assert split.tracker.bodies == [] and split.tracker.comments == []


def test_once_the_factory_has_the_card_its_split_is_not_corrected(split):
    split.board.tickets[700] = split.board.tickets[700].model_copy(
        update={"column": "In Progress"})
    mod, _ = split()

    res = mod.correct_split(700, actor=ADMIN, depends_on=["#701"])

    assert res.ok is False and "In Progress" in res.detail
    assert split.tracker.bodies == []


def test_a_change_of_promise_goes_through_the_requirement_and_says_which_path_is_which(split):
    mod, _ = split()

    res = mod.correct_split(702, actor=ADMIN, criteria=[A, "a new promise"])

    assert res.ok is False and split.tracker.bodies == []
    for word in ("realign", "split"):
        assert word in res.detail, f"{word!r} missing: {res.detail}"


def test_the_refusal_of_correct_card_names_both_paths_too():
    from beeverforge.product.voice import correction_refused

    for language, words in (("en", ("realign", "split", "correct the split of the card")),
                            ("pt-BR", ("alinho", "dividido", "corrijo a divisão"))):
        said = correction_refused("requirement", number="7", language=language)
        assert all(w in said for w in words), (language, said)


def test_a_card_nobody_filed_from_a_requirement_is_not_split_corrected(split):
    mod, _ = split()

    typed = mod.correct_split(703, actor=ADMIN, criteria=[A])
    asked = mod.correct_split(704, actor=ADMIN, criteria=[A])

    assert typed.ok is False and "straight on the board" in typed.detail, typed.detail
    assert asked.ok is False and "does not carry out a requirement" in asked.detail, asked.detail
    assert split.tracker.bodies == []


def test_a_dependency_keeps_the_other_keys_of_the_cards_fence(split):
    mod, _ = split()

    assert mod.correct_split(705, actor=ADMIN, depends_on=["#700"]).ok
    parsed = parse_ticket_body(id="705", title="", body=split.board.tickets[705].body, repo="a/b")

    assert parsed.depends_on == ["#700"] and parsed.requester == "@ana"
    assert parsed.waits_decided.by == ADMIN and parsed.waits_decided.at, "who decided, and when"
    assert mod.correct_split(705, actor=ADMIN, depends_on=[]).ok
    cleared = parse_ticket_body(id="705", title="", body=split.board.tickets[705].body, repo="a/b")
    assert cleared.depends_on == [] and cleared.requester == "@ana"


def test_a_card_whose_criterion_names_another_is_corrected_to_wait_for_nothing(split):
    """#1025: the card named in the criterion refused the correction; now the person is taken at
    their word, and the criterion stays as it was written."""
    from tests import test_card_maintenance as base

    split.board._add(706, "Third", base._card_body(objective="o", cites=6,
                                                   criteria=["it reads what #701 wrote"]))
    mod, _ = split()

    assert mod.correct_split(706, actor=ADMIN, depends_on=["#701"]).ok
    res = mod.correct_split(706, actor=ADMIN, depends_on=[])

    parsed = parse_ticket_body(id="706", title="", body=split.board.tickets[706].body, repo="a/b")
    assert res.ok, res
    assert parsed.depends_on == [] and "#701" in parsed.acceptance_criteria[0].text


async def test_the_row_writes_a_persons_none_on_a_requirements_card_nobody_decided_for(
        split, monkeypatch):
    """The list was empty and stays empty. What changes is that somebody decided it: `none` on a
    requirement's card with no `depends_on` at all is written, with the person's name and reason."""
    from beeverforge.actions import Actor, catalog

    mod, _ = split()
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (mod, mod.project, None))
    assert "depends_on" not in split.board.tickets[700].body

    out = await catalog.CATALOG["product_correct_split"].run(
        project="acme", number="700", by=Actor(id=ADMIN, via="panel", admin=True), yes=True,
        depends_on="none", reason="it stands alone")

    parsed = parse_ticket_body(id="700", title="", body=split.board.tickets[700].body, repo="a/b")
    assert out.ok and "corrected the split" in out.message, out
    assert parsed.depends_on == [] and parsed.waits_decided.by == ADMIN
    assert parsed.waits_decided.because == "it stands alone" and parsed.waits_decided.at
    kept = [c.text.removeprefix("[ ] ") for c in parsed.acceptance_criteria]
    assert kept == [A, B], "the criteria moved with the wait"


def test_only_a_product_admin_corrects_a_split(split):
    mod, _ = split()

    assert mod.correct_split(701, actor="U0RANDOM", depends_on=["#700"]).ok is False
    assert split.tracker.bodies == []


def test_a_split_that_could_not_be_written_is_said_not_swallowed(split):
    mod, _ = split(breaks="update")

    res = mod.correct_split(701, actor=ADMIN, depends_on=["#700"])

    assert res.ok is False and res.detail


# ── 4. the one door ──────────────────────────────────────────────────────────────────────────────


def test_the_split_correction_is_one_catalogue_row_the_panel_and_the_cli_both_reach():
    from beeverforge import actions
    from beeverforge.actions import catalog

    spec = catalog.CATALOG["product_correct_split"]

    assert "product_correct_split" in actions.names()
    assert set(spec.required) == {"project", "number"}
    assert {"criteria", "depends_on", "verified_by", "yes"} <= set(spec.optional)
    assert spec.scope == catalog.PRODUCT


async def test_the_row_refuses_without_consent_and_without_a_change(resolvable_product):
    from beeverforge.actions import catalog

    no_yes = await catalog.CATALOG["product_correct_split"].run(
        project="acme", number="7", by=_actor(), depends_on="#3")
    assert not no_yes.ok and no_yes.code == catalog.INVALID

    nothing = await catalog.CATALOG["product_correct_split"].run(
        project="acme", number="7", by=_actor(), yes=True)
    assert not nothing.ok and nothing.code == catalog.INVALID


async def test_the_row_hands_the_module_the_lists_it_was_given(monkeypatch):
    """One criterion per line, refs separated by commas, `criterion => how` per line; the word
    `none` GIVEN as `depends_on` means the card waits for nothing, and one left out or empty means
    unchanged (a form that sends an empty field means "I did not touch it")."""
    from beeverforge.actions import catalog
    from beeverforge.product.authoring import WriteResult

    asked: list[dict] = []

    class _Module:
        def correct_split(self, number, **kw):
            asked.append({"number": number, **kw})
            return WriteResult(ok=True, ref=f"#{number}")

    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (
        _Module(), SimpleNamespace(name="acme", language="en"), None))
    run = catalog.CATALOG["product_correct_split"].run

    done = await run(project="acme", number="#7", by=_actor(), yes=True,
                     criteria="first one\nsecond, with a comma", depends_on="#3, #4",
                     verified_by="first one => the e2e suite\nsecond, with a comma => a person")
    cleared = await run(project="acme", number="7", by=_actor(), yes=True, depends_on="none")
    only_criteria = await run(project="acme", number="7", by=_actor(), yes=True,
                              criteria=["only"])

    assert done.ok and cleared.ok and only_criteria.ok
    assert asked[0] == {"number": "7", "actor": asked[0]["actor"],
                        "criteria": ["first one", "second, with a comma"],
                        "depends_on": ["#3", "#4"],
                        "verified_by": {"first one": "the e2e suite",
                                        "second, with a comma": "a person"}}
    assert asked[1]["depends_on"] == [] and asked[1]["criteria"] is None
    assert asked[2]["depends_on"] is None and asked[2]["criteria"] == ["only"]


class _Splits:
    def __init__(self):
        self.asked: list[dict] = []

    def correct_split(self, number, **kw):
        from beeverforge.product.authoring import WriteResult

        self.asked.append({"number": number, **kw})
        return WriteResult(ok=True, ref=f"#{number}")


def _splitting(monkeypatch):
    from beeverforge.actions import catalog

    module = _Splits()
    monkeypatch.setattr(catalog, "_product_module", lambda _n, **_kw: (
        module, SimpleNamespace(name="acme", language="en"), None))
    return module, catalog.CATALOG["product_correct_split"].run


@pytest.mark.parametrize("empty", ["", "   ", [], (), None])
async def test_an_empty_depends_on_leaves_the_waits_as_they_are(monkeypatch, empty):
    """A form that sends an empty field means "unchanged": it must never drop the waits."""
    module, run = _splitting(monkeypatch)
    out = await run(project="acme", number="7", by=_actor(), yes=True, criteria=["only"],
                    depends_on=empty)
    assert out.ok and module.asked[0]["depends_on"] is None


@pytest.mark.parametrize("empty", ["", [], None])
async def test_an_empty_depends_on_alone_is_a_correction_that_changes_nothing(monkeypatch, empty):
    from beeverforge.actions import catalog

    module, run = _splitting(monkeypatch)
    out = await run(project="acme", number="7", by=_actor(), yes=True, depends_on=empty)
    assert not out.ok and out.code == catalog.INVALID and module.asked == []


@pytest.mark.parametrize("word", ["none", "None", " NONE ", ["none"]])
async def test_the_word_none_is_how_the_waits_are_cleared(monkeypatch, word):
    module, run = _splitting(monkeypatch)
    out = await run(project="acme", number="7", by=_actor(), yes=True, depends_on=word)
    assert out.ok and module.asked[0]["depends_on"] == []


async def test_none_beside_a_card_is_refused_not_guessed(monkeypatch):
    from beeverforge.actions import catalog

    module, run = _splitting(monkeypatch)
    out = await run(project="acme", number="7", by=_actor(), yes=True, depends_on="none, #3")
    assert not out.ok and out.code == catalog.INVALID and "none" in out.message
    assert module.asked == []


def test_the_prose_of_depends_on_says_how_to_clear_it_and_what_empty_means():
    from beeverforge.actions import catalog

    prose = catalog.CATALOG["product_correct_split"].prose_for("depends_on")
    assert "`none`" in prose and "unchanged" in prose
    assert "empty waits for nothing" not in prose
