"""Asks the delivery reviewer about one change, for an evaluation kept outside this repository.

It is asked as `python -m beeverforge.review.calibration` asks it (ADR-0071): the reviewer this
environment configures, with the default rubric, alone in an empty checkout. The outcome is what
the platform makes of its answer, as for a job.
"""

from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.contracts import Ticket, ValidationResult
from beeverforge.contracts.review import not_a_verdict
from beeverforge.contracts.ticket import AcceptanceCriterion
from beeverforge.review import calibration, rubric

#: The reviewer reads the card's id, so every change is shown under the same one: the name of a
#: case may say what its answer should be.
CARD = "1"


def ask(input):
    case = calibration.Case(
        id=CARD, kind="", expected="", answer={},
        ticket=Ticket(id=CARD, title=input["title"], objective=input["objective"], repo="",
                      acceptance_criteria=[AcceptanceCriterion(text=c)
                                           for c in input["criteria"]]),
        diff=input["diff"],
        validations=[ValidationResult(**v) for v in input["validations"]])
    pinned = rubric.default()
    reviewer, _ = calibration._live_reviewer()
    review = reviewer(ReviewInput(ticket=case.ticket, diff=case.diff,
                                  validations=case.validations, rubric=pinned.rubric))
    # `unreadable` is the end of what a reviewer that did answer said ("" for nothing); without it,
    # a review that judged nothing is one nobody made: a limit, a credential, a program not there
    if not_a_verdict(review) and review.unreadable is None:
        raise RuntimeError(review.summary)
    outcome, settled = calibration.judged(case, review, pinned)
    said = {"values": {"outcome": outcome},
            "model_used": settled.model, "cost_usd": settled.cost_usd}
    if review.unreadable is not None:
        return {**said, "answer": review.unreadable,
                "warnings": ["the reviewer's answer could not be read: inconclusive for that"]}
    return {**said, "answer": review.model_dump_json(
        include={"decision", "summary", "acceptance", "findings"}, exclude_none=True, indent=2)}
