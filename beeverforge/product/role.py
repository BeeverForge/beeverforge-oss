"""The product role — one implementation over `ask()`, so every harness can play it.

Like the tech-lead's roles (agent/techlead.py), these differ from one another only in their prompt,
and from harness to harness in nothing at all. Each is "run this read-only prompt against a checkout
and give me the text back".

WHAT IT IS GIVEN, AND WHY THAT SHAPE. The prompt carries an INDEX of the requirements — number,
title, status, what each affects — never their contents. The documents themselves are in the
checkout, and the agent opens the ones that matter. That is the same bargain the Knowledge Layer
makes with code: the map locates, the source verifies. Dumping a whole corpus into every prompt
would cost more with every requirement ever written, which is the opposite of what this platform
sells.

UNREADABLE OUTPUT IS NEVER A SILENT SUCCESS. A draft that could not be parsed comes back as an
explicit failure carrying the raw text, never as an empty requirement that looks authored. The
asymmetry is the reviewer's (adapters/reviewer/harness.py): the damage from a confidently empty
artefact is far worse than from a visible error.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime
from enum import Enum
from types import SimpleNamespace
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, field_validator, model_validator

from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.adapters.reviewer.harness import extract_json
from beeverforge.contracts.refs import REF_AS_WRITTEN, canonical_ref
from beeverforge.product.corpus import Corpus
from beeverforge.product.documents.given import Given, LeftOut, given

if TYPE_CHECKING:
    from beeverforge.product.parked import Parked

log = logging.getLogger("beeverforge.product.role")

#: The words that say a card waits for NO other card, in the marker's second part.
NOTHING_WAITED = {"en": ("none", "nothing", "no card", "no other card"),
                  "pt-BR": ("nenhum", "nenhuma", "nada", "nenhum cartão", "nenhum outro cartão")}
#: The quotation a person's words arrive in — «…», "…" — taken off what an act carries: a reason
#: or a decision is written on the record in the person's name, and a stray » must not become the
#: grounds somebody decided on. ONLY A PAIR AROUND THE WHOLE VALUE, and only when neither of its
#: marks is inside it: a reason that ends on a quoted word — `porque ele disse "não"` — or holds
#: two quotations keeps every mark it was written with.
_QUOTE_PAIRS = {"«": "»", '"': '"', "“": "”", "'": "'", "‘": "’"}


def _unquoted(value: str) -> str:
    value = value.strip()
    while (len(value) >= 2 and _QUOTE_PAIRS.get(value[0]) == value[-1]
           and value[0] not in value[1:-1] and value[-1] not in value[1:-1]):
        value = value[1:-1].strip()
    return value


#: THE MOST DECISIONS ONE PROPOSAL CARRIES. A list a person reads whole before one yes; the rest
#: are said by name and come after that yes (`voice.batch_confirmation`).
BATCH_LIMIT = 20
#: A marker's name, as it opens — `[[ACORDO:`, `[[ REABRIR_ACEITE:`, `[[DECISÃO:`, `[[ACORDO 66]]`
#: — in any case and with its accents (the review of the fix: `[[DECISÃO:` was stripped as naming
#: no act), and ONLY AS A MARKER: a name in capitals is one whatever follows it, and a name in
#: ordinary case only with its colon (`lost_act`). "Veja [[Plano de testes]]" and "[[Pedido]]"
#: are links in prose, never a plan or a request not recorded; "[[ACORDO 66]]" is an agreement
#: whose colon the model forgot (the second review: asking every name for its colon was a
#: regression on the base, which named it).
_MARKER_NAME = re.compile(r"\[\[\s*(?P<name>[^\W\d][\w]*)\s*(?P<colon>:)?")
#: How much of a marker the net's log line keeps: whole, short of a flood.
_MARKER_LOGGED = 2000

#: WHAT ONLY THE FACTORY'S OPERATORS CAN FIX, TOLD TO THEM BY A ROLE (the call of 2026-12-12).
#: `[[AVISO_OPERADORES: <what it saw, in plain words>; <the card, or nada>]]` — performed at once
#: (`ops/notice.py`), with no yes: a notice changes nothing in the product.
#: READ LENIENTLY (the sandbox check of 2026-12-12): what was seen is all a notice needs, and the
#: model writes it as it writes prose — over two lines, with a `;`, a colon or an apostrophe of its
#: own, a trailing full stop, "nada" for no card, a space after `[[`. The first reader took one
#: line with at most one `;`, and the live notice — whose own `;` it could not take — was stripped
#: while the reply said it had been passed on. The marker runs to its `]]`, across lines up to a
#: blank one, and NEVER ACROSS ANOTHER MARKER'S `[[` (the review of the fix): a notice left open
#: ran to the next marker's `]]` and swallowed the decision written after it. Its LAST `;`-part is
#: the card when it names one (or says there is none), and the rest is what was seen.
_NOTICE_RE = re.compile(r"\[\[\s*AVISO_OPERADORES:\s*"
                        r"(?P<body>(?:(?!\]\]|\[\[)(?:[^\n]|\n(?!\s*\n)))*?)\s*\]\]",
                        re.IGNORECASE)
#: What says a notice is about no card, in its card part: the words that say a card waits for no
#: other (`NOTHING_WAITED`, in each language), and a dash.
def _no_card() -> frozenset[str]:
    return frozenset({w for words in NOTHING_WAITED.values() for w in words} | {"-", "n/a"})
#: A card part AS A BOARD WRITES A CARD — `#27`, `DAR-7`, `acme/web#4` — and never a bare number,
#: which a sentence carries for years, versions and status codes ("…; 2026"). Only the card part
#: names the notice's card: in what was seen, "step #2" and "prioridade #1" are prose (the review
#: of the fix), and a card guessed from prose would be commented on in the client's board.
_CARD_PART = re.compile(r"#\d{1,12}|" + REF_AS_WRITTEN)
#: The fewest letters what was seen must hold to be a notice: `[[AVISO_OPERADORES:]]` is none.
_SEEN_AT_LEAST = 3
#: The most notices one reply carries: a reply is about one thing, and the rest is a flood — a
#: notice past it is LEFT for the net, which says it was not sent (`_sweep`).
NOTICES_PER_REPLY = 2


def _notice_of(body: str) -> dict[str, str] | None:
    """`{seen, card}` of one notice's body — or None when it says nothing that was seen."""
    parts = [p.strip() for p in str(body or "").split(";")]
    last = _unquoted(parts[-1]).rstrip(" .,!") if len(parts) > 1 else ""
    if last and not last.isdigit() and _CARD_PART.fullmatch(last):
        card, said = last, parts[:-1]
    elif last.lower() in _no_card():
        card, said = "", parts[:-1]
    else:
        card, said = "", parts
    seen = " ".join(_unquoted("; ".join(said)).split()).rstrip(" .")
    if sum(c.isalnum() for c in seen) < _SEEN_AT_LEAST:
        return None
    return {"seen": seen, "card": card}


def taken_notices(text: str) -> tuple[list[dict[str, str]], str]:
    """`(the notices a reply carries, the reply without them)` — a marker that says nothing that
    was seen, or one past `NOTICES_PER_REPLY`, is LEFT in the reply, for the net to name as an act
    not done (`_sweep`)."""
    found: list[dict[str, str]] = []

    def take(match: re.Match[str]) -> str:
        notice = _notice_of(match.group("body"))
        if notice is None or len(found) >= NOTICES_PER_REPLY:
            return match.group(0)
        found.append(notice)
        return ""

    return found, _NOTICE_RE.sub(take, text or "")


#: WHAT SOMEBODY OUTSIDE HAS TO DO BEFORE WORK GOES ON, WRITTEN DOWN (`product/outside.py`):
#: `[[DE_FORA: <what has to be done>; <where>; <who can do it>; <the card, REQ-n, or nada>]]`. Kept
#: at once, with no yes: it starts nothing, and it stays in the list of what holds the product until
#: a person says that it is done.
_OUTSIDE_RE = re.compile(r"\[\[\s*DE_FORA:\s*(?P<body>(?:(?!\]\]|\[\[)(?:[^\n]|"
                         r"\n(?!\s*\n)))*?)\s*\]\]", re.IGNORECASE)
_REQUIREMENT_PART = re.compile(r"REQ-?\s*(\d{1,6})", re.IGNORECASE)


def _outside_of(body: str) -> dict[str, str] | None:
    """`{what, where, who, card, requirement}` of one marker's body — None when it does not say what
    has to be done. Read as a notice is: its last part is what it holds when that names a card, a
    requirement or nothing; the part before it who, the one before where, and the rest is what."""
    parts = [_unquoted(p.strip()) for p in str(body or "").split(";")]
    out = {"what": "", "where": "", "who": "", "card": "", "requirement": ""}
    last = parts[-1].rstrip(" .,!") if len(parts) > 1 else ""
    number = _REQUIREMENT_PART.fullmatch(last)
    if number:
        out["requirement"] = number.group(1)
    elif last and not last.isdigit() and _CARD_PART.fullmatch(last):
        out["card"] = last
    if out["requirement"] or out["card"] or last.lower() in _no_card():
        parts = parts[:-1]
    if len(parts) > 2:
        out["who"] = parts.pop()
    if len(parts) > 1:
        out["where"] = parts.pop()
    out["what"] = " ".join("; ".join(parts).split()).rstrip(" .")
    return out if sum(c.isalnum() for c in out["what"]) >= _SEEN_AT_LEAST else None


def taken_outside(text: str) -> tuple[list[dict[str, str]], str]:
    """`(what somebody outside has to do, as a reply says it, the reply without the markers)` — one
    that does not say what is LEFT, for the net to name as an act not done (`_sweep`)."""
    found: list[dict[str, str]] = []

    def take(match: re.Match[str]) -> str:
        one = _outside_of(match.group("body"))
        if one is None or len(found) >= NOTICES_PER_REPLY:
            return match.group(0)
        found.append(one)
        return ""

    return found, _OUTSIDE_RE.sub(take, text or "")


#: The most cards one `[[TESTES: …]]` reply gives the evidence of: each is several reads of the
#: project's forge.
TESTS_PER_REPLY = 3


#: THE COLUMNS A BOARD NAMES FOR WHAT IS FINISHED, as boards spell them — read, never said: the
#: board section keeps only their numbers (`_board_section`).
_DONE_COLUMNS = ("done", "concluído", "concluido")


def _cards_from_dicts(board: dict[str, str] | None, titles: dict[str, str]) -> list | None:
    """The two legacy dicts, folded into the one shape every renderer reads.

    Callers that only ever had `{number: column}` and `{number: title}` keep working, and the cards
    they produce carry NO `state` — which is the honest result, not a gap to paper over. A ticket
    whose state is unknown is printed without a verdict about delivery; inferring one from the
    column is precisely the mistake this whole change exists to make impossible.

    `None` in, `None` out: "the board could not be read" must survive the conversion, or the
    prompt would announce an empty board where there was an outage.
    """
    if board is None:
        return None
    from beeverforge.product.triage import Ticket

    # `state=""` EXPLICITLY. `Ticket.state` defaults to "open", so a card rebuilt from the legacy
    # dicts would CLAIM to be open — and an open card sitting in `Done` is a real divergence
    # (`triage.done-but-open`) that the renderer marks. Left at the default, every card from a
    # legacy caller was announced as an anomaly it had no evidence for. Unknown must LOOK unknown.
    return [Ticket(number=n, title=titles.get(n, "") or "", column=column or "", state="")
            for n, column in sorted(board.items())]


