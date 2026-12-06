"""A deployment publishes each project's merged change requests and releases through its
metrics/event sink (#935).

WHAT WAS MISSING: a consumer that relates a project's delivery to its work (which change requests
merged and when, which work item each closed, which releases were cut with which version) could
only page through the forge itself, on the rate budget the running jobs share, and could not tell
a quiet project from one it could not read. The deployment already reads its forge and already has
a sink; the delivery now goes through it, by the rules the work-item history follows (#934).

WHAT IS HELD HERE, with a fake clock, a fake sink and a fake forge that has a rate budget (no test
waits on real time):
  · nothing unchanged publishes; one new merge publishes one change request;
  · a backfill larger than the budget spans rounds, never reads more pages than the budget
    allows, and says from which moment its history is complete until it is;
  · a project whose change requests could not be read publishes the marker, never an empty list;
  · a forge that keeps no change requests or no releases (a file board's) publishes that the
    part is NOT AVAILABLE, never zero — and an available, empty part says it is available;
  · a sink without the capability is given nothing and the forge is not read;
  · GitHub, Jira, Azure Boards and a file board each publish what their forge keeps;
  · the shipped SQLite store takes it, and the scheduled activity publishes it beside the history.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beeverforge.adapters.forge.base import (
    ChangeRequest,
    ChangeRequestPage,
    Release,
    ReleasePage,
)
from beeverforge.adapters.tracker.base import NOT_REPORTED, Budget
from beeverforge.observability import delivery, publication
from beeverforge.observability.publication import Publication

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


class Clock:
    """Time that moves only when the test says so."""

    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def tick(self, minutes: int = 60) -> None:
        self.now += timedelta(minutes=minutes)


class Sink:
    """A sink that takes both delivery models and remembers every publication it was given."""

    def __init__(self, models=(delivery.CHANGE_REQUESTS, delivery.RELEASES)) -> None:
        self.given: list[Publication] = []
        self.models = set(models)

    def takes(self, model: str) -> bool:
        return model in self.models

    def publish(self, pub: Publication) -> bool:
        self.given.append(pub)
        return True

    def of(self, model: str) -> list[Publication]:
        return [p for p in self.given if p.model == model]

    def rows(self, model: str) -> list:
        return [row for pub in self.of(model) for row in pub.rows]


class PlainSink:
    """A sink from before this capability existed: it records metrics, nothing else."""

    def __init__(self) -> None:
        self.records: list = []

    def record(self, rec) -> bool:
        self.records.append(rec)
        return True


def _paged(items, since, cursor, size, page_type):
    ordered = sorted((i for i in items if not since or i.updated_at >= since),
                     key=lambda i: (i.updated_at, i.ref), reverse=True)
    start = int(cursor or 0)
    more = start + size < len(ordered)
    return page_type(items=ordered[start:start + size], cursor=str(start + size) if more else "")


class Forge:
    """A forge whose change requests and releases are read newest first, a page at a time,
    against a budget of requests that refills when the test says so."""

    def __init__(self, crs=(), releases=(), *, budget: int | None = None) -> None:
        self.crs = {c.ref: c for c in crs}
        self.rels = {r.ref: r for r in releases}
        self.budget_left = budget
        self.pages_read = 0
        self.unreadable = False

    def budget(self):
        if self.budget_left is None:
            return NOT_REPORTED
        return Budget(remaining=self.budget_left, limit=100, floor=0, vendor="fake")

    def _spend(self) -> None:
        if self.budget_left is not None:
            assert self.budget_left > 0, "a page was read with no budget left for it"
            self.budget_left -= 1
        self.pages_read += 1

    def merged_change_requests(self, *, updated_since="", cursor="", page_size=50):
        self._spend()
        if self.unreadable:
            return None
        return _paged(self.crs.values(), updated_since, cursor, page_size, ChangeRequestPage)

    def cut_releases(self, *, updated_since="", cursor="", page_size=50):
        self._spend()
        if self.unreadable:
            return None
        page = _paged(self.rels.values(), updated_since, cursor, page_size, ReleasePage)
        # a draft is not a release yet; the page says how far back the pass must read again
        drafts = [d for d in getattr(self, "drafts", {}).values()
                  if not updated_since or d >= updated_since]
        return page.model_copy(update={"hold": min(drafts)}) if drafts else page


class ChangeRequestsOnly(Forge):
    """A forge that keeps change requests and no release (Azure Repos)."""

    cut_releases = None  # type: ignore[assignment]


class NoDelivery:
    """A forge that keeps neither (the local forge behind a file board)."""

    def __init__(self) -> None:
        self.asked = 0

    def budget(self):
        self.asked += 1
        return NOT_REPORTED


def _stamp(hours: int) -> str:
    return (T0 - timedelta(days=100) + timedelta(hours=hours)).isoformat()


def _cr(n: int, *, work_item: str | None = None) -> ChangeRequest:
    return ChangeRequest(ref=str(n), merged_at=_stamp(n), work_item=work_item,
                         updated_at=_stamp(n))


def _rel(n: int) -> Release:
    return Release(ref=f"v1.{n}.0", cut_at=_stamp(n), version=f"1.{n}.0", updated_at=_stamp(n))


def _round(forge, sink, clock, state: Path, **kw):
    kw.setdefault("page_size", 5)
    kw.setdefault("max_pages", 10)
    return delivery.publish_round("acme", forge=forge, sink=sink, clock=clock, state_dir=state,
                                  **kw)


@pytest.fixture
def state(tmp_path) -> Path:
    return tmp_path / "delivery"


# ── the hash guard ───────────────────────────────────────────────────────────────────────────────


def test_nothing_unchanged_publishes(state):
    forge, sink, clock = Forge([_cr(n) for n in range(1, 4)], [_rel(1)]), Sink(), Clock()
    _round(forge, sink, clock, state)
    assert len(sink.rows(delivery.CHANGE_REQUESTS)) == 3
    assert len(sink.rows(delivery.RELEASES)) == 1
    published = len(sink.given)

    clock.tick()
    _round(forge, sink, clock, state)

    assert len(sink.given) == published, [p.model_dump() for p in sink.given[published:]]


def test_one_new_merge_publishes_one_change_request(state):
    forge, sink, clock = Forge([_cr(n) for n in range(1, 6)]), Sink(), Clock()
    _round(forge, sink, clock, state)
    sink.given.clear()

    clock.tick()
    forge.crs["6"] = ChangeRequest(ref="6", merged_at=clock().isoformat(), work_item="12",
                                   updated_at=clock().isoformat())
    _round(forge, sink, clock, state)

    rows = sink.rows(delivery.CHANGE_REQUESTS)
    assert [r.key for r in rows] == ["6"]
    assert rows[0].body == {"ref": "6", "merged_at": clock().isoformat(), "work_item": "12"}
    assert rows[0].hash == publication.content_hash(rows[0].body)
    assert sink.rows(delivery.RELEASES) == []


def test_one_new_release_publishes_one_release(state):
    forge, sink, clock = Forge([_cr(1)], [_rel(1), _rel(2)]), Sink(), Clock()
    _round(forge, sink, clock, state)
    sink.given.clear()

    clock.tick()
    forge.rels["v1.3.0"] = _rel(3).model_copy(update={"updated_at": clock().isoformat()})
    _round(forge, sink, clock, state)

    assert [r.key for r in sink.rows(delivery.RELEASES)] == ["v1.3.0"]
    assert sink.rows(delivery.RELEASES)[0].body["version"] == "1.3.0"
    assert sink.rows(delivery.CHANGE_REQUESTS) == []


def test_a_change_request_whose_work_item_changed_publishes_again(state):
    forge, sink, clock = Forge([_cr(1)]), Sink(), Clock()
    _round(forge, sink, clock, state)
    sink.given.clear()

    clock.tick()
    forge.crs["1"] = _cr(1, work_item="PROJ-4").model_copy(
        update={"updated_at": clock().isoformat()})
    _round(forge, sink, clock, state)

    assert [r.body.get("work_item") for r in sink.rows(delivery.CHANGE_REQUESTS)] == ["PROJ-4"]


def test_an_update_that_changes_nothing_published_publishes_nothing(state):
    forge, sink, clock = Forge([_cr(1)]), Sink(), Clock()
    _round(forge, sink, clock, state)
    published = len(sink.given)

    clock.tick()
    forge.crs["1"] = _cr(1).model_copy(update={"updated_at": clock().isoformat()})
    _round(forge, sink, clock, state)

    assert len(sink.given) == published


def test_a_draft_published_after_the_watermark_moved_past_it_is_published(state):
    """A draft created at T1 is skipped; a release created at T2 moves the pass on; the draft is
    published at T3 and keeps its creation moment T1. It must still be read and published."""
    forge, sink, clock = Forge([], [_rel(2)]), Sink(models={delivery.RELEASES}), Clock()
    forge.drafts = {"v1.1.0": _stamp(1)}
    _round(forge, sink, clock, state)
    assert [r.key for r in sink.rows(delivery.RELEASES)] == ["v1.2.0"]

    clock.tick()
    del forge.drafts["v1.1.0"]
    forge.rels["v1.1.0"] = Release(ref="v1.1.0", cut_at=clock().isoformat(), version="1.1.0",
                                   updated_at=_stamp(1))
    _round(forge, sink, clock, state)

    assert [r.key for r in sink.rows(delivery.RELEASES)] == ["v1.2.0", "v1.1.0"]
    assert sink.rows(delivery.RELEASES)[-1].body["cut_at"] == clock().isoformat()


# ── paging within the forge's budget, and the backfill across rounds ─────────────────────────────


def test_a_backfill_larger_than_the_budget_spans_rounds_and_never_exceeds_it(state):
    forge = Forge([_cr(n) for n in range(1, 48)], budget=3)    # 10 pages of 5, no releases
    sink, clock = Sink(models={delivery.CHANGE_REQUESTS}), Clock()
    per_round, headers = [], []
    for _ in range(5):
        before = forge.pages_read
        _round(forge, sink, clock, state)
        per_round.append(forge.pages_read - before)
        headers.append(sink.given[-1].meta)
        forge.budget_left = 3          # the vendor's window refills
        clock.tick()

    assert per_round[:4] == [3, 3, 3, 1], per_round
    assert sorted({r.key for r in sink.rows(delivery.CHANGE_REQUESTS)}, key=int) == [
        str(n) for n in range(1, 48)]
    froms = [h.get("complete_from") for h in headers[:3]]
    assert froms == [forge.crs[r].updated_at for r in ("33", "18", "3")], headers
    assert all(h.get("complete") is False for h in headers[:3])
    assert headers[3]["complete"] is True and "complete_from" not in headers[3]


def test_the_two_parts_share_one_budget_and_never_exceed_it(state):
    forge = Forge([_cr(n) for n in range(1, 30)], [_rel(n) for n in range(1, 30)], budget=4)
    sink, clock = Sink(), Clock()

    _round(forge, sink, clock, state)

    assert forge.pages_read == 4 and forge.budget_left == 0


def test_a_round_reads_no_page_when_the_budget_has_nothing_to_spare(state):
    forge, sink = Forge([_cr(1)], [_rel(1)], budget=0), Sink()

    _round(forge, sink, Clock(), state)

    assert forge.pages_read == 0 and sink.given == []


def test_the_floor_the_vendor_keeps_for_the_jobs_is_never_spent(state):
    class Floored(Forge):
        def budget(self):
            return Budget(remaining=self.budget_left, limit=100, floor=2, vendor="fake")

    forge = Floored([_cr(n) for n in range(1, 30)], budget=6)

    _round(forge, Sink(models={delivery.CHANGE_REQUESTS}), Clock(), state)

    assert forge.pages_read == 2, "only what is above twice the floor is spent"


def test_a_page_is_spent_at_what_the_forge_declares_it_costs(state):
    class Dear(Forge):
        delivery_page_cost = 2

    forge = Dear([_cr(n) for n in range(1, 30)], budget=5)
    forge.budget = lambda: Budget(remaining=5, limit=100, floor=0, vendor="fake")

    _round(forge, Sink(models={delivery.CHANGE_REQUESTS}), Clock(), state)

    assert forge.pages_read == 2, "five requests buy two pages at two requests a page"


def test_a_round_stops_reading_when_its_time_is_up_and_resumes_next_round(state):
    """One slow forge must not hold the scheduled pass past its timeout: a round is given a moment
    to stop by, checks it before every page, and leaves the rest of the pass for the next round."""
    clock = Clock()

    class Slow(Forge):
        def merged_change_requests(self, **kw):
            clock.tick(minutes=2)                      # every page takes two minutes
            return super().merged_change_requests(**kw)

    forge, sink = Slow([_cr(n) for n in range(1, 30)]), Sink(models={delivery.CHANGE_REQUESTS})

    _round(forge, sink, clock, state, until=T0 + timedelta(minutes=3))

    assert forge.pages_read == 2, "a page is not started once the round's time is up"
    assert [p.meta.get("complete") for p in sink.given] == [False]

    _round(forge, sink, clock, state, until=clock() + timedelta(hours=1))

    assert sorted({r.key for r in sink.rows(delivery.CHANGE_REQUESTS)}, key=int) == [
        str(n) for n in range(1, 30)], "the next round picks the pass up where it stopped"


def test_a_round_with_no_time_left_reads_nothing(state):
    forge, sink = Forge([_cr(1)], [_rel(1)]), Sink()

    said = _round(forge, sink, Clock(), state, until=T0)

    assert forge.pages_read == 0 and sink.given == []
    assert all("time" in r.said for r in said), said


# ── could not be read, not available, none ───────────────────────────────────────────────────────


def test_a_page_failing_mid_round_publishes_nothing_that_round_read(state):
    """Rows beside `readable: false` would be a partial list a consumer cannot tell from the whole:
    a round whose later page fails publishes the marker alone, keeps the pass where the last
    landed round left it, and the header still says from which moment the history is complete."""
    forge = Forge([_cr(n) for n in range(1, 30)], budget=2)   # six pages of 5
    sink, clock = Sink(models={delivery.CHANGE_REQUESTS}), Clock()
    _round(forge, sink, clock, state)                          # pages 1-2 land
    landed = sink.given[-1].meta["complete_from"]

    class FailsOnSecondPage(Forge):
        def merged_change_requests(self, **kw):
            self.calls = getattr(self, "calls", 0) + 1
            self.unreadable = self.calls == 2
            return super().merged_change_requests(**kw)

    failing = FailsOnSecondPage(list(forge.crs.values()), budget=2)
    clock.tick()
    _round(failing, sink, clock, state)

    marker = sink.given[-1]
    assert marker.unreadable is True and marker.rows == []
    assert marker.header() == {"readable": False, "available": True, "complete": False,
                               "complete_from": landed}

    clock.tick()
    forge.budget_left = 10
    _round(forge, sink, clock, state)
    assert sorted({r.key for r in sink.rows(delivery.CHANGE_REQUESTS)}, key=int) == [
        str(n) for n in range(1, 30)], "the next round reads again what the failed one had read"


def test_an_unreadable_project_publishes_the_marker_never_an_empty_list(state):
    forge, sink, clock = Forge([_cr(1)]), Sink(), Clock()
    _round(forge, sink, clock, state)
    sink.given.clear()

    clock.tick()
    forge.unreadable = True
    _round(forge, sink, clock, state)

    pub = sink.of(delivery.CHANGE_REQUESTS)[-1]
    assert pub.unreadable is True and pub.rows == []
    assert pub.header()["readable"] is False

    # and when it reads again, the marker clears without republishing what had not changed
    clock.tick()
    forge.unreadable = False
    sink.given.clear()
    _round(forge, sink, clock, state)
    again = sink.of(delivery.CHANGE_REQUESTS)[-1]
    assert again.unreadable is False and again.rows == []


def test_a_file_boards_forge_is_marked_not_available_never_zero(state):
    forge, sink, clock = NoDelivery(), Sink(), Clock()

    _round(forge, sink, clock, state)

    for model in (delivery.CHANGE_REQUESTS, delivery.RELEASES):
        (pub,) = sink.of(model)
        assert pub.rows == [] and pub.unreadable is False
        assert pub.header() == {"readable": True, "available": False}
    assert forge.asked == 0, "nothing is spent for a read the forge does not offer"

    clock.tick()
    _round(forge, sink, clock, state)
    assert len(sink.given) == 2, "the mark is published once, not every round"


def test_a_forge_with_change_requests_and_no_releases_marks_only_the_releases(state):
    forge, sink = ChangeRequestsOnly([_cr(1)]), Sink()

    _round(forge, sink, Clock(), state)

    (crs,) = sink.of(delivery.CHANGE_REQUESTS)
    (rels,) = sink.of(delivery.RELEASES)
    assert crs.header()["available"] is True and [r.key for r in crs.rows] == ["1"]
    assert rels.header()["available"] is False and rels.rows == []


def test_an_available_part_with_none_says_it_is_available_and_complete(state):
    forge, sink = Forge([], []), Sink()

    _round(forge, sink, Clock(), state)

    for model in (delivery.CHANGE_REQUESTS, delivery.RELEASES):
        (pub,) = sink.of(model)
        assert pub.rows == []
        assert pub.header() == {"readable": True, "available": True, "complete": True}


# ── the capability ───────────────────────────────────────────────────────────────────────────────


def test_a_sink_without_the_capability_gets_nothing_and_the_forge_is_not_read(state):
    forge, sink = Forge([_cr(1)], [_rel(1)]), PlainSink()

    said = _round(forge, sink, Clock(), state)

    assert forge.pages_read == 0 and sink.records == []
    assert not state.exists()
    assert all("does not take" in r.said for r in said), said


def test_a_sink_that_takes_one_part_is_given_only_that_part(state):
    forge, sink = Forge([_cr(1)], [_rel(1)]), Sink(models={delivery.RELEASES})

    _round(forge, sink, Clock(), state)

    assert {p.model for p in sink.given} == {delivery.RELEASES}
    assert forge.pages_read == 1


def test_the_in_memory_and_null_sinks_do_not_take_it():
    from beeverforge.observability.metrics import InMemoryMetricsSink, NullMetricsSink

    for model in delivery.MODELS:
        assert not publication.takes(NullMetricsSink(), model)
        assert not publication.takes(InMemoryMetricsSink(), model)


# ── every tracker, through its forge ─────────────────────────────────────────────────────────────


class _GhFake:
    """`gh` answering the two GraphQL reads a GitHub forge makes."""

    def __init__(self, prs: list[dict], releases: list[dict]) -> None:
        self.prs, self.releases = prs, releases

    def __call__(self, args, timeout=60, *, stdin=None):
        import json
        import subprocess

        query = next(a for a in args if a.startswith("query="))
        if "pullRequests" in query:
            data = {"pullRequests": {"pageInfo": {"hasNextPage": False}, "nodes": self.prs}}
        else:
            data = {"releases": {"pageInfo": {"hasNextPage": False}, "nodes": self.releases}}
        return subprocess.CompletedProcess(args, 0, json.dumps({"data": {"repository": data}}),
                                           "")


def _github_forge(monkeypatch, prs, releases=()):
    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge("acme/web", token="t")
    monkeypatch.setattr(forge, "_gh", _GhFake(list(prs), list(releases)))
    monkeypatch.setattr(forge, "budget", lambda: NOT_REPORTED)
    return forge


def _gh_pr(number: int, body: str) -> dict:
    return {"number": number, "mergedAt": _stamp(number), "updatedAt": _stamp(number),
            "body": body}


def test_github_publishes_its_change_requests_with_the_issue_each_closed(state, monkeypatch):
    forge = _github_forge(monkeypatch, [_gh_pr(4, "Automated by BeeverForge for #12.\n\nCloses #12")],
                          [{"tagName": "v2.0.0", "isDraft": False, "publishedAt": _stamp(5),
                            "createdAt": _stamp(5)}])
    sink = Sink()

    _round(forge, sink, Clock(), state)

    assert [r.body for r in sink.rows(delivery.CHANGE_REQUESTS)] == [
        {"ref": "4", "merged_at": _stamp(4), "work_item": "12"}]
    assert [r.body for r in sink.rows(delivery.RELEASES)] == [
        {"ref": "v2.0.0", "cut_at": _stamp(5), "version": "2.0.0"}]


def test_jira_publishes_the_key_its_change_requests_name(state, monkeypatch):
    """A Jira board over a GitHub forge: the forge's change requests name the Jira key."""
    forge = _github_forge(monkeypatch, [
        _gh_pr(4, "Automated by BeeverForge for card PROJ-12 on the acme board — "
                  "https://acme.atlassian.net/browse/PROJ-12"),
        _gh_pr(3, "Hand-made, names no card.")])
    sink = Sink()

    _round(forge, sink, Clock(), state)

    assert [r.body.get("work_item") for r in sink.rows(delivery.CHANGE_REQUESTS)] == [
        "PROJ-12", None]


