"""Whether a card can START, and whether it can be proven when it ends (card readiness, S1).

THE QUESTION IS ASKED TWICE, BY ONE FUNCTION. When the cards of a requirement are written, and when
the factory is about to start one (`_do_preflight`). A card used to be asked nothing: it was built
to the end, and only then did the factory learn that a criterion named a card that was not
delivered (#46, #47, #48, #53), that the table it cited (a table of a document in the product's
context repository) was never in the builder's reach (#56, #67, #134), that its deliverable was
a business decision with nothing in the code to change (#67), or that no check of the project
could execute a layout criterion, so the review "could not verify it" and a person was handed the
merge with the whole project's queue held behind it.

PURE, NO MODEL. Everything here is a regular expression, a set lookup or a string comparison on
data the caller already has, so the answer is the same at writing and at starting, can be
recomputed from the card, and costs nothing to ask again.

THE THREE PROBLEMS, plus the one a person clears:

  UNCITED_MATERIAL      the card points at material the builder cannot open — "table B8 of the
                        decision package", "as written in the questionnaire", "the attached
                        spreadsheet" — and neither quotes it nor names a path in the builder's
                        reach.
  NO_CHECK              a criterion that no gate of the project can execute: a layout criterion in a
                        project with no browser gate, a named gate the project does not have, any
                        criterion in a project with no gate at all.
  NOT_CODE              the deliverable is a business document or a decision, which belongs with the
                        requirements, not with a builder that can only change the code repository.
  MANUAL_UNACCEPTED     the card carries a criterion verified by a person ("manual-verify") and no
                        person accepted that. THE MECHANISM, not its wiring: the card starts only
                        once `accept_manual_verify` wrote the person into the card's front matter.

A CARD ANOTHER CARD NAMES IS NOT ONE OF THEM (#1025). This check refused a card whose criterion
named a card it did not declare in `depends_on` ("UNDECLARED_REFERENCE"), at writing and at start:
a guess that read "they belong to #146" as "wait for #146", and returned a card nobody had decided
should wait. What a card waits for is a decision written on the card (`runtime/waits.py`): the
Tech Lead's when it writes the card or when an undecided card reaches the queue, a person's when
they correct it. It is never judged here.

WHERE EACH BITES. `WRITE_REFUSES` is what the floor of a written card refuses (the writer can fix
each by redrafting); `START_BLOCKS` is what stops a card from starting. A judge-only finding is
neither: it warns, and a warning never holds a queue.

WHAT A PATTERN READ OFF THE PROSE IS A SUSPICION, AND A SUSPICION DOES NOT STOP A START
(ready-before-the-lane, measured). Three of these are read off a card's sentences by a pattern: a
screen word in a criterion that names no check (`NO_CHECK`), a phrase that points at material
(`UNCITED_MATERIAL`), a title that asks for a business document (`NOT_CODE`). Replayed on one real
project's history, the first two refused 14 of 51 cards that were delivered without a stop — a
server criterion that happened to contain a screen word, a card whose own feature is the thing
the pattern looks for — and every one was proven by unit tests. A WRITER is told, and fixes it in
a sentence (`WRITE_REFUSES`). AT A START DOOR such a problem is `inferred`: it never refuses a
card (`stops_the_start`), it sends the card to the rehearsal, which opens the trees and answers
with evidence. What the card DECLARES — a gate it names that the project lacks, a deliverable it
says is a document, a criterion it marks for a person nobody accepted — is data, and stops the
start.

WHAT IS NOT KNOWN IS NOT JUDGED. `gates=None` (the manifest was not read), `board=None` (the board
was not asked) and `builder_reach=None` each mean "no data": the check that needs it says nothing,
because a false positive here would starve the queue, which is the one thing this gate must not do.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

# A CRITERION'S KIND IS THE CORE'S (`contracts/criteria.py`): read here by the names it had
from beeverforge.contracts.criteria import (  # noqa: F401
    _ABOUT_BEHAVIOUR,
    _BEHAVIOUR,
    _OWN_TEST,
    _READING,
    AFTER_MERGE,
    CHECK,
    DECLARED,
    GATE,
    JUDGEMENT,
    MANUAL_VERIFY,
    READING,
    RUNS_A_BROWSER,
    TEST,
    TEXT_FILE,
    UNRECOGNISED,
    WHAT_THE_RUN_DOES,
    Decided,
    _is_manual,
    about_a_file,
    artefacts_named,
    decide,
    expected_artefacts,
    gates_named,
    kind_of,
    limits_the_files,
    name_and_command,
    proof_for_the_card,
    proof_is_reading,
    runs_tests,
)

UNCITED_MATERIAL = "uncited_material"
NO_CHECK = "no_check"
NOT_CODE = "not_code"
MANUAL_UNACCEPTED = "manual_verify_unaccepted"
#: A WARNING, NEVER A BLOCK: the manifest declares no gate at all, which is unknown data (a silent
#: manifest keeps working as it always did, and merges nothing by itself: `all_passed` needs a
#: gate), so a `test` proof is not judged there. A project WITH gates and none that runs tests is a
#: PROJECT GAP.
NO_GATES_KNOWN = "no_gates_known"
#: A CRITERION NOTHING SAYS HOW TO PROVE: its text allows no proof (it asks for a person's
#: judgement), its writer named something that is not a proof of the set, or it is to be read and
#: the card delivers no document. The card's content: refined with the product owner.
NO_PROOF = "no_proof"
#: THE PROJECT CANNOT RUN THE PROOF: a `test` and no gate of the project runs tests, or something
#: seen after the merge and no watched pipeline. Not the requester's: the operators are told.
PROJECT_GAP = "project_gap"
#: THE CARD WAS WRITTEN FROM AN EARLIER TEXT of the requirement it names, which was written anew
#: under its number since (`product/new_text.py`): what it asks is not what was agreed to. It waits
#: to be written again, and nothing else about it matters before that.
EARLIER_TEXT = "earlier_text"
#: A CARD WRITTEN BY THE ROLES WITH A CRITERION THAT NAMES NO PROOF — refused at writing, with the
#: criterion and the five choices. A hand-written card is not refused at writing: its proofs are
#: decided at its start.
NO_PROOF_NAMED = "no_proof_named"

#: The kinds, in the order a card is told them: what the card is comes first.
ORDER = (EARLIER_TEXT, NOT_CODE, UNCITED_MATERIAL, NO_PROOF_NAMED, NO_PROOF, NO_CHECK, PROJECT_GAP,
         MANUAL_UNACCEPTED, NO_GATES_KNOWN)

#: What stops a card from STARTING. Every kind is deterministic; none is a judgement. The warning
#: (`NO_GATES_KNOWN`) is in neither set: it is said, and the card starts.
START_BLOCKS = frozenset(ORDER) - {NO_GATES_KNOWN, NO_PROOF_NAMED}
#: What the floor of a WRITTEN card refuses. A manual-verify card is written with its marker and
#: accepted afterwards, by a person, before it may start; a project gap is the operators', never
#: the writer's to redraft.
WRITE_REFUSES = frozenset(ORDER) - {MANUAL_UNACCEPTED, NO_GATES_KNOWN, PROJECT_GAP}

#: `deliverable` as the writer says it, and the one that is not the builder's.
DELIVERABLES = ("code", "document", "decision")
#: `DELIVERABLE: DOCUMENT HAS ONE MEANING` (proof at the source): a card that declares a document
#: is the BUILDER'S — written into the repository's docs or the product's context repository, and
#: proven by reading it (`document_in_the_repository`, `delivers_a_document`). Only a `decision` —
#: something a person decides — belongs with the requirements and not with the builder.
NOT_FOR_THE_BUILDER = frozenset({"decision"})

#: The check a criterion names when a person verifies it.
MANUAL = "manual-verify"


@dataclass(frozen=True)
class Problem:
    kind: str
    #: one plain sentence, for the writer who redrafts and for whoever reads the card
    text: str
    #: the references, passages or criteria it is about, as written
    refs: tuple[str, ...] = ()
    #: what the project lacks, for a `PROJECT_GAP` (`GAP_CAUSES`): said in the person's language
    causes: tuple[str, ...] = ()
    #: READ OFF THE CARD'S PROSE BY A PATTERN, not declared by the card: a suspicion. A writer is
    #: told it; a start door never refuses for it (`stops_the_start`) and rehearses the card. A
    #: proof the start check DECIDED from a criterion's words is such a reading of its prose; a
    #: proof the card NAMES is declared.
    inferred: bool = False


def stops_the_start(problem: Problem) -> bool:
    """Whether `problem` keeps a card from starting AT A DOOR: one of `START_BLOCKS` that the card
    DECLARES. A problem a pattern read off its prose (`inferred`) is a suspicion — the card is
    rehearsed, never refused for it."""
    return problem.kind in START_BLOCKS and not problem.inferred


# ── the requirement a card executes ────────────────────────────────────────────────────────────

_OWN_REQUIREMENT = re.compile(r"Executes \*\*REQ-0*(\d+)\*\*")


def requirement_of(card) -> int | None:
    """The number of the requirement the card executes (`Executes **REQ-0012**`), or None for a
    card that executes none — the key its questions are counted under (S4)."""
    found = _OWN_REQUIREMENT.search(getattr(card, "raw", "") or "")
    return int(found.group(1)) if found else None


def ref_key(ref: object) -> str:
    """One spelling of a card reference: `#12`, `12`, `REQ-0012`, `PROJ-31`."""
    text = str(ref or "").strip()
    number = re.fullmatch(r"#?0*(\d+)", text)
    if number:
        return f"#{number.group(1)}"
    req = re.fullmatch(r"REQ-0*(\d+)", text, re.IGNORECASE)
    if req:
        return f"REQ-{req.group(1)}"
    return text.upper()


# ── material the builder cannot open ───────────────────────────────────────────────────────────

_LOCATOR = (r"(?:table|tabela|section|seção|secao|chapter|capítulo|capitulo|appendix|apêndice|"
            r"apendice|annex|figure|figura|clause|cláusula|clausula)")
_LOCATED = re.compile(
    rf"\b(?P<locator>{_LOCATOR}\s+[A-Za-z]?\d+(?:[.\-]\d+)*[A-Za-z]?)\s+"
    r"(?:of|from|in|do|da|de|no|na|em)\s+(?:the\s+|o\s+|a\s+)?(?P<doc>[\w\-]+(?:\s[\w\-]+)?)",
    re.IGNORECASE)
_NOT_A_DOCUMENT = re.compile(r"(this|these|the following|same|esta|este|neste|nesta|esse|essa)\b",
                             re.IGNORECASE)
_AS_WRITTEN = re.compile(
    r"\b(?:as|conforme|como)\s+(?:is\s+|are\s+|was\s+|were\s+|foi\s+|est[áa]\s+)?"
    r"(?:written|described|specified|defined|stated|agreed|documented|escrit[oa]|descrit[oa]|"
    r"especificad[oa]|definid[oa]|combinad[oa]|documentad[oa])\s+"
    r"(?:in|on|at|by|em|no|na|nos|nas)\s+(?P<tail>[^.\n]*)", re.IGNORECASE)
_ATTACHED = re.compile(
    r"\battached\s+(?:file|document|spreadsheet|table|pdf|sheet|doc|mapping|list|questionnaire|"
    r"presentation|image|screenshot)\b"
    r"|\b(?:planilha|documento|arquivo|tabela|pdf|question[áa]rio)\s+anexad[oa]\b"
    r"|\b(?:em|vide|ver|veja|see)\s+(?:o\s+|the\s+)?(?:anexo|attachment)\b", re.IGNORECASE)
_PATH = re.compile(r"[\w./\-]+\.(?:md|txt|rst|ya?ml|json|csv|xlsx?|docx?|pdf|py|tsx?|js|sql|html)"
                   r"\b",
                   re.IGNORECASE)
_QUOTED = re.compile(r"“[^”\n]{40,}”|\"[^\"\n]{40,}\"")


def _quotes_something(text: str) -> bool:
    if "```" in text or _QUOTED.search(text):
        return True
    return any(len(line.strip().lstrip(">").strip()) >= 20
               for line in text.splitlines() if line.strip().startswith(">"))


#: A TEXT EVERYONE CAN OPEN: a public standard, the repository's own README, a link. "As defined in
#: RFC 9110" points at material the builder has; only a project's private document does not.
_PUBLIC = re.compile(r"\b(?:RFC|ISO|IEC|ECMA|WCAG|PEP|OWASP)[\s-]*[A-Za-z]*\s?\d+"
                     r"|\b(?:README|CONTRIBUTING|CHANGELOG)\b|https?://", re.IGNORECASE)


def _openable(sentence: str, relevant_docs: Sequence[str], reach: Callable[[str], bool] | None,
              product: Callable[[str], bool] | None = None, named: str = ""):
    """Whether a path in `sentence` is one the builder can open (a path the card names in
    `relevant_docs` counts; with no way to ask, a relative path gets the benefit of the doubt).

    THE PRODUCT'S DOCUMENTS ARE IN REACH TOO (builder-has-the-product): the builder's run lends it
    the product's context repository read only, so a path there, or the document `named` when one
    of the repository's files carries its name, is material the builder can open (`product`, from
    `runtime.product_material.reach_in`; None: the repository was not asked)."""
    if any(doc and doc in sentence for doc in relevant_docs) or _PUBLIC.search(sentence):
        return True
    for path in _PATH.findall(sentence):
        if "://" in path:
            continue
        if reach is None or reach(path) or (product is not None and product(path)):
            return True
    return bool(product is not None and named and product(named))


def _uncited(card, reach, product: Callable[[str], bool] | None = None) -> tuple[str, ...]:
    fields = [card.title, card.objective, card.context or "", card.from_parent or "",
              *card.in_scope, *(c.text for c in card.acceptance_criteria)]
    if _quotes_something("\n".join([*fields, card.raw or ""])):
        return ()
    docs = list(card.relevant_docs or [])
    out: list[str] = []
    for field in fields:
        for sentence in re.split(r"(?<=[.!?])\s+|\n", field or ""):
            hit = named = None
            located = _LOCATED.search(sentence)
            if located and not _NOT_A_DOCUMENT.match(located.group("doc")):
                hit = f"{located.group('locator')} of {located.group('doc')}"
                named = located.group("doc")
            elif _AS_WRITTEN.search(sentence):
                tail = _AS_WRITTEN.search(sentence).group("tail").strip()
                hit = f"as written in {tail[:40]}".strip()
                named = tail[:40]
            elif _ATTACHED.search(sentence):
                hit = named = _ATTACHED.search(sentence).group(0)
            if (hit and not _openable(sentence, docs, reach, product, named or "")
                    and hit not in out):
                out.append(hit)
    return tuple(out)


# ── the checks of the project ──────────────────────────────────────────────────────────────────

#: THE UNAMBIGUOUS WORDS OF A SCREEN. `page`, `render`, `align`, `style`, `tab`, `grid`, `colour`
#: and `font` are a server's words as much as a layout's ("pagination returns 20 items per page",
#: "the PDF renders the total"), and a hand-written backend card was returned for them with nothing
#: wrong: a card that wants a check on its look says screen, layout, CSS, a modal or a pixel.
_UI = re.compile(
    r"\b(layouts?|screens?|buttons?|modals?|dialogs?|css|styling|visual(?:ly)?|"
    r"responsive|pixels?|icons?|tooltips?|banners?|sidebars?|"
    r"tela|telas|botão|botões|ícones?|barra lateral)\b", re.IGNORECASE)


def _names(gates: Sequence[str]) -> str:
    return ", ".join(dict.fromkeys(name_and_command(g)[0] for g in gates)) or "none"


def _clip(text: str, limit: int = 70) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= limit else one[:limit].rsplit(" ", 1)[0] + "…"


def _unprovable(card, gates: Sequence[str] | None, *, watch: bool | None = None,
                review: bool | None = None,
                decided: Sequence[Decided | None] | None = None,
                document: bool | None = None,
                artefacts: bool | None = None) -> dict[str, list[tuple[str, bool]]]:
    """EVERY CRITERION HAS A PROOF, ACHIEVABLE IN THIS PROJECT NOW (proof at the source):
    `{no_check, gap, none, unknown}`, each a list of `(criterion, inferred)` — the criteria whose
    named gate the project lacks or whose look needs a browser gate it lacks; those whose proof the
    project cannot run (a `test` and no gate runs tests, something seen after the merge and no
    watched pipeline, a reading and no review); those nothing says how to prove (undecided, an
    unrecognised proof, a reading on a card that delivers no document); and the `test`s of a
    project whose manifest declares NO gate at all — unknown data, a warning.

    `inferred` is True where the problem rests on what was READ OFF THE CRITERION'S PROSE — a
    proof the start check decided, a screen word — and False where the card DECLARES it (a proof
    it names): a suspicion and a fact (`stops_the_start`).

    WHAT IS NOT KNOWN IS NOT JUDGED: `gates=None` (the manifest was not read) judges nothing here —
    no proof is "missing" and no project "lacks" anything on a manifest nobody read, and the
    caller says "not checked"; `watch=None`, `review=None` and `artefacts=None` judge nothing on
    them."""
    out: dict[str, list[tuple[str, bool]]] = {"no_check": [], "gap": [], "none": [],
                                              "unknown": []}
    if gates is None:
        return out
    decided = list(decided if decided is not None else proofs_of(card))
    document = delivers_a_document(card) if document is None else document
    has_browser = any(RUNS_A_BROWSER.search(g) for g in gates)
    for n, (criterion, d) in enumerate(zip(card.acceptance_criteria, decided, strict=False), 1):
        if d is None:
            continue            # a role's criterion that named none: `NO_PROOF_NAMED`
        label = _clip(criterion.text) + (f" [{d.said}]" if d.said else "")
        proof = d.proof
        inferred = d.because != DECLARED
        if proof is None and d.because == UNRECOGNISED and _a_gate_named(d.said, gates):
            continue            # a gate named by its bare name: the project declares it
        if proof is None:
            # A JUDGEMENT read off its words, or a check in free words: a suspicion at a door, the
            # card rehearsed (`stops_the_start`); its writer is told at writing
            out["none"].append((label, True))
        elif proof.kind == MANUAL_VERIFY:
            continue            # accepted by a person before the start (`_manual`)
        elif proof.kind == GATE:
            if not gates_named(proof.what, gates):
                out["no_check"].append((label, False))
        elif proof.kind == TEST:
            if not runs_tests(gates) and d.because == WHAT_THE_RUN_DOES:
                # WHAT A RUN DOES needs a check that fails without it, and nothing in the project
                # can run one the builder adds: the claim is not provable here — the card's
                out["none"].append((label, True))
            elif not gates:
                out["unknown"].append((label, inferred))
            elif not runs_tests(gates):
                out["gap"].append((label, inferred))
            elif not proof.what and _UI.search(criterion.text) and not has_browser:
                # A LOOK IS TESTED IN A BROWSER — suspected from a screen word, never a fact: a
                # component test may prove it as well, and only somebody who opens the tree can say
                out["no_check"].append((label, True))
        elif proof.kind == READING and review is False:
            # A READING IS READ BY THE REVIEW — of the document the card delivers, of a file it
            # names (`read: <path>`, held to the file by the door's contract) or of the change
            # itself: it needs a review the project runs, and nothing else
            out["gap"].append((label, inferred))
        elif proof.kind == AFTER_MERGE and (watch is False or (
                artefacts is False and _names_an_artefact(card, n))):
            out["gap"].append((label, inferred))
    return out


def _a_gate_named(said: str, gates: Sequence[str]) -> bool:
    """Whether `said` is the bare name of one of the project's `gates` (`name: command`)."""
    name = " ".join(str(said or "").split()).lower()
    return bool(name) and any(name == name_and_command(g)[0].lower() for g in gates)


