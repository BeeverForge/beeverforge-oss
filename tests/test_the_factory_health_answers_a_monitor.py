"""`GET /api/v1/health`: the factory's state in one answer a monitor can poll and alarm on.

WHAT IS PROVEN HERE:

  · every check says `ok`, `warn`, `fail` and `unknown` where its threshold and its source say so,
    and a source that could not be read is `unknown`, never `ok`;
  · a source that does not answer gives `unknown` WITHIN the deadline, and its read lands in the
    window for the next answer;
  · the overall status is the worst one, in `RANK`'s order;
  · the answer names no secret: a token planted in the environment, and in the text of a source
    that broke, never reaches it;
  · a code map that stopped matching its code turns `project.knowledge_map` to `warn`, then `fail`,
    with the commits it lacks counted from a real repository; a rebuilt one is `ok` again;
  · a paused poller shows as paused, and alarms by how long — from the time the pause itself
    recorded, or from the first tick it missed, and `unknown` when neither says; a poller switched
    on again is judged from its resume, not from the last round before the pause;
  · a deploy that ended red and whose card a later green run delivered is `ok`, with that run
    named; red only while the card is undelivered;
  · a configured model the installed library cannot run makes `factory.search_by_meaning` `fail`,
    with the versions installed and no path; no model is a warning, words chosen on purpose `ok`;
  · the product's searches and syncs record, beside its index, whether the meaning stage ran — a
    write that fails never costs the search — and `project.product_search` warns at a search by
    words and fails when every search of the window was one;
  · the route is the panel's floor read: 401 with no credential, 403 for a product credential,
    and its body is the model it declares.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.observability import factory_health as fh
from tests import the_git_bed

git_bed = the_git_bed.git_bed

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
T = dict(fh.DEFAULTS)


def ago(**delta) -> str:
    return (NOW - timedelta(**delta)).isoformat()


@pytest.fixture(autouse=True)
def _fresh():
    fh.forget()
    yield
    fh.forget()


# ── every check, every verdict ──────────────────────────────────────────────────────────────────

def _floor(*, jobs=(), slots=1, intake=None) -> dict:
    return {"connected": True, "jobs": list(jobs), "slots": slots,
            "intake": intake if intake is not None else
            {"known": True, "on": True, "every_s": 180, "fired_ago_s": 30, "next_in_s": 150,
             "fired_at": ago(seconds=30)}}


def _paused(**intake) -> dict:
    """A floor whose poller is paused, with a note in a person's words; `intake` adds what the
    schedule says besides (`switched_at` from the note's stamp, its last tick)."""
    return _floor(intake={"known": True, "on": False, "note": "held by a person's words",
                          **intake})


#: A merged job whose after-merge deploy watch ended red an hour ago.
_RED_JOB = {"project": "shop", "issue": "7", "deploy": "deploy_timeout",
            "close_time": (NOW - timedelta(hours=1)).isoformat()}


def _project(**kw) -> SimpleNamespace:
    return SimpleNamespace(**{"name": "shop", "rounds": "on", "product": None, **kw})


#: The versions of the embedding library and its readers, as the readiness reader hands them on.
_VERSIONS = {"model2vec": "0.4.1", "tokenizers": "0.21.1", "safetensors": "0.5.3"}


def _meaning(reason: str, mode: str = "words") -> dict:
    """What `_read_search_by_meaning` hands the check: the row's mode, the one word for why, and
    the installed versions."""
    return {"mode": mode, "reason": reason, "versions": dict(_VERSIONS)}


def _searched(*searches, meaning: str = "on", items: int = 100, with_vector: int = 100) -> dict:
    """A product's record of searches by meaning (`product/index/meaning_record.py`): the index's
    last sync, and `searches` as `(minutes ago, why)` — why `""` for one that ran by meaning."""
    return {"meaning": meaning,
            "index": {"at": ago(hours=1), "items": items, "with_vector": with_vector},
            "searches": [{"at": ago(minutes=m), "ran": not why, **({"why": why} if why else {})}
                         for m, why in searches]}


CASES = [
    # (what, the check, the status it must say)
    ("engine answers", lambda: fh.engine_check({"ok": True}), fh.OK),
    ("engine silent", lambda: fh.engine_check({"ok": False, "detail": "x"}), fh.FAIL),
    ("engine late", lambda: fh.engine_check(fh.LATE), fh.UNKNOWN),
    ("worker polls", lambda: fh.worker_check({"pollers": 1, "last_seen": ago(seconds=5)}, {}, T,
                                             NOW), fh.OK),
    ("no worker", lambda: fh.worker_check({"pollers": 0, "last_seen": None}, {}, T, NOW), fh.FAIL),
    ("worker gone quiet", lambda: fh.worker_check({"pollers": 1, "last_seen": ago(minutes=10)},
                                                  {}, T, NOW), fh.FAIL),
    ("worker unread", lambda: fh.worker_check(fh.BROKEN, {}, T, NOW), fh.UNKNOWN),
    ("builds agree", lambda: fh.version_check({"version": "1", "agree": True}), fh.OK),
    ("builds differ", lambda: fh.version_check({"version": "1", "agree": False}), fh.WARN),
    ("version unread", lambda: fh.version_check(fh.BROKEN), fh.UNKNOWN),
    ("registry", lambda: fh.registry_check([_project()]), fh.OK),
    ("registry unread", lambda: fh.registry_check(fh.BROKEN), fh.UNKNOWN),
    ("poller live", lambda: fh.poller_check(_floor(), T, NOW), fh.OK),
    ("poller dead", lambda: fh.poller_check(_floor(intake={
        "known": True, "on": True, "every_s": 180, "fired_ago_s": 7200, "next_in_s": 0,
        "fired_at": ago(hours=2)}), T, NOW), fh.FAIL),
    ("poller late", lambda: fh.poller_check(_floor(intake={
        "known": True, "on": True, "every_s": 180, "fired_ago_s": 600, "next_in_s": 20,
        "fired_at": ago(minutes=10)}), T, NOW), fh.WARN),
    ("poller unread", lambda: fh.poller_check(_floor(intake={"known": False}), T, NOW),
     fh.UNKNOWN),
    ("poller paused a moment ago", lambda: fh.poller_check(_paused(switched_at=ago(minutes=2)),
                                                          T, NOW), fh.OK),
    ("poller paused, nothing says since when", lambda: fh.poller_check(_paused(), T, NOW),
     fh.UNKNOWN),
    ("lanes idle", lambda: fh.lanes_check(_floor(), T, NOW), fh.OK),
    ("lanes long job", lambda: fh.lanes_check(_floor(jobs=[
        {"status": "running", "start_time": ago(hours=5)}]), T, NOW), fh.WARN),
    ("lanes very long job", lambda: fh.lanes_check(_floor(jobs=[
        {"status": "running", "start_time": ago(hours=11)}]), T, NOW), fh.FAIL),
    ("lanes wedged", lambda: fh.lanes_check(_floor(jobs=[
        {"status": "running", "start_time": ago(hours=1), "wedged": True}]), T, NOW), fh.FAIL),
    ("lanes, a job that waits for a person for days", lambda: fh.lanes_check(_floor(jobs=[
        {"status": "running", "attention": True, "place": "waiting",
         "start_time": ago(days=4)}]), T, NOW), fh.OK),
    ("lanes unread", lambda: fh.lanes_check({"jobs": None}, T, NOW), fh.UNKNOWN),
    ("nobody waited on", lambda: fh.waiting_check(_floor(), T, NOW), fh.OK),
    ("waits a day", lambda: fh.waiting_check(_floor(jobs=[
        {"status": "running", "attention": True, "start_time": ago(hours=30)}]), T, NOW), fh.WARN),
    ("waits days", lambda: fh.waiting_check(_floor(jobs=[
        {"status": "running", "attention": True, "start_time": ago(days=4)}]), T, NOW), fh.FAIL),
    ("waiting unread", lambda: fh.waiting_check(fh.LATE, T, NOW), fh.UNKNOWN),
    ("models answer", lambda: fh.model_routes_check({"claude_code/opus": ago(hours=1)}, T, NOW),
     fh.OK),
    ("models quiet", lambda: fh.model_routes_check({"claude_code/opus": ago(days=3)}, T, NOW),
     fh.WARN),
    ("no model recorded", lambda: fh.model_routes_check({}, T, NOW), fh.UNKNOWN),
    ("disk fine", lambda: fh.disk_check({"disk_used": 50, "disk_total": 100}, T), fh.OK),
    ("disk filling", lambda: fh.disk_check({"disk_used": 85, "disk_total": 100}, T), fh.WARN),
    ("disk full", lambda: fh.disk_check({"disk_used": 95, "disk_total": 100}, T), fh.FAIL),
    ("disk unread", lambda: fh.disk_check(fh.BROKEN, T), fh.UNKNOWN),
    ("memory fine", lambda: fh.memory_check({"memory_total": 100, "memory_available": 60}, T),
     fh.OK),
    ("memory tight", lambda: fh.memory_check({"memory_total": 100, "memory_available": 10}, T),
     fh.WARN),
    ("memory out", lambda: fh.memory_check({"memory_total": 100, "memory_available": 2}, T),
     fh.FAIL),
    ("memory unmeasured", lambda: fh.memory_check({"memory_total": None}, T), fh.UNKNOWN),
    ("no notice", lambda: fh._notices("factory.notices", [[]], T, NOW, "x"), fh.OK),
    ("notice a day old", lambda: fh._notices("factory.notices", [[ago(hours=30)]], T, NOW, "x"),
     fh.WARN),
    ("notice days old", lambda: fh._notices("factory.notices", [[ago(days=4)]], T, NOW, "x"),
     fh.FAIL),
    ("notices unread", lambda: fh._notices("factory.notices", [fh.BROKEN], T, NOW, "x"),
     fh.UNKNOWN),
    ("one inbox unread", lambda: fh._notices("factory.notices", [[], fh.BROKEN], T, NOW, "x"),
     fh.UNKNOWN),
    ("project inbox empty", lambda: fh._notices("project.notices", [[]], T, NOW, "x"), fh.OK),
    ("project notice days old", lambda: fh._notices("project.notices", [[ago(days=4)]], T, NOW,
                                                    "x"), fh.FAIL),
    ("project inbox unread", lambda: fh._notices("project.notices", [fh.LATE], T, NOW, "x"),
     fh.UNKNOWN),
    ("no product", lambda: fh.context_index_check(None, T, NOW), fh.OK),
    ("index fresh", lambda: fh.context_index_check({"refreshed_at": ago(hours=2),
                                                    "outcome": "refreshed"}, T, NOW), fh.OK),
    ("index behind", lambda: fh.context_index_check({"refreshed_at": ago(hours=20),
                                                     "outcome": "refreshed"}, T, NOW), fh.WARN),
    ("index stopped", lambda: fh.context_index_check({"refreshed_at": ago(days=3),
                                                      "outcome": "refreshed"}, T, NOW), fh.FAIL),
    ("index failed last", lambda: fh.context_index_check({"refreshed_at": ago(hours=2),
                                                          "outcome": "failed"}, T, NOW), fh.WARN),
    ("index never", lambda: fh.context_index_check({"refreshed_at": None}, T, NOW), fh.UNKNOWN),
    ("the memory is up to date", lambda: fh.product_memory_check(
        {"at": NOW.isoformat(), "lines": 0, "chars": 0, "conversations": 0, "oldest": ""}, T, NOW),
     fh.OK),
    ("no product, no memory", lambda: fh.product_memory_check(None, T, NOW), fh.OK),
    ("the memory was never measured", lambda: fh.product_memory_check({}, T, NOW), fh.UNKNOWN),
    ("the memory record unread", lambda: fh.product_memory_check(fh.BROKEN, T, NOW), fh.UNKNOWN),
    ("board reads", lambda: fh.board_check({"board": True, "columns": 5}), fh.OK),
    ("a board read in part", lambda: fh.board_check({"board": True, "columns": 5,
                                                     "part": "the first 9 cards"}), fh.WARN),
    ("no board", lambda: fh.board_check({"board": False}), fh.OK),
    ("no limit reached", lambda: fh.limits_check({}, T), fh.OK),
    ("a cut that was told", lambda: fh.limits_check({"build.log": 5}, T), fh.OK),
    ("a document shown in part", lambda: fh.limits_check({"review.document": 9}, T), fh.OK),
    ("a limit that held a card", lambda: fh.limits_check({"review.criterion": 1}, T), fh.WARN),
    ("the limits unread", lambda: fh.limits_check(fh.BROKEN, T), fh.UNKNOWN),
    ("board refused", lambda: fh.board_check({"board": True, "columns": None}), fh.FAIL),
    ("board late", lambda: fh.board_check(fh.LATE), fh.UNKNOWN),
    ("board without columns", lambda: fh.board_check({"board": True, "columns": None,
                                                      "columnless": True}), fh.FAIL),
    ("forge answers", lambda: fh.forge_check(True), fh.OK),
    ("forge refuses", lambda: fh.forge_check(False), fh.FAIL),
    ("forge unread", lambda: fh.forge_check(fh.BROKEN), fh.UNKNOWN),
    ("pickup on", lambda: fh.pickup_check({"enabled": True}), fh.OK),
    ("pickup off", lambda: fh.pickup_check({"enabled": False}), fh.OK),
    ("pickup unread", lambda: fh.pickup_check({"enabled": None}), fh.UNKNOWN),
    ("todo empty", lambda: fh.todo_check({"board": True, "columns": 4, "todo": []},
                                         {"enabled": True}, T, NOW), fh.OK),
    ("todo stuck", lambda: fh.todo_check({"board": True, "columns": 4, "todo": [ago(days=3)]},
                                         {"enabled": True}, T, NOW), fh.WARN),
    ("todo while pickup off", lambda: fh.todo_check({"board": True, "columns": 4,
                                                     "todo": [ago(days=3)]},
                                                    {"enabled": False}, T, NOW), fh.OK),
    ("todo unread", lambda: fh.todo_check({"board": True, "columns": None}, {"enabled": True}, T,
                                          NOW), fh.UNKNOWN),
    ("needs action fresh", lambda: fh.needs_action_check({"board": True, "columns": 4,
                                                          "needs_action": [ago(hours=1)]}, T,
                                                         NOW), fh.OK),
    ("needs action a day", lambda: fh.needs_action_check({"board": True, "columns": 4,
                                                          "needs_action": [ago(hours=30)]}, T,
                                                         NOW), fh.WARN),
    ("needs action days", lambda: fh.needs_action_check({"board": True, "columns": 4,
                                                         "needs_action": [ago(days=4)]}, T,
                                                        NOW), fh.FAIL),
    ("needs action late", lambda: fh.needs_action_check(fh.LATE, T, NOW), fh.UNKNOWN),
    ("deploy green", lambda: fh.deploy_check(_floor(jobs=[
        {"project": "shop", "deploy": "deployed", "close_time": ago(hours=1)}]), "shop", NOW),
     fh.OK),
    ("deploy red", lambda: fh.deploy_check(_floor(jobs=[
        {"project": "shop", "deploy": "deployed", "close_time": ago(hours=5)},
        {"project": "shop", "deploy": "deploy_failed", "close_time": ago(hours=1)}]), "shop",
        NOW), fh.FAIL),
    ("deploy red, delivered by a later run", lambda: fh.deploy_check(
        _floor(jobs=[_RED_JOB]), "shop", NOW,
        {"card": "7", "delivered": True, "run": "812", "run_sha": "8d2e4410aa01",
         "at": ago(minutes=30)}), fh.OK),
    ("deploy red, not delivered", lambda: fh.deploy_check(
        _floor(jobs=[_RED_JOB]), "shop", NOW, {"card": "7", "delivered": False}), fh.FAIL),
    ("deploy red, its record unread", lambda: fh.deploy_check(
        _floor(jobs=[_RED_JOB]), "shop", NOW, fh.BROKEN), fh.FAIL),
    ("no deploy watched", lambda: fh.deploy_check(_floor(), "shop", NOW), fh.OK),
    ("deploys unread", lambda: fh.deploy_check({"jobs": None}, "shop", NOW), fh.UNKNOWN),
    ("box proven", lambda: fh.box_check({"enabled": True, "box": {"state": "proven"}}), fh.OK),
    ("box expired, pickup on", lambda: fh.box_check({"enabled": True,
                                                     "box": {"state": "expired"}}), fh.FAIL),
    ("box expired, pickup off", lambda: fh.box_check({"enabled": False,
                                                      "box": {"state": "expired"}}), fh.WARN),
    ("box unread", lambda: fh.box_check({"box": {"state": "unknown"}}), fh.UNKNOWN),
    ("box not gated", lambda: fh.box_check({"enabled": True, "box": {"state": "not-gated"}}),
     fh.OK),
    ("box failed", lambda: fh.box_check({"enabled": True, "box": {"state": "failed"}}), fh.FAIL),
    ("readiness counted", lambda: fh.readiness_check({"readiness": {"door": "shadow",
                                                                    "held": 2}}), fh.OK),
    ("readiness unread", lambda: fh.readiness_check({"readiness": None}), fh.UNKNOWN),
    ("search by meaning runs", lambda: fh.search_by_meaning_check(_meaning("runs", "semantic")),
     fh.OK),
    ("words only, chosen on purpose", lambda: fh.search_by_meaning_check(
        _meaning("turned-off", "off")), fh.OK),
    ("an add-on's row, not built here", lambda: fh.search_by_meaning_check(
        _meaning("add-on", "add-on")), fh.OK),
    ("no model configured", lambda: fh.search_by_meaning_check(_meaning("not-configured")),
     fh.WARN),
    ("a model the library cannot run", lambda: fh.search_by_meaning_check(
        _meaning("library-cannot-run", "broken")), fh.FAIL),
    ("a configured model that cannot be used", lambda: fh.search_by_meaning_check(
        _meaning("model-unusable")), fh.FAIL),
    ("an embed row nobody ships", lambda: fh.search_by_meaning_check(_meaning("unknown-row")),
     fh.FAIL),
    ("readiness of the model unread", lambda: fh.search_by_meaning_check(fh.LATE), fh.UNKNOWN),
    ("searches by meaning", lambda: fh.product_search_check(_searched((5, ""), (2, "")), T, NOW),
     fh.OK),
    ("one search by words", lambda: fh.product_search_check(
        _searched((5, "no-model"), (2, "")), T, NOW), fh.WARN),
    ("every search by words", lambda: fh.product_search_check(
        _searched((50, "no-model"), (20, "no-model"), (2, "stage-failed")), T, NOW), fh.FAIL),
    ("half the index without a vector", lambda: fh.product_search_check(
        _searched((5, ""), with_vector=50), T, NOW), fh.WARN),
    ("searches by words on purpose", lambda: fh.product_search_check(
        _searched((50, "off"), (20, "off"), (2, "off"), meaning="off", with_vector=0), T, NOW),
     fh.OK),
    ("no product, no searches", lambda: fh.product_search_check(None, T, NOW), fh.OK),
    ("no search recorded yet", lambda: fh.product_search_check({}, T, NOW), fh.UNKNOWN),
    ("searches unread", lambda: fh.product_search_check(fh.BROKEN, T, NOW), fh.UNKNOWN),
    ("the memory is up to date", lambda: fh.product_memory_check(
        {"at": NOW.isoformat(), "lines": 0, "chars": 0, "conversations": 0, "oldest": ""}, T, NOW),
     fh.OK),
    ("no product, no memory", lambda: fh.product_memory_check(None, T, NOW), fh.OK),
    ("the memory was never measured", lambda: fh.product_memory_check({}, T, NOW), fh.UNKNOWN),
    ("the memory record unread", lambda: fh.product_memory_check(fh.BROKEN, T, NOW), fh.UNKNOWN),
]


@pytest.mark.parametrize(("what", "check", "status"), CASES, ids=[c[0] for c in CASES])
def test_every_check_says_its_status(what, check, status):
    said = check()
    assert said.status == status, (what, said)
    assert said.said and said.name.count(".") == 1
    assert said.name in fh.FACTORY_CHECKS + fh.PROJECT_CHECKS


def test_every_named_check_has_ok_warn_or_fail_and_unknown_above():
    """Each name the answer can carry is exercised by at least an `ok` (or a fact that cannot be
    worse) and an `unknown` in `CASES` — a check added without its cases fails here."""
    seen: dict[str, set[str]] = {}
    for _what, check, status in CASES:
        seen.setdefault(check().name, set()).add(status)
    for name in fh.FACTORY_CHECKS + fh.PROJECT_CHECKS:
        if name == "project.knowledge_map":
            continue        # proven below, against a record
        assert fh.UNKNOWN in seen.get(name, set()), name
        assert fh.OK in seen.get(name, set()), name


# ── the code map, read against a real repository ────────────────────────────────────────────────

def _git(repo: Path, *args: str, when: str = "2026-12-15T10:00:00+00:00") -> str:
    # THE PROCESS'S OWN ENVIRONMENT, with who and when on top: the suite's git config rides in it
    # (`tests/conftest.py`), and a git started without it runs its automatic maintenance
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True, env=env).stdout.strip()


