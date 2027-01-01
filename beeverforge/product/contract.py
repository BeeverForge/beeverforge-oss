"""The card as a checkable contract: a Definition of Ready made mechanical
(ready-before-the-lane §2).

WHAT THE HISTORY SAID. On one real project, of 144 cards, 12 stops for a person: seven were the
builder unable to READ the material the card cited (a questionnaire, rule definitions, a table, in
the product's context repository or pasted in a comment), one a prerequisite nobody declared, one a
business decision missing, one a card too big, one a sync defect, one a red check with no log. Most
"needs refinement" was the factory unable to do the work — and every one was found by a run that
had already taken the project's lane.

THE ORDER OF CONTROLS, STRONGEST FIRST: remove the cause (the builder has the product's documents),
then THE CARD IS A CONTRACT (this module), then rehearse before committing
(`runtime/rehearsal.py`),
then measure it like a classifier (`tools/evaluate_readiness.py`), and only last stop the line when
one escapes (`runtime/endings.py::route`).

THE CONTRACT, AS DATA ON THE CARD. Each acceptance criterion carries what must be true (its text),
how it is proven (`verified_by`, written `proves_with:` in the fence: a named gate, a test the card
adds, a person's manual verification) and what it relies on (`needs:`, one list per criterion) as
RESOLVABLE REFERENCES:

    code:<path>                  a file or folder of the code repository, at the head a run checks
                                 out
    context:<path>[@<commit>]    a document of the product's context repository, at the commit the
                                 writer read it at, and in the tree the run is lent (the head as
                                 the run starts: `runtime/product_material.py`)
    requirement[:<section>]      the requirement the card executes, or one of its sections
    card:#N                      another card's delivery — A WAIT, resolved only by the decision
                                 written on the card (`depends_on`, #1025)
    attachment:<name>            a file filed with the requirement (in the context repository)
    body[:<passage>]             a passage of the card's own body
    comment[:...]                NEVER RESOLVES: a comment thread is not something a criterion
                                 can rely on; the material is filed as a document and cited
                                 instead. (What people said on the card since its last ending IS
                                 handed to its next run, as its instruction — and to the rehearsal
                                 the same: `runtime/rehearsal.py::ask`. It is read at the door,
                                 never cited.)

A bare path is a path of the code repository, else of the context repository. The deliverable is
declared too: code (the default), a document at a path of the repository (`deliverable_path:`,
a place a run may write — its folder is the card's work, and need not exist), or not for the
builder (`deliverable: document|decision`).

MEASURED, AND CORRECTED. Replayed on one real project's history, the first door refused three
quarters of the cards that had been delivered without a stop, and not one for something a person
had to supply. Its plans were grounded — every one of some 1,100 citations that named a file named
a file that was there — and the verification failed them on labels. Three rules came out of it:

  * THE UNIT OF EXISTENCE IS THE FILE. A reference that names a file resolves when the builder can
    open it — in the code repository OR the product's documents, whichever word it was written
    with (the scheme says where to look first, never where alone). A section of the requirement
    and a passage of the card are LOCATORS inside what the builder is handed whole: a writer is
    told when one does not match (`locators=True`, it fixes it in a sentence); at a start door
    and in a rehearsed plan a locator is never a missing input.
  * A CHECK IS EXECUTABLE WHEN WHAT IT NEEDS NOW EXISTS (`executable`): a gate, in the manifest; a
    test the card adds, a place a run may write — its folder is the card's work; a READING
    (`read: <path>`), the file the card writes or changes, read against the criterion by the
    review, which is how a document is proven; a person's verification, that person's acceptance.
  * ONLY WHAT THE CARD DECLARES REFUSES IT WITHOUT A REHEARSAL. A problem a pattern read off its
    prose (`readiness.Problem.inferred`) is a suspicion: at a door the card is "not born ready" and
    is rehearsed (`Contract.suspected`), never refused for the contract's letter.

ONE FUNCTION, DETERMINISTIC, NO MODEL (`validate`). The same at writing — the Tech Lead's breakdown
and every card the product role files (`product/cards.py::floor`) — and at every start door
(`runtime/ready.py`). It answers WHAT IS MISSING, each item with what is needed, where it was looked
for, who can supply it and its CAUSE (`contracts/refinement.py`): the card's content (the product
owner's, with its requester), a capability this deployment lacks (the operators'), or a true wait
(a decision about what the card waits for). It also says whether the contract is COMPLETE — every
criterion declares what it relies on and names its check, and what the card waits for is decided —
because a complete contract that resolves needs no rehearsal: the card was born ready.

WHAT IS NOT KNOWN IS NOT JUDGED. A reach the caller could not build (`None`) resolves nothing and
refuses nothing: a door that could not read the trees does not call the card wrong, it says it
could not check (`runtime/ready.py`). A writer reads the same reach the door does
(`runtime/builders_reach.py`), the code checkout included; only the part it could not read just now
is left to the door. PURE: data in, answer out, the same at writing and at starting.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from beeverforge.contracts import criteria, refinement
from beeverforge.contracts.handover import in_the_file, the_cards_tests
from beeverforge.product import readiness

log = logging.getLogger("beeverforge.product.contract")

# ── who can supply what is missing ─────────────────────────────────────────────────────────────

REQUIREMENT_AUTHOR = "requirement-author"
REQUESTER = "requester"
PRODUCT_OWNER = "product-owner"
TECH_LEAD = "tech-lead"
OPERATORS = "operators"
WHO = (REQUIREMENT_AUTHOR, REQUESTER, PRODUCT_OWNER, TECH_LEAD, OPERATORS)

# ── what can be missing (beside the start check's own kinds, `readiness.ORDER`) ─────────────────

NEED_UNRESOLVED = "need_unresolved"
NEED_IN_A_COMMENT = "need_in_a_comment"
NEED_OUT_OF_REACH = "need_out_of_reach"
#: What the card needs is in another repository the product declares: the card's to say (#1609).
NEED_IN_ANOTHER_REPOSITORY = "need_in_another_repository"
#: What the card is said to need is in the very repository it has and was read in: nothing is out
#: of reach, and what stood in the way is what the card says (#1609).
NEED_WHERE_IT_WAS_READ = "need_where_it_was_read"
CHECK_NOT_EXECUTABLE = "check_not_executable"
#: …a test named for a criterion that the end of the run could never count: a kind of file no gate
#: of the project runs, or a test already there that the project's list of its tests leaves out
NEED_TEST_NOT_RUN = "test_no_gate_runs"
NEED_TEST_NOT_LISTED = "test_not_listed"
UNSEEN_TESTS = (NEED_TEST_NOT_RUN, NEED_TEST_NOT_LISTED)
DELIVERABLE_NO_PLACE = "deliverable_no_place"
WAIT_UNDECIDED = "wait_undecided"
WAIT_CONTRADICTED = "wait_contradicted"
#: INPUT MATERIAL THE CARD SAYS WAS SUPPLIED AND NOBODY SUPPLIED: "the supplied LG-07 CSV files",
#: named by the card, in no place the builder will look (`supplied`). The requester's to supply.
NEED_NOT_SUPPLIED = "need_not_supplied"
#: A CRITERION NOTHING CAN PROVE, as the rehearsal found it: no test, no gate, no reading and no
#: person can show it is met (`runtime/rehearsal.py`, `UNPROVABLE`). The card's content.
NEED_UNPROVABLE = "need_unprovable"

#: The schemes a reference is written in.
SCHEMES = ("code", "context", "requirement", "card", "attachment", "body", "comment")

#: Who supplies what each start-check kind lacks, and its cause.
_READINESS_OWNERS = {
    readiness.EARLIER_TEXT: (PRODUCT_OWNER, refinement.CARD_CONTENT),
    readiness.NOT_CODE: (PRODUCT_OWNER, refinement.CARD_CONTENT),
    readiness.UNCITED_MATERIAL: (REQUESTER, refinement.CARD_CONTENT),
    readiness.NO_CHECK: (TECH_LEAD, refinement.CARD_CONTENT),
    readiness.MANUAL_UNACCEPTED: (REQUESTER, refinement.CARD_CONTENT),
    # proof at the source: a criterion nothing says how to prove is the card's, refined with the
    # product owner; one a role wrote with no proof is its writer's; a proof this project cannot
    # run is a capability the deployment lacks — the operators', never the requester's to fix
    readiness.NO_PROOF: (PRODUCT_OWNER, refinement.CARD_CONTENT),
    readiness.NO_PROOF_NAMED: (TECH_LEAD, refinement.CARD_CONTENT),
    readiness.PROJECT_GAP: (OPERATORS, refinement.PLATFORM_CAPABILITY),
}

#: The folder of the code repository a card may never write: the forge refuses a push that touches
#: it (the executor's role says why), so a document there has no place the builder can deliver.
_NEVER_WRITTEN = (".github/workflows/",)


@dataclass(frozen=True)
class Missing:
    """ONE THING A CARD NEEDS AND DOES NOT HAVE IN THE BUILDER'S REACH — as data a door routes and
    a person is told: what is needed, where it was looked for, who can supply it, its cause, the
    criterion it is for (1-based; 0: the card as a whole), and a proposed wording of the correction
    when one can be drafted. `card` is the card a wait is for."""

    needed: str
    looked: tuple[str, ...] = ()
    who: str = PRODUCT_OWNER
    cause: str = refinement.CARD_CONTENT
    kind: str = NEED_UNRESOLVED
    criterion: int = 0
    proposed: str = ""
    card: str = ""
    #: what the project lacks, for a start check's project gap (`readiness.GAP_CAUSES`, proof at
    #: the source) — said in the person's language with the start check's own sentence
    causes: tuple[str, ...] = ()
    #: what the platform's own sentence for `kind` (`_NEEDS`) is filled with, `(name, value)` — so
    #: it is said again in the language of whoever reads it
    what: tuple[tuple[str, str], ...] = ()
    #: the repository that holds what is needed, when the rehearsal named another than the one
    #: it read; `""` otherwise
    repository: str = ""

    def as_dict(self) -> dict:
        return {"needed": self.needed, "looked": list(self.looked), "who": self.who,
                "cause": self.cause, "kind": self.kind, "criterion": self.criterion,
                "proposed": self.proposed, "card": self.card, "causes": list(self.causes),
                **({"what": dict(self.what)} if self.what else {}),
                **({"repository": self.repository} if self.repository else {})}

    @classmethod
    def from_dict(cls, raw: object) -> Missing | None:
        """A `Missing` back from what a record keeps; None for what is not one."""
        if not isinstance(raw, dict) or not str(raw.get("needed") or "").strip():
            return None
        looked = raw.get("looked")
        try:
            criterion = int(raw.get("criterion") or 0)
        except (TypeError, ValueError):
            criterion = 0
        cause = str(raw.get("cause") or "")
        return cls(needed=_one_line(raw.get("needed"), 600),
                   looked=tuple(_one_line(x, 200) for x in (looked if isinstance(looked, list)
                                                            else []) if str(x).strip())[:8],
                   who=str(raw.get("who") or "") if str(raw.get("who") or "") in WHO
                   else PRODUCT_OWNER,
                   cause=cause if cause in refinement.CAUSES else refinement.CARD_CONTENT,
                   kind=_one_line(raw.get("kind"), 40) or NEED_UNRESOLVED, criterion=criterion,
                   proposed=_one_line(raw.get("proposed"), 600),
                   repository=_one_line(raw.get("repository"), 200),
                   card=_one_line(raw.get("card"), 40),
                   causes=tuple(str(c) for c in (raw.get("causes") or [])
                                if str(c) in readiness.GAP_CAUSES),
                   what=tuple((str(k), _one_line(v, 600)) for k, v in raw["what"].items())
                   if isinstance(raw.get("what"), dict) else ())


@dataclass(frozen=True)
class Reach:
    """WHAT THE BUILDER WILL HAVE — exactly that, as the door or the writer could read it. Each
    question is a callable over the tree at one commit; None is "not known", which judges nothing.

    `code` answers whether a path is a file or a folder of the code repository at `code_commit`;
    `context` whether material lives in the context repository's tree the run is lent
    (`product_material.reach_for`: a path, a numbered requirement, a named document) at
    `context_commit`, and `context_at(path, commit)` whether a path is there at another commit;
    `context_repo` is the project's context repository ("" when it names none — a card that relies
    on one then needs what this deployment cannot give it). `requirement` is the text of the
    requirement the card executes, as its run would be handed it (None: not known, or none).
    `gates` are the project's blocking checks as `name: command` (None: the manifest was not
    read)."""

    code: Callable[[str], bool] | None = None
    code_commit: str = ""
    context: Callable[[str], bool] | None = None
    context_at: Callable[[str, str], bool] | None = None
    context_commit: str = ""
    context_repo: str = ""
    requirement: str | None = None
    gates: tuple[str, ...] | None = None
    docs_folders: tuple[str, ...] = readiness.DOCS_FOLDERS
    #: whether the project watches a pipeline for what is seen after the merge
    #: (`post_merge_deploy`), and whether it runs a review that reads a document (proof at the
    #: source) — None: not known, which judges nothing
    watch: bool | None = None
    review: bool | None = None
    #: whether that watch can look inside the run it watches: the project's forge lists what a run
    #: published (`criterion_kinds.looks_inside_the_run`) — None: not known, which judges nothing
    artefacts: bool | None = None
    #: WHETHER ANOTHER CARD'S DELIVERY IS ALREADY THERE, as every other door answers it
    #: (`runtime/predecessors.py`: closed as finished, no stage still to come): True delivered,
    #: False not (open, merged with a stage to come, withdrawn, unknown to the board), None not
    #: known. A criterion that `needs` another card's delivery has what it needs once that card is
    #: delivered, WHATEVER THE CARD'S DECISION ABOUT WHAT IT WAITS FOR SAYS. That decision is
    #: written without the cards already closed — nobody waits for a delivery that is done
    #: (`activities._waits_to_judge`) — so a resolver that read "not in `depends_on`" as a
    #: contradiction, and never asked the board, held a card on a delivery made the day before,
    #: and gave the same stale answer every time it was asked again. None: not asked, which
    #: judges as before.
    delivered: Callable[[str], bool | None] | None = None
    #: THE FILES THE BUILDER WILL HAVE, BY NAME: the code checkout's (`code_files`) and the
    #: product's documents' at the commit a run is lent (`context_files`, which is where a file
    #: attached to a requirement is filed), each a callable that lists them once, bounded. Material
    #: a card names WITHOUT A PATH — "the supplied LG-07 CSV files" — can only be looked for by its
    #: name (`supplied`). Lazy, because only such a card pays for the listing. None: not listed,
    #: which judges nothing.
    code_files: Callable[[], Sequence[str] | None] | None = None
    context_files: Callable[[], Sequence[str] | None] | None = None

    @property
    def commits(self) -> dict:
        """The commits this reach was read at — what a verdict is recorded against."""
        return {"code": self.code_commit, "context": self.context_commit}


@dataclass(frozen=True)
class Contract:
    """What `validate` found: the missing items, in the order the card is told them, and whether
    the contract is complete (every criterion declares its needs and its check, the waits are
    decided) — a complete contract with nothing missing needs no rehearsal."""

    missing: tuple[Missing, ...] = ()
    complete: bool = False
    #: the start check's own problems among them (`readiness.Problem`), for the callers that
    #: speak its sentences (the floor of a written card, the Tech Lead's view of the queue)
    problems: tuple = ()
    #: the warnings that hold nothing (`readiness.NO_GATES_KNOWN`)
    warnings: tuple = ()
    #: AT A START DOOR, what a pattern read off the card's prose and the card does not declare
    #: (`readiness.Problem.inferred`): suspicions. They refuse nothing; a card that has one is not
    #: born ready, and is rehearsed. Empty at writing, where each is a problem the writer fixes.
    suspected: tuple = ()

    @property
    def valid(self) -> bool:
        return not self.missing

    @property
    def cause(self) -> str:
        return cause_of(self.missing)


# ── references ─────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Reference:
    """One `needs` entry, read: its scheme, what it names and the commit it pins ("" for none)."""

    scheme: str
    target: str
    at: str = ""
    written: str = ""


_PATHLIKE = re.compile(r"^[\w.\-/ ]+$")
_COMMIT = re.compile(r"^[0-9a-fA-F]{4,64}$")
_CARD = re.compile(r"^(?:card:)?\s*(#?\d{1,7}|[A-Z][A-Z0-9]+-\d+)$", re.IGNORECASE)
_COMMENT_URL = re.compile(r"#issuecomment-|/comments?/\d+|#note_\d+", re.IGNORECASE)


def relative(path: object) -> str:
    """`path` as written relative to a tree's root: its leading `./` dropped — never `lstrip`,
    which would eat the dots of `../x` and `.github/x` and turn a path outside the tree, or under a
    folder no run may write, into an innocent one."""
    text = str(path or "").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def _one_line(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _lent_at_the_pin(path: str) -> bool:
    """Whether `path` is under the folder where a run is lent THE REQUIREMENT AS THE CARD PINS IT,
    beside the documents' tree (`product_material.AT_THE_PIN`) — a folder no repository has."""
    from beeverforge.runtime.product_material import AT_THE_PIN

    return relative(path).startswith(AT_THE_PIN + "/")


