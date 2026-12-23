"""The deploy of a merged change that is still running is said to be its own, since when, and not a
later run; and `read_log` says what a failed DEPLOY wrote.

WHAT WAS WRONG. A deploy of 45 minutes was read as hung four days later, because the tool called the
change's own running deploy "a later run" and the stop did not say since when it ran; and the log of a
failed deploy was answered as "no failed build was found".
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from tests.a_techlead_session import floor, git_bed  # noqa: F401
from tests.test_a_technical_notice_is_the_tech_leads_first import SHA, _again, _ran, merged  # noqa: F401


def test_the_change_s_own_running_deploy_is_not_a_later_run(merged):
    merged.runs = [_ran(77, "pending")]

    text, refused = _again(merged)

    assert refused and "itself is running now, since t77" in text
    assert "not a later run" in text and "finish" in text and merged.again == []


def test_a_run_of_a_later_commit_is_still_a_later_run(merged):
    merged.runs = [_ran(78, "pending", "n" * 40), _ran(77, "failure")]

    text, refused = _again(merged)

    assert refused and "A later run is under way" in text


def test_the_stop_of_a_deploy_that_runs_says_since_when_and_that_it_has_not_failed():
    from beeverforge.roles import what_stopped

    wake = what_stopped.deploy_wake("4", "The month", {"status": "pending", "at": "09:10",
                                                       "run_url": "https://ci/9"},
                                    at="10:00", told=False)

    assert "still running, since 09:10" in wake.text and "not a later one" in wake.text
    assert "has not failed" in wake.text and "https://ci/9" in wake.text


def test_a_still_running_deploy_is_keyed_by_its_run_not_by_when_it_was_seen():
    from beeverforge.roles import what_stopped

    deploy = {"status": "pending", "run": "9", "run_url": "https://ci/9"}
    first = what_stopped.deploy_wake("4", "x", deploy, at="10:00", told=False)
    seen_later = what_stopped.deploy_wake("4", "x", deploy, at="10:05", told=False)

    assert first.key == seen_later.key == "deploy:4:9"


def test_the_log_of_a_failed_deploy_is_what_it_wrote_and_not_no_failed_build(merged, monkeypatch):
    monkeypatch.setattr(type(merged.forge), "failed_ci_logs", lambda self, *, pr: "")
    merged.forge.deploy_failure = lambda *, run: {
        "stage": "Deploy/Backend", "url": "https://ci/77",
        "excerpt": "ERROR: the image could not be pulled"}

    text, refused = merged.call("read_log", number=merged.card)

    assert not refused, text
    assert "DEPLOY failed" in text and "Deploy/Backend" in text and "could not be pulled" in text
    assert "no failed build" not in text


def test_a_deploy_that_did_not_fail_leaves_the_old_answer(merged, monkeypatch):
    monkeypatch.setattr(type(merged.forge), "failed_ci_logs", lambda self, *, pr: "")
    merged.runs = [_ran(77, "success")]

    text, refused = merged.call("read_log", number=merged.card)

    assert not refused and "no failed build was found" in text


def test_nothing_waits_for_the_checks_of_a_change_that_is_merged(merged):
    merged.forge.status = "merged"
    merged.forge.ci = "pending"

    text, refused = merged.call("wait_for_checks", number=merged.card)

    assert refused and "is merged" in text and "watched" in text
    assert "pr_ci_status" not in merged.forge.calls


def test_a_deploy_with_no_start_on_record_is_told_with_no_hour_and_not_the_tellings():
    from beeverforge.roles import what_stopped

    wake = what_stopped.deploy_wake("4", "The month", {"status": "pending"}, at="10:00", told=False)

    assert "still running:" in wake.text and "since" not in wake.text.split("still running")[1][:12]
