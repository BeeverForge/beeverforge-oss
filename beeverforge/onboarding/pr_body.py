"""What an onboarding's pull requests say, fitted to the forge they are opened on (#216).

A forge may limit a description (Azure Repos refuses over 4,000 UTF-16 units), and its adapter's
last resort is a cut from the end. Onboarding wrote its body with no limit: the verdict, every
failing command's output, then the questions and the closing instruction. On a product whose box
could not reach its package source the output alone was over the limit, so each pull request that
asked for a merge had lost the questions and the instruction, and kept twenty copies of one error.

So what a person ACTS ON comes first and what was measured comes last, a failing command is said in
one line, and a body over its forge's declared limit (`forge.base.description_ceiling`, in the
forge's own unit) gives way in ONE order, written in `source_body` and `context_body`: what explains
first, then the evidence, and only then what a person must act on, shortened before any of it is
left out. Every part that gives way says how much of it is shown and where the rest is. A forge that
declares no limit gets everything.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from beeverforge.adapters.forge.base import longest_that_fits

if TYPE_CHECKING:
    from beeverforge.onboarding.onboard import ContextOutcome, RepoOutcome

log = logging.getLogger("beeverforge.onboarding.pr_body")

Ceiling = tuple[int, Callable[[str], int]] | None

#: The shortest a question is cut to before whole ones are left out: enough to tell which it is.
_SHORTEST = 80

CLOSING = ("Correct anything wrong and merge. Until then the factory has no declaration to obey "
           "for this repository.")


def fitted(compose: Callable[..., list[str]], most: list[int], ceiling: Ceiling) -> str:
    """`compose(*rooms)` as one text within `ceiling`. Each room starts at its `most` and they give
    way in order: one is taken to nothing before the next is touched, and the last one touched is
    given back the most that fits. Over the limit with every room at nothing, the body is said by
    name in the log and the adapter's own cut decides the rest."""
    rooms = list(most)

    def text(tried: list[int]) -> str:
        return "\n".join(compose(*tried)).rstrip("\n")

    if ceiling is None:
        return text(rooms)
    limit, measure = ceiling

    def fits(tried: list[int]) -> bool:
        return measure(text(tried)) <= limit

    for i, whole in enumerate(most):
        if fits(rooms):
            return text(rooms)
        rooms[i] = 0
        if fits(rooms):
            rooms[i] = longest_that_fits(
                lambda n, i=i: fits([*rooms[:i], n, *rooms[i + 1:]]), whole)
            return text(rooms)
    if not fits(rooms):
        log.warning("BEEVERFORGE_PR_BODY_OVER_LIMIT an onboarding pull request's description is %d "
                    "of the %d its forge accepts with everything that gives way left out — the "
                    "forge's own cut decides the rest", measure(text(rooms)), limit)
    return text(rooms)


def _journal_of(project: str) -> str:
    return f"the onboarding's journal (`/api/jobs/{project}/onboard/events`)"


def _shown(items: list[str], room: int, what: str, rest: str) -> list[str]:
    """The first `room` of `items` as bullets, and when some are left out, how many and where."""
    rows = [f"- {item}" for item in items[:room]]
    if room < len(items):
        rows += ["", f"{room} of {len(items)} {what} fit this description; the rest: {rest}."]
    return rows