def read_reference(written: str) -> Reference:
    """`written` as a `Reference`. Never raises: a reference nobody can read is scheme `""`.

    A PATH UNDER THE FOLDER WHERE THE REQUIREMENT IS LENT AT THE PIN IS THE REQUIREMENT
    (`_lent_at_the_pin`): the builder is handed it there when the tree's own file has moved on,
    and whoever read it cites it by that path. It is no file of the product's documents — the
    tree does not hold it and never will — so it is read as `requirement`: a locator inside what
    the builder is handed, missing only when the run would be handed no requirement at all.
    (Measured on the merged door: ten delivered cards refused for the requirement itself.)"""
    text = " ".join(str(written or "").split()).strip("`'\"“”‘’ ")
    if not text:
        return Reference("", "", written=str(written or ""))
    if _COMMENT_URL.search(text):
        return Reference("comment", text, written=text)
    scheme, sep, rest = text.partition(":")
    scheme = scheme.strip().lower()
    if sep and scheme in SCHEMES:
        target, at = rest.strip(), ""
        if scheme == "context" and "@" in target:
            path, _, pinned = target.rpartition("@")
            if _COMMIT.match(pinned.strip()):
                target, at = path.strip(), pinned.strip().lower()
        if scheme == "card":
            target = target.strip()
            if target and target[0].isdigit():
                target = f"#{target}"
        if scheme in ("code", "context") and _lent_at_the_pin(target):
            return Reference("requirement", "", written=text)
        return Reference(scheme, relative(target) if scheme in ("code", "context") else target,
                         at=at, written=text)
    if text.lower() in ("requirement", "body", "comment"):
        return Reference(text.lower(), "", written=text)
    if _CARD.match(text):
        ref = _CARD.match(text).group(1)
        return Reference("card", ref if not ref[0].isdigit() else f"#{ref}", written=text)
    if text.lower().startswith(("http://", "https://")):
        return Reference("url", text, written=text)
    if _PATHLIKE.match(text) and ("/" in text or "." in text.rsplit("/", 1)[-1]):
        if _lent_at_the_pin(text):
            return Reference("requirement", "", written=text)
        return Reference("path", relative(text), written=text)
    return Reference("", text, written=text)


