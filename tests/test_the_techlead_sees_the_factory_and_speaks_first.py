"""The Tech Lead sees the whole factory and speaks first (S5(b), #1026).

What it said it did not know was in the product's record, which it never read; what waited behind
a stop, which queued card would stop at its start, and what a card waits for were facts nobody
handed it. And it spoke only when asked. These are the pure halves: the rounds' two new findings,
the facts it is handed as files, and the seam through which the readiness verdict arrives.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.techlead import pack, sight
from beeverforge.techlead.watch import (
    HELD_NAMED,
    HELD_QUEUE,
    WILL_STOP,
    FloorState,
    Parked,
    WillStop,
    report,
    watch,
    what_the_oldest_stop_holds,
    worth_saying,
)

NEEDS_A_PERSON = "decision needed - which export format?"


def _kinds(findings) -> list[str]:
    return [f.kind for f in findings]


# -- a park that holds the queue ------------------------------------------------------------------

def test_a_park_holding_five_cards_is_said_once_and_not_every_round():
    state = FloorState(parked=[Parked(ticket="56", hours=1, note=NEEDS_A_PERSON, holds=5)],
                       queued=["57", "58", "59", "60", "61"])
    found = [f for f in watch(state) if f.kind == HELD_QUEUE]
    assert len(found) == 1 and found[0].ticket == "56"
    assert "5" in found[0].detail, "the finding does not say how many cards wait behind the stop"
    assert "skip #56" in found[0].action and "resume #56" in found[0].action, (
        "it does not say the one action it recommends, in words the chat accepts")

    first, remembered = worth_saying(found, {})
    assert first == found
    again, _ = worth_saying(watch(state), remembered)
    assert HELD_QUEUE not in _kinds(again), "the same situation was said again in the next round"


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_a_park_holding_five_cards_names_the_five_cards(language):
    """The alert is read in a channel, where nobody opens the pack's `holds.md`: it says WHICH
    cards wait, not only how many (review of #1084)."""
    state = FloorState(parked=[Parked(ticket="56", hours=1, note=NEEDS_A_PERSON, holds=5,
                                      behind=["57", "58", "59", "60", "61"])])
    found = [f for f in watch(state, language=language) if f.kind == HELD_QUEUE]
    assert len(found) == 1
    missing = [ref for ref in ("#57", "#58", "#59", "#60", "#61") if ref not in found[0].detail]
    assert not missing, f"the alert does not name {missing}: {found[0].detail!r}"


def test_a_long_held_queue_names_its_first_cards_and_counts_the_rest():
    behind = [str(n) for n in range(100, 140)]
    state = FloorState(parked=[Parked(ticket="56", hours=1, note=NEEDS_A_PERSON, holds=40,
                                      behind=behind)])
    detail = next(f for f in watch(state) if f.kind == HELD_QUEUE).detail
    assert "#100" in detail and f"#{100 + HELD_NAMED - 1}" in detail
    assert f"#{100 + HELD_NAMED}," not in detail and f"#{139}" not in detail
    assert f"(+{40 - HELD_NAMED})" in detail, detail


def test_the_round_hands_the_oldest_stop_the_cards_it_holds():
    """…when it keeps its place: the factory tries it again by itself."""
    parked = [Parked(ticket="55", hours=1, note="x", kind="self_healing"),
              Parked(ticket="56", hours=9, note="y", kind="rate_limit")]
    what_the_oldest_stop_holds(parked, ["57", "58", "59"])
    assert (parked[1].holds, parked[1].behind) == (3, ["57", "58", "59"])
    assert (parked[0].holds, parked[0].behind) == (0, []), "only the oldest stop holds the queue"
    nothing = [Parked(ticket="56", hours=9, note="y")]
    what_the_oldest_stop_holds(nothing, [])
    assert (nothing[0].holds, nothing[0].behind) == (0, [])


def test_behind_a_stop_that_waits_for_a_person_wait_only_the_cards_that_depend_on_it():
    """ADR-0065: it holds no place in the lane, so the rest of the queue starts."""
    parked = [Parked(ticket="56", hours=9, note="y"), Parked(ticket="60", hours=2, note="z")]
    what_the_oldest_stop_holds(parked, ["57", "58", "59"],
                               {"58": ["#56"], "59": ["56", "60"], "61": ["4"]})
    assert (parked[0].holds, parked[0].behind) == (2, ["58", "59"])
    assert (parked[1].holds, parked[1].behind) == (1, ["59"])


def test_a_park_holding_two_cards_is_not_news():
    state = FloorState(parked=[Parked(ticket="56", hours=1, note=NEEDS_A_PERSON, holds=2)])
    assert HELD_QUEUE not in _kinds(watch(state))


def test_a_stop_that_grows_worse_is_said_again():
    held = lambda n: FloorState(parked=[Parked(ticket="56", hours=1, note=NEEDS_A_PERSON, holds=n)])  # noqa: E731
    _, seen = worth_saying([f for f in watch(held(5)) if f.kind == HELD_QUEUE], {})
    again, _ = worth_saying([f for f in watch(held(12)) if f.kind == HELD_QUEUE], seen)
    assert _kinds(again) == [HELD_QUEUE]


def test_a_park_that_wakes_by_itself_does_not_claim_the_queue():
    from datetime import UTC, datetime, timedelta

    wakes = (datetime.now(UTC) + timedelta(minutes=20)).isoformat()
    state = FloorState(parked=[Parked(ticket="56", hours=1, note="rate limit", kind="rate_limit",
                                      wakes_at=wakes, holds=6)])
    assert HELD_QUEUE not in _kinds(watch(state)), (
        "a wait the engine owns was announced as a stop a person has to clear")


def test_the_held_queue_is_said_in_the_projects_language():
    state = FloorState(parked=[Parked(ticket="56", hours=1, note=NEEDS_A_PERSON, holds=5)])
    text = report([f for f in watch(state, language="pt-BR") if f.kind == HELD_QUEUE],
                  agent_name="Tech lead", language="pt-BR")
    assert "5 cartões esperam atrás dele" in text and "skip #56" in text


# -- a queued card that will stop -----------------------------------------------------------------

def test_a_queued_card_failing_readiness_is_said_before_it_starts():
    state = FloorState(queued=["91", "92"],
                       will_stop=[WillStop(ticket="91", title="Import the B8 table",
                                           reason="It cannot start yet: it cites table B8 of "
                                                  "the decision package, which the builder "
                                                  "cannot open.")])
    found = [f for f in watch(state) if f.kind == WILL_STOP]
    assert len(found) == 1 and found[0].ticket == "91"
    assert "table B8" in found[0].detail
    say, remember = worth_saying(found, {})
    assert say == found
    again, _ = worth_saying(found, remember)
    assert again == [], "the same card was announced again in the next round"


def test_what_the_tech_lead_says_first_reads_like_this():
    """Rendered, for the people who read the channel."""
    state = FloorState(
        parked=[Parked(ticket="56", hours=1, note=NEEDS_A_PERSON, holds=5)],
        queued=["57", "58", "59", "60", "91"],
        will_stop=[WillStop(ticket="91", title="Import the B8 table",
                            reason="It cannot start yet: it cites table B8, which the builder "
                                   "cannot open.")])
    text = report(watch(state), agent_name="Tech lead")
    print("\n" + text)
    assert "#56" in text and "#91" in text and "5 cards" in text


# -- the seam to readiness ------------------------------------------------------------------------

class _Card:
    def __init__(self, ref, title="t"):
        self.id, self.title, self.state = ref, title, "open"
        self.acceptance_criteria, self.depends_on = [], []


class _Problem:
    def __init__(self, kind):
        self.kind, self.refs, self.text = kind, ("B8",), "cites B8"


class _FakeReadiness:
    START_BLOCKS = frozenset({"uncited_material"})

    def readiness(self, card, siblings=(), board=None, gates=None, builder_reach=None):
        return [_Problem("uncited_material")] if card.id == "91" else [_Problem("warn_only")]

    def start_reason(self, problems, language=None):
        return "It cannot start yet: it cites B8."


def test_a_card_failing_the_start_gate_is_returned_by_the_seam(monkeypatch):
    monkeypatch.setattr(sight, "_readiness_module", lambda: _FakeReadiness())
    got = sight.queue_not_ready(None, [_Card("91"), _Card("92")])
    assert [(n.ref, n.reason) for n in got] == [("91", "It cannot start yet: it cites B8.")]


def test_without_the_readiness_module_the_seam_says_nothing_will_stop(monkeypatch):
    monkeypatch.setattr(sight, "_readiness_module", lambda: None)
    assert sight.queue_not_ready(None, [_Card("91")]) == []


def test_the_seam_finds_nothing_when_the_module_is_not_installed():
    import importlib.util

    if importlib.util.find_spec("beeverforge.product.readiness") is not None:
        pytest.skip("readiness is merged here; the absence is proven through the monkeypatch")
    assert sight.queue_not_ready(None, [_Card("91")]) == []


def test_a_readiness_that_raises_is_logged_and_is_not_a_verdict(monkeypatch, caplog):
    class Broken:
        START_BLOCKS = frozenset()

        def readiness(self, *a, **k):
            raise RuntimeError("boom")

    monkeypatch.setattr(sight, "_readiness_module", lambda: Broken())
    with caplog.at_level("WARNING", logger="beeverforge.techlead"):
        assert sight.queue_not_ready(None, [_Card("91")]) == []
    assert "boom" in caplog.text, "a failed read of readiness left no trace"


# -- the facts the Tech Lead is handed -------------------------------------------------------------

def test_the_queue_file_lists_each_card_with_its_verdict_and_what_it_waits_for():
    cards = [_Card("91", "Import the table"), _Card("92", "Report")]
    cards[1].depends_on = ["91"]
    text = sight.render_queue(cards, {"91": "It cannot start yet: it cites B8."})
    assert "#91" in text and "cannot start yet" in text
    assert "#92" in text and "ready" in text.lower()
    edges = sight.render_edges(cards)
    assert "#92" in edges and "#91" in edges and "waits" in edges.lower()


def test_what_a_park_holds_behind_it_is_a_file():
    text = sight.render_holds([{"issue": "56", "title": "Export", "waiting": "a decision"}])
    assert "#56" in text and "waiting on a decision" in text
    assert "holds no place in the project's lane" in text and "depends on it" in text


def test_an_unreadable_queue_is_a_named_gap_and_never_an_empty_queue():
    text = sight.render_queue(None, {}, why="the board did not answer")
    assert "could not be read" in text and "board did not answer" in text


def test_the_pack_carries_the_queue_the_edges_and_the_product_record(tmp_path):
    record = tmp_path / "record-src"
    (record / "requirements").mkdir(parents=True)
    (record / "requirements" / "REQ-0001.md").write_text("# REQ-1\nThe export has a CSV format.\n")
    root = tmp_path / "checkout"
    root.mkdir()
    into = pack.write_pack(
        root, floor="floor of the project, long enough", board="board of the project", thread="",
        comments={}, verdicts={},
        extras={"queue.md": "# The TO-DO queue\n- #91 ready\n",
                "dependencies.md": "# What waits for what\n- #92 waits for #91\n",
                "holds.md": "# What each stop holds\n- #56 holds 2 cards\n"},
        record=record)
    assert into is not None
    for name in ("queue.md", "dependencies.md", "holds.md", "record/requirements/REQ-0001.md"):
        assert (into / name).is_file(), f"{name} is not in the pack"
    readme = (into / "README.md").read_text()
    assert "queue.md" in readme and "record/requirements/REQ-0001.md" in readme


def test_a_product_record_that_could_not_be_read_is_a_gap_in_the_manifest(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    into = pack.write_pack(root, floor="floor of the project, long enough", board="", thread="",
                           comments={}, verdicts={},
                           gaps=["the product's record could not be read - this is NOT 'the "
                                 "product recorded nothing'"])
    assert "NOT 'the product recorded nothing'" in (into / "README.md").read_text()


def test_the_product_record_is_mounted_from_its_checkout(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    (docs / "requirements").mkdir(parents=True)
    (docs / "requirements" / "REQ-0002.md").write_text("# REQ-2\nDecision: CSV only.\n")
    (docs / "domain").mkdir()
    (docs / "domain" / "glossary.md").write_text("# Glossary\nB8: the table of limits.\n")
    (docs / "secrets").mkdir()
    (docs / "secrets" / "x.md").write_text("not for the Tech Lead")

    class Ctx:
        available = True
        reason = ""
        docs_path = str(docs)
        requirements_dir = "requirements"

    monkeypatch.setattr(sight, "_product_context", lambda project: Ctx())
    got, gaps = sight.product_record_for(object())
    try:
        assert gaps == []
        assert (got / "requirements" / "REQ-0002.md").is_file()
        assert (got / "domain" / "glossary.md").is_file()
        assert not (got / "secrets").exists(), "a folder nobody named was mounted"
    finally:
        sight.discard_record(got)


def test_a_product_that_is_off_is_not_a_gap_but_a_read_that_failed_is(monkeypatch):
    class Off:
        available = False
        reason = "no product module here"
        docs_path = ""
        requirements_dir = "requirements"

    monkeypatch.setattr(sight, "_product_context", lambda project: Off())
    got, gaps = sight.product_record_for(object())
    assert got is None and gaps == []

    def broken(project):
        raise OSError("clone failed")

    monkeypatch.setattr(sight, "_product_context", broken)
    got, gaps = sight.product_record_for(object())
    assert got is None and gaps and "NOT" in gaps[0]


def test_the_guidance_sends_the_tech_lead_to_the_record_before_it_says_it_does_not_know():
    from beeverforge.techlead.conversation import _guidance

    text = _guidance()
    assert "record/" in text and "queue.md" in text and "dependencies.md" in text
    assert "I do not know" in text, "the rule does not name the sentence it forbids"


def test_the_role_file_no_longer_forbids_the_actions_the_catalogue_performs():
    role = Path(__file__).resolve().parents[1] / "beeverforge/org_defaults/roles/techlead.md"
    text = role.read_text(encoding="utf-8")
    assert "Never claim to have taken an action" not in text
    assert "never say you did something you did not" in text.lower()


# -- the seam judges the gate checks ------------------------------------------------------------------

def test_the_seam_hands_the_projects_gates_to_the_check(monkeypatch):
    seen: dict = {}

    class Mod(_FakeReadiness):
        def gates_of(self, manifest):
            return [f"{n}: x" for n in manifest.names]

        def readiness(self, card, siblings=(), board=None, gates=None, builder_reach=None):
            seen["gates"] = gates
            return []

    class Manifest:
        names = ["test", "lint"]

    monkeypatch.setattr(sight, "_readiness_module", lambda: Mod())
    monkeypatch.setattr(sight, "_manifest_of", lambda project: Manifest())
    sight.queue_not_ready(None, [_Card("91")])
    assert seen["gates"] == ["test: x", "lint: x"]


def test_a_layout_card_in_a_project_with_no_browser_gate_will_stop(monkeypatch):
    """The check itself is S1's; here it is the real one when merged, else a stand-in that judges
    the gates it is given: a layout criterion with no browser gate is a card that will stop."""

    class Layout(_FakeReadiness):
        START_BLOCKS = frozenset({"no_check"})

        def gates_of(self, manifest):
            return list(manifest.gates)

        def readiness(self, card, siblings=(), board=None, gates=None, builder_reach=None):
            browser = any("playwright" in g or "e2e" in g for g in gates or [])
            return [] if gates is None or browser else [_Problem("no_check")]

        def start_reason(self, problems, language=None):
            return "It cannot start yet: no check of the project can run its layout criterion."

    class NoBrowser:
        gates = ["test: pytest", "lint: ruff"]

    class WithBrowser:
        gates = ["test: pytest", "e2e: playwright test"]

    monkeypatch.setattr(sight, "_readiness_module", lambda: Layout())
    monkeypatch.setattr(sight, "_manifest_of", lambda project: NoBrowser())
    got = sight.queue_not_ready(None, [_Card("91", "Align the header")])
    assert [n.ref for n in got] == ["91"] and "layout" in got[0].reason
    monkeypatch.setattr(sight, "_manifest_of", lambda project: WithBrowser())
    assert sight.queue_not_ready(None, [_Card("91")]) == []
    state = FloorState(will_stop=[WillStop(ticket="91", reason="layout")])
    assert WILL_STOP in [f.kind for f in watch(state)]


def test_a_manifest_that_cannot_be_read_leaves_the_gates_unjudged_and_says_so(monkeypatch, caplog):
    seen: dict = {}

    class Mod(_FakeReadiness):
        def gates_of(self, manifest):
            raise AssertionError("no manifest to read")

        def readiness(self, card, siblings=(), board=None, gates=None, builder_reach=None):
            seen["gates"] = gates
            return []

    def broken(project):
        raise OSError("no checkout")

    monkeypatch.setattr(sight, "_readiness_module", lambda: Mod())
    monkeypatch.setattr(sight, "_manifest_of", broken)
    with caplog.at_level("WARNING", logger="beeverforge.techlead"):
        sight.queue_not_ready(None, [_Card("91")])
    assert seen["gates"] is None, "an unread manifest was judged as a project with no gates"
    assert "no checkout" in caplog.text


# -- review of #1050: a check that failed is never "ready", and the real check runs ---------------

def _factory_with(monkeypatch, cards, module):
    from beeverforge.techlead import conversation

    # THE QUEUE AS THE PACK READS IT (`sight.queue`, the one order), handed these cards
    monkeypatch.setattr(sight, "queue", lambda project, **_k: sight.Queue(list(cards), {}, ""))
    monkeypatch.setattr(sight, "_readiness_module", lambda: module)
    monkeypatch.setattr(conversation, "tracker_for", lambda project: None)
    monkeypatch.setattr(sight, "product_record_for", lambda project: (None, []))
    sees, _record, _gaps = conversation._whole_factory(None, [], every=[])
    return sees["queue.md"]


def test_a_card_whose_start_check_failed_is_shown_as_not_checked_and_never_as_ready(monkeypatch):
    """The pack's queue is what the Tech Lead reads for "what will start": a card the check could
    not judge is NOT a card the check cleared."""

    class HalfBroken(_FakeReadiness):
        def readiness(self, card, siblings=(), board=None, gates=None, builder_reach=None):
            if card.id == "91":
                raise RuntimeError("the card's body could not be parsed")
            return []

    text = _factory_with(monkeypatch, [_Card("91", "Import"), _Card("92", "Report")],
                         HalfBroken())
    line_91 = next(line for line in text.splitlines() if "#91" in line)
    line_92 = next(line for line in text.splitlines() if "#92" in line)
    assert "ready to start" not in line_91, "a card whose check failed reads as ready to start"
    assert "not checked" in line_91
    assert "ready to start" in line_92


def test_the_seam_says_which_cards_it_judged(monkeypatch):
    class HalfBroken(_FakeReadiness):
        def readiness(self, card, siblings=(), board=None, gates=None, builder_reach=None):
            if card.id == "93":
                raise RuntimeError("boom")
            return super().readiness(card, siblings, board, gates, builder_reach)

    monkeypatch.setattr(sight, "_readiness_module", lambda: HalfBroken())
    judged: set[str] = set()
    got = sight.queue_not_ready(None, [_Card("91"), _Card("92"), _Card("93")], judged=judged)
    assert [n.ref for n in got] == ["91"]
    assert judged == {"91", "92"}, "a card whose check raised was counted as judged"


def test_a_card_cleared_without_the_projects_gates_is_not_called_ready(monkeypatch):
    """Gates unread (the manifest could not be synced): a layout card may still be one no check can
    run, so "nothing found" is not a clearance."""

    class Mod(_FakeReadiness):
        def gates_of(self, manifest):
            return []

        def readiness(self, card, siblings=(), board=None, gates=None, builder_reach=None):
            return []

    def broken(project):
        raise OSError("no checkout")

    monkeypatch.setattr(sight, "_manifest_of", broken)
    text = _factory_with(monkeypatch, [_Card("92", "Report")], Mod())
    assert "ready to start" not in text and "not checked" in text


def test_the_real_start_check_runs_through_the_seam_on_a_real_card(monkeypatch):
    """No stand-in: `product.readiness` itself, on the contract `Ticket` the tracker returns.

    THE CARD IT STOPS DECLARES A PROOF THE PROJECT CANNOT RUN (a browser gate, where the project
    has only its tests): the start check refuses a card for what it declares, and rehearses one it
    only suspects (ADR-0054, "the contract refuses a card only for what it declares")."""
    from types import SimpleNamespace

    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
    from beeverforge.product import readiness
    from beeverforge.runtime import repo_cache

    assert sight._readiness_module() is readiness
    layout = "The two panels are aligned in the layout of the dashboard."
    cited = Ticket(id="#91", title="Align the panels", repo="acme/app",
                   objective="Line the two panels up.",
                   acceptance_criteria=[AcceptanceCriterion(text=layout,
                                                            verified_by="gate:browser")])
    plain = Ticket(id="#92", title="Report the totals", repo="acme/app",
                   objective="Show the monthly totals.",
                   acceptance_criteria=[AcceptanceCriterion(
                       text="The report lists one row per month.",
                       verified_by="test: tests/test_report.py")])
    manifest = SimpleNamespace(validation={"test": "pytest -q"}, components={})
    monkeypatch.setattr(sight, "_manifest_of", lambda project: manifest)
    # these cards name no document of the product, and the suite reaches no network
    monkeypatch.setattr(sight, "_product_reach", lambda project: None)
    monkeypatch.setattr(repo_cache.RepoCache, "sync", lambda self, *a, **k: None)

    judged: set[str] = set()
    got = sight.queue_not_ready(None, [cited, plain], language="en", judged=judged)

    assert [n.ref for n in got] == ["91"], "the real check did not stop the card no gate proves"
    assert got[0].reason.startswith("It cannot start yet") and "layout" in got[0].reason, got
    assert judged == {"91", "92"}, "the real check raised on a real card"
    text = sight.render_queue([cited, plain], {n.ref: n.reason for n in got}, judged=judged)
    # the line carries the card's number in the order before its verdict (the one queue order)
    assert "#92 Report the totals: No. 2; ready to start" in text


def test_a_tracker_that_cannot_be_reached_is_a_named_gap_in_the_queue(monkeypatch, caplog):
    from types import SimpleNamespace

    from beeverforge.product import board, queue
    from beeverforge.techlead import conversation

    monkeypatch.setattr(board, "read_board", lambda project, token=None, **_k: ([], None))
    monkeypatch.setattr(board, "stages_for", lambda project, tickets, token=None, **_k: None)
    monkeypatch.setattr(queue, "readiness",
                        lambda tickets, stages=None, **_k: SimpleNamespace(todo=[91]))
    # no board to ask for its pickup column: the queue reads the board's order, as it does there
    monkeypatch.setattr(sight, "_pickup_column", lambda project, token: (None, "no board"))

    def boom(project):
        raise RuntimeError("no tracker credential")

    monkeypatch.setattr(conversation, "tracker_for", boom)
    with caplog.at_level("WARNING", logger="beeverforge.techlead"):
        cards, why = sight.todo_cards(SimpleNamespace(name="podbeam"))
    assert cards is None and "no tracker credential" in why
    assert "no tracker credential" in caplog.text
