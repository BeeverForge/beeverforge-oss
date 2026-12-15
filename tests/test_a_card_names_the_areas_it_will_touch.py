"""A card names the areas of the repository it will touch (#1162, part a).

Driven here:
  * the area map a project declares, read from a real manifest file, and the default (each
    top-level directory is an area, each root file belongs to `root`);
  * where a card's areas come from, in order: its front matter, the sizer's paths, its own text;
  * matching a path to an area: a nested glob, a root file, an unmatched path;
  * the record on the card, read back after a real scan on the local row, and its sentence;
  * failure: a malformed map is refused in one sentence and the cards run without areas; a sizer
    that gave no path leaves the other sources; no card is parked for want of an area;
  * upgrade: a manifest with no map loads as before, and a card written before reads `unknown`.
"""

from __future__ import annotations

import asyncio

import pytest

from beeverforge import areas
from beeverforge.contracts.manifest import Manifest

MAP = {"api": ["beeverforge/api/**"], "runtime": ["beeverforge/runtime/**", "scripts/*.sh"],
       "docs": ["docs/**"]}


def _write_manifest(tmp_path, extra: str = ""):
    from beeverforge import namespace
    from beeverforge.contracts.project import Project, ProviderRef

    project = Project(name="acme", repo_path=str(tmp_path),
                      tracker=ProviderRef(kind="local", repo="acme", options={}))
    path = namespace.resolve(tmp_path, project.manifest_path, project=project.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"validate:\n  test: 'true'\n{extra}")
    return project


# ── the map, read from a project's config ────────────────────────────────────────────────────────


def test_a_project_config_declares_an_area_map(tmp_path):
    from beeverforge.loader import load_manifest

    project = _write_manifest(tmp_path, "areas:\n  api:\n    - 'beeverforge/api/**'\n"
                                        "  docs: ['docs/**', '*.md']\n")

    manifest = load_manifest(project)

    assert manifest.areas == {"api": ["beeverforge/api/**"], "docs": ["docs/**", "*.md"]}
    assert manifest.areas_problem == ""


def test_without_a_map_each_top_level_directory_is_an_area_and_root_files_are_root(tmp_path):
    from beeverforge.loader import load_manifest

    manifest = load_manifest(_write_manifest(tmp_path))   # upgrade: a config with no map

    assert manifest.areas == {} and manifest.areas_problem == ""
    assert areas.area_of("beeverforge/api/app.py", manifest.areas) == "beeverforge"
    assert areas.area_of("docs/adr/0001.md", manifest.areas) == "docs"
    assert areas.area_of("pyproject.toml", manifest.areas) == "root"


# ── matching a path ──────────────────────────────────────────────────────────────────────────────


def test_a_nested_glob_matches_a_deep_path():
    assert areas.area_of("beeverforge/api/routes/deep/x.py", MAP) == "api"
    assert areas.area_of("beeverforge/api", MAP) == "api"


def test_a_root_file_is_root_unless_the_map_names_it():
    assert areas.area_of("Makefile", MAP) == "root"
    assert areas.area_of("./Makefile", MAP) == "root"
    assert areas.area_of("README.md", {"top": ["*.md"]}) == "top"


def test_a_path_in_no_declared_area_falls_back_to_its_top_level_directory():
    assert areas.area_of("tools/lint/run.py", MAP) == "tools"
    assert areas.area_of("scripts/other.py", MAP) == "scripts"


def test_the_first_declared_area_that_matches_wins():
    assert areas.area_of("docs/x.md", {"a": ["docs/**"], "b": ["docs/**"]}) == "a"


# ── where a card's areas come from, and in what order ────────────────────────────────────────────


def _found(*, card=(), sizer=(), text="", area_map=MAP):
    return areas.resolve(card_areas=list(card), sizer_paths=list(sizer), text=text,
                         area_map=area_map)


def test_the_front_matter_wins_over_the_sizer_and_the_text():
    got = _found(card=["web"], sizer=["docs/x.md"], text="edits `beeverforge/api/app.py`")

    assert (got.areas, got.source) == (["web"], "card")


def test_the_sizers_paths_win_over_the_text():
    got = _found(sizer=["docs/x.md", "scripts/a.sh"], text="edits `beeverforge/api/app.py`")

    assert (got.areas, got.source) == (["docs", "runtime"], "sizer")


def test_the_text_of_the_objective_and_criteria_is_the_last_source():
    got = _found(text="Change `beeverforge/api/app.py` and tests/test_x.py, see https://x.io/a/b.py")

    assert (got.areas, got.source) == (["api", "tests"], "text")


def test_a_card_with_no_area_found_is_unknown():
    got = _found(text="make it faster, e.g. and/or so")

    assert (got.areas, got.source) == (["unknown"], "unknown")


def test_a_sizer_that_named_nothing_leaves_the_areas_of_the_text():
    got = _found(sizer=[], text="touches `docs/a.md`")

    assert (got.areas, got.source) == (["docs"], "text")