def manual_criteria(criteria: Sequence[str], proves_with: Sequence[str] = ()) -> list[str]:
    """The criteria of a card that a person verifies (`proves_with` says `manual-verify`), clipped
    as `readiness` names them — what the requester is asked about, once per card (S3)."""
    checks = list(proves_with or []) + [""] * len(criteria)
    return [_clip(text) for text, check in zip(criteria, checks, strict=False)
            if _is_manual(check)]


def _manual(card) -> tuple[str, ...]:
    if card.manual_verify_accepted_by:
        return ()
    marked = [_clip(c.text) for c in card.acceptance_criteria if _is_manual(c.verified_by)]
    if marked:
        return tuple(marked)
    return ("the card",) if card.manual_verify else ()


def awaits_acceptance(card) -> tuple[str, ...]:
    """THE CRITERIA OF `card` THAT A PERSON VERIFIES AND NOBODY HAS ACCEPTED VERIFYING (`()` for a
    card that waits for no such acceptance). The one reading every surface asks — the start check,
    the record's answers, the card's state, the list of what holds the product — so that "waits for
    a person's acceptance" is said of the same cards everywhere."""
    return _manual(card)


# ── the deliverable ────────────────────────────────────────────────────────────────────────────

#: A title that ASKS FOR a business document: the verb, at most an article, the document, then
#: the end of the title or a word that says whose or about what ("of", "for", "de", "para"). A word
#: between the verb and the document ("the IAM policy", "a retry policy") or after it ("contract
#: tests", "the policy engine") makes it a thing of the code, and a card.
_DOCUMENT_TITLE = re.compile(
    r"^\s*(?:write|draft|prepare|author|escrever|redigir|elaborar|preparar)\s+"
    r"(?:(?:the|a|an|our|o|os|as|um|uma|nosso|nossa)\s+)?"
    r"(?:business (?:case|analysis|document|mapping)|memo|contract|policy|proposal|minutes|"
    r"termo|contrato|pol[ií]tica|minuta|proposta|ata|an[aá]lise de neg[óo]cio)"
    r"(?=\s*$|\s*[:,.;(]|\s+(?:of|for|with|to|on|about|between|de|do|da|dos|das|para|com|sobre|"
    r"entre)\b)", re.IGNORECASE)