@pytest.fixture
def code(tmp_path, git_bed) -> Path:
    """A small code repository of one commit on `main`, from the bed
    (`the_git_bed.a_served_tree`)."""
    src = tmp_path / "plain"
    (src / "shop").mkdir(parents=True)
    (src / "shop" / "__init__.py").write_text("")
    (src / "shop" / "cart.py").write_text("def total():\n    return 1\n")
    return the_git_bed.a_served_tree(git_bed, src, tmp_path / "code")


def _publish(repo: Path, dest: Path) -> None:
    from beeverforge.knowledge.bundle import build_bundle, write_bundle_dir

    head = _git(repo, "rev-parse", "HEAD")
    write_bundle_dir(build_bundle(repo, commit=head, generated_at=NOW.isoformat()), dest,
                     force=True)


def test_a_merge_outside_the_factory_turns_the_map_stale_and_a_rebuild_turns_it_back(code,
                                                                                    tmp_path):
    from beeverforge.knowledge import freshness

    live = tmp_path / "live"
    _publish(code, live)
    built_on = _git(code, "rev-parse", "HEAD")
    fresh = freshness.reading(live, code, round_word="reading", now=NOW.isoformat())
    assert fresh["trusted"] is True and fresh["behind"] == 0 and fresh["built_on"] == built_on
    project = _project()
    assert fh.knowledge_map_check(fresh, project, T, NOW).status == fh.OK

    # a merge made by a person on the forge: the map the readers hold no longer matches
    (code / "shop" / "cart.py").write_text("def total():\n    return 2\n")
    _git(code, "commit", "-q", "-am", "two", when="2026-12-15T09:00:00+01:00")
    stale = freshness.reading(live, code, round_word="reading", now=NOW.isoformat(),
                              previous=fresh)
    assert stale["trusted"] is False and stale["behind"] == 1
    assert stale["cause"] == freshness.CODE_MOVED
    # since the commit it lacks landed — in UTC, whatever offset its committer wrote
    assert stale["stale_since"] == "2026-12-15T08:00:00+00:00"

    one_day_on = NOW + timedelta(hours=4)       # 28 h since the merge: warn
    said = fh.knowledge_map_check({**stale, "read_at": one_day_on.isoformat()}, project, T,
                                  one_day_on)
    assert said.status == fh.WARN, said
    assert said.value["behind"] == 1 and said.value["trusted"] is False
    assert said.since == "2026-12-15T08:00:00+00:00"
    days_on = NOW + timedelta(days=3)
    assert fh.knowledge_map_check({**stale, "read_at": days_on.isoformat()}, project, T,
                                  days_on).status == fh.FAIL

    # the refresh rebuilds it: up to date again
    _publish(code, live)
    rebuilt = freshness.reading(live, code, round_word="published", now=NOW.isoformat(),
                                previous=stale)
    assert rebuilt["trusted"] is True and rebuilt["behind"] == 0 and rebuilt["stale_since"] is None
    assert fh.knowledge_map_check(rebuilt, project, T, NOW).status == fh.OK