@dataclass(frozen=True)
class Resolved:
    """Whether a reference resolves in the builder's reach: True, False, or None (not known), with
    where it was looked for and, when it does not, what is missing."""

    ok: bool | None
    looked: tuple[str, ...] = ()
    missing: Missing | None = None


def _short(commit: str) -> str:
    return (commit or "")[:12] or "its head"


#: What a writer wraps words in, and the two spellings of a quote: a passage quoted with them is
#: the passage written without them.
_MARKUP = str.maketrans({"`": "", "*": "", "_": "", "“": '"', "”": '"', "‘": "'", "’": "'"})
#: What somebody adds AFTER the name of a section to say where in it: "(the rounding rule, lines
#: 17-19)", "— line 4", ", lines 3 and 5".
_ANNOTATION = re.compile(r"\s*(?:\(.*|[—–-]\s*lines?\b.*|,?\s*lines?\s+\d.*)$", re.IGNORECASE)

#: The schemes that name a LOCATOR inside something the builder is handed whole — the requirement's
#: text in its brief, the card's own body — and never a file that may be absent.
LOCATORS = frozenset({"requirement", "body"})


def _norm(text: str) -> str:
    return " ".join(str(text or "").translate(_MARKUP).lower().split())


def _section_in(text: str, section: str) -> bool:
    """Whether `section` is a heading of `text` (any level), or a phrase of it — as written, or
    without what was added after its name to say where in it (`_ANNOTATION`)."""
    wanted = _norm(section).strip("# ")
    if not wanted:
        return True
    named = _norm(_ANNOTATION.sub("", str(section or ""))).strip("# ") or wanted
    body = _norm(text)
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("#") and (wanted in _norm(stripped.lstrip("#"))
                                         or named in _norm(stripped.lstrip("#"))):
            return True
    return wanted in body or named in body


def _requirement_of(card) -> int | None:
    from beeverforge.runtime.product_material import card_source

    source = card_source(getattr(card, "raw", "") or "")
    if source is not None and source.requirement is not None:
        return source.requirement
    return readiness.requirement_of(card)


def _body_without_comments(card) -> str:
    """The card's own body — never a comment of its thread, which no run reads — WITHOUT ITS FRONT
    MATTER: the fence is where the card's `needs` are written, and a passage looked for in it was
    always found, in its own citation."""
    raw = (getattr(card, "raw", "") or "").replace("\r\n", "\n")
    if raw.startswith("---") and raw.count("\n---") >= 1:
        _fence, _, rest = raw[3:].partition("\n---")
        return rest
    return raw


def delivered(reach: Reach, card: str) -> bool:
    """Whether `card`'s delivery is already there, as the board answers it (`Reach.delivered`).
    Only a yes counts: not known (None), a reach that cannot ask, or an answer that broke is NOT
    delivered, and the need is judged as it was before anybody asked. NEVER RAISES."""
    if reach.delivered is None or not str(card or "").strip():
        return False
    try:
        return reach.delivered(card) is True
    except Exception as exc:  # noqa: BLE001 — not known is not delivered: the wait stands; said
        log.info("BEEVERFORGE_CONTRACT_DELIVERY_NOT_KNOWN card=%s (%s)", card, str(exc)[:160])
        return False


def _decided_waits(card) -> set[str]:
    """The cards `card` waits for — on a card nobody decided for too, whose cards beside the words
    nobody could read (`waits.unread_of`) hold it all the same."""
    from beeverforge.product.readiness import ref_key
    from beeverforge.runtime.waits import waits_of

    return {ref_key(d) for d in waits_of(card)}


def resolve(written: str, card, reach: Reach, *, criterion: int = 0,
            creates: Iterable[str] = (), locators: bool = False) -> Resolved:
    """Whether the reference `written` resolves in what the builder will have — THE ONE RESOLVER,
    for a criterion's `needs` and for every file a rehearsed plan cites (`runtime/rehearsal.py`).
    `creates` are paths this card will create: a reference to one is in reach once it exists.

    A FILE RESOLVES WHERE THE BUILDER CAN OPEN IT: the code repository or the product's documents,
    whichever scheme it was written with. `locators`: also hold a section of the requirement and
    a passage of the card to the text — for a WRITER, who is told which does not match. At a start
    door a locator is inside something the builder is handed whole, and is never missing."""
    ref = read_reference(written)
    made = {relative(c) for c in creates if str(c).strip()}

    def missing(needed: str, looked: Sequence[str], who: str, kind: str = NEED_UNRESOLVED,
                cause: str = refinement.CARD_CONTENT, proposed: str = "") -> Resolved:
        return Resolved(False, tuple(looked), Missing(
            needed=needed, looked=tuple(looked), who=who, cause=cause, kind=kind,
            criterion=criterion, proposed=proposed))

    if ref.scheme == "comment":
        return missing(
            f"`{ref.written or 'a comment'}`: material in the card's comment thread, which no "
            f"run reads", ["the card's comments"], REQUESTER, NEED_IN_A_COMMENT,
            proposed="File the material as a document of the product and cite it on the card "
                     "(`context:<path>`), or quote the part the card needs in its body.")
    if ref.scheme == "url":
        return Resolved(None, (ref.target,))
    if ref.scheme == "body":
        body = _body_without_comments(card)
        if not locators or not ref.target or _norm(ref.target) in _norm(body):
            return Resolved(True, ("the card's body",))
        return missing(f"“{ref.target}”, which the card says its own body carries",
                       ["the card's body"], TECH_LEAD,
                       proposed=f"Quote “{ref.target}” on the card, or cite where it lives.")
    if ref.scheme == "requirement":
        number = _requirement_of(card)
        if number is None:
            return missing("the requirement the card executes — it cites one and executes none",
                           ["the card's Source section"], REQUIREMENT_AUTHOR)
        if reach.requirement is None:
            return Resolved(None, (f"REQ-{number:04d}",))
        where = f"REQ-{number:04d} at {_short(reach.context_commit)}"
        if not reach.requirement.strip():
            return missing(f"REQ-{number:04d}, which the run would not be handed", [where],
                           REQUIREMENT_AUTHOR)
        if locators and ref.target and not _section_in(reach.requirement, ref.target):
            return missing(f"the section “{ref.target}” of REQ-{number:04d}", [where],
                           REQUIREMENT_AUTHOR,
                           proposed=f"Name a section REQ-{number:04d} has, or add “{ref.target}” "
                                    f"to the requirement.")
        return Resolved(True, (where,))
    if ref.scheme == "card":
        from beeverforge.product.readiness import ref_key

        named = ref_key(ref.target)
        if named in _decided_waits(card):
            return Resolved(True, (f"`depends_on` {named}",))
        if delivered(reach, named):
            # THE DELIVERY IS THERE: what the criterion needs exists, so there is nothing to wait
            # for and nothing to decide. Asked of the board, never of the card's text — the
            # decision written on the card leaves a card already delivered out on purpose
            return Resolved(True, (f"{named}, delivered",))
        if getattr(card, "waits_decided", None) is None:
            return Resolved(False, ("the card's decision about what it waits for",), Missing(
                needed=f"the delivery of {named}, and nobody decided whether this card waits "
                       f"for it", looked=("the card's `depends_on`",), who=TECH_LEAD,
                cause=refinement.WAIT, kind=WAIT_UNDECIDED, criterion=criterion, card=named))
        return Resolved(False, ("the card's `depends_on`",), Missing(
            needed=f"the delivery of {named}, which the card's decision says it does not wait "
                   f"for", looked=("the card's `depends_on`",), who=TECH_LEAD,
            cause=refinement.WAIT, kind=WAIT_CONTRADICTED, criterion=criterion, card=named))
    if ref.scheme == "attachment":
        if not reach.context_repo:
            return _no_context_repository(ref, criterion)
        if reach.context is None:
            return Resolved(None, ("the product's documents",))
        if reach.context(ref.target):
            return Resolved(True, (f"the product's documents at {_short(reach.context_commit)}",))
        return missing(f"the attachment “{ref.target}”, which was never filed with the "
                       f"requirement", [f"the product's documents at "
                                        f"{_short(reach.context_commit)}"], REQUESTER,
                       proposed=f"File “{ref.target}” with the requirement, then cite it as "
                                f"`context:<its path>`.")
    if ref.scheme in ("context", "code", "path"):
        return _a_file(ref, reach, criterion, made)
    return missing(f"“{ref.written}”, which is no reference the builder can open (write "
                   f"`code:`, `context:`, `requirement:`, `card:`, `attachment:` or `body:`)",
                   ["the card's `needs`"], TECH_LEAD)


def _no_context_repository(ref: Reference, criterion: int) -> Resolved:
    """A reference to the product's documents on a project that names no context repository: the
    builder can be lent nothing, and no rewording of the card changes that — the operators'."""
    return Resolved(False, ("the project's context repository",), Missing(
        needed=f"`{ref.written}`, in the product's documents — and this project names no context "
               f"repository the builder could be lent", looked=("the project's registry entry",),
        who=OPERATORS, cause=refinement.PLATFORM_CAPABILITY, kind=NEED_OUT_OF_REACH,
        criterion=criterion))


