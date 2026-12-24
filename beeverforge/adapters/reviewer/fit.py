"""The decision records a review is handed, fitted to what the reviewer's own prompt leaves of the
operator's prompt budget (#81, ADR-0056).

THE ONE PLACE A REVIEW'S RECORDS ARE CHOSEN: every review the job runs and onboarding's
first-round review ask `records_for`. It measures the prompt both builders render —
`harness.build_review_prompt` and `ClaudeCodeReviewer._prompt` — with the review's card, diff and
validations in it, so the records
fill what those leave and the reviewer's prompt holds to the bound the job's own brief holds to,
whichever harness reviews.
"""

from __future__ import annotations

import logging
from pathlib import Path

from beeverforge.adapters.agent.base import _size
from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer
from beeverforge.adapters.reviewer.harness import build_review_prompt
from beeverforge.contracts import Manifest

_log = logging.getLogger("beeverforge.adapters.reviewer.fit")


class ReviewRecordsUnreadable(RuntimeError):
    """The project's decision records, or the budget they are fitted to, could not be read: said
    as that, never as the reviewer failing."""


def review_prompt_size(ri: ReviewInput) -> int:
    """The BYTES of the larger of the two prompts a review is rendered as."""
    return max(_size(build_review_prompt(ri)), _size(ClaudeCodeReviewer()._prompt(ri)))


def records_for(manifest: Manifest, repo_path, ri: ReviewInput, *, records=None,
                project: str = "") -> list[str]:
    """The records `ri`'s review is handed: `review_constraints`, measured as the whole prompt.
    `records` is the product's design records as the job was lent them from its context repository
    (T7): the ones the card cites whole and first, the others named."""
    from beeverforge.orchestrator.context import PromptBudgetError, review_constraints

    try:
        return review_constraints(
            manifest, Path(repo_path), records=records, project=project,
            measure=lambda texts: review_prompt_size(ri.model_copy(update={"constraints": texts})))
    except (PromptBudgetError, OSError, UnicodeDecodeError) as exc:
        raise ReviewRecordsUnreadable(
            f"the project's decision records (docs.constraints) could not be read for the review "
            f"from {repo_path}: {exc}") from exc


def guidelines_for(manifest: Manifest, repo_path, ri: ReviewInput, *,
                   project: str = "") -> list[str]:
    """The guidelines `ri`'s review is handed: `review_guidelines`, measured as the whole prompt.

    A review is never stopped for them: a clone or a budget that cannot be read gives the input the
    review had, with one entry saying the guidelines were not shown and why."""
    from beeverforge.orchestrator.context import PromptBudgetError, review_guidelines

    try:
        return review_guidelines(
            manifest, Path(repo_path), project=project,
            measure=lambda texts: review_prompt_size(ri.model_copy(update={"guidelines": texts})))
    except (PromptBudgetError, OSError, UnicodeDecodeError) as exc:
        _log.warning("the project's guidelines could not be read for the review from %s: %s",
                     repo_path, exc)
        return [f"Not shown, could not be read: the project's guidelines (docs.guidelines) from "
                f"{repo_path}: {exc}"]