# ── the failure: a malformed map ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw, named", [
    ({"api": "beeverforge/api/**"}, "api"),
    ({"api": []}, "api"),
    ({"api": ["ok/**", 3]}, "api"),
    ({"api": ["/abs/**"]}, "api"),
    ({"api": ["../up/**"]}, "api"),
    ({"unknown": ["x/**"]}, "unknown"),
    (["api"], "areas"),
])
def test_a_malformed_map_is_refused_in_one_sentence_naming_the_entry(raw, named):
    got, problem = areas.read_map(raw)

    assert got == {}
    assert named in problem and "\n" not in problem and problem.endswith(".")


def test_a_malformed_map_loads_the_manifest_without_areas(tmp_path):
    from beeverforge.loader import load_manifest

    manifest = load_manifest(_write_manifest(tmp_path, "areas:\n  api: 'not a list'\n"))

    assert manifest.areas == {}
    assert "api" in manifest.areas_problem and "\n" not in manifest.areas_problem
    assert manifest.validate_["test"] == "true" if hasattr(manifest, "validate_") else True


def test_a_manifest_with_no_areas_key_has_no_problem():
    assert Manifest().areas == {} and Manifest().areas_problem == ""


# ── the one sentence ─────────────────────────────────────────────────────────────────────────────


def test_the_card_says_its_areas_in_one_sentence_in_both_languages():
    en = areas.sentence(["api", "docs"], "sizer", "en")
    pt = areas.sentence(["api", "docs"], "sizer", "pt-BR")

    assert "api" in en and "docs" in en and "\n" not in en
    assert "api" in pt and "docs" in pt and pt != en
    assert areas.sentence(["unknown"], "unknown", "en") != en


# ── the record on the card, and the scan ─────────────────────────────────────────────────────────


def test_a_record_is_written_in_the_front_matter_and_read_back_by_the_parser():
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    body = areas.with_record("---\nareas: [web]\n---\n## Objective\nx\n",
                             areas.Found(["api"], "text"))
    ticket = parse_ticket_body(id="1", title="t", body=body, repo="acme")

    assert ticket.areas == ["web"] and ticket.areas_source == "card"   # a person's key wins
    fm, _ = areas._fence(body)
    assert (fm["areas"], fm["areas_found"], fm["areas_source"]) == (["web"], ["api"], "text")
    assert areas.record_of(areas.with_record("## Objective\nx\n", areas.Found(["api"], "text"))) \
        == (["api"], "text")


def test_a_card_written_before_this_change_reads_as_unknown():
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    ticket = parse_ticket_body(id="1", title="t", body="## Objective\nx\n", repo="acme")

    assert ticket.areas == [] and ticket.areas_source == ""
    assert areas.record_of("## Objective\nx\n") == (["unknown"], "unknown")


ROOM = "acme"


def _local(monkeypatch, tmp_path, cards):
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    _write_manifest(tmp_path, "areas:\n  api: ['beeverforge/api/**']\n")
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path), lane=5,
                         tracker=ProviderRef(kind="local", repo=ROOM, options={})))
    project = registry.get(ROOM)
    LocalBoardSetup().create(project=project, owner="", title=ROOM, token=None)
    tracker, board = build_tracker(project), build_board(project)
    queue = board.pickup_column()
    for title, body in cards:
        ref = tracker.create_ticket(title=title, body=body)
        assert board.set_column(issue=ref.lstrip("#"), issue_url="", name=queue) is True
    return queue, tracker


def _scan(queue):
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(acts.scan_todo(ScanInput(project=ROOM, board_owner="", board_number="",
                                                pickup_status=queue)))


pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")


def test_a_scan_records_each_cards_areas_and_source_and_parks_none(monkeypatch, tmp_path):
    import beeverforge.runtime.temporal.activities as acts

    monkeypatch.setattr(acts, "_floor_free", lambda: asyncio.sleep(0, 5))
    queue, tracker = _local(monkeypatch, tmp_path, [
        ("Text", "## Objective\nChange `beeverforge/api/app.py`.\n"),
        ("Person", "---\nareas: [web]\n---\n## Objective\nChange `docs/x.md`.\n"),
        ("Nothing", "## Objective\nMake it better.\n")])

    assert _scan(queue) == ["1", "2", "3"]          # every card still starts: none is parked

    read = {t: tracker.get_ticket(t) for t in ("1", "2", "3")}
    assert areas.record_of(read["1"].raw) == (["api"], "text")
    assert areas.record_of(read["2"].raw) == (["web"], "card")
    assert areas.record_of(read["3"].raw) == (["unknown"], "unknown")
    assert read["2"].areas == ["web"] and read["2"].areas_source == "card"
    assert _scan(queue) == ["1", "2", "3"]          # a second scan writes the same record


def test_the_board_view_carries_each_cards_areas_and_their_sentence():
    from beeverforge.api import read_models

    got = areas.area_fields(areas.with_record("## Objective\nx\n", areas.Found(["api"], "text")),
                            "pt-BR")

    assert got["areas"] == ["api"] and got["areas_source"] == "text"
    assert got["areas_said"] == areas.sentence(["api"], "text", "pt-BR")
    assert read_models.BoardCard(**got).areas == ["api"]
    assert areas.area_fields("old card")["areas"] == ["unknown"]
