"""The pull request's description, brought back to what is true NOW.

The description is composed once, when the pull request opens (`JobRunner._pr_body`). After that
the job changes what it said: a pass puts back what the builder's repair loosened, a re-read
approves what a review rejected, and the policy merges. The review section and the pass lines were
amended by the machine's own passes; the rest was not, so at the merge the description still said
"rejected", "this change loosens the project's own checks, so it does not merge by itself" and
"the builder's repair changed X, and those changes are part of this pull request" — all false.

ONE WRITER, FROM THE FORGE'S CURRENT STATE, so which look noticed first decides nothing:
  * the review section is the latest verdict;
  * the loosening paragraph is re-read from the pull request's CURRENT diff, never from the first
    account of it, and says so when the change no longer loosens anything;
  * the setup repair's paragraph says it was undone when none of the files it changed differs from
    the base any more;
  * how each criterion is proven is re-composed from the latest review, never kept from the first;
  * the passes are listed under what the agent says it did, by the one writer of that section, and
    a pass the job names here REPLACES the line the same pass left (`(kind, head)`), so a pass a
    person asked for says who asked and what it changed or put back;
  * ONE CUT STATE: a cut note an earlier write left is taken out before the body is fitted again, so
    at most one stands, at the very end.

CURRENT STATE FIRST, HISTORY AFTER, AND THE OBJECTIVE GIVES WAY BEFORE EITHER: the three paragraphs
above stay where the description opened with them, and the account of the passes is the last
section before the `Cost:` line. On a forge that declares a limit `_fit_to_forge` first cuts the
objective, which the card holds whole, and only then gives the account up from its oldest pass.

PURE: text in, text out. The activity that reads the forge and writes the result is
`activities.refresh_pr_description`.
"""

from __future__ import annotations

from collections.abc import Callable

from beeverforge.adapters.forge.base import DESCRIPTION_CUT_NOTE
from beeverforge.contracts import ReviewResult
from beeverforge.contracts.run import PassAccount, SetupRepair
from beeverforge.orchestrator.machine import (
    _COST_LINE,
    _PLAN_SAID,
    _REVIEW_HEADING,
    _account_lines,
    _fit_to_forge,
    _read_account,
    _review_lines,
    _sections_from,
    _with_passes,
)
from beeverforge.policy import loosened as loosened_policy

#: What the paragraph says once a pass undid what loosened the project's own checks. Read back by
#: prefix, so a later pass that loosens something again replaces it.
NO_LONGER_LOOSENS = ("This change no longer loosens the project's own checks: a later pass undid "
                     "what did, so the merge policy decides it as it does any other change.")
_LOOSENS = "**This change loosens the project's own checks**"
_REPAIR = "The card's workspace could not be prepared:"
_CRITERIA_HEADING = "## How each criterion is proven"
#: What follows a criterion that was read as proven and could not be looked at this time.
_NOT_READ_AGAIN = " (as last read: it could not be read again)"
#: The paragraph under the criteria that says the plan holds the merge, and what it adds where a
#: row above reads proven only because its last reading stands.
_THE_PLAN_HOLDS = "**The plan holds this merge for a person**"
_HELD_BY_WHAT_WAS_NOT_READ = " That includes what could not be read again."


def _keeping_what_was_read(fresh: list[str], standing: list[str]) -> list[str]:
    """`fresh` with each criterion that only could not be looked at, and that `standing` calls
    proven, saying what stands: a read that failed is not a criterion that is not proven."""
    proven = {}
    for row in standing:
        criterion, _, said = row.partition(" — ")
        if said.startswith(_PLAN_SAID["proven"].partition("{")[0]):
            proven[criterion] = row
    out, kept = [], False
    for row in fresh:
        criterion, _, said = row.partition(" — ")
        if said == _PLAN_SAID["tests-unread"] and criterion in proven:
            row = proven[criterion].removesuffix(_NOT_READ_AGAIN) + _NOT_READ_AGAIN
            kept = True
        elif kept and row.startswith(_THE_PLAN_HOLDS):
            row += _HELD_BY_WHAT_WAS_NOT_READ
        out.append(row)
    return out


def _paths(diff: str) -> set[str]:
    """Every path a unified diff names, on either side."""
    found: set[str] = set()
    for raw in diff.splitlines():
        if raw.startswith(("+++ ", "--- ")):
            path = raw[4:].strip()
            if path.startswith(("a/", "b/")):
                path = path[2:]
            if path and path != "/dev/null":
                found.add(path)
    return found


def _block(rows: list[str], opens: Callable[[str], bool]) -> tuple[int, int] | None:
    """`(start, end)` of the paragraph that opens with the row `opens` accepts, and the bullet
    rows under it — below `## Validations`, where the objective's own text cannot match."""
    floor = _sections_from(rows)
    start = next((i for i in range(floor, len(rows)) if opens(rows[i])), None)
    if start is None:
        return None
    end = start + 1
    while end < len(rows) and rows[end].startswith("- "):
        end += 1
    return start, end


def _where_the_account_begins(rows: list[str]) -> int:
    """The row a paragraph not yet in the description goes before: the account of the passes, or
    the `Cost:` line, or the end — with the blank row that separates it kept above."""
    read = _read_account(rows)
    at = read[0] if read is not None else next(
        (i for i in range(len(rows) - 1, -1, -1) if rows[i].startswith(_COST_LINE)), len(rows))
    while at > 0 and not rows[at - 1].strip():
        at -= 1
    return at


