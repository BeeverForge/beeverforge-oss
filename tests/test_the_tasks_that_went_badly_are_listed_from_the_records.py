"""The tasks that went badly are listed from the records that exist, each with why (#19).

`/api/v1/tasks/{project}` and `/api/v1/tasks/{project}/{ref}`, over the real HTTP app, against a
real SQLite store and real journal files written by the writers the factory uses:

  · a task is on the list for a repair pass, a park, resumption or adjustment, a review that judged
    nothing, or a cost the caller asked about — and says which;
  · the list is one project's, inside a window, one bounded page at a time;
  · what nothing recorded is `null`, never zero, and the tasks it is so for are counted;
  · a review's criteria are what that attempt recorded, or that it recorded none, never today's configuration;
  · the read is a floor read, confined like every other, and an unread store is a 503.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from beeverforge.contracts.review import DimensionScore, ReviewResult, unread_words
from beeverforge.contracts.rubric import record
from beeverforge.observability import task_problems
from beeverforge.observability.events import FileEventSink, JobEvent
from beeverforge.observability.job_record import record_job
from beeverforge.paths import events_file
from tests.test_autonomy_is_read_from_the_record import DAY, life

WINDOW = {"since": f"{DAY}T00:00:00+00:00", "until": f"{DAY}T23:59:59+00:00"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    from beeverforge.contracts.project import Project
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    for env in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_METRICS_TABLE"):
        monkeypatch.delenv(env, raising=False)
    reg = ProjectRegistry()
    reg.add(Project(name="acme", repo_path=str(tmp_path / "acme")))
    reg.add(Project(name="loja", repo_path=str(tmp_path / "loja"), language="pt-BR"))
    return SqliteMetricsSink(tmp_path / "metrics.db")


def journal(card: str, *lines, project: str = "acme", day: str = DAY) -> None:
    """`(kind, message, data)` lines in `card`'s journal."""
    from beeverforge.registry import ProjectRegistry

    sink = FileEventSink(events_file(ProjectRegistry().get(project), card))
    for n, (kind, message, data) in enumerate(lines):
        sink.emit(JobEvent(ts=f"{day}T12:{n:02d}:00+00:00", job_id=f"#{card}",
                           ticket_id=f"#{card}", kind=kind, message=message, data=data))


def job(card: str, *roles: str, project: str = "acme", cost: float | None = None,
        day: str = DAY) -> None:
    record_job(project=project, issue=card, ts=f"{day}T11:00:00+00:00", state="on_hold",
               title=f"card {card}", pr_url=f"https://forge.example/pr/{card}",
               agent_runs=[{"role": r, "cost_usd": cost} for r in roles])


class _Unread:
    summary = "the review did not complete: the reviewer's run ended in error"
    pause_reason = None


@pytest.fixture
def four(store):
    """1 clean, 2 repaired twice, 3 parked, 4 a review that judged nothing."""
    life(store, "1", "promoted", "pr_opened", "merged")
    job("1", "executor", "review", cost=0.5)
    journal("1", ("review", "approved (score 90)", {"findings": 0, "detail": []}))
    life(store, "2", "promoted", "pr_opened", "merged")
    job("2", "executor", "repair", "ci_repair", cost=2.0)
    life(store, "3", "promoted", ("parked", {"note": "the gate failed", "job_state": "on_hold"}))
    job("3", "executor")
    life(store, "4", "promoted", "pr_opened")
    job("4", "executor", "review")
    journal("4",
            ("validation", "tests: PASS", {"command": "pytest", "exit_code": 0}),
            ("review", unread_words(_Unread()), {"findings": 0, "detail": [], "cost_usd": 0.1}))
    return store


def get(path: str, status: int = 200, **params) -> dict:
    from beeverforge.api import app as api

    got = TestClient(api.app).get(path, params=params)
    assert got.status_code == status, got.text
    return got.json()


def listed(project: str = "acme", **params) -> dict:
    return get(f"/api/v1/tasks/{project}", **{**WINDOW, **params})


def test_each_task_on_the_list_says_why_and_a_clean_one_is_not_on_it(four):
    got = listed()
    why = {t["ref"]: [w["reason"] for w in t["why"]] for t in got["tasks"]}
    assert why == {"2": ["repair"], "3": ["intervention"], "4": ["inconclusive_review"]}
    assert got["total"] == 3 and got["in_window"] == 4
    two = next(t for t in got["tasks"] if t["ref"] == "2")
    assert (two["repairs"], two["cost_usd"], two["pr_url"], two["title"]) == (
        2, 6.0, "https://forge.example/pr/2", "card 2")
    assert two["why"][0]["said"] == "2 repair pass(es)"
    assert "disagree" not in json.dumps(got) and "consensus" not in json.dumps(got)