#: What the title names of the code: an API's contract is the code's, whatever the verb.
_OF_THE_CODE = re.compile(
    r"\b(?:APIs?|endpoints?|schemas?|tests?|SDK|HTTP|GraphQL|gRPC|OpenAPI|webhooks?|JSON|YAML|"
    r"client|server|service|bucket|database|pipeline|module|component|function)\b",
    re.IGNORECASE)
_IN_THE_CODE_REPOSITORY = re.compile(r"\b(?:ADR|runbook|README|changelog)\b", re.IGNORECASE)


def deliverable_of(card) -> str:
    """What the card delivers: the writer's `deliverable`, or, when the card says none (a card
    written by hand, or before the field), `document` for a title that asks to write a business
    document, else `code`. A document — an ADR, a runbook, an analysis — is the builder's, proven by
    reading it; only a `decision` is not (`NOT_FOR_THE_BUILDER`)."""
    said = (card.deliverable or "").strip().lower()
    if said in DELIVERABLES:
        return said
    title = card.title or ""
    if (_DOCUMENT_TITLE.match(title) and not _OF_THE_CODE.search(title)
            and not _IN_THE_CODE_REPOSITORY.search(title)):
        return "document"
    return "code"


#: Where a project keeps its documents when its manifest names no folder for them.
DOCS_FOLDERS = ("docs",)
#: A path a document is written at — prose formats, never code.
_DOCUMENT_PATH = re.compile(r"[\w./\-]+\.(?:md|markdown|rst|txt|adoc)\b", re.IGNORECASE)
#: AN ADR AS THE DELIVERABLE, never as a reference: "an ADR for the plan lifecycle", "ADR proposal"
#: and "architecture decision record" ask for one; "as ADR-0012 says" and "ADR 12" cite one.
_ADR_DELIVERED = re.compile(
    r"\bADRs?\b(?![\s\-]*\d)|\barchitecture decision records?\b"
    r"|\bregistros? de decis(?:ão|ao|ões|oes) de arquitetura\b", re.IGNORECASE)