def _a_file(ref: Reference, reach: Reach, criterion: int, made: set[str]) -> Resolved:
    """WHETHER THE BUILDER CAN OPEN THE FILE `ref` NAMES — in the code repository at the head a run
    checks out, or in the product's documents at the commit the run is lent, WHICHEVER SCHEME IT
    WAS WRITTEN WITH: the scheme says where its writer thought it lives, and a file under the other
    tree is a file the builder has. (Measured: a rehearsal cited seven decision records of the code
    repository as the product's documents, every one of them there, and three delivered cards were
    refused for it.) A commit the card PINS (`context:<path>@<commit>`) is its own claim, held to
    that commit. None when no tree that could hold it was read."""
    path = ref.target
    if path in made:
        return Resolved(True, (f"created by this card: `{path}`",))
    in_code = f"the code repository at {_short(reach.code_commit)}"
    lent = f"the product's documents at {_short(reach.context_commit)}"
    if ref.scheme == "context" and ref.at and reach.context_at is not None:
        pinned = f"the product's documents at {ref.at[:12]}"
        if not reach.context_at(path, ref.at):
            return Resolved(False, (pinned, lent), Missing(
                needed=f"`{path}` at {ref.at[:12]}, which that commit does not hold",
                looked=(pinned, lent), who=REQUIREMENT_AUTHOR, kind=NEED_UNRESOLVED,
                criterion=criterion,
                proposed=f"Cite the commit that holds `{path}`, or file it."))
    # where it was written first, then the other tree
    trees = [(reach.code, in_code), (reach.context if reach.context_repo else None, lent)]
    if ref.scheme == "context":
        trees.reverse()
    looked: list[str] = []
    for holds, where in trees:
        if holds is None:
            continue
        looked.append(where)
        if holds(path):
            return Resolved(True, (where,))
    if ref.scheme == "context" and not reach.context_repo:
        return _no_context_repository(ref, criterion)
    first = reach.context if ref.scheme == "context" else reach.code
    if first is None:
        # the tree it was written for was not read: not known, whatever the other one lacks
        return Resolved(None, ("the product's documents" if ref.scheme == "context"
                               else "the code repository",))
    if ref.scheme == "context":
        return Resolved(False, tuple(looked), Missing(
            needed=f"`{path}`, which neither the product's documents a run is lent nor the code "
                   f"repository holds", looked=tuple(looked), who=REQUIREMENT_AUTHOR,
            kind=NEED_UNRESOLVED, criterion=criterion,
            proposed=f"File `{path}` in the product's documents, or cite where it lives."))
    return Resolved(False, tuple(looked), Missing(
        needed=(f"`{path}`, which is in neither the code repository nor the product's documents"
                if len(looked) > 1 else f"`{path}`, which the code repository does not hold"),
        looked=tuple(looked), who=TECH_LEAD, kind=NEED_UNRESOLVED, criterion=criterion))


# ── checks ─────────────────────────────────────────────────────────────────────────────────────

#: WHAT MAY FOLLOW A FILE'S NAME IN A CHECK, to say where in the file or why: a test's id
#: (`::test_rounds_half_up`), a note in brackets, a second file after a comma, "— the Decision
#: section". A LOCATOR inside the file the check names, as a section is inside a requirement: the
#: file is what is verified, and a check is not "nothing this project can run" for carrying one.
#: PLAIN WORDS AFTER THE PATH (`new test: tests/test_x.py checks that every row matches`) are its
#: description: the path is what is read, the words are kept as written (`checked_file`).
_WHERE_IN_IT = r"(?:\s*$|::.*$|\s*[(,;—–#§].*$|\s+-\s.*$|\s+\S.*$)"
#: `new test: <path>`, `test: <path>`.
_TEST_CHECK = re.compile(
    r"^(?:a\s+)?(?:new\s+)?tests?\s*[:/]?\s*`?(?P<path>[\w./\-]+\.\w+)`?" + _WHERE_IN_IT,
    re.IGNORECASE)
#: A PATH ALONE, with what may follow it: `tests/test_x.py`, `tests/test_x.py::test_one`. Tried
#: BEFORE `_TEST_CHECK`: read as "test, then a path", a path under `tests/` loses its folder.
_PATH_ALONE = re.compile(r"^`?(?P<path>[\w./\-]+\.\w+)`?" + _WHERE_IN_IT)
#: `read: <path>` — the criterion is a property of a document, or of the change itself, and is
#: proven by reading it: `read: docs/adr/0007-rounding.md`, `read: the change`.
_READ_CHECK = re.compile(r"^read\s*:\s*(?P<what>.*)$", re.IGNORECASE)
#: The file a reading names, with the word it may be written with (`code:docs/x.md`) and what may
#: follow it (`_WHERE_IN_IT`).
_READ_FILE = re.compile(r"^`?(?P<path>(?:(?:code|context)\s*:\s*)?[\w./\-]+)`?" + _WHERE_IN_IT,
                        re.IGNORECASE)
_THE_CHANGE = re.compile(r"^(?:the\s+)?(?:change|diff|pull request)\b", re.IGNORECASE)


def no_place(path: str) -> str:
    """Why `path` is no place a run can write — `""` when it is one. A place is inside the
    repository and not under a folder the forge refuses a push to; ITS FOLDER NEED NOT EXIST: a card
    that creates a module creates its folder."""
    clean = relative(path)
    if not clean or str(path).strip().startswith("/") or ".." in clean.split("/"):
        return "it is outside the repository"
    if any(clean.startswith(never) for never in _NEVER_WRITTEN):
        return "no run may write that folder"
    return ""


def _what_to_write(check: str) -> str:
    """What to write instead of a check that names nothing this project can run: for one that
    names a path no run may write, that path's place; for one that names none, the ways to name
    one."""
    path = checked_file(check)
    if path and no_place(path):
        return (f"`{path}` is a place no run may write ({no_place(path)}): write the test the "
                f"card adds under the project's tests folder, as `new test: tests/test_<what it "
                f"checks>.py`, and keep the words after it, as `new test: tests/test_<what it "
                f"checks>.py checks that …`.")
    return ("Name a gate the project declares, the test the card adds (`new test: <path>`, with "
            "the words that say what it checks after the path if you like), or the document read "
            "against it (`read: <path>`).")


def is_manual(check: str) -> bool:
    """Whether `check` says a person verifies the criterion by hand (`readiness._is_manual`: a
    check that names a test, a reading or a gate never is, whatever words its path holds)."""
    return readiness._is_manual(check)


def executable(check: str, card, reach: Reach, *, creates: Iterable[str] = (),
               changes: Iterable[str] = ()) -> bool | None:
    """WHETHER `check` CAN PROVE A CRITERION IN THIS PROJECT — by what it needs to exist NOW:

      * `gate:<name>` — the gate, declared in the manifest;
      * `new test: <path>` — a test THIS CARD ADDS: a place a run may write (`no_place`). Its
        folder is the card's work, as the test is: a rule that asked for the folder first refused
        the card that creates the module. A test named by its path alone must exist, or be among
        what the card creates;
      * `read: <path>` — a READING: the criterion is a property of a document or of the change
        itself (a decision record says X, a row of a table moved, no test was removed), and the
        review proves it by reading the named file — one the card creates or changes, or that is
        in the repository — or the change (`read: the change`). How a document is proven: "do
        not invent a test for a sentence" (the executor's role);
      * `manual-verify` — a person operates the product and looks: that person's acceptance,
        written on the card;
      * A DECLARED KIND (`contracts/criteria.py`, which says what proves a criterion — read here,
        never decided again): `reading`, or a reading said in words ("document read against
        it") — the review reads what the card delivers against the criterion, and nothing has to
        run: True. A bare `check` says the kind and names no check — the start check writes that
        word for a criterion nobody declared: not known (None), so the card is rehearsed and its
        plan names the check; never "nothing this project can run".

    None when it cannot be told (the gates or the code tree were not read); False when it names
    nothing that could prove anything."""
    text = " ".join(str(check or "").split())
    if not text:
        return False
    low = text.lower()
    reading = _READ_CHECK.match(text)
    if reading:
        what = reading.group("what").strip().strip("`'\"“”‘’ ")
        if not what or _THE_CHANGE.match(what):
            return True
        # THE FILE, WHATEVER WORD IT WAS WRITTEN WITH AND WHATEVER FOLLOWS IT: `read:
        # code:docs/x.md (the Decision section)` names `docs/x.md`
        file = _READ_FILE.match(what)
        named = read_reference(file.group("path") if file else what)
        path = named.target if named.scheme in ("code", "context", "path") else relative(what)
        written = {relative(c) for c in [*creates, *changes] if str(c).strip()}
        if path in written:
            return not no_place(path)
        # A DESIGN RECORD THE PRODUCT KEEPS, or kept in the code repository before it moved, is a
        # document the review reads too
        if reach.context_repo and reach.context is not None and reach.context(path):
            return True
        if reach.code is None:
            return None
        return bool(reach.code(path))
    if low == criteria.CHECK:
        return None         # the kind, and no check named
    if is_manual(text):
        return bool(getattr(card, "manual_verify_accepted_by", None))
    if low.startswith("gate:"):
        token = low[5:].strip()
        if reach.gates is None:
            return None
        if token in ("browser", "e2e", "ui"):
            return any(readiness._BROWSER.search(g) for g in reach.gates)
        return bool(token) and any(token == g.split(":", 1)[0].strip().lower() or token in g.lower()
                                   for g in reach.gates)
    # A PATH ALONE FIRST (`_PATH_ALONE`): read as "test, then a path" it loses its folder
    found = _PATH_ALONE.match(text) or _TEST_CHECK.match(text)
    if found:
        path = relative(found.group("path"))
        made = {relative(c) for c in [*creates, *changes] if str(c).strip()}
        # `new test: <path>` IS THE CARD'S WORD THAT IT ADDS THE TEST: it needs a place a run may
        # write, and nothing else — its folder is the card's work
        if re.match(r"^(?:a\s+)?new\s+test", low):
            made.add(path)
        if path in made:
            return not no_place(found.group("path"))
        if reach.code is None:
            return None
        return bool(reach.code(path))
    if criteria.proof_is_reading(text) is True:
        return True         # a reading, declared: proven by the review reading it
    if reach.gates is None:
        return None
    return any(low == g.split(":", 1)[0].strip().lower() for g in reach.gates)


