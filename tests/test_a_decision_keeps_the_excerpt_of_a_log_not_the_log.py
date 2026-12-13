"""The checks a CI decision carries into the workflow's history hold an excerpt of their log, not
the log (review of the flow-v2 PR).

`CiDecision.failing` keeps up to six checks "whole, with their logs: the history stores them",
and `CiDecision.evidence` already holds the same text for the repair pass. A park note uses a
failing check's name, its link, the STEP its first error is in and four lines of the log: a few
hundred characters. What the decision keeps per check is bounded to what the note reads, a few
kilobytes, and the note it writes says the same: the check, the step, the link and the error
lines. (Its context lines are the log's own lines before the error, where the whole log's note
showed the cut marker of the forge's excerpt there.)
"""

from __future__ import annotations

from beeverforge.contracts.checks import MOST_KEPT, Check, CiDecision, decide
from beeverforge.runtime import ci_park

URL = "https://github.com/acme/x/actions/runs/777/job/1"
BOUND = 4096


def _red(name: str, evidence: str) -> Check:
    return Check(name=name, bucket="fail", blocking=True, kind="code", evidence=evidence, url=URL)


def _gh_log(noise: int = 3000) -> str:
    lines = [f"backend / test\tSet up job\t2026-12-09T10:00:{i % 60:02d}Z setup line {i}" * 3
             for i in range(noise)]
    lines += ["backend / test\tRun pytest\t2026-12-09T10:01:00Z tests/test_export.py .F",
              "backend / test\tRun pytest\t2026-12-09T10:01:01Z E   AssertionError: 3 != 4",
              "backend / test\tRun pytest\t2026-12-09T10:01:02Z ##[error]Process completed (1).",
              "backend / test\tRun pytest\t2026-12-09T10:01:03Z ##[error]Second failure here."]
    lines += [f"backend / test\tPost job cleanup\t2026-12-09T10:02:00Z cleanup {i}" * 3
              for i in range(noise)]
    return "\n".join(lines)


def _azure_log() -> str:
    return "\n".join(["### Initialize job"] + [f"setup {i} " * 20 for i in range(2000)]
                     + ["### dotnet test"] + [f"restore {i}" for i in range(30)]
                     + ["Failed ACM.Tests.Orders.Places [12 ms]",
                        "##[error]Test run failed: 1 test(s)"]
                     + [f"after {i} " * 20 for i in range(2000)])


def _says(note: str) -> list[str]:
    """What the note is for: the check, the step, the link and the lines the log called errors."""
    return [line for line in note.splitlines()
            if "left out]" not in line and "this log was cut here" not in line
            and (line.startswith(ci_park.LABEL) or "##[error]" in line or "Test run failed" in line
            or line.startswith("CI still failing") or line.startswith("and "))]


def _whole(checks: list[Check]) -> CiDecision:
    """The decision as it was before: every check, with its whole log."""
    return CiDecision(verdict="failure", action="repair", checks=[c.name for c in checks],
                      failing=checks)


def test_a_large_log_is_bounded_in_what_the_decision_keeps():
    huge = _gh_log()
    assert len(huge) > 500_000
    decision = decide([_red("backend / test", huge)])
    [kept] = decision.failing
    assert 0 < len(kept.evidence) <= BOUND
    assert kept.name == "backend / test" and kept.url == URL     # nothing else about it changes


def test_every_kept_check_is_bounded_and_the_number_kept_is_unchanged():
    checks = [_red(f"check-{i}", _gh_log(600)) for i in range(MOST_KEPT + 4)]
    decision = decide(checks)
    assert len(decision.failing) == MOST_KEPT
    assert all(len(c.evidence) <= BOUND for c in decision.failing)
    assert len(decision.checks) == MOST_KEPT + 4          # `checks` still names every one
    assert sum(len(c.evidence) for c in decision.failing) <= MOST_KEPT * BOUND


def test_the_decision_in_the_history_is_a_few_kilobytes_not_the_logs():
    checks = [_red(f"check-{i}", _gh_log(600)) for i in range(MOST_KEPT)]
    kept = decide(checks).failing
    assert len(CiDecision(failing=kept).model_dump_json()) < MOST_KEPT * (BOUND + 1500)