def _top_folder(pattern: object) -> str:
    """The folder a `docs:` entry of the manifest names, up to its first glob — `docs/adr` for
    `docs/adr/*.md`, `""` for a file at the root."""
    parts = str(pattern or "").strip().lstrip("./").split("/")[:-1]
    folders: list[str] = []
    for part in parts:
        if not part or any(c in part for c in "*?["):
            break
        folders.append(part)
    return "/".join(folders)


def docs_folders(manifest) -> tuple[str, ...]:
    """The folders of the code repository the project keeps its documents in: `docs/` and the top
    folder of every `docs:` entry its manifest declares (decision records, architecture,
    guidelines)."""
    docs = getattr(manifest, "docs", None)
    entries = [getattr(docs, "constraints", None), getattr(docs, "architecture", None),
               *(getattr(docs, "guidelines", None) or [])]
    found = list(DOCS_FOLDERS)
    for entry in entries:
        top = _top_folder(entry)
        if top and top not in found:
            found.append(top)
    return tuple(found)


def document_in_the_repository(card, folders: Sequence[str] = DOCS_FOLDERS) -> str:
    """Why `card` delivers a DOCUMENT IN THE CODE REPOSITORY — one plain clause — or `""` when it
    delivers code (builder-has-the-product, rule 2). Three signs, in this order: the card declares
    its deliverable a document; it names a prose file under one of the project's documentation
    `folders` (`docs_folders`); its title or objective asks for an architecture decision record.

    NOT `deliverable_of`, which answers whether the card is the builder's at all: an ADR, a runbook
    or an analysis written in the repository's `docs/` IS the builder's (it says `code`), and this
    says how the builder delivers it — as a document, checked by reading, with its open points."""
    if (getattr(card, "deliverable", None) or "").strip().lower() == "document":
        return "the card declares its deliverable a document"
    fields = [card.title, card.objective, *card.in_scope,
              *(c.text for c in card.acceptance_criteria)]
    for text in fields:
        for path in _DOCUMENT_PATH.findall(text or ""):
            clean = path.lstrip("./")
            for folder in folders:
                if clean.startswith(folder.strip("/") + "/"):
                    return (f"the card names `{clean}`, under the project's documentation folder "
                            f"`{folder.strip('/')}/`")
    if _ADR_DELIVERED.search(card.title or "") or _ADR_DELIVERED.search(card.objective or ""):
        return "the card asks for an architecture decision record"
    return ""


def document_paths(card, folders: Sequence[str] = DOCS_FOLDERS) -> list[str]:
    """The prose files under the project's documentation `folders` a DOCUMENT card names — where its
    document is (K8) — or `[]` for a card that delivers code."""
    if not document_in_the_repository(card, folders):
        return []
    found: list[str] = []
    for text in [card.title, card.objective, *card.in_scope,
                 *(c.text for c in card.acceptance_criteria)]:
        for path in _DOCUMENT_PATH.findall(text or ""):
            clean = path.lstrip("./")
            if any(clean.startswith(f.strip("/") + "/") for f in folders) and clean not in found:
                found.append(clean)
    return found


def reading_criteria(criteria, *, document: bool, prose_only: bool | None) -> list[str]:
    """THE CRITERIA WHOSE PROOF IS A READING (K8): THE ONES THE CARD SAYS ARE (the stop of
    2026-12-12) — a criterion's kind is decided before the card runs (`kinds_of`, written on the
    card by its writer or by the start check), and a criterion of such a card that names none is a
    check. Only a card that carries NO kind at all — written and started before kinds were — falls
    back to the inference K8 shipped with: a criterion of a DOCUMENT card whose change touched only
    prose documents is about that document's content. Anything else is a check, verified only when
    something executed it."""
    criteria = list(criteria or ())
    declared = [proof_is_reading(getattr(c, "verified_by", None)) for c in criteria]
    if any(kind is not None for kind in declared):
        return [str(c.text) for c, kind in zip(criteria, declared, strict=True) if kind]
    return [str(c.text) for c in criteria if document and prose_only is True]


# ── a criterion's kind, decided before the card runs (the stop of 2026-12-12) ──────────────────

def delivers_documents(card) -> str:
    """What `card` says it delivers into the product's context repository (T7, `Ticket.delivers`):
    `documents`, `both`, or "" for a card that says nothing or delivers code."""
    said = str(getattr(card, "delivers", "") or "").strip().lower()
    return said if said in ("documents", "both") else ""


def is_a_document_card(card, folders: Sequence[str] = DOCS_FOLDERS) -> bool:
    """Whether `card` delivers a document: into the product's context repository (it says so,
    `delivers`), or in the code repository (`document_in_the_repository`)."""
    return bool(delivers_documents(card) or document_in_the_repository(card, folders))


def kinds_of(card, folders: Sequence[str] = DOCS_FOLDERS) -> list[str]:
    """Each criterion's kind, in order (`kind_of`)."""
    document = is_a_document_card(card, folders)
    only = delivers_documents(card) == "documents"
    return [kind_of(c, document=document, documents_only=only) for c in card.acceptance_criteria]