def test_a_commit_that_moves_nothing_the_map_holds_leaves_it_trusted_and_says_how_far(code,
                                                                                     tmp_path):
    from beeverforge.knowledge import freshness

    live = tmp_path / "live"
    _publish(code, live)
    (code / "NOTES.txt").write_text("not a source the map surveys\n")
    _git(code, "add", "-A")
    _git(code, "commit", "-q", "-m", "notes")
    said = freshness.reading(live, code, round_word="unchanged", now=NOW.isoformat())
    assert said["trusted"] is True and said["behind"] == 1 and said["stale_since"] is None
    check = fh.knowledge_map_check(said, _project(), T, NOW)
    assert check.status == fh.OK and check.value["behind"] == 1
    assert "none moving what it maps" in check.said


def test_a_map_that_stops_matching_after_days_of_unmapped_commits_is_stale_from_the_change(
        code, tmp_path):
    """Trusted, then commits that move nothing the map holds (the map is not rebuilt, so it stays
    built on the old commit), then a change it maps: stale since THAT change, not since the first
    unmapped commit days before — a map that stopped matching a moment ago is not `fail`."""
    from beeverforge.knowledge import freshness

    live = tmp_path / "live"
    _publish(code, live)
    (code / "NOTES.txt").write_text("not a source the map surveys\n")
    _git(code, "add", "-A")
    _git(code, "commit", "-q", "-m", "notes", when="2026-12-12T09:00:00+00:00")
    trusted = freshness.reading(live, code, round_word="unchanged", now="2026-12-13T09:00:00+00:00")
    assert trusted["trusted"] is True and trusted["behind"] == 1

    (code / "shop" / "cart.py").write_text("def total():\n    return 2\n")
    _git(code, "commit", "-q", "-am", "two", when="2026-12-16T11:30:00+00:00")
    stale = freshness.reading(live, code, round_word="reading", now=NOW.isoformat(),
                              previous=trusted)
    assert stale["trusted"] is False and stale["behind"] == 2
    assert stale["stale_since"] == "2026-12-16T11:30:00+00:00"
    assert fh.knowledge_map_check(stale, _project(), T, NOW).status == fh.OK


def test_a_trusted_map_judged_stale_at_the_same_code_is_stale_from_that_reading_not_from_days_ago(
        code, tmp_path):
    """No new commit, yet the map is no longer trusted (an upgraded generator, or the round's own
    judgement): it went stale after the last trusted reading, so it is `ok` for its first day and
    never dated back to an unmapped commit days old."""
    from beeverforge.knowledge import freshness

    live = tmp_path / "live"
    _publish(code, live)
    (code / "NOTES.txt").write_text("not a source the map surveys\n")
    _git(code, "add", "-A")
    _git(code, "commit", "-q", "-m", "notes", when="2026-12-12T09:00:00+00:00")
    read_at = "2026-12-16T11:00:00+00:00"
    trusted = freshness.reading(live, code, round_word="unchanged", now=read_at)
    assert trusted["trusted"] is True and trusted["behind"] == 1

    stale = freshness.reading(live, code, round_word="reading", now=NOW.isoformat(),
                              previous=trusted, served_why="older-generator")
    assert stale["trusted"] is False and stale["head"] == trusted["head"]
    assert stale["stale_since"] == read_at
    assert fh.knowledge_map_check(stale, _project(), T, NOW).status == fh.OK


def test_the_record_round_trips_through_the_projects_journal_directory(code, tmp_path,
                                                                       monkeypatch):
    from beeverforge.knowledge import freshness

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    project = SimpleNamespace(name="shop", repo_path="")
    assert freshness.read(project) is None
    live = tmp_path / "live"
    _publish(code, live)
    freshness.note(project, live, code, round_word=freshness.READING)
    kept = freshness.read(project)
    assert kept["trusted"] is True and kept["head"] == _git(code, "rev-parse", "HEAD")
    freshness.note_not_kept(project, "off")
    assert freshness.read(project)["round"] == "off"
    assert fh.knowledge_map_check(freshness.read(project), _project(), T, NOW).status == fh.OK


