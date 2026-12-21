"""The factory learns a repository's hot paths, and a derived file holds no card (#1304, part c).

With the knowledge refresh the factory records the paths changed in at least a set share of the
last N kept changes of the base branch — the numbers, filters and settings of the history reading
(`observability/lane_history.py`) — deterministic, no model, any language and nothing to declare.
A card is taken to touch the hot paths of the directories it predicts, so two cards in one
directory meet on the file most changes pass through; the scan reads the record, the board's lane
reading carries the hot paths and how many cards waited behind each, and the panel's board draws
them. A repository with too little history has none, a history that cannot be read gives none and
says so, and neither is ever a refusal. A path the project declared as a derived file (#1303)
holds no card at the start, hot or not, and a project with one lane reads and computes nothing new.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from beeverforge.observability import lane_history
from beeverforge.runtime import hot_paths, lanes, overlap
from tests import the_git_bed
from tests.test_a_card_is_held_for_the_paths_it_will_change import (
    _a_project,
    _body,
    _scan,
)

git_bed = the_git_bed.git_bed

ENV_VARS = (lane_history.ENV_CHANGES, lane_history.ENV_LOOK_BACK, lane_history.ENV_MAX_FILES,
            lane_history.ENV_MIN_CHANGES, lane_history.ENV_HOT_SHARE)


@pytest.fixture(autouse=True)
def _the_scripts_defaults(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    lane_history.forget_readings()


def _record(shop, *paths: str) -> None:
    hot_paths.write(shop.project, {
        "status": hot_paths.KEPT, "paths": list(paths), "changes": 10, "needed": 1,
        "settings": {}, "why": ""})


# ── what is hot: the history reading's own settings and arithmetic ──────────────────────────────

def test_a_hot_path_is_changed_in_at_least_the_share_of_the_kept_changes(monkeypatch):
    monkeypatch.setenv(lane_history.ENV_MIN_CHANGES, "5")
    monkeypatch.setenv(lane_history.ENV_HOT_SHARE, "0.2")
    changes = [{"hot.txt"}, {"hot.txt"}] + [{f"u{i}"} for i in range(8)]

    got = hot_paths.of_changes(changes)

    assert got["status"] == hot_paths.KEPT
    assert got["paths"] == ["hot.txt"] and got["changes"] == 10
    # just below the share: two changes in eleven are under a fifth
    assert hot_paths.of_changes(changes + [{"late.txt"}])["paths"] == []


def test_the_share_and_the_minimum_are_the_history_readings_settings(monkeypatch):
    monkeypatch.setenv(lane_history.ENV_MIN_CHANGES, "3")
    monkeypatch.setenv(lane_history.ENV_HOT_SHARE, "0.5")
    changes = [{"a"}, {"a"}, {"b"}]

    assert hot_paths.of_changes(changes)["paths"] == ["a"]

    monkeypatch.setenv(lane_history.ENV_HOT_SHARE, "0.9")
    assert hot_paths.of_changes(changes)["paths"] == []

    monkeypatch.setenv(lane_history.ENV_MIN_CHANGES, "4")
    short = hot_paths.of_changes(changes)
    assert short["status"] == hot_paths.TOO_SHORT and short["paths"] == []
    assert "fewer than 4" in short["why"]


def test_the_history_recording_reads_the_base_branch_and_uses_the_same_settings(
        git_bed, tmp_path, monkeypatch):
    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    project = SimpleNamespace(name="shop", repo_path=str(repo), lane=2, hold_overlap=None)

    assert hot_paths.record_for(project) == hot_paths.KEPT
    got = hot_paths.read(project)
    assert got["status"] == hot_paths.KEPT and got["paths"] == ["hot.txt"], got
    assert got["changes"] == 41 and got["needed"] == 40

    # the same history with the reading's own environment: hot.txt is in 6 of 41 changes
    monkeypatch.setenv(lane_history.ENV_HOT_SHARE, "0.2")
    assert hot_paths.record_for(project) == hot_paths.KEPT
    assert hot_paths.read(project)["paths"] == [], "the share setting of the reading was not used"


# ── none is never a refusal ─────────────────────────────────────────────────────────────────────

def test_a_repository_with_too_little_history_has_none(git_bed, tmp_path, monkeypatch, caplog):
    short = the_git_bed.a_repository_with_files(git_bed, tmp_path / "short",
                                                {"README.md": "# app\n"})
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    project = SimpleNamespace(name="shop", repo_path=str(short), lane=2, hold_overlap=None)

    with caplog.at_level("INFO"):
        assert hot_paths.record_for(project) == hot_paths.TOO_SHORT

    got = hot_paths.read(project)
    assert got["status"] == hot_paths.TOO_SHORT and got["paths"] == []
    assert "fewer than" in got["why"]
    assert "BEEVERFORGE_HOT_PATHS_NONE" in caplog.text


def test_a_history_that_cannot_be_read_gives_none_and_says_so(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    project = SimpleNamespace(name="shop", repo_path=str(tmp_path / "nowhere"), lane=2,
                              hold_overlap=None)

    with caplog.at_level("WARNING"):
        assert hot_paths.record_for(project) == hot_paths.UNREAD

    got = hot_paths.read(project)
    assert got["status"] == hot_paths.UNREAD and got["paths"] == [] and got["why"]
    assert "BEEVERFORGE_HOT_PATHS_UNREAD" in caplog.text


def test_the_hold_stands_alone_when_there_are_no_hot_paths(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/orders.py"),
        "Second": _body("Change api/users.py"),
        "Same": _body("Change api/orders.py")})
    hot_paths.write(shop.project, {
        "status": hot_paths.TOO_SHORT, "paths": [], "changes": 3, "needed": 40,
        "settings": {}, "why": "too short"})

    assert _scan() == [shop.refs["First"], shop.refs["Second"]]
    assert lanes.recorded_overlaps("shop") == {
        shop.refs["Same"]: overlap.Hold(behind=shop.refs["First"], area="api/orders.py", path=True)}


# ── the knowledge refresh records it ────────────────────────────────────────────────────────────

def test_the_knowledge_refresh_records_the_hot_paths_after_its_checkout(
        git_bed, tmp_path, monkeypatch):
    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.contracts import Manifest
    from beeverforge.runtime import ready
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
    from tests.test_knowledge_pipeline import _Project

    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo_id="", *, token=None: str(repo))
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda project: Manifest(version=1, knowledge_map=False))
    project = _Project("p", "owner/repo", repo_path=str(repo),
                       docs_repo="owner/repo-context")
    project.lane, project.hold_overlap = 2, None
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(ready, "tell_the_operators", lambda *a, **k: True)

    assert acts._do_refresh_knowledge(KnowledgeRefreshInput(project="p")) == "off"

    got = hot_paths.read("p")
    assert got["status"] == hot_paths.KEPT and got["paths"] == ["hot.txt"], got


def test_a_one_lane_project_keeping_no_map_does_no_extra_sync_and_records_nothing(
        git_bed, tmp_path, monkeypatch):
    import subprocess

    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.contracts import Manifest
    from beeverforge.runtime import ready
    from beeverforge.runtime.repo_cache import RepoCache
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
    from tests.test_knowledge_pipeline import _Project

    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    subprocess.run(["git", "-C", str(repo), "branch", "release"], check=True, capture_output=True)
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo_id="", *, token=None: str(repo))
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda project: Manifest(version=1, knowledge_map=False,
                                                 base_branch="release"))
    project = _Project("p", "owner/repo", repo_path=str(repo),
                       docs_repo="owner/repo-context")
    project.lane, project.hold_overlap = 1, None
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(ready, "tell_the_operators", lambda *a, **k: True)
    synced: list[str] = []
    real_sync = RepoCache.sync

    def spy(self, *args, **kwargs):
        synced.append(args[2] if len(args) > 2 else kwargs.get("base_branch", ""))
        return real_sync(self, *args, **kwargs)

    monkeypatch.setattr(RepoCache, "sync", spy)

    assert acts._do_refresh_knowledge(KnowledgeRefreshInput(project="p")) == "off"
    assert synced == [""], "a one-lane project keeping no map paid for another git sync"
    assert hot_paths.read("p")["status"] == hot_paths.NONE


def test_a_project_keeping_no_map_whose_declared_base_cannot_be_synced_still_is_off(
        git_bed, tmp_path, monkeypatch):
    """A second sync that fails for a project with no map skips the hot-path step and leaves the
    round "off", never a failed refresh: there is no map to call behind (ADR-0063 §2, review N1)."""
    import subprocess

    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.contracts import Manifest
    from beeverforge.knowledge import freshness
    from beeverforge.runtime import ready
    from beeverforge.runtime.repo_cache import RepoCache
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
    from tests.test_knowledge_pipeline import _Project

    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    subprocess.run(["git", "-C", str(repo), "branch", "release"], check=True, capture_output=True)
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo_id="", *, token=None: str(repo))
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda project: Manifest(version=1, knowledge_map=False,
                                                 base_branch="release"))
    project = _Project("p", "owner/repo", repo_path=str(repo),
                       docs_repo="owner/repo-context")
    project.lane, project.hold_overlap = 2, None
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(ready, "tell_the_operators", lambda *a, **k: True)
    noted: list[str] = []
    monkeypatch.setattr(freshness, "note_not_kept",
                        lambda project, why: noted.append(why))
    real_sync = RepoCache.sync

    def spy(self, *args, **kwargs):
        branch = args[2] if len(args) > 2 else kwargs.get("base_branch", "")
        return None if branch == "release" else real_sync(self, *args, **kwargs)

    monkeypatch.setattr(RepoCache, "sync", spy)

    assert acts._do_refresh_knowledge(KnowledgeRefreshInput(project="p")) == "off"
    assert noted == ["off"], "a project with no map did not record its round as off"
    assert hot_paths.read("p")["status"] == hot_paths.NONE


def test_the_no_context_route_of_the_refresh_records_the_hot_paths(
        git_bed, tmp_path, monkeypatch):
    import asyncio

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
    from tests.test_knowledge_pipeline import _Project

    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    project = _Project("p", "owner/repo", repo_path=str(repo), docs_repo=None)
    project.lane, project.hold_overlap = 2, None
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)

    async def held(_name: str) -> bool:
        return False

    monkeypatch.setattr(acts, "_of_a_project_not_held", held)
    assert asyncio.run(acts.refresh_knowledge(
        KnowledgeRefreshInput(project="p"))) == "no-context"
    got = hot_paths.read("p")
    assert got["status"] == hot_paths.KEPT and got["paths"] == ["hot.txt"], got


def test_a_one_lane_project_reads_and_computes_nothing_for_its_hot_paths(
        tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    project = SimpleNamespace(name="shop", repo_path=str(tmp_path), lane=1, hold_overlap=None)

    def must_not(*a, **k):
        raise AssertionError("a one-lane project read or computed hot paths")

    monkeypatch.setattr(lane_history, "kept_changes", must_not)
    assert hot_paths.record_for(project) == hot_paths.OFF
    assert hot_paths.read(project)["status"] == hot_paths.NONE


# ── the scan reads it: cards in the directory of a hot path wait on it ───────────────────────────

def test_two_cards_in_one_directory_meet_on_a_hot_path_even_with_different_predicted_files(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/orders.py"),
        "Second": _body("Change api/users.py"),
        "Elsewhere": _body("Change web/page.tsx")})
    _record(shop, "api/schema.py")

    assert _scan() == [shop.refs["First"], shop.refs["Elsewhere"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Second"]] == overlap.Hold(
        behind=shop.refs["First"], area="api/schema.py", path=True, hot=("api/schema.py",))


def test_a_hot_path_at_the_root_does_not_hold_cards_in_a_nested_directory(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/orders.py"),
        "Second": _body("Change api/users.py")})
    _record(shop, "package-lock.json")

    assert _scan() == [shop.refs["First"], shop.refs["Second"]]


def test_a_hot_path_in_a_nested_directory_is_not_of_a_file_at_the_root():
    assert hot_paths.in_predicted_directories(["orders.py"], ["api/schema.py"]) == ()
    assert hot_paths.in_predicted_directories(["api/orders.py"], ["api/schema.py"]) == (
        "api/schema.py",)


def test_a_predicted_directory_touches_the_hot_paths_under_it(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "Folder": _body("Change api/"),
        "File": _body("Change api/schema.py")})
    _record(shop, "api/schema.py")

    assert _scan() == [shop.refs["Folder"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["File"]] == overlap.Hold(
        behind=shop.refs["Folder"], area="api/schema.py", path=True, hot=("api/schema.py",))


def test_the_board_shows_the_hot_paths_and_the_cards_that_waited_behind_each(
        monkeypatch, tmp_path):
    from beeverforge.product import board_view

    shop = _a_project(monkeypatch, tmp_path, in_todo={
        "First": _body("Change api/orders.py"),
        "Second": _body("Change api/users.py")})
    _record(shop, "api/schema.py", "web/other.py")

    assert _scan() == [shop.refs["First"]]

    shown = board_view.lane_of(shop.project, [], language="en")
    assert shown["hot_paths"] == [
        {"path": "api/schema.py", "waited": 1},
        {"path": "web/other.py", "waited": 0}]
    unread = board_view.lane_of(shop.project, None, language="en")
    assert unread["read"] is False and unread["hot_paths"] == [
        {"path": "api/schema.py", "waited": 1},
        {"path": "web/other.py", "waited": 0}]


def test_the_product_boards_answer_carries_the_hot_paths(monkeypatch, tmp_path):
    from beeverforge import actions
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.policy.authz import PRODUCT

    shop = _a_project(monkeypatch, tmp_path,
                      product=ProductConfig(docs_repo="shop/docs", admins=["admin"]),
                      in_todo={"First": _body("Change api/orders.py")})
    _record(shop, "api/schema.py")
    by = actions.Actor(id="admin", display="Admin", via="panel", admin=True,
                       scopes=frozenset({PRODUCT}))

    out = asyncio.run(actions.perform("product_board", by=by, project="shop"))

    assert out.ok, out.message
    assert out.data["lane"]["hot_paths"] == [{"path": "api/schema.py", "waited": 0}]


@pytest.mark.parametrize(("lane", "hold_overlap"), [
    ("1", None), ("2", False)])
def test_the_board_reads_no_hot_paths_when_the_hold_is_off(
        monkeypatch, tmp_path, lane, hold_overlap):
    from beeverforge.product import board_view

    shop = _a_project(monkeypatch, tmp_path, lane=lane, hold_overlap=hold_overlap,
                      in_todo={"First": _body("Change api/orders.py")})
    _record(shop, "api/schema.py")

    def must_not_read(project):
        raise AssertionError("the board read the hot-path record with the hold off")

    monkeypatch.setattr(hot_paths, "read", must_not_read)
    shown = board_view.lane_of(shop.project, [], language="en")
    assert "hot_paths" not in shown


def _panel_board(board: dict) -> str:
    """The product page's board (`pvBoardLoad` / `paintPvBoard`) driven under node over its own
    functions, with the server's board answer stubbed."""
    from tests.test_a_refusal_is_not_an_answer import run

    stubs = ("let _prod={project:'acme'},_bd={};"
             "let _pv={board:undefined,boardMsg:'',lane:null,card:null,ask:null,said:null,"
             "adjusting:null};"
             "async function act(name,params){"
             "return {ok:true,message:'',data:" + json.dumps(board) + "}}")
    return run("nodes['#pvBoard']=node();await pvBoardLoad();return nodes['#pvBoard'].innerHTML",
               "pvBoardLoad", "paintPvBoard", stubs=stubs)