_TEST_FOLDERS = frozenset({"tests", "test", "__tests__", "spec", "specs", "fixtures", "testdata"})


def writes_it(card) -> Callable[[str], bool]:
    """WHETHER THE CARD ITSELF WRITES OR MAY WRITE a path, which no writer may then call missing:
    its deliverable, anything in a test folder (a test's own data), and any file its own words name
    — as the path or by its file name, in whatever words (the title, the objective, the scope, a
    criterion). Only what a card is GIVEN and nobody writes is judged at writing."""
    deliverable = relative(str(getattr(card, "deliverable_path", None) or ""))
    words = " ".join(str(x or "") for x in [
        getattr(card, "title", ""), getattr(card, "objective", ""),
        *(getattr(card, "in_scope", None) or []),
        *(getattr(c, "text", "")
          for c in getattr(card, "acceptance_criteria", None) or [])]).lower()

    def mine(path: str) -> bool:
        clean = relative(path)
        if not clean:
            return False
        under = deliverable.rstrip("/") + "/"
        if clean == deliverable or (deliverable and clean.startswith(under)):
            return True
        if _TEST_FOLDERS & set(clean.lower().split("/")[:-1]):
            return True
        return clean.lower() in words or clean.rsplit("/", 1)[-1].lower() in words

    return mine


# ── the deliverable ────────────────────────────────────────────────────────────────────────────

def _deliverable_has_a_place(card, reach: Reach) -> Missing | None:
    """The card's document needs A PLACE A RUN MAY WRITE (`no_place`): inside the repository, and
    not under a folder no run may push to. Its folder need not exist — a card that is told to write
    `docs/mapping/x.md` creates `docs/mapping/`, as it creates the document."""
    path = str(getattr(card, "deliverable_path", None) or "").strip()
    if not path:
        return None
    why = no_place(path)
    if not why:
        return None
    said = {"it is outside the repository": f"`{path}` is outside the repository",
            "no run may write that folder": f"`{relative(path)}` is under a folder no run may "
                                            f"write"}[why]
    return Missing(needed=f"a place for the card's document: {said}",
                   looked=("the card's `deliverable_path`",), who=TECH_LEAD,
                   kind=DELIVERABLE_NO_PLACE,
                   proposed=f"Write the document under one of "
                            f"{', '.join(f'`{f}/`' for f in reach.docs_folders)}.")


# ── input material the card says was supplied ──────────────────────────────────────────────────
#
# MEASURED IN SHADOW: a card whose criteria worked from the input files of a named test case, "the
# supplied" CSV files of it (say, "the supplied LG-07 CSV files"), declared a complete contract —
# every criterion its `needs` and its check — so the door let it by with no
# model asked. The files were on no card, in no repository and in none of the product's documents;
# the builder changed nothing, the run was paid for, and the card bounced to its product owner. The
# contract had resolved every reference the card WROTE, and the one input it relied on was not a
# reference: it was a phrase. So the contract also reads what the card says it was GIVEN — input
# material somebody supplied, provided, sent or attached — and looks for it where the builder will:
# the code checkout, and the product's documents at the commit a run is lent (where a file
# attached to the requirement is filed).
#
# A HOLD ONLY ON EVIDENCE, A SUSPICION OTHERWISE. A pattern over prose refused 14 of 51 delivered
# cards once (`readiness`): a server criterion with a screen word, a card whose own feature was
# the thing the pattern looked for. So the phrase alone holds nothing. Material the card NAMES —
# an identifier of its own, "LG-07", "Q3", "FY2025" — that no file of either tree carries in its
# name (and of the type the card says, a CSV, a spreadsheet) is missing, with what is missing and
# who can supply it: the card's requester. Material the card does not name ("the supplied CSV
# files") cannot be told apart from what the card's own feature receives at run time, so it only
# makes the contract incomplete: the card is rehearsed, and the rehearsal opens the trees.

#: The words for having been given something, in the languages the cards are written in. Never
#: "uploaded", "received" or "given": those are what a feature does at run time ("the file uploaded
#: by the user", "the request received", "given a CSV").
_SUPPLIED_VERB = (r"(?:supplied|provided|shared|sent|attached|handed\s+over|furnished|"
                  r"fornecid[oa]s?|enviad[oa]s?|disponibilizad[oa]s?|partilhad[oa]s?|"
                  r"compartilhad[oa]s?|anexad[oa]s?|entregues?)")
#: The words for material a card can work from: files, data sets, documents of a kind.
_MATERIAL_NOUN = (r"(?:files?|csvs?|spreadsheets?|workbooks?|sheets?|data\s?sets?|samples?|"
                  r"extracts?|exports?|dumps?|fixtures?|documents?|pdfs?|xlsx|xls|json|xml|"
                  r"templates?|test\s+data|arqui(?:vo|vos)|ficheiros?|planilhas?|folhas?|amostras?|"
                  r"extratos?|exporta[cç](?:[aã]o|[oõ]es)|modelos?|documentos?|dados)")
#: Only material spoken of as A PARTICULAR ONE — "the supplied …", "os ficheiros … fornecidos" — is
#: material somebody was meant to hand over; "a supplied file" is any file, at run time. (The
#: Portuguese singular "a" is that English "a", so a feminine singular is not read; "o" is.)
_DEFINITE = r"(?:the|these|those|os|as|o|este|esta|esse|essa|estes|estas|esses|essas)"
#: A word of the material's name: never a preposition, which would read "as provided IN THE file"
#: as material called "in the", and never an article — the name of "the totals match THE LG-07
#: files supplied" starts at the second "the", not the first.
_WORD = (r"(?!(?:in|on|at|by|to|for|with|into|em|no|na|nos|nas|com|por|para|pelo|pela|"
         r"the|these|those|os|as|estes|estas|esses|essas|a|an|o|um|uma)\b)[\w\-./]+")
_GIVEN_BEFORE = re.compile(
    rf"\b{_DEFINITE}\s+(?P<verb>{_SUPPLIED_VERB})\s+(?P<name>(?:{_WORD}\s+){{0,4}}?)"
    rf"(?P<noun>{_MATERIAL_NOUN})\b", re.IGNORECASE)
_GIVEN_AFTER = re.compile(
    rf"\b{_DEFINITE}\s+(?P<name>(?:{_WORD}\s+){{0,4}}?)(?P<noun>{_MATERIAL_NOUN})"
    rf"(?P<tail>(?:\s+{_WORD}){{0,3}}?)\s+(?:(?:that|which)\s+(?:were|was|are|is|will\s+be)\s+|"
    rf"(?:que\s+)?(?:foram|ser[aã]o|s[aã]o)\s+)?(?P<verb>{_SUPPLIED_VERB})\b"
    # "provided TO the client" is what the card hands OVER — its output, never its input
    rf"(?!\s+(?:to|para|ao|[aà]|aos|[aà]s)\b)", re.IGNORECASE)
#: Who supplies it at RUN TIME — the card's own feature receiving it, never material to hand over.
_AT_RUN_TIME = re.compile(r"\b(?:by|from|pel[oa]s?)\s+(?:the\s+|a\s+|an\s+|o\s+|a\s+)?"
                          r"(?:users?|callers?|requests?|browsers?|endpoints?|api|forms?|system|"
                          r"application|app|utilizador(?:es)?|usu[aá]rios?)\b", re.IGNORECASE)
#: The types a card names, and the extensions a file of that type has.
_TYPES = {"csv": (".csv",), "pdf": (".pdf",), "json": (".json",), "xml": (".xml",),
          "xlsx": (".xlsx", ".xls", ".xlsm", ".ods", ".csv"),
          "xls": (".xlsx", ".xls", ".xlsm", ".ods", ".csv"),
          "spreadsheet": (".xlsx", ".xls", ".xlsm", ".ods", ".csv"),
          "workbook": (".xlsx", ".xls", ".xlsm", ".ods"), "planilha": (".xlsx", ".xls", ".ods",
                                                                     ".csv")}
#: Words that are a TYPE or the grammar around the name, never its identifier.
_NOT_A_NAME = frozenset({"csv", "pdf", "json", "xml", "xlsx", "xls", "excel", "of", "for", "from",
                         "in", "on", "with", "and", "do", "da", "de", "dos", "das", "e", "the",
                         "os", "as", "o", "a", "files", "file", "ficheiros", "ficheiro"})
#: AN IDENTIFIER: letters and a digit ("LG-07", "Q3", "FY2025") or a code in capitals ("GL"). A
#: number alone is a count ("the supplied 12 files") or a year, never a name.
_IDENTIFIER = re.compile(r"^(?=[\w\-./]*\d)(?=[\w\-./]*[A-Za-z])[\w\-./]{2,}$|^[A-Z]{2,}[\w\-]*$")