def test_the_refresh_records_what_it_found_and_a_round_that_dies_leaves_the_map_stale(
        tmp_path, monkeypatch):
    """The worker's own refresh (`activities._do_refresh_knowledge`) writes the record the core
    reads: published and trusted after a round; a merge made outside the factory, then a round that
    dies before it rebuilds, leaves the reading taken at its start — the map behind by that merge."""
    import beeverforge.knowledge as knowledge
    from beeverforge.knowledge import freshness
    from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
    from tests.test_knowledge_pipeline import _client_repo, _context_repo, _patch_activity
    from tests.test_knowledge_pipeline import _git as git

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    remote, work = _client_repo(tmp_path)
    context = _context_repo(tmp_path, with_docs=False)
    acts = _patch_activity(monkeypatch, tmp_path, remote, context)
    inp = KnowledgeRefreshInput(project="p")
    project = SimpleNamespace(name="p", repo_path="", rounds="on")

    assert acts._do_refresh_knowledge(inp).startswith("published")
    kept = freshness.read(project)
    assert kept["round"] == "published" and kept["trusted"] is True and kept["behind"] == 0
    assert fh.knowledge_map_check(kept, project, T, datetime.now(UTC)).status == fh.OK

    (work / "core" / "rules.py").write_text("def decide(x):\n    return -x\n")
    git(work, "commit", "-qam", "a merge made on the forge")
    git(work, "push", "-q", "origin", "main")

    def dies(*_a, **_k):
        raise RuntimeError("the round died mid-way")

    builds = knowledge.build_bundle
    monkeypatch.setattr(knowledge, "build_bundle", dies)
    assert acts._do_refresh_knowledge(inp).startswith("failed")
    stale = freshness.read(project)
    assert stale["round"] == freshness.READING
    assert stale["trusted"] is False and stale["behind"] == 1
    assert stale["cause"] == freshness.CODE_MOVED
    later = datetime.now(UTC) + timedelta(hours=30)
    said = fh.knowledge_map_check({**stale, "read_at": later.isoformat()}, project, T, later)
    assert said.status == fh.WARN and said.value["behind"] == 1

    monkeypatch.setattr(knowledge, "build_bundle", builds)
    assert acts._do_refresh_knowledge(inp).startswith("published")
    assert freshness.read(project)["trusted"] is True


def test_a_map_nobody_recorded_is_unknown_and_an_old_reading_warns():
    project = _project()
    assert fh.knowledge_map_check(None, project, T, NOW).status == fh.UNKNOWN
    assert fh.knowledge_map_check(fh.BROKEN, project, T, NOW).status == fh.UNKNOWN
    old = {"round": "unchanged", "trusted": True, "behind": 0, "read_at": ago(hours=20)}
    said = fh.knowledge_map_check(old, project, T, NOW)
    assert said.status == fh.WARN and "not running" in said.said
    # a project whose rounds are off is read only after a merge: an old reading is not an alarm
    assert fh.knowledge_map_check(old, _project(rounds="off"), T, NOW).status == fh.OK
    assert fh.knowledge_map_check({**old, "trusted": None}, project, T, NOW).status == fh.UNKNOWN


# ── the poller ──────────────────────────────────────────────────────────────────────────────────

def test_a_paused_poller_shows_paused_and_alarms_by_how_long():
    """The age is the pause's own: the time `hold_poller` stamped at the end of the note, which
    `view.intake` hands on as `switched_at`."""
    brief = fh.poller_check(_paused(switched_at=ago(minutes=10)), T, NOW)
    assert brief.status == fh.OK and "paused" in brief.said and brief.value["state"] == "paused"
    assert brief.value["paused_s"] == 600 and brief.value["paused_from"] == "note"
    assert fh.poller_check(_paused(switched_at=ago(minutes=45)), T, NOW).status == fh.WARN
    long = fh.poller_check(_paused(switched_at=ago(hours=3)), T, NOW)
    assert long.status == fh.FAIL and long.since == ago(hours=3)
    # the note an operator left is a person's words: never in the answer
    assert "person's words" not in json.dumps(long.as_dict())


def test_a_pause_reaches_fail_at_its_threshold_and_not_before():
    """SEEN ON A DEPLOYMENT (thresholds of one and three minutes): `warn` the second the poller
    was paused, and still `warn` three and a half minutes in. The age was read from a field the
    engine does not move for a pause, so it was never known."""
    t = {**T, "poller_paused_warn_minutes": 1, "poller_paused_fail_minutes": 3}

    def after(**age) -> str:
        return fh.poller_check(_paused(switched_at=ago(**age)), t, NOW).status

    assert after(seconds=5) == fh.OK, "a pause for a two-minute install alarmed at once"
    assert after(seconds=90) == fh.WARN
    assert after(seconds=210) == fh.FAIL, "a poller left paused never reached fail"


def test_a_pause_that_recorded_no_time_is_judged_from_the_first_tick_it_missed():
    """Paused on the engine's own screen, or by a version before the stamp: the schedule's last
    tick still bounds it. One interval after that tick the poller missed its first: paused for
    that long at least — and the value says the age is that bound, not the pause's own record."""
    def missed(**since_the_last_tick) -> fh.Check:
        return fh.poller_check(_paused(every_s=180, fired_at=ago(**since_the_last_tick),
                                       fired_ago_s=timedelta(**since_the_last_tick)
                                       .total_seconds()), T, NOW)

    fresh = missed(minutes=2)
    assert fresh.status == fh.OK and fresh.value["paused_s"] == 0
    assert fresh.value["paused_from"] == "last-tick" and "at least" in fresh.said
    assert missed(minutes=40).status == fh.WARN
    days = missed(days=2)
    assert days.status == fh.FAIL, "a poller left paused for days stayed a warning"
    assert days.since == (NOW - timedelta(days=2) + timedelta(seconds=180)).isoformat()


def test_a_pause_nothing_can_date_is_unknown_never_a_warning_that_cannot_fail():
    said = fh.poller_check(_paused(), T, NOW)
    assert said.status == fh.UNKNOWN and said.value["paused_s"] is None
    assert said.value["paused_from"] is None and said.since is None
    assert "nothing says since when" in said.said


def test_a_poller_switched_on_again_is_judged_from_its_resume_not_from_before_the_pause():
    """SEEN AT EVERY INSTALL: paused for an hour and a half, resumed, and for one round the check
    said "switched on and does not fire" — the age of the last round before the pause, judged as
    if the schedule had been on all along."""
    def resumed(seconds: float | None, *, next_in_s: float = 150) -> fh.Check:
        return fh.poller_check(_floor(intake={
            "known": True, "on": True, "every_s": 180, "next_in_s": next_in_s,
            "fired_ago_s": 5400, "fired_at": ago(minutes=90),
            **({} if seconds is None else {"switched_ago_s": seconds,
                                           "switched_at": ago(seconds=seconds)})}), T, NOW)

    just = resumed(20)
    assert just.status == fh.OK and just.value["state"] == "live", just
    assert just.value["resumed_s"] == 20 and just.value["fired_ago_s"] == 5400
    # ...and a resumed poller that then does not fire is still found: late, then dead
    assert resumed(500).status == fh.WARN
    assert resumed(2400).status == fh.FAIL
    assert resumed(20, next_in_s=0).status == fh.FAIL, "resumed, and no next tick"
    # a resume that recorded no time is judged from the last tick, as it always was
    assert resumed(None).status == fh.FAIL
    # a stamp older than the last tick changes nothing: the tick is the newer fact
    ticking = fh.poller_check(_floor(intake={
        "known": True, "on": True, "every_s": 180, "next_in_s": 150, "fired_ago_s": 30,
        "fired_at": ago(seconds=30), "switched_ago_s": 7200}), T, NOW)
    assert ticking.status == fh.OK and "resumed_s" not in ticking.value


class _Schedule:
    """Enough of the engine's schedule handle for `hold_poller` and `view.intake`: the switch and
    its note, and no time for either — which is all the engine keeps of a pause."""

    def __init__(self) -> None:
        self.state = SimpleNamespace(paused=False, note="")

    async def describe(self):
        return SimpleNamespace(schedule=SimpleNamespace(state=self.state, spec=None), info=None)

    async def pause(self, *, note: str) -> None:
        self.state = SimpleNamespace(paused=True, note=note)

    async def unpause(self, *, note: str) -> None:
        self.state = SimpleNamespace(paused=False, note=note)


def test_the_pause_records_when_and_the_readers_get_the_time_and_the_words_apart(monkeypatch):
    """From the lever to the check: `hold_poller` leaves the time at the end of the note, the only
    thing a pause writes on the engine; `view.intake` hands the words and the time on apart."""
    from beeverforge.runtime.temporal import schedule, view

    handle = _Schedule()
    client = SimpleNamespace(get_schedule_handle=lambda _id: handle)

    async def connect():
        return client

    monkeypatch.setattr(schedule, "connect", connect)
    monkeypatch.setattr(view, "_watcher_schedule_ids", lambda: [])
    before = datetime.now(UTC).replace(microsecond=0)
    held = asyncio.run(schedule.hold_poller(on=False, note="rolling to the next version"))
    assert held["note"] == "rolling to the next version", "the caller is handed its own words"
    words, at = schedule.read_note(handle.state.note)
    assert words == "rolling to the next version" and before <= at <= datetime.now(UTC)

    intake = asyncio.run(view.intake(client))
    assert intake["on"] is False and intake["note"] == "rolling to the next version"
    assert intake["switched_at"] == at.isoformat() and 0 <= intake["switched_ago_s"] < 60
    later = at + timedelta(minutes=200)
    said = fh.poller_check({"intake": intake}, T, later)
    assert said.status == fh.FAIL and said.since == at.isoformat()
    assert said.value["paused_from"] == "note" and said.value["paused_s"] == 12000

    # pausing what is paused changes nothing, and answers the first pause's words without the time
    again = asyncio.run(schedule.hold_poller(on=False, note="another reason"))
    assert again == {"changed": False, "was_on": False, "note": "rolling to the next version"}
    # the resume records its own moment the same way
    asyncio.run(schedule.hold_poller(on=True, note="rolled"))
    resumed = asyncio.run(view.intake(client))
    assert resumed["on"] is True and resumed["note"] == "rolled"
    assert 0 <= resumed["switched_ago_s"] < 60


@pytest.mark.parametrize("note", ["held for the release", "", "see [since yesterday]",
                                  "[since 2026-99-99T99:99:99Z]"])
