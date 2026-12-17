"""What one more pass on a pull request can settle of what its review found not met.

A criterion the review found unmet was put to a person, who could only send the change back with the
review's own words. The Tech Lead sends it back first, once, and this says with what — or that it is
not a pass's to settle.

A PASS SETTLES what the review says one can (`AcceptanceCheck.settled_by`: a missing test, a missing
row, a statement the change does not meet yet) and a test the platform looked for and did not find
(`review/plan.py::REPAIRABLE`), which is nobody's opinion.

A PERSON'S, and then nothing is sent: a criterion that needs a decision or would widen the card —
one such among them and the whole question is the person's; a review that did not say which; a
change that touched a protected path, or whose paths or floor nobody could read; a review that
judged nothing. "It did not say" is never read as "a pass can".

PURE: a `RunResult` in, the pass's instruction out. It is asked inside the durable workflow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from beeverforge.contracts.review import not_a_verdict
from beeverforge.review.plan import REPAIRABLE, checks_by_criterion, verify

_FINDINGS, _WORDS = 6, 320


@dataclass(frozen=True)
class Settle:
    """One pass to ask for: what the builder is told, and what the card is told it was for."""

    instruction: str
    said: str


def _plan(result):
    return verify(result.proofs, criteria=result.criteria, review=result.review,
                  validations=result.validations, tests_changed=result.tests_changed,
                  named=result.named_tests, files_limited=result.files_limited)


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


def by_a_pass(result) -> Settle | None:
    """The one pass that can settle what the review found not met, or None (see the module)."""
    review = result.review
    if review is None or not_a_verdict(review):
        return None
    if result.protected_hits or result.floor_unreadable or result.diff_unreadable:
        return None
    failed = [c for c in review.acceptance if c.status == "failed"]
    if any(c.settled_by != "pass" for c in failed):
        return None
    criteria = list(result.criteria or [])
    place = {id(c): i for i, c in checks_by_criterion(review, criteria).items()}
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
    found = [f"- [{f.severity}] {f'{f.file}: ' if f.file else ''}{_cut(f.description)}"
             for f in review.findings if _about(f, numbers, titles)][:_FINDINGS]
    return Settle(
        instruction="\n".join([
            "The review of this pull request found part of what the card asks for not met. Settle "
            "exactly what is listed and change nothing else: do not widen the card, and do not "
            "touch a file that decides whether the change passes. If one of them needs a "
            "person's decision, leave it and say so.",
            *(["The card limits which files change: add no file it does not list."]
              if result.files_limited else []),
            *lines, *(["What the review said about them:", *found] if found else [])]),
        said="; ".join(_cut(t) for t in titles))


def _about(finding, numbers: set, titles: list[str]) -> bool:
    """Whether a finding is about one of the criteria sent back: it names it, by number or text."""
    said = " ".join(str(finding.criterion or "").split()).lower()
    if not said:
        return False
    number = re.match(r"\D{0,12}(\d{1,3})\b", said)
    return bool((number and int(number.group(1)) - 1 in numbers)
                or any(" ".join(t.split()).lower()[:60] in said for t in titles))
