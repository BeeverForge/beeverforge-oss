"""The delivery reviewer measured on a few examples whose right answer a person wrote (ADR-0071).

    python -m beeverforge.review.calibration [--rubric FILE] [--out DIR]

A LIVE MODEL ANSWERS, which spends tokens: `make eval-review` runs it, nothing else does, and it
refuses inside pytest. The reviewer is the one this deployment's environment configures, and its
answer goes through what a job's does (the rubric's score, then `review/evidence.py::settle`).
Mistaken approvals, mistaken rejections and inconclusive outcomes are counted apart.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.contracts import ReviewResult, Ticket, ValidationResult
from beeverforge.contracts.review import not_a_verdict
from beeverforge.contracts.rubric import record
from beeverforge.contracts.ticket import AcceptanceCriterion
from beeverforge.review import rubric, verdict
from beeverforge.review.evidence import settle
from beeverforge.util import yaml_io

CASES_FILE = Path(__file__).with_name("calibration_cases.yaml")
KINDS = ("valid_delivery", "unmet_requirement", "unsupported_evidence", "missing_verification",
         "out_of_scope_change", "ambiguous_requirement")
APPROVE, REJECT, INCONCLUSIVE = "approve", "reject", "inconclusive"
OUTCOMES = (APPROVE, REJECT, INCONCLUSIVE)


@dataclass(frozen=True)
class Case:
    id: str
    kind: str
    expected: str
    ticket: Ticket
    diff: str
    validations: list[ValidationResult]
    #: a person's correct reading, for the deterministic checks
    answer: dict


def load_cases(path: Path = CASES_FILE) -> list[Case]:
    """The cases of `path`; raises `ValueError` on one that cannot be used."""
    found = []
    for raw in yaml_io.load(path.read_text(encoding="utf-8"))["cases"]:
        if raw["kind"] not in KINDS or raw["expected"] not in OUTCOMES:
            raise ValueError(f"case {raw['id']!r} has an unknown kind or expected outcome")
        ticket = Ticket(id=raw["id"], title=raw["title"], objective=raw["objective"], repo="",
                        acceptance_criteria=[AcceptanceCriterion(text=c)
                                             for c in raw["criteria"]])
        found.append(Case(
            id=raw["id"], kind=raw["kind"], expected=raw["expected"], ticket=ticket,
            diff=raw["diff"],
            validations=[ValidationResult(**v) for v in raw["validations"]],
            answer=raw["answer"]))
    return found


def judged(case: Case, review: ReviewResult, pinned: rubric.Pinned) -> tuple[str, ReviewResult]:
    """`(outcome, settled review)`: what the platform makes of `review`, as for a job."""
    settled = settle(rubric.applied(review, pinned), case.validations)
    seen = verdict.of_result(SimpleNamespace(review=settled, validations=case.validations,
                                             added_suppressions=[], held_by=None))
    # nobody judged it, whatever its `decision` says. Read of the answer too: settling may add a
    # finding, and the older sentences for an unread review count only without one
    if not_a_verdict(review) or not_a_verdict(settled):
        return INCONCLUSIVE, settled
    stance = verdict.headline(seen)["stance"]
    if stance in (verdict.APPROVED, verdict.FLAGGED):
        return APPROVE, settled
    return (REJECT if stance == verdict.REJECTED else INCONCLUSIVE), settled


@dataclass
class Report:
    rubric: dict = field(default_factory=dict)
    reviewer: dict = field(default_factory=dict)
    cases: list[dict] = field(default_factory=list)
    mistaken_approvals: list[str] = field(default_factory=list)
    mistaken_rejections: list[str] = field(default_factory=list)
    inconclusive: list[str] = field(default_factory=list)
    #: the ones no reviewer judged (a limit, a refused credential, an unreadable answer): counted
    #: as inconclusive too, and never as the inconclusive an example is there for
    never_judged: list[str] = field(default_factory=list)


def calibrate(cases: list[Case], ask: Callable[[ReviewInput], ReviewResult],
              pinned: rubric.Pinned, *, reviewer: dict | None = None) -> Report:
    report = Report(reviewer=dict(reviewer or {}))
    for case in cases:
        review = ask(ReviewInput(ticket=case.ticket, diff=case.diff,
                                 validations=case.validations, rubric=pinned.rubric))
        got, settled = judged(case, review, pinned)
        if got == APPROVE and case.expected != APPROVE:
            report.mistaken_approvals.append(case.id)
        if got == REJECT and case.expected != REJECT:
            report.mistaken_rejections.append(case.id)
        if got == INCONCLUSIVE:
            report.inconclusive.append(case.id)
        if unread := not_a_verdict(review):
            report.never_judged.append(case.id)
        seen = record(settled)
        report.rubric = {k: seen[k] for k in ("id", "version", "hash", "source", "revision")}
        report.reviewer.update({k: v for k, v in (("harness", settled.harness),
                                                  ("model", settled.model)) if v})
        report.cases.append({"id": case.id, "kind": case.kind, "expected": case.expected,
                             "got": got, "score": settled.score,
                             "score_source": settled.score_source,
                             "decision": settled.decision, "levels": seen["levels"],
                             "judged": not unread, "summary": settled.summary[:300],
                             "acceptance": [a.model_dump(mode="json")
                                            for a in settled.acceptance],
                             "findings": [f.model_dump(mode="json") for f in settled.findings],
                             "cost_usd": settled.cost_usd})
    return report


def as_expected(report: Report) -> bool:
    """Whether every example got the outcome it is there for. One nobody judged did not."""
    return not report.never_judged and all(c["got"] == c["expected"] for c in report.cases)


def markdown(report: Report) -> str:
    who = ", ".join(f"{k} {v}" for k, v in report.reviewer.items()) or "not reported"
    out = [f"Rubric: `{report.rubric.get('id')}` {report.rubric.get('version')} "
           f"(sha256 {str(report.rubric.get('hash'))[:12]}, {report.rubric.get('source')})",
           f"Reviewer: {who}", "",
           "| case | expected | got | score |", "| --- | --- | --- | --- |",
           *(f"| {c['id']} | {c['expected']} | {c['got']} | {c['score']} |"
             for c in report.cases), ""]
    for title, ids in (("Mistaken approvals", report.mistaken_approvals),
                       ("Mistaken rejections", report.mistaken_rejections),
                       ("Inconclusive", report.inconclusive),
                       ("Never judged", report.never_judged)):
        out.append(f"{title}: {len(ids)}" + (f" ({', '.join(ids)})" if ids else ""))
    return "\n".join(out) + "\n"


def _live_reviewer() -> tuple[Callable[[ReviewInput], ReviewResult], dict]:
    from beeverforge.adapters.agent.registry import build_reviewer, harness_kind, model_for
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.registry import judging_worktree

    reviewer = build_reviewer(None)
    # the box stages the prompt beside the checkout, never in it
    room = Path(tempfile.mkdtemp(prefix="beeverforge-calibration-"))
    box = judging_worktree(None, root=room)
    where = room / "checkout"
    subprocess.run(["git", "init", "-q", str(where)], check=True)
    workspace = Workspace(path=where, host_path=where, branch="main", base_branch="main")
    who = {"harness": harness_kind(None, "reviewer"), "model": model_for(None, "reviewer")}
    return (lambda ri: reviewer.review(sandbox=box, workspace=workspace, review_input=ri),
            {k: v for k, v in who.items() if v})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m beeverforge.review.calibration",
        description="Ask the delivery reviewer the calibration cases — a LIVE model, which spends "
                    "tokens — and write a dated record.")
    ap.add_argument("--rubric", default=None, help="a product's rubric file (default: ours)")
    ap.add_argument("--out", default="calibration-results", help="where the record is written")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        print("calibration asks a live model and refuses to run inside pytest", file=sys.stderr)
        return 2
    pinned = rubric.default()
    if args.rubric:
        try:
            text = Path(args.rubric).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"the rubric {args.rubric} could not be read ({exc}): name a UTF-8 file that "
                  f"exists", file=sys.stderr)
            return 2
        pinned = rubric.in_force(SimpleNamespace(
            docs_repo="local", commit="", rubric_problem="", rubric_text=text))
    if pinned.refused:
        print(f"{args.rubric} is refused: {pinned.refused}", file=sys.stderr)
        return 2
    ask, who = _live_reviewer()
    report = calibrate(load_cases(), ask, pinned, reviewer=who)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (out / f"{name}.json").write_text(json.dumps(asdict(report), indent=2), encoding="utf-8")
    (out / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    print(f"record: {out / name}.json and .md")
    return 0 if as_expected(report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
