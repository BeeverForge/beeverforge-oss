"""The reviewer's structured output (ADR-0001 D-5).

The reviewer receives only spec + diff + validation results — never the executor's
conversation (context independence). Its job is to find evidence the solution is
wrong or incomplete, and emit this structure — so the human can read a *report*
instead of the raw diff, and dig in only when a flag is raised.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from beeverforge.contracts.rubric import TOP_LEVEL


class AcceptanceCheck(BaseModel):
    criterion: str
    status: Literal["passed", "failed", "unknown"]
    evidence: str | None = None  # e.g. a test name, a file:line
    #: THE GATE THAT EXECUTED THIS CRITERION'S EVIDENCE — written by the platform, never read from
    #: the model (#447). The reviewer is asked to cite the gate as `gate:<name>` in `evidence`;
    #: `review/evidence.py::settle` keeps the name only when that gate ran and passed on this
    #: attempt. None is "nothing executed it": a criterion "passed" by reading the diff, or by a
    #: test no gate runs, which is exactly the case a person must not be told was verified.
    executed_by: str | None = None
    #: A check in the repository that WOULD verify this criterion but that no gate ran — the
    #: reviewer's pointer (#447), so "not verified" arrives with the one step that would fix it.
    would_verify: str | None = None
    #: THE CRITERION'S PROOF, fixed before the card started (`contracts.criteria.PROOFS`: `test`,
    #: `gate`, `reading`, `after-merge`, `manual-verify`) — written by the platform when it settles
    #: the review against the plan (`review/evidence.py::settle`), never read from the model. None
    #: on a verdict settled before proofs, which is read as it always was.
    proof: str | None = None
    #: WHO CAN SETTLE IT WHEN IT IS NOT MET, as the review read it: `pass`, one more pass on this
    #: change; `decision`, a person first (the card disagrees with itself or with a record, it would
    #: widen what was asked, or it needs a protected path). None is a review that did not say.
    #: WHO SETTLES IT IS THE PLATFORM'S RULE (`review/settles.py`): this word counts only where what
    #: the review found names nothing a pass could open.
    settled_by: Literal["pass", "decision"] | None = None

    #: ANOTHER CARD BUILDS WHAT IT NEEDS (#965): that card's number, as the reviewer read it on this
    #: card, when the criterion cannot be executed here. None when it could have been.
    needs_card: str | None = None

    @field_validator("needs_card", mode="before")
    @classmethod
    def _a_number_or_nothing(cls, v: object) -> object:
        return (str(v).strip().lstrip("#").strip() or None) if isinstance(v, str | int) else None

    @field_validator("settled_by", mode="before")
    @classmethod
    def _only_a_known_word(cls, v: object) -> object:
        """A word outside the two is no answer, and never costs the whole verdict its reading."""
        return v if v in ("pass", "decision") else None


def finding_place(file: str | None, line: int | None) -> str:
    """Where a finding points, as far as the review knew: `file:line`, the file alone when it
    named no line, nothing when it named no file. THE ONE WRITER OF IT, so no surface prints a
    line nobody gave as `None`, or drops one somebody did."""
    if not file:
        return ""
    return f"{file}:{line}" if line else file


class Finding(BaseModel):
    severity: Literal["low", "medium", "high", "critical"]
    description: str
    file: str | None = None
    line: int | None = None
    criterion: str | None = None  # which acceptance criterion this relates to, if any
    #: WHETHER THE PULL REQUEST UNDER REVIEW MUST FIX THIS (#1195), as `review.md` asks the
    #: reviewer to mark it. True when absent, so a review stored before the field existed reads
    #: every finding as in scope. `review/evidence.py::settle` computes the decision from it.
    in_scope: bool = True
    #: THE SEVERITY WAS NOT ONE WE KNOW and was read as `medium` (#1195); `severity` then holds
    #: `medium` and this the word the model wrote, so the pull request says so.
    severity_assumed: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _unknown_severity_is_medium(cls, data):
        if isinstance(data, dict) and "severity" in data:
            said = str(data["severity"]).strip().lower()
            if said in ("low", "medium", "high", "critical"):
                return {**data, "severity": said}
            return {**data, "severity": "medium", "severity_assumed": str(data["severity"])}
        return data


class DimensionScore(BaseModel):
    """The level the reviewer gave one criterion of the rubric (ADR-0071)."""

    id: str
    level: int = Field(ge=0, le=TOP_LEVEL, strict=True)
    evidence: str | None = None


class ReviewResult(BaseModel):
    decision: Literal["approved", "approved_with_findings", "rejected"]
    #: THE MODEL'S OWN WORD, kept for the record when `settle` computed the decision from the
    #: findings (#1195). None on a verdict `settle` never touched or one stored before it existed.
    model_decision: str | None = None
    score: int = Field(ge=0, le=100)
    acceptance: list[AcceptanceCheck] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    summary: str = ""
    #: THE RUBRIC THIS REVIEW WAS READ AGAINST (ADR-0071), written by the platform and never read
    #: from the model: its id, declared version, the sha256 of its file, `default` or
    #: `<context repository>:review/rubric.yaml`, and the commit (the platform's version for the
    #: default). All None on a review from before rubrics: unavailable.
    rubric_id: str | None = None
    rubric_version: str | None = None
    rubric_hash: str | None = None
    rubric_source: str | None = None
    rubric_revision: str | None = None
    #: the level given to each criterion of the rubric; empty unless every one was given
    dimensions: list[DimensionScore] = Field(default_factory=list)
    #: `rubric` when `score` was computed from the levels, `reviewer` when it is the model's own
    score_source: Literal["rubric", "reviewer"] | None = None
    #: the model's own number, kept when `score` was computed
    model_score: int | None = None

    @field_validator("dimensions", mode="before")
    @classmethod
    def _only_readable_levels(cls, v: object) -> list:
        """A level that cannot be read is dropped, and never costs the whole verdict its reading."""
        rows = []
        for row in v if isinstance(v, list) else []:
            try:
                rows.append(DimensionScore.model_validate(row))
            except ValueError:
                continue
        return rows

    #: WHETHER THE PLATFORM CHECKED THE EVIDENCE AGAINST THE GATES THAT RAN (#447). False on a
    #: verdict made before the check existed, or by a path that never settled it — and then the
    #: stance is read the old way, from `decision`, because a missing `executed_by` on such a
    #: verdict says nothing about what ran.
    evidence_checked: bool = False
    #: WHY THE REVIEW PAUSED, read by the executor's own pause detection (#131): `rate_limit` or
    #: `auth`, as `AgentRunResult.pause_reason`. Set only on a run that failed, and then the job
    #: pauses or holds the way an executor pause does, instead of recording a rejection of the
    #: diff. The decision stays `rejected`, so a reader that ignores this still never proceeds as
    #: reviewed. None on every verdict.
    pause_reason: str | None = None
    #: When a `rate_limit` pause resets, as `_detect_pause` read it; None when it did not say.
    retry_at: str | None = None
    #: THE REVIEW DID NOT COMPLETE (#131): the reviewer's run ended in error (`is_error`, or a
    #: non-zero exit) and its text was not read as a verdict. A rejection that judged nothing, so
    #: every surface that heads or reports a review says so instead of "rejected".
    did_not_complete: bool = False
    #: THE END OF AN ANSWER THAT COULD NOT BE READ (#818), of a reviewer that ended well: prose,
    #: cut JSON or nothing, which the summary alone did not say. `""` is an empty answer, None any
    #: verdict that was read. The job asks once more before it takes the reading as it is
    #: (`JobRunner._review`), with credentials withheld from what is kept.
    unreadable: str | None = None
    #: THE REVIEWER WAS HANDED NO GATE RESULT (#818), so its score is its impression of a diff with
    #: the evidence taken away. Set by the job (`JobRunner._review`), never by the reviewer.
    read_without_gates: bool = False

    # WHAT THE REVIEW COST. Not decoration: review is ON by default, and it is a whole independent
    # agent pass over the entire diff — frequently the same order of magnitude as writing the code.
    # This shape could not express it, so `machine.py` never counted it and the PR's own last line,
    # `Cost: $0.0626`, was the EXECUTOR alone while presenting itself as what the ticket cost. A
    # client comparing our price against another vendor's compares against a number we know is
    # short. No prompt and no model could have fixed that; the answer shape had no field for it.
    #
    # Optional and defaulting to None because "unknown" must stay distinct from "zero" — a harness
    # that reports tokens but no price (Codex) would otherwise look free and win every comparison,
    # which is the inverse of what the telemetry exists to do (`_reported_cost`).
    cost_usd: float | None = None
    num_turns: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    #: the input the prompt cache served and wrote; None where the reviewer does not say
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    #: as `AgentRunResult` says them
    cache_creation_1h_tokens: int | None = None
    served_model: str | None = None
    paid_by: str | None = None
    read_again: dict[str, int] | None = None
    model: str | None = None
    harness: str | None = None


#: How much of an unreadable answer is kept (`ReviewResult.unreadable`): its end, where a cut JSON
#: shows where it was cut.
UNREADABLE_MAX_CHARS = 2000


def not_a_verdict(review) -> bool:
    """Whether this review is a rejection that judged nothing: it paused, it did not complete, or
    it is one of the reviewers' older sentences for an unread review ("could not be parsed",
    "never ran") with no score and no finding.

    THE ONE READING, for every surface that must not present an unread review as a rejection of
    the code (the pull request's heading, the first round's review stage). Each kept its own
    phrase match, so a new sentence for the same outcome read as a plain rejection in both (#131).
    The structured fields are read first; the phrases stay for reviewers that set neither."""
    if getattr(review, "pause_reason", None) or getattr(review, "did_not_complete", False):
        return True
    # CASE-BLIND: both reviewers write the run that never reached a verdict as "THE REVIEW NEVER
    # RAN", in capitals, and a lowercase-only match headed the generic reviewer's as a rejection
    summary = (getattr(review, "summary", "") or "").lower()
    return (getattr(review, "score", None) == 0 and not getattr(review, "findings", None)
            and ("could not be parsed" in summary or "never ran" in summary))


#: The two things the journal's `review` line says of a review that judged nothing
#: (`unread_words`). A reader of the journal tells an inconclusive review by these.
NEVER_RAN, DID_NOT_COMPLETE = "the review never ran", "the review did not complete"
UNREAD_WORDS = (NEVER_RAN, DID_NOT_COMPLETE)


def unread_words(review) -> str:
    """What a surface says in place of `rejected (score 0)` for a review `not_a_verdict` answers
    true for (#131): the journal's `review` line and the pull request review's heading. "never
    ran" for one that paused or says it never ran, "did not complete" for every other — a review
    that ended in error, or whose output could not be read. No score: nobody gave one."""
    said = (getattr(review, "summary", "") or "").lower()
    if getattr(review, "pause_reason", None) or "never ran" in said:
        return NEVER_RAN
    return DID_NOT_COMPLETE