def _where_the_review_ends(rows: list[str], start: int) -> int:
    """The row after the review section that begins at `start`: the first blank row whose next row
    is neither a bullet nor a quote (a finding, a note), or a heading, the `Cost:` line, or the end.

    NOT "THE NEXT `## ` HEADING", which is how far the machine's own republish reads: the platform's
    plain paragraphs follow the review (the risk note, what the change loosens, the setup repair),
    and a replacement that ran to the next heading deleted them with it. A reviewer's summary that
    holds a blank row of its own leaves the rest of that summary standing: the one limit of reading
    a section back from text."""
    i = start + 1
    while i < len(rows):
        if not rows[i].strip():
            nxt = next((r for r in rows[i + 1:] if r.strip()), None)
            if nxt is None or not nxt.startswith(("- ", ">")):
                return i
        elif rows[i].startswith(("## ", _COST_LINE)):
            return i
        i += 1
    return len(rows)


def the_review(rows: list[str], review: ReviewResult | None) -> list[str]:
    """`rows` with the review section replaced by the latest verdict, when it has one."""
    if review is None:
        return rows
    floor = _sections_from(rows)
    start = next((floor + i for i, row in reversed(list(enumerate(rows[floor:])))
                  if row.startswith(_REVIEW_HEADING)), None)
    if start is None:
        return rows
    return rows[:start] + _review_lines(review) + rows[_where_the_review_ends(rows, start):]


def the_loosening(rows: list[str], diff: str | None) -> list[str]:
    """`rows` with the paragraph about the project's own checks re-read from the current `diff`.
    A diff that could not be read (`None`) leaves what stands: nothing is claimed from nothing."""
    if diff is None:
        return rows
    said = loosened_policy.said(diff)
    found = _block(rows, lambda r: r.startswith((_LOOSENS, NO_LONGER_LOOSENS[:40])))
    if said:
        paragraph = loosened_policy.reason(said).splitlines()
        if found is None:
            at = _where_the_account_begins(rows)
            return rows[:at] + ["", *paragraph] + rows[at:]
        return rows[:found[0]] + paragraph + rows[found[1]:]
    if found is None:
        return rows          # it never said so, and it does not now
    return rows[:found[0]] + [NO_LONGER_LOOSENS] + rows[found[1]:]


def the_setup_repair(rows: list[str], repair: SetupRepair | None, diff: str | None,
                     pr_url: str = "") -> list[str]:
    """`rows` with the setup repair's paragraph as true as the current `diff`: still part of this
    pull request, or undone because none of the files it changed differs from the base."""
    if repair is None or diff is None:
        return rows
    found = _block(rows, lambda r: r.startswith(_REPAIR))
    if found is None:
        return rows
    undone = bool(repair.changed) and not (set(repair.changed) & _paths(diff))
    paragraph = repair.said_undone(pr_url=pr_url) if undone else repair.said(pr_url=pr_url)
    return rows[:found[0]] + [paragraph] + rows[found[1]:]


def the_criteria(rows: list[str], lines: list[str] | None) -> list[str]:
    """`rows` with the section on how each criterion is proven replaced by `lines`, composed from
    the latest review. Nothing given, or no such section standing: left as it is."""
    if not lines:
        return rows
    floor = _sections_from(rows)
    start = next((floor + i for i, row in enumerate(rows[floor:])
                  if row == _CRITERIA_HEADING), None)
    if start is None:
        return rows
    end = next((i for i in range(start + 1, len(rows))
                if rows[i].startswith(("## ", _COST_LINE))), len(rows))
    while end > start + 1 and not rows[end - 1].strip():
        end -= 1
    fresh = _keeping_what_was_read(list(lines), rows[start:end])
    if fresh and not fresh[0].strip():
        fresh = fresh[1:]       # the section's own blank row above it is already in `rows`
    return rows[:start] + fresh + rows[end:]


def without_the_cut_note(rows: list[str]) -> list[str]:
    """`rows` without the note an earlier cut to the forge's limit wrote, and the blank row above
    it: whatever the cut took away is gone for good, and the fit below decides what is cut now."""
    out: list[str] = []
    for row in rows:
        if row.strip() == DESCRIPTION_CUT_NOTE:
            while out and not out[-1].strip():
                out.pop()
            continue
        out.append(row)
    return out


def with_these_passes(rows: list[str], passes: list[PassAccount]) -> list[str]:
    """`rows` with each of `passes` in the account: a pass already there under the same
    `(kind, head)` is REPLACED by this one (it knows who asked and what it changed), a pass not
    there is added. The line's place in the list stays where it was."""
    read = _read_account(rows)
    if read is None:
        return _with_passes(rows, passes)
    start, end, account = read
    key = {(p.kind, p.head[:12]): p for p in passes}
    for i, old in enumerate(account.passes):
        if (old.kind, old.head[:12]) in key:
            account.passes[i] = key[(old.kind, old.head[:12])]
    rows = rows[:start] + _account_lines(account) + rows[end:]
    return _with_passes(rows, passes)


def bring_up_to_date(body: str, *, review: ReviewResult | None, diff: str | None,
                     setup_repair: SetupRepair | None = None, pr_url: str = "",
                     passes: list[PassAccount] | tuple = (),
                     criteria: list[str] | None = None,
                     ceiling: tuple[int, Callable[[str], int]] | None = None) -> str:
    """The description as it should read now. Unchanged text comes back unchanged, so a caller
    that compares writes nothing twice."""
    rows = without_the_cut_note(body.splitlines())
    rows = the_review(rows, review)
    rows = the_criteria(rows, criteria)
    rows = the_loosening(rows, diff)
    rows = the_setup_repair(rows, setup_repair, diff, pr_url)
    if passes:
        rows = with_these_passes(rows, list(passes))
    if ceiling is not None and ceiling[1]("\n".join(rows)) > ceiling[0]:
        read = _read_account(rows)
        if read is not None:
            start, end, account = read
            rows = _fit_to_forge(rows[:start], account, rows[end:], ceiling)
    return "\n".join(rows)
