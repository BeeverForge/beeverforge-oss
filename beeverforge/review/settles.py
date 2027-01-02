"""What one more pass on a pull request can settle of what its review found not met.

A criterion the review found unmet was put to a person, who could only send the change back with the
review's own words. The Tech Lead sends it back first, and this says with what, or that it is not a
pass's to settle.

THE RULE IS THE PLATFORM'S, NOT THE REVIEWER'S WORD. It used to ask `AcceptanceCheck.settled_by`,
which the reviewing model fills or leaves empty: on the same setup one change was corrected and
the next waited for a person through the night. What decides now is what the review FOUND:

- A PASS SETTLES a criterion whose finding names something a pass can open: a file, a test, a check
  (`names_something`), in its evidence or in a finding about it; and a test the platform looked for
  and did not find (`review/plan.py::REPAIRABLE`), which is nobody's opinion. A finding that names
  nothing is sent too, unless the review called it a decision: something that is simply missing has
  no file to name.
- A PERSON'S, and then nothing is sent: a criterion the review calls a `decision` while naming
  nothing a pass could open, and one such among them makes the whole question the person's; a
  change that touched a protected path, or whose paths or floor nobody could read; a review that
  judged nothing. A criterion the card gives to a person (`manual-verify`) is left out of what is
  sent: it is theirs whatever a pass does.

A pass sent for what turns out to be a decision changes nothing and says so, and the person is asked
then, with that answer.

PURE: a `RunResult` in, the pass's instruction out. It is asked inside the durable workflow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from beeverforge.contracts.criteria import MANUAL_VERIFY, parse
from beeverforge.contracts.review import finding_place, not_a_verdict
from beeverforge.review.plan import REPAIRABLE, checks_by_criterion, verify

_FINDINGS, _WORDS = 6, 320
#: SOMETHING A PASS CAN OPEN, named in a sentence: a path with a folder or a line, a file by its
#: extension, a test by its name, a check as the review is asked to cite it (`gate:<name>`).
_NAMED = re.compile(
    r"[\w.-]+/[\w./-]*\w|[\w-]+\.\w+:\d+|\bgate:\S|::\w|\btest_\w|"
    r"[\w-]\.(?:py|[jt]sx?|cs|java|kt|go|rs|rb|php|swift|c|h|cpp|sql|sh|ps1|html?|css|scss|vue|"
    r"razor|ya?ml|json|toml|ini|cfg|xml|csproj|sln|mdx?|rst|txt|csv)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Settle:
    """One pass to ask for: what the builder is told, and what the card is told it was for."""

    instruction: str
    said: str


def _plan(result):
    return verify(result.proofs, criteria=result.criteria, review=result.review,
                  validations=result.validations, tests_changed=result.tests_changed,
                  named=result.named_tests, files_limited=result.files_limited,
                  gates=result.gates)


def _cut(text: object) -> str:
    said = " ".join(str(text or "").split())
    return said if len(said) <= _WORDS else said[:_WORDS].rstrip() + "…"


def unmet(result) -> bool:
    """Whether something a pass was sent for, or could be, is still not met at this reading."""
    review = result.review
    if review is None or not_a_verdict(review):
        return True         # nobody read it: not known to be met
    return bool(any(c.status == "failed" for c in review.acceptance)
                or (result.proofs and any(why in REPAIRABLE for _, why in
                                          _plan(result).not_proven)))


def found_not_met(result) -> bool:
    """Whether the review of this reading found a criterion not met: the one case in which the rule
    that decides what goes back to a builder makes any difference."""
    review = result.review
    return bool(review is not None and not not_a_verdict(review)
                and any(c.status == "failed" for c in review.acceptance))


def by_a_pass(result, *, by_the_reviewers_word: bool = False) -> Settle | None:
    """The one pass that can settle what the review found not met, or None (see the module).

    `by_the_reviewers_word`: the rule a job already waiting at its merge keeps for its whole life,
    since a person it waits for keeps their own passes: a pass is sent only when the reviewing model
    wrote `settled_by: pass` on every criterion found not met."""
    review = result.review
    if review is None or not_a_verdict(review):
        return None
    if result.protected_hits or result.floor_unreadable or result.diff_unreadable:
        return None
    criteria = list(result.criteria or [])
    place = {id(c): i for i, c in checks_by_criterion(review, criteria).items()}
    if by_the_reviewers_word:
        if any(c.settled_by != "pass" for c in review.acceptance if c.status == "failed"):
            return None
        failed = [c for c in review.acceptance if c.status == "failed"]
    else:
        failed = [c for c in review.acceptance if c.status == "failed"
                  and not _by_hand(result, place.get(id(c)))]
        if any(_is_a_decision(c, place.get(id(c)), result) for c in failed):
            return None
    lines: list[str] = []
    titles: list[str] = []
    numbers = set()
    for check in failed:
        i = place.get(id(check))
        title = criteria[i] if i is not None else check.criterion
        name = f"criterion {i + 1}" if i is not None else "criterion"
        numbers.add(i)
        titles.append(title)
        lines.append(f"- {name}, {_cut(title)}: the review found it not met. "
                     f"{_cut(check.evidence)}")
    for i, why in (_plan(result).not_proven if result.proofs else ()):
        if why not in REPAIRABLE or i in numbers:
            continue
        named = [n.test for n in result.named_tests or () if n.criterion == i + 1]
        titles.append(criteria[i])
        lines.append(f"- criterion {i + 1}, {_cut(criteria[i])}: no test proves it"
                     + (f" ({_cut(', '.join(named))} is not there, or no gate runs it)"
                        if named else "")
                     + ". Add the test, where the project's gates run it, and name it.")
    if not lines:
        return None
    found = [f"- [{f.severity}] {f'{at}: ' if (at := finding_place(f.file, f.line)) else ''}"
             f"{_cut(f.description)}"
             for f in review.findings if _about(f, numbers, titles)][:_FINDINGS]
    return Settle(
        instruction="\n".join([
            "The review of this pull request found part of what the card asks for not met. Settle "
            "exactly what is listed and change nothing else: do not widen the card, and do not "
            "touch a file that decides whether the change passes. Do not change, remove or skip a "
            "test that is already there: add one where one is missing. If one of them needs a "
            "person's decision, leave it and say so.",
            *(["The card limits which files change: add no file it does not list."]
              if result.files_limited else []),
            *lines, *(["What the review said about them:", *found] if found else [])]),
        said="; ".join(_cut(t) for t in titles))


def names_something(text: object) -> bool:
    """Whether a sentence of the review names a file, a test or a check."""
    return bool(_NAMED.search(str(text or "")))


def _by_hand(result, index: int | None) -> bool:
    """Whether the card gives this criterion to a person to verify: theirs whatever a pass does."""
    proofs = list(result.proofs or [])
    proof = parse(proofs[index]) if index is not None and index < len(proofs) else None
    return proof is not None and proof.kind == MANUAL_VERIFY


def _is_a_decision(check, index: int | None, result) -> bool:
    """Whether a criterion found not met needs a person first: the review calls it a decision, and
    nothing it found about it names anything a pass could open."""
    if check.settled_by != "decision":
        return False
    title = check.criterion if index is None else (result.criteria or [])[index]
    found = [f for f in result.review.findings
             if _about(f, {index} - {None}, [title, check.criterion])]
    return not (names_something(check.evidence) or names_something(check.would_verify)
                or any(f.file or names_something(f.description) for f in found))


def _about(finding, numbers: set, titles: list[str]) -> bool:
    """Whether a finding is about one of the criteria sent back: it names it, by number or text."""
    said = " ".join(str(finding.criterion or "").split()).lower()
    if not said:
        return False
    number = re.match(r"\D{0,12}(\d{1,3})\b", said)
    return bool((number and int(number.group(1)) - 1 in numbers)
                or any(" ".join(t.split()).lower()[:60] in said for t in titles))
