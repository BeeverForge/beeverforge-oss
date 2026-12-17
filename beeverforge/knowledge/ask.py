"""The Tech Lead asks the product role first (ADR-0048 as amended, flow v2 S4) — the pure half.

A question the Tech Lead has about a card goes to the product role, which may answer ONLY from the
product's record: a decision row, a glossary term, a requirement's criterion or a document's
passage. What the record cannot settle goes to the person who asked for the work, once.

Everything here is a decision over data the caller already fetched — no clock, no network, no
tracker, no model: whether an answer stands, how many rounds a requirement has spent, what is
written on the card. `runtime/temporal/asks.py` fetches and calls in here.

THE ACCEPTANCE RULE, and why it is a quotation. The role's answer is kept only when every passage it
quotes between double quotes is found, verbatim (whitespace and case folded), in an entry of the
record the CODE read — and at least one passage is quoted. An answer that quotes nothing is an
opinion; one that quotes a passage the record does not hold is a fabrication, and the grade the role
gives its own confidence is never read (ADR-0048 refutation 3). A role that says the record holds
two different things starts its answer with `CONTRADICTION:`; that is never an answer, it is the
question put to the person, with both passages.

THE BOUNDS are the owner's: one PO round per question, two questions per requirement, then the
person. They are counted from the LEDGER (`po_rounds`), where every round is a closed row, so a
restart of the worker cannot reset them. The ledger is read through the store's recent window
(`memory.store.READ_LAST`): a round that fell out of it, under that many newer rows, is forgotten,
and the question may then go to the role once more. The bound is a bound on spend, not a lock.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

#: One round with the product role per question (a question asked again, in any wording of the same
#: text, goes to the person: `had_its_round`), and at most two questions per requirement before the
#: person is asked everything. Kept together with `gather.QUESTIONS_PER_CARD`, which bounds one
#: comment.
QUESTIONS_PER_REQUIREMENT = 2

#: One chase after two days, as the gather chases (`activities.CARD_QUESTION_CHASE_AFTER_HOURS`).
CHASE_AFTER_HOURS = 48.0

#: What the role starts its answer with when the record says two different things. The protocol's
#: own token, ASCII, never translated — the code reads it back.
CONTRADICTION = "CONTRADICTION:"

#: What triggered the question, as the ledger row carries it.
MATERIAL, UNCLEAR, REQUIREMENT_PARK = "material", "unclear", "requirement"
#: …and a card whose wait the Tech Lead could not decide (#1025): a person decides it.
WAITS = "waits"
#: …and a card a run found needs refinement: the product owner takes it to its requester, and to
#: the product admins when it came back twice (`runtime/endings.py`).
REFINEMENT = "refinement"
TRIGGERS = (MATERIAL, UNCLEAR, REQUIREMENT_PARK, WAITS, REFINEMENT)

#: The kinds of entry of the record a citation can stand on.
DECISION, GLOSSARY, CRITERION, DOCUMENT = "decision", "glossary", "criterion", "document"

#: The keys of the ledger row of a round, and what the round ended with.
CTX_REQUIREMENT, CTX_PO_ROUND, CTX_TRIGGER = "requirement", "po_round", "trigger"
PO_ANSWERED, PO_COULD_NOT, PO_CONTRADICTORY = "po-answered", "po-could-not", "po-contradictory"
#: A question that went straight to the person because its requirement had spent its rounds. The
#: row marks the question as put (so a trigger looked at every hour asks nothing twice) but is no
#: round with the role: `po_rounds` does not count it.
PO_NOT_CONSULTED = "po-not-consulted"

#: The shortest passage that counts as a quotation: shorter, and any two words of the record match.
MIN_QUOTE = 12

#: How much of one document is read for passages, and how many documents, so a context repository
#: of thousands of files costs a bounded read.
MAX_DOCUMENTS = 200
MAX_DOCUMENT_BYTES = 200_000

#: Outcomes of judging an answer.
ACCEPTED, UNVERIFIED, CONTRADICTORY, EMPTY = "accepted", "unverified", "contradictory", "empty"


@dataclass(frozen=True)
class Entry:
    """One thing the record holds: its `kind`, where (`ref`: a REQ, a term, a path) and its text."""

    kind: str
    ref: str
    text: str


@dataclass(frozen=True)
class Citation:
    kind: str
    ref: str
    quote: str


@dataclass(frozen=True)
class Judged:
    outcome: str
    #: the passages found in the record, in the order the answer quoted them
    citations: tuple[Citation, ...] = ()
    #: the passages quoted that the record does not hold
    unverified: tuple[str, ...] = ()
    #: the answer as the role wrote it, whitespace folded
    text: str = ""

    @property
    def accepted(self) -> bool:
        return self.outcome == ACCEPTED


_QUOTED = re.compile(r"[“\"]([^”\"\n]+)[”\"]")
_BLANKS = re.compile(r"\s+")


def fold(text: str) -> str:
    """One spelling of a passage for comparison: whitespace folded, case folded, the table pipes,
    markdown emphasis and quotation marks a register adds around a sentence taken out."""
    plain = re.sub(r"[*_`|>]", " ", text or "").replace("“", '"').replace("”", '"')
    return _BLANKS.sub(" ", plain).strip().casefold()


def quoted(answer: str) -> list[str]:
    """The passages the answer quotes between double quotes, each at least `MIN_QUOTE` long."""
    return [q.strip() for q in _QUOTED.findall(answer or "") if len(q.strip()) >= MIN_QUOTE]


def judge(answer: str, record: Sequence[Entry]) -> Judged:
    """Whether the role's answer stands on the record (the acceptance rule of this module)."""
    said = _BLANKS.sub(" ", answer or "").strip()
    if not said:
        return Judged(EMPTY)
    folded = [(entry, fold(entry.text)) for entry in record]
    found: list[Citation] = []
    missing: list[str] = []
    for passage in quoted(said):
        wanted = fold(passage)
        hit = next((entry for entry, text in folded if wanted and wanted in text), None)
        if hit is None:
            missing.append(passage)
        elif all(c.quote != passage for c in found):
            found.append(Citation(hit.kind, hit.ref, passage))
    if any(line.strip().upper().startswith(CONTRADICTION)
           for line in (answer or "").splitlines()):
        return Judged(CONTRADICTORY, tuple(found), tuple(missing), said)
    if missing or not found:
        return Judged(UNVERIFIED, tuple(found), tuple(missing), said)
    return Judged(ACCEPTED, tuple(found), (), said)


