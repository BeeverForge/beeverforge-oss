"""What every child of an auto-split must carry in its own criteria (#1148, part c of #1131).

The org's story rule says each part names, in its criteria, each of four things or "n/a because
...": how it upgrades over the previous release's data, its failure paths, the real conditions a
named test proves (with the platform actions it relies on), and its release note. The sizer is asked
for them per child (`sizer.md`), and `_do_split` refuses a proposal whose child lacks one — before
it creates anything, so a refused split leaves nothing half-made to clean up.

Pure functions on the sizer's `children` dicts, so the rule is one place and a test can pin it.
Enforced where the pre-flight says so (`PreflightVerdict.child_criteria_required`, set on a split
verdict of a project that declares `docs.size_rule`): a project with no rule reaches none of this
module, a split that already happened is read exactly as before, and a verdict written before the
flag existed still parses.

A MODEL'S ANSWER IS NOT A SCHEMA: a value may come as a string, a list, an object or a number. What
a person would read in it is kept as text; nothing is dropped in silence and nothing raises.
"""
from __future__ import annotations

import re

from beeverforge.contracts.criteria import is_a_build_step, release_note_mark

#: `(key in the child's dict, the label its criterion wears on the card)` — in the order they read.
REQUIRED: tuple[tuple[str, str], ...] = (
    ("upgrade", "Upgrade over existing data"),
    ("failure_paths", "Failure paths"),
    ("real_conditions", "Real conditions"),
    ("release_note", "Release note"),
)

#: "n/a because <a reason>" — the only form of "not applicable" that counts. A bare "n/a" is how a
#: criterion is skipped without a thought, and is refused like an absent one; so is the prompt's own
#: "n/a because ..." copied back. `na` counts only when it is the whole answer: a criterion in
#: Portuguese may begin with the word "Na".
_NOT_APPLICABLE = re.compile(r"^(?:n/a\b|na\W*(?:because\W*)?$)", re.IGNORECASE)
_WITH_A_REASON = re.compile(r"^n/a\W+because\b\W*\w", re.IGNORECASE)
_A_WORD = re.compile(r"\w")


def _said(value: object) -> str:
    """What the sizer wrote under a required key, as one line: a string, or the entries of a list
    joined, an object among them as its text. A bare number or a yes/no says nothing."""
    if isinstance(value, (list, tuple)):
        parts = [str(p) for p in value if p is not None]
    elif isinstance(value, (str, dict)) and value:
        parts = [str(value)]
    else:
        return ""
    return " ".join(" ".join(parts).split())


def items(value: object) -> list[str]:
    """What the sizer wrote where a list of sentences was asked for. A list gives its entries; a
    string gives its lines, each without its bullet (never its characters); anything else is one
    entry, as text. Empty entries are left out."""
    if value is None:
        return []
    if isinstance(value, str):
        return [line for raw in value.splitlines()
                if (line := re.sub(r"^\s*[-*•]\s+", "", raw).strip())]
    entries = value if isinstance(value, (list, tuple)) else [value]
    return [str(e) for e in entries if e is not None and str(e).strip()]


def _problem_with(child: dict) -> list[str]:
    """The labels of the required criteria this child lacks, or states as "n/a" with no reason."""
    missing: list[str] = []
    for key, label in REQUIRED:
        text = _said(child.get(key))
        skipped = _NOT_APPLICABLE.match(text) and not _WITH_A_REASON.match(text)
        if skipped or not _A_WORD.search(text):
            missing.append(label)
    return missing


def refusal(children: list[dict]) -> str:
    """Why the proposed `children` are refused — "" when every one carries every criterion.

    One sentence naming each child and what it lacks, so the card says exactly what to write. THE
    CHILDREN COME FIRST, the rule after them: the places that show it cut a long one at its end."""
    said: list[str] = []
    for i, child in enumerate(children):
        what = child if isinstance(child, dict) else {}
        lacks = _problem_with(what)
        if lacks:
            name = str(what.get("title") or f"child {i + 1}").strip()[:80]
            said.append(f"{name!r} lacks {', '.join(lacks)}")
    if not said:
        return ""
    return ("; ".join(said) + " — every child of a split must carry, each or \"n/a because ...\": "
            "upgrade over existing data, failure paths, real conditions proven by a named test "
            "with the platform actions relied on, and its release note")


def carried(children: list[dict]) -> list[dict]:
    """The children as they are written to the board: each one's four criteria added to its own
    criteria, and what a child leaves undone (`leftovers`) added to the NEXT child's criteria, so
    nothing is a loose follow-up. Nothing is cut: a card that lost the end of a criterion would not
    say so. Asked only for a split that requires these criteria."""
    out: list[dict] = []
    left: list[str] = []
    for i, child in enumerate(children):
        written = dict(child)
        criteria = items(child.get("criteria"))
        for key, label in REQUIRED:
            text = _said(child.get(key))
            if text:
                line = f"{label}: {text}"
                if key == "release_note":
                    # ALWAYS PLANNED AS A READING, of the file it names: a review that reads it met
                    # counts it as proven, never as unverified
                    line = f"{line} {release_note_mark(text)}"
                criteria.append(line)
        _left_over(written, criteria, left, f"part {i}")
        out.append(written)
        left = items(child.get("leftovers"))
    if left and out:  # the last child has no next one: what it leaves stays on its own card
        _left_over(out[-1], out[-1]["criteria"], left, "the parent card")
    return out


def _left_over(child: dict, criteria: list[str], left: list[str], of: str) -> None:
    """Write `criteria` on `child` with what `of` left undone: each a criterion that says whose it
    was, and a build step among them a step of this child, as it was written: it is no criterion."""
    child["criteria"] = [*criteria, *[f"Left over from {of}: {text}" for text in left
                                      if not is_a_build_step(text)]]
    if steps := [text for text in left if is_a_build_step(text)]:
        child["how_to_build"] = [*items(child.get("how_to_build")), *steps]
