"""A card waits while a running card touches the same areas (#1163, part b of #1162).

With a lane above one the queue started the next card in board order, even when it would change
the files a running card is changing. Now a card whose areas overlap those of a card that runs (or
is parked with its pull request open: the job holds its lane until the merge, ADR-0007) is held,
and the next card that does not overlap starts in the free place.

The pure decision is `runtime/overlap.py`; the last rows run the shipped `scan_todo` over a real
local board, the engine's list of running jobs being the only double.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from beeverforge import areas
from beeverforge.runtime import lanes, overlap
from beeverforge.runtime.temporal import activities as act

U = areas.UNKNOWN


# ── the decision, pure ──────────────────────────────────────────────────────────────────────────

def test_a_card_in_the_area_of_a_running_card_is_held_and_the_next_disjoint_card_starts():
    kept, held = overlap.decide(["Y", "Z"], ["X"], {"X": ["a"], "Y": ["a"], "Z": ["b"]})

    assert kept == ["Z"]
    assert held == {"Y": overlap.Hold(behind="X", area="a")}


def test_the_hold_names_the_first_area_both_touch():
    _, held = overlap.decide(["Y"], ["X"], {"X": ["c", "a", "b"], "Y": ["b", "a"]})

    assert held["Y"] == overlap.Hold(behind="X", area="b")  # the waiting card's first that X has


def test_a_running_card_later_in_the_order_holds_an_earlier_card_and_is_not_held_itself():
    """A running card can still sit in the queue (its card stays in TO-DO until its job moves it,
    or a person drags a parked card back), and it can sit BEHIND a card that overlaps it."""
    kept, held = overlap.decide(["A", "R", "Z"], ["R"], {"A": ["a"], "R": ["a"], "Z": ["b"]})

    assert kept == ["Z"]
    assert held == {"A": overlap.Hold(behind="R", area="a")}


def test_a_card_that_starts_in_this_scan_holds_the_card_after_it_that_overlaps_it():
    kept, held = overlap.decide(["Y", "Z"], [], {"Y": ["a"], "Z": ["a", "b"]})

    assert kept == ["Y"]
    assert held == {"Z": overlap.Hold(behind="Y", area="a")}


def test_a_card_with_unknown_areas_never_starts_beside_another_card():
    kept, held = overlap.decide(["Y", "Z"], ["X"], {"X": ["a"], "Y": [U], "Z": ["b"]})

    assert kept == ["Z"]
    assert held == {"Y": overlap.Hold(behind="X", area=U)}


def test_no_card_starts_beside_a_running_card_with_unknown_areas():
    kept, held = overlap.decide(["Y", "Z"], ["X"], {"X": [U], "Y": ["a"], "Z": ["b"]})

    assert kept == []
    assert held == {"Y": overlap.Hold(behind="X", area=U), "Z": overlap.Hold(behind="X", area=U)}


def test_a_card_whose_running_neighbour_cannot_be_read_is_held_and_says_so():
    kept, held = overlap.decide(["Y"], ["X"], {"X": None, "Y": ["a"]})

    assert kept == []
    assert held == {"Y": overlap.Hold(behind="X", area=overlap.UNREAD, unread="X")}


def test_a_card_that_cannot_be_read_is_held_when_something_is_ahead_of_it():
    kept, held = overlap.decide(["Y"], ["X"], {"X": ["a"], "Y": None})

    assert kept == []
    assert held["Y"] == overlap.Hold(behind="X", area=overlap.UNREAD, unread="Y")


def test_a_card_that_depends_on_a_held_card_never_goes_before_it():
    """Y waits behind X and Z depends on Y: Z does not start, though it touches nothing running."""
    kept, held = overlap.decide(["Y", "Z", "W"], ["X"],
                                {"X": ["a"], "Y": ["a"], "Z": ["b"], "W": ["c"]},
                                depends_on={"Z": ["Y"]})

    assert kept == ["W"]
    assert list(held) == ["Y"]


def test_a_card_that_depends_on_a_held_card_is_dropped_down_a_chain():
    kept, _ = overlap.decide(["Y", "Z", "W"], ["X"],
                             {"X": ["a"], "Y": ["a"], "Z": ["b"], "W": ["c"]},
                             depends_on={"Z": ["#Y"], "W": ["Z"]})

    assert kept == []


def test_an_urgent_card_that_overlaps_waits_like_any_other():
    """The order given is the pickup order, `pickup_priority` already applied: the urgent card is
    first, overlaps the running one, and waits; the card after it starts."""
    kept, held = overlap.decide(["urgent", "plain"], ["X"],
                                {"X": ["a"], "urgent": ["a"], "plain": ["b"]})

    assert kept == ["plain"]
    assert "urgent" in held


def test_the_urgent_card_that_does_not_overlap_goes_first_and_holds_the_one_that_does():
    kept, held = overlap.decide(["urgent", "plain"], [], {"urgent": ["a"], "plain": ["a"]})

    assert kept == ["urgent"]
    assert held["plain"].behind == "urgent"


# ── a card's areas, as the scan holds it ────────────────────────────────────────────────────────

MAP = {"api": ["api/**"], "web": ["web/**"]}


def _a_card(raw: str, objective: str = "Change web/page.tsx"):
    return SimpleNamespace(raw=raw, objective=objective, acceptance_criteria=[])


def test_a_persons_areas_win_over_what_the_text_names():
    assert areas.of_card(_a_card("---\nareas: [api]\n---\nx"), MAP) == ["api"]


def test_the_sizers_record_wins_over_what_the_text_names():
    raw = areas.with_record("x", areas.Found(["api"], "sizer"))

    assert areas.of_card(_a_card(raw), MAP) == ["api"]


def test_a_card_with_no_record_is_read_against_the_map():
    assert areas.of_card(_a_card("x"), MAP) == ["web"]


def test_with_no_map_known_the_record_on_the_card_is_all_there_is():
    assert areas.of_card(_a_card("x"), None) == [U]
    assert areas.of_card(_a_card("---\nareas: [api]\n---\nx"), None) == ["api"]


# ── the setting ─────────────────────────────────────────────────────────────────────────────────

def test_the_hold_is_on_by_default_when_the_lane_is_more_than_one():
    assert overlap.is_on(SimpleNamespace(hold_overlap=None), lane=2) is True
    assert overlap.is_on(SimpleNamespace(), lane=3) is True


def test_the_setting_turns_the_hold_off():
    assert overlap.is_on(SimpleNamespace(hold_overlap=False), lane=2) is False


def test_with_one_lane_the_setting_has_no_effect():
    assert overlap.is_on(SimpleNamespace(hold_overlap=True), lane=1) is False
    assert overlap.is_on(SimpleNamespace(hold_overlap=None), lane=1) is False


def test_the_project_leaves_the_setting_unset_which_holds_and_takes_false_to_turn_it_off():
    from beeverforge.contracts.project import Project, ProviderRef

    base = dict(name="p", repo_path="/x", tracker=ProviderRef(kind="local", repo="p", options={}))

    assert Project(**base).hold_overlap is None
    assert overlap.is_on(Project(**base), lane=2) is True  # unset is ON
    assert Project(**base, hold_overlap=False).hold_overlap is False
    assert overlap.is_on(Project(**base, hold_overlap=False), lane=2) is False


# ── what the waiting card says ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language,words", [("en", ("#58", "#56", "api")),
                                            ("pt-BR", ("#58", "#56", "api"))])
def test_the_waiting_card_says_which_card_and_which_area_it_waits_behind(language, words):
    said = lanes.said_overlaps("shop", "58", "56", "api", language=language)

    assert all(w in said for w in words)
    assert said.count(".") == 1  # one sentence


def test_the_two_languages_say_it_differently():
    assert (lanes.said_overlaps("shop", "58", "56", "api", language="en")
            != lanes.said_overlaps("shop", "58", "56", "api", language="pt-BR"))


@pytest.mark.parametrize("language,not_known,not_read", [
    ("en", "the areas of one of them are not known", "the areas of #{unread} could not be read"),
    ("pt-BR", "as áreas de um dos dois não são conhecidas",
     "as áreas de #{unread} não puderam ser lidas"),
])
def test_unknown_and_unread_areas_are_said_as_such(language, not_known, not_read):
    unknown = lanes.said_overlaps("shop", "58", "56", U, language=language)
    unread_behind = lanes.said_overlaps("shop", "58", "56", overlap.UNREAD, unread="56",
                                        language=language)
    unread_itself = lanes.said_overlaps("shop", "58", "56", overlap.UNREAD, unread="58",
                                        language=language)

    assert not_known in unknown and "#58" in unknown and "#56" in unknown
    # THE CARD THAT COULD NOT BE READ IS NAMED: the running one, or the waiting card itself
    assert not_read.format(unread="56") in unread_behind
    assert not_read.format(unread="58") in unread_itself
    assert len({unknown, unread_behind, unread_itself}) == 3
    for text in (unknown, unread_behind, unread_itself):
        assert text.count(".") == 1  # one sentence


def test_the_two_languages_say_unknown_and_unread_differently():
    for area, unread in ((U, ""), (overlap.UNREAD, "56")):
        en = lanes.said_overlaps("shop", "58", "56", area, unread=unread, language="en")
        pt = lanes.said_overlaps("shop", "58", "56", area, unread=unread, language="pt-BR")
        assert en != pt
        assert "está esperando atrás de #56" in pt and "is waiting behind #56" in en


def test_the_board_shows_an_overlap_as_waiting_not_parked(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path))
    lanes.record("shop", {"58": ["56"]}, {"58": overlap.Hold(behind="56", area="api")})
    jobs = [{"project": "shop", "status": "running", "issue": "56"}]

    shown = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                          overlaps=lanes.recorded_overlaps("shop"), language="en")

    assert [w["card"] for w in shown["waiting"]] == ["58"]
    assert shown["waiting"][0]["said"] == lanes.said_overlaps("shop", "58", "56", "api",
                                                              language="en")
    assert shown["parked"] == []


def test_the_floor_says_which_card_waits_for_a_card_it_depends_on(monkeypatch, tmp_path):
    """The hold is said where the lane is (#965), through the floor's own walk: the lane has room,
    and the card does not start until what it needs is done."""
    from beeverforge.floor.ladder import FloorInputs, state

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path))
    lanes.record("shop", {"58": ["56"]}, depends={"58": ["56"], "60": ["51", "57"], "61": ["51"]})
    row = {"name": "shop", "enabled": True, "lane": 1, "lane_waits": lanes.recorded("shop"),
           "lane_depends": lanes.recorded("shop", "depends"), "language": "en"}
    jobs = [{"project": "shop", "status": "running", "issue": issue} for issue in ("56", "61")]

    lane = state(FloorInputs(projects=[row], jobs=jobs), "").per_project["shop"]["lane"]

    assert [(w["card"], w["behind"], w["said"]) for w in lane["waiting"]] == [
        ("58", ["56"], lanes.said_waits("shop", 1, "58", ["56"], language="en")),
        ("60", ["51", "57"], "#60 depends on #51, #57 and starts by itself once that is done.")]
    assert "depende de #51" in lanes.said_depends("60", ["51"], language="pt-BR")


def test_a_lane_wait_is_still_said_as_the_lane_says_it(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path))
    lanes.record("shop", {"58": ["56"]})

    shown = lanes.reading("shop", 1, [], lanes.recorded("shop"),
                          overlaps=lanes.recorded_overlaps("shop"), language="en")

    assert shown["waiting"][0]["said"] == lanes.said_waits("shop", 1, "58", ["56"], language="en")


# ── the shipped scan, over a real local board ───────────────────────────────────────────────────

LANE = "BEEVERFORGE_JOBS_PER_PROJECT"
FLOOR = "BEEVERFORGE_MAX_CONCURRENT_JOBS"
QUEUE = "TO-DO"


class _Engine:
    """The engine's visibility list of running jobs: the only double the scan has."""

    def __init__(self, running: list[str]) -> None:
        self.running = running

    async def list_workflows(self, query: str):
        for wid in self.running:
            yield SimpleNamespace(id=wid)


def _card(area: str | None, *, after: str | None = None) -> str:
    fence = ([] if area is None else [f"areas: [{area}]"]) + ([] if after is None
                                                            else [f'depends_on: ["#{after}"]'])
    return "x" if not fence else "---\n" + "\n".join(fence) + "\n---\nx"


def _a_board(monkeypatch, tmp_path, *, in_todo: dict[str, str | None],
             running: dict[str, str | None], lane: str = "2", hold_overlap=None,
             language: str = "en", dragged_back: tuple[str, ...] = (),
             depends: dict[str, str] | None = None, labels: dict[str, list[str]] | None = None,
             priority: list[str] | None = None):
    """`shop` with a card for each of `running` (not in TO-DO: its job runs) and for each of
    `in_todo`, in that order; the value is the card's `areas:`. The running cards named in
    `dragged_back` are put back in TO-DO after the others, as a person drags a parked card back:
    its job still runs and the card sits in the queue BEHIND the cards of `in_todo`. `depends`
    names, for a card, the card it `depends_on` (made before it); `labels` its labels; `priority`
    the project's `pickup_priority`."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv(LANE, lane)
    monkeypatch.setenv(FLOOR, "6")
    extra = {} if hold_overlap is None else {"hold_overlap": hold_overlap}
    if priority:
        extra["pickup_priority"] = priority
    registry = ProjectRegistry()
    registry.add(Project(name="shop", repo_path=str(tmp_path), language=language,
                         tracker=ProviderRef(kind="local", repo="shop", options={}), **extra))
    project = registry.get("shop")
    LocalBoardSetup().create(project=project, owner="", title="shop", token=None)
    tracker = build_tracker(project)
    board = build_board(project)
    refs: dict[str, str] = {}
    for title, area in [*running.items(), *in_todo.items()]:
        after = (depends or {}).get(title)
        refs[title] = tracker.create_ticket(
            title=title, body=_card(area, after=refs[after] if after else None)).lstrip("#")
        for label in (labels or {}).get(title, []):
            tracker.add_label(refs[title], label)
    for title in [*in_todo, *dragged_back]:
        assert board.set_column(issue=refs[title], issue_url="", name=QUEUE) is True
    monkeypatch.setattr(act, "engine_client",
                        lambda: _Engine([f"beeverforge-shop-{refs[t]}" for t in running]))
    return refs


def _scan() -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(act.scan_todo(ScanInput(project="shop", board_owner="", board_number="",
                                               pickup_status=QUEUE)))


def test_the_pollers_scan_asks_for_the_paths_of_a_card_that_names_none(monkeypatch, tmp_path):
    """The door itself is driven in `test_a_card_with_no_predicted_path_is_predicted_before_it_is_
    held.py`; here, that the shipped scan asks it, and that the next scan starts the card (#134)."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.runtime import endings, ready

    act._PREDICTED.clear()
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": None})
    asked: list[tuple[str, str]] = []

    def door(project, ref, *, by="the workflow"):
        asked.append((ref, by))
        ready.record(project, ready.Verdict(
            card=ref, digest=endings.digest(build_tracker(project).get_ticket(ref)), ready=True,
            touches=("docs/guide.md",)))
        return ready.Ready(ok=True, card=ref)

    monkeypatch.setattr(ready, "before_the_lane", door)

    assert _scan() == []
    for key in list(act._PREDICTED._data):
        act._PREDICTED[key].thread.join(30)
    assert _scan() == [refs["Y"]]
    assert asked == [(refs["Y"], "the scan")]


def test_the_scan_starts_the_disjoint_card_and_leaves_the_overlapping_one_waiting(monkeypatch,
                                                                                tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": "a", "Z": "b"})

    assert _scan() == [refs["Z"]]
    waits = lanes.recorded("shop")
    assert waits == {refs["Y"]: [refs["X"]]}
    assert lanes.recorded_overlaps("shop")[refs["Y"]] == overlap.Hold(behind=refs["X"], area="a")


def test_the_waiting_card_starts_by_itself_once_the_running_card_is_gone(monkeypatch, tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": "a", "Z": "b"})
    assert _scan() == [refs["Z"]]

    monkeypatch.setattr(act, "engine_client", lambda: _Engine([]))  # X's PR was merged or closed

    assert _scan() == [refs["Y"], refs["Z"]]
    assert lanes.recorded("shop") == {}


def test_a_running_card_still_in_todo_holds_the_earlier_card_that_overlaps_it(monkeypatch,
                                                                            tmp_path):
    """R runs in `a` and its card is still in TO-DO, behind A (also `a`) on the board: a lane of
    two has a place free, and A must not take it beside R. R itself is running, not waiting: it is
    neither held nor said as held."""
    refs = _a_board(monkeypatch, tmp_path, running={"R": "a"}, in_todo={"A": "a"},
                    dragged_back=("R",))

    assert _scan() == []
    assert lanes.recorded_overlaps("shop") == {refs["A"]: overlap.Hold(behind=refs["R"], area="a")}
    assert refs["R"] not in lanes.recorded("shop")


def test_a_running_card_handed_in_with_the_queue_still_holds_the_card_before_it(monkeypatch,
                                                                              tmp_path):
    """The hold's own contract, whoever calls it: a card that is both running and in the queue,
    BEHIND the card that overlaps it, holds that card all the same (the poller and the button cut
    such cards out first, so only a direct call shows it)."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.registry import ProjectRegistry

    refs = _a_board(monkeypatch, tmp_path, running={}, in_todo={"A": "a", "R": "a"})
    project = ProjectRegistry().get("shop")
    tracker = build_tracker(project)
    read = {r: tracker.get_ticket(r) for r in refs.values()}

    kept, held = asyncio.run(act.not_beside_an_overlapping_card(
        project, 2, [refs["R"]], [refs["A"], refs["R"]], read, tracker=tracker,
        queue_map=act._QueueMap({}, [], [], {})))

    assert kept == [] and held == {refs["A"]: overlap.Hold(behind=refs["R"], area="a")}


def test_a_card_that_depends_on_a_held_card_does_not_start_through_the_scan(monkeypatch,
                                                                           tmp_path):
    """Y waits behind X (both `a`); Z (`b`) depends on Y and touches nothing running, yet it does
    not go first; W (`c`) depends on nothing and starts. Z waits for Y, not for an overlap."""
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"},
                    in_todo={"Y": "a", "Z": "b", "W": "c"}, depends={"Z": "Y"}, lane="3")

    assert _scan() == [refs["W"]]
    holds = lanes.recorded_overlaps("shop")
    assert holds == {refs["Y"]: overlap.Hold(behind=refs["X"], area="a")}
    assert refs["Z"] not in holds


def test_an_urgent_card_that_overlaps_a_running_card_waits_through_the_scan(monkeypatch,
                                                                            tmp_path):
    """`pickup_priority` puts the urgent card first; it overlaps the running card and waits like
    any other, and the plain card after it starts."""
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"},
                    in_todo={"plain": "b", "urgent": "a"}, labels={"urgent": ["urgent"]},
                    priority=["urgent"])

    assert _scan() == [refs["plain"]]
    assert lanes.recorded_overlaps("shop") == {refs["urgent"]: overlap.Hold(behind=refs["X"],
                                                                            area="a")}


def test_the_urgent_card_goes_first_through_the_scan_and_holds_the_one_that_overlaps_it(
        monkeypatch, tmp_path):
    """The order comes before the hold: the urgent card, last on the board, starts, and the plain
    card before it on the board waits behind it — not the other way round."""
    refs = _a_board(monkeypatch, tmp_path, running={},
                    in_todo={"plain": "a", "urgent": "a"}, labels={"urgent": ["urgent"]},
                    priority=["urgent"])

    assert _scan() == [refs["urgent"]]
    assert lanes.recorded_overlaps("shop") == {refs["plain"]: overlap.Hold(behind=refs["urgent"],
                                                                           area="a")}


def test_a_scan_with_the_setting_off_starts_in_board_order(monkeypatch, tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": "a", "Z": "b"},
                    hold_overlap=False)

    assert _scan() == [refs["Y"]]  # one place free in a lane of two, taken by the first card


def test_a_scan_with_one_lane_is_not_changed_by_the_setting(monkeypatch, tmp_path):
    _a_board(monkeypatch, tmp_path, running={}, in_todo={"Y": "a", "Z": "a"}, lane="1",
             hold_overlap=True)

    assert len(_scan()) == 1
    assert lanes.recorded_overlaps("shop") == {}


def test_a_running_card_with_no_area_holds_every_card_and_is_said_so(monkeypatch, tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"X": None}, in_todo={"Y": "a"})

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[refs["Y"]].area == U


def test_a_running_card_that_cannot_be_read_holds_the_card_and_parks_nothing(monkeypatch,
                                                                            tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": "b"})
    real = act._tracker_for

    def _blind(project):
        tracker = real(project)

        class _Tracker:
            def __getattr__(self, name):
                return getattr(tracker, name)

            def get_ticket(self, ref):
                if str(ref).lstrip("#") == refs["X"]:
                    raise OSError("the tracker did not answer")
                return tracker.get_ticket(ref)

        return _Tracker()

    monkeypatch.setattr(act, "_tracker_for", _blind)

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[refs["Y"]] == overlap.Hold(
        behind=refs["X"], area=overlap.UNREAD, unread=refs["X"])


def test_the_record_the_board_reads_is_json_and_survives_a_reread(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path))
    lanes.record("shop", {"5": ["4"], "6": ["4"]},
                 {"5": overlap.Hold(behind="4", area="web"),
                  "6": overlap.Hold(behind="4", area=overlap.UNREAD, unread="4")})

    data = json.loads((tmp_path / "lanes" / "shop.json").read_text())

    assert data["overlaps"]["5"] == {"behind": "4", "area": "web", "unread": ""}
    assert lanes.recorded_overlaps("shop") == {
        "5": overlap.Hold(behind="4", area="web"),
        "6": overlap.Hold(behind="4", area=overlap.UNREAD, unread="4")}


def test_the_board_names_the_card_that_could_not_be_read(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path))
    lanes.record("shop", {"58": ["56"]},
                 {"58": overlap.Hold(behind="56", area=overlap.UNREAD, unread="56")})

    shown = lanes.reading("shop", 2, [{"project": "shop", "status": "running", "issue": "56"}],
                          lanes.recorded("shop"), overlaps=lanes.recorded_overlaps("shop"),
                          language="en")

    assert "the areas of #56 could not be read" in shown["waiting"][0]["said"]


# ── real conditions: a real two-lane project, the real poller read and queue ────────────────────

def test_a_real_two_lane_project_starts_the_disjoint_card_beside_the_first_and_holds_the_other():
    """`local_flow.run_queue`: a real manifest with `api` and `web` areas, a lane of two, three
    cards in TO-DO — two that change `api/` and one that changes `web/` — run through the real
    `scan_todo`. The disjoint card starts beside the first; the overlapping one is held, says
    which card and which area, and starts by itself once the first card is merged."""
    from beeverforge.testing.local_flow import run_queue

    run = run_queue(cards=[("first", "Change api/orders.py"), ("second", "Change api/users.py"),
                           ("third", "Change web/page.tsx")])
    first, second, third = run.refs

    # STARTED BY THE POLLER'S OWN START (`start_jobs`): the engine was asked for these jobs, and
    # nothing else — what the scan returned is not taken as started
    assert run.launched[0] == [f"beeverforge-testbed-{first}", f"beeverforge-testbed-{third}"]
    assert run.started[0] == [first, third]
    assert run.waiting[0] == {second: [first]}
    assert run.holds[0][second].area == "api" and run.holds[0][second].behind == first
    assert run.started[1] == []                      # still held while the first runs
    assert run.started[2] == [second]                # and it starts by itself after the merge
    assert run.launched[2] == [f"beeverforge-testbed-{second}"]


def test_a_real_two_lane_project_with_the_hold_off_starts_in_board_order():
    from beeverforge.testing.local_flow import run_queue

    run = run_queue(cards=[("first", "Change api/orders.py"), ("second", "Change api/users.py"),
                           ("third", "Change web/page.tsx")], hold_overlap=False)
    first, second, _third = run.refs

    assert run.started[0] == [first, second]
    assert run.launched[0] == [f"beeverforge-testbed-{first}", f"beeverforge-testbed-{second}"]
    assert run.holds[0] == {}


# ── the panel's "Scan TO-DO now": the same hold at the other door that starts from the queue ────

def _the_button(monkeypatch, running_ids: list[str]):
    """The panel's scan over the same board: the engine double lists `running_ids` and records
    what the button starts. The door before the lane is answered yes for every card, so what the
    button leaves is the hold's alone."""
    from beeverforge.runtime import ready
    from tests.test_the_action_layer import _AsyncReturns, _FakeTemporalClient

    client = _FakeTemporalClient(running=running_ids)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(client))
    monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                        lambda *_a, **_kw: "beeverforge-python")
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setattr(ready, "before_the_lane", lambda *_a, **_kw: SimpleNamespace(ok=True))
    return client


def _press(by=None):
    from beeverforge import actions

    return asyncio.run(actions.perform("scan", by=by or actions.SYSTEM, project="shop"))


def test_the_scan_button_holds_the_card_beside_the_running_card_and_starts_the_disjoint_one(
        monkeypatch, tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": "a", "Z": "b"})
    engine = _the_button(monkeypatch, [f"beeverforge-shop-{refs['X']}"])

    out = _press()

    assert out.ok, out.message
    assert [wf for wf, _ in engine.launched] == [f"beeverforge-shop-{refs['Z']}"]
    assert refs["Y"] in out.data["skipped"]
    assert lanes.said_overlaps("shop", refs["Y"], refs["X"], "a", language="en") in out.message


def test_the_scan_button_holds_a_running_card_still_in_todo_against_an_earlier_card(
        monkeypatch, tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"R": "a"}, in_todo={"A": "a"},
                    dragged_back=("R",))
    engine = _the_button(monkeypatch, [f"beeverforge-shop-{refs['R']}"])

    out = _press()

    assert out.ok, out.message
    assert engine.launched == []
    assert refs["A"] in out.data["skipped"]


def test_the_scan_button_with_the_setting_off_starts_in_board_order(monkeypatch, tmp_path):
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": "a", "Z": "b"},
                    hold_overlap=False)
    engine = _the_button(monkeypatch, [f"beeverforge-shop-{refs['X']}"])

    out = _press()

    assert out.ok, out.message
    assert [wf for wf, _ in engine.launched] == [f"beeverforge-shop-{refs['Y']}"]