def test_azure_boards_publishes_its_change_requests_and_marks_releases_not_available(state):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    class Ado:
        def call(self, method, path, *, params=None, **_kw):
            rows = [{"pullRequestId": 30, "status": "completed", "closedDate": _stamp(30),
                     "description": "Automated by BeeverForge for #1234."}]
            return {"value": rows[int(params.get("$skip") or 0):]}

    forge = AzureReposForge("web", organization="o", project="p", token="t")
    forge._client = lambda: Ado()
    sink = Sink()

    _round(forge, sink, Clock(), state)

    assert [r.body for r in sink.rows(delivery.CHANGE_REQUESTS)] == [
        {"ref": "30", "merged_at": _stamp(30), "work_item": "1234"}]
    (rels,) = sink.of(delivery.RELEASES)
    assert rels.header() == {"readable": True, "available": False}


def test_a_file_board_marks_both_parts_not_available(state, tmp_path):
    from beeverforge.adapters.forge.local import LocalForge

    sink = Sink()

    _round(LocalForge("acme", str(tmp_path), db_path=tmp_path / "board.db"), sink, Clock(), state)

    assert {p.model: p.header() for p in sink.given} == {
        delivery.CHANGE_REQUESTS: {"readable": True, "available": False},
        delivery.RELEASES: {"readable": True, "available": False}}


