# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer
from beeverforge.contracts import AcceptanceCriterion, Ticket


class _Box:
    """A box that ran the reviewer's command and got `out` back, with exit code `rc`."""

    def __init__(self, out: str, rc: int = 0):
        self._rc, self._out = rc, out

    def harness_path(self, name: str) -> str:
        return f"/toolbox/{name}"

    def run(self, *, workspace, command, timeout, **_):
        return self._rc, self._out


def _review(out: str, rc: int = 0):
    ticket = Ticket(id="1", title="Add /health", objective="Answer 200 on /health", repo="o/r",
                    acceptance_criteria=[AcceptanceCriterion(text="GET /health answers 200")])
    return ClaudeCodeReviewer().review(
        sandbox=_Box(out, rc), workspace=None,
        review_input=ReviewInput(ticket=ticket, diff="- a\n+ b", validations=[]))