_FALLBACK = (
    "You are the product owner, business analyst and delivery manager for this product. You own "
    "WHAT gets built and why; you never write code. Every factual claim cites its source — a "
    "requirement number, a file, an issue — and where you cannot cite, you say you do not know. "
    "Push back, citing evidence, when a request contradicts something already decided."
)


class Conflict(BaseModel):
    """A tension between what was asked for and what the product already promises. The single most
    valuable thing this role produces, so it is a first-class field rather than prose."""

    requirement: int | None = None
    #: `contradicts` · `duplicates` · `narrows` · `depends_on`
    kind: str = "contradicts"
    #: the whole explanation, in the record's language: what is recorded and what "show it" says
    explanation: str = ""
    #: ONE line of it in the language the PERSON speaks, what the chat says in its place. Never
    #: recorded; a draft written before it existed has none, and the chat then says the kind.
    gist: str = ""


class RequirementDraft(BaseModel):
    title: str = ""
    why: str = ""
    must_be_true: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    affects: list[str] = Field(default_factory=list)
    #: what the role could not determine and a human must answer. An empty list after a vague
    #: request is a warning sign, not a success.
    questions: list[str] = Field(default_factory=list)
    #: WHAT MUST BE ANSWERED BEFORE THE TEXT CAN BE WRITTEN AT ALL (#670): a question whose answer
    #: would change `must_be_true`. Any entry and nothing is staged — the person is asked, and the
    #: draft is written from their answer. `questions` stays the requirement's open questions.
    ask_first: list[str] = Field(default_factory=list)
    #: `ask_first` SAID IN THE LANGUAGE THE PERSON SPEAKS, entry for entry — what the chat asks
    #: (one at a time). `ask_first` stays in the record's language. Never recorded; a draft
    #: without it is asked in the record's.
    ask_first_spoken: list[str] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    supersedes: list[int] = Field(default_factory=list)
    #: the product's own fields and sections (`template.yaml`, ADR-0058), by name. Written only
    #: when the product has a template; a name it does not declare is ignored.
    fields: dict[str, str] = Field(default_factory=dict)
    sections: dict[str, str] = Field(default_factory=dict)
    #: WHAT THIS WOULD MEAN, in two to four short bullets in the language the PERSON speaks (not
    #: the record's), at most about 45 words in all. It is what the proposal tells a person before
    #: they ask for the whole text (`voice.short_confirmation`). Never recorded: the requirement is
    #: its criteria. A draft written before it existed has none, and `told_briefly` falls back to
    #: its first two criteria.
    summary: list[str] = Field(default_factory=list)

    @field_validator("must_be_true", mode="after")
    @classmethod
    def _no_headings(cls, v):
        """A heading is never a criterion: a model that copies a document's sub-headings into the
        list has them counted, numbered and filed as promises (`criteria.is_a_heading`)."""
        from beeverforge.contracts.criteria import without_headings

        return without_headings(v)

    @field_validator("summary", mode="before")
    @classmethod
    def _bullets(cls, v):
        """A list of bullets: a model answers one string as often as a list, and `null` for none."""
        if isinstance(v, str):
            v = [line.strip(" \t-•*") for line in v.splitlines()]
        if not isinstance(v, list):
            return []
        return [str(item).strip() for item in v if item is not None and str(item).strip()]

    def told_briefly(self) -> list[str]:
        """The bullets a person is shown: the summary the drafter wrote, else the first two
        criteria — what the requirement says first, never nothing."""
        first = [str(c).strip() for c in self.must_be_true[:2] if str(c).strip()]
        return list(self.summary) or first


class IssueDraft(BaseModel):
    title: str = ""
    #: THE WHOLE TITLE, when `title` was shortened to fit the tracker's limit
    #: (`cards.shortened`): written at the top of the card's body, so the part keeps its name.
    #: "" for a title that fits.
    title_whole: str = ""
    objective: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    #: which source repo this unit of work lands in. A product spans N repos; a job targets one.
    target_repo: str = ""
    #: the requirement this executes. Nothing may appear in an issue that is not in a requirement.
    cites: int | None = None

    #: THE CARD THAT ALREADY DOES THIS, when the breakdown recognises one on the board.
    #:
    #: Its absence is what filed `#511`, an exact duplicate of `#288`, two messages after the role
    #: had promised the client that "nenhum card novo duplica isso". The board was ALREADY in this
    #: prompt — the diagnosis that it was not is wrong. What was missing is subtler and worse: the
    #: task said "break this into issues" and the answer shape held nothing but issues to create.
    #: A model that DID recognise the duplicate had no way to say so; the only sentence available
    #: to it was "create this". A promise the output schema cannot express is a promise the system
    #: cannot keep, no matter what the prompt says or how good the model is.
    #:
    #: Verified against the board before it is honoured (`module._file_one`) — a number nobody can
    #: confirm files the work anyway, because a duplicate is visible and repairable while work
    #: dropped on an unchecked claim is invisible for ever.
    #: THE TRACKER'S OWN REF (C-05), so a provider that does not number its tickets can still be
    #: answered about. Typed `int` until then, which made this field unable to express the one
    #: thing it exists for on a Jira board — the same class of hole the field itself was written
    #: to close.
    already_on_board: str | None = None

    #: THE PART OF THE REQUIREMENT AN EARLIER BREAKDOWN COULD NOT FILE that this front is, by the
    #: title it was listed under — "" for every other front. Cards on the
    #: board wait on that title, and a front filed under a better one gave them nothing to wait for.
    #: Verified against the titles listed before it is honoured.
    completes: str = ""
    #: the labels the card is filed with, each one the board already uses (#946)
    labels: list[str] = Field(default_factory=list)

    #: THE FRONTS OF THIS SAME BREAKDOWN THIS ONE NEEDS TO EXIST FIRST, by their position in the
    #: list (1 = the first) — `[]` when it stands alone (#576).
    #:
    #: The decomposition held no order between its fronts, and filing could not ask for one: a run
    #: whose first front the review refused filed the second anyway — "given the per-version rows
    #: introduced by the persistence change" — and the pre-flight parked it a move later, on a
    #: foundation nobody had filed. The model that wrote the fronts is the one place the dependency
    #: is known, so it says so here; nothing reads it out of a front's prose. A position outside
    #: the list, or the front's own, is read as no dependency (`issues_for`, which logs it).
    builds_on: list[int] = Field(default_factory=list)

    #: WHAT THIS CARD DELIVERS: `code` (the default, and what every draft before this field was),
    #: `document` (a document the builder writes, proven by reading it) or `decision` (something a
    #: person decides). Only a decision is not for the builder (`readiness.NOT_FOR_THE_BUILDER`).
    deliverable: str = "code"
    #: THE PROOF OF EACH ACCEPTANCE CRITERION, one entry each, in order — one of five
    #: (`contracts.criteria.PROOFS`): `test`/`new test: <path>`, `gate:<name>`, `reading`,
    #: `after-merge[: what]` or `manual-verify` (a person, accepted before the card starts). An
    #: entry that is missing or empty names none, and the write floor refuses the card for it.
    proves_with: list[str] = Field(default_factory=list)
    #: THE CARDS OF THE BOARD THIS ONE WAITS ON, as the tracker spells them (`#12`): what a
    #: criterion
    #: that needs another card's work declares. Written to the card's `depends_on`, which the queue
    #: honours; the positions of `builds_on` are fronts of this same breakdown, not cards yet.
    #: `None` IS NO ANSWER (the key was missing, `null`, or a shape that is no list of cards): the
    #: card is filed undecided, and the pre-flight decides it. `[]` is the answer "nothing".
    depends_on: list[str] | None = None
    #: WHAT EACH CRITERION RELIES ON (ready-before-the-lane §2), one list per criterion in order, as
    #: resolvable references — `code:<path>`, `context:<path>`, `requirement:<section>`,
    #: `card:#N`, `attachment:<name>`, `body:<passage>` (`product/contract.py`). Written to the
    #: card's `needs:`, which the contract resolves at writing and at every start door. [] when the
    #: writer declared nothing — a draft before the contract.
    needs: list[list[str]] = Field(default_factory=list)
    #: WHERE THE CARD'S DOCUMENT IS WRITTEN in the code repository, when it writes one there (an
    #: analysis): the contract checks the folder exists. "" for a card that changes code.
    deliverable_path: str = ""

    @model_validator(mode="after")
    def _no_headings(self):
        """A heading is never a criterion, so it is never filed as one. The proof and the needs of
        each criterion are kept by position, so they leave with the heading they sat beside."""
        from beeverforge.contracts.criteria import is_a_heading

        gone = {i for i, c in enumerate(self.acceptance_criteria)
                if is_a_heading(c, colon=False)}
        if gone:
            def keep(items):
                return [x for i, x in enumerate(items) if i not in gone]

            self.acceptance_criteria = keep(self.acceptance_criteria)
            self.proves_with = keep(self.proves_with)
            self.needs = keep(self.needs)
        return self

    @field_validator("needs", mode="before")
    @classmethod
    def _needs_as_lists(cls, v):
        """One list of references per criterion — a model answers a bare string for one entry, and
        `null` for none; anything else is no declaration for that criterion."""
        if not isinstance(v, list):
            return []
        out: list[list[str]] = []
        for entry in v:
            if isinstance(entry, str):
                entry = [entry] if entry.strip() else []
            out.append([str(x).strip() for x in entry if str(x).strip()]
                       if isinstance(entry, list) else [])
        return out

    @field_validator("deliverable", mode="before")
    @classmethod
    def _one_of_the_deliverables(cls, v):
        """`code`, `document` or `decision`, whatever the case; anything else is code, which is
        what a draft without the field was — and said, because a deliverable the model invented
        would otherwise turn a card into one nobody builds."""
        said = str(v or "code").strip().lower()
        if said in ("code", "document", "decision"):
            return said
        log.warning("BEEVERFORGE_DELIVERABLE_UNKNOWN %r is not code, document or decision: "
                    "reading the card as code", str(v)[:40])
        return "code"

    @field_validator("depends_on", mode="before")
    @classmethod
    def _cards_as_text(cls, v):
        """The cards the draft waits for: a list, or one card said as a bare string or a number
        (a model answers `12` as often as `"#12"`). Anything else — a missing key, `null`, an
        object, or a list holding one of them — is NO ANSWER, `None`, and never "waits for
        nothing": an empty list is the one way to say that."""
        items = v if isinstance(v, list) else [v]
        if any(isinstance(i, bool) or not isinstance(i, (str, int)) or not str(i).strip()
               for i in items):
            return None
        return [f"#{item}" if isinstance(item, int) else item.strip() for item in items]

    @field_validator("proves_with", mode="before")
    @classmethod
    def _entries_as_text(cls, v):
        """A list of strings: a model answers `12` as often as `"#12"`, and `null` for none. A proof
        of the set under another name ("contract test", "review") is read as that proof
        (`criteria.as_a_card_says_it`): a card was refused for the word, not for its proof."""
        from beeverforge.contracts.criteria import as_a_card_says_it

        if not isinstance(v, list):
            return []
        return ["" if item is None else (f"#{item}" if isinstance(item, int)
                                         else as_a_card_says_it(str(item))) for item in v]

    @field_validator("builds_on", mode="before")
    @classmethod
    def _positions(cls, v):
        """Positions as whole numbers — a model answers `2`, `"2"`, `2.0` and `null` alike; anything
        that is not a whole number is no position at all."""
        if not isinstance(v, list):
            return []
        out = []
        for item in v:
            try:
                number = float(str(item).strip().lstrip("#"))
            except (TypeError, ValueError):
                continue
            if number.is_integer():
                out.append(int(number))
        return out

    @field_validator("already_on_board", mode="before")
    @classmethod
    def _ref_as_written(cls, v):
        """A model asked for a card number answers `412` as often as `"412"`, and `#412` too.
        Coerced here rather than at each reader: the verification against the board is an identity
        test, and `412 in {"412"}` is False."""
        return canonical_ref(v) or None if v is not None else None