# ── the shipped store, and the scheduled activity ────────────────────────────────────────────────


def test_the_sqlite_store_takes_both_parts_and_gives_them_back(state, tmp_path):
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    _round(ChangeRequestsOnly([_cr(1, work_item="7"), _cr(2)]), store, Clock(), state)

    crs = {r["key"]: r for r in store.publications("acme", delivery.CHANGE_REQUESTS)}
    assert crs["1"]["body"] == {"ref": "1", "merged_at": _stamp(1), "work_item": "7"}
    assert crs[""]["body"] == {"readable": True, "available": True, "complete": True}
    rels = store.publications("acme", delivery.RELEASES)
    assert [r["body"] for r in rels] == [{"readable": True, "available": False}]
    assert store.scan() == [], "the metrics table every other reader scans holds no new row kind"


def _plain_deployment(tmp_path, monkeypatch, *names: str) -> None:
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    for name in names:
        ProjectRegistry().add(Project(name=name, repo_path=str(tmp_path / name), language="en",
                                      tracker=ProviderRef(kind="local", repo=name, options={})))


def test_the_scheduled_activity_publishes_every_enabled_projects_delivery(tmp_path, monkeypatch):
    """End to end on a plain deployment: the shipped SQLite store, a file board, the activities the
    history's schedule runs, one per project. Nothing in it depends on a particular consumer."""
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.runtime.temporal.activities import publish_work_history, work_history_projects

    _plain_deployment(tmp_path, monkeypatch, "acme")

    said = [asyncio.run(publish_work_history(n)) for n in asyncio.run(work_history_projects())]

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    for model in delivery.MODELS:
        rows = store.publications("acme", model)
        assert [r["body"] for r in rows] == [{"readable": True, "available": False}], (said, rows)
    assert any("acme" in line and "change requests" in line for line in said), said