def source_body(repo: str, out: RepoOutcome, *, project: str, manifest_proposed: bool,
                sibling: str = "", ceiling: Ceiling = None) -> str:
    """One source repository's pull request: the verdict and what to do first, the questions and the
    closing instruction, what explains, and the evidence last.

    GIVING WAY, in this order: the module map's paragraph, the design records', the advisory
    warnings from the last, the failed checks from the last, then the questions, each shortened
    before any is left out. The verdict, the instruction and an earlier proposal to close always
    stand."""
    failures = out.failures_in_brief or out.proof_failures
    advisories = out.advisories_in_brief or out.proof_advisories
    failed = not (out.proof == "proven" or out.proof.startswith("skipped"))
    again = f"`beeverforge box prove {project} --repo {repo}`"
    output = (f"{_journal_of(project)} has the last lines of each command's output, and {again} "
              f"runs them again")

    def compose(map_room: int, records_room: int, advisory_room: int, failure_room: int,
                question_length: int, question_room: int) -> list[str]:
        if manifest_proposed:
            rows = [f"`{repo}`'s manifest, **read from the repository and then MEASURED**: the box "
                    f"ran the proposed `setup:` and `validate:` before this pull request was "
                    f"opened.", ""]
        else:
            rows = [f"`{repo}` already declares its manifest; this proposes what was missing.", ""]
        if out.proof == "proven":
            rows.append("**Box proof: PASSED** — the manifest's commands ran green inside the real "
                        "box.")
        elif failed:
            rows.append("**Box proof: FAILED** — merge only after reading what failed, at the end "
                        "of this description. It is a measurement, not lint.")
        else:
            rows.append(f"**Box proof: not taken** ({out.proof}) — run {again} after merging.")
        rows.append("")
        if out.questions:
            # AN OFFER, NOT A TOLL. "Before merging" read as a prerequisite, and on a 133-file
            # repository the list ran to nineteen (2026-09-06) — nobody merges behind nineteen
            # questions, and nothing in the factory waits on their answers.
            rows.append("**What the factory could not derive from the code** — nothing waits on "
                        "these. Each is asked again the day a ticket touches its area; answer it "
                        "then, or here, whichever comes first:")
            length = max(question_length, _SHORTEST)
            short = [q if len(q) <= length else q[:length - 1].rstrip() + "…"
                     for q in out.questions]
            rows += _shown(short, question_room, "questions", _journal_of(project))
            if short != out.questions:
                rows += ["", f"A question that ends in … is cut to fit this description; whole, it "
                             f"is in {_journal_of(project)}."]
            rows.append("")
        rows += [CLOSING, ""]
        if sibling:
            rows += [f"Note: an earlier manifest proposal from `env apply --pr` is open at "
                     f"{sibling} — this pull request supersedes it; close that one when merging "
                     f"this.", ""]
        if out.records_in_context and records_room:
            rows += ["**Design records:** this manifest declares `docs.records: context` — the "
                     "product's design records live in its context repository, and no records "
                     "folder is declared in this repository.", ""]
        if out.modules >= 0 and map_room:
            rows += [f"The module map ({out.modules} modules) is not in this pull request and "
                     f"never will be: the context box publishes it in the product's context "
                     f"repository, beside the concepts (`.okf/repos/<this repository>/"
                     f"modules.yaml`), and refreshes it there after every merge — parsed from "
                     f"the code, zero tokens. It is what lets an agent jump to the right file "
                     f"instead of searching for it, and this repository is never written to "
                     f"for it.", ""]
        if failed and failures:
            rows += ["**What failed in the box:**",
                     *_shown(failures, failure_room, "failed checks", output), ""]
            if failure_room:
                rows += [f"Each is said by its first failing line: {output}.", ""]
        if advisories:
            rows += ["**Advisory warnings (non-blocking tech debt):**",
                     *_shown(advisories, advisory_room, "advisory warnings", output)]
        return rows

    return fitted(compose, [1, 1, len(advisories), len(failures),
                            max(map(len, out.questions), default=0), len(out.questions)], ceiling)


def context_body(declaration: str, out: ContextOutcome, *, project: str,
                 ceiling: Ceiling = None) -> str:
    """The context repository's pull request. GIVING WAY, in this order: how the backfill ran and
    what each source's cost, from its end, then what is still a person's to commit, from the
    last."""
    backfill = out.backfill or "not reached"

    def compose(backfill_room: int, todo_room: int) -> list[str]:
        rows = [f"`{declaration}` declares the product and which repositories implement it; the "
                f"documents are the BACKFILL — what the code says the product is today, written to "
                f"be corrected by the people who know it.", ""]
        if out.todo:
            rows += [*_shown([f"still yours to commit: {t}" for t in out.todo], todo_room,
                             "things to commit", _journal_of(project)), ""]
        if backfill_room >= len(backfill):
            return [*rows, f"Backfill mode: {backfill}."]
        return [*rows, f"Backfill mode: {backfill[:backfill_room].rstrip()}…", "",
                f"The first {backfill_room} of {len(backfill)} characters on how the backfill "
                f"ran and what it cost fit this description; the rest: {_journal_of(project)}."]

    return fitted(compose, [len(backfill), len(out.todo)], ceiling)