def test_a_note_without_a_stamp_is_a_persons_words_whole_and_says_no_time(note):
    from beeverforge.runtime.temporal import schedule

    assert schedule.read_note(note) == (note, None)
    at = datetime(2026, 12, 16, 9, 30, 5, tzinfo=UTC)
    assert schedule.read_note(schedule.stamped(note, at)) == (note, at)
    # stamped again, it says one time: the new one
    twice = schedule.stamped(schedule.stamped(note, at), at + timedelta(hours=1))
    assert schedule.read_note(twice) == (note, at + timedelta(hours=1))


# ── a deploy that ended red, and what became of its card ───────────────────────────────────────

def test_a_red_deploy_a_later_run_delivered_is_ok_and_names_the_run():
    """SEEN ON A DEPLOYMENT: a card's watch ended with no verdict, a later green run delivered the
    card a minute and a half later, and the check was still `fail` a quarter of an hour on — an
    alarm with nothing left to fix, until another card of the project merged."""
    red = fh.deploy_check(_floor(jobs=[_RED_JOB]), "shop", NOW, {"card": "7", "delivered": False})
    assert red.status == fh.FAIL and red.value["delivered"] is False
    assert red.since == _RED_JOB["close_time"]
    delivered = fh.deploy_check(_floor(jobs=[_RED_JOB]), "shop", NOW, {
        "card": "7", "delivered": True, "run": "812", "run_sha": "8d2e4410aa01",
        "at": ago(minutes=58)})
    assert delivered.status == fh.OK, delivered
    assert delivered.value == {"last": "deploy_timeout", "age_s": 3600, "delivered": True,
                               "run": "812", "run_sha": "8d2e4410aa01",
                               "delivered_at": ago(minutes=58)}
    assert "run 812" in delivered.said and "deploy_timeout" in delivered.said
    # delivered by a person's move into Done: ok too, and no run to name
    by_hand = fh.deploy_check(_floor(jobs=[_RED_JOB]), "shop", NOW,
                              {"card": "7", "delivered": True, "run": None, "at": ago(minutes=5)})
    assert by_hand.status == fh.OK and by_hand.value["run"] is None
    # a record nobody could read leaves the red watch standing, and says so
    unread = fh.deploy_check(_floor(jobs=[_RED_JOB]), "shop", NOW, fh.LATE)
    assert unread.status == fh.FAIL and unread.value["delivered"] is None
    assert "could not be read" in unread.said
    # the newest watched merge decides: a red one before a green one is not asked about
    assert fh._red_card(_floor(jobs=[_RED_JOB, {"project": "shop", "issue": "8",
                                                "deploy": "deployed",
                                                "close_time": NOW.isoformat()}]), "shop") == ""
    assert fh._red_card(_floor(jobs=[_RED_JOB]), "shop") == "7"
    assert fh._red_card(_floor(jobs=[_RED_JOB]), "desk") == ""


@pytest.fixture
def cards_record(tmp_path, monkeypatch):
    """A deployment whose metrics store is a real SQLite file: the cards' record is kept in it."""
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.delenv("BEEVERFORGE_METRICS_TABLE", raising=False)
    return SqliteMetricsSink(tmp_path / "metrics.db")


def _life(sink, card: str, *events) -> None:
    from beeverforge.lifecycle import record

    for seq, (event, by, facts) in enumerate(events, 1):
        assert record.write(sink, "shop", record.Row(
            card=card, seq=seq, event_id=f"{card}-{seq}", event=event, by=by, facts=facts,
            ts=f"2026-12-16T10:{seq:02d}:00+00:00"))


_MERGED = ("merged", "the workflow", {"job_state": "merged"})
_HELD = ("parked", "the workflow", {"job_state": "on_hold", "deploy": {"status": "timeout"}})
_BY_A_LATER_RUN = ("delivered", "the platform", {"job_state": "done", "deploy": {
    "status": "success", "run": "812", "run_sha": "8d2e4410aa01ffee", "merge_sha": "3f9a1c0e",
    "run_url": "https://forge.example/acme/shop/actions/runs/812"}})


def test_what_became_of_a_red_deploys_card_is_read_from_its_record(cards_record, monkeypatch):
    project = _project(name="shop")
    _life(cards_record, "7", _MERGED, _HELD)
    assert fh._read_delivery(project, "7") == {"card": "7", "delivered": False, "at": None,
                                               "run": None, "run_sha": None}
    _life(cards_record, "8", _MERGED, _HELD, _BY_A_LATER_RUN)
    told = fh._read_delivery(project, "#8")
    assert told == {"card": "#8", "delivered": True, "at": "2026-12-16T10:03:00+00:00",
                    "run": "812", "run_sha": "8d2e4410aa01"}
    assert "forge.example" not in json.dumps(told), "the run's link names the client's forge"
    # delivered, then reopened and merged again: that delivery is not this merge's
    _life(cards_record, "9", _MERGED, _HELD, _BY_A_LATER_RUN, ("reopened", "ana", {}), _MERGED,
          _HELD)
    assert fh._read_delivery(project, "9")["delivered"] is False
    # a card with no record at all is not a delivered one
    assert fh._read_delivery(project, "10")["delivered"] is False

    # the whole answer: red while undelivered, ok once the later run delivered it
    async def floor_of(card: str) -> dict:
        return _floor(jobs=[{**_RED_JOB, "issue": card}])

    def deploy() -> dict:
        fh.forget()
        answer = asyncio.run(fh.report())
        return next(c for c in answer["projects"][0]["checks"] if c["name"] == "project.deploy")

    _stub_sources(monkeypatch, projects=[project], _read_floor=lambda: floor_of("7"))
    assert deploy()["status"] == fh.FAIL
    _stub_sources(monkeypatch, projects=[project], _read_floor=lambda: floor_of("8"))
    said = deploy()
    assert said["status"] == fh.OK and said["value"]["run"] == "812", said


def test_the_kept_answer_about_another_card_is_never_this_cards(cards_record, monkeypatch):
    """The project's newest watched merge moves on inside the window: the delivery kept for the
    card before it is dropped, and this card's record is read."""
    project = _project(name="shop")
    _life(cards_record, "8", _MERGED, _HELD, _BY_A_LATER_RUN)
    _life(cards_record, "7", _MERGED, _HELD)
    now = {"card": "8"}

    async def floor():
        return _floor(jobs=[{**_RED_JOB, "issue": now["card"]}])

    _stub_sources(monkeypatch, projects=[project], _read_floor=floor)

    async def both() -> list[str]:
        out = []
        for card in ("8", "7"):
            now["card"] = card
            if "floor" in fh._SOURCES:
                fh._SOURCES["floor"].forget()       # the job list's window ended; the record's not
            answer = await fh.report()
            out.append(next(c for c in answer["projects"][0]["checks"]
                            if c["name"] == "project.deploy")["status"])
        return out

    assert asyncio.run(both()) == [fh.OK, fh.FAIL]


# ── the whole answer ────────────────────────────────────────────────────────────────────────────

def _stub_sources(monkeypatch, *, projects=(), **over):
    """Every source answered by a stub; `over` replaces one by name."""
    async def engine():
        return {"ok": True}

    async def floor():
        return _floor()

    async def worker():
        return {"pollers": 1, "last_seen": datetime.now(UTC).isoformat()}

    stubs = {
        "_read_engine": engine, "_read_floor": floor, "_read_worker": worker,
        "_read_project_row": lambda p: {"name": p.name, "enabled": True,
                                        "box": {"state": "proven"},
                                        "readiness": {"door": "shadow"}},
        "_read_registry": lambda: list(projects),
        "_read_version": lambda: {"version": "1", "agree": True},
        "_read_host": lambda: {"disk_used": 1, "disk_total": 10, "memory_total": 10,
                               "memory_available": 9},
        "_read_models": lambda _projects: {"claude_code/opus": datetime.now(UTC).isoformat()},
        "_read_notices": lambda _p: [],
        "_read_knowledge_map": lambda _p: {"round": "unchanged", "trusted": True, "behind": 0,
                                           "read_at": datetime.now(UTC).isoformat()},
        "_read_context_index": lambda _p: None,
        "_read_product_memory": lambda _p: None,
        "_read_board": lambda _p: {"board": True, "columns": 4, "todo": [], "needs_action": []},
        "_read_forge": lambda _p: True,
        "_read_search_by_meaning": lambda: _meaning("runs", "semantic"),
        "_read_product_search": lambda _p: None,
    }
    stubs.update(over)
    for name, stub in stubs.items():
        monkeypatch.setattr(fh, name, stub)


def _statuses(answer: dict, scope: str = "factory") -> dict[str, str]:
    if scope == "factory":
        checks = answer["factory"]["checks"]
    else:
        checks = next(s for s in answer["projects"] if s["name"] == scope)["checks"]
    return {c["name"]: c["status"] for c in checks}


def test_a_healthy_factory_is_ok_with_the_same_checks_for_every_project(monkeypatch):
    _stub_sources(monkeypatch, projects=[_project(name="shop"), _project(name="desk")])
    answer = asyncio.run(fh.report())
    assert answer["shape"] == fh.SHAPE and answer["status"] == fh.OK, answer
    assert [c["name"] for c in answer["factory"]["checks"]] == list(fh.FACTORY_CHECKS)
    for scope in answer["projects"]:
        assert [c["name"] for c in scope["checks"]] == list(fh.PROJECT_CHECKS)
        for check in scope["checks"]:
            assert set(check) == {"name", "status", "value", "threshold", "since", "said"}
            assert check["since"]            # every check says since when
    assert answer["counts"]["ok"] == len(fh.FACTORY_CHECKS) + 2 * len(fh.PROJECT_CHECKS)