def _flat(text: str) -> str:
    """`text` with everything but letters and digits dropped, lower case: "LG-07" and "lg_07"
    and "data/tc06" all carry `tc06`."""
    return re.sub(r"[^0-9a-z]+", "", str(text or "").lower())


def _identifier(name: str) -> str:
    """The identifier a card gives the material — the first word of `name` with a digit in it
    ("LG-07", "Q3", "FY2025") or a code in capitals ("GL") that is no type — or `""`."""
    for word in str(name or "").split():
        word = word.strip(".,;:()[]{}\"'`“”‘’")
        if word.lower() in _NOT_A_NAME or word.lower().rstrip("s") in _TYPES:
            continue
        if _IDENTIFIER.match(word) and len(_flat(word)) >= 2:
            return word
    return ""


def _types_said(phrase: str) -> tuple[str, ...]:
    """The extensions a file of the type the phrase names has; `()` when it names no type."""
    out: list[str] = []
    for word in re.findall(r"[A-Za-z]+", phrase or ""):
        out += _TYPES.get(word.lower().rstrip("s") if word.lower() not in _TYPES
                          else word.lower(), ())
    return tuple(dict.fromkeys(out))


def _carries(path: str, identifier: str, types: Sequence[str]) -> bool:
    """Whether the file `path` carries `identifier` in its name or its folders (letters and digits
    only, so "LG-07" is found in `data/lg_07/rows.csv`), and is of one of `types` when the card
    said a type. A short code with no digit ("GL") must be a whole word of the path, or every
    `global.csv` would carry it."""
    low = path.lower()
    if types and not low.endswith(tuple(types)):
        return False
    wanted = _flat(identifier)
    if not wanted:
        return False
    if any(c.isdigit() for c in wanted) or len(wanted) >= 4:
        return wanted in _flat(path)
    return wanted in re.split(r"[^0-9a-z]+", low)


def _quoted_in(text: str, identifier: str) -> bool:
    """Whether `text` carries the material ITSELF — a fenced block or a table that names it. The
    builder is handed the card's body and the requirement whole, so material quoted there is
    material it has."""
    blocks = re.findall(r"```.*?```", text or "", re.DOTALL)
    tables = [line for line in (text or "").splitlines() if line.strip().startswith("|")]
    wanted = _flat(identifier)
    return bool(wanted) and any(wanted in _flat(b) for b in [*blocks, *tables])


@dataclass(frozen=True)
class Supplied:
    """What `supplied` found: the material the card names that nobody supplied (`missing`), and
    the supplied material the door could not look for (`suspected`) — not named, or named and in
    a tree nobody could list — which only a rehearsal can judge."""

    missing: tuple[Missing, ...] = ()
    suspected: tuple[str, ...] = ()


def _phrases(card) -> list[tuple[int, str, str, tuple[str, ...]]]:
    """`(criterion, phrase, identifier, types)` for each piece of supplied material the card speaks
    of — in its criteria (each its own number) and in its objective, context and scope (the card
    as a whole, 0). `identifier` is `""` for material it does not name."""
    fields: list[tuple[int, str]] = [
        (0, str(getattr(card, "objective", "") or "")),
        (0, str(getattr(card, "context", "") or "")),
        *((0, str(s or "")) for s in getattr(card, "in_scope", None) or ()),
        *((n, str(getattr(c, "text", "") or ""))
          for n, c in enumerate(getattr(card, "acceptance_criteria", None) or [], start=1))]
    out: list[tuple[int, str, str, tuple[str, ...]]] = []
    for n, text in fields:
        for sentence in re.split(r"(?<=[.!?;])\s+|\n", text):
            for pattern in (_GIVEN_BEFORE, _GIVEN_AFTER):
                for hit in pattern.finditer(sentence):
                    after = sentence[hit.end():]
                    if _AT_RUN_TIME.match(after.lstrip()):
                        continue        # "supplied by the user": what the feature receives
                    # THE PHRASE AS THE CARD SAYS IT, whole: "the supplied LG-07 CSV" is matched
                    # up to its type, and the word after it may be the material ("files")
                    more = re.match(rf"\s+{_MATERIAL_NOUN}\b", after, re.IGNORECASE)
                    phrase = " ".join((hit.group(0) + (more.group(0) if more else "")).split())
                    identifier = _identifier(f"{hit.group('name') or ''} "
                                             f"{hit.groupdict().get('tail') or ''}")
                    types = _types_said(phrase)
                    if all((n, identifier or phrase) != (f[0], f[2] or f[1]) for f in out):
                        out.append((n, phrase, identifier, types))
    return out


def supplied(card, reach: Reach) -> Supplied:
    """INPUT MATERIAL THE CARD SAYS IT WAS GIVEN, LOOKED FOR WHERE THE BUILDER WILL LOOK — the
    code checkout and the product's documents a run is lent (`Reach.code_files`,
    `Reach.context_files`; a file attached to the requirement is filed there), and the card's
    body and the requirement, which the builder is handed whole.

    Material the card NAMES and no place holds is MISSING — said with the phrase the card used,
    the identifier looked for and every place looked, and the card's requester as who can supply
    it. Material it does not name, or that is named and in a tree nobody could list, is
    SUSPECTED: never called missing on what nobody could look at, and the card is rehearsed.
    PURE over the reach; NEVER RAISES."""
    trees = [(reach.code_files, f"the code repository at {_short(reach.code_commit)}")]
    if reach.context_repo:
        trees.append((reach.context_files, f"the product's documents at "
                                           f"{_short(reach.context_commit)}, where a file "
                                           f"attached to the requirement is filed"))
    missing: list[Missing] = []
    suspected: list[str] = []
    for n, phrase, identifier, types in _phrases(card):
        if not identifier:
            suspected.append(phrase)
            continue
        if (_quoted_in(_body_without_comments(card), identifier)
                or _quoted_in(reach.requirement or "", identifier)):
            continue
        looked: list[str] = []
        there = unknown = False
        for listing, where in trees:
            try:
                files = listing() if listing is not None else None
            except Exception as exc:  # noqa: BLE001 — a tree nobody could list judges nothing
                log.info("BEEVERFORGE_CONTRACT_TREE_NOT_LISTED where=%s (%s)", where,
                         str(exc)[:160])
                files = None
            if files is None:
                unknown = True
                continue
            looked.append(where)
            if any(_carries(str(f), identifier, types) for f in files):
                there = True
                break
        if there:
            continue
        if unknown:
            suspected.append(phrase)        # it may be in the tree nobody could list
            continue
        kind = f" ({', '.join(t.lstrip('.') for t in types)})" if types else ""
        missing.append(Missing(
            needed=f"“{phrase}”, the input it works from, which nobody supplied: no file the "
                   f"builder will have carries “{identifier}” in its name{kind}",
            looked=(*looked, "the card's body", "the requirement"), who=REQUESTER,
            cause=refinement.CARD_CONTENT, kind=NEED_NOT_SUPPLIED, criterion=n,
            what=(("phrase", phrase), ("identifier", identifier),
                  ("types", kind)),
            proposed=f"Attach the {identifier} material to the requirement in the product's "
                     f"documents (or commit it under the repository's test data), and cite it on "
                     f"the card as `context:<path>`."))
    return Supplied(missing=tuple(missing), suspected=tuple(dict.fromkeys(suspected)))


# ── the function ───────────────────────────────────────────────────────────────────────────────

