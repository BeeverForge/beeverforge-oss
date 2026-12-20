"""A card is held for the files it will change, not for the directory they are in (#1304, part a).

With a lane above one, a card's predicted paths — the sizer's recorded paths, else those its text
and contract name — are compared with what the running cards changed on their branches and with
what those predicted. A declared `areas:` map widens a path to its area; a card with `areas:` in
its front matter is compared by those; a directory is compared only with other directories, never
with files beneath it; a card with no predicted path overlaps everything. What a forge or a record
cannot be read counts as unknown, with the reason said. With one lane nothing new is read or
computed.

The scan runs over a real local board, a real manifest and a fake forge — the engine's list of
running jobs is the other double (`tests/test_serial_paths_are_never_touched_by_two_cards_at_once.py`
does the same).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import areas
from beeverforge.runtime import lanes, overlap
from beeverforge.runtime.temporal import activities as act

LANE = "BEEVERFORGE_JOBS_PER_PROJECT"
FLOOR = "BEEVERFORGE_MAX_CONCURRENT_JOBS"
QUEUE = "TO-DO"
U = areas.UNKNOWN


class _Engine:
    def __init__(self, running: list[str]) -> None:
        self.running = running

    async def list_workflows(self, query: str):
        for wid in self.running:
            yield SimpleNamespace(id=wid)


class _Forge:
    """The forge as its contract says it: the pull request of a job's branch, the files of one.
    `files` maps a card's number to the files its pull request touches; `fail` raises from the
    lookup, `files_fail` from the list of files."""

    def __init__(self, files: dict[str, list[str]] | None = None, fail: str = "",
                 files_fail: str = "", unreadable_pr: bool = False) -> None:
        self.files, self.fail, self.asked = files or {}, fail, []
        self.files_fail, self.unreadable_pr = files_fail, unreadable_pr

    def pr_for_head(self, head: str, *, repo: str = ""):
        self.asked.append(head)
        if self.fail:
            raise RuntimeError(self.fail)
        if self.unreadable_pr:
            return None
        number = head.rsplit("/", 1)[-1]
        return f"https://forge/pr/{number}" if number in self.files else ""

    def changed_files(self, *, pr: str):
        from beeverforge.adapters.forge.base import ChangedFile

        if self.files_fail:
            raise RuntimeError(self.files_fail)
        return [ChangedFile(path=p, how="changed") for p in self.files[pr.rsplit("/", 1)[-1]]]


class _ForgeWithoutFileList:
    """A forge row with `pr_for_head` but no `changed_files`, as a shipped row without the
    optional capability: its open pull request says nothing about the files it changed, and it is not
    asked (review F2)."""

    def __init__(self) -> None:
        self.files: dict[str, list[str]] = {}

    def pr_for_head(self, head: str, *, repo: str = ""):
        number = head.rsplit("/", 1)[-1]
        return f"https://forge/pr/{number}" if number in self.files else ""


def _body(text: str, *, areas_: list[str] | None = None) -> str:
    fence = "" if areas_ is None else "---\nareas: [" + ", ".join(areas_) + "]\n---\n"
    return (fence + "## Objective\n" + text
            + "\n## Acceptance Criteria\n- it works\n")


def _a_project(monkeypatch, tmp_path, *, running: dict[str, str] | None = None,
               in_todo: dict[str, str] | None = None, manifest: str = "",
               forge=None, lane: str = "2", language: str = "en", **extra):
    """`shop` on a real local board with a real manifest (`manifest` appended to `version: 1`);
    `running` and `in_todo` map a title to the card's body, the running cards' jobs listed by the
    engine, the only other double."""
    from beeverforge import namespace
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    (tmp_path / namespace.DIR).mkdir(exist_ok=True)
    (tmp_path / namespace.MANIFEST).write_text("version: 1\n" + manifest)
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv(LANE, lane)
    monkeypatch.setenv(FLOOR, "6")
    registry = ProjectRegistry()
    registry.add(Project(name="shop", repo_path=str(tmp_path), language=language,
                         tracker=ProviderRef(kind="local", repo="shop", options={}), **extra))
    project = registry.get("shop")
    LocalBoardSetup().create(project=project, owner="", title="shop", token=None)
    tracker, board = build_tracker(project), build_board(project)
    running, in_todo = running or {}, in_todo or {}
    refs: dict[str, str] = {}
    for title, body in [*running.items(), *in_todo.items()]:
        refs[title] = tracker.create_ticket(title=title, body=body).lstrip("#")
    for title in in_todo:
        assert board.set_column(issue=refs[title], issue_url="", name=QUEUE) is True
    monkeypatch.setattr(act, "engine_client",
                        lambda: _Engine([f"beeverforge-shop-{refs[t]}" for t in running]))
    monkeypatch.setattr(act, "_forge_for", lambda p: forge if forge is not None else _Forge())
    return SimpleNamespace(refs=refs, tracker=tracker, project=project,
                           forge=forge if forge is not None else _Forge())


def _scan() -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(act.scan_todo(ScanInput(project="shop", board_owner="", board_number="",
                                               pickup_status=QUEUE)))


def _record(shop, title: str, *, touches=(), kind=None, digest: str | None = None,
            code_commit: str = "an-older-code-head", context_commit: str = "an-older-context-head",
            at: str = ""):
    from beeverforge.runtime import endings, ready

    ticket = shop.tracker.get_ticket(shop.refs[title])
    ready.record(shop.project, ready.Verdict(
        card=str(ticket.id), digest=digest if digest is not None else endings.digest(ticket),
        ready=True, kind=kind or ready.REHEARSED, code_commit=code_commit,
        context_commit=context_commit, touches=tuple(touches), at=at))


# ── two lanes, no area map: the predicted paths decide ───────────────────────────────────────────

def test_with_two_lanes_and_no_area_map_two_disjoint_predicted_paths_run_side_by_side(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/orders.py"),
        "Second": _body("Change web/page.tsx")})

    assert _scan() == [shop.refs["First"], shop.refs["Second"]]
    assert lanes.recorded_overlaps("shop") == {}


def test_with_two_lanes_and_no_area_map_two_cards_that_share_a_path_do_not_run_side_by_side(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/orders.py"),
        "Second": _body("Change api/orders.py")})

    assert _scan() == [shop.refs["First"]]
    assert lanes.recorded_overlaps("shop") == {
        shop.refs["Second"]: overlap.Hold(behind=shop.refs["First"], area="api/orders.py", path=True)}


def test_two_files_in_one_top_level_directory_run_side_by_side_without_an_area_map(
        monkeypatch, tmp_path):
    """The old default held two cards by their top-level directory; compared by file they run."""
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/order.py"),
        "Second": _body("Change api/order_test.py")})

    assert _scan() == [shop.refs["First"], shop.refs["Second"]]


def test_two_files_with_the_same_name_in_different_directories_run_side_by_side(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/order.py"),
        "Second": _body("Change web/order.py")})

    assert _scan() == [shop.refs["First"], shop.refs["Second"]]


# ── running cards: what their branch changed, and what they predicted ──────────────────────────

def test_a_running_cards_changed_path_on_its_branch_holds_the_card_that_predicts_it(
        monkeypatch, tmp_path):
    forge = _Forge()
    shop = _a_project(monkeypatch, tmp_path, forge=forge,
                      running={"Running": _body("Change web/page.tsx")},
                      in_todo={"Waiting": _body("Change api/orders.py"),
                               "Elsewhere": _body("Change docs/guide.md")})
    forge.files[shop.refs["Running"]] = ["api/orders.py", "web/page.tsx"]

    assert _scan() == [shop.refs["Elsewhere"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area="api/orders.py", path=True)


def test_a_running_cards_predicted_path_holds_a_waiting_card_with_no_pull_request_yet(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": _body("Change api/orders.py")},
                      in_todo={"Waiting": _body("Change api/orders.py")})

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area="api/orders.py", path=True)


# ── a declared map, and a person's areas ────────────────────────────────────────────────────────

def test_a_declared_areas_map_widens_a_predicted_path_to_its_area(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      manifest="areas:\n  api: ['api/**']\n  web: ['web/**']\n",
                      running={"Running": _body("Change api/orders.py")},
                      in_todo={"Waiting": _body("Change api/users.py"),
                               "Elsewhere": _body("Change web/page.tsx")})

    assert _scan() == [shop.refs["Elsewhere"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area="api")


def test_a_card_with_areas_in_its_front_matter_is_compared_by_those_not_its_text(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      running={"Running": _body("Change api/orders.py")},
                      in_todo={"Mine": _body("Change web/page.tsx", areas_=["api"]),
                               "Plain": _body("Change api/users.py")})

    assert _scan() == [shop.refs["Plain"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Mine"]] == overlap.Hold(
        behind=shop.refs["Running"], area="api")


def test_a_top_level_directory_another_card_names_meets_a_persons_area_of_that_name(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      running={"Running": _body("Change web/page.tsx", areas_=["migrations"])},
                      in_todo={"Waiting": _body("Change migrations/")})

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area="migrations")


def test_a_card_whose_text_names_a_top_level_directory_is_recorded_with_its_own_area(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={"Migrate": _body("Change migrations/")})

    assert _scan() == [shop.refs["Migrate"]]
    card = shop.tracker.get_ticket(shop.refs["Migrate"])
    assert areas.record_of(card.raw) == (["migrations"], "text")


# ── no prediction, and a directory prediction ────────────────────────────────────────────────────

def test_a_card_with_no_predicted_path_overlaps_everything_and_is_said_unknown(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      running={"Running": _body("Make it faster")},
                      in_todo={"Waiting": _body("Change web/page.tsx")})

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area=U)


def test_a_directory_prediction_is_not_compared_with_files_beneath_it(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      running={"Running": _body("Change tests/")},
                      in_todo={"File": _body("Change tests/test_x.py")})

    assert _scan() == [shop.refs["File"]]
    assert lanes.recorded_overlaps("shop") == {}


def test_a_directory_prediction_is_compared_with_the_same_directory_another_names(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      running={"Running": _body("Change tests/")},
                      in_todo={"Also": _body("Change tests/")})

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["Also"]] == overlap.Hold(
        behind=shop.refs["Running"], area="tests/", path=True)


# ── the sizer's paths, kept for the digest and outliving a move of the commits ──────────────────

def test_the_sizers_recorded_paths_are_used_for_the_cards_digest_though_the_commits_moved(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": _body("Change web/page.tsx")},
                      in_todo={"Waiting": _body("Change api/orders.py")})
    _record(shop, "Running", touches=["api/orders.py"])

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area="api/orders.py", path=True)


def test_a_later_verdict_without_touches_does_not_hide_the_sizers_paths(monkeypatch, tmp_path):
    """A verdict recorded after a merge moved the commits can lack `touches` (`NOT_REHEARSED`, for
    example a door in shadow that could not run): the sizer's paths for the card's digest stay
    (review F4)."""
    from beeverforge.runtime import ready

    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": _body("Change web/page.tsx")},
                      in_todo={"Waiting": _body("Change api/orders.py")})
    _record(shop, "Running", touches=["api/orders.py"], at="2026-12-20T00:00:00+00:00")
    _record(shop, "Running", kind=ready.NOT_REHEARSED, at="2026-12-20T00:01:00+00:00")

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area="api/orders.py", path=True)


def test_the_sizers_recorded_paths_for_another_digest_are_not_used(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": _body("Change web/page.tsx")},
                      in_todo={"Waiting": _body("Change api/orders.py")})
    _record(shop, "Running", touches=["api/orders.py"], digest="another-cards-digest")

    assert _scan() == [shop.refs["Waiting"]]


def test_a_card_admitted_by_its_contract_has_the_paths_its_contract_and_text_name(
        monkeypatch, tmp_path):
    contract_body = ("---\nneeds:\n  - ['code:api/orders.py']\nproves_with:\n  - 'true'\n---\n"
                     "## Objective\nChange web/page.tsx\n"
                     "## Acceptance Criteria\n- it works\n")
    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": contract_body},
                      in_todo={"ByContract": _body("Change api/orders.py"),
                               "ByText": _body("Change web/page.tsx")})
    _record(shop, "Running", kind="contract")

    assert _scan() == []
    holds = lanes.recorded_overlaps("shop")
    assert holds[shop.refs["ByContract"]] == overlap.Hold(behind=shop.refs["Running"],
                                                          area="api/orders.py", path=True)
    assert holds[shop.refs["ByText"]] == overlap.Hold(behind=shop.refs["Running"],
                                                      area="web/page.tsx", path=True)


# ── the declared map when the manifest cannot be read (review F3) ───────────────────────────────

def test_a_manifest_that_cannot_be_read_does_not_compare_paths_more_finely_than_its_areas_map(
        monkeypatch, tmp_path):
    """The manifest declares `api: ['api/**']`; its read fails. Two cards changing different files
    under `api/` are not compared file by file: the map is not known, so they are not finer than
    the declared map (review F3)."""
    shop = _a_project(monkeypatch, tmp_path, manifest="areas:\n  api: ['api/**']\n",
                      in_todo={"First": _body("Change api/a.py"),
                               "Second": _body("Change api/b.py")})

    def unreadable(project):
        raise TimeoutError("the manifest read timed out")

    monkeypatch.setattr("beeverforge.loader.load_manifest", unreadable)

    assert _scan() == [shop.refs["First"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Second"]] == overlap.Hold(
        behind=shop.refs["First"], area=U)


def test_with_the_manifest_unreadable_a_cards_recorded_area_is_still_used(monkeypatch, tmp_path):
    """The areas an earlier scan recorded on the card (`areas_found`, `areas_source`) are all there
    is when the map cannot be read, as `of_card(card, None)` read them before (review F3): two
    cards with the recorded area `api` are held behind each other."""
    from beeverforge import areas as _areas

    def recorded(text):
        return _areas.with_record(_body(text), _areas.Found(["api"], "text"))

    shop = _a_project(monkeypatch, tmp_path, manifest="areas:\n  api: ['api/**']\n",
                      in_todo={"First": recorded("Change api/a.py"),
                               "Second": recorded("Change api/b.py")})

    def unreadable(project):
        raise TimeoutError("the manifest read timed out")

    monkeypatch.setattr("beeverforge.loader.load_manifest", unreadable)

    assert _scan() == [shop.refs["First"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Second"]] == overlap.Hold(
        behind=shop.refs["First"], area="api")


# ── a forge without a file list (review F2) ─────────────────────────────────────────────────────

def test_a_forge_without_a_file_list_is_compared_by_predicted_paths_not_held_as_unknown(
        monkeypatch, tmp_path):
    forge = _ForgeWithoutFileList()
    shop = _a_project(monkeypatch, tmp_path, forge=forge,
                      running={"Running": _body("Change api/orders.py")},
                      in_todo={"Waiting": _body("Change api/orders.py"),
                               "Elsewhere": _body("Change docs/guide.md")})
    forge.files[shop.refs["Running"]] = ["api/orders.py"]

    assert _scan() == [shop.refs["Elsewhere"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Waiting"]] == overlap.Hold(
        behind=shop.refs["Running"], area="api/orders.py", path=True)


def test_a_forge_without_a_file_list_does_not_hold_a_card_on_a_serial_path_it_did_not_change(
        monkeypatch, tmp_path):
    forge = _ForgeWithoutFileList()
    shop = _a_project(monkeypatch, tmp_path, forge=forge,
                      manifest="serial_paths: ['shared/**']\n",
                      running={"Running": _body("Change web/page.tsx")},
                      in_todo={"Waiting": _body("Change shared/x.py")})
    forge.files[shop.refs["Running"]] = ["web/page.tsx"]

    assert _scan() == [shop.refs["Waiting"]]


# ── a read that fails is unknown, with the reason said ──────────────────────────────────────────

@pytest.mark.parametrize("how,cause,phrase", [
    ("forge", "forge", "the forge did not answer what"),
    ("none", "forge", "the forge did not answer what"),
    ("files", "files", "the files of the pull request of"),
])
def test_a_forge_read_that_fails_counts_as_unknown_and_says_the_reason(monkeypatch, tmp_path,
                                                                         how, cause, phrase):
    forge = (_Forge(fail="forge is down") if how == "forge" else
             _Forge(unreadable_pr=True) if how == "none" else _Forge(files_fail="no list"))
    shop = _a_project(monkeypatch, tmp_path, forge=forge,
                      running={"Running": _body("Change api/orders.py")},
                      in_todo={"Waiting": _body("Change web/page.tsx")})
    if how == "files":
        forge.files[shop.refs["Running"]] = ["api/orders.py"]

    assert _scan() == []
    hold = lanes.recorded_overlaps("shop")[shop.refs["Waiting"]]
    assert (hold.area, hold.cause) == (U, cause)
    jobs = [{"project": "shop", "status": "running", "issue": shop.refs["Running"]}]
    said = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                         overlaps=lanes.recorded_overlaps("shop"), language="en")["waiting"][0]
    assert phrase in said["said"]


def test_a_record_that_cannot_be_read_counts_as_unknown_and_says_the_reason(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": _body("Change api/orders.py")},
                      in_todo={"Waiting": _body("Change web/page.tsx")})

    def unreadable(project, refs):
        raise RuntimeError("the readiness store did not answer")

    monkeypatch.setattr("beeverforge.runtime.ready.verdicts_of", unreadable)

    assert _scan() == []
    hold = lanes.recorded_overlaps("shop")[shop.refs["Waiting"]]
    assert (hold.area, hold.cause) == (U, "record")
    jobs = [{"project": "shop", "status": "running", "issue": shop.refs["Running"]}]
    en = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                       overlaps=lanes.recorded_overlaps("shop"), language="en")["waiting"][0]
    pt = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                       overlaps=lanes.recorded_overlaps("shop"), language="pt-BR")["waiting"][0]
    assert "the record of what" in en["said"] and "o registro do que" in pt["said"]


def test_a_hold_whose_unknown_reason_is_the_waiting_cards_record_names_that_card(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": _body("Change web/page.tsx", areas_=["api"])},
                      in_todo={"Waiting": _body("Change api/orders.py")})

    def unreadable(project, refs):
        raise RuntimeError("the readiness store did not answer")

    monkeypatch.setattr("beeverforge.runtime.ready.verdicts_of", unreadable)

    assert _scan() == []
    hold = lanes.recorded_overlaps("shop")[shop.refs["Waiting"]]
    assert (hold.area, hold.cause, hold.unread) == (U, "record", shop.refs["Waiting"])
    jobs = [{"project": "shop", "status": "running", "issue": shop.refs["Running"]}]
    en = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                       overlaps=lanes.recorded_overlaps("shop"), language="en")["waiting"][0]
    pt = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                       overlaps=lanes.recorded_overlaps("shop"), language="pt-BR")["waiting"][0]
    assert f"the record of what #{shop.refs['Waiting']} is predicted to touch" in en["said"]
    assert f"o registro do que #{shop.refs['Waiting']} deve alterar" in pt["said"]


def test_a_path_hold_sentence_says_the_same_path_not_the_same_area(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, forge=_Forge(),
                      running={"Running": _body("Change api/orders.py")},
                      in_todo={"Waiting": _body("Change api/orders.py")})

    assert _scan() == []
    hold = lanes.recorded_overlaps("shop")[shop.refs["Waiting"]]
    assert hold.path is True and hold.area == "api/orders.py"
    jobs = [{"project": "shop", "status": "running", "issue": shop.refs["Running"]}]
    en = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                       overlaps=lanes.recorded_overlaps("shop"), language="en")["waiting"][0]
    pt = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                       overlaps=lanes.recorded_overlaps("shop"), language="pt-BR")["waiting"][0]
    assert "does not start two cards that change the same path" in en["said"]
    assert "não inicia dois cartões que mudam o mesmo caminho" in pt["said"]
    assert "same area" not in en["said"] and "mesma área" not in pt["said"]


# ── one lane: exactly as today, nothing new read or computed ────────────────────────────────────

def test_with_one_lane_nothing_new_is_read_or_computed_and_the_queue_is_as_today(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, lane="1",
                      in_todo={"First": _body("Change api/orders.py"),
                               "Second": _body("Change web/page.tsx")})

    def must_not(**kw):
        raise AssertionError("a one-lane project read or computed something new")

    monkeypatch.setattr(areas, "prediction_of", lambda *a, **k: must_not())
    monkeypatch.setattr("beeverforge.runtime.ready.verdicts_of",
                        lambda *a, **k: must_not())
    monkeypatch.setattr(act, "_forge_for", lambda p: must_not())

    assert _scan() == [shop.refs["First"]]
    assert lanes.recorded_overlaps("shop") == {}