def kinds_to_write(card, folders: Sequence[str] = DOCS_FOLDERS) -> list[str] | None:
    """What the card's `proves_with` should say once the start check decided the kinds nobody
    declared: each declared entry as its writer wrote it, each other one its kind — or None when
    every criterion already names its proof (nothing to write)."""
    criteria = list(card.acceptance_criteria or ())
    if not criteria or all((c.verified_by or "").strip() for c in criteria):
        return None
    decided = kinds_of(card, folders)
    return [(c.verified_by or "").strip() or kind for c, kind in zip(criteria, decided,
                                                                      strict=True)]


# ── each criterion's proof, fixed before the card starts (proof at the source) ─────────────────

#: A DOCUMENT AS WHAT THE CARD WRITES, said in its own words: "a written assessment", "a document in
#: the repository's docs", "the decision tables", "the review package". With the signs of
#: `is_a_document_card`, what makes a card one that delivers a document — whose criteria about what
#: the document holds are proven by reading it.
_WRITTEN_DELIVERABLE = re.compile(
    r"\bwritten\s+(?:assessment|analysis|report)s?\b"
    r"|\b(?:document|assessment|analysis|report|mapping|ADR)s?\s+(?:in|under|into)\s+(?:the\s+)?"
    r"(?:repository'?s?\s+|project'?s?\s+)?docs\b"
    r"|\bdecision\s+tables?\b|\breview\s+package\b"
    r"|\bavalia[çc][ãa]o\s+escrita\b|\bdocumento\s+(?:em|no|na)\s+docs\b"
    r"|\btabelas?\s+de\s+decis[ãa]o\b|\bpacote\s+de\s+revis[ãa]o\b", re.IGNORECASE)


def delivers_a_document(card, folders: Sequence[str] = DOCS_FOLDERS) -> bool:
    """Whether `card` delivers a document — into the context repository, in the code repository
    (`is_a_document_card`), or by its own words (`_WRITTEN_DELIVERABLE`: "a written assessment",
    "a document in the repository's docs")."""
    if is_a_document_card(card, folders):
        return True
    texts = [card.title or "", card.objective or "",
             *(c.text for c in card.acceptance_criteria)]
    return any(_WRITTEN_DELIVERABLE.search(t) for t in texts)


#: A FILE OF CODE named on a card — what makes its change more than text. A library named with a
#: file's extension (`Node.js`) is not one.
_CODE_FILE = re.compile(
    r"(?<![\w./\-])(?!(?:node|next|vue|nuxt|react|express|three|d3)\.js\b)[\w./\-]*\w\.(?:py|pyi|"
    r"js|jsx|ts|tsx|mjs|cjs|vue|svelte|cs|fs|vb|go|rs|java|kt|scala|rb|php|sh|bash|ps1|sql|html|"
    r"css|scss|cc|cpp|hpp|swift|tf|ex|exs|lua|ipynb|csproj)\b", re.IGNORECASE)


def _prose_of(card) -> list[str]:
    """The card's own prose but for its criteria and what it leaves out: the sections no field
    carries too — what was asked, the words of who asked."""
    from beeverforge.adapters.tracker.parse import OUT_OF_SCOPE, named_as, unnamed_text

    raw = getattr(card, "raw", "") or ""
    return [str(x) for x in (card.title, card.objective, getattr(card, "context", ""),
                             *(card.in_scope or []),
                             *(text for heading, text in unnamed_text(raw)
                               if named_as(heading) != OUT_OF_SCOPE)) if x]


def changes_only_text(card) -> bool:
    """Whether what `card` SAYS IT CHANGES is configuration or documents only: it names such a file,
    names no file of code anywhere but in what it leaves out, and says it changes nothing else —
    by a criterion that limits the files, or by every criterion being about a file. A card that
    names a page beside a behaviour ("the list shows when…", "docs/x.md explains it") is not one."""
    criteria = [str(c.text) for c in card.acceptance_criteria or ()]
    prose = _prose_of(card)
    if any(_CODE_FILE.search(t) for t in [*prose, *criteria]):
        return False
    if not any(TEXT_FILE.search(t) for t in [card.title or "", card.objective or "",
                                             *(card.in_scope or []), *criteria]):
        return False
    about, every = False, bool(criteria)
    for text in criteria:
        about = about_a_file(text, about)
        every = every and about
    return every or any(limits_the_files(t) for t in criteria)


def proofs_of(card, folders: Sequence[str] = DOCS_FOLDERS, *,
              artefacts: bool | None = None) -> list[Decided]:
    """EACH CRITERION'S PROOF, in order (`contracts.criteria.decide`): its writer's, else decided
    from its text on what the card delivers — or UNDECIDED, which never starts. `artefacts` is
    whether the watch can look inside the run it watches (None: not known, read as no).

    WHAT THE CARD ASKS FOR IN WORDS IS NEVER REPLACED: on a criterion, or over the whole card
    (`proof_for_the_card`)."""
    return decide(card.acceptance_criteria, document=delivers_a_document(card, folders),
                  documents_only=delivers_documents(card) == "documents",
                  artefacts=bool(artefacts), only_text=changes_only_text(card),
                  for_all=proof_for_the_card(_prose_of(card)))


def proofs_to_write(card, folders: Sequence[str] = DOCS_FOLDERS, *,
                    artefacts: bool | None = None) -> list[str] | None:
    """What the card's `proves_with` says once the start check decided every proof nobody named:
    each named entry as its writer wrote it, each decided one spelled — or None when there is
    nothing to write (every criterion named its proof, or one is undecided: such a card does not
    start, and nothing half-decided is written on it)."""
    criteria = list(card.acceptance_criteria or ())
    if not criteria:
        return None
    decided = proofs_of(card, folders, artefacts=artefacts)
    if any(d.proof is None for d in decided):
        return None
    spelled = [d.spelled for d in decided]
    if spelled == [(c.verified_by or "").strip() for c in criteria]:
        return None
    return spelled


#: THE FIVE CHOICES, as a person is told them when a criterion names none.
CHOICES = ("`test` (a test the card adds, run by a gate), `gate:<name>` (a gate the project "
           "declares), `reading` (the document it delivers, read against it), "
           "`after-merge[:what]` (the default branch's watched pipeline, after the merge) or "
           "`manual-verify` (the requester, by hand, accepted before the start)")


def _proofs_named(card) -> tuple[str, ...]:
    """The criteria of a card WRITTEN BY THE ROLES that name no proof — `N “text”` each."""
    return tuple(f"{i} “{_clip(c.text)}”" for i, c in enumerate(card.acceptance_criteria, 1)
                 if not (c.verified_by or "").strip())


# ── the function ───────────────────────────────────────────────────────────────────────────────

