"""WHAT THE PLATFORM KNOWS, held against a reply before a person reads it.

SENTENCES A RECORD ANSWERS. A requirement was written with six questions open; the role named
two and asked whether the person agreed it as it stood, and the platform then refused the agreement
over the six. And asked for a design record, the role asked which folder the file should go in, when
every other record of the project is in one the platform reads each turn. And the product owner
said where a card was in the queue, or that nothing awaited approval, from what a conversation had
said earlier, over the board read for the message (`board_claims`). And it said that a person's
approval and questions were with the factory's operators, whose notice held neither.

So the role is told both — how many questions a requirement leaves open and the first of them
(`role.requirement_index`, `open_lines`), and the facts no person is asked for (`Known.rule`) — and
a reply that says otherwise is not said: the role writes it again with the record in front of it,
once, and a second one has that sentence replaced by the platform's
(`engine._held_against_the_record`).

READ IN THE WORDS OF THE REPLY, AND ONLY WHERE THE RECORD SETTLES IT: the recognisers below decide
nothing alone. A question about agreeing is let through when nothing is open, and one about a
folder when nobody knows it. Each misreading costs one more asking of the role, never a wrong
sentence: what the platform says is what it read.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from beeverforge.product.design_records import Home

log = logging.getLogger("beeverforge.product.known")

#: How many requirements with questions open are named one by one in a prompt.
NAMED_OPEN = 5
#: How much of the first open question is quoted in what the role reads.
QUESTION_MAX = 200


# ── the questions a requirement leaves open ────────────────────────────────────────────────────

def open_before_agreeing(req) -> list[str]:
    """The questions that hold the agreement of `req` — `[]` for one that is agreed, dropped or
    superseded, and for one whose document leaves none open."""
    from beeverforge.product.corpus import OBSERVED, PROPOSED, open_questions

    if getattr(req, "status", "") not in (PROPOSED, OBSERVED) \
            or getattr(req, "superseded_by", None) is not None:
        return []
    return open_questions(str(getattr(req, "body", "") or ""))


def _count(n: int) -> str:
    return f"{n} question{'' if n == 1 else 's'} open"


def status_said(status: str, held: int) -> str:
    """A requirement's status as the role reads it, with how many questions hold its agreement."""
    return f"{status}, {_count(held)}" if held else status


def open_lines(corpus) -> list[str]:
    """What the role is told of the requirements whose agreement waits for an answer — `[]` when
    there is none."""
    held = [(r, open_before_agreeing(r)) for r in sorted(corpus.live(), key=lambda r: r.number)]
    held = [(r, questions) for r, questions in held if questions]
    if not held:
        return []
    lines = ["NOT AGREED YET, with questions open — never offer its agreement or ask for it. When "
             "you speak of what is open say how many there are, and ask the first:"]
    for r, questions in held[:NAMED_OPEN]:
        first = " ".join(questions[0].split())[:QUESTION_MAX]
        lines.append(f"- REQ-{r.number:04d} — {_count(len(questions))}; the first: “{first}”")
    if len(held) > NAMED_OPEN:
        lines.append(f"- and {len(held) - NAMED_OPEN} more, by the status in the index")
    return lines


# ── the facts nobody is asked for ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Known:
    """What the platform knows that a draft needs: where a design record goes, and the repository
    of a product that has one — `""` for several, or when it could not be read."""

    home: Home = Home()
    repository: str = ""

    def rule(self) -> str:
        """What a role that answers or writes cards is told, and whoever reviews what it wrote."""
        lines = ["THE PLATFORM KNOWS THESE: never ask the person for one, nor wait for it.",
                 "- who asked for a card: the person who wrote to you — the platform records them.",
                 "- the requirement a card or a decision is of: the one the conversation is about, "
                 "by its number in the index."]
        if self.repository:
            lines.append(f"- where code goes: `{self.repository}`, the only repository of this "
                         f"product.")
        where = self.home.rule()
        return "\n".join(lines + ([f"- {where}"] if where else []))


def of(module) -> Known:
    """What `module` knows, read from the checkouts this turn holds. NEVER RAISES: what could not be
    read is not known, and is then asked for like anything else."""
    from beeverforge.product import module as product_module

    try:
        home = product_module._records_home(module)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("where the design records live could not be read (%s)", str(exc)[:160])
        home = Home()
    try:
        sources = [str(s) for s in module._sources() if str(s or "").strip()]
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log.info("the product's repositories could not be read (%s)", str(exc)[:160])
        sources = []
    return Known(home=home, repository=sources[0] if len(sources) == 1 else "")
