"""What every child of an auto-split must carry in its own criteria (#1148, part c of #1131).

The org's story rule says each part names, in its criteria, each of four things or "n/a because
...": how it upgrades over the previous release's data, its failure paths, the real conditions a
named test proves (with the platform actions it relies on), and its release note. The sizer is asked
for them per child (`sizer.md`), and `_do_split` refuses a proposal whose child lacks one — before
it creates anything, so a refused split leaves nothing half-made to clean up.

Pure functions on the sizer's `children` dicts, so the rule is one place and a test can pin it.
Enforced where the pre-flight says so (`PreflightVerdict.child_criteria_required`, set on every
split verdict): a split that already happened is read exactly as before, and a verdict written
before the flag existed still parses.
"""
from __future__ import annotations

import re

#: `(key in the child's dict, the label its criterion wears on the card)` — in the order they read.
REQUIRED: tuple[tuple[str, str], ...] = (
    ("upgrade", "Upgrade over existing data"),
    ("failure_paths", "Failure paths"),
    ("real_conditions", "Real conditions"),
    ("release_note", "Release note"),
)

#: "n/a because <a reason>" — the only form of "not applicable" that counts. A bare "n/a" is how a
#: criterion is skipped without a thought, and is refused like an absent one.
_NOT_APPLICABLE = re.compile(r"^n/?a\b", re.IGNORECASE)
_WITH_A_REASON = re.compile(r"^n/?a\s+because\s+\S", re.IGNORECASE)

#: The most of one criterion that is kept — a criterion is a sentence or two.
_MAX_CHARS = 600


def _said(value: object) -> str:
    """What the sizer wrote under a key, as one line: a string, or a list of strings joined."""
    if isinstance(value, str):
        parts = [value]
    elif isinstance(value, (list, tuple)):
        parts = [p for p in value if isinstance(p, str)]
    else:
        return ""
    return " ".join(" ".join(parts).split())


def _problem_with(child: dict) -> list[str]:
    """The labels of the required criteria this child lacks, or states as "n/a" with no reason."""
    missing: list[str] = []
    for key, label in REQUIRED:
        text = _said(child.get(key))
        if not text or (_NOT_APPLICABLE.match(text) and not _WITH_A_REASON.match(text)):
            missing.append(label)
    return missing


def refusal(children: list[dict]) -> str:
    """Why the proposed `children` are refused — "" when every one carries every criterion.

    One sentence naming each child and what it lacks, so the card says exactly what to write."""
    said: list[str] = []
    for i, child in enumerate(children):
        what = child if isinstance(child, dict) else {}
        lacks = _problem_with(what)
        if lacks:
            name = str(what.get("title") or f"child {i + 1}").strip()[:80]
            said.append(f"{name!r} lacks {', '.join(lacks)}")
    if not said:
        return ""
    return ("a child of this split must carry, each or \"n/a because ...\": upgrade over existing "
            "data, failure paths, real conditions proven by a named test with the platform "
            "actions relied on, and its release note — " + "; ".join(said))


def carried(children: list[dict]) -> list[dict]:
    """The children as they are written to the board: each one's four criteria added to its own
    criteria, and what a child leaves undone (`leftovers`) added to the NEXT child's criteria, so
    nothing is a loose follow-up. A child without these keys is returned as it came."""
    out: list[dict] = []
    left: list[str] = []
    for i, child in enumerate(children):
        written = dict(child)
        criteria = [str(c) for c in (child.get("criteria") or [])]
        for key, label in REQUIRED:
            text = _said(child.get(key))
            if text:
                criteria.append(f"{label}: {text[:_MAX_CHARS]}")
        criteria += [f"Left over from part {i}: {text}" for text in left]
        if criteria:
            written["criteria"] = criteria
        out.append(written)
        raw = child.get("leftovers")
        items: list[object] = [raw] if isinstance(raw, str) else list(raw or [])
        left = [t[:_MAX_CHARS] for t in items if isinstance(t, str) and t.strip()]
    if left and out:  # the last child has no next one: what it leaves stays on its own card
        out[-1]["criteria"] = [*out[-1].get("criteria", []),
                               *[f"Left undone by this part: {text}" for text in left]]
    return out