def test_the_overall_status_is_the_worst(monkeypatch):
    stale = {"round": "reading", "trusted": False, "behind": 2, "cause": "code-moved",
             "stale_since": (datetime.now(UTC) - timedelta(days=5)).isoformat(),
             "read_at": datetime.now(UTC).isoformat()}
    _stub_sources(monkeypatch, projects=[_project(name="shop")],
                  _read_host=lambda: {"disk_used": 85, "disk_total": 100, "memory_total": 10,
                                      "memory_available": 9},
                  _read_knowledge_map=lambda _p: stale)
    answer = asyncio.run(fh.report())
    assert _statuses(answer)["factory.disk"] == fh.WARN
    assert answer["factory"]["status"] == fh.WARN
    assert _statuses(answer, "shop")["project.knowledge_map"] == fh.FAIL
    assert answer["projects"][0]["status"] == fh.FAIL
    assert answer["status"] == fh.FAIL
    assert fh._worst([fh.OK, fh.UNKNOWN]) == fh.UNKNOWN
    assert fh._worst([fh.UNKNOWN, fh.WARN]) == fh.WARN


def test_without_the_engines_client_the_worker_is_unknown_and_the_log_says_what_to_install(
        monkeypatch, caplog):
    """The read that asks the engine itself (its workers) is made on an install without the
    `runtime` extra too: it raises the sentence every surface says about it, the check answers
    `unknown`, and the log never holds a raw `ModuleNotFoundError`."""
    import builtins
    import logging

    from beeverforge.runtime.host import CLIENT_MISSING

    real = builtins.__import__

    def _without(name, globals=None, locals=None, fromlist=(), level=0):
        if name.split(".")[0] == "temporalio" or name.startswith("beeverforge.runtime.temporal"):
            raise ModuleNotFoundError("No module named 'temporalio'", name="temporalio")
        return real(name, globals, locals, fromlist, level)

    the_workers = fh._read_worker
    _stub_sources(monkeypatch, _read_worker=the_workers)
    with monkeypatch.context() as patched, caplog.at_level(logging.WARNING, logger=fh.log.name):
        patched.setattr(builtins, "__import__", _without)
        with pytest.raises(RuntimeError) as said:
            asyncio.run(fh._read_worker())
        assert str(said.value) == CLIENT_MISSING
        answer = asyncio.run(fh.report())

    assert _statuses(answer)["factory.worker"] == fh.UNKNOWN
    assert CLIENT_MISSING[:40] in caplog.text and "ModuleNotFoundError" not in caplog.text
    # THE ANSWER SAYS WHAT TO INSTALL, as `/readyz` does: what is missing is a fact about the
    # product, not a detail of the deployment, so it is the one cause the answer may carry.
    worker = next(c for c in answer["factory"]["checks"] if c["name"] == "factory.worker")
    assert CLIENT_MISSING in worker["said"]


def test_without_the_engines_client_every_check_of_the_job_list_says_what_to_install(monkeypatch):
    """The floor's own reader runs for real here: without the client it would hand back empty
    jobs and no error, and the poller, lanes, waiting and deploy checks said only that the list
    could not be read. Each now says what to install."""
    from beeverforge.runtime import host
    from beeverforge.runtime.host import CLIENT_MISSING

    _stub_sources(monkeypatch, projects=[_project(name="shop")], _read_floor=fh._read_floor)
    monkeypatch.setattr(host, "the_client", lambda: False)
    answer = asyncio.run(fh.report())
    assert answer["projects"], "the deploy check must be read for a project"
    checks = {c["name"]: c for c in answer["factory"]["checks"]}
    for name in ("factory.poller", "factory.lanes", "factory.waiting"):
        assert checks[name]["status"] == fh.UNKNOWN, name
        assert CLIENT_MISSING in checks[name]["said"], name
    for project in answer["projects"]:
        deploy = next(c for c in project["checks"] if c["name"] == "project.deploy")
        assert deploy["status"] == fh.UNKNOWN and CLIENT_MISSING in deploy["said"]


def test_a_source_that_raised_is_kept_for_its_window_and_read_again_after(monkeypatch):
    """A monitor polling fast while the engine is down asks it once per window, not once per
    poll; after the window it is asked again."""
    clock = [1000.0]
    monkeypatch.setattr(fh, "_clock", lambda: clock[0])
    calls = []

    async def _fails():
        calls.append(1)
        raise RuntimeError("down")

    source = fh._Source(_fails, lambda: 60.0)
    assert asyncio.run(source.get(1.0)) is fh.BROKEN
    assert asyncio.run(source.get(1.0)) is fh.BROKEN
    assert len(calls) == 1
    clock[0] += 61
    asyncio.run(source.get(1.0))
    assert len(calls) == 2


def test_without_the_engines_client_the_engine_is_unknown_never_failed():
    """The readiness check says the engine cannot be read when its client is missing; nothing is
    known about the engine then, so the health answer says `unknown` with the sentence, and a
    monitor is not told the engine failed."""
    from beeverforge.runtime.host import CLIENT_MISSING

    missing = fh.engine_check({"ok": False, "detail": CLIENT_MISSING})
    assert (missing.status, missing.said) == (fh.UNKNOWN, CLIENT_MISSING)
    down = fh.engine_check({"ok": False, "detail": "the engine did not answer"})
    assert down.status == fh.FAIL


def test_a_worker_threshold_of_zero_turns_the_level_off():
    """`0` turns a level off, as the reference page says for every threshold: a worker that polls
    normally is `ok`, whatever its last poll's age, and the overall status does not turn to
    `fail` because of a setting meant to silence it."""
    t = dict(fh.thresholds(), worker_unseen_fail_seconds=0)
    seen = (NOW - timedelta(minutes=5)).isoformat()
    check = fh.worker_check({"pollers": 2, "last_seen": seen}, {}, t, NOW)
    assert check.status == fh.OK
    t = dict(fh.thresholds(), worker_unseen_fail_seconds=60)
    assert fh.worker_check({"pollers": 2, "last_seen": seen}, {}, t, NOW).status == fh.FAIL


def test_a_source_that_hangs_is_unknown_within_the_deadline_and_lands_for_the_next(monkeypatch):
    monkeypatch.setenv(fh.DEADLINE_VARIABLE, "0.5")
    calls = []

    def slow_board(_p):
        calls.append(1)
        time.sleep(1.5)
        return {"board": True, "columns": 4, "todo": [], "needs_action": []}

    _stub_sources(monkeypatch, projects=[_project(name="shop")], _read_board=slow_board)

    async def twice():
        started = time.monotonic()
        first = await fh.report()
        took = time.monotonic() - started
        await asyncio.sleep(1.5)              # the read still in flight lands in the window
        return first, took, await fh.report()

    first, took, second = asyncio.run(twice())
    assert took < 1.4, f"the answer waited {took:.2f}s for a source that hangs"
    shop = _statuses(first, "shop")
    assert shop["project.board"] == fh.UNKNOWN
    assert shop["project.todo"] == fh.UNKNOWN and shop["project.needs_action"] == fh.UNKNOWN
    late = next(c for c in first["projects"][0]["checks"] if c["name"] == "project.board")
    assert "within the deadline" in late["said"]
    assert shop["project.forge_access"] == fh.OK      # the source beside it is not held
    assert _statuses(second, "shop")["project.board"] == fh.OK
    assert len(calls) == 1, "the second answer read the board again inside its window"


def test_a_source_is_read_once_per_window(monkeypatch):
    calls = []

    def host():
        calls.append(1)
        return {"disk_used": 1, "disk_total": 10, "memory_total": 10, "memory_available": 9}

    _stub_sources(monkeypatch, _read_host=host)

    async def three():
        for _ in range(3):
            await fh.report()

    asyncio.run(three())
    assert len(calls) == 1


PLANTED = "ghp_PLANTEDsecret0123456789abcdefABCDEF"