# ── the record, as entries ─────────────────────────────────────────────────────────────────────

def _bullets(body: str) -> list[str]:
    return [line.strip().lstrip("-*0123456789.) ").strip() for line in (body or "").splitlines()
            if re.match(r"\s*(?:[-*]|\d+[.)])\s+\S", line)]


def record_of(corpus, domain, documents: Iterable[tuple[str, str]] = ()) -> list[Entry]:
    """Every entry the product's record holds, from what the product module already loaded:
    the decision rows of each requirement, the bullets of its text (the criteria), the glossary and
    the documents' text (`documents` is `(path, text)` pairs)."""
    from beeverforge.product.corpus import decision_cells

    out: list[Entry] = []
    for req in getattr(corpus, "requirements", None) or ():
        ref = f"REQ-{int(req.number):04d}"
        for _day, decision, _who in decision_cells(req.body or ""):
            if decision:
                out.append(Entry(DECISION, ref, decision))
        for bullet in _bullets(req.body or ""):
            out.append(Entry(CRITERION, ref, bullet))
    for fact in getattr(domain, "facts", None) or ():
        if getattr(fact, "live", True):
            out.append(Entry(GLOSSARY, fact.term, f"{fact.term}: {fact.body}"))
    for path, text in documents:
        out.append(Entry(DOCUMENT, path, text))
    return out


# ── the bounds, counted from the ledger ────────────────────────────────────────────────────────

def requirement_key(requirement: int | None, card: str) -> str:
    """What the questions of a card are counted under: its requirement, else the card itself."""
    if requirement:
        return f"REQ-{int(requirement)}"
    return f"card-{str(card).strip().lstrip('#')}"


def _rounds(rows) -> list:
    from beeverforge.memory.ledger import PO_ROUND
    from beeverforge.memory.ledger import fold as fold_rows

    return [x for x in fold_rows(list(rows or []))
            if x.kind == PO_ROUND and (x.context or {}).get(CTX_PO_ROUND)]


def po_rounds(rows, key: str) -> int:
    """How many questions of `key` have already had their round with the product role."""
    return sum(1 for x in _rounds(rows)
               if (x.context or {}).get(CTX_REQUIREMENT) == key and x.outcome != PO_NOT_CONSULTED)


def had_its_round(rows, card: str, qhash: str) -> bool:
    """Whether this very question, on this card, was already put to the product role."""
    bare = str(card).strip().lstrip("#")
    return any(x.subject == bare and x.about == qhash for x in _rounds(rows))


def goes_to_the_role(rows, *, key: str, card: str, qhash: str) -> bool:
    """Whether a question is put to the product role at all: it has not had its round, and the
    requirement has not spent its questions. Otherwise it goes straight to the person."""
    return (not had_its_round(rows, card, qhash)
            and po_rounds(rows, key) < QUESTIONS_PER_REQUIREMENT)


# ── what is written on the card ────────────────────────────────────────────────────────────────

def quote_line(text: str) -> str:
    """`text` as one blockquote line — the shape the builder's readiness check counts as a quotation
    (`product/readiness.py`: a `>` line of at least twenty characters)."""
    return "> " + _BLANKS.sub(" ", text or "").strip()


def with_section(body: str, heading: str, lines: Sequence[str]) -> str:
    """`body` with a section of blockquote `lines` under `heading` appended, and nothing else
    changed. A section already carrying a line is not given it twice, so a retried write adds
    nothing."""
    fresh = [quote_line(line) for line in lines if line and quote_line(line) not in (body or "")]
    if not fresh:
        return body
    base = (body or "").rstrip("\n")
    if f"## {heading}" in base:
        return f"{base}\n" + "\n".join(fresh) + "\n"
    return f"{base}\n\n## {heading}\n\n" + "\n".join(fresh) + "\n"