class Reading(BaseModel):
    """How the role READ an intake (#33 slice 7): what kind of message it was, the evidence it
    relied on, and — once `product/reading.py` has checked that evidence against the bundle and
    the corpus — how far a person may trust it."""

    kind: str                                     # defect | request | misuse | question
    concepts: list[str] = Field(default_factory=list)      # concept files or titles cited
    requirements: list[int] = Field(default_factory=list)  # REQ numbers cited
    #: the code files the reply says it opened, as written (#268 slice 3) — mapped back to the
    #: source each lies in by the module, and judged for the gap signal (`sight.uncovered`)
    code: list[str] = Field(default_factory=list)
    confidence: str = ""                          # alta | média | baixa — set by `bound`
    bounded_by: str = ""                          # why it is no higher
    verified: dict = Field(default_factory=dict)  # what was checked, and what it said


class ProductAnswer(BaseModel):
    """Any of the role's outputs, plus whether it could be read at all."""

    ok: bool = True
    text: str = ""
    error: str = ""
    #: THE HARNESS CALL ITSELF FAILED (#437): it crashed, refused the model, or is not logged in,
    #: so the model said nothing. Distinct from a reply that came back and was refused (an
    #: unreadable shape, a draft with no testable outcome), which is `ok=False` with this False.
    harness_failed: bool = False
    draft: RequirementDraft | None = None
    issues: list[IssueDraft] = Field(default_factory=list)
    baseline: object | None = None  # a brownfield.Baseline; typed loosely to avoid a cycle
    #: the person was ASKING FOR SOMETHING rather than asking a question — the signal that turns a
    #: conversation into a draft. Without it the write path is unreachable from a chat: every
    #: message would be answered and nothing would ever be written down.
    is_request: bool = False
    #: Decisions she asked a human for in this reply (see DECISION_MARKER). Each becomes a tracked
    #: loop — otherwise the request exists only in a chat message that scrolls away.
    decisions: list[str] = Field(default_factory=list)
    #: The acceptances she reopens in this reply (`REOPEN_MARKER`, K2): each a requirement as she
    #: wrote it, performed at once by the engine (`engine._reopen_what_was_settled`).
    reopen: list[str] = Field(default_factory=list)
    #: the message reports that an EXISTING promise is broken (see DEFECT_MARKER)
    is_defect: bool = False
    #: the person asked for a CARD to be opened as described (see TICKET_MARKER), and the
    #: title they gave it — "" when the model named none, in which case the text is the title
    is_ticket: bool = False
    ticket_title: str = ""
    #: the person gave the backlog an order (see ORDER_MARKER) — the cards, top first, as they
    #: said them and as the tracker spells them (#515); empty when they did not
    is_reorder: bool = False
    order: list[str] = Field(default_factory=list)
    #: the message reports the system WORKING AS DESIGNED (see TEACH_MARKER) — the reply teaches
    is_misuse: bool = False
    #: the reading, with its evidence; None when the reply classified nothing
    reading: Reading | None = None
    #: A CONVERSATIONAL GESTURE the model recognised (see QUEUE_MARKER) — "" for none.
    #:
    #: A string and not a bool, deliberately. The three markers above each grew their own field,
    #: and a fourth flag would make five booleans describe one question ("what was this person
    #: doing?") that only ever has one answer. The next gesture is a value here, not a column.
    gesture: str = ""
    #: THE CARD A GESTURE IS ABOUT, when it names one — the `#N` of `[[AJUSTE: #N]]` and of
    #: `[[ACEITE: #N]]` (#448); "" for a gesture about no card, which is every other one today
    gesture_card: str = ""
    #: WHAT AN ACT CARRIES (`ACTS`, #565): its `number` — a requirement's, or a card as the tracker
    #: spells it — and the `reason`, `decision`, `fact`, `text`, `title`, `in_favour_of` or
    #: `requirement` it names, in the person's words: the captures `engine._run_intent` stages it
    #: with. Empty for every other gesture.
    gesture_args: dict[str, str] = Field(default_factory=dict)
    #: EVERY ACT OF THE SAME KIND IN THE REPLY, the first included and in order, when there is more
    #: than one and the kind is one a proposal may carry on several cards (`BATCHED_ACTS`) — each
    #: as `gesture_args` reads one. Empty for a reply of one act. The engine stages them as ONE
    #: proposal (`engine._stage_batch`).
    gesture_batch: list[dict[str, str]] = Field(default_factory=list)
    #: EVERY ACT OF THE REPLY THAT PUTS CARDS IN THE QUEUE (`_queue_named`), in the order written:
    #: the cards named or selected and where. One is `gesture_args` too; several are one proposal,
    #: and beside what cards wait for they are staged with it.
    queue_acts: list[dict[str, str]] = Field(default_factory=list)
    #: THE ACTS THE REPLY CARRIED THAT NO READER COULD TAKE (`_sweep`, by `LOST_ACT_OF`): each
    #: act's name. The engine says in the reply that they were not done
    #: (`engine._say_what_was_not_done`), since the sentence beside a marker claims its act.
    lost_acts: list[str] = Field(default_factory=list)
    #: THE DOCUMENTS A PERSON GAVE THAT THIS WAS NOT WRITTEN FROM WHOLE, each with how much of it is
    #: missing (`documents/given.py`): the person is told by name
    documents_left_out: list[LeftOut] = Field(default_factory=list)
    #: HOW MANY MORE ACTS the reply carried, which were not staged (#565): one entry is staged per
    #: conversation, and the person who asked for two is told the rest waits for this one. A batch's
    #: own acts are not counted here — they are staged, together.
    acts_not_staged: int = 0
    #: WHICH ACTS those are, by gesture, in the order written — `queue` for cards named for the
    #: queue beside an act one proposal cannot hold them with, `start` for the bare start of the
    #: agreed work — so the person reads what is not in the proposal, and why (`engine._later`)
    acts_left: list[str] = Field(default_factory=list)
    #: …and the cards those queue markers named, each `{numbers, place, anchor}`
    queue_left: list[dict[str, str]] = Field(default_factory=list)
    #: the cards the PERSON'S message asked to put in the queue that the reply did not prepare,
    #: read by the platform (`engine._asked_and_not_staged`) — never by the model
    asked_not_staged: list[str] = Field(default_factory=list)
    #: WHAT ONLY THE FACTORY'S OPERATORS CAN FIX, as the reply told it (`NOTICE_MARKER`): each
    #: `{seen, card}`, performed at once by the engine — never staged
    notices: list[dict[str, str]] = Field(default_factory=list)
    #: what somebody outside has to do, as the reply writes it down (`OUTSIDE_MARKER`)
    outside: list[dict[str, str]] = Field(default_factory=list)
    #: the cards whose tests' evidence the platform writes under the reply (`TESTS_MARKER`)
    tests_of: list[str] = Field(default_factory=list)
    #: …and the ones of them whose evidence the person asked to file as a document
    tests_filed: list[str] = Field(default_factory=list)
    #: the brownfield reading, when this answer came from `survey`
    baseline: object | None = None
    #: the requirement the role believes is violated — None when it could not name one
    violates: int | None = None
    #: THE PLAN IT LAID OUT in this reply (see PLAN_MARKER, #485) — its items in order; empty when
    #: the reply laid out none
    plan: list[str] = Field(default_factory=list)
    #: which item of the recorded plan the reply's request writes (see PLAN_ITEM_MARKER) — None
    #: when it named none
    plan_item: int | None = None
    raw: str = ""
    #: the harness that produced `raw` (`AgentRunResult.harness`) — what its stream is read as
    #: when the module asks which files the turn opened (#268 slice 3, the gap signal)
    harness: str = ""


_SURVEY_SCHEMA = """\
Return ONLY a JSON object (no prose, no code fences):
{
  "observations": [{"title": str, "behaviour": str,
                    "evidence": "asked"|"tested"|"code",
                    "citations": [str], "area": str}],
  "covered": [str],
  "not_covered": [str],
  "questions": [str],
  "commit": str
}
`citations` carries files, test names or issue numbers — whatever supports the claim. Never claim
`asked` without pointing at where a person asked. An empty `not_covered` says you surveyed
everything, so leave it empty only if that is true."""


#: WHAT SHE MAY SAY ABOUT HER OWN WORKSPACE — the one claim this prompt took on faith.
#:
#: Seven consecutive mounts logged `entries=2 docs_entries=2 code_entries=33` and not one empty,
#: while she told the client "o que está montado para mim veio vazio" — once four minutes after
#: having read and transcribed a requirement out of that same mount. The platform side is ruled out
#: by measurement (`module._log_mount`); what is left is a statement about her own environment that
#: she never tried to verify. Cite-or-say-you-do-not-know (product.md, ADR-0021) always governed
#: what she says about the PRODUCT and never what she says about her own access — and the second is
#: the one a client hears as "your product owner cannot see your product".
#:
#: SHARED BY BOTH MOUNT STATES on purpose: every observed occurrence happened with the code
#: MOUNTED, so a rule living only in the degraded branch would have caught none of them.
_CLAIM_MUST_BE_EARNED = [
    "",
    "The list above was measured when this prompt was built; anything else about your workspace "
    "you establish by opening it.",
    "**That you cannot open something is a CLAIM, and you earn it by trying** — list the "
    "directory, open the file. What a listing LOOKS like decides nothing: an unfamiliar shape is "
    "not an absence, and a guess about your own workspace is invention exactly like an invented "
    "requirement.",
    "So never write that something is empty, missing or unreadable unless an attempt failed and "
    "you can name it: the path you opened and what came back. With no failed attempt to name, "
    "there is nothing to report — read what is there and answer the question.",
]


#: The longest value a cell of the index carries: the file beside it holds the whole
_INDEX_CELL_MAX = 200


def index_cell(value: object) -> str:
    """`value` as one cell of the index: a `|` escaped and line breaks as spaces, so it never opens
    a cell or a row, and no longer than a row can carry — cut with a mark, the file beside it
    holding the whole (#240)."""
    text = " ".join(str(value or "").split())
    if len(text) > _INDEX_CELL_MAX:
        text = text[:_INDEX_CELL_MAX - 1] + "…"
    return text.replace("|", "\\|") or "—"