def validate(card, reach: Reach, *, writing: bool = False) -> Contract:
    """WHAT `card` LACKS IN THE BUILDER'S REACH, AND WHETHER ITS CONTRACT IS COMPLETE — the one
    deterministic check, at writing and at every start door. Never raises on a card: a value it
    cannot read is no reference, said as such.

    `writing`: the card is being written, and its writer can fix in a sentence what a pattern
    suspects, name an executable check for every criterion and correct a section that does not
    match — each is then MISSING, and the writer is told which.

    AT A START DOOR ONLY WHAT THE CARD DECLARES AND THE TREES CONTRADICT IS MISSING: a file a
    criterion `needs` that no tree holds, a material in a comment, the requirement it executes when
    the run would not be handed it, a gate it names that the project lacks, a test or a document
    with no place a run may write, a person's verification nobody accepted, another card's delivery
    nobody decided. Everything else makes the contract INCOMPLETE, and the card is rehearsed
    (`runtime/rehearsal.py`), never refused for the contract's letter: a card not born under the
    contract, a check in free words, what a pattern suspects of its prose (`suspected`)."""
    from beeverforge.runtime.waits import unread_of

    found = readiness.readiness(card, gates=list(reach.gates) if reach.gates is not None else None,
                                builder_reach=reach.code, product_reach=reach.context,
                                watch=reach.watch, review=reach.review,
                                artefacts=reach.artefacts,
                                folders=reach.docs_folders, written=writing)
    # AT WRITING, what the floor of a written card refuses counts too: a role's criterion that
    # names no proof is refused there, and nowhere else (`NO_PROOF_NAMED`, proof at the source)
    kinds = readiness.START_BLOCKS | (readiness.WRITE_REFUSES if writing else frozenset())
    blocks = [p for p in found if p.kind in kinds]
    problems = tuple(p for p in blocks if writing or readiness.stops_the_start(p))
    suspected = () if writing else tuple(p for p in blocks if p.inferred)
    warnings = tuple(p for p in found if p.kind not in readiness.START_BLOCKS)
    missing: list[Missing] = []
    for p in problems:
        who, cause = _READINESS_OWNERS.get(p.kind, (PRODUCT_OWNER, refinement.CARD_CONTENT))
        missing.append(Missing(needed=p.text, looked=tuple(p.refs), who=who, cause=cause,
                               kind=p.kind, causes=tuple(getattr(p, "causes", ()) or ())))
    unhanded = None if writing else _the_requirement_is_not_handed(card, reach)
    if unhanded is not None:
        missing.append(unhanded)
    criteria = list(getattr(card, "acceptance_criteria", None) or [])
    # A WAIT IN WORDS THAT NAME NO CARD is nobody's decision yet, whoever is written beside it: the
    # card is not born ready, and which card they mean is asked in its rehearsal
    complete = (bool(criteria) and getattr(card, "waits_decided", None) is not None
                and not suspected and not unread_of(card))
    written_by_the_card = [str(getattr(card, "deliverable_path", None) or "")]
    for index, criterion in enumerate(criteria, start=1):
        needs = getattr(criterion, "needs", None)
        check = (getattr(criterion, "verified_by", None) or "").strip()
        if needs is None or not check:
            complete = False
        for written in needs or ():
            resolved = resolve(written, card, reach, criterion=index, locators=writing)
            if resolved.missing is not None:
                missing.append(resolved.missing)
            elif resolved.ok is None:
                complete = False
        if check and not _is_named_by_readiness(check):
            ok = executable(check, card, reach, creates=written_by_the_card)
            if ok is False and (writing or _names_no_place(check)):
                missing.append(Missing(
                    needed=f"a check that can prove it — “{check}” names nothing this project "
                           f"can run", looked=_looked_for_checks(reach),
                    who=TECH_LEAD, kind=CHECK_NOT_EXECUTABLE, criterion=index,
                    proposed=_what_to_write(check)))
            elif ok is not True:
                # AT A DOOR: a check in free words, a test or a document that is not there yet —
                # not known to be wrong, so the card is rehearsed and its plan names the check
                complete = False
    if not writing:
        # INPUT MATERIAL THE CARD SAYS IT WAS GIVEN (`supplied`): named and nowhere, missing;
        # spoken of and not looked for, the card is not born ready and is rehearsed. AT A DOOR
        # ONLY: a writer is drafting from a requirement whose files may be attached tomorrow,
        # and the floor of a written card must not refuse what nobody has yet been asked for
        given = supplied(card, reach)
        missing.extend(given.missing)
        if given.suspected:
            complete = False
    if not writing:
        # A TEST THE CARD NAMES THAT THE END COULD NEVER COUNT: found at the start, not after the
        # build. At a door only: a writer is told by the start check's own floor
        missing.extend(item for n, test in the_cards_tests(card).items() if test
                       and (item := unseen_test(test, reach.gates, criterion=n)) is not None)
    placed = _deliverable_has_a_place(card, reach)
    if placed is not None:
        missing.append(placed)
    return Contract(missing=tuple(_unique(missing)), complete=complete and not missing,
                    problems=problems, warnings=warnings, suspected=suspected)


def _the_file_named(test: str) -> str:
    """The file a named test is kept in, as far as its name tells the kind of file it is: what
    follows a path in a sentence — the comma of a list, a full stop — is no part of it. "" for a
    name with no extension (a folder, a word): its kind is not known, and nothing is said of what
    cannot be told."""
    path = in_the_file(test)[0].strip().rstrip(",;:.)]`'\"“”‘’ ")
    return path if "." in path.rpartition("/")[2].strip(".") else ""


def unseen_test(test: str, gates: Sequence[str] | None, *, criterion: int,
                listed: bool | None = None, theirs: bool = True) -> Missing | None:
    """What the card lacks when the end of its run could never count `test`, by the end's own rule
    (`criteria.gates_that_prove`), from what is known before the run — None when it could, or when
    it cannot be told. `theirs`: the card names the test, so it is the card's to correct; else the
    factory's. A project with no gate that runs tests is the start check's to say
    (`readiness.PROJECT_GAP`), never said twice here."""
    path = _the_file_named(test)
    if not path or not criteria.test_gates(gates) or criteria.gates_that_prove(path, listed, gates):
        return None
    kind = NEED_TEST_NOT_LISTED if criteria.gates_that_run(path, gates) else NEED_TEST_NOT_RUN
    names = ", ".join(g.split(":", 1)[0].strip() for g in gates or ())
    what = (("test", path), ("gates", names))
    item = Missing(needed="", looked=(f"the project's gates ({names})",), criterion=criterion,
                   who=TECH_LEAD if theirs else OPERATORS,
                   cause=refinement.CARD_CONTENT if theirs else refinement.PLATFORM_CAPABILITY,
                   kind=kind, what=what,
                   proposed=_PROPOSES["en"][kind] if theirs else "")
    return replace(item, needed=_needed(item))


def _the_requirement_is_not_handed(card, reach: Reach) -> Missing | None:
    """A card that EXECUTES a numbered requirement (its Source line) whose text the run would not
    be handed — the product's documents do not hold it at the commit the run is lent. Declared by
    the card, contradicted by the tree: missing, whatever a plan cites. None when the card executes
    none, or the documents were not read (`reach.requirement` None)."""
    number = _requirement_of(card)
    if number is None or reach.requirement is None or reach.requirement.strip():
        return None
    where = f"REQ-{number:04d} at {_short(reach.context_commit)}"
    return Missing(needed=f"REQ-{number:04d}, which the card executes and the run would not be "
                          f"handed", looked=(where,), who=REQUIREMENT_AUTHOR,
                   kind=NEED_UNRESOLVED,
                   proposed=f"File REQ-{number:04d} in the product's documents, or correct the "
                            f"card's Source line.")


def checked_file(check: str) -> str:
    """The file `check` names — the test it adds or runs, the document it reads — or `""` for a
    gate, a person's verification, a reading of the change, or free words."""
    text = " ".join(str(check or "").split())
    found = _PATH_ALONE.match(text) or _TEST_CHECK.match(text)
    if found is None:
        reading = _READ_CHECK.match(text)
        what = reading.group("what").strip().strip("`'\"“”‘’ ") if reading else ""
        if not what or _THE_CHANGE.match(what):
            return ""
        found = _READ_FILE.match(what)
    return read_reference(found.group("path")).target if found else ""


def _names_no_place(check: str) -> bool:
    """Whether `check` names a test or a reading at a path no run may write."""
    path = checked_file(check)
    return bool(path) and bool(no_place(path))


def _is_named_by_readiness(check: str) -> bool:
    """A `gate:` check, a manual verification — and, since every criterion has a proof (proof at
    the source), a bare `test` (the project's tests) and an `after-merge` observation — are the
    start check's to judge (`NO_CHECK`, `MANUAL_UNACCEPTED`, `PROJECT_GAP`): judging them here too
    would say one problem twice, and "test" is no file this project must hold."""
    from beeverforge.contracts.criteria import AFTER_MERGE, TEST, parse

    proof = parse(check)
    if proof is not None and (proof.kind == AFTER_MERGE or (proof.kind == TEST and not proof.what)):
        return True
    return check.lower().startswith("gate:") or is_manual(check)


def _looked_for_checks(reach: Reach) -> tuple[str, ...]:
    gates = ", ".join(g.split(":", 1)[0].strip() for g in reach.gates or ()) or "none"
    return (f"the project's gates ({gates})", f"the code repository at "
                                              f"{_short(reach.code_commit)}")


def _unique(items: Iterable[Missing]) -> list[Missing]:
    seen: set[tuple] = set()
    out: list[Missing] = []
    for item in items:
        key = (item.kind, item.needed, item.criterion)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


#: When missing items of several causes are found on one card, WHERE THE CARD GOES: content first
#: (it needs refining whatever else is true, and the product owner takes it), then a capability
#: the deployment lacks (the operators', and the requester told), then a wait (a decision).
_PRECEDENCE = (refinement.CARD_CONTENT, refinement.PLATFORM_CAPABILITY, refinement.WAIT)


def cause_of(missing: Iterable[Missing]) -> str:
    """The cause a card with these missing items is routed by (`_PRECEDENCE`); `""` for none."""
    causes = {m.cause for m in missing}
    return next((c for c in _PRECEDENCE if c in causes), "")


# ── what a person is told ──────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "prefix": "It cannot start yet: ",
        "criterion": "criterion {n} needs {needed}",
        "card": "the card needs {needed}",
        "looked": " (looked in {looked})",
        "proposed": "Proposed correction: {text}",
    },
    "pt-BR": {
        "prefix": "Não pode começar ainda: ",
        "criterion": "o critério {n} precisa de {needed}",
        "card": "o cartão precisa de {needed}",
        "looked": " (procurado em {looked})",
        "proposed": "Correção proposta: {text}",
    },
}


def _words(language) -> dict[str, str]:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)