def test_the_panels_board_draws_the_hot_paths_and_the_cards_that_waited_behind_each():
    board = {"cards": [{"ref": "7", "title": "A card", "column": "Backlog"}],
             "lane": {"lane": 2, "hot_paths": [
                 {"path": "api/schema.py", "waited": 3},
                 {"path": "web/other.py", "waited": 1}]}}

    html = _panel_board(board)

    assert html.count("data-hot-paths") == 1, html
    assert "<code>api/schema.py</code>" in html and "3 cards waited" in html, html
    assert "<code>web/other.py</code>" in html and "1 card waited" in html, html
    assert html.index("<code>api/schema.py</code>") > html.index('data-r="7"'), html


@pytest.mark.parametrize("board", [
    {"cards": [{"ref": "7", "title": "A card", "column": "Backlog"}],
     "lane": {"lane": 2, "hot_paths": []}},
    {"cards": [{"ref": "7", "title": "A card", "column": "Backlog"}],
     "lane": {"lane": 1, "hot_paths": [{"path": "api/schema.py", "waited": 3}]}},
    {"cards": [{"ref": "7", "title": "A card", "column": "Backlog"}],
     "lane": {"lane": 2, "hold_overlap": False}},
    {"cards": [{"ref": "7", "title": "A card", "column": "Backlog"}]},
], ids=["no hot paths", "one lane", "hold off", "no lane reading"])
def test_the_panels_board_draws_no_hot_path_list_without_hot_paths(board):
    html = _panel_board(board)

    assert "data-hot-paths" not in html and "Hot paths" not in html, html
    assert "waited" not in html, html