def requirement_index(corpus: Corpus, *, include_superseded: bool = False,
                      breakdowns: dict[int, str] | None = None) -> str:
    """The corpus as a compact index: where to look, not what it says.

    Superseded requirements are excluded by default — they are kept as history and must never be
    handed to an agent as current truth — but can be included when the question is about history.

    `breakdowns` adds a column — each agreed requirement's breakdown as the role reads it (#563
    slice 18e, ADR-0051 D18 item 5) — when the caller knows it; without it, the index is as it
    was."""
    from beeverforge.product import known

    rows = corpus.requirements if include_superseded else corpus.live()
    if not rows:
        return "(this product has no requirements written down yet)"
    # THE PRODUCT'S OWN LISTED FIELDS come after the core's columns (ADR-0058), so a company's
    # business owner or priority is where the role looks first. Without a template: as it was.
    extra = [f.name for f in corpus.template.listed()] if corpus.template else []
    head = ["req", "status", "title", "affects", "file", *map(index_cell, extra)]
    if breakdowns is not None:
        head.append("breakdown")
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in sorted(rows, key=lambda x: x.number):
        status = (known.status_said(r.status, len(known.open_before_agreeing(r)))
                  if r.superseded_by is None
                  else f"superseded-by {r.superseded_by:04d}")
        # the file column is the point of the index: it is the path the agent opens next
        line = (f"| REQ-{r.number:04d} | {status} | {index_cell(r.title or r.slug)} | "
                f"{index_cell(', '.join(r.affects))} | `{r.path}` |")
        for name in extra:
            line += f" {index_cell(r.fields.get(name))} |"
        if breakdowns is not None:
            line += f" {breakdowns.get(r.number, '—')} |"
        lines.append(line)
    return "\n".join(lines)


def _outcomes_said(kept) -> list[str]:
    """What became of the parts of a requirement recorded as missing, each said with the card it
    names — and, for one covered, the criterion of that card quoted: the facts the role answers
    about the requirement's parts from, never a guess."""
    out = []
    for o in kept or ():
        part, ref = o.get("front", ""), o.get("ref", "")
        if o.get("outcome") == "filed":
            out.append(f"the part “{part}” was filed as {ref}")
        elif o.get("outcome") == "covered":
            out.append(f"the part “{part}” is covered by {ref}"
                       + (f", whose criterion says “{o['criterion']}”" if o.get("criterion")
                          else ""))
        elif o.get("outcome") == "not_filed":
            out.append(f"the part “{part}” was not filed: {o.get('why', '')}")
        elif o.get("outcome") == "not_answered":
            out.append(f"the part “{part}”: the last breakdown did not answer for this part")
    return out


class Breakdowns(BaseModel):
    """What the role reads about each agreed requirement's breakdown (#563 slice 18e, ADR-0051
    D18 item 5): which are running now, as the engine lists them — `None` when the engine could
    not be asked, which the index says as unknown, never as "not running". The cards that execute
    a requirement are read from the board the role already holds (their `## Source`)."""

    running: frozenset[int] | None = None
    #: the titles of the parts each requirement's last breakdown could not file (`unfiled`)
    missing: dict[int, list[str]] = Field(default_factory=dict)
    #: what became of each part recorded as missing (`unfiled.outcomes`): filed, covered by which
    #: card and its criterion, not filed and why, or not answered for
    outcomes: dict[int, list[dict[str, str]]] = Field(default_factory=dict)


#: THE ACT EACH MARKER IS, by the name its act file has (`acts.NAMES`) — every marker the grammar
#: Each marker a role could write that DOES something for the person, and the act it is: how a
#: marker no reader took is named in the log and in the reply that says it was not done (the
#: sandbox check of 2026-12-12).
LOST_ACT_OF: dict[str, str] = {
    "PEDIDO": "request", "PLANO": "plan", "ITEM_DO_PLANO": "plan", "AJUSTE": "adjust",
    "ACEITE": "accept", "DEFEITO": "defect", "TICKET": "ticket", "ORDEM": "order",
    "FILA": "queue", "DECISAO": "decision", "REABRIR_ACEITE": "reopen",
    "AVISO_OPERADORES": "report", "TESTES": "tests", "DE_FORA": "outside", "ACORDO": "agree",
    "QUEBRAR": "break", "DESCARTE": "drop", "REGISTRO": "record", "FATO": "fact",
    "FECHAR": "close", "CORRIGIR": "correct", "TITULO": "correct", "ALINHAR": "align",
    "REFINAR": "refine", "ESPERA": "waits", "ARQUIVAR": "file", "INSTRUIR": "instruct",
}


def lost_act(marker: str) -> str | None:
    """The act a marker no reader took is (`LOST_ACT_OF`) — or None for one naming no act: read
    by its name in any case and with its accents (`[[DECISÃO:` is `decision`), and only as a
    marker (`_MARKER_NAME`)."""
    import unicodedata

    found = _MARKER_NAME.match(str(marker or ""))
    if found is None:
        return None
    name = found.group("name")
    if not found.group("colon") and not name.isupper():
        return None
    plain = "".join(c for c in unicodedata.normalize("NFKD", name)
                    if not unicodedata.combining(c)).upper()
    return LOST_ACT_OF.get(plain)


def said_lost(marker: str, *, how: str) -> str | None:
    """THE ONE CLASSED LINE for a marker no reader took, for both roles (the product owner's
    `_sweep`, the Tech Lead's `conversation.tell_the_operators`): the act it names, logged
    `BEEVERFORGE_PRODUCT_LOST_MARKER act=<act>`, or `BEEVERFORGE_PRODUCT_MARKER_STRIPPED` for one
    naming none — each with the whole marker, bounded and scrubbed (`_logged`). Returns the act."""
    act = lost_act(marker)
    kept = _logged(marker)
    if act:
        log.error("BEEVERFORGE_PRODUCT_LOST_MARKER act=%s how=%s — a marker no reader took was "
                  "stripped and the reply says it was not done: %s", act, how, kept)
    else:
        log.warning("BEEVERFORGE_PRODUCT_MARKER_STRIPPED how=%s — a marker no reader took, naming "
                    "no act, was stripped before reaching the person: %s", how, kept)
    return act


def _logged(marker: str) -> str:
    """A marker as the net's log line keeps it: whole up to `_MARKER_LOGGED`, on one line, with
    every credential withheld (`model.scrub_credentials`)."""
    from beeverforge.product.model import scrub_credentials

    said = scrub_credentials(" ".join(str(marker or "").split()))
    return said if len(said) <= _MARKER_LOGGED else said[:_MARKER_LOGGED] + f"… ({len(said)} chars)"


#: What a turn keeps for the draft, or the cards, its documents are read for, in seconds.
_THE_WORK_ITSELF_S = 7 * 60


def _given(role, documents, *, lead: str, about: str, sandbox, workspace) -> Given:
    """The documents a person gave, for a prompt of `role`, each read to its end: whole where one
    call holds them, in parts asked of the role's own model where it does not
    (`documents/given.py`). In a person's turn no part is begun once what is left of the turn is the
    work's own."""
    from beeverforge.product import stop

    def more() -> bool:
        left = stop.left()
        return left is None or left > _THE_WORK_ITSELF_S

    return given(documents, lead=lead, about=about, project=getattr(role, "project_name", "") or "",
                 more=more,
                 ask=lambda prompt: role.ask_json(sandbox=sandbox, workspace=workspace,
                                                  prompt=prompt, phase="product_documents"))


#: WHAT THE BREAKDOWN COLUMN MEANS, told beside the index it is in (#563 slice 18e).
_BREAKDOWN_COLUMN = (
    "The `breakdown` column is each AGREED requirement's breakdown into cards: `running now` (a "
    "breakdown is filing its cards as we speak), the open cards that already carry its work, "
    "the closed ones that `delivered` their part, the `cancelled` ones, which carry nothing, "
    "`none filed`, or that whether one is running could not be read. The work of an agreed "
    "requirement is filed by its breakdown alone: never offer a free-standing card for it — say "
    "the breakdown is running, point to the cards that carry it, or offer the breakdown and the "
    "sentence that starts it (\"quebra o requisito N em tarefas\" / \"break requirement N into "
    "tasks\"). A card you draft about any requirement names it as REQ-NNNN in its title or "
    "description, so the door that files it can see which requirement it is for.")


class _NotAsked(Enum):
    """The type of `NOT_ASKED`, so `ProductRole.parked` can say exactly what it holds."""

    NOT_ASKED = "not asked"


#: What `ProductRole.parked` defaults to (#482): nobody asked which cards are parked — distinct
#: from `None`, which is an engine that was asked and could not say.
NOT_ASKED = _NotAsked.NOT_ASKED

_PARKED_CLIENT = (" (parked — its work stopped and waits on a person's decision, so it is not "
                  "moving; say what that means for the product, never a technical cause)")
_PARKED_UNREAD = ("Whether any card is parked — its job stopped and waiting on a person — could "
                  "not be read for this message: a card's column alone does not say it is moving, "
                  "so do not claim it is.")