def readiness(card, siblings: Sequence = (), board: Mapping[str, str | None] | None = None,
              gates: Sequence[str] | None = None,
              builder_reach: Callable[[str], bool] | None = None,
              product_reach: Callable[[str], bool] | None = None, *,
              watch: bool | None = None, folders: Sequence[str] = DOCS_FOLDERS,
              written: bool = False, review: bool | None = None,
              artefacts: bool | None = None) -> list[Problem]:
    """What stops `card` from starting, in `ORDER` — `[]` when nothing does.

    `card` is a `Ticket`; `gates` the project's blocking checks as `name: command` (None: not
    read, nothing is judged on them); `builder_reach` answers whether a path is one the builder can
    open in the code repository (None: not known); `product_reach` whether material lives in the
    product's context repository, which the builder is lent read only (None: not asked —
    `runtime.product_material.reach_for`). `siblings` and `board` are taken and NOT READ since
    #1025: they served the refusal of a card another card names, and what a card waits for is not
    this check's.

    EVERY CRITERION HAS AN ACHIEVABLE PROOF (proof at the source): `watch` is whether the project
    declares a watched pipeline for what is seen after the merge (None: not asked), `artefacts`
    whether its forge can list what a run of it published, which a criterion that names an
    artefact needs (None: not asked), `folders` its documentation folders. `written` asks it of a
    card the ROLES wrote, at writing: there every criterion must NAME its proof
    (`NO_PROOF_NAMED`) — nothing is decided for it."""
    problems: list[Problem] = []
    earlier = str(getattr(card, "earlier_text", "") or "")
    if earlier:
        return [Problem(
            EARLIER_TEXT,
            f"This card was written from an earlier text of {earlier}, which was written anew "
            f"since: its objective and its criteria have to be written again from the text that "
            f"stands now.", (earlier,))]
    kind = deliverable_of(card)
    if kind in NOT_FOR_THE_BUILDER:
        problems.append(Problem(
            NOT_CODE,
            f"The deliverable of this card is a {kind}, which belongs with the product's "
            f"requirements and not with the builder, who can only change the code repository: "
            f"write it with the requirements, and open a card only for what changes the code.",
            (kind,),
            # the card SAYS it (`deliverable:`), or its title was read as saying it
            inferred=(card.deliverable or "").strip().lower() not in DELIVERABLES))
    cited = _uncited(card, builder_reach, product_reach)
    if cited:
        problems.append(Problem(
            UNCITED_MATERIAL,
            f"The card points at {', '.join(cited)}, which the builder cannot open: quote the part "
            f"it needs on the card, or name the file of the code repository or of the product's "
            f"documents that holds it.", cited, inferred=True))
    unnamed = _proofs_named(card) if written else ()
    if unnamed:
        problems.append(Problem(
            NO_PROOF_NAMED,
            f"Criterion {'; criterion '.join(unnamed)} names no proof: write one of {CHOICES}.",
            unnamed))
    document = delivers_a_document(card, folders)
    decided = proofs_of(card, folders, artefacts=artefacts)
    if written:
        # NOTHING IS DECIDED FOR A ROLE'S CARD: a criterion it named no proof for is refused above
        decided = [d if (c.verified_by or "").strip() else None
                   for c, d in zip(card.acceptance_criteria, decided, strict=True)]
    found = _unprovable(card, gates, watch=watch, review=review, decided=decided,
                        document=document, artefacts=artefacts)
    # A CRITERION THE WATCH WOULD HAVE TO LOOK INSIDE THE RUN FOR, on a forge that cannot list
    unlisted = artefacts is False and watch is not False and _names_an_artefact(card)
    unknown = [label for label, _ in found["unknown"]]
    # ONE PROBLEM PER KIND AND PER WAY IT WAS FOUND: what the card declares stops a start, what a
    # pattern read off its prose is a suspicion (`inferred`, `stops_the_start`)
    for inferred in (False, True):
        none = tuple(label for label, how in found["none"] if how is inferred)
        lacking = tuple(label for label, how in found["no_check"] if how is inferred)
        gap = tuple(label for label, how in found["gap"] if how is inferred)
        if none:
            problems.append(Problem(
                NO_PROOF,
                f"Nothing says how {'; '.join(f'“{c}”' for c in none)} will be proven: "
                f"{_why_none(card, decided, document)}. Rewrite it so one proof settles it, or "
                f"name its proof: {CHOICES}.", none, inferred=inferred))
        if lacking:
            why = ("the project has no browser or end-to-end gate" if inferred
                   else f"no gate of the project can execute it (it has: {_names(gates or ())})")
            problems.append(Problem(
                NO_CHECK,
                f"Nothing can prove {'; '.join(f'“{c}”' for c in lacking)}: {why}. Rewrite the "
                f"criterion so a check executes it, give the card its own test, or mark it "
                f"{MANUAL} so a person accepts verifying it.", lacking, inferred=inferred))
        if gap:
            problems.append(Problem(
                PROJECT_GAP,
                f"This project cannot run the proof of {'; '.join(f'“{c}”' for c in gap)}: "
                f"{_why_gap(card, decided, gates, watch, review, unlisted)}. That is for the "
                f"people who run the factory, who are told; nothing is asked of the requester.",
                gap,
                causes=_gap_causes(decided, gates, watch, review, unlisted), inferred=inferred))
    manual = _manual(card)
    if unknown:
        problems.append(Problem(
            NO_GATES_KNOWN,
            f"The project declares no gate, so nothing can run the tests that prove "
            f"{'; '.join(f'“{c}”' for c in unknown)}: the card starts, and a gate that runs the "
            f"tests (or a manual-verify acceptance) is what lets it merge by itself.", unknown))
    if manual:
        problems.append(Problem(
            MANUAL_UNACCEPTED,
            f"{'; '.join(manual)} will be verified by a person, and no person has accepted that "
            f"yet: the card does not start before one does. A person accepts it by writing "
            f"`manual_verify_accepted_by: <name>` in the card's front matter.", manual))
    return sorted(problems, key=lambda p: ORDER.index(p.kind))


def _why_none(card, decided: Sequence[Decided | None], document: bool) -> str:
    """Why the criteria nothing can prove have no proof, one clause per cause."""
    out: list[str] = []
    for d in decided:
        if d is None:
            continue
        if d.proof is None and d.because == JUDGEMENT:
            out.append("it asks for a person's judgement, which nothing executes")
        elif d.proof is None and d.because == UNRECOGNISED:
            out.append(f"its proof “{_clip(d.said, 40)}” is not one of the five")
        elif d.because == WHAT_THE_RUN_DOES:
            out.append("it claims what a run does or leaves, which a green run alone does not "
                       "prove, and nothing in the project runs a check the builder could add "
                       "that fails without it")
    return "; ".join(dict.fromkeys(out)) or "its text allows no proof"


def _names_an_artefact(card, n: int = 0) -> bool:
    """Whether a criterion of `card` (criterion `n`, or any) DECLARED as seen after the merge needs
    the watch to look inside the run (`criteria.expected_artefacts`)."""
    return any(not n or at == n for at, _names in expected_artefacts(card))


#: What a project lacks to run a proof: no gate runs tests, no watched pipeline, no review, a forge
#: that cannot list what a run published.
NO_TEST_GATE, NO_WATCH, NO_REVIEW = "no-test-gate", "no-watch", "no-review"
NO_LISTING = "no-listing"
GAP_CAUSES = (NO_TEST_GATE, NO_WATCH, NO_REVIEW, NO_LISTING)


def _gap_causes(decided: Sequence[Decided | None], gates: Sequence[str] | None,
                watch: bool | None, review: bool | None = None,
                unlisted: bool = False) -> tuple[str, ...]:
    kinds = {d.proof.kind for d in decided if d is not None and d.proof is not None}
    out: list[str] = []
    if TEST in kinds and gates and not runs_tests(gates):
        out.append(NO_TEST_GATE)
    if AFTER_MERGE in kinds and watch is False:
        out.append(NO_WATCH)
    if READING in kinds and review is False:
        out.append(NO_REVIEW)
    if unlisted:
        out.append(NO_LISTING)
    return tuple(out)