def test_a_sink_that_takes_only_delivery_still_has_its_projects_read(tmp_path, monkeypatch):
    from beeverforge.observability import work_history
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.runtime.temporal.activities import work_history_projects

    _plain_deployment(tmp_path, monkeypatch, "acme")
    monkeypatch.setattr(SqliteMetricsSink, "takes",
                        lambda self, model: model != work_history.MODEL)

    assert asyncio.run(work_history_projects()) == ["acme"]


def test_a_projects_activity_starts_no_page_once_its_read_time_is_spent(tmp_path, monkeypatch):
    """One activity per project, each under its own limit: its rounds stop starting pages after
    `WORK_HISTORY_READ_SECONDS`, so a slow vendor leaves the rest of its pass for the next tick
    instead of running into the limit and losing the rounds the activity had finished."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.observability import work_history
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.runtime.temporal import activities

    _plain_deployment(tmp_path, monkeypatch, "acme")
    LocalTracker("acme", db_path=tmp_path / "board.db").create_ticket(title="one", body="b")
    monkeypatch.setattr(activities, "WORK_HISTORY_READ_SECONDS", 0)

    said = asyncio.run(activities.publish_work_history("acme"))

    assert "no time left" in said, said
    assert SqliteMetricsSink(tmp_path / "metrics.db").publications(
        "acme", work_history.MODEL) == []


def test_a_forge_that_cannot_be_built_publishes_that_its_delivery_could_not_be_read(
        tmp_path, monkeypatch):
    """A refused credential or a misconfigured forge is not a quiet project: each delivery model
    is published as `readable: false`, never left at the last header, which said readable."""
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.runtime.temporal import activities

    _plain_deployment(tmp_path, monkeypatch, "acme")

    def refused(project):
        raise RuntimeError("the credential store refused the forge's credential")

    monkeypatch.setattr(activities, "_forge_for", refused)

    said = asyncio.run(activities.publish_work_history("acme"))

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    for model in delivery.MODELS:
        header = {r["key"]: r for r in store.publications("acme", model)}[""]["body"]
        assert header["readable"] is False, (said, header)
    assert "could not be read" in said, said


def test_a_tracker_that_cannot_be_built_marks_its_history_and_still_publishes_delivery(
        tmp_path, monkeypatch):
    from beeverforge.adapters.tracker import registry
    from beeverforge.observability import work_history
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.runtime.temporal import activities

    _plain_deployment(tmp_path, monkeypatch, "acme")

    def refused(*_a, **_kw):
        raise RuntimeError("the tracker's credential was refused")

    monkeypatch.setattr(registry, "build_tracker", refused)

    said = asyncio.run(activities.publish_work_history("acme"))

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    history = {r["key"]: r for r in store.publications("acme", work_history.MODEL)}
    assert history[""]["body"]["readable"] is False, said
    for model in delivery.MODELS:
        assert [r["body"] for r in store.publications("acme", model)] == [
            {"readable": True, "available": False}], said
