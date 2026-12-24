# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from beeverforge.contracts import ReviewResult
from beeverforge.contracts.review import AcceptanceCheck


def _card(*criteria):
    from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket

    return Ticket(id="#21", title="Refunds", objective="Refund an order.", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=t, verified_by=v)
                                       for t, v in criteria])


class _Writes:
    """A builder that writes `files` on its pass and `repaired` on a repair pass."""

    def __init__(self, files: dict, repaired: dict | None = None) -> None:
        self.files, self.repaired, self.repairs = files, repaired or {}, []

    def _write(self, workspace, files) -> None:
        for rel, text in files.items():
            path = workspace.path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.contracts import AgentRunResult

        self._write(workspace, self.files)
        return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01,
                              actions=[f"Edit: {f}" for f in self.files])

    def repair(self, *, sandbox, workspace, context, failure_log):
        from beeverforge.contracts import AgentRunResult

        self.repairs.append(failure_log)
        self._write(workspace, self.repaired)
        return AgentRunResult(ok=True, summary="repaired", cost_usd=0.01)


class _Answers:
    """A reviewer that answers the criteria it is given, by number — `statuses` per number."""

    def __init__(self, statuses: dict[int, str]) -> None:
        self.statuses, self.shown = statuses, []

    def review(self, *, sandbox, workspace, review_input):
        self.shown.append(review_input.kinds)
        texts = [c.text for c in review_input.ticket.acceptance_criteria]
        return ReviewResult(decision="approved", score=90, summary="read", acceptance=[
            AcceptanceCheck(criterion=f"{n}. {texts[n - 1]}", status=s,
                            evidence=f"docs/refunds.md, criterion {n}")
            for n, s in self.statuses.items()])