def _why_gap(card, decided: Sequence[Decided | None], gates: Sequence[str] | None,
             watch: bool | None, review: bool | None = None, unlisted: bool = False) -> str:
    """What the project lacks to run the proofs it cannot run."""
    kinds = {d.proof.kind for d in decided if d is not None and d.proof is not None}
    out: list[str] = []
    if TEST in kinds and gates is not None and not runs_tests(gates):
        out.append(f"no gate of the project runs tests (it has: {_names(gates)})")
    if AFTER_MERGE in kinds and watch is False:
        out.append("the project declares no watched pipeline for what is seen after the merge "
                   "(`post_merge_deploy`)")
    if READING in kinds and review is False:
        out.append("the project runs no review to read what the card delivers (`review_mode: "
                   "off`)")
    if unlisted:
        out.append("the project's forge cannot list what a run published, so the watch cannot see "
                   "whether the artefact is there — a check in the pipeline that fails without "
                   "it, proven by a `test`, can")
    return "; ".join(out)


# ── what a person is told ──────────────────────────────────────────────────────────────────────

_SAID = {
    "pt-BR": {
        EARLIER_TEXT: "o que ele pede vem de um texto anterior do {0}, que foi escrito de novo "
                      "depois: precisa ser escrito de novo a partir do texto atual",
        NOT_CODE: "o entregável é {0}, que fica com os requisitos e não com quem constrói o "
                  "código",
        UNCITED_MATERIAL: "o cartão cita {all}, que quem constrói não consegue abrir",
        NO_CHECK: "nenhuma verificação do projeto consegue provar: {all}",
        MANUAL_UNACCEPTED: "uma pessoa precisa aceitar verificar à mão: {all}",
        NO_GATES_KNOWN: "o projeto não declara nenhuma verificação: {all}",
        NO_PROOF: "nada diz como provar: {all} — nomeie uma prova: test, gate:<nome>, reading, "
                  "after-merge ou manual-verify",
        PROJECT_GAP: "o projeto não consegue executar a prova de: {all}",
        NO_TEST_GATE: "nenhuma verificação do projeto roda os testes",
        NO_WATCH: "o projeto não observa nenhum pipeline depois do merge (post_merge_deploy)",
        NO_REVIEW: "o projeto não roda nenhuma revisão para ler o que o cartão entrega",
        NO_LISTING: "o repositório do projeto não consegue listar o que uma execução publicou",
        NO_PROOF_NAMED: "um critério não nomeia sua prova: {all}",
    },
    "en": {
        EARLIER_TEXT: "what it asks comes from an earlier text of {0}, which was written anew "
                      "since: it has to be written again from the text that stands now",
        NOT_CODE: "the deliverable is a {0}, which belongs with the requirements and not with the "
                  "builder",
        UNCITED_MATERIAL: "the card cites {all}, which the builder cannot open",
        NO_CHECK: "no check of the project can prove: {all}",
        MANUAL_UNACCEPTED: "a person must accept verifying this by hand: {all}",
        NO_GATES_KNOWN: "the project declares no gate: {all}",
        NO_PROOF: "nothing says how to prove: {all} — name a proof: test, gate:<name>, reading, "
                  "after-merge or manual-verify",
        PROJECT_GAP: "the project cannot run the proof of: {all}",
        NO_TEST_GATE: "no gate of the project runs tests",
        NO_WATCH: "the project watches no pipeline after the merge (post_merge_deploy)",
        NO_REVIEW: "the project runs no review to read what the card delivers",
        NO_LISTING: "the project's forge cannot list what a run published",
        NO_PROOF_NAMED: "a criterion names no proof: {all}",
    },
}
_DELIVERABLE_NAMES = {"pt-BR": {"document": "um documento", "decision": "uma decisão"},
                      "en": {"document": "document", "decision": "decision"}}
_PREFIX = {"pt-BR": "Não pode começar ainda: ", "en": "It cannot start yet: "}


def said(problem: Problem, language: str | None = None) -> str:
    """`problem` as a person reads it, in `language` — one clause, no markup."""
    from beeverforge.product.voice import _pick

    table = _pick(_SAID, language)
    template = table[problem.kind]
    every = ", ".join(problem.refs)
    first = problem.refs[0] if problem.refs else ""
    if problem.kind == NOT_CODE:
        first = _pick(_DELIVERABLE_NAMES, language).get(first, first)
    said = template.format(first, all=every)
    causes = [table[c] for c in getattr(problem, "causes", ()) or () if c in table]
    return said + (f" ({'; '.join(causes)})" if causes else "")


def start_reason(problems: Iterable[Problem], language: str | None = None) -> str:
    """The one plain sentence a card that cannot start is returned with (at most the first
    three problems; the card comment and the skip note carry this and nothing else)."""
    from beeverforge.product.voice import _pick

    clauses = [said(p, language) for p in list(problems)[:3]]
    return (_pick(_PREFIX, language) + "; ".join(clauses) + ".")[:380]


# ── how the card will end, said at its start (proof at the source) ─────────────────────────────

_ENDS = {
    "en": {
        "auto": "It merges by itself when {what}{after}; nobody is asked.",
        "human": "A person merges it, as this project's merge policy says{when}{after}.",
        "when": ", once {what}",
        "by_hand": "It will wait for {who} to verify {criteria} by hand{after}.",
        "filed": "Its documents are filed when the review reads every criterion met; nobody is "
                 "asked.",
        "tests": "the project's tests pass and each criterion proven by them has a test that is "
                 "there and ran ({criteria})",
        "gates": "the gate {names} passes ({criteria})",
        "readings": "the review reads {criteria} {met} in {where}",
        "where": ("the document it delivers", "the change it makes"),
        "met": ("met", "met"), "confirmed": ("confirmed", "confirmed"),
        "and": " and ",
        "after": "; {criteria} {verb} {done} after the merge by the {pipeline} run",
        "is": "is", "are": "are",
        "run_does": " {criteria} {claim} what a run does or leaves ({about}), which a green run "
                    "alone does not prove: the change must add a pipeline step or a test that "
                    "fails without it.",
        "inside": " {criteria} {verb} met only if that run published {about}: the factory looks "
                  "inside it.",
        "claims": ("claims", "claim"),
        "criterion": "criterion {0}", "criteria": "criteria {0}",
        "Criterion": "Criterion {0}", "Criteria": "Criteria {0}",
        "a_person": "a person", "the_pipeline": "watched",
    },
    "pt-BR": {
        "auto": "Entra sozinho (merge) quando {what}{after}; ninguém é consultado.",
        "human": "Uma pessoa faz o merge, como manda a política deste projeto{when}{after}.",
        "when": ", quando {what}",
        "by_hand": "Vai esperar que {who} verifique à mão {criteria}{after}.",
        "filed": "Os documentos são arquivados quando a revisão lê todos os critérios atendidos; "
                 "ninguém é consultado.",
        "tests": "os testes do projeto passarem e cada critério provado por eles tiver um teste "
                 "que existe e foi executado ({criteria})",
        "gates": "a verificação {names} passar ({criteria})",
        "readings": "a revisão ler {criteria} {met} {where}",
        "where": ("no documento que ele entrega", "na mudança que ele faz"),
        "met": ("atendido", "atendidos"), "confirmed": ("confirmado", "confirmados"),
        "and": " e ",
        "after": "; {criteria} {verb} {done} depois do merge pela execução do pipeline "
                 "{pipeline}",
        "is": "é", "are": "são",
        "run_does": " {criteria} {claim} o que uma execução faz ou deixa ({about}), o que uma "
                    "execução verde sozinha não prova: a mudança precisa acrescentar um passo no "
                    "pipeline ou um teste que falhe sem isso.",
        "inside": " {criteria} só {verb} {done} se essa execução publicou {about}: a fábrica olha "
                  "dentro dela.",
        "claims": ("afirma", "afirmam"),
        "criterion": "o critério {0}", "criteria": "os critérios {0}",
        "Criterion": "O critério {0}", "Criteria": "Os critérios {0}",
        "a_person": "uma pessoa", "the_pipeline": "observado",
    },
}