def test_repeated_repair_inconclusive_review_and_cost_can_each_be_asked_for(four):
    assert [t["ref"] for t in listed(min_repairs=2, reason="repair")["tasks"]] == ["2"]
    assert listed(min_repairs=3, reason="repair")["tasks"] == []
    assert [t["ref"] for t in listed(reason="inconclusive_review")["tasks"]] == ["4"]
    # a cost is on the list only against a figure the caller names
    dear = listed(min_cost=5, reason="cost")["tasks"]
    assert [t["ref"] for t in dear] == ["2"]
    assert "cost" in [w["reason"] for w in dear[0]["why"]]


def test_what_nothing_recorded_is_null_and_counted_never_zero(four):
    got = listed()
    three = next(t for t in got["tasks"] if t["ref"] == "3")
    assert three["inconclusive_reviews"] is None and three["cost_usd"] is None
    assert three["unpriced_passes"] == 1
    # 2 and 3 have no journal; 3 and 4 no priced pass
    assert got["not_recorded"] == {"repairs": 0, "interventions": 0,
                                   "inconclusive_reviews": 2, "cost_usd": 2}
    # a card only a journal names: no pass, no record — nothing is claimed about either
    journal("9", ("review", "the review never ran", {}))
    nine = next(t for t in listed()["tasks"] if t["ref"] == "9")
    assert nine["repairs"] is None and nine["interventions"] is None
    detail = get("/api/v1/tasks/acme/9")
    assert (detail["attempts"], detail["attempts_total"], detail["parks_total"]) == ([], None, None)
    assert nine["unpriced_passes"] is None and detail["unpriced_passes"] is None


def test_a_record_that_missed_the_promotion_does_not_say_nobody_stepped_in(store):
    life(store, "7", "pr_opened", "merged")
    job("7", "executor", "repair")
    [seven] = listed()["tasks"]
    assert seven["interventions"] is None


def test_the_list_is_one_projects_inside_the_window_a_bounded_page_at_a_time(four):
    job("50", "repair", project="loja")
    job("60", "repair", day="2026-09-01")
    assert {t["ref"] for t in listed()["tasks"]} == {"2", "3", "4"}
    loja = listed("loja")
    assert [t["ref"] for t in loja["tasks"]] == ["50"]
    assert loja["tasks"][0]["why"][0]["said"] == "1 passada(s) de reparo"
    first = listed(limit=2)
    second = listed(limit=2, cursor=first["next_cursor"])
    assert [len(first["tasks"]), len(second["tasks"]), second["next_cursor"]] == [2, 1, ""]
    assert not {t["ref"] for t in first["tasks"]} & {t["ref"] for t in second["tasks"]}
    # the list may have shrunk since the page before: past its end is an empty page
    past = listed(cursor="999")
    assert (past["tasks"], past["total"], past["next_cursor"]) == ([], 3, "")
    for bad in ({"limit": 0}, {"limit": 201}, {"cursor": "x"}, {"cursor": "²"}, {"since": "yesterday"},
                {"since": f"{DAY}T00:00:00", "until": "2026-01-01"}, {"reason": "disagreement"},
                {"min_repairs": 0}, {"min_cost": 0}, {"reason": "cost"}):
        get("/api/v1/tasks/acme", 400, **{**WINDOW, **bad})
    get("/api/v1/tasks/nobody", 404)


def test_a_task_shows_its_park_review_gates_links_and_no_criteria_it_did_not_record(
        four, tmp_path):
    # the configuration in force now, which no earlier attempt may be said to have used
    (tmp_path / "acme" / ".beeverforge").mkdir(parents=True)
    (tmp_path / "acme" / ".beeverforge" / "rubric.yaml").write_text("id: todays-rubric\n")
    detail = get("/api/v1/tasks/acme/4")
    [review] = detail["reviews"]
    assert review["inconclusive"] is True
    assert review["verdict"] == "the review did not complete"
    assert review["criteria"] == {
        "recorded": False, "id": None, "version": None, "hash": None, "source": None,
        "levels": None, "said": review["criteria"]["said"]}
    assert "recorded no review criteria" in review["criteria"]["said"]
    assert "todays-rubric" not in json.dumps(detail)
    assert detail["gates"] == [{"ts": f"{DAY}T12:00:00+00:00", "result": "tests: PASS",
                                "command": "pytest", "exit_code": 0}]
    assert detail["acceptance"] is None and detail["said"]["acceptance"]
    assert detail["pr_url"] == "https://forge.example/pr/4"
    assert (detail["journal"], detail["project"], detail["ref"]) == ("read", "acme", "4")
    assert [a["repair_passes"] for a in detail["attempts"]] == [0]
    parked = get("/api/v1/tasks/acme/3")
    assert [p["note"] for p in parked["parks"]] == ["the gate failed"]
    assert parked["parks"][0]["cause"]
    assert [w["reason"] for w in parked["why"]] == ["intervention"]


