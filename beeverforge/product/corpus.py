"""The requirements themselves — parsed, indexed, and checked for the ways a corpus rots.

ADR-0019 names the failure mode of this whole design: if execution outcomes stop reaching the
documents, the repository becomes a wish-list describing a product nobody built, contradicting the
code with total confidence. That failure is silent by nature — nothing crashes, a file simply stops
being true — so it has to be *detected* rather than waited for. This module is that detector, and
the reason it exists before the agent that writes into the corpus does.

TWO RULES THROUGHOUT

1. **Parsing never raises.** A malformed requirement is a finding, not a crash. A single bad file
   must not make the whole corpus unreadable — that would take the product role offline over one
   typo, which is a far worse outcome than one requirement being flagged.
2. **Every finding names the file.** A validator that reports "3 problems" without saying where is
   a validator nobody runs twice.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel, Field

from beeverforge.product.template import (
    EMPTY,
    TEMPLATE_FILE,
    RequirementTemplate,
    load_template,
)

#: `0001-slug.md` — the number is the identity, and it comes from the FILENAME rather than the
#: heading so that two files can never claim the same id while looking different on disk.
_FILE_RE = re.compile(r"^(?P<num>\d{4})-(?P<slug>[a-z0-9][a-z0-9-]*)\.md$")

#: `# REQ-0001 — title`. THE TITLE RUNS TO THE END OF ITS LINE and the caller strips it (#76): a
#: lazy `.+?` closed by `\s*$` tried every end on the line and scanned the rest of it from each, so
#: a title followed by n spaces cost n² steps. Every group that closed so below is read this way.
_TITLE_RE = re.compile(r"^#\s+REQ-(?P<num>\d{4})\s*[—–-]\s*(?P<title>[^\n]+)", re.MULTILINE)

#: `- **Status:** accepted` — tolerant of the bold markers being dropped, because a human editing
#: a markdown file by hand should not lose a requirement's status to a missing asterisk.
def _field_re(name: str) -> re.Pattern[str]:
    # THE NAME ENDS WHERE THE LABEL ENDS (#1001): at a colon, or at the bold marker that closes it.
    # It used to end nowhere, so `- **Date of go-live:** 2027-03-01` above `- **Date:**` was read as
    # the date "of go-live:** 2027-03-01" — the first line that BEGAN with the word won. A label
    # with no colon and no bold is no label.
    # NO GAP CROSSES A LINE BREAK (#76): `[ \t]`, not `\s`. Under MULTILINE `^\s*` ate every blank
    # line after the one it began on, then backtracked, so a requirement's read was quadratic in
    # its blank lines; and an empty `- **Status:**` read the NEXT line as its value. The value runs
    # to the end of its line, trailing space included, and every caller strips it: `.*?[ \t]*$`
    # tried every end and scanned the rest of the line from each, n² steps on n spaces.
    return re.compile(rf"^[ \t]*[-*][ \t]*\**{re.escape(name)}(?:\**[ \t]*:|\*\*)\**[ \t]*"
                      r"(?P<value>[^\n]*)", re.MULTILINE | re.IGNORECASE)


#: THE status-line pattern — one regex for reading AND rewriting. The writers in `authoring.py`
#: (`_set_status_accepted`, `_mark_superseded`) locate the line with this exact object: each once
#: carried its own stricter pattern, so a file this parser read perfectly well was one the writers
#: silently failed to flip — and an accept was answered "já estava acordado" over a requirement
#: still `proposed`. Sharing the object, not a copy, is what makes that drift impossible.
_STATUS_RE = _field_re("Status")
_ASKED_RE = _field_re("Asked by")
_DATE_RE = _field_re("Date")
_SUPERSEDES_RE = _field_re("Supersedes")
#: The two lines only a reverse-engineering pass writes (`brownfield.render_candidate`). ANCHORED
#: ON THE BULLET like every field above, which is what keeps the baseline document's own
#: `### Evidence: tested` headings from being read as a requirement's evidence.
#:
#: AND SEARCHED IN THE HEADER ALONE (`_header`), unlike the four above. Those are in every file's
#: header, so a search finds them there first; these two are in a reading's header and in no
#: request's, so on a request the search went on into the body and took the first bullet that began
#: with the word — "- Evidence of payment is not checked here", under Out of scope, was read as
#: `evidence == "of"`, and accepting what a person asked for filed nothing (#182).
_EVIDENCE_RE = _field_re("Evidence")
_OBSERVED_AT_RE = _field_re("Observed at commit")
#: `- **Dropped by:** ana on 2026-12-01 — the client left`, the line `authoring._set_status_dropped`
#: writes under the status. The reason is optional and follows an em dash; anything that is not
#: this shape reads as empty fields, never an error.
_DROPPED_BY_RE = _field_re("Dropped by")
#: `- **Left without a requirement:** REQ-0001 by ana on 2026-12-01`, on a dropped text that had
#: replaced that one, when whoever dropped it decided nothing covers it
_LEFT_RE = _field_re("Left without a requirement")
#: `by` STARTS AND ENDS ON A NON-SPACE: `.+?` before `\s+on` was quadratic on a long run of spaces.
_DROPPED_VALUE_RE = re.compile(r"^(?P<by>\S(?:.*?\S)?)\s+on\s+(?P<day>\d{4}-\d{2}-\d{2})"
                               r"(?:\s+—\s*(?P<reason>.*))?$")

#: The first section heading. Everything above it is where a requirement states its own fields —
#: the writers', the template's and a hand-edited file's alike — and everything below is its text.
_FIRST_SECTION_RE = re.compile(r"^#{2,}\s", re.MULTILINE)
_HEADING_RE = re.compile(r"^##\s+([^\n]+)", re.MULTILINE)  # stripped by the caller (#76)

#: the number in `superseded-by 0007`
_SUPERSEDED_BY_RE = re.compile(r"superseded[-\s]?by\s*:?\s*(?:REQ-)?(\d{4})", re.IGNORECASE)
#: `superseded-by 0002 (was accepted)` — what `authoring._mark_superseded` stamps on a retired text
#: a person had agreed (#488), so the agreement is not erased by the write that retires it.
_WAS_ACCEPTED_RE = re.compile(r"\(\s*was\s+accepted\s*\)", re.IGNORECASE)

#: `observed` is NOT a weaker `proposed`, and the difference is the whole reason it exists.
#:
#: `proposed` means a PERSON asked for this. `observed` means the code currently behaves this way
#: and somebody reverse-engineered it — nobody has said it is intended. Collapsing the two would
#: freeze bugs into promises: once a behaviour is an accepted requirement the factory DEFENDS it,
#: so a future fix reads as a violation. Anything reverse-engineered therefore lands as `observed`
#: and stays there until a human confirms it, which is the only event that turns behaviour into a
#: commitment.
PROPOSED, ACCEPTED, SUPERSEDED = "proposed", "accepted", "superseded"
OBSERVED = "observed"

#: The writers' word for provenance nobody supplied — `- **Asked by:** unrecorded`. ONE SPELLING,
#: written by both requirement writers (`authoring.render_requirement`,
#: `brownfield.render_candidate`) and read back by everything that asks whose a requirement is:
#: the acceptance writer fills it, the second-yes gate defers to nobody over it. It used to be one
#: spelling per writer — brownfield's was "nobody — reverse-engineered from the code" — and a gate
#: that enumerated the spellings it had seen refused every brownfield requirement to everybody
#: (#70, found in review): the list was asserted against itself, never against the writers.
UNRECORDED = "unrecorded"

#: How strongly a reverse-engineered behaviour is evidenced, strongest first. DEFINED HERE, where
#: the reader is, and imported by the writer (`brownfield.py`): the tiers used to live beside the
#: writer alone, which is how the reader came to have a field for them and no way to check one.
EVIDENCE_ASKED, EVIDENCE_TESTED, EVIDENCE_CODE = "asked", "tested", "code"
EVIDENCE_TIERS = (EVIDENCE_ASKED, EVIDENCE_TESTED, EVIDENCE_CODE)


def requester_identity(asked_by: str) -> str:
    """The identity a requirement's `Asked by:` names, bare — or "" when it names nobody the
    factory could compare an actor against.

    Nobody is: nothing; the placeholder; or PROSE — anything that is not a single token
    ("nobody — reverse-engineered from the code", "não registrado", whatever sentence a writer
    invents next, in any language). Decided by SHAPE rather than by a list of phrases, because a
    list is only ever as long as the phrases its author had seen. A bare name IS somebody:
    `admins: [ana]` is how a panel identity is spelled, and `ana` asked."""
    who = (asked_by or "").strip().strip("<@>").strip()
    if not who or who.lower() == UNRECORDED or any(ch.isspace() for ch in who):
        return ""
    return who

#: Abandoned — decided against, with nothing taking its place. A SEPARATE STATUS FROM `superseded`,
#: and the distinction is the record's honesty rather than taxonomy: `superseded-by NNNN` says "read
#: that one instead", so using it for a requirement nobody replaced would point the reader at a
#: document that does not exist, and `_cross_check`'s own dangling-pointer rule would (rightly)
#: call it an error.
#:
#: This status exists because the product owner asked the obvious product question the platform had
#: no answer to: *"something that will no longer be done — isn't that very common in a conversation
#: with a PO?"* It is, and until now the only way to retire anything was to WRITE SOMETHING ELSE,
#: which is the exact opposite of what "we are not doing this" means.
DROPPED = "dropped"
_KNOWN_STATUS = {PROPOSED, ACCEPTED, SUPERSEDED, OBSERVED, DROPPED}

#: The acts a person has on a requirement, by their NAMES IN THE ACTION CATALOGUE — the names a
#: front end sends to `POST /api/v1/actions/{name}`.
ACT_ACCEPT, ACT_DROP, ACT_BREAK_DOWN = "product_accept", "product_drop", "product_break_down"


class StatusRule(NamedTuple):
    """What one requirement status means, and what a person may do to a requirement in it."""

    status: str
    #: what the status says about the requirement, as a clause: "<status> — <meaning>."
    meaning: str
    #: what it allows, in words — read after "Allows:"
    allows: str
    #: the acts it allows, by catalogue name
    acts: tuple[str, ...]


#: WHAT EACH STATUS MEANS AND ALLOWS (#488, #1335) — ONE TABLE, in the order a list is read: a
#: front end draws a row's buttons and the legend under the list from it, so the two cannot
#: disagree, and so it need not copy it. It was written in `panel.html` alone; the server said none
#: of it, and a front end that could not read it offered every act on every row.
#:
#: AN ALLOW-LIST, held to the acts by `tests/test_the_requirement_statuses_say_what_the_acts_do.py`:
#: an act is listed for a status exactly when that act takes effect on a requirement in it —
#: `product_accept` flips `proposed` and `observed` (an accepted one is already agreed, a
#: superseded or dropped one is refused), `product_drop` takes back any status still in force,
#: `accepted` included, and `product_break_down` files work for a promise alone.
STATUS_RULES: tuple[StatusRule, ...] = (
    StatusRule(PROPOSED, "a person asked for it and nobody has agreed it yet",
               "Accept or Drop", (ACT_ACCEPT, ACT_DROP)),
    StatusRule(OBSERVED, "read off the code; nobody has confirmed it",
               "Accept or Drop", (ACT_ACCEPT, ACT_DROP)),
    StatusRule(ACCEPTED, "agreed by a person: the promise the factory defends",
               "Break down… to file its work, or Drop to take the promise back",
               (ACT_BREAK_DOWN, ACT_DROP)),
    StatusRule(SUPERSEDED, "a newer text replaced it",
               "nothing — read the text that replaced it", ()),
    StatusRule(DROPPED, "decided against, and nothing replaces it", "nothing", ()),
)


def status_words() -> list[dict]:
    """`STATUS_RULES` as `GET /api/v1/vocabulary` answers it: `requirement_statuses`."""
    return [{"status": r.status, "meaning": r.meaning, "allows": r.allows, "acts": list(r.acts)}
            for r in STATUS_RULES]

#: the scaffold shipped with a new documentation repo. It is not a requirement and must never be
#: counted as one, or every corpus starts life with a permanently unfinished entry.
TEMPLATE_NUMBER = 0


class Finding(BaseModel):
    """One problem with the corpus. `level` is `error` (this requirement cannot be trusted) or
    `warn` (it can, but something is decaying)."""

    level: str
    code: str
    path: str
    message: str


class Requirement(BaseModel):
    number: int
    slug: str
    path: str
    title: str = ""
    status: str = PROPOSED
    superseded_by: int | None = None
    #: who dropped it, the day, and why — the `- **Dropped by:**` line a drop writes. "" for a
    #: requirement that was not dropped, or whose file carries no such line.
    dropped_by: str = ""
    dropped_on: str = ""
    dropped_reason: str = ""
    #: whether this superseded text had been AGREED when it was retired — the `(was accepted)`
    #: suffix of its status line (#488). Never a promise of its own: `carried_agreements` credits
    #: it to the live revision that replaced it, for what the head says beside its promise count,
    #: and nothing else.
    was_accepted: bool = False
    asked_by: str = ""
    date: str = ""
    #: who accepted it, the day, and the revision of its file that was accepted — read from the
    #: core's acceptance record when one exists, "" when the file alone was parsed.
    accepted_by: str = ""
    accepted_on: str = ""
    accepted_revision: str = ""
    supersedes: list[int] = Field(default_factory=list)
    #: what this dropped text had replaced and was left uncovered on purpose
    left_without: list[int] = Field(default_factory=list)
    #: source repos / areas the requirement says it affects, verbatim — never resolved here. A
    #: citation that no longer resolves is a flag for a human to review the requirement, never an
    #: error and never silently repaired (ADR-0019: requirement↔code drift cannot be checksummed).
    affects: list[str] = Field(default_factory=list)
    #: whether the file records anything under "Decisions taken during execution" — the write-back
    #: loop, and the single measurable signal that the corpus is still alive
    has_decisions: bool = False
    body: str = ""
    #: the product's own header fields (`requirements/template.yaml`, ADR-0058), by name, as
    #: written — `""` for a field the file does not carry. Empty when the product has no template.
    fields: dict[str, str] = Field(default_factory=dict)
    #: the product's own sections, by name, with their text — only those the file carries
    sections: dict[str, str] = Field(default_factory=dict)

    #: how strongly the behaviour is evidenced, for a reverse-engineered entry: `asked` (a human
    #: asked for it in an issue or PR — real provenance), `tested` (a test asserts it, so somebody
    #: made it a promise on purpose), `code` (the code does it, with nothing asserting it — the
    #: most likely to be accidental). Empty for an authored requirement, which needs no tier.
    #:
    #: DECLARED FOR A YEAR AND NEVER SET (#182). `parse_requirement` built the model without it, so
    #: on `1512d0a` a file the baseline wrote with `Evidence: tested` read back as `""` and nothing
    #: downstream could tell a reading of the code from a request — which is how accepting one
    #: came to ask the role to invent work for behaviour that is already built.
    evidence: str = ""
    #: the commit of the SOURCE the behaviour was read at — `Observed at commit:`, written by the
    #: baseline and until #182 read by nothing. It stays in the file through the acceptance, so an
    #: accepted reading records which code it was confirmed against. "" when nobody recorded one.
    observed_at: str = ""
    #: whether the header carries EITHER of those two lines at all, whatever it says. Not the same
    #: as either value: the survey's commit is the model's own answer, so a baseline can write
    #: `Observed at commit: unrecorded`, which is no commit and is still the file saying where it
    #: came from. With the Evidence line tidied away, that line was the entry's only provenance and
    #: it read as none — so accepting it broke built behaviour into cards (#182).
    provenance_line: bool = False

    @property
    def is_promise(self) -> bool:
        """Whether the factory should DEFEND this. Only an accepted requirement is a commitment;
        an observed one is a reading of the code that nobody has confirmed."""
        return self.status == ACCEPTED

    @property
    def came_from_the_code(self) -> bool:
        """Whether this entry was READ OFF THE CODE rather than asked for — it describes something
        the system already does, so there is nothing to build from it (#182).

        ABOUT WHERE THE TEXT CAME FROM, NOT ABOUT ITS STATUS, and that is the point: `observed`
        stops being the status at the moment a person confirms the entry, which is exactly the
        moment the question matters. The two provenance lines survive the flip, so the answer is
        the same before the acceptance and after it.

        EITHER LINE IS ENOUGH, AND IT IS THE LINE THAT COUNTS, NOT ITS VALUE. A person tidying the
        header who deletes one of them has not made the behaviour unbuilt, and the one left may be
        the `unrecorded` placeholder (`provenance_line`). Deleting BOTH is the file's own way of
        saying "this is a request now": the entry then reads as authored everywhere, and accepting
        it files work like any other. Only the HEADER's lines count: the same words in the body are
        the text, and a request that mentions evidence is still a request.
        What this cannot see is a body edited into something the code does not do while the lines
        stay — nothing in the file says so, and the honest way through is a person asking for the
        breakdown, which `break_down(asked_for=True)` always performs."""
        return bool(self.evidence or self.observed_at or self.provenance_line)

    @property
    def is_live(self) -> bool:
        """Whether this requirement still describes what the product should do. Superseded and
        dropped ones are kept deliberately — the history of what was decided and then reversed is
        what stops the same question being asked a third time — but they must never be handed to an
        agent as current truth.

        The two dead states are one predicate here and two facts everywhere else: `superseded`
        sends the reader to a replacement, `dropped` says there is none."""
        return self.status not in (SUPERSEDED, DROPPED)


class Corpus(BaseModel):
    """Every requirement in a documentation repo, plus what is wrong with it."""

    requirements: list[Requirement] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    #: the product's own template, when it has one that could be used (ADR-0058)
    template: RequirementTemplate | None = None

    def by_number(self, number: int) -> Requirement | None:
        return next((r for r in self.requirements if r.number == number), None)

    def live(self) -> list[Requirement]:
        return [r for r in self.requirements if r.is_live]

    def left_behind(self, number: int, *, restoring: bool = False) -> list[Requirement]:
        """What REQ-`number` had replaced and dropping it still has to settle: what points at it,
        but for what it already records as left without a requirement (#1306). `restoring` counts
        those too: who left one without a requirement may still put it back in force."""
        dropped = None if restoring else self.by_number(number)
        settled = dropped.left_without if dropped else []
        return [r for r in self.requirements
                if r.superseded_by == number and r.number not in settled]

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    def observed(self) -> list[Requirement]:
        """Reverse-engineered readings awaiting confirmation."""
        return [r for r in self.requirements if r.status == OBSERVED]

    def promises(self) -> list[Requirement]:
        return [r for r in self.requirements if r.is_promise]

    def carried_agreements(self) -> list[Requirement]:
        """The live requirements that carry an agreement a person gave to a text they replaced
        (#488): the end of the supersession chain from each superseded, was-accepted requirement,
        when that end is live and not itself a promise — each counted once.

        WHAT THE HEAD SAYS BESIDE ITS PROMISE COUNT, AND NOTHING ELSE. A person agreed REQ-A
        today, a renumbered draft REQ-B superseded it, and the head read "0 counting as a promise"
        with no word of the agreement. The credit is never added to the promises and never makes
        the draft defendable: `promises()`, `is_promise` and every card read stay as they were
        (ADR-0019, ADR-0047). A chain that ends at an accepted text, a dropped one, a missing one
        or a cycle carries nothing."""
        carried: dict[int, Requirement] = {}
        for r in self.requirements:
            if r.status != SUPERSEDED or not r.was_accepted:
                continue
            end = self._chain_end(r)
            if end is not None and end.is_live and not end.is_promise:
                carried[end.number] = end
        return [carried[n] for n in sorted(carried)]

    def _chain_end(self, start: Requirement) -> Requirement | None:
        """The text at the end of `start`'s supersession chain, or None for a broken or cyclic
        one."""
        seen = {start.number}
        current = start
        while current.superseded_by is not None:
            nxt = self.by_number(current.superseded_by)
            if nxt is None or nxt.number in seen:
                return None
            seen.add(nxt.number)
            current = nxt
        return current

    def summary(self) -> str:
        """Counted so that "we have 40 requirements" cannot quietly mean "40 readings of the code
        and no decisions" — the distinction the `observed` status exists to preserve."""
        obs = len(self.observed())
        parts = [f"{len(self.requirements)} requirements",
                 f"{len(self.promises())} accepted"]
        if obs:
            parts.append(f"{obs} observed (unconfirmed)")
        return (f"{', '.join(parts)} — {len(self.errors)} errors, "
                f"{len(self.findings) - len(self.errors)} warnings")


def _status_of(text: str, path: str) -> tuple[str, int | None, list[Finding]]:
    """The status, plus the requirement that replaced it. Unknown text does NOT become `accepted`:
    an unreadable status must never promote a draft into something the factory will build."""
    m = _STATUS_RE.search(text)
    raw = (m.group("value") if m else "").strip()
    # strip a trailing markdown comment, which the template uses to list the allowed values
    raw = _without_comments(raw).strip().lower()
    if not raw:
        return PROPOSED, None, [Finding(
            level="warn", code="status-missing", path=path,
            message="no `Status:` line; treated as `proposed` (never as accepted — an unreadable "
                    "status must not promote a draft into something the factory will build)")]
    sup = _SUPERSEDED_BY_RE.search(raw)
    if sup:
        return SUPERSEDED, int(sup.group(1)), []
    if raw.startswith(SUPERSEDED):
        return SUPERSEDED, None, [Finding(
            level="error", code="superseded-without-target", path=path,
            message="status is `superseded` but names no replacement; write "
                    "`superseded-by NNNN` so the reader can follow the decision")]
    word = raw.split()[0]
    if word in _KNOWN_STATUS:
        return word, None, []
    return PROPOSED, None, [Finding(
        level="error", code="status-unknown", path=path,
        message=f"unknown status {raw!r}; expected `proposed`, `accepted`, `dropped` or "
                f"`superseded-by NNNN`. Treated as `proposed`.")]


def _dropped_by_of(head: str) -> tuple[str, str, str]:
    """`(who, day, reason)` from the `Dropped by:` line, or three empty strings when the file has
    none or an odd one. It never raises: a history line must not cost a requirement its row."""
    m = _DROPPED_BY_RE.search(head)
    d = _DROPPED_VALUE_RE.match(m.group("value").strip()) if m else None
    if not d:
        return "", "", ""
    return d.group("by").strip(), d.group("day"), (d.group("reason") or "").strip()


def _left_of(head: str) -> list[int]:
    m = _LEFT_RE.search(head)
    named = m.group("value").split(" by ")[0] if m else ""      # the date after it is no number
    return [int(n) for n in re.findall(r"REQ-(\d{4})", named)]


def _was_accepted(status: str, text: str) -> bool:
    """Whether a superseded text's status line carries the `(was accepted)` stamp of a retired
    agreement (#488)."""
    if status != SUPERSEDED:
        return False
    m = _STATUS_RE.search(text)
    return bool(m and _WAS_ACCEPTED_RE.search(m.group("value")))


def _numbers(value: str) -> list[int]:
    return [int(n) for n in re.findall(r"\b(\d{4})\b", value or "")]


#: the one backslash the writer put before a line that would have opened a heading
#: (`authoring._as_text`)
_ESCAPED_HEADING = re.compile(r"^([ \t]*)\\(?=\\*#+(?:\s|$))", re.MULTILINE)


def as_written(section: str) -> str:
    """A section's text as its writer was given it: the heading escape, and nothing else, taken off
    (#241). A file written before the second escape existed reads the same way."""
    return _ESCAPED_HEADING.sub(r"\1", section)


def _section(text: str, heading: str) -> str:
    """The body of one `## Heading` section, or "" — used to read the parts of a requirement whose
    presence is itself information."""
    m = re.search(rf"^##\s+{re.escape(heading)}\s*$(?P<body>.*?)(?=^##\s|\Z)",
                  text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return (m.group("body") if m else "").strip()


def _bullets(block: str) -> list[str]:
    out = []
    for line in block.splitlines():
        s = line.strip()
        if s.startswith(("-", "*")) and len(s) > 2:
            item = s[1:].strip().strip("`")
            if item and not item.startswith("["):  # skip checkbox criteria
                out.append(item)
    return out


#: `acceptances` not passed at all: the file is parsed as it always was, its status line read.
#: A mapping passed instead (even empty) means the core's records are the source: the file's line
#: is compared with them and never trusted on its own.
_FROM_FILE = object()


def _record_agrees(status: str, superseded_by: int | None, file_status: str,
                   file_superseded_by: int | None) -> bool:
    if status != file_status:
        return False
    return (status != SUPERSEDED or superseded_by is None
            or file_superseded_by == superseded_by)


def _disagreement(status: str, superseded_by: int | None, file_status: str,
                  file_superseded_by: int | None) -> str:
    def said(which: str, target: int | None) -> str:
        return f"{which} {target:04d}" if which == SUPERSEDED and target else which

    return (f"the file's status says `{said(file_status, file_superseded_by)}` but the core's "
            f"record says `{said(status, superseded_by)}`; the record is trusted and the file's "
            f"line is reported")


def parse_requirement(
    path: Path, text: str, template: RequirementTemplate | None = None, *,
    acceptances: Mapping[int, object] | None | object = _FROM_FILE,
) -> tuple[Requirement | None, list[Finding]]:
    """One requirement file. Returns `(None, findings)` only when the FILENAME is unusable — the
    number is the identity, so without it there is nothing to record the problem against.

    With the product's `template` (ADR-0058), the file's own fields and sections are read as well,
    and what it does not meet is a `warn` finding — never an error: a requirement that predates the
    template is still a requirement.

    With `acceptances` (the core's records by number), the status comes from the record, and a
    file status line that disagrees is reported. Without it, the parser reads the file alone as it
    always did."""
    name = path.name
    fm = _FILE_RE.match(name)
    if not fm:
        return None, [Finding(
            level="error", code="filename", path=name,
            message="expected `NNNN-slug.md` (lowercase slug). The number is the requirement's "
                    "identity and is read from the filename, so two files can never claim the "
                    "same id while looking different on disk.")]

    number, slug = int(fm.group("num")), fm.group("slug")
    findings: list[Finding] = []

    tm = _TITLE_RE.search(text)
    title = tm.group("title").strip() if tm else ""
    if not tm:
        findings.append(Finding(level="warn", code="title-missing", path=name,
                                message="no `# REQ-NNNN — title` heading"))
    elif int(tm.group("num")) != number:
        findings.append(Finding(
            level="error", code="number-mismatch", path=name,
            message=f"the heading says REQ-{tm.group('num')} but the filename says "
                    f"{number:04d}; the filename wins, and one of the two is a copy-paste"))

    file_status, file_superseded_by, status_findings = _status_of(text, name)
    findings += status_findings
    record_aware = acceptances is not _FROM_FILE
    record = (acceptances or {}).get(number) if record_aware else None
    accepted_by = accepted_on = accepted_revision = ""
    if record_aware and record is not None:
        status = str(getattr(record, "status", "") or "")
        if status not in _KNOWN_STATUS:
            status = PROPOSED
        superseded_by = (getattr(record, "superseded_by", None)
                         if status == SUPERSEDED else None)
        was_accepted = (bool(getattr(record, "was_accepted", False))
                        if status == SUPERSEDED else False)
        if status == ACCEPTED:
            accepted_by = str(getattr(record, "by", "") or "")
            accepted_on = str(getattr(record, "on", "") or "")
            accepted_revision = str(getattr(record, "revision", "") or "")
        if not _record_agrees(status, superseded_by, file_status, file_superseded_by):
            findings.append(Finding(
                level="error", code="status-disagrees-with-record", path=name,
                message=_disagreement(status, superseded_by, file_status, file_superseded_by)))
    elif record_aware:
        status, superseded_by = file_status, file_superseded_by
        was_accepted = False
        if file_status == ACCEPTED:
            status, superseded_by = PROPOSED, None
            findings.append(Finding(
                level="error", code="status-disagrees-with-record", path=name,
                message="the file says `accepted`, but the core holds no acceptance record for "
                        "it; the file's line is not trusted and it reads as `proposed`"))
    else:
        status, superseded_by = file_status, file_superseded_by
        was_accepted = _was_accepted(status, text)

    asked = _ASKED_RE.search(text)
    date = _DATE_RE.search(text)
    supersedes = _SUPERSEDES_RE.search(text)
    head = _header(text)
    evidence, evidence_findings = _evidence_of(head, name)
    findings += evidence_findings
    observed_at = _OBSERVED_AT_RE.search(head)
    dropped_by, dropped_on, dropped_reason = _dropped_by_of(head)

    req = Requirement(
        number=number, slug=slug, path=name, title=title, status=status,
        superseded_by=superseded_by,
        dropped_by=dropped_by, dropped_on=dropped_on, dropped_reason=dropped_reason,
        was_accepted=was_accepted,
        asked_by=_clean(asked.group("value") if asked else ""),
        date=_clean(date.group("value") if date else ""),
        accepted_by=accepted_by, accepted_on=accepted_on, accepted_revision=accepted_revision,
        supersedes=_numbers(supersedes.group("value") if supersedes else ""),
        left_without=_left_of(head),
        affects=_bullets(_section(text, "Affects")),
        has_decisions=bool(_decision_rows(text)),
        body=text,
        evidence=evidence,
        observed_at=_recorded(observed_at.group("value") if observed_at else ""),
        provenance_line=bool(observed_at or _EVIDENCE_RE.search(head)),
    )
    if template is not None:
        for f in template.fields:
            m = _field_re(f.name).search(head)
            req.fields[f.name] = _clean(m.group("value") if m else "")
            if req.fields[f.name] == EMPTY:
                req.fields[f.name] = ""
        for sec in template.sections:
            if (body := _section(text, sec.name)):
                req.sections[sec.name] = as_written(body)
        present = {m.group(1).strip().lower() for m in _HEADING_RE.finditer(text)}
        for code, sentence in template.problems_of(req.fields, present):
            findings.append(Finding(level="warn", code=code, path=name, message=sentence))

    # Provenance is not decoration: a requirement nobody can trace back to a person and a date is
    # one nobody can question later. Only warn — a requirement without it is still a requirement.
    if status == ACCEPTED and not req.asked_by:
        findings.append(Finding(level="warn", code="no-asker", path=name,
                                message="accepted, but records no `Asked by:` — the trace back to "
                                        "whoever wanted it is gone"))
    if status == ACCEPTED and not req.date:
        findings.append(Finding(level="warn", code="no-date", path=name,
                                message="accepted, but records no `Date:`"))
    return req, findings


def _without_comments(text: str) -> str:
    """`text` with each `<!-- … -->` that opens and closes on one line removed — what
    `re.sub(r"<!--.*?-->", "", text)` did, in one left-to-right scan (#76). The pattern searched
    for a close from every `<!--` to the end of the line, so a value of n openings cost n² steps."""
    out: list[str] = []
    at = 0
    eol = -1
    while (start := text.find("<!--", at)) != -1:
        if eol < start:
            eol = text.find("\n", start)
            eol = len(text) if eol == -1 else eol
        end = text.find("-->", start + 4, eol)
        if end == -1:
            # no close on this line, so none for any later opening on it either
            out.append(text[at:eol])
            at = eol
            continue
        out.append(text[at:start])
        at = end + 3
    out.append(text[at:])
    return "".join(out)


def _clean(value: str) -> str:
    return _without_comments(value or "").strip().strip("<>").strip()


def _header(text: str) -> str:
    """The part of a requirement above its first section heading — where it states its own fields.
    The whole text when it has no section at all, which is how a file with no sections was read
    before."""
    first = _FIRST_SECTION_RE.search(text)
    return text[:first.start()] if first else text


def _recorded(value: str) -> str:
    """A field's value with its code ticks off — or "" for the writers' placeholder, so
    `unrecorded` is read as the absence it stands for and never as a commit called that."""
    text = _clean(value).strip("`").strip()
    return "" if text.lower() == UNRECORDED else text


def _evidence_of(text: str, path: str) -> tuple[str, list[Finding]]:
    """The tier on an `Evidence:` line — its first word, because the writer follows it with the
    tier's note (`tested — a test asserts this, …`).

    A WORD THIS BUILD DOES NOT KNOW IS KEPT, WITH A FINDING, NEVER DROPPED. The line's presence is
    the information: somebody recorded that this behaviour was read off the code. Dropping an
    unrecognised tier would turn the entry into an authored requirement, and accepting it would
    then ask the role to build what is built — the expensive direction, and silent. Keeping it
    files nothing and says so, which a person can see and undo."""
    found = _EVIDENCE_RE.search(text)
    raw = _recorded(found.group("value") if found else "")
    tier = re.split(r"[\s—–:,;(-]", raw, maxsplit=1)[0].lower() if raw else ""
    if not tier or tier in EVIDENCE_TIERS:
        return tier, []
    return tier, [Finding(
        level="warn", code="evidence-unknown", path=path,
        message=f"unknown evidence tier {tier!r}; expected one of "
                f"{', '.join(f'`{t}`' for t in EVIDENCE_TIERS)}. The entry is still read as "
                f"reverse-engineered from the code — delete the line if a person asked for this.")]


#: The heading of the decision register, WRITTEN ONCE. The renderer creates this section, this
#: module reads it, `_cross_check` complains when an agreed requirement has nothing in it, and
#: `authoring.record_decision` appends to it. Four places agreeing on a string by having all been
#: typed the same way is three chances for the fourth to drift — and the one that drifts is the
#: WRITER, whose rows then land in a section nothing reads while the file looks correct.
DECISIONS_HEADING = "Decisions taken during execution"

#: THE TWO FORMS OF A QUESTION, WRITTEN ONCE for the same reason as the register's heading: the
#: renderer writes the first, `authoring.settle_questions` moves a question from it to the second
#: when a decision answers it, and the readers below are the only ones that say what is open. A
#: question is OPEN while it is a bullet under `## Open questions`; once answered it is a bullet
#: under `## Answered questions`, with a pointer to the decision register.
OPEN_QUESTIONS_HEADING = "Open questions"
ANSWERED_QUESTIONS_HEADING = "Answered questions"


def open_questions(text: str) -> list[str]:
    """The questions a requirement's document still leaves open."""
    return _bullets(_section(text, OPEN_QUESTIONS_HEADING))


def answered_questions(text: str) -> list[str]:
    """The questions a decision answered, each as the document wrote it: the question and the
    pointer to the register."""
    return _bullets(_section(text, ANSWERED_QUESTIONS_HEADING))


def find_decisions_table(text: str) -> tuple[int, int] | None:
    """`(start, end)` of the decision table's byte range inside `text`, or None.

    THE WRITER'S HALF OF THE READER BELOW, and it is here rather than in `authoring` so the two
    cannot disagree about what the table is. A writer with its own idea of where the section ends
    appends rows outside it: `has_decisions` stays False, `no-write-back` keeps firing, and the
    client is looking at a decision the corpus swears was never recorded.
    """
    m = re.search(rf"^##\s+{re.escape(DECISIONS_HEADING)}\s*$(?P<body>.*?)(?=^##\s|\Z)",
                  text, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return (m.start("body"), m.end("body")) if m else None


def _decision_rows(text: str) -> list[str]:
    """Rows written back under "Decisions taken during execution" — the write-back loop. The
    template's header and separator rows are not decisions."""
    block = _section(text, DECISIONS_HEADING)
    rows = []
    for line in block.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not any(cells):
            continue
        joined = " ".join(cells).lower()
        if set(joined) <= set("-: ") or joined.startswith("date "):
            continue  # separator / header
        rows.append(s)
    return rows


#: A cell boundary in a register row: a `|` the writer did not escape (`authoring._cell`).
_CELL_BOUNDARY = re.compile(r"(?<!\\)\|")


def decision_cells(text: str) -> list[tuple[str, str, str]]:
    """Every row of the decision register as its three cells — `(day, decision, who decided and
    where)` — with the writer's escapes undone, so a decision that holds a `|` reads back as the
    sentence it was. THE READER'S HALF of `authoring.add_decision_row`, built on the rows the
    corpus already reads (`_decision_rows`): an import that joins a register compares by day and
    text against exactly what `has_decisions` counts (#993)."""
    out: list[tuple[str, str, str]] = []
    for row in _decision_rows(text):
        cells = [c.strip().replace("\\|", "|")
                 for c in _CELL_BOUNDARY.split(row.strip().removeprefix("|").removesuffix("|"))]
        cells += [""] * (3 - len(cells))
        out.append((cells[0], cells[1], " | ".join(cells[2:]).strip(" |")))
    return out


def newest_decision(r: Requirement) -> str:
    """"" or `r`'s newest recorded decision, with its day: a requirement withdrawn only in its
    decisions, before a status existed for that, is never again counted in force on the status
    word alone — the newest row of the register `r.has_decisions` already counts, read here."""
    if not r.has_decisions:
        return ""
    cells = decision_cells(r.body)
    if not cells or not cells[-1][1]:
        return ""
    day, decision, _who = cells[-1]
    return f" — its newest decision{f', {day}' if day else ''}: “{decision}”"


def never_built_note(r: Requirement, is_unbuilt: bool) -> str:
    """The bracket suffix a requirement never built carries (Q3, one place every lister of
    requirements reads the same way): its own newest decision too, when its status does not
    show it is no longer live — a withdrawal recorded there alone is never missed again."""
    if not is_unbuilt:
        return ""
    return ", ALL ITS CARDS CLOSED AS NOT PLANNED" + (newest_decision(r) if r.is_live else "")


def load_corpus(requirements_dir: str | Path, *, product: str = "") -> Corpus:
    """Every `NNNN-slug.md` under a directory, parsed and cross-checked.

    A missing directory is a finding, not an exception: the product module must be able to report
    "your requirements repo has no requirements yet" rather than fail to start.

    With `product` (the context repository's product key) and a configured metrics store, the
    core's acceptance records decide each requirement's status, a one-time migration carries
    existing files' accepted statuses into records, and a file's disagreeing status line is
    reported. With no store configured, parsing stays as it always was."""
    root = Path(requirements_dir)
    if not root.is_dir():
        return Corpus(findings=[Finding(
            level="error", code="no-directory", path=str(root),
            message="the requirements directory does not exist")])

    reqs: list[Requirement] = []
    findings: list[Finding] = []
    seen: dict[int, str] = {}
    # THE PRODUCT'S OWN TEMPLATE sits beside the requirements it describes (ADR-0058). One that
    # cannot be used is a finding naming why, and the core's own shape applies.
    template, why = load_template(root)
    if why:
        findings.append(Finding(level="warn", code="template-refused", path=TEMPLATE_FILE,
                                message=why))

    files: list[tuple[Path, str]] = []
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.suffix != ".md":
            continue
        try:
            files.append((path, path.read_text(encoding="utf-8", errors="replace")))
        except OSError as exc:  # unreadable file — a finding, never a crash
            findings.append(Finding(level="error", code="unreadable", path=path.name,
                                    message=f"could not be read: {exc}"))

    acceptances: object = _FROM_FILE
    if product:
        from beeverforge.product import requirement_acceptance

        if requirement_acceptance.store_enabled():
            try:
                requirement_acceptance.settle(
                    product, {path.name: text for path, text in files})
                rows, migrated = requirement_acceptance.snapshot(product)
                if not migrated:
                    legacy = []
                    for path, text in files:
                        req, _ = parse_requirement(path, text, template)
                        if req is None or req.number == TEMPLATE_NUMBER:
                            continue
                        if req.number in rows:
                            continue  # its record says who agreed; the file only says who asked
                        if req.status == ACCEPTED or (req.status == SUPERSEDED
                                                      and req.was_accepted):
                            legacy.append((
                                req.number, req.status, requirement_acceptance.revision_of(text),
                                req.asked_by, req.date, path.name, req.superseded_by,
                                req.was_accepted))
                    if not requirement_acceptance.migrate_once(product, legacy):
                        findings.append(Finding(
                            level="error", code="acceptance-migration-incomplete",
                            path=str(root),
                            message="the one-time migration of acceptance records did not "
                                    "finish; files not yet in the store do not count as accepted"))
                    rows, _ = requirement_acceptance.snapshot(product)
                acceptances = rows
            except Exception as exc:  # noqa: BLE001 — an unreadable record is not an empty one
                findings.append(Finding(
                    level="error", code="acceptance-records-unreadable", path=str(root),
                    message=f"the acceptance records could not be read ({str(exc)[:160]}); "
                            f"no file's status line is trusted to make a requirement accepted"))
                acceptances = {}

    for path, text in files:
        req, file_findings = parse_requirement(path, text, template, acceptances=acceptances)
        findings += file_findings
        if req is None:
            continue
        if req.number == TEMPLATE_NUMBER:
            continue  # the scaffold, not a requirement
        if req.number in seen:
            findings.append(Finding(
                level="error", code="duplicate-number", path=path.name,
                message=f"REQ-{req.number:04d} is already defined by {seen[req.number]}; "
                        f"a requirement's number is its identity and two files cannot share one"))
            continue
        seen[req.number] = path.name
        reqs.append(req)

    findings += _cross_check(reqs)
    return Corpus(requirements=reqs, findings=findings, template=template)


def title_slug(requirement: Requirement) -> str:
    """The slug of the title `requirement` has NOW, the one identity two files can share without
    sharing a number. Its file keeps the name it was born with when the title is revised,
    so the name is read only where the text has no title."""
    from beeverforge.product.authoring import slugify

    return slugify(requirement.title) if requirement.title else requirement.slug


def _by_slug(reqs: list[Requirement]) -> dict[str, list[Requirement]]:
    """Requirements grouped by the slug of their title, oldest number first."""
    groups: dict[str, list[Requirement]] = {}
    for r in sorted(reqs, key=lambda x: x.number):
        groups.setdefault(title_slug(r), []).append(r)
    return groups


def _cross_check(reqs: list[Requirement]) -> list[Finding]:
    """The checks no single file can make on its own — dangling links between requirements, and the
    decay this whole module exists to catch."""
    out: list[Finding] = []
    known = {r.number for r in reqs}

    # TWO LIVE FILES CARRYING ONE SLUG ARE ONE PROMISE WEARING TWO NUMBERS, and the corpus can say
    # so without anybody's judgment: the slug comes from the title, so an identical slug is an
    # identical title. Observed in production on 2026-07-30 — `0002-totais-de-iva-…` and
    # `0003-totais-de-iva-…`, both live, one of them accepted. The two supersede paths that
    # existed both require the DRAFTER to know it is replacing something; here it did not, because
    # the conversation called the new text "the final version of requirement 2" and this platform
    # had no update-in-place, so the rewrite minted a new number and left its own predecessor
    # standing. An error rather than a warning: the factory picks whichever it reads first.
    for slug, group in _by_slug(reqs).items():
        live = [r for r in group if r.is_live]
        if len(live) < 2:
            continue
        listed = ", ".join(f"REQ-{r.number:04d} ({r.status})" for r in live)
        out.append(Finding(
            level="error", code="same-promise-twice", path=live[-1].path,
            message=f"{listed} are all live and share one title ({slug!r}) — that is one promise "
                    f"under several numbers, and the factory will defend whichever it reads "
                    f"first. Exactly one of them may stay live; the rest belong "
                    f"`superseded-by` it."))

    for r in reqs:
        if r.superseded_by is not None:
            if r.superseded_by not in known:
                out.append(Finding(
                    level="error", code="dangling-superseded-by", path=r.path,
                    message=f"says it was superseded by REQ-{r.superseded_by:04d}, which does not "
                            f"exist. The reader is sent to a dead end, which is worse than no "
                            f"pointer at all."))
            elif r.superseded_by == r.number:
                out.append(Finding(level="error", code="self-superseded", path=r.path,
                                   message="says it was superseded by itself"))
            elif any(x.number == r.superseded_by and x.status == DROPPED
                     and r.number not in x.left_without for x in reqs):
                out.append(Finding(
                    level="error", code="superseded-by-dropped", path=r.path,
                    message=f"REQ-{r.number:04d} is superseded by a dropped requirement, "
                            f"REQ-{r.superseded_by:04d}: nothing is in force for what it asked. "
                            f"Drop REQ-{r.superseded_by:04d} again saying what becomes of it: "
                            f"`replaced=restore` or `replaced=none`."))
        # a dropped text replaces nothing any more: what it replaced may be in force again
        for target in r.supersedes if r.status != DROPPED else ():
            replaced = next((x for x in reqs if x.number == target), None)
            if replaced is None:
                out.append(Finding(
                    level="error", code="dangling-supersedes", path=r.path,
                    message=f"claims to supersede REQ-{target:04d}, which does not exist"))
            elif replaced.status != SUPERSEDED:
                # the two halves of one decision must agree, or the corpus asserts both that a
                # requirement was replaced and that it is still current
                out.append(Finding(
                    level="error", code="supersede-not-mutual", path=r.path,
                    message=f"claims to supersede REQ-{target:04d}, but that file's status is "
                            f"{replaced.status!r}. Set it to `superseded-by {r.number:04d}`: as it "
                            f"stands the corpus says one requirement is replaced AND current."))

        # THE ROT SIGNAL. An accepted requirement that has been built but records nothing learned
        # is how this repository turns into a wish-list. A warning, deliberately: it is a prompt to
        # write back, not a claim that the requirement is wrong.
        if r.status == ACCEPTED and not r.has_decisions:  # observed entries are exempt: nothing
            # has been executed against a reading of the code that nobody has confirmed yet
            out.append(Finding(
                level="warn", code="no-write-back", path=r.path,
                message="accepted, but records no decisions taken during execution. If work has "
                        "happened against it, what was learned has not reached the document — the "
                        "way this corpus decays into a wish-list nobody trusts."))
    return out


def removed_requirements(corpus: Corpus,
                         cited: Mapping[tuple[int, str], list[str]]) -> list[Finding]:
    """A requirement removed from the context repository while delivered cards cite it (#490).

    `cited` is `{(number, path): [card refs]}` as DELIVERED cards' `## Source` cite it. A path that
    no corpus requirement carries under that number any more is an `error` finding naming the
    cards: what they delivered is no longer written anywhere the role reads, and another text may
    now carry the number. The removal happens in the context repository, outside the platform, so
    it is reported, never refused. Pure; never raises."""
    out: list[Finding] = []
    for (number, path), cards in sorted((cited or {}).items()):
        live = corpus.by_number(number)
        if not cards or (live is not None and file_name(live.path) == file_name(path)):
            continue
        out.append(Finding(
            level="error", code="requirement-removed", path=path,
            message=f"REQ-{number:04d} at {path} was removed from the context repository while "
                    f"cards {', '.join(cards)} delivered it. Restore the file from the "
                    f"repository's history, or write a requirement that supersedes it; either way "
                    f"its number stays retired and is never given to another requirement."))
    return out


def number_in_file_name(name: str) -> int | None:
    """The requirement number a file name carries (`0003-x.md` -> 3), as the corpus reads it, or
    None for a name that is no requirement's (`README.md`) (#490)."""
    found = _FILE_RE.match(str(name or ""))
    return int(found.group("num")) if found else None


def file_name(path: str) -> str:
    """A requirement's file name — how two spellings of its path compare: the corpus reads bare
    names (`0001-x.md`), a card's `## Source` cites the directory too (#490)."""
    return str(path or "").rsplit("/", 1)[-1]
