"""What a second and a third lane would have given, read from a repository's history alone.

The method is issue #1304's own script: the last 150 first-parent changes of the base branch, with
bot changes, empty changes and changes of more than 40 files left out, a hot path a file changed in
at least 10% of them, and fewer than 40 changes too little history. It is deterministic, calls no
model, works for any language and runs no command from the repository.

The pure half (`lane_history.from_changes`) is held on the script's arithmetic and on the waiting
of a second and a third lane; the git half on the shape `the_git_bed.a_repository_with_a_lane_history`
builds (a bot's change, a 41-file change, an empty commit and a merge), on the options the platform
reads git with, and on an unreadable or short history being said and never raised. The last rows
hold the command (`beeverforge autonomy`) and the panel (`/api/metrics`'s autonomy block, drawn by
`_renderAutonomy`) to one function's answer, and hold a one-lane project's scan to reading no
history at all.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from beeverforge import gitowner
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.observability import lane_history
from tests import the_git_bed

git_bed = the_git_bed.git_bed

ENV_VARS = (lane_history.ENV_CHANGES, lane_history.ENV_LOOK_BACK, lane_history.ENV_MAX_FILES,
            lane_history.ENV_MIN_CHANGES, lane_history.ENV_HOT_SHARE)


@pytest.fixture(autouse=True)
def _the_scripts_defaults(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    lane_history.forget_readings()


def _settings(**kw) -> lane_history.Settings:
    base = dict(min_changes=2, hot_share=0.0)
    base.update(kw)
    return lane_history.Settings(**base)


def _cli(*args: str):
    from beeverforge.cli import app

    return CliRunner().invoke(app, ["autonomy", *args])


def _api(project: str) -> dict:
    from beeverforge.api import app as api

    got = TestClient(api.app).get("/api/metrics", params={"project": project})
    assert got.status_code == 200, got.text
    return got.json()


@pytest.fixture
def registered(monkeypatch, tmp_path, git_bed):
    """A registered English project (`shop`) whose served checkout is the lane-history shape, with
    an open panel and the null metrics store."""
    from beeverforge.registry import ProjectRegistry

    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_PRODUCT_TOKEN",
                "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_METRICS_TABLE"):
        monkeypatch.delenv(var, raising=False)
    ProjectRegistry().add(Project(name="shop", repo_path=str(repo), language="en",
                                  tracker=ProviderRef(kind="local", repo="shop", options={})))
    return repo


# ── the settings: the script's numbers as defaults, overridable ─────────────────────────────────

def test_the_settings_default_to_the_scripts_numbers_and_read_the_environment(monkeypatch):
    defaults = lane_history.Settings()

    assert (defaults.changes, defaults.look_back, defaults.max_files, defaults.min_changes,
            defaults.hot_share) == (150, 400, 40, 40, 0.10)
    monkeypatch.setenv(lane_history.ENV_CHANGES, "90")
    monkeypatch.setenv(lane_history.ENV_LOOK_BACK, "600")
    monkeypatch.setenv(lane_history.ENV_MAX_FILES, "25")
    monkeypatch.setenv(lane_history.ENV_MIN_CHANGES, "12")
    monkeypatch.setenv(lane_history.ENV_HOT_SHARE, "0.2")

    assert lane_history.settings() == lane_history.Settings(90, 600, 25, 12, 0.2)


def test_a_bad_setting_is_the_default_and_is_said_in_the_log(monkeypatch, caplog):
    monkeypatch.setenv(lane_history.ENV_CHANGES, "many")
    monkeypatch.setenv(lane_history.ENV_HOT_SHARE, "3")

    with caplog.at_level("WARNING"):
        got = lane_history.settings()

    assert got == lane_history.Settings()
    assert lane_history.ENV_CHANGES in caplog.text and lane_history.ENV_HOT_SHARE in caplog.text


# ── what the history says: pure arithmetic, held to the script ──────────────────────────────────

def test_the_neighbouring_share_and_the_second_and_third_lane_wait_shares():
    changes = [{"x"}, {"x", "y"}, {"y"}, {"z"}, {"z", "w"}, {"q"}]

    got = lane_history.from_changes(changes, project="shop", settings=_settings())

    assert (got["readable"], got["enough"], got["changes"]) == (True, True, 6)
    assert (got["pairs"], got["pairs_shared"], got["file"]) == (9, 3, 33)
    assert (got["second_lane_waiting"], got["second_lane_changes"], got["second_lane"]) == \
        (3, 5, 60)
    assert (got["third_lane_waiting"], got["third_lane_changes"], got["third_lane"]) == (2, 4, 50)
    assert "33%" in got["said"]["headline"]
    assert "60%" in got["said"]["second"] and "a second lane" in got["said"]["second"].lower()
    assert "50%" in got["said"]["third"] and "a third lane" in got["said"]["third"].lower()


def test_a_third_lane_waits_on_a_change_two_before_it():
    changes = [{"a"}, {"b"}, {"a"}, {"c"}, {"d"}]

    got = lane_history.from_changes(changes, project="shop", settings=_settings())

    assert got["second_lane"] == 0
    assert (got["third_lane_waiting"], got["third_lane_changes"], got["third_lane"]) == (1, 3, 33)
    assert got["file"] == 14


def test_hot_paths_are_changed_in_at_least_a_tenth_of_the_changes():
    changes = [{"hot"}, {"hot"}] + [{f"u{i}"} for i in range(2, 20)]

    got = lane_history.from_changes(changes, project="shop",
                                    settings=_settings(hot_share=0.10))

    assert got["changes"] == 20
    assert got["hot"] == 1 and got["hot_paths"] == [{"path": "hot", "changes": 2}]
    assert got["files"] == 19
    assert got["file"] == 2 and got["file_without_hot"] == 0
    assert "1 of 19 files" in got["said"]["hot"]
    assert got["said"]["without_hot"]


def test_a_file_in_exactly_a_tenth_of_the_changes_is_a_hot_path():
    changes = [{"solo"}, {"solo"}] + [{f"u{i}"} for i in range(2, 20)]

    got = lane_history.from_changes(changes, project="shop",
                                    settings=_settings(hot_share=0.10))

    assert got["hot"] == 1 and got["hot_paths"] == [{"path": "solo", "changes": 2}]


def test_fewer_than_forty_changes_is_too_short_and_forty_is_enough():
    short = lane_history.from_changes([{f"f{i}"} for i in range(39)], project="shop")

    assert (short["readable"], short["enough"], short["reason"]) == (True, False, "too_short")
    assert short["changes"] == 39 and short["needed"] == 40
    assert "Only 39 changes" in short["said"]["headline"] and "40" in short["said"]["headline"]
    assert short["said"]["second"] == "" and short["said"]["third"] == ""

    enough = lane_history.from_changes([{f"f{i}"} for i in range(40)], project="shop")

    assert (enough["readable"], enough["enough"], enough["reason"]) == (True, True, "")


def test_what_it_says_is_plain_words_in_english_and_portuguese():
    changes = [{"a"}, {"a"}] + [{f"b{i}"} for i in range(3)]
    en = lane_history.from_changes(changes, project="shop", language="en", settings=_settings())
    pt = lane_history.from_changes(changes, project="shop", language="pt-BR", settings=_settings())

    assert en["said"]["title"] != pt["said"]["title"]
    assert en["said"]["headline"] != pt["said"]["headline"]
    assert en["said"]["labels"]["second"] != pt["said"]["labels"]["second"]
    for block in (en, pt):
        for key in ("title", "headline", "second", "third", "hot", "without_hot"):
            assert block["said"][key], key


def test_the_hot_paths_sentence_is_in_portuguese_beyond_three_paths():
    changes = [{"a", "b", "c", "d"} for _ in range(4)]
    en = lane_history.from_changes(changes, project="shop", language="en",
                                   settings=_settings(hot_share=0.10))
    pt = lane_history.from_changes(changes, project="shop", language="pt-BR",
                                   settings=_settings(hot_share=0.10))

    assert "and 1 more" in en["said"]["hot"]
    assert " and " not in pt["said"]["hot"] and "e mais 1" in pt["said"]["hot"]


def test_the_hot_share_is_written_with_the_languages_decimal_point():
    changes = [{"a"} for _ in range(8)]
    en = lane_history.from_changes(changes, project="shop", language="en",
                                   settings=_settings(hot_share=0.125))
    pt = lane_history.from_changes(changes, project="shop", language="pt-BR",
                                   settings=_settings(hot_share=0.125))

    assert "12.5%" in en["said"]["hot"]
    assert "12,5%" in pt["said"]["hot"]


# ── the git half: the script's filters, its first parent and the helpers it calls git by ─────────

def test_history_is_read_from_the_first_parent_leaving_out_bots_huge_and_empty_changes(
        git_bed, tmp_path):
    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")

    got = lane_history.from_repository(repo, project="shop", language="en",
                                       settings=lane_history.Settings())

    assert (got["readable"], got["enough"], got["changes"]) == (True, True, 41), got
    assert got["files"] == 62, got
    assert got["hot_paths"] == [{"path": "hot.txt", "changes": 6}], got["hot_paths"]
    assert got["hot"] == 1
    assert got["file"] == 32 and got["file_without_hot"] == 25


def test_the_first_changed_path_of_a_change_keeps_its_first_character(git_bed, tmp_path):
    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")

    kept, why = lane_history._kept_changes(repo, lane_history.Settings())

    assert why == ("", "")
    assert {"files/f0.txt", "hot.txt", "pairs/p0.txt"} in kept
    assert {"side.txt"} in kept
    for change in kept:
        for path in change:
            assert path.startswith(("files/", "pairs/", "hot.txt", "side.txt")), path


def test_git_is_called_as_the_owner_with_hooks_off_and_no_external_diff(monkeypatch, git_bed,
                                                                        tmp_path):
    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    seen = []
    real = gitowner.run_git

    def spy(path, args, *, options=(), timeout, **kw):
        seen.append((str(path), list(args), list(options)))
        return real(path, args, options=options, timeout=timeout, **kw)

    monkeypatch.setattr(gitowner, "run_git", spy)

    got = lane_history.from_repository(repo, project="shop", language="en",
                                       settings=lane_history.Settings())

    assert got["enough"], got
    assert seen, "the reading did not go through gitowner.run_git"
    for path, args, options in seen:
        assert path == str(repo)
        assert "core.hooksPath=/dev/null" in options
        assert "core.quotePath=false" in options
        assert args[0] in ("log", "diff"), args
        if args[0] == "diff":
            assert "--no-ext-diff" in args, args
    assert any(args[0] == "log" and "--first-parent" in args for _, args, _ in seen)
    assert [args[0] for _, args, _ in seen] == ["log"], "a reading is one git log, not a call per change"
    assert "--no-ext-diff" in seen[0][1]


def test_an_unreadable_or_short_history_is_said_and_never_raises(git_bed, tmp_path):
    missing = lane_history.from_repository(tmp_path / "nowhere", project="shop", language="en",
                                           settings=lane_history.Settings())

    assert (missing["readable"], missing["enough"], missing["reason"]) == (False, False, "unread")
    assert "could not be read" in missing["said"]["headline"]

    plain = tmp_path / "plain"
    plain.mkdir()
    not_repo = lane_history.from_repository(plain, project="shop", language="en",
                                            settings=lane_history.Settings())
    assert not_repo["readable"] is False and "could not be read" in not_repo["said"]["headline"]

    unborn = the_git_bed.an_unborn_repository(git_bed, tmp_path / "unborn")
    no_commits = lane_history.from_repository(unborn, project="shop", language="en",
                                              settings=lane_history.Settings())
    assert no_commits["readable"] is False and "no commits" in no_commits["said"]["headline"]

    short_repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "short",
                                                     {"README.md": "# app\n"})
    short = lane_history.from_repository(short_repo, project="shop", language="en",
                                         settings=lane_history.Settings())
    assert (short["readable"], short["enough"], short["reason"]) == (True, False, "too_short")
    assert "Only 0 changes" in short["said"]["headline"]


def test_a_failed_read_with_head_present_is_unread_not_no_commits(git_bed, tmp_path):
    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")

    got = lane_history.from_repository(repo, project="shop", language="en",
                                       settings=lane_history.Settings(), branch="no-such-base")

    assert got["readable"] is False
    assert "no commits" not in got["said"]["headline"]
    assert "could not be read" in got["said"]["headline"]


def test_a_local_project_reads_the_base_branch_not_the_feature_branch_checked_out(git_bed,
                                                                                  tmp_path):
    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    the_git_bed._git(repo, "checkout", "-q", "-b", "feature")
    (repo / "feature.txt").write_text("feature\n")
    the_git_bed._git(repo, "add", "-A")
    the_git_bed._git(repo, "commit", "-q", "-m", "feature")
    project = SimpleNamespace(name="shop", repo_path=str(repo), language="en", lane=1)

    got = lane_history.reading(project)

    assert got["readable"] and got["enough"], got
    assert got["changes"] == 41, "the reading took the feature branch's history, not the base's"


def _a_clone_on_develop_with_an_origin(git_bed, tmp_path) -> Path:
    source = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "source")
    the_git_bed._git(source, "branch", "-m", "main", "develop")
    clone = tmp_path / "shop"
    the_git_bed._git(tmp_path, "clone", "-q", str(source), str(clone))
    return clone


def test_a_local_project_reads_the_origin_default_branch_when_it_is_not_main_or_master(
        git_bed, tmp_path):
    repo = _a_clone_on_develop_with_an_origin(git_bed, tmp_path)
    the_git_bed._git(repo, "checkout", "-q", "-b", "feature")
    (repo / "feature.txt").write_text("feature\n")
    the_git_bed._git(repo, "-c", "user.name=t", "-c", "user.email=t@t",
                     "-c", "commit.gpgsign=false", "add", "-A")
    the_git_bed._git(repo, "-c", "user.name=t", "-c", "user.email=t@t",
                     "-c", "commit.gpgsign=false", "commit", "-q", "-m", "feature")
    assert the_git_bed._git(repo, "symbolic-ref", "refs/remotes/origin/HEAD").strip() == \
        "refs/remotes/origin/develop"
    project = SimpleNamespace(name="shop", repo_path=str(repo), language="en", lane=1)

    got = lane_history.reading(project)

    assert got["readable"] and got["enough"], got
    assert got["changes"] == 41, "origin/HEAD's develop was not followed; the feature branch was"


def test_a_named_base_branch_reads_origin_over_a_stale_local_branch(git_bed, tmp_path):
    repo = _a_clone_on_develop_with_an_origin(git_bed, tmp_path)
    the_git_bed._git(repo, "checkout", "-q", "-b", "feature")
    the_git_bed._git(repo, "branch", "-f", "develop", "develop~10")
    project = Project(name="shop", repo_path=str(repo), language="en",
                      tracker=ProviderRef(kind="local", repo="shop",
                                          options={"base_branch": "develop"}))

    got = lane_history.reading(project)

    assert got["readable"] and got["enough"], got
    assert got["changes"] == 41, "the stale local develop won over origin/develop"


def test_no_project_is_said_and_never_raises():
    empty = lane_history.reading("", language="en", settings=lane_history.Settings())

    assert (empty["readable"], empty["enough"], empty["reason"]) == (False, False, "unread")
    assert "No project" in empty["said"]["headline"]


def test_reading_a_project_uses_the_served_checkout_and_never_raises(monkeypatch, git_bed,
                                                                    tmp_path):
    repo = the_git_bed.a_repository_with_a_lane_history(git_bed, tmp_path / "shop")
    project = SimpleNamespace(name="shop", repo_path="/registered/repo", language="en", lane=1)
    asked = []

    def served(p, **_kw):
        asked.append(p)
        return repo

    monkeypatch.setattr("beeverforge.factory.resolve_repo_path", served)

    got = lane_history.reading(project)

    assert asked == [project] and got["project"] == "shop" and got["enough"], got

    def refused(*_a, **_kw):
        raise RuntimeError("the repository could not be read")

    monkeypatch.setattr("beeverforge.factory.resolve_repo_path", refused)

    bad = lane_history.reading(project)

    assert bad["readable"] is False and "could not be read" in bad["said"]["headline"]
    assert "the repository could not be read" in bad["said"]["headline"]


def test_a_url_project_reads_an_existing_checkout_and_never_fetches(monkeypatch, git_bed,
                                                                     tmp_path):
    cache = tmp_path / "cache"
    the_git_bed.a_repository_with_a_lane_history(git_bed, cache / "shop")
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(cache))
    project = Project(name="shop", repo_path="https://example.invalid/o/shop.git",
                      language="en", tracker=ProviderRef(kind="local", repo="shop", options={}))
    asked = []

    def refused(*_a, **_kw):
        asked.append(True)
        raise AssertionError("a panel read fetched the repository")

    monkeypatch.setattr("beeverforge.factory.resolve_repo_path", refused)

    got = lane_history.reading(project)

    assert not asked and got["readable"] and got["enough"], got
    assert got["changes"] == 41
    missing = Project(name="gone", repo_path="https://example.invalid/o/gone.git", language="en",
                      tracker=ProviderRef(kind="local", repo="gone", options={}))
    absent = lane_history.reading(missing)

    assert not asked and absent["readable"] is False
    assert "has not been fetched" in absent["said"]["headline"]


# ── the two surfaces: one function's answer, in the command and on the panel ─────────────────────

def test_the_cli_json_is_the_dashboards_block_and_carries_the_reading(registered):
    printed = _cli("shop", "--json")

    assert printed.exit_code == 0, printed.output
    block = json.loads(printed.stdout)
    assert block["lane_history"] == _api("shop")["autonomy"]["lane_history"]
    assert block["lane_history"]["changes"] == 41
    assert block["lane_history"]["second_lane"] == 55


def test_the_cli_says_the_reading_in_plain_words(registered):
    printed = _cli("shop")

    assert printed.exit_code == 0, printed.output
    assert "second lane would have waited" in printed.stdout
    assert "third lane would have waited" in printed.stdout
    assert "hot path" in printed.stdout
    assert "hot.txt" in printed.stdout


def test_the_panel_does_not_run_git_on_every_request(monkeypatch, registered):
    calls = []
    real = gitowner.run_git

    def spy(path, args, **kw):
        calls.append(list(args))
        return real(path, args, **kw)

    monkeypatch.setattr(gitowner, "run_git", spy)
    lane_history.forget_readings()

    assert _api("shop")["autonomy"]["lane_history"]["changes"] == 41
    first = len(calls)
    assert first == 1
    assert _api("shop")["autonomy"]["lane_history"]["changes"] == 41
    assert len(calls) == first


def test_a_short_or_unreadable_history_on_the_command_is_said_and_exits_zero(monkeypatch, tmp_path,
                                                                           git_bed):
    from beeverforge.registry import ProjectRegistry

    short_repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "short",
                                                     {"README.md": "# app\n"})
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_PRODUCT_TOKEN",
                "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_METRICS_TABLE"):
        monkeypatch.delenv(var, raising=False)
    registry = ProjectRegistry()
    registry.add(Project(name="shop", repo_path=str(short_repo), language="en",
                         tracker=ProviderRef(kind="local", repo="shop", options={})))

    short = _cli("shop")

    assert short.exit_code == 0, short.output
    assert "Only 0 changes" in short.output and "Traceback" not in short.output

    registry.set_axes("shop", lambda _held: {"repo_path": str(tmp_path / "missing")})
    unread = _cli("shop", "--json")

    assert unread.exit_code == 0, unread.output
    block = json.loads(unread.stdout)["lane_history"]
    assert (block["readable"], block["enough"], block["reason"]) == (False, False, "unread")
    assert "could not be read" in block["said"]["headline"]


def _panel_autonomy(payload: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH — the panel's JavaScript cannot be executed here")
    from tests.test_a_refusal_is_not_an_answer import CODE, _function

    esc = next(line for line in CODE.splitlines() if line.startswith("const esc="))
    program = "\n".join([
        'const nodes={"#dAuto":{innerHTML:""}};',
        'function $(s){return nodes[s]||null}',
        esc,
        _function("_renderAutonomy"),
        f"_renderAutonomy({json.dumps(payload)});",
        'console.log(JSON.stringify(nodes["#dAuto"].innerHTML));',
    ])
    done = subprocess.run([node, "-e", program], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1200:]
    return json.loads(done.stdout)


def test_the_panel_draws_the_lane_history_from_the_servers_words():
    labels = {"title": "LH-TITLE", "second": "LH-SECOND", "third": "LH-THIRD", "hot": "LH-HOT",
              "changes": "LH-CHANGES"}
    said = {"labels": labels, "headline": "LH-HEADLINE", "second": "LH-SECOND-SAID",
            "third": "LH-THIRD-SAID", "hot": "LH-HOT-SAID", "without_hot": "LH-WITHOUT-HOT"}
    enough = {"readable": True, "enough": True, "changes": 41, "second_lane": 55,
              "third_lane": 44, "hot": 1, "said": said}
    page = {"readable": True, "said": {"headline": "AUTONOMY", "labels": {}},
            "lane_history": enough}

    drawn = _panel_autonomy(page)

    for text in ("LH-TITLE", "LH-HEADLINE", "LH-SECOND", "LH-SECOND-SAID", "LH-THIRD",
                 "LH-THIRD-SAID", "LH-HOT", "LH-HOT-SAID", "LH-CHANGES", "LH-WITHOUT-HOT"):
        assert text in drawn, f"the panel dropped {text!r} from the reading"
    assert ">55%</div>" in drawn and ">44%</div>" in drawn
    assert ">1</div>" in drawn and ">41</div>" in drawn

    for lane in (
        {**enough, "enough": False, "changes": 3,
         "said": {**said, "headline": "LH-ONLY-3"}},
        {**enough, "readable": False, "enough": False, "changes": 0,
         "said": {**said, "headline": "LH-UNREAD"}},
    ):
        short = _panel_autonomy({**page, "lane_history": lane})
        assert "LH-TITLE" in short and lane["said"]["headline"] in short
        for detail in ("LH-SECOND", "LH-THIRD", "LH-HOT", "LH-CHANGES", "LH-SECOND-SAID",
                       "LH-THIRD-SAID", "LH-HOT-SAID", "LH-WITHOUT-HOT"):
            assert detail not in short, "a short history drew a lane figure"

    portuguese = _panel_autonomy({
        **page,
        "lane_history": {**enough, "said": {
            **said, "headline": "LH-FRASE", "labels": {**labels, "title": "LH-TITULO"}}}})
    assert "LH-FRASE" in portuguese and "LH-TITULO" in portuguese
    for word in ("second lane", "third lane", "hot path", "could not be read"):
        assert word not in portuguese, f"{word!r} is welded into the page in one language"


def test_a_project_with_one_lane_reads_no_history_in_its_scan(monkeypatch, tmp_path):
    from tests.test_a_card_waits_while_a_running_card_touches_the_same_areas import _a_board, _scan

    def read(*_a, **_kw):
        raise AssertionError("a one-lane scan read history")

    monkeypatch.setattr(lane_history, "reading", read)
    refs = _a_board(monkeypatch, tmp_path, running={}, in_todo={"Y": "a", "Z": "a"}, lane="1")

    assert _scan() == [refs["Y"]]