def test_the_answer_names_no_secret_even_from_a_source_that_broke_saying_it(monkeypatch):
    for var in ("BEEVERFORGE_BOT_TOKEN", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_GH_TOKEN"):
        monkeypatch.setenv(var, PLANTED)

    def leaky(_p):
        raise RuntimeError(f"https://x-access-token:{PLANTED}@forge.example/acme/shop.git refused")

    _stub_sources(monkeypatch, projects=[_project(name="shop")], _read_board=leaky,
                  _read_forge=leaky)
    answer = asyncio.run(fh.report())
    assert PLANTED not in json.dumps(answer)
    assert _statuses(answer, "shop")["project.board"] == fh.UNKNOWN


def test_thresholds_are_settings_and_a_bad_one_is_ignored(monkeypatch):
    monkeypatch.setenv(fh.THRESHOLDS_VARIABLE,
                       "disk_warn_percent=50, no_such_key=3, disk_fail_percent=abc")
    t = fh.thresholds()
    assert t["disk_warn_percent"] == 50
    assert t["disk_fail_percent"] == fh.DEFAULTS["disk_fail_percent"]
    assert "no_such_key" not in t
    assert fh.disk_check({"disk_used": 60, "disk_total": 100}, t).status == fh.WARN


def test_every_threshold_and_check_is_documented():
    doc = (Path(__file__).resolve().parents[1] / "docs" / "reference" / "health.md").read_text(
        encoding="utf-8")
    for key, default in fh.DEFAULTS.items():
        assert f"`{key}`" in doc, key
        assert f"`{key}` | {default:g}" in doc, f"{key}: the default the page states"
    for name in fh.FACTORY_CHECKS + fh.PROJECT_CHECKS:
        assert f"`{name}`" in doc, name
    for variable in (fh.WINDOW_VARIABLE, fh.REMOTE_WINDOW_VARIABLE, fh.DEADLINE_VARIABLE,
                     fh.THRESHOLDS_VARIABLE):
        assert variable in doc, variable


# ── search by meaning ───────────────────────────────────────────────────────────────────────────
#
# SEEN ON A DEPLOYMENT: an unpinned library left the model unable to load in the image, and every
# product search fell back to exact words for days. The worker's log said `semantic stage off` a
# dozen times in seven hours, every search line said `degraded=yes`, and this answer — the one
# thing a monitor polls — had no check that could say it.

@pytest.fixture
def no_embedder_kept():
    from beeverforge.adapters.embed import registry

    registry._reset_for_tests()
    yield
    registry._reset_for_tests()


def _cannot_run(monkeypatch, tmp_path, *, words: str = "get_vocab") -> Path:
    """A model configured and verified that the installed library cannot run — the defect, with
    the row's verification stood in for (a folder of the right files) and its library check made
    to refuse, naming the folder and the library's own words as the real refusal does."""
    from beeverforge.adapters.embed import registry
    from beeverforge.adapters.embed.base import EmbedderUnavailable
    from beeverforge.adapters.embed.local import DIGEST_ENV, MODEL_ENV, LocalRow
    from tests.test_the_hybrid_index import _model_folder

    folder, digest = _model_folder(tmp_path)
    monkeypatch.delenv(registry.KIND_ENV, raising=False)
    monkeypatch.setenv(MODEL_ENV, str(folder))
    monkeypatch.setenv(DIGEST_ENV, digest)
    monkeypatch.setattr(LocalRow, "verified", classmethod(lambda cls: (folder, digest)))

    def cannot(cls):
        raise EmbedderUnavailable(f"the model in {folder} is configured and verified, but the "
                                  f"installed embedding library cannot run it (AttributeError: "
                                  f"'Tokenizer' object has no attribute '{words}')")

    monkeypatch.setattr(LocalRow, "library_works", classmethod(cannot))
    return folder


def test_a_model_the_library_cannot_run_fails_with_the_versions_and_no_path(monkeypatch,
                                                                            tmp_path):
    """The defect itself, through the real readiness of the embed row: `fail`, with the mode, the
    reason and the versions installed — never the folder, never the library's own words, which
    are an exception's text (the doctor says them, at a terminal)."""
    from beeverforge.adapters.embed.local import _version

    folder = _cannot_run(monkeypatch, tmp_path)
    said = fh.search_by_meaning_check(fh._read_search_by_meaning())
    assert said.status == fh.FAIL, said
    assert said.value["mode"] == "broken" and said.value["reason"] == "library-cannot-run"
    assert said.value["configured"] is True
    assert said.value["versions"] == {p: _version(p) for p in
                                      ("model2vec", "tokenizers", "safetensors")}
    for name, version in said.value["versions"].items():
        assert f"{name} {version}" in said.said
    shown = json.dumps(said.as_dict())
    assert str(folder) not in shown and str(tmp_path) not in shown, "a path reached the answer"
    assert "get_vocab" not in shown, "the library's own words reached the answer"
    assert "beeverforge doctor" in said.said


def test_what_the_row_says_decides_the_reason(monkeypatch, tmp_path):
    """Each way the row answers, read for real: no model is a warning (the search works, by words);
    words chosen on purpose is `ok`; a configured model or row that cannot be used is `fail`; a
    model that runs is `ok`."""
    from beeverforge.adapters.embed import registry
    from beeverforge.adapters.embed.local import MODEL_ENV, LocalRow
    from tests.test_the_hybrid_index import _model_folder

    def reads() -> fh.Check:
        return fh.search_by_meaning_check(fh._read_search_by_meaning())

    monkeypatch.delenv(registry.KIND_ENV, raising=False)
    monkeypatch.delenv(MODEL_ENV, raising=False)
    nothing = reads()
    assert (nothing.status, nothing.value["reason"]) == (fh.WARN, "not-configured"), nothing
    assert nothing.value["configured"] is False and "BEEVERFORGE_EMBED=none" in nothing.said

    monkeypatch.setenv(registry.KIND_ENV, "none")
    chosen = reads()
    assert (chosen.status, chosen.value["reason"]) == (fh.OK, "turned-off"), chosen

    monkeypatch.setenv(registry.KIND_ENV, "acme_typo")
    typo = reads()
    assert (typo.status, typo.value["reason"]) == (fh.FAIL, "unknown-row"), typo
    assert "acme_typo" not in json.dumps(typo.as_dict())

    monkeypatch.delenv(registry.KIND_ENV)
    monkeypatch.setenv(MODEL_ENV, str(tmp_path / "no-such-model"))
    gone = reads()
    assert (gone.status, gone.value["reason"]) == (fh.FAIL, "model-unusable"), gone
    assert "no-such-model" not in json.dumps(gone.as_dict())

    folder, digest = _model_folder(tmp_path)
    monkeypatch.setenv(MODEL_ENV, str(folder))
    monkeypatch.setattr(LocalRow, "verified", classmethod(lambda cls: (folder, digest)))
    monkeypatch.setattr(LocalRow, "library_works", classmethod(lambda cls: None))
    runs = reads()
    assert (runs.status, runs.value["reason"], runs.value["mode"]) == (fh.OK, "runs", "semantic")


def test_asking_every_window_says_the_librarys_traceback_once(monkeypatch, caplog):
    """The health answer asks the row once a window — once a minute — and while the library cannot
    run, each ask used to put a warning and its traceback in the core's log. The first is said; the
    same installed set refused again is not said again."""
    import logging
    import sys
    import types

    from beeverforge.adapters.embed import local
    from beeverforge.adapters.embed.base import EmbedderUnavailable

    def broken(*_a, **_k):
        raise AttributeError("'Tokenizer' object has no attribute 'get_vocab'")

    monkeypatch.setitem(sys.modules, "model2vec", types.SimpleNamespace(StaticModel=broken))
    monkeypatch.setattr(local, "_TOLD_CANNOT_RUN", set())
    with caplog.at_level(logging.WARNING, logger=local.log.name):
        for _ in range(3):
            with pytest.raises(EmbedderUnavailable):
                local.LocalRow.library_works()
    told = [r for r in caplog.records if "cannot run here" in r.getMessage()]
    assert len(told) == 1 and told[0].exc_info, [r.getMessage() for r in caplog.records]


def test_the_workers_record_round_trips_from_real_searches_and_syncs(tmp_path, no_embedder_kept):
    """The product's real index, synced and searched as a turn does it: without a model every
    search is recorded as one that did not run by meaning, the core reads it back, and the check
    warns at the first and fails once every search of the window was by words — then a model
    comes back, the index is embedded, and a search by meaning turns `fail` back to `warn`."""
    from beeverforge.contracts.document import CLIENT
    from beeverforge.product.index import meaning_record, retrieval
    from beeverforge.product.index.search import Query, search
    from beeverforge.product.index.sync import sync
    from tests import index_bed as bed

    assert fh._read_product_search(_project()) is None, "a project with no product role"
    project, index = bed.build(tmp_path)
    kept = fh._read_product_search(project)
    assert kept["index"]["items"] > 0 and kept["index"]["with_vector"] == 0
    assert kept["meaning"] == meaning_record.NO_MODEL and not kept.get("searches")

    asked = Query(text="dunning letters for the overdue invoices", audience=CLIENT)

    def now_check() -> fh.Check:
        return fh.product_search_check(fh._read_product_search(project), T, datetime.now(UTC))

    retrieval.run(project, asked, by=retrieval.ENGINE, conversation="")
    one = now_check()
    assert one.status == fh.WARN, one
    assert one.value["searches"] == 1 and one.value["degraded"] == 1
    assert one.value["newest_degraded_why"] == meaning_record.NO_MODEL
    assert one.value["without_vector_percent"] == 100.0

    for _ in range(2):
        retrieval.run(project, asked, by=retrieval.ENGINE, conversation="")
    every = now_check()
    assert every.status == fh.FAIL and every.value["degraded"] == 3, every
    assert every.since is not None

    embedder = bed.ConceptEmbedder()
    sync(index, embedder=embedder)
    search(index, asked, embedder=embedder)
    back = now_check()
    assert back.status == fh.WARN and back.value["searches"] == 4, back
    assert back.value["degraded"] == 3 and back.value["without_vector_percent"] == 0.0
    assert fh._read_product_search(project)["meaning"] == meaning_record.ON

    # NO PERSON'S WORDS: the record holds times, counts and one word — never the query
    held = meaning_record.record_path(index.key).read_text(encoding="utf-8")
    assert "dunning" not in held and "overdue" not in held
    assert "dunning" not in json.dumps(back.as_dict())


def test_a_search_whose_meaning_stage_failed_with_a_model_there_says_so(tmp_path,
                                                                        no_embedder_kept):
    """A model is there and the stage still did not run — the index's vectors are another model's,
    being made again: recorded as `stage-failed`, not as a deployment with no model."""
    from beeverforge.contracts.document import CLIENT
    from beeverforge.product.index import meaning_record
    from beeverforge.product.index.search import Query, search
    from tests import index_bed as bed

    _project, index = bed.build(tmp_path, embedder=bed.ConceptEmbedder(id="stub:first"))
    found = search(index, Query(text="dunning", audience=CLIENT),
                   embedder=bed.ConceptEmbedder(id="stub:second"))
    assert "stub:first" in found.degraded
    newest = meaning_record.read(index.key)["searches"][-1]
    assert newest["ran"] is False and newest["why"] == meaning_record.STAGE_FAILED
    assert meaning_record.read(index.key)["meaning"] == meaning_record.ON


def test_words_chosen_on_purpose_are_recorded_as_such_and_the_check_does_not_apply(
        tmp_path, monkeypatch, no_embedder_kept):
    from beeverforge.adapters.embed.registry import KIND_ENV
    from beeverforge.contracts.document import CLIENT
    from beeverforge.product.index import meaning_record, retrieval
    from beeverforge.product.index.search import Query
    from tests import index_bed as bed

    monkeypatch.setenv(KIND_ENV, "none")
    project, index = bed.build(tmp_path)
    for _ in range(3):
        retrieval.run(project, Query(text="invoice numbering", audience=CLIENT),
                      by=retrieval.ENGINE, conversation="")
    kept = meaning_record.read(index.key)
    assert kept["meaning"] == meaning_record.OFF
    assert {s.get("why") for s in kept["searches"]} == {meaning_record.OFF}
    said = fh.product_search_check(fh._read_product_search(project), T, datetime.now(UTC))
    assert said.status == fh.OK and "does not apply" in said.said, said


def test_a_record_that_cannot_be_written_never_breaks_the_search_and_is_said_once(
        tmp_path, monkeypatch, caplog, no_embedder_kept):
    """A full disk, a read-only volume, a lock that will not come: whatever the write raises, the
    search answers what it found, and the log says it once — not once per search."""
    import logging

    from beeverforge.contracts.document import CLIENT
    from beeverforge.product.index import meaning_record
    from beeverforge.product.index.search import Query, search
    from beeverforge.util import filelock
    from tests import index_bed as bed

    _project, index = bed.build(tmp_path)
    monkeypatch.setattr(meaning_record, "_TOLD", set())
    writes = filelock.replace_atomically

    def refuses(*_a, **_k):
        raise RuntimeError("the volume went read-only")

    monkeypatch.setattr(filelock, "replace_atomically", refuses)
    with caplog.at_level(logging.WARNING, logger=meaning_record.log.name):
        found = [search(index, Query(text="invoice numbering", audience=CLIENT))
                 for _ in range(3)]
    assert all(f.hits for f in found), "a record that could not be written cost the search"
    said = [r for r in caplog.records
            if "BEEVERFORGE_PRODUCT_SEARCH_MEANING_UNRECORDED" in r.getMessage()]
    assert len(said) == 1, [r.getMessage() for r in caplog.records]

    # a write that works again is a fresh start: the next failure is said again
    monkeypatch.setattr(filelock, "replace_atomically", writes)
    search(index, Query(text="invoice numbering", audience=CLIENT))
    monkeypatch.setattr(filelock, "replace_atomically", refuses)
    with caplog.at_level(logging.WARNING, logger=meaning_record.log.name):
        search(index, Query(text="invoice numbering", audience=CLIENT))
    said = [r for r in caplog.records
            if "BEEVERFORGE_PRODUCT_SEARCH_MEANING_UNRECORDED" in r.getMessage()]
    assert len(said) == 2


def test_the_record_keeps_the_newest_searches_only(tmp_path, monkeypatch):
    from beeverforge.product.index import meaning_record
    from beeverforge.product.index.store import Index

    monkeypatch.setattr(meaning_record, "MAX_SEARCHES", 5)
    index = Index("project:shop", path=tmp_path / "index" / "memory.sqlite")
    for n in range(8):
        meaning_record.note_search(index, embedder=None, ran=False,
                                   now=NOW + timedelta(minutes=n))
    held = json.loads(meaning_record.path_beside(index.path).read_text(encoding="utf-8"))
    assert len(held["searches"]) == 5
    assert held["searches"][0]["at"] == (NOW + timedelta(minutes=3)).isoformat()
    assert held["searches"][-1]["at"] == (NOW + timedelta(minutes=7)).isoformat()


def test_a_search_older_than_the_window_is_judged_by_the_newest_search():
    """Nobody searched in the last hour: what the newest search found still stands — the last
    thing known is that it ran by words — and a search by meaning since clears it."""
    t = dict(T)
    old = fh.product_search_check(_searched((300, "no-model"), (200, "no-model")), t, NOW)
    assert old.status == fh.WARN and old.value["searches"] == 0, old
    assert old.since == ago(minutes=200) and "none was made since" in old.said
    cleared = fh.product_search_check(_searched((300, "no-model"), (200, "")), t, NOW)
    assert cleared.status == fh.OK, cleared
    nothing_yet = fh.product_search_check(_searched(), t, NOW)
    assert nothing_yet.status == fh.OK and "no search" in nothing_yet.said


def test_searches_made_while_words_were_chosen_on_purpose_are_not_degraded_ones():
    """The deployment chose words only, then turned the model back on: the searches made while it
    was off were what it chose, and are counted neither for nor against the model."""
    said = fh.product_search_check(_searched((50, "off"), (40, "off"), (2, "")), T, NOW)
    assert said.status == fh.OK and said.value["degraded"] == 0, said
    assert said.value["searches"] == 1


def test_the_product_search_thresholds_are_settings_and_zero_turns_each_level_off(monkeypatch):
    every = _searched((50, "no-model"), (20, "no-model"), (2, "no-model"))
    half = _searched((5, ""), with_vector=50)
    assert fh.product_search_check(every, fh.thresholds(), NOW).status == fh.FAIL

    monkeypatch.setenv(fh.THRESHOLDS_VARIABLE, "product_search_degraded_fail=0")
    assert fh.product_search_check(every, fh.thresholds(), NOW).status == fh.WARN
    monkeypatch.setenv(fh.THRESHOLDS_VARIABLE,
                       "product_search_degraded_fail=0,product_search_degraded_warn=0")
    assert fh.product_search_check(every, fh.thresholds(), NOW).status == fh.OK
    # four searches needed for a fail: three by words is a warning
    monkeypatch.setenv(fh.THRESHOLDS_VARIABLE, "product_search_degraded_fail=4")
    assert fh.product_search_check(every, fh.thresholds(), NOW).status == fh.WARN
    # a window of ten minutes holds one of the three: still every search in it, but fewer than 3
    monkeypatch.setenv(fh.THRESHOLDS_VARIABLE, "product_search_window_hours=0.17")
    short = fh.product_search_check(every, fh.thresholds(), NOW)
    assert short.status == fh.WARN and short.value["searches"] == 1, short

    assert fh.product_search_check(half, fh.thresholds(), NOW).status == fh.WARN
    monkeypatch.setenv(fh.THRESHOLDS_VARIABLE, "product_search_unembedded_warn_percent=60")
    assert fh.product_search_check(half, fh.thresholds(), NOW).status == fh.OK
    monkeypatch.setenv(fh.THRESHOLDS_VARIABLE, "product_search_unembedded_warn_percent=0")
    assert fh.product_search_check(_searched((5, ""), with_vector=0), fh.thresholds(),
                                   NOW).status == fh.OK


def test_the_whole_answer_alarms_on_search_by_meaning_and_names_no_secret_or_path(
        monkeypatch, tmp_path):
    """The real readers inside the whole answer: the readiness of the row that cannot run, and the
    record of a product whose searches ran by words — `fail` at both levels, and nothing in the
    answer of the folder, the library's words or a credential planted in the environment."""
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.product.index import meaning_record
    from beeverforge.product.index.store import Index

    for var in ("BEEVERFORGE_BOT_TOKEN", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_GH_TOKEN"):
        monkeypatch.setenv(var, PLANTED)
    folder = _cannot_run(monkeypatch, tmp_path, words=PLANTED)
    shop = _project(name="shop", product=ProductConfig(docs_repo="acme/shop-context"))
    index = Index("repo:acme/shop-context")
    for minutes in (30, 20, 10):
        meaning_record.note_search(index, embedder=None, ran=False,
                                   now=datetime.now(UTC) - timedelta(minutes=minutes))
    _stub_sources(monkeypatch, projects=[shop], _read_search_by_meaning=fh._read_search_by_meaning,
                  _read_product_search=fh._read_product_search)
    answer = asyncio.run(fh.report())
    assert _statuses(answer)["factory.search_by_meaning"] == fh.FAIL
    assert _statuses(answer, "shop")["project.product_search"] == fh.FAIL
    assert answer["status"] == fh.FAIL
    shown = json.dumps(answer)
    assert PLANTED not in shown and str(folder) not in shown and str(tmp_path) not in shown


# ── the route ───────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def gated(monkeypatch):
    from fastapi.testclient import TestClient

    for var in ("BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_IDENTITY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "the-operator")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "the-analyst:bia")
    from beeverforge.api.app import app

    return TestClient(app)


def test_the_route_is_a_floor_read_and_answers_its_declared_model(gated, monkeypatch):
    from beeverforge.api import read_models

    _stub_sources(monkeypatch, projects=[_project(name="shop")])
    assert gated.get(fh.PATH).status_code == 401
    refused = gated.get(fh.PATH, headers={"Authorization": "Bearer the-analyst"})
    assert refused.status_code == 403
    got = gated.get(fh.PATH, headers={"Authorization": "Bearer the-operator"})
    assert got.status_code == 200, got.text
    assert got.headers.get("cache-control") == "no-store"
    body = got.json()
    assert read_models.HealthRead.model_validate(body).model_dump(
        mode="json", exclude_unset=True) == body
    assert body["status"] == fh.OK and body["projects"][0]["name"] == "shop"
    assert "the-operator" not in got.text


def test_the_box_is_read_from_the_proof_and_the_hold_the_poller_announced(tmp_path, monkeypatch):
    """The proof directory and the poller's own hold marker — never a checkout (`_box_of`)."""
    from beeverforge import box_prove

    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setattr(box_prove, "_proof_dir", lambda: tmp_path)
    project = _project(name="shop")
    assert fh._box_of(project)["state"] == "unproven"
    (tmp_path / "shop.json").write_text(json.dumps({"image": "img", "ok": True,
                                                    "at": "2026-12-16T10:00:00+00:00"}))
    assert fh._box_of(project)["state"] == "proven"
    # the marker the poller writes when it announces a hold (`announce_gate`), here by hand: the
    # announcement itself also speaks on the project's channel, which is not this test's business
    box_prove._announced_file("shop", tmp_path).write_text("image")
    assert fh._box_of(project)["state"] == "expired"
    box_prove.clear_gate_announcement("shop", root=tmp_path)
    assert fh._box_of(project)["state"] == "proven"