def test_the_findings_are_the_ones_the_review_wrote_in_the_journal(store):
    from beeverforge.contracts.review import Finding, ReviewResult
    from beeverforge.orchestrator.machine import _review_event_detail, _review_said

    review = ReviewResult(decision="rejected", score=40, findings=[
        Finding(severity="high", description="the last page is dropped", file="export.py", line=7),
        Finding(severity="low", description="a name")])
    job("8", "executor", "review")
    journal("8", ("review", _review_said(review), {
        "findings": len(review.findings), "detail": _review_event_detail(review),
        "cost_usd": 0.3}))

    [read] = get("/api/v1/tasks/acme/8")["reviews"]

    assert (read["verdict"], read["findings_count"], read["cost_usd"], read["inconclusive"]) == (
        "rejected (score 40)", 2, 0.3, False)
    assert [(f["severity"], f["description"], f["file"], f["line"]) for f in read["findings"]] == [
        ("high", "the last page is dropped", "export.py", 7), ("low", "a name", "", 0)]


def test_a_read_that_names_no_window_is_of_the_last_thirty_days_fifty_at_a_time(store):
    from datetime import UTC, datetime, timedelta

    today = datetime.now(UTC).date()
    job("1", "repair", day=str(today - timedelta(days=31)))
    for n in range(100, 151):
        job(str(n), "repair", day=str(today - timedelta(days=29)))

    got = get("/api/v1/tasks/acme")

    assert (len(got["tasks"]), got["total"], got["next_cursor"]) == (50, 51, "50")
    asked = datetime.fromisoformat(got["until"]) - datetime.fromisoformat(got["since"])
    assert asked == timedelta(days=30)


def test_a_task_with_no_journal_says_so_and_an_unknown_card_is_a_404(four):
    detail = get("/api/v1/tasks/acme/2")
    assert detail["journal"] == "absent" and detail["said"]["journal"]
    assert detail["reviews_total"] is None and detail["gates_total"] is None
    assert detail["inconclusive_reviews"] is None
    assert "recorded no review criteria" in detail["said"]["criteria"]
    get("/api/v1/tasks/acme/999", 404)


def test_a_journal_that_cannot_be_read_is_said_unreadable(four, monkeypatch):
    from beeverforge.api import app as api

    def broken(project, issue):
        raise api.JournalUnreadable("no")

    monkeypatch.setattr(api, "_events", broken)
    detail = get("/api/v1/tasks/acme/4")
    assert detail["journal"] == "unreadable" and detail["reviews_total"] is None


def test_an_unread_store_is_a_503_and_no_store_is_said(four, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "no-such-sink")
    get("/api/v1/tasks/acme", 503)
    get("/api/v1/tasks/acme/4", 503)
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")
    got = listed()
    assert got["store"] == "none" and got["said"]["store"]
    assert [t["ref"] for t in got["tasks"]] == ["4"]
    assert got["tasks"][0]["repairs"] is None


def test_it_is_a_floor_read_behind_the_panels_gate(four, monkeypatch):
    from beeverforge.api import app as api

    for path in ("/api/v1/tasks/acme", "/api/v1/tasks/acme/4"):
        assert api._scope_of_path(path) == api.actions.FLOOR
        assert api._ROUTE_CLASSES[("GET", path.replace("acme", "{project}").replace(
            "/4", "/{ref}"))] == api.ROUTE_NAMES_PROJECT
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "s3cret")
    get("/api/v1/tasks/acme", 401)
    get("/api/v1/tasks/acme/4", 401)


def test_a_review_shows_the_rubric_its_own_attempt_recorded():
    """Through the record a review writes (`contracts.rubric.record`), not a shape made up here."""
    source = "acme/shop-context:review/rubric.yaml"
    review = ReviewResult(decision="approved", score=80, rubric_id="payments",
                          rubric_version="1.2.0", rubric_hash="ab" * 32,
                          rubric_source=source, rubric_revision="c" * 40)
    used = task_problems.review_criteria({"rubric": record(review)})
    assert used == {"recorded": True, "id": "payments", "version": "1.2.0", "hash": "ab" * 32,
                    "source": source, "levels": None, "said": used["said"]}
    assert "payments 1.2.0" in used["said"] and source in used["said"]
    assert "Not every criterion was scored" in used["said"]

    scored = review.model_copy(update={"dimensions": [
        DimensionScore(id="correctness", level=3),
        DimensionScore(id="tests", level=0)]})
    used = task_problems.review_criteria({"rubric": record(scored)})
    assert used["levels"] == {"correctness": 3, "tests": 0}
    assert "from 0 to 4: correctness 3, tests 0." in used["said"]

    refused = task_problems.review_criteria(
        {"rubric": record(ReviewResult(decision="rejected", score=0, rubric_source=source))})
    assert refused["recorded"] is False and "was refused" in refused["said"]
    assert "recorded no review criteria" in task_problems.review_criteria({"rubric": None})["said"]