class ProductRole:
    """The PO/BA/delivery role, over whichever harness a project configured for it.

    Composes an adapter rather than subclassing one: the product axis is separate from the
    executor's, so a deployment can write code with one engine and reason about requirements with
    another."""

    def __init__(self, agent, *, corpus: Corpus | None = None, agent_name: str = "",
                 domain=None, board: dict[int, str] | None = None,
                 titles: dict[int, str] | None = None,
                 #: The board as WHOLE TICKETS — the one the caller should pass. `board`/`titles`
                 #: remain for the tests and callers that only ever had those two dicts, and are
                 #: folded into the same view below. Two parameters describing one thing is a
                 #: transition, not a design: everything that RENDERS reads `self.cards`.
                 cards: list | None = None,
                 mounted: dict[str, str] | None = None,
                 #: Which client's row a metered run belongs to. Defaulted rather than required so
                 #: no existing construction breaks — but a run metered under "" is a row nobody
                 #: can attribute, so the caller that has a project passes it.
                 project_name: str = "",
                 #: The project's language, so the DIALECT reaches the model. It was known all
                 #: along and never passed: the first real conversation came back in European
                 #: Portuguese to a Brazilian reader.
                 language: str = "",
                 #: Every source of the product as the view holds it — `sources.Mount`s: where each
                 #: is, why each missing one is not, what was left out, its checked module map
                 #: (#268). None when nothing is known about them, and `mounted["code"]` is then
                 #: the one source there is, rendered on the same path.
                 mounts: list | None = None,
                 #: The onboarding's documents in the context repository, `(path, what)` (#268).
                 onboarding: list[tuple[str, str]] | None = None,
                 #: The turn's reading of the map (`product/sight.py`, #268 slice 3): every concept
                 #: checked against the code mounted for it, what is stale, what is blind, and the
                 #: capabilities. None when nothing is known of the sources.
                 sight=None,
                 #: Each agreed requirement's breakdown as the module read it (#563 slice 18e) —
                 #: or None, and the index carries no breakdown column.
                 breakdowns: Breakdowns | None = None,
                 #: WHICH ROLE FILE THIS ROLE READS AS ITS INSTRUCTIONS (`org_defaults/roles/`):
                 #: `product` for the product role, `techlead_cards` when the tech-lead's harness
                 #: writes a requirement's cards (flow v2 lot 3, S3).
                 prompt_role: str = "product") -> None:
        self.prompt_role = prompt_role
        self.breakdowns = breakdowns
        self.project_name = project_name
        self.language = language
        self.agent = agent
        self.corpus = corpus or Corpus()
        self.domain = domain
        self.board = board
        #: ticket → title. Without it the role sees only NUMBERS, and it said so to the client on
        #: its first real conversation: "tenho só os identificadores dos itens, não o texto de
        #: cada um... não consigo dizer o que é duplicado, o que ficou obsoleto ou o que é
        #: urgente". A board injected as bare ids cannot support a single judgement worth making.
        self.titles = titles or {}
        #: THE BOARD AS WHOLE TICKETS — what every renderer reads. Built from `cards` when the
        #: caller has them, and reconstructed from the two legacy dicts otherwise, so one code path
        #: renders both. A ticket rebuilt from `board`/`titles` carries no `state`, which is
        #: exactly right: it says "unknown", and `_board_section` then refuses to qualify it rather
        #: than guessing from the column — the mistake that would have let "#500 está entregue" be
        #: said about a card closed as `not_planned`.
        self.cards = list(cards) if cards is not None else _cards_from_dicts(board, self.titles)
        #: what is actually readable in the workspace — `{"docs": path, "code": path}`, with an
        #: empty `code` when the source could not be checked out. The prompt is BUILT FROM THIS
        #: rather than asserting access: the role's own instructions promised the source code
        #: while the runtime handed over documentation alone, so it told a client it had verified
        #: things it had no way to open. A prompt that describes what is mounted cannot lie.
        self.mounted = mounted or {}
        self.mounts = mounts
        self.onboarding = list(onboarding or [])
        self.sight = sight
        self.agent_name = (agent_name or "").strip()
        self.name = getattr(agent, "name", type(agent).__name__)

    # ---- the three things it does ------------------------------------------------------------

    def judge_acceptance(self, *, sandbox, workspace, reply: str, delivered: str) -> str:
        """`worked` | `did-not-work` | `other` | `neither` — did the client say the delivery solved
        it? `other` is a message about something else than what was `delivered`, and like `neither`
        it settles nothing: an order about another requirement was once read as a delivery that did
        not work.

        The lexical gate keeps only what ASSERTS the thing works ("resolveu", "funcionou"). It used
        to also take "ok", "beleza", "conferi" and "testei", so "ok, entendi" closed a delivery as
        ACCEPTED and "testei" — a sentence that says somebody tested and nothing about the result —
        did the same. Both are false accepts, and a false accept is the expensive direction: the
        record then says the client signed off on something they never confirmed, which is precisely
        the claim this platform sells and must never fabricate (ADR-0021).

        BIASED TOWARDS `neither`, asymmetrically: an unanswered acceptance stays visibly open and
        costs one reminder, while a wrong `worked` closes it with a sign-off nobody gave.
        """
        prompt = self._prompt(
            "Decide ONE thing and answer with ONE word, nothing else.\n\n"
            "This person was told a delivery was ready and asked whether it solved their problem. "
            "Did their reply say it WORKS?\n\n"
            "`worked` — they said it is solved, in whatever words.\n"
            "`did-not-work` — they said it is not solved, or described something still wrong. Any "
            "remaining complaint means not solved, even alongside praise.\n"
            "`other` — their message is ABOUT SOMETHING ELSE than what was delivered, named below: "
            "another requirement, another card, an order for work to be done. \"It is not to be "
            "built yet\" says nothing of a delivery. Read this one first: a message "
            "that does not speak of what was delivered is never `did-not-work`.\n"
            "`neither` — they acknowledged you without answering (\"ok\", \"entendi\"), said they "
            "will look later, said only that they TESTED without saying the outcome, "
            "asked something, or you are not sure. WHEN IN DOUBT ANSWER `neither`: an open "
            "acceptance costs one reminder, while a wrong `worked` records a sign-off they never "
            "gave.\n\n"
            "Answer with exactly one of these words — worked, did-not-work, other or neither — "
            "as your whole reply, or alone on its final line. No punctuation, no explanation: "
            "anything else cannot be read and is treated as `neither`.",
            f"## What they were told was delivered\n{delivered[:900]}\n\n"
            f"## Their reply\n{reply[:1200]}",
            audience="team",
        )
        res = self._ask(sandbox, workspace, prompt, "product_accept")
        if not res.ok:
            log.warning("could not judge an acceptance (%s)", _failure_reason(res))
            return "neither"
        raw = _full_answer(res) or ""
        # did-not-work stays FIRST: it contains "work", so denial must precede affirmation for
        # any parse of this tuple — the exact-token parse never scans a sentence at all
        verdict = _verdict_token(raw, ("did-not-work", "worked", "other", "neither"))
        if verdict:
            return verdict
        log.warning("unparseable acceptance verdict of %d characters — leaving it open", len(raw))
        return "neither"

    def judge_same(self, *, sandbox, workspace, request: str, candidates: list[str]) -> str:
        """`none`, or the 1-based position of the candidate that IS what `request` asks for — ""
        when no verdict could be read.

        THE JUDGEMENT THE SEMAPHORE KEEPS OUT OF ITSELF (ADR-0051 D8). A proposal waited for its
        yes while something else was saved for the product; before it is written, the few saved
        items that share its words are put here — AFTER the semaphore is released, and never
        while it is held (`semaphore.refuse_a_model_here` in `_ask` refuses that outright).

        BIASED TOWARDS `none` FOR WHAT IS MERELY RELATED. Answering "the same" links the person
        to a record in place of what they asked for; a related-but-different request wrongly
        folded into another is a request lost, while a real twin written twice is a visible card
        or text one close away. The candidates carry what was saved and nothing about who asked
        for it — there is nothing here to repeat to anybody."""
        listed = "\n".join(f"{n}. {text[:300]}" for n, text in enumerate(candidates, 1))
        prompt = self._prompt(
            "Decide ONE thing and answer with ONE token, nothing else.\n\n"
            "A request was waiting for its confirmation while the items below were recorded for "
            "this product. Is the request THE SAME work as one of them — the same thing asked for "
            "again, not merely related, not a part of it, not a follow-up to it?\n\n"
            "Answer with that item's number if it is the same as that item, or `none` if it is "
            "the same as none of them. WHEN IN DOUBT ANSWER `none`.\n\n"
            "Answer with exactly one number or the word none, as your whole reply or alone on "
            "its final line. No punctuation, no explanation.",
            f"## The request\n{request[:1200]}\n\n## Recorded just now\n{listed}",
            audience="team",  # a verdict for the platform, never shown to a person
        )
        res = self._ask(sandbox, workspace, prompt, "product_same")
        if not res.ok:
            log.warning("could not judge whether a request was just recorded (%s)",
                        _failure_reason(res))
            return ""
        raw = _full_answer(res) or ""
        verdict = _verdict_token(raw, ("none", *(str(n) for n in range(1, len(candidates) + 1))))
        if not verdict:
            log.warning("unparseable same-request verdict of %d characters", len(raw))
        return verdict

    def survey(self, *, sandbox, workspace, areas: list[str], layout: str = "") -> ProductAnswer:
        """The brownfield first pass: read what exists and report OBSERVATIONS (see brownfield.py).

        Never asks for requirements. The prompt is explicit that a reading of the code is not a
        decision, because a model asked to "write the requirements" from a codebase will happily
        produce confident promises nobody ever made."""
        from beeverforge.product.brownfield import Baseline

        prompt = self._prompt(
            "This product's requirements have never been written down, and the code already "
            "exists. Survey it and report WHAT THE SYSTEM APPEARS TO DO — observations, not "
            "requirements. You are not deciding anything and you must not phrase anything as a "
            "commitment: a behaviour you find may be an accident or a bug, and you usually cannot "
            "tell which. Classify each by evidence: `asked` if you can point at an issue or PR "
            "where a person asked for it, `tested` if a test asserts it, `code` otherwise. Look "
            "for the `asked` tier deliberately — it means reading history, not just code, and it "
            "is the only tier that carries real provenance. Say what you did NOT cover, and list "
            "what the code could not answer.",
            (layout + "\n\n" if layout else "")
            + "## Areas to survey in this pass\n"
            + "\n".join(f"- {a}" for a in areas or ["(the whole repository)"]),
            _SURVEY_SCHEMA,
        )
        res = self._ask(sandbox, workspace, prompt, "product_survey")
        if not res.ok:
            return ProductAnswer(ok=False, raw=res.raw_output or "", error=_failure_reason(res),
                                 harness_failed=True)
        raw = _full_answer(res)
        try:
            baseline = Baseline.model_validate_json(extract_json(raw))
        except Exception as exc:  # noqa: BLE001
            return ProductAnswer(ok=False, raw=raw,
                                 error=f"the survey could not be read ({type(exc).__name__}); "
                                       f"nothing was written")
        if not baseline.observations:
            return ProductAnswer(ok=False, raw=raw,
                                 error="the survey found nothing to record")
        return ProductAnswer(ok=True, raw=raw, baseline=baseline)
        return ProductAnswer(ok=True, baseline=baseline, raw=raw)

    def ask_json(self, *, sandbox, workspace, prompt: str, phase: str) -> dict | None:
        """A read-only prompt whose answer is a JSON object, or None when it could not be read.

        None rather than an empty dict: the callers treat "could not read" as the safest verdict,
        and an empty dict would look like a parsed answer with every field defaulted."""
        import json

        res = self._ask(sandbox, workspace, self._prompt("", prompt), phase)
        if not res.ok:
            return None
        raw = _full_answer(res)
        try:
            parsed = json.loads(extract_json(raw))
        except Exception as exc:  # noqa: BLE001 — a model that answered in prose, usually
            log.info("%s: the answer for %s was not JSON (%s) — treated as no answer",
                     self.name, phase, exc)
            return None
        return parsed if isinstance(parsed, dict) else None

    # ---- plumbing ----------------------------------------------------------------------------

    #: The board, as the role sees it: `{ticket: column}`, injected by the caller. NEVER fetched
    #: from inside the agent.
    #:
    #: An agent with a terminal WILL reach for `gh project item-list` when it wants to know what is
    #: in progress — that is the obvious move, and it costs 303 GraphQL points per call (the CLI
    #: bills one request PER CARD), uncapped, as many times as it feels like looking. The platform
    #: reads the board ONCE, cheaply (1 point), and hands the answer over. Same architecture as the
    #: knowledge layer: deterministic context injected beforehand beats an agent exploring at
    #: runtime — cheaper, faster, and reproducible.
    def _bundle_section(self) -> list[str]:
        """The knowledge bundle, and — the load-bearing half — what its authority is NOT.

        WIRING THIS ROLE TO THE BUNDLE IS WHY THE BUNDLE EXISTS. Until now it reached the coding
        agent and nobody else: `beeverforge/product/` contained zero reads of it, while citing the
        knowledge layer as the precedent for injecting context deterministically (the comment four
        lines above this one). A map nobody with a question can open is a map that answers none.

        AND THE SENTENCE THAT KEEPS IT SAFE IS `brownfield.py`'S, NOT A NEW ONE. A concept says
        what the code DOES — bugs, accidents and behaviour nobody chose included. A requirement
        says what MUST be true. *"Turning the second into the first freezes bugs into promises:
        once a behaviour is an accepted requirement the factory DEFENDS it, so the fix that should
        follow reads as a violation of what the product committed to."* So the section below states
        the tier explicitly, the way the domain glossary already states its own: a concept is
        evidence about today, never a commitment, and a concept that contradicts an accepted
        requirement loses to the requirement and the contradiction is worth raising.

        ONLY WHEN IT IS ACTUALLY THERE. A project whose context repository holds no bundle yet —
        every project before its first backfill — must not be told to open a file that does not
        exist. That is the defect `_sources_section` below was written for, one artifact along:
        told it had something it did not hold, the role either guesses or refuses, and both cost a
        conversation.

        AND THE MOUNT IS WHAT ANSWERS THAT, not a check here. Every path in `mounted` is relative
        to the workspace root the AGENT stands in; this method runs in the orchestrator's process,
        which stands somewhere else, so asking the filesystem here about `docs/.okf` answers about
        the worker's cwd — False on every project that has a bundle, a section dead everywhere
        while looking wired. `module.py::mounted` holds the absolute path and reports the key only
        when the door is really on disk, which is the same promise that dict already makes about
        the source code: a prompt built from what is mounted cannot lie.
        """
        from beeverforge.knowledge.okf import OKF_INDEX_FILE

        where = self.mounted.get("okf") or ""
        if not where:
            return []
        return [
            "",
            "# What the code itself says (the knowledge bundle)",
            "",
            f"`{where}/{OKF_INDEX_FILE}` indexes what a machine read out of the source code: what "
            "each area does, the rules it enforces, and what could NOT be established. Every rule "
            "cites `file:line`, and every citation was checked against the code before it was "
            "written — a claim that could not be anchored was dropped and recorded as a gap. Open "
            "the concepts the question needs; do not read them all.",
            "",
            "**It describes what the system DOES. It promises nothing.** This is the same "
            "distinction the requirements carry between `observed` and `accepted`, and it matters "
            "for the same reason: code contains bugs, accidents, and behaviour nobody ever chose. "
            "Treating a concept as a commitment would make the factory defend a defect as though "
            "the product had promised it.",
            "",
            "So: **never turn a concept into an accepted requirement**, and never tell anyone the "
            "product guarantees something because a concept describes it. When a concept "
            "contradicts an accepted requirement, the REQUIREMENT wins — and say so, because that "
            "contradiction is usually either a bug worth fixing or a promise worth correcting.",
            "",
            "The bundle's own **gaps** section is information, not noise: it is the list of things "
            "the code could not answer, which is exactly the list a person can.",
        ]

    def _system_section(self) -> list[str]:
        """Where the system map is (ADR-0052 D17, #268 slice 2) — and only when it is there, by the
        rule `_bundle_section` states: `mounted` reports the key when the door is on disk.

        NAMED, NOT TAUGHT. This says where the map of the whole product lives and what its
        authority is — and, since #268's third slice, where the flows across services are: the one
        concept a question that spans services opens first, whose sources cite the code of every
        part (ADR-0052 D19). How much more of the prompt that earns is for the evaluation battery
        to measure."""
        from beeverforge.knowledge.system.render import INDEX_FILE

        where = self.mounted.get("system") or ""
        flows = self.mounted.get("flows") or ""
        if not where and not flows:
            return []
        lines = ["", "# The system across the product's sources"]
        if where:
            lines += [
                "",
                f"`{where}/{INDEX_FILE}` maps the whole product: its components, the APIs, events "
                "and databases between them, and — first — what the map could not derive. "
                "`api.yaml`, `schema.yaml` and `adr-index.yaml` beside it hold the details. A "
                "machine derived it from what the repositories declare, and every entry cites a "
                "file and a commit: it says where to look, and the code says what is true."]
        if flows:
            # THE FLOWS ACROSS SERVICES (#268 slice 3, ADR-0052 D19): one concept per flow, whose
            # sources cite the code of every service it crosses — the file a question that spans
            # services opens first, and checked this turn like every concept
            lines += [
                "",
                f"`{flows}/index.md` lists the flows that cross services — each a concept of its "
                "own, observed by a machine from a requirement that names several repositories: "
                "it walks the components and interfaces between them and cites the code of every "
                "part. When a question spans services, open its flow first, then the code of each "
                "part it cites — and say what each part does, never where it is."]
        return lines

    def _capabilities_section(self) -> list[str]:
        """The product's business capabilities (ADR-0052 D19, #268 slice 3): the confirmed ones as
        the product's word, the observed ones as observations, and every link that no longer holds
        said beside the capability it breaks (`capabilities.prompt_lines`, rendered by the module,
        which holds the files)."""
        return list(getattr(self.sight, "capabilities", None) or [])

    def _blind_spots_section(self) -> list[str]:
        """Where the map is thin, said out loud (ADR-0052 D20–D21, #268 slice 3): a source with
        no bundle or no code, the code no concept describes, what a bundle or the system map says
        it could not establish — and what this turn's check found no longer matching the code
        mounted for it.

        WHAT WAS LEFT OUT COMES FIRST AND IS NEVER CUT (D20 as amended, #1460): one line per
        source, `sight.withheld`, for the descriptions removed from this turn's view — the role
        cannot see them, so this is the only place it learns which areas it must read the code of.
        The rest is bounded by `sight`, the cut counted here. A view that is not the turn's own has
        nothing removed, and there each stale concept is named STALE, as before."""
        sight = self.sight
        withheld = list(getattr(sight, "withheld", None) or [])
        if sight is None or not (sight.blind or sight.left_out or withheld):
            return []
        lines = ["", "# Where the map is thin (checked against the code mounted for this turn)",
                 "",
                 "Say it, in one short clause and only when it changes what the person should "
                 "believe, whenever an answer rests on one of these — \"that part has not been "
                 "described yet; I am going by how it works today\" — and never give it more "
                 "confidence than that. A description that no longer matches the code was left "
                 "out of what you read: for those areas, open the code. A concept named STALE "
                 "here no longer matches the code: never state what it says as what the product "
                 "does today; open the code, and say the description is out of date if you "
                 "mention it.", ""]
        lines += [f"- {line}" for line in withheld]
        lines += [f"- {line}" for line in sight.blind]
        if sight.left_out:
            lines.append(f"- … and {sight.left_out} more, cut to keep this short — the bundles' "
                         f"and the system map's own `index.md` list every one")
        return lines

    def _sources_section(self) -> list[str]:
        """Where the documentation and the code actually are — or that the code is not there.

        Said explicitly because the alternative already happened: told it had "read access to the
        source code" while holding only the requirements folder, the role could either guess or
        refuse. It refused, which was right, and the refusal cost a client conversation.

        The section describes the LANDING POINT too, not only the two paths. She arrives at a root
        holding two symlinks and nothing else (`module._workspace` — copying two checkouts on every
        message is not an option), which is an unusual place to stand: two odd entries and no files
        is precisely the listing she has read as "there is nothing here".

        EVERY SOURCE OF THE PRODUCT, AND EVERY ONE MISSING WITH WHY (#268, ADR-0052 D16). A product
        is N repositories; each mounted one is listed with the repository it is, and each that
        could not be is named with the reason — unreachable, not authorised, not declared — so the
        role says "I could not open the notifications service" instead of concluding it does
        nothing. ONE RENDERING FOR ONE SOURCE OR TWENTY: a caller that knows only `mounted["code"]`
        is rendered as a product of that one source."""
        docs = self.mounted.get("docs") or "."
        mounts = self.mounts
        if mounts is None:
            code = self.mounted.get("code") or ""
            mounts = [SimpleNamespace(repo="", path=code, why="", own=True, left_out=())] \
                if code else []
        present = [m for m in mounts if m.path]
        absent = [m for m in mounts if not m.path]
        missing: list[str] = []
        if absent:
            missing = ["", "**These repositories of the product could NOT be opened for this "
                           "conversation** — when a question lands in one of them, say you could "
                           "not look, and never conclude anything about code you did not see:"]
            missing += [f"- `{m.repo}` — {m.why}" for m in absent]
        # THE HONESTY WAS RIGHT AND THE ADDRESSEE WAS WRONG. Told only that the code was missing,
        # she wrote to a CLIENT: "o que está montado para mim veio vazio… preciso que alguém me
        # devolva esse acesso" — machinery he does not know exists, and a support task he cannot
        # possibly do. The product owner: "a PO saying that to the client makes no sense; she
        # should be asking the factory for help."
        # So the prompt now says who is already handling it, and forbids the ask.
        not_the_client = [
            "**Do NOT ask the person to restore your access, and do not describe how you are "
            "assembled.** They bought a product that needs no developer; handing them a support "
            "task breaks that promise in one sentence. The platform has already raised this with "
            "the team — it opens a ticket the moment it happens — so the true and complete thing "
            "to say is one clause: you could not open that code to check, so what follows comes "
            "from what is written rather than from having read it, and the team already knows. "
            "Then answer the question with what you DO have."]
        if not present:
            return (["", "# What you can open",
                     f"- the documentation repository, at `{docs}/` — requirements, domain notes",
                     "- **NOT the source code.** It could not be checked out for this "
                     "conversation. Say so plainly if somebody asks what the product does today: "
                     "you cannot verify behaviour you cannot read, and guessing is worse than "
                     "saying you do not know."] + missing + [""] + not_the_client
                    + _CLAIM_MUST_BE_EARNED)
        lines = ["", "# What you can open",
                 f"- the documentation repository, at `{docs}/` — requirements, domain notes",
                 "- **the product's source code**, one directory per repository it is built from "
                 "— read it to understand. A claim about what the product does today is worth "
                 "far more when you have opened the file than when you inferred it from a "
                 "title. Say what the product does, never the file or the repository it is in: "
                 "they are for you, not for the person you are talking to:"]
        for m in present:
            what = f"the repository `{m.repo}`" if m.repo else "the product's source code"
            lines.append(f"  - `{m.path}/` — {what}"
                         + (", this project's own" if m.own and m.repo and len(present) > 1
                            else "")
                         + (f"; left out of this checkout, as holding only pictures, fonts, "
                            f"archives or binaries: {', '.join(f'`{d}/`' for d in m.left_out)}"
                            if m.left_out else ""))
        where = ", ".join(f"`{m.path}/`" for m in present)
        lines += [f"You stand at the root of these, and they hold REAL FILES — open them. The "
                  f"root itself carries no files of its own, so a short listing there is a "
                  f"HEALTHY mount and never an empty one: everything is one level in, under "
                  f"`{docs}/` and {where}. If a listing surprises you, that is a reason to open "
                  f"something, not a finding to report.",
                  "All of them are read-only: what you write goes through a pull request, never "
                  "through these directories."]
        if absent:
            lines += missing + [""] + not_the_client
        return lines + _CLAIM_MUST_BE_EARNED

    def _map_section(self) -> list[str]:
        """The top of the map: each source's module map, CHECKED, and the documents the onboarding
        wrote (#268, ADR-0052 D14, D18).

        The module map reached the coding agent and nobody else, though it is the cheapest true
        thing the platform knows about a repository; the onboarding wrote the architecture, the
        invariants, the open questions and the survey into this role's own context repository, and
        nothing told it they were there. Both are NAMED, never inlined: the prompt carries the top
        of the map, and the role goes down a level when the question needs it.

        A MAP IS NAMED ONLY WHEN IT WAS CHECKED against the code mounted for its source this turn
        (`sources.module_map`); one that no longer matches is named as not given, with why — the
        blind spot said out loud (D21)."""
        mapped = [m for m in (self.mounts or []) if m.path]
        if not mapped and not self.onboarding:
            return []
        lines = ["", "# The map: where to look in each repository, and what was written about it"]
        if mapped:
            lines += ["", "Each repository's module map — its modules, what each is for, what it "
                          "depends on — drawn by a machine from the code and CHECKED against the "
                          "code mounted above before this conversation. It says where to look; "
                          "the code says what is true, so open the code before you assert "
                          "behaviour."]
            for m in mapped:
                name = f"`{m.repo}`" if m.repo else "the source code"
                lines.append(f"- {name}: `{m.map}` — checked, it matches `{m.path}/`" if m.map
                             else f"- {name}: {m.map_why or 'no module map is given'}. What you "
                                  f"say about it comes from reading its code, so say how you "
                                  f"know.")
        if self.onboarding:
            lines += ["", "What the onboarding wrote into the documentation repository — drafts "
                          "read from the code, which people may since have corrected; where one "
                          "disagrees with a requirement, the requirement wins:"]
            lines += [f"- `{path}` — {what}" for path, what in self.onboarding]
        return lines

    #: How many card titles per column reach the prompt. Raised from 40 after a real backlog of 52
    #: hid twelve cards from the product role — which noticed the gap, could not see WHY, and asked
    #: the client for board access it already had. A title is ~60 characters, so covering a real
    #: backlog costs a few hundred tokens; being blind to a fifth of it costs a wrong plan.
    #: `Done` is exempt and stays counted-only: 190 finished titles answer no question anybody asks.
    _TITLES_PER_COLUMN = 120

    #: Which cards are parked on a person, `{ref: parked.Parked}` (#482) — or the tech-lead's
    #: recommendation alone — set by the module once it has read them (`ProductModule._role`);
    #: `None` when they could not be read, and the board section says so; `NOT_ASKED` when nobody
    #: asked, and nothing is said.
    parked: dict[str, Parked | str] | None | _NotAsked = NOT_ASKED
    #: Where this project's design records live (`design_records.Home.rule`), told with a
    #: breakdown — set by the module; "" when it is not known, and nothing is said
    records_rule: str = ""

    def _facts_section(self) -> list[str]:
        """The facts as FILES — the board whole, the open loops, the decisions register (#33).

        THE BOARD SECTION ABOVE IS A BUDGETED RENDERING and says so; this is where the cut is
        undone. `Done` is numbers alone there, a long column loses its titles, and what the role
        asked people to decide reaches the prompt only as the one-line `pending` summary. The
        tech-lead outgrew exactly this (#169) and moved its facts to files the harness greps
        (ADR-0041); the product role's docs and code were files already, and now so are these.

        ONLY WHEN THE PACK IS REALLY THERE, and the MOUNT decides — not a filesystem check here,
        for the reason `_bundle_section` gives: this method runs in the orchestrator's process,
        and a path in `mounted` is relative to a root the agent stands in and this process does
        not. `module.py::_with_facts` reports the key only when the manifest is on disk.
        """
        where = self.mounted.get("facts") or ""
        if not where:
            return []
        return [
            "",
            "# The facts, as files (the board whole, what is waiting, what was decided)",
            "",
            f"`{where}/README.md` lists them and names what could NOT be read. `{where}/board.md` "
            "is the board WHOLE — every card, every title, every state — where the board section "
            "above is a budgeted rendering of the same reading: when a question turns on a card "
            "that section omitted, open the file. "
            f"`{where}/loops.md` is what you are waiting on a "
            f"person for, with when and whether it was chased; `{where}/decisions.md` is the "
            "register of every decision you asked somebody for. OPEN is still theirs to take; "
            "REPLIED means they wrote again and NO decision is recorded, so it may be asked "
            "again; ANSWERED means an answer is written down, in the place the line names.",
            "",
            "A file the README lists as a FAILED READ is not an absence: say the platform could "
            "not look, never that there was nothing. Open the file the question is about; do not "
            "read them all.",
        ]

    def _board_section(self) -> list[str]:
        """The board as prose the model can reason over, grouped by column.

        THE BUDGET MAY DROP A TITLE. IT MAY NEVER DROP AN IDENTITY. That is the rule this section
        was rebuilt around, and it comes from a real answer: asked whether the work could start,
        the role said it could not tell what had become of #511 or #492 — "não sei se foram
        fechados, movidos ou renumerados" — because `Done` was rendered as a COUNT and nothing
        else. Both were in `Done`; one of them she had closed herself the day before. A cut that
        removes the answer is not economy, it is information loss under a nicer name.

        So a number always survives, a title is what the budget takes, and the cut says which it
        was. For 200 finished cards that is ~800 characters against the ~12.000 the titles would
        cost: the economy that motivated the original cut is kept almost whole.

        AND IDENTITY NEVER TRAVELS WITHOUT ITS QUALIFIER. Printing the ids alone would have been
        worse than the blindness: the model could then assert "#500 está entregue" about a card
        closed as `not_planned` — the exact sentence `Ticket.delivered` exists to prevent, and
        which is enforced on the SWEEP's path and was absent here. A card whose state is unknown
        (a caller that passed only the legacy dicts) is printed WITHOUT a verdict rather than with
        a guessed one: the column is not the state, and this repository has two triage rules
        (`done-but-open`, `closed-elsewhere`) precisely because they diverge.
        """
        if self.cards is None:
            return ["", "# The board",
                    "The board could not be read just now — say so if somebody asks about "
                    "status, and do not guess what is where."]
        if not self.cards:
            return ["", "# The board", "The board is empty."]
        by_column: dict[str, list] = {}
        for card in sorted(self.cards, key=lambda c: c.number):
            by_column.setdefault(card.column or "(no column)", []).append(card)
        from beeverforge.product.board_claims import PAST_RULE

        lines = ["", "# The board (already read for you — do NOT run any command to fetch it)",
                 f"This is the board AS READ FOR THIS MESSAGE — {len(self.cards)} cards. A card "
                 f"absent from it is absent from this reading, which is not the same as absent "
                 f"from the product: say the first, never the second.", PAST_RULE]
        lines += self._parked_unread()
        for column, cards in sorted(by_column.items(), key=lambda kv: -len(kv[1])):
            lines.append(f"\n## {column} ({len(cards)})")
            done_col = column.lower().startswith("done") or column.lower() in _DONE_COLUMNS
            # `Done` keeps the economy that motivated the original cut — its titles would cost more
            # than every other column together and answer no question anybody asks — but it keeps
            # the NUMBERS, because "what happened to #511?" is a question a product owner is asked
            # constantly and could not answer at all.
            if done_col:
                lines.append("(titles left out to save space; the numbers stay. Unmarked means "
                             "finished and delivered — only what contradicts that is marked.)")
                lines.append("- " + " · ".join(
                    f"#{c.number}{self._outcome(c, in_done=True)}{self._parked(c)}"
                    for c in cards))
                continue
            for c in cards[:self._TITLES_PER_COLUMN]:
                title = (c.title or "").strip()
                lines.append(f"- #{c.number}{self._outcome(c)}{self._parked(c)}"
                             + (f" — {title}" if title else ""))
            if len(cards) > self._TITLES_PER_COLUMN:
                # SAY WHY IT IS CUT, AND CUT ONLY THE TITLE. The old line was "(+12 outros nesta
                # coluna)" and nothing more, so the role could not tell "I am not allowed to see
                # these" from "the prompt truncated them" — and asked the client for board access
                # it already had. Now the ids of the remainder are still there, so the cut costs
                # description and never existence.
                rest = cards[self._TITLES_PER_COLUMN:]
                lines.append(
                    f"- (+{len(rest)} more in this column with the title left out for this "
                    f"prompt's budget, NOT for lack of access — their numbers follow and you can "
                    f"talk about them: "
                    + " · ".join(f"#{c.number}{self._outcome(c)}{self._parked(c)}"
                                 for c in rest) + ")")
        return lines

    def _parked_unread(self) -> list[str]:
        """The line saying the parked cards could not be read — none when they were, or when
        nobody asked (#482)."""
        return [_PARKED_UNREAD] if self.parked is None else []

    def _parked(self, card) -> str:
        """The parked mark of `card` (#482) — `""` unless its job is parked on a person. WHATEVER
        ITS COLUMN SAYS: the board reads a parked card where its job left it, "In progress", and
        the role then told the person it was being built. What the stop means, never the
        tech-lead's diagnosis (ADR-0052 D10); the budget never cuts it, as it never cuts a
        number."""
        if not isinstance(self.parked, dict) or str(card.number) not in self.parked:
            return ""
        return _PARKED_CLIENT

    @staticmethod
    def _outcome(card, *, in_done: bool = False) -> str:
        """What is TRUE about this card beyond where it sits — or "" when it matches expectation.

        THE EXCEPTION IS WHAT IS PRINTED, and both halves of that are deliberate.

        COST: annotating all 203 finished cards with "(fechado: entregue)" cost 5.700 characters
        in every prompt — seven times what was claimed for it, against the ~12.000 the titles would
        have cost. Marking only what CONTRADICTS the column brings it back to ~1.700 while saying
        strictly more, because an unmarked card in `Done` now means something.

        VOCABULARY: it also stopped putting `fechado` in front of the role two hundred times a
        turn. That word is in `voice._CLAIMED_DONE`, so the prompt was priming her to echo the
        exact token the false-claim detector watches for — a trap of our own making, one day after
        `escrito` had to leave that list for the same reason.

        Never inferred from the column: `close_card` closes a ticket without moving its card, and
        the board's own automation moves cards without anyone closing the ticket. `triage` has a
        rule for each direction (`done-but-open`, `closed-elsewhere`) because both really happen —
        so in `Done` an OPEN card is the exception, and elsewhere a CLOSED one is.
        """
        state = getattr(card, "state", "") or ""
        if not state:
            return ""                      # unknown: a caller that passed columns and titles only
        if in_done:
            if state != "closed":
                return " (still open)"             # triage's `done-but-open`
            return "" if getattr(card, "delivered", False) else " (cancelled)"
        if state == "closed":
            return " (delivered)" if getattr(card, "delivered", False) else " (cancelled)"
        return ""

    def _breakdown_column(self) -> dict[int, str] | None:
        """Each agreed requirement's breakdown, in the index's words — or None when the module
        handed none. The cards are those whose `## Source` executes it, read by the breakdown's own
        `_executing` from the board this role already holds: the open ones carry its work, a closed
        one delivered its part or was cancelled, and each is said as such — the breakdown reuses a
        closed carrier, so a delivered requirement read as "none filed" would be offered again
        (review of #629). Whether one runs is the engine's answer, or unknown."""
        if self.breakdowns is None:
            return None
        from beeverforge.contracts.refs import ref_label
        from beeverforge.contracts.waiting import as_titled
        from beeverforge.product.module import _executing
        from beeverforge.product.unfiled_waits import known_to, parts_awaited

        running = self.breakdowns.running
        awaited = parts_awaited(self.cards, known=known_to(self.corpus))
        out: dict[int, str] = {}
        for r in self.corpus.promises():
            by_state: dict[str, list[str]] = {"cards": [], "delivered": [], "cancelled": []}
            for card in _executing(self.cards, r.number):
                state = ("cards" if str(getattr(card, "state", "") or "open") != "closed"
                         else "delivered" if getattr(card, "delivered", False) else "cancelled")
                by_state[state].append(ref_label(str(card.number)))
            said = []
            if running is not None and r.number in running:
                said.append("running now")
            said += [f"{state} {', '.join(refs)}" for state, refs in by_state.items() if refs]
            if not said:
                said.append("none filed" if running is not None else "no open cards")
            if running is None:
                said.append("whether one is running is unknown")
            # WHAT HAS NO CARD YET, beside the cards that carry the rest: "its work is already in
            # cards …" was the answer about a requirement with a part nobody had filed
            lacks = {as_titled(t): t for t in self.breakdowns.missing.get(r.number, ())}
            execute = _executing(self.cards, r.number)
            lacks |= {as_titled(p.title): p.title for p in awaited if p.requirement == r.number}
            named = {as_titled(getattr(c, "title", "")) for c in execute}
            lacks = [title for key, title in lacks.items() if key not in named]
            if lacks:
                said.append("INCOMPLETE, no card yet for " + ", ".join(f"“{t}”" for t in lacks)
                            + " (the breakdown asked for again files only that)")
            said += _outcomes_said(self.breakdowns.outcomes.get(r.number, ()))
            out[r.number] = "; ".join(said)
        return out

    def _prompt(self, instruction: str, body: str, schema: str = "") -> str:
        """The role's instructions, the task, what the product holds, and `body`."""
        parts = [role_prompt(self.prompt_role) or _FALLBACK]
        if self.agent_name:
            parts += ["", f"# Your name\n\nYou are called {self.agent_name}. People in the "
                          f"channel address you by it. Use it naturally when it helps — signing "
                          f"off, or when several people are talking — and never refer to yourself "
                          f"in the third person."]
        column = self._breakdown_column()
        parts += ["", "# Task", instruction]
        parts += ["", "# Requirements index (where to look — open the files that matter)",
                  requirement_index(self.corpus, breakdowns=column), *self._open_questions_said()]
        if column is not None:
            parts += ["", _BREAKDOWN_COLUMN]
        parts += [*self._board_section(), *self._sources_section(), *self._map_section(),
                  *self._bundle_section(), *self._facts_section(), *self._system_section(),
                  *self._capabilities_section(), *self._blind_spots_section()]
        if self.domain is not None and self.domain.facts:
            from beeverforge.product.domain import glossary_index

            parts += [
                "",
                "# What we have been told about this business",
                glossary_index(self.domain),
                "",
                # NOBODY IS NAMED (#266 slice 4, ADR-0051 D9). This said "say who told you",
                # and the index carried who: a fact learned in one conversation is used in every
                # other, so its teller's name crossed into conversations they were never in. The
                # record keeps its source — the file says who, for whoever maintains it — and what
                # crosses is that it was told, not confirmed.
                "`confirmado` may be stated as fact. `aprendido` came from a conversation and is "
                "never authoritative — when you use one, say it is what you were told in a "
                "conversation and has not been confirmed, and NEVER say who told you: the files "
                "record a source for whoever maintains them, and that person may not be in this "
                "conversation. If it contradicts a requirement, the requirement wins and the "
                "contradiction is worth raising.",
            ]
        parts += ["", body]
        if schema:
            parts += ["", schema]
        return "\n".join(parts)

    def _open_questions_said(self) -> list[str]:
        """The requirements whose agreement waits for an answer, IN THE PROMPT and not only in the
        index: the role offered one for agreement with six questions open, from a file that said
        `proposed`."""
        from beeverforge.product import known

        lines = known.open_lines(self.corpus)
        return ["", *lines] if lines else []

    def _ask(self, sandbox, workspace, prompt: str, phase: str):
        """Every model call the ROLE makes passes through here — which is why the metering lives
        here. (A conversation's summary does not: it runs in a room of its own, `cards.in_a_room`,
        which meters and checks the turn's stop the same way.)

        ADR-0024 §5: before today the product role's runs were the ONLY agent invocations in the
        platform with no telemetry at all. A scan of 500 rows found `executor` and `repair` and
        zero product turns, so nobody could say what a conversation with her costs — while the
        product is sold on being token-efficient. Injecting conversation history makes each turn
        bigger and is supposed to make it cheaper (she stops re-reading the repositories to
        recover what she should have remembered). That trade has to be MEASURED, not asserted,
        and it cannot be measured retroactively from rows that were never written.

        AND NEVER UNDER THE PRODUCT'S SEMAPHORE (ADR-0051 D8). The lock on what becomes work is
        for a comparison and a write; a model call under it would hold every other write of the
        product for as long as the model takes. Every product model call passes here, so here is
        where it is refused — loudly, as `ModelUnderSemaphore`."""
        from beeverforge.product import stop, streaming
        from beeverforge.product.semaphore import refuse_a_model_here

        refuse_a_model_here(phase)
        # A STOPPED TURN ASKS NOTHING MORE (#1016): the model is not called for a turn the person
        # already ended, whichever of its calls this is
        stop.checkpoint()
        started = time.monotonic()
        # THE ANSWER IS LISTENED TO while it is written (#1030) — and only the answer's: a judge
        # or a draft has no reader. THE TURN'S STOP IS LENT TO EVERY CALL, a draft's as the
        # answer's (#1016). With nobody listening and no stop in play this is a no-op.
        with streaming.listening(phase):
            res = self.agent.ask(sandbox=sandbox, workspace=workspace, prompt=prompt,
                                 phase=phase)
        # METERED BEFORE THE STOP IS HEARD: a run a person ended spent what its stream says it
        # spent, and a cost nobody counts is a cost nobody sees
        self._meter(res, phase, wall_s=round(time.monotonic() - started, 2),
                    prompt_chars=len(prompt))
        # …AND AFTER IT: the model finished as the person pressed Stop, with a marker in its
        # answer — nothing of it is read, drafted or staged
        stop.checkpoint()
        return res

    def _meter(self, res, phase: str, *, wall_s: float | None = None,
               prompt_chars: int = 0) -> None:
        meter(self.project_name, getattr(self.agent, "name", "") or "", res, phase, wall_s=wall_s,
              prompt_chars=prompt_chars)