#: WHAT A CARD NEEDS FROM ITS PRODUCT OWNER IN BOTH WAYS THE DOOR STANDS — a card that cannot be
#: sized, a card too large that the factory could not split — each said after "the card needs",
#: in the project's language. These reach a person in shadow too, so they are never the English
#: of the code inside a Portuguese sentence.
UNCLEAR = "unclear"
TOO_LARGE = "too-large"
_NEEDS = {
    "en": {
        NEED_NOT_SUPPLIED: "“{phrase}”, the input it works from, which nobody supplied: no file "
                           "the builder will have carries “{identifier}” in its name{types}",
        NEED_IN_ANOTHER_REPOSITORY: "what is in `{repository}`, another of the product's "
                                    "repositories: give the card that repository ({found})",
        NEED_TEST_NOT_RUN: "a test the end of the run can count: no gate of the project runs "
                           "the kind of file `{test}` is (its gates: {gates})",
        NEED_TEST_NOT_LISTED: "a test the end of the run can count: `{test}` is in the "
                              "repository, and the project's list of its tests names other files "
                              "of its kind and not this one",
        NEED_WHERE_IT_WAS_READ: "what is in `{repository}`, and that is the repository the card "
                                "has and the one it was read in, so nothing is out of reach: "
                                "correct on the card what stood in the way ({found})",
        UNCLEAR: "an answer to: {question}",
        TOO_LARGE: "to be split by hand into smaller cards ({titles}): it is too large for one "
                   "run, and the factory could not split it itself ({why})",
    },
    "pt-BR": {
        NEED_IN_ANOTHER_REPOSITORY: "do que está em `{repository}`, outro repositório do produto: "
                                    "indique esse repositório no cartão ({found})",
        NEED_TEST_NOT_RUN: "um teste que o fim da execução possa contar: nenhuma verificação "
                           "do projeto roda o tipo de arquivo de `{test}` (verificações: {gates})",
        NEED_TEST_NOT_LISTED: "um teste que o fim da execução possa contar: `{test}` está no "
                              "repositório, e a lista de testes do projeto cita outros arquivos "
                              "do mesmo tipo e não este",
        NEED_WHERE_IT_WAS_READ: "do que está em `{repository}`, e esse é o repositório que o "
                                "cartão tem e onde foi lido, logo nada está fora de alcance: "
                                "corrija no cartão o que ficou no caminho ({found})",
        NEED_NOT_SUPPLIED: "“{phrase}”, o insumo com que trabalha, que ninguém forneceu: nenhum "
                           "arquivo que o construtor terá traz “{identifier}” no nome{types}",
        UNCLEAR: "uma resposta a: {question}",
        TOO_LARGE: "ser dividido à mão em cartões menores ({titles}): é grande demais para uma "
                   "execução, e a fábrica não conseguiu dividi-lo sozinha ({why})",
    },
}


#: What the correction PROPOSED for a platform-worded item says, per language, filled with the
#: item's `what` (the same fields `_NEEDS` has).
_PROPOSES = {
    "en": {NEED_NOT_SUPPLIED: "Attach the {identifier} material to the requirement in the "
                              "product's documents (or commit it under the repository's test "
                              "data), and cite it on the card as `context:<path>`.",
           NEED_IN_ANOTHER_REPOSITORY: "Give the card the repository `{repository}`.",
           NEED_WHERE_IT_WAS_READ: "The card has `{repository}` and was read in it. Correct on "
                                   "the card what the check found in the way.",
           NEED_TEST_NOT_RUN: "Name for the criterion a test one of the project's gates runs, "
                              "or another proof.",
           NEED_TEST_NOT_LISTED: "Name for the criterion a test the project's list of its tests "
                                 "names, or another proof."},
    "pt-BR": {NEED_NOT_SUPPLIED: "Anexe o material {identifier} ao requisito nos documentos do "
                                 "produto (ou faça commit dele nos dados de teste do repositório) "
                                 "e cite-o no cartão como `context:<caminho>`.",
              NEED_IN_ANOTHER_REPOSITORY: "Indique no cartão o repositório `{repository}`.",
              NEED_WHERE_IT_WAS_READ: "O cartão tem `{repository}` e foi lido nele. Corrija no "
                                      "cartão o que a verificação encontrou no caminho.",
              NEED_TEST_NOT_RUN: "Indique para o critério um teste que alguma verificação do "
                                 "projeto rode, ou outra prova.",
              NEED_TEST_NOT_LISTED: "Indique para o critério um teste que a lista de testes do "
                                    "projeto cite, ou outra prova."},
}


def _proposal(item: Missing, language=None) -> str:
    """What `item` proposes, in `language` where the platform words it (`_PROPOSES`), else the
    item's own words."""
    from beeverforge.product.voice import _pick

    template = _pick(_PROPOSES, language).get(item.kind) if item.what else None
    try:
        return template.format(**dict(item.what)) if template else item.proposed
    except (KeyError, IndexError):
        return item.proposed


def needs_of_its_product_owner(kind: str, language=None, **what: str) -> Missing:
    """The missing item of a card that is its product owner's to answer or to split (`UNCLEAR`,
    `TOO_LARGE`), its `needed` said in `language`. Nowhere was looked: the card is what lacks."""
    item = Missing(needed="", looked=(), who=PRODUCT_OWNER, kind=kind, what=tuple(what.items()))
    return replace(item, needed=_needed(item, language))


def _needed(item: Missing, language=None) -> str:
    """What `item` needs, after "the card needs" — in `language` where the platform words it
    (`_NEEDS`), else the item's own words."""
    from beeverforge.product.voice import _pick

    template = _pick(_NEEDS, language).get(item.kind) if item.what else None
    try:
        return template.format(**dict(item.what)) if template else item.needed
    except (KeyError, IndexError):
        return item.needed      # a record of another version, filled with other names


def in_words(item: Missing, language=None) -> str:
    """`item.needed` as the platform words its kind, for whoever makes such an item elsewhere."""
    return _needed(item, language)


def in_any_language(item: Missing) -> bool:
    """Whether `said` words `item` in the language it is asked for — else the item's own words, in
    the language of the project's records, are the whole of it."""
    return bool(item.what) or (item.kind in readiness.ORDER and not item.criterion)


def said(item: Missing, language=None) -> str:
    """One missing item as a person reads it: what is needed, for which criterion, where it was
    looked for. The item's own `needed` is the platform's sentence or the rehearsal's, whole."""
    if item.kind in readiness.ORDER:
        if item.criterion:
            # ONE OF THE START CHECK'S KINDS, FOUND BY THE REHEARSAL FOR A CRITERION (a plan that
            # asks a person to verify): said in the item's own words, whole
            return item.needed
        # WHAT THE START CHECK STOPS IS SAID WITH THE START CHECK'S OWN SENTENCE, IN THE
        # PROJECT'S LANGUAGE (`readiness.said`) — what a card and its product owner were told
        # before this door existed. The problem's `text` is its English, for a writer: said
        # here, a Portuguese project read it inside a Portuguese sentence.
        try:
            return readiness.said(readiness.Problem(kind=item.kind, text=item.needed,
                                                    refs=tuple(item.looked),
                                                    causes=tuple(item.causes)), language)
        except (KeyError, IndexError):
            return item.needed      # a kind the start check has no sentence for: its text
    words = _words(language)
    head = (words["criterion"].format(n=item.criterion, needed=_needed(item, language))
            if item.criterion
            else words["card"].format(needed=_needed(item, language)))
    looked = words["looked"].format(looked=", ".join(item.looked)) if item.looked else ""
    return head + looked


def sentence(missing: Iterable[Missing], language=None, *, limit: int = 1200) -> str:
    """The one paragraph a card that is not ready is told with: every missing item, whole, up to
    `limit` characters."""
    items = list(missing)
    if not items:
        return ""
    words = _words(language)
    text = words["prefix"] + "; ".join(said(m, language) for m in items).rstrip(".") + "."
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def proposed_wording(missing: Iterable[Missing], card, language=None) -> str:
    """A PROPOSED WORDING OF THE CORRECTION the product owner puts to the requester — each missing
    item's own proposal where it has one, the criterion it rewrites named — or `""` when none of
    them proposes anything. Applied through the card's door only after the person's yes."""
    criteria = list(getattr(card, "acceptance_criteria", None) or [])
    lines: list[str] = []
    for item in missing:
        if not item.proposed:
            continue
        where = ""
        if 1 <= item.criterion <= len(criteria):
            where = f"“{_one_line(getattr(criteria[item.criterion - 1], 'text', ''), 120)}” — "
        line = f"{where}{_proposal(item, language)}"
        if line not in lines:
            lines.append(line)
    if not lines:
        return ""
    return _words(language)["proposed"].format(text=" ".join(lines))


# ── material a person pasted in a comment ──────────────────────────────────────────────────────

#: A markdown table (a header row and a separator row) or a block quote of a few lines: material,
#: not a remark. A comment that is a sentence or two is a person talking.
_TABLE = re.compile(r"^\s*\|.+\|\s*\n\s*\|[\s:|\-]+\|\s*$", re.MULTILINE)
PASTED_MIN_CHARS = 120


@dataclass(frozen=True)
class Pasted:
    """Material a person pasted in a card's comment thread: who, when, and the text."""

    author: str
    at: str
    text: str
    kind: str = "table"
    order: int = 0
    names: tuple[str, ...] = field(default_factory=tuple)


def pasted(thread, *, by_the_platform: Callable[[object], bool] | None = None) -> list[Pasted]:
    """The material people pasted in `thread` (a tracker's comments) — tables, long block quotes —
    oldest first. The platform's own comments are never material (`board.by_the_platform`)."""
    out: list[Pasted] = []
    for order, said_ in enumerate(thread or []):
        if by_the_platform is not None and by_the_platform(said_):
            continue
        body = str(getattr(said_, "body", "") or "")
        quoted = [line for line in body.splitlines() if line.strip().startswith(">")]
        kind = ("table" if _TABLE.search(body) else
                "quote" if len(quoted) >= 3 and sum(len(q) for q in quoted) >= PASTED_MIN_CHARS
                else "")
        if not kind or len(body.strip()) < PASTED_MIN_CHARS // 2:
            continue
        out.append(Pasted(author=str(getattr(said_, "author", "") or ""),
                          at=str(getattr(said_, "created_at", "") or ""), text=body.strip(),
                          kind=kind, order=order))
    return out