def test_the_note_says_the_same_from_the_excerpt_as_from_the_whole_log():
    for log in (_gh_log(), _azure_log()):
        checks = [_red("a", log), _red("b", log)]
        assert _says(ci_park.note(2, decide(checks))) == _says(ci_park.note(2, _whole(checks)))
        assert "Failing check: 'a'" in ci_park.note(2, decide(checks))


def test_the_step_an_azure_error_is_in_survives_the_cut_however_far_above_it_is_named():
    checks = [_red("azure", _azure_log())]
    assert "step 'dotnet test'" in ci_park.note(2, decide(checks))
    assert "### dotnet test" in decide(checks).failing[0].evidence


def test_a_log_with_no_error_line_keeps_the_lines_the_note_would_show():
    log = "\n".join(f"job\tRun it\t2026-12-09T10:00:00Z line {i} " + "x" * 80 for i in range(5000))
    checks = [_red("quiet", log)]
    assert len(decide(checks).failing[0].evidence) <= BOUND
    assert ci_park.note(2, decide(checks)).splitlines()[-4:] == (
        ci_park.note(2, _whole(checks)).splitlines()[-4:])


def test_a_log_that_is_already_small_is_kept_exactly():
    small = "job\tRun it\t2026-12-09T10:00:00Z ##[error]boom"
    assert decide([_red("tiny", small)]).failing[0].evidence == small


def test_one_enormous_line_is_cut_and_says_so():
    one = "job\tRun it\t2026-12-09T10:00:00Z ##[error]" + "x" * 200_000
    kept = decide([_red("minified", one)]).failing[0].evidence
    assert len(kept) <= BOUND and "##[error]" in kept
    assert "left out" in kept


def test_every_line_kept_is_cut_so_that_the_errors_after_a_huge_one_are_kept_too():
    huge = "job\tRun it\t2026-12-09T10:00:00Z ##[error]" + "x" * 50_000
    log = "\n".join([huge, "job\tRun it\t2026-12-09T10:00:01Z ##[error]the second one is here"])
    kept = decide([_red("minified", log)]).failing[0].evidence
    assert "the second one is here" in kept and len(kept) <= BOUND


def test_the_repair_pass_still_gets_the_whole_failure_statement():
    """Bounding what the history keeps must not blind the repair: its evidence is its own field."""
    big = _gh_log(50)
    decision = decide([_red("backend / test", big)])
    assert decision.action == "repair" and big.strip() in decision.evidence


# ── what the activity records is the whole decision, and the whole decision is small ───────────

def test_the_decision_the_history_keeps_is_a_few_kilobytes_whole():
    """`failing` was bounded and `evidence` - the same text of EVERY fixable check - was not: the
    decision as the workflow's history stores it (`model_dump_json`) was the logs again."""
    from beeverforge.contracts.checks import for_the_history

    checks = [_red(f"check-{i}", _gh_log(600)) for i in range(MOST_KEPT + 4)]
    whole = decide(checks)
    assert len(whole.model_dump_json()) > 100_000, "the table's own answer carries the logs"

    kept = for_the_history(whole)

    assert len(kept.model_dump_json()) < (MOST_KEPT * (BOUND + 1500)) * 2
    assert (kept.verdict, kept.action, kept.checks) == (whole.verdict, whole.action, whole.checks)
    assert kept.failing == whole.failing and len(kept.evidence) <= MOST_KEPT * (BOUND + 2)


def test_a_decision_with_no_evidence_is_the_history_s_as_it_is():
    from beeverforge.contracts.checks import for_the_history

    green = decide([])
    assert for_the_history(green) == green


def test_the_activity_returns_the_bounded_decision(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import activities

    checks = [_red(f"check-{i}", _gh_log(600)) for i in range(MOST_KEPT)]
    monkeypatch.setattr(activities, "_forge_for", lambda project: SimpleNamespace())
    monkeypatch.setattr(activities, "read_checks", lambda forge, url: checks)
    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: SimpleNamespace(name=name)))

    got = asyncio.run(activities.read_ci_checks(SimpleNamespace(project="p", pr_url="u")))

    assert got.action == "repair" and len(got.model_dump_json()) < 60_000