def meter(project_name: str, harness: str, res, phase: str, *,
          wall_s: float | None = None, prompt_chars: int = 0) -> None:
    """One product model call, written to the metrics table.

    A FUNCTION, NOT ONLY THE ROLE'S METHOD, since the card judge (#383) runs on the reviewer's
    harness rather than through the role, and an unmetered judge is a cost nobody can see.

    Best-effort, like every other write to this table: a reply must never fail because the
    meter did — but a meter that silently stops is why this gap existed unnoticed.

    THE CALL IS ALSO COUNTED FOR THE TURN'S ONE LINE (`product/turn_log.py`, lot 6): every product
    model call passes here, so the number of calls, the prompt's characters and what the cache
    served add up in one place, whichever path made the call. `prompt_chars` is the prompt this
    call was handed; 0 from a caller that does not say."""
    from beeverforge.product import turn_log

    turn_log.note_call(res, prompt_chars=prompt_chars)
    try:
        from beeverforge.observability.metrics import MetricRecord
        from beeverforge.observability.registry import deployment_metrics_sink

        deployment_metrics_sink().record(MetricRecord(
            project=project_name, ticket=f"_{phase}_",
            ts=datetime.now(UTC).isoformat(), kind="agent_run", role=phase,
            harness=harness,
            cost_usd=getattr(res, "cost_usd", None),
            num_turns=getattr(res, "num_turns", None),
            # HOW LONG THE PERSON WAITED. Cost alone answered "what did it spend"; the first
            # real conversation raised the other question — 2min38s of silence — and it had to
            # be inferred from row timestamps. A number you have to reconstruct is a number
            # nobody looks at.
            wall_s=wall_s,
            input_tokens=getattr(res, "input_tokens", None),
            output_tokens=getattr(res, "output_tokens", None),
            # WHAT THE PROMPT CACHE SERVED AND WROTE (lot 6): `input_tokens` is neither
            cache_read_tokens=getattr(res, "cache_read_tokens", None),
            cache_creation_tokens=getattr(res, "cache_creation_tokens", None),
            prompt_chars=prompt_chars or None))
    except Exception as exc:  # noqa: BLE001
        log.warning("could not meter the %s run (%s)", phase, exc)