def _numbers(indexes: Sequence[int], words: dict, *, capital: bool = False) -> str:
    """`criterion 3`, `criteria 1, 2 and 4` — counted from 1."""
    shown = [str(i + 1) for i in indexes]
    joined = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + words["and"] + shown[-1]
    key = "criterion" if len(shown) == 1 else "criteria"
    return words[key.capitalize() if capital else key].format(joined)


def _changes_configuration(card) -> bool:
    """Whether `card` changes only text, and some of it configuration rather than a document."""
    named = [m.group(0) for c in card.acceptance_criteria or ()
             for m in TEXT_FILE.finditer(str(c.text))]
    return changes_only_text(card) and any(not _DOCUMENT_PATH.fullmatch(n) for n in named)


def how_it_ends(card, decided: Sequence[Decided] | None = None, *, policy: str = "auto",
                requester: str = "", pipeline: str = "", folders: Sequence[str] = DOCS_FOLDERS,
                language: str | None = None, artefacts: bool | None = None) -> str:
    """HOW THE CARD WILL END, SAID AT ITS START: "merges by itself when the project's tests pass
    and each criterion proven by them has a test that is there and ran; criterion 3 is confirmed
    after the merge by the trunk run; nobody is asked" — or "will wait for <requester> to verify
    criterion 2 by hand". A person learns at the start, never at the end, that they will be asked.
    The `test` proof is said as what is checked; a criterion that claims what a run does or leaves
    is said to need a check that fails without it — or, where the watch can look inside the run
    (`artefacts`) and the criterion names what it publishes, to be met only if it is there. `""`
    for a card with no criteria or one whose
    proofs are not all decided (it does not start). PURE."""
    from beeverforge.product.voice import _pick

    words = _pick(_ENDS, language)
    decided = list(decided if decided is not None else
                   proofs_of(card, folders, artefacts=artefacts))
    if not decided or any(d.proof is None for d in decided):
        return ""
    if delivers_documents(card) == "documents":
        return words["filed"]
    kinds = [d.proof.kind for d in decided]

    def of(kind: str) -> list[int]:
        return [i for i, k in enumerate(kinds) if k == kind]

    def verb(many: Sequence) -> str:
        return words["is" if len(many) == 1 else "are"]

    tests, readings, later, by_hand = of(TEST), of(READING), of(AFTER_MERGE), of(MANUAL_VERIFY)
    gates: dict[str, list[int]] = {}
    for i, d in enumerate(decided):
        if d.proof.kind == GATE:
            gates.setdefault(d.proof.what, []).append(i)
    what: list[str] = []
    if tests:
        what.append(words["tests"].format(criteria=_numbers(tests, words)))
    what += [words["gates"].format(names=name, criteria=_numbers(at, words))
             for name, at in gates.items()]
    if readings:
        # A LINE OF CONFIGURATION IS NO DOCUMENT: it is read in the change
        what.append(words["readings"].format(
            criteria=_numbers(readings, words), met=words["met"][len(readings) > 1],
            where=words["where"][_changes_configuration(card)]))
    after = words["after"].format(criteria=_numbers(later, words), verb=verb(later),
                                  done=words["confirmed"][len(later) > 1],
                                  pipeline=pipeline or words["the_pipeline"]) if later else ""
    does = [i for i, d in enumerate(decided) if d.because == WHAT_THE_RUN_DOES]
    about = ", ".join(dict.fromkeys(decided[i].about or "run" for i in does))
    run_does = words["run_does"].format(criteria=_numbers(does, words, capital=True),
                                        claim=words["claims"][len(does) > 1],
                                        about=about) if does else ""
    looked = [i for i in later if artefacts and artefacts_named(
        f"{decided[i].proof.what} {card.acceptance_criteria[i].text}")]
    if looked:
        run_does += words["inside"].format(
            criteria=_numbers(looked, words, capital=True), verb=verb(looked),
            done=words["met"][len(looked) > 1], about=words["and"].join(dict.fromkeys(
                name for i in looked for name in (artefacts_named(decided[i].proof.what) or
                                                  artefacts_named(card.acceptance_criteria[i].text))
            )))
    if by_hand:
        return words["by_hand"].format(who=requester or words["a_person"],
                                       criteria=_numbers(by_hand, words), after=after) + run_does
    if str(policy or "").strip().lower() == "human":
        when = words["when"].format(what=words["and"].join(what)) if what else ""
        return words["human"].format(when=when, after=after) + run_does
    return words["auto"].format(what=words["and"].join(what), after=after) + run_does


# ── the manifest, and the person's acceptance ──────────────────────────────────────────────────

def gates_of(manifest) -> list[str]:
    """The project's BLOCKING gates as `name: command` — the repository-wide ones and each
    component's, its stack's own among them (`orchestrator.validation.applicable_validations` runs
    them). An advisory gate runs and reports, and proves nothing a merge may rest on."""
    from beeverforge.orchestrator.validation import as_gate
    from beeverforge.policy.presets import load_preset

    out: list[str] = []
    scopes = [manifest.validation]
    for component in manifest.components.values():
        shipped = {name: gate
                   for name, gate in (load_preset(component.stack).get("validate") or {}).items()
                   if name not in manifest.validation}
        scopes.append({**shipped, **component.validation})
    for scope in scopes:
        for name, raw in scope.items():
            # A GATE IN ANY OF ITS SHAPES: a stack's own may be a plain mapping, here and where the
            # manifest pinned it to a component, and its `advisory` is read all the same
            gate = as_gate(raw)
            if not gate.advisory:
                out.append(f"{name}: {gate.command}")
    return list(dict.fromkeys(out))         # two components of one stack bring the same gates


def accept_manual_verify(body: str, by: str, *, at: str = "") -> str:
    """`body` with `by` written into its front matter as the person who accepted that this card is
    verified by hand, and `at` as when (`manual_verify_accepted_at`) — ONCE PER CARD: a body that
    already has an acceptance is returned as it is.

    The pure half of the acceptance. What calls it is the chat's, not this module's: the product
    role asks the requester, and the yes is written here and saved with the tracker's own edit."""
    line = f"manual_verify_accepted_by: {json.dumps(by, ensure_ascii=False)}" + (
        f"\nmanual_verify_accepted_at: {json.dumps(at)}" if at else "")
    text = (body or "").replace("\r\n", "\n")
    fenced = text.startswith("---") and text.count("---") >= 2
    if fenced:
        _, fence, rest = text.split("---", 2)
        if re.search(r"^manual_verify_accepted_by:", fence, re.MULTILINE):
            return body
        return f"---{fence.rstrip()}\n{line}\n---{rest}"
    return f"---\n{line}\n---\n{text}"