def test_the_panels_board_escapes_a_hot_path_with_angle_brackets():
    board = {"cards": [],
             "lane": {"lane": 2, "hot_paths": [
                 {"path": "<img src=x onerror=alert(1)>", "waited": 0}]}}

    html = _panel_board(board)

    assert "<img" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html, html
    assert "no card waited" in html, html


@pytest.mark.whole_tree
def test_the_panel_is_the_only_board_front_end_and_draws_the_hot_paths():
    """The tree's only board front end is the panel page, and its board draws `hot_paths`; the
    guard reads the front-end files themselves, not a comment about them."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    fronts = sorted(p for p in (root / "beeverforge").rglob("*")
                    if p.is_file() and p.suffix in {".html", ".js", ".mjs", ".ts", ".tsx",
                                                    ".jsx", ".vue"})
    assert fronts == [root / "beeverforge/api/panel.html"], [str(p) for p in fronts]
    assert "data-hot-paths" in fronts[0].read_text(encoding="utf-8")


# ── a declared derived file does not hold a card at the start, hot or not ───────────────────────

def test_a_derived_file_does_not_hold_a_card_at_the_start(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      manifest="derived_files:\n  'api/schema.py': 'make schema'\n",
                      in_todo={"First": _body("Change api/schema.py"),
                               "Second": _body("Change api/schema.py")})

    assert _scan() == [shop.refs["First"], shop.refs["Second"]]
    assert lanes.recorded_overlaps("shop") == {}


def test_a_hot_path_declared_derived_holds_no_card_hot_or_not(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      manifest="derived_files:\n  'api/schema.py': 'make schema'\n",
                      in_todo={"First": _body("Change api/orders.py"),
                               "Second": _body("Change api/users.py")})
    _record(shop, "api/schema.py")

    assert _scan() == [shop.refs["First"], shop.refs["Second"]]


def test_a_derived_path_among_a_cards_predicted_paths_is_ignored_and_the_rest_holds(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path,
                      manifest="derived_files:\n  'api/schema.py': 'make schema'\n",
                      in_todo={"First": _body("Change api/schema.py and api/orders.py"),
                               "Second": _body("Change api/orders.py"),
                               "DerivedOnly": _body("Change api/schema.py")})

    assert _scan() == [shop.refs["First"], shop.refs["DerivedOnly"]]
    assert lanes.recorded_overlaps("shop")[shop.refs["Second"]] == overlap.Hold(
        behind=shop.refs["First"], area="api/orders.py", path=True)


# ── one lane: exactly as today, nothing new read for the scan either ────────────────────────────

def test_with_one_lane_the_scan_reads_no_hot_path_record(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, lane="1", in_todo={
        "First": _body("Change api/orders.py"),
        "Second": _body("Change api/users.py")})
    _record(shop, "api/schema.py")

    read: list = []
    monkeypatch.setattr(hot_paths, "read",
                        lambda project: read.append(project) or {"paths": []})

    assert _scan() == [shop.refs["First"]]
    assert read == [], "a one-lane scan read the hot-path record"
    assert lanes.recorded_overlaps("shop") == {}