#: What may surround the verdict word without changing it — markdown, quotes, bullets, sentence
#: punctuation. `?` is deliberately absent: "approve?" is the model asking, not answering, and
#: must fall through to the caller's safe default.
_VERDICT_TRIM = " \t\"'`*_.,;:!—–-()[]{}"


def _verdict_word(line: str) -> str:
    # internal whitespace collapses to hyphens so "did not work" still reads as `did-not-work`
    return re.sub(r"\s+", "-", line.strip(_VERDICT_TRIM))


def _verdict_token(raw: str, verdicts: tuple[str, ...]) -> str:
    """The judge's one-word answer, or "" when the reply does not commit to exactly one.

    AN EXACT TOKEN, NEVER A SUBSTRING SCAN. The first parse searched for each verdict inside the
    model's COMPLETE final message, affirmation first — so "neither — this wasn't approved yet"
    contained "approve" and opened a write from a verdict the model explicitly refused to give.
    These gates must fail only in the cheap direction (ADR-0028/0029: ambiguity costs a question,
    never a write), so a verdict is read ONLY from a line that IS the verdict: the first or last
    non-empty line, stripped of punctuation, equal to one of `verdicts`. Two lines that both parse
    but disagree are ambiguity too. Everything else returns "" and the caller falls back safe.

    `verdicts` keeps negation before affirmation — "did-not-work" contains "work" — so that even
    a future scan-shaped regression meets the denial first."""
    lines = [ln for ln in (s.strip() for s in (raw or "").lower().splitlines()) if ln]
    if not lines:
        return ""
    found = {w for w in (_verdict_word(lines[0]), _verdict_word(lines[-1])) if w in verdicts}
    return found.pop() if len(found) == 1 else ""


def _full_answer(res) -> str:
    """The agent's complete final message — delegates to the shared reader.

    Kept as a name in this module because five call sites here use it, but the LOGIC lives once,
    at the source (adapters/agent/base.final_text): this workaround had been written three times
    independently, and the one consumer that never wrote it — the reviewer — was silently parsing
    truncated JSON."""
    from beeverforge.adapters.agent.base import final_text

    return final_text(res)


def _failure_reason(res) -> str:
    """Why a run failed, for the TEAM's log — never for the channel.

    The caller tells the person only that the role could not answer (#437), because the
    difference between an expired token and a crashed CLI is not something a client can act on,
    and the raw text is where infrastructure leaks into a business conversation. This text goes to
    the log and the factory's impediment, after `scrub_credentials`."""
    if getattr(res, "pause_reason", None) == "auth":
        return "the harness could not authenticate"
    if getattr(res, "pause_reason", None) == "rate_limit":
        return "the harness hit a usage limit"
    return f"the harness run failed: {(res.summary or '')[:200]}"
