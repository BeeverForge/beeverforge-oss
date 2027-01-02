"""A criterion's kind: what proves it — a READING or a CHECK (K8, and the stop of 2026-12-12).

PURE, AND PART OF THE CORE: the review's port (`adapters/reviewer/base.py`) shows each criterion
with its kind, and the product layer decides and writes the kinds nobody declared before a card
runs (`product/readiness.py::kinds_of`, `product/criterion_kinds.py`). Both read them here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: A LINE THAT NAMES A GROUP OF CRITERIA AND IS NOT ONE: a Markdown heading (`### Exports`), a title
#: written in bold or italics alone (`**Exports**`, `__Exports:__`), or a line that ends in a colon
#: and so only introduces what follows (`Exports:`). A criterion is a promise; these are labels.
_HEADING = re.compile(
    r"^\s*(?:#{1,6}(?:\s|$)"                              # `### Exports`
    r"|(?:\*\*|__)(?!\s)[^*_\n]*?(?:\*\*|__)\s*:?\s*$"     # `**Exports**`, `**Exports**:`
    r"|(?:\*|_)(?!\s)[^*_\n]*?(?:\*|_)\s*:?\s*$)")        # `*Exports*`
_INTRODUCES = re.compile(r"[^\n]*:\s*$")                       # `Exports:`


def is_a_heading(text, *, colon: bool = True) -> bool:
    """Whether one listed line is a section heading and not a criterion. THE ONE PLACE THAT DECIDES
    IT: what counts, lists, files or checks criteria asks here, so a document that groups its
    numbered criteria under sub-headings never has the headings counted among them.

    `colon=False` leaves a line ending in a colon as a criterion: on a CARD such a bullet is a
    criterion that introduces its own sub-bullets (`The list offers these values:`), counted as the
    platform always counted it. A requirement's flat list of criteria has no such shape."""
    said = re.sub(r"^\s*(?:[-*+]\s+)?(?:\[[ xX]\]\s*)?", "", str(text or "")).strip()
    if not said or "\n" in said:
        return False
    return bool(_HEADING.match(said)) or (colon and bool(_INTRODUCES.match(said)))


_MARKER = re.compile(r"(?<!\S)(\d{1,3})[.)](?=\s)")   # `1.`, `2)` standing alone before a text


def numbered_under_a_label(text, *, colon: bool = True) -> list[str] | None:
    """The numbered criteria a group label carries, when `text` is ONE item that opens with a label
    (`is_a_heading`: `### Exports`, `**Exports**`, `Exports:`) and then numbers its criteria
    (`1. …`, `2) …`): each criterion as written, without its marker, in order. None when `text` is
    no such item. The numbers must count on (n, n+1, …), so a sentence that merely contains
    `section 3. Then` is never cut. A model that glues a sub-heading and its numbered criteria into
    one list item has them split here, and never loses them with the heading."""
    said = re.sub(r"^\s*(?:[-*+]\s+)?(?:\[[ xX]\]\s*)?", "", str(text or "")).strip()
    found = _MARKER.search(said)
    if not found:
        return None          # no numbers: nothing to split (and one that opens with a number has
    #                          no label before it: `is_a_heading("")` is False)
    label = said[:found.start()].strip()
    if not is_a_heading(label, colon=colon) or re.fullmatch(r"#{1,6}", label):
        return None          # `### 1. Intro` is a numbered heading, not a label with criteria
    if not _HEADING.match(label) and "\n" not in said[:found.start()]:
        return None          # `The list offers: 1. new 2. old` is ONE criterion that lists inline;
    #                          words ending in a colon are a label only on a line of their own
    marks, expected = [], int(found.group(1))
    for m in _MARKER.finditer(said, found.start()):
        if int(m.group(1)) == expected:
            marks.append(m)
            expected += 1
    ends = [m.start() for m in marks[1:]] + [len(said)]
    parts = [said[m.end():end].strip() for m, end in zip(marks, ends, strict=True)]
    return [part for part in parts if part]


def without_headings(items, *, colon: bool = True) -> list[str]:
    """`items` as the criteria they are, in order, as written: a heading is dropped, and an item
    that is a label with its numbered criteria glued behind it is those criteria, one item each."""
    kept: list[str] = []
    for item in items or ():
        split = numbered_under_a_label(item, colon=colon)
        if split:
            kept.extend(split)
        elif not is_a_heading(item, colon=colon):
            kept.append(item)
    return kept


_OWN_TEST = re.compile(r"^(?:a\s+)?new\s+test|^tests?\s*[:/]|\btests?/", re.IGNORECASE)


def _is_manual(proves_with: str | None) -> bool:
    """Whether a named proof is a person's verification — by its FORM (`parse`), never because a
    word of it says "manual": `new test: tests/test_manual_export.py` is a test and
    `read: docs/manual.md` a reading; "verified manually", "verificar manualmente" and
    "Verificação manual pelo requisitante" are a person's verification, in the project's own
    language."""
    proof = parse(proves_with)
    return proof is not None and proof.kind == MANUAL_VERIFY


#: A declared proof that is a READING (K8): manual verification, or a document read or reviewed
#: against the criterion — the kinds `verified_by` already carries (#1024).
_READING = re.compile(r"\b(manual|read|reading|review|reviewed|document)\b", re.IGNORECASE)


def proof_is_reading(verified_by: str | None) -> bool | None:
    """Whether a criterion's DECLARED proof is a reading (True), a check — a gate, a test, a command
    — (False), or None when it declares none.

    READ BY ITS FORM, NEVER BY ITS WORDS (proof at the source): a reading is what `parse` reads as
    `reading` (or a person's verification, which nothing executes either). A check described in
    words — "pytest -q; review the output", "a test that reads the document" — is a check, and so
    is anything `parse` cannot read: ambiguity counts as a check."""
    named = (verified_by or "").strip()
    if not named:
        return None
    proof = parse(named)
    return proof is not None and proof.kind in (READING, MANUAL_VERIFY)


#: THE TWO KINDS OF PROOF a criterion has: a READING of what the card delivers, verified by the
#: independent review reading it; or a CHECK, verified only by something that executed it.
READING, CHECK = "reading", "check"

#: WHAT MAKES A CRITERION ABOUT BEHAVIOUR — something run, executed, returned, validated, loaded or
#: configured — in each language a card is written in. Such a criterion is a CHECK whatever card it
#: is on: conservative, because a reading that should have been a check merges what nothing ran.
_ABOUT_BEHAVIOUR = {
    "en": (r"tests?|tested|runs?|running|execut\w*|returns?|respond\w*|pass(?:es|ed)?|fails?|"
           r"build\w*|compil\w*|endpoints?|api|requests?|responses?|commands?|scripts?|exit|ci|"
           r"pipelines?|valid\w*|loads?|loaded|pars\w*|configur\w*|config|schemas?|yaml|json"),
    "pt-BR": (r"testes?|testad\w*|execut\w*|roda\w*|retorn\w*|respond\w*|passa\w*|falha\w*|"
              r"compil\w*|valida\w*|carrega\w*|configura\w*"),
}
_BEHAVIOUR = re.compile(r"\b(?:" + "|".join(_ABOUT_BEHAVIOUR.values()) + r")\b", re.IGNORECASE)


def kind_of(criterion, *, document: bool, documents_only: bool = False) -> str:
    """A criterion's kind: as its writer declared it (`verified_by`, `proof_is_reading`), else —
    deciding for nobody declared one — on a card that delivers ONLY documents into the product's
    context repository a READING (a check would make it a card that also changes code, T7);
    otherwise a READING only on a card that delivers a document and only when it says nothing about
    behaviour (`_ABOUT_BEHAVIOUR`); a CHECK otherwise."""
    declared = proof_is_reading(getattr(criterion, "verified_by", None))
    if declared is not None:
        return READING if declared else CHECK
    if documents_only:
        return READING
    if document and not _BEHAVIOUR.search(str(getattr(criterion, "text", "") or "")):
        return READING
    return CHECK


# ── THE PROOF, FIXED BEFORE THE CARD STARTS (proof at the source) ──────────────────────────────
#
# A CARD COULD START ALTHOUGH NOTHING SAID HOW ITS CRITERIA WOULD BE PROVEN, and at its end a
# reviewing model's "unknown: nothing executed this" held the merge for a business person. The
# rule: every criterion has a PROOF — an oracle and a moment — fixed before the card starts, from
# a CLOSED set. Its writer names it (`proves_with`); for a criterion nobody named, the start check
# decides it here, deterministically, where the text allows, and a criterion the text allows none
# for is UNDECIDED, which never starts and is never silently a pass.
#
#   proof            oracle                                          moment   verdict by
#   test             a test the builder writes or extends, run by    before   the gates
#                    a declared gate
#   gate:<name>      a gate the project declares                     before   that gate
#   reading          the delivered document read against it          before   the review: met / not
#   after-merge      the default branch's watched pipeline: its      after    the watch
#     [:what]        run, an artefact it names, the environment
#   manual-verify    the requester, by hand, accepted before start   before   the requester

TEST, GATE, AFTER_MERGE, MANUAL_VERIFY = "test", "gate", "after-merge", "manual-verify"
#: THE CLOSED SET, in the order a person is told the five choices.
PROOFS = (TEST, GATE, READING, AFTER_MERGE, MANUAL_VERIFY)
#: The proofs something executes before the merge: their verdict is the gates' result.
EXECUTED = frozenset({TEST, GATE})
#: When a proof happens.
BEFORE_THE_MERGE, AFTER_THE_MERGE = "before", "after"

#: WHY A CRITERION HAS THE PROOF IT HAS — a key, worded by whoever tells a person
#: (`product/readiness.py`), so the core carries no sentence in any language.
DECLARED = "declared"            # its writer named it
UNRECOGNISED = "unrecognised"    # its writer named something that is not a proof of the set
A_TEST_IS_NAMED = "a-test-is-named"  # the criterion itself says a test proves it
BEHAVIOUR = "behaviour"          # about what the code does
THE_DOCUMENT = "the-document"    # about the content of the document the card delivers
DOCUMENT_CARD = "document-card"  # on a card that delivers a document, it names no behaviour
CODE_CARD = "code-card"          # on a card that delivers code, no word of it points elsewhere
DOCUMENTS_ONLY = "documents-only"  # a card that delivers only documents into the context repo
THE_RUN_AFTER = "the-run-after"  # that the default branch's watched run goes green, or deploys
WHAT_THE_RUN_DOES = "what-the-run-does"  # what a run does or leaves (an artefact, a digest, a
#                                  step): a green run alone does not prove it — a check that fails
#                                  without it does, added by the change
THE_ARTEFACT = "the-artefact"    # only that a run publishes a file it names, on a project whose
#                                  forge can list what a run published: the watch looks for it
SAID_IN_WORDS = "said-in-words"  # the card's own words ask for that proof: "proven by reading"
THE_FILES_IT_CHANGES = "the-files-it-changes"  # it limits which files change: read off the change
ABOUT_A_FILE = "about-a-file"    # on a card that changes only configuration or documents, it says
#                                  what a file holds
JUDGEMENT = "judgement"          # asks for a person's judgement: nothing can decide it
BECAUSE = (DECLARED, UNRECOGNISED, A_TEST_IS_NAMED, BEHAVIOUR, THE_DOCUMENT, DOCUMENT_CARD,
           CODE_CARD, DOCUMENTS_ONLY, THE_RUN_AFTER, WHAT_THE_RUN_DOES, THE_ARTEFACT,
           SAID_IN_WORDS, THE_FILES_IT_CHANGES, ABOUT_A_FILE, JUDGEMENT)

#: THE WORD THE START CHECK OF 2026-12-12 WROTE for a criterion nobody declared, before the set
#: was closed. It was the platform's own decision, never a writer's, so it is decided again.
_LEGACY = frozenset({CHECK})


@dataclass(frozen=True)
class Proof:
    """One criterion's proof: its `kind` (one of `PROOFS`) and what it names — the gate, the test's
    path, what is seen after the merge."""

    kind: str
    what: str = ""

    @property
    def spelled(self) -> str:
        """As a card's `proves_with` carries it, and as `parse` reads it back."""
        if self.kind == GATE:
            return f"gate:{self.what}"
        if self.kind in (TEST, AFTER_MERGE) and self.what:
            return f"{self.kind}: {self.what}"
        return self.kind

    @property
    def moment(self) -> str:
        return AFTER_THE_MERGE if self.kind == AFTER_MERGE else BEFORE_THE_MERGE


@dataclass(frozen=True)
class Decided:
    """What one criterion is proven by, and why: `proof` None is UNDECIDED (`because` says which
    way). `said` is its writer's words when it named one; `ignored` the part of them that is not a
    proof of the set, said and never read."""

    proof: Proof | None
    because: str
    said: str = ""
    ignored: str = ""
    #: what it claims a run leaves, when that is why its proof is a check (`WHAT_THE_RUN_DOES`):
    #: the artefacts it names, or "run"
    about: str = ""

    @property
    def spelled(self) -> str:
        """What the card's `proves_with` carries for it: its writer's words as written, the
        decided proof spelled, or "" when undecided."""
        if self.because == DECLARED:
            return self.said
        return self.proof.spelled if self.proof is not None else ""


# ── a named proof, read ─────────────────────────────────────────────────────────────────────────

_WORD = r"[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*"
_A_FILE = (r"[\w.\-]*\.(?:py|[cm]?[jt]sx?|vue|svelte|go|rs|cs|fs|vb|java|kts?|groovy|scala|rb|php|"
           r"bats|sh|bash|swift|exs?|c|cc|cpp|cxx|hpp?|sql|ya?ml|json|toml|md)(?!\w)")
#: A GATE'S NAME AS A SENTENCE SAYS IT after `gate:`, on a card and in what a review cites. A COLON
#: INSIDE IT IS THE NAME'S, however many (`test:web:unit`); one before a path, a file or a number
#: is not (`gate:test:tests/test_x.py`, `gate:lint:app.py:12`), and the full stop of the sentence
#: is not either.
GATE_NAME = rf"{_WORD}(?::(?!{_A_FILE})(?=[\w.\-]*[A-Za-z]){_WORD}(?![\w/\-]|\.\w|::))*"
_SAID_GATE = re.compile(rf"^gate\s*:\s*`?(?P<what>{GATE_NAME})`?", re.IGNORECASE)
_TEST_PATH = (r"(?:[\w.\-]+/)*(?:tests?|specs?|__tests__|e2e)/[^\s;()`]+"
              r"|[^\s;()`/]*(?:/[^\s;()`/]+)*/?(?:test_[\w.\-]+|[\w.\-]+_test|[\w.\-]+\.(?:test|spec)"
              r"|[\w.\-]+Tests?)\.\w+")
#: A TEST BY THE NAME ITS WRITER GIVES THE KIND: "contract test", "new unit test: <path>", "teste de
#: integração". Each is a test a declared gate runs, so it is the proof `test` under another name.
#: "acceptance test" is not here: a person may be who accepts.
_TEST_OF_A_KIND = (r"unit|integration|contract|regression|component|functional|api|pipeline|smoke|"
                   r"snapshot|e2e|end[\s-]+to[\s-]+end")
_SAID_TEST = re.compile(
    rf"^`?(?P<path>{_TEST_PATH})`?"
    rf"|^(?:(?:a|an)\s+)?(?:(?:new|existing|extended|own|automated|{_TEST_OF_A_KIND})\s+)*tests?\b"
    r"(?:\s*:\s*`?(?P<what>[^\s`;()]+)`?)?"
    r"|^(?:(?:um|novo)\s+)*testes?\s+(?:unit[áa]rios?|automatizados?|funciona(?:l|is)|"
    r"de\s+(?:contrato|integra[çc][ãa]o|regress[ãa]o|unidade|api|ponta\s+a\s+ponta))\b"
    r"(?:\s*:\s*`?(?P<at>[^\s`;()]+)`?)?", re.IGNORECASE)
#: A READING BY ITS FORM: `reading`, `read: <the document>`, "read against …", "reviewed against …",
#: "document read against it" — or the review named alone ("review", "document review"), which is
#: who reads it; never a sentence that merely holds the word ("review the output").
_SAID_READING = re.compile(
    r"^(?:reading|leitura)\b|^read(?:\s*:|\s+against\b|$)|^(?:the\s+)?document\s+read\b"
    r"|^reviewed\s+against\b|^(?:lid[oa]|revisad[oa])\s+contra\b"
    r"|^(?:(?:the\s+)?(?:independent\s+|document\s+)?review|reviewed"
    r"|(?:a\s+)?revis[ãa]o(?:\s+(?:independente|do\s+documento))?)$", re.IGNORECASE)
_READ_AT = re.compile(r"^read\s*:\s*`?(?P<what>[^\s`;()]+)`?", re.IGNORECASE)
_SAID_AFTER = re.compile(
    r"^(?:after[\s\-]*(?:the\s+)?merge|(?:ap[óo]s|depois\s+d[oe])\s+(?:o\s+)?merge)\b"
    r"(?:\s*:\s*(?P<what>.+))?", re.IGNORECASE)
_SAID_MANUAL = re.compile(r"^(?:(?:verified\s+)?manual(?:ly|mente)?\b|(?:verified\s+)?by\s+hand\b|"
                          r"verifica\w*\s+(?:manual|[àa]\s+m[ãa]o)|"
                          r"(?:verificad[oa]\s+)?[àa]\s+m[ãa]o\b)", re.IGNORECASE)


def parse(said: str | None) -> Proof | None:
    """The proof `said` names, or None when it names none of the set (or nothing at all). Only
    the first clause is read — a declaration's other clauses, after `;`, are not a proof
    (`declared`)."""
    first = re.split(r";", str(said or ""), maxsplit=1)[0].strip()
    if not first:
        return None
    if (m := _SAID_GATE.match(first)) is not None:
        return Proof(GATE, m.group("what"))
    if (m := _SAID_AFTER.match(first)) is not None:
        return Proof(AFTER_MERGE, " ".join((m.group("what") or "").split())[:120])
    if _SAID_MANUAL.match(first):
        return Proof(MANUAL_VERIFY)
    if (m := _SAID_TEST.match(first)) is not None:
        return Proof(TEST, (m.group("what") or m.group("at") or m.group("path") or "").strip("`"))
    if _SAID_READING.match(first):
        at = _READ_AT.match(first)
        return Proof(READING, at.group("what") if at else "")
    return None


#: The spellings of a test and of a reading the card's contract is written in; any other name
#: `parse` reads is turned into one of them where a card is written (`as_a_card_says_it`).
_ITS_OWN_WORDS = re.compile(
    rf"^(?:`?(?:{_TEST_PATH})|(?:(?:a|an)\s+)?(?:(?:new|existing|extended|own|automated)\s+)*tests?\b"
    r"|reading\b|leitura\b|read\b|reviewed\s+against\b|(?:the\s+)?document\s+read\b"
    r"|(?:lid[oa]|revisad[oa])\s+contra\b)", re.IGNORECASE)
_ADDED = re.compile(r"^(?:(?:a|an|um)\s+)?(?:new|novo)\b", re.IGNORECASE)


def as_a_card_says_it(said: str | None) -> str:
    """`said`, a writer's name for a proof, as a card's `proves_with` carries it. A proof of the set
    named by its kind ("contract test", "new unit test: <path>", "review") is written as the set
    spells it; its own spellings stay as written, and so does what names no proof, which the write
    floor then refuses with the choices."""
    words = " ".join(str(said or "").split())
    first, sep, rest = words.partition(";")
    proof = parse(first)
    if proof is None or proof.kind not in (TEST, READING) or _ITS_OWN_WORDS.match(first):
        return words
    spelled = proof.spelled
    if proof.kind == TEST and proof.what and _ADDED.match(first):
        spelled = f"new {spelled}"
    return f"{spelled}{sep}{rest}"


def declared(said: str | None) -> Decided | None:
    """What a writer's `proves_with` entry declares: the proof it names (`DECLARED`), or —
    named but not a proof of the set — UNDECIDED with `UNRECOGNISED`, its words said and never
    guessed at; None when it names nothing (or only the platform's own legacy word, `check`,
    which is decided again)."""
    words = " ".join(str(said or "").split())
    if not words or words.lower() in _LEGACY:
        return None
    proof = parse(words)
    if proof is None:
        return Decided(None, UNRECOGNISED, said=words)
    first, _, rest = words.partition(";")
    return Decided(proof, DECLARED, said=words, ignored=rest.strip())


def fixed_at_the_start(card) -> list[Decided | None]:
    """EACH CRITERION'S PROOF AS IT WAS FIXED BEFORE THE CARD STARTED — what its `proves_with`
    says, read by its form (`declared`): a proof, an unrecognised one (undecided), or None where
    nothing is written. Never derived again from the criterion's words: what the end verifies is
    the plan the start wrote."""
    return [declared(getattr(c, "verified_by", None)) for c in card.acceptance_criteria]


# ── a criterion nobody named a proof for, decided ───────────────────────────────────────────────

#: ASKS FOR A PERSON'S JUDGEMENT: how something looks or reads, or a person's approval. Nothing
#: executes it and no reading of the change settles it, so the text allows no proof: UNDECIDED.
_ASKS_A_JUDGEMENT = {
    "en": (r"looks?\s+(?:good|right|nice|clean|professional|consistent|better)|"
           r"feels?\s+(?:fast|slow|right|natural|smooth|responsive|good|better|intuitive)|"
           r"is\s+(?:clear|intuitive|user[\s-]friendly|pleasant|elegant|nice|"
           r"easy\s+to\s+(?:read|use|understand|follow))|clearly\s+(?:written|presented)|"
           r"to\s+the\s+satisfaction\s+of|"
           r"(?:is|are|be|gets?)\s+(?:approved|signed\s+off)\s+by\s+(?:the\s+)?(?:business|"
           r"stakeholders?|product\s+owner|client|customer|requester|users?|team)|"
           r"agreed\s+(?:by|with)\s+(?:the\s+)?(?:business|stakeholders?|product\s+owner|client|"
           r"customer|users?)"),
    "pt-BR": (r"fica\s+(?:bonit|clar|agrad[áa]vel|melhor)\w*|"
              r"(?:é|está)\s+(?:clar[oa]|intuitiv[oa]|agrad[áa]vel|"
              r"f[áa]cil\s+de\s+(?:ler|usar|entender))|"
              r"(?:é|são|seja|for)\s+(?:aprovad|validad)[oa]s?\s+pel[oa]s?\s+(?:neg[óo]cio|"
              r"cliente|solicitante|usu[áa]rio|[áa]rea)"),
}
_JUDGEMENT = re.compile(r"\b(?:" + "|".join(_ASKS_A_JUDGEMENT.values()) + r")\b", re.IGNORECASE)

#: THE CRITERION ITSELF SAYS A TEST PROVES IT: "a test shows", "PipelineTests assert", "an executed
#: pipeline test may demonstrate". Whatever else it names, that test is its proof, before the merge.
_NAMES_A_TEST = {
    "en": (r"\w*tests?\s+(?:\w+\s+){0,3}?(?:assert|show|prove|demonstrat|cover|verif|exercis)\w*|"
           r"(?:assert|show|prove|demonstrat|cover|verif)\w*\s+(?:\w+\s+){0,2}?"
           r"(?:by|with|in|through)\s+(?:(?:a|an|the|its)\s+)?(?:\w+\s+)?tests?|"
           r"(?:unit|integration|pipeline|e2e|end-to-end|regression|automated|executed)\s+tests?"),
    "pt-BR": (r"testes?\s+(?:\w+\s+){0,3}?(?:mostr|prov|demonstr|cobr|verific|confirm)\w*|"
              r"testes?\s+(?:unit[áa]ri|de\s+integra[çc][ãa]|automatizad)\w*|"
              r"(?:provad|comprovad|verificad|cobert)[oa]s?\s+(?:por|com|pelos?)\s+(?:um\s+)?testes?"),
}
_A_TEST = re.compile(r"\b(?:" + "|".join(_NAMES_A_TEST.values()) + r")\b", re.IGNORECASE)

#: WHAT ONLY THE DEFAULT BRANCH'S PIPELINE SHOWS, AFTER THE MERGE: its run ("one trunk run", "a run
#: on main"), an artefact it publishes, a registry it publishes to, a deployed environment.
_SEEN_AFTER_THE_MERGE = {
    "en": (r"(?:after|once)\s+(?:the\s+|it\s+is\s+|this\s+is\s+)?merg(?:e|ed|ing)|post[\s-]merge|"
           r"(?:trunk|main|master|default[\s-]branch)(?:'s)?\s+(?:pipeline\s+|build\s+|CI\s+)?runs?|"
           r"runs?\s+of\s+(?:the\s+)?(?:\S+\s+){0,3}?(?:pipeline|workflow)\s+on\s+(?:the\s+)?"
           r"(?:main|master|trunk|default\s+branch)|"
           r"on\s+(?:the\s+)?(?:main|master|trunk|default)\s+branch|"
           r"(?:trunk|pipeline|build|release|CI)\s+(?:artefacts?|artifacts?)|"
           r"publish(?:es|ed|ing)?\s+(?:\S+\s+){0,6}?(?:to|in|into)\s+(?:the\s+|an?\s+)?(?:\S+\s+){0,2}?"
           r"(?:registry|registries|feed)|a\s+successful\s+publish|"
           r"(?:is|are|gets?|goes|go)\s+live|"
           r"(?:deploy\w*|releas\w*|promot\w*)\s+(?:\S+\s+){0,3}?(?:to|in|on|into)\s+(?:the\s+)?"
           r"(?:DEV|QA|UAT|staging|production|PROD|pre-?prod)\b"),
    "pt-BR": (r"(?:ap[óo]s|depois\s+d[oe])\s+(?:o\s+)?merge|"
              r"(?:execu[çc][ãa]o|pipeline)\s+(?:\S+\s+){0,2}?(?:na|da)\s+(?:branch\s+)?"
              r"(?:main|principal|trunk)|artefatos?\s+d[oa]\s+(?:pipeline|build|execu[çc][ãa]o)|"
              r"(?:implantad|liberad|promovid)[oa]s?\s+(?:em|no|na|para)\s+(?:o\s+|a\s+)?"
              r"(?:ambiente\s+de\s+)?(?:DEV|QA|UAT|homologa[çc][ãa]o|produ[çc][ãa]o)\b|"
              r"publicad[oa]s?\s+(?:em|no|na)\s+(?:o\s+|a\s+)?registr\w*"),
}
_AFTER = re.compile(r"\b(?:" + "|".join(_SEEN_AFTER_THE_MERGE.values()) + r")\b", re.IGNORECASE)
#: A NEGATION JUST BEFORE what is seen after the merge says it is NOT: "is not deployed to DEV".
_NEGATED = re.compile(r"\b(?:not|never|no|nothing|without|n[ãa]o|nunca|nada|sem)\b[^.;:]{0,30}$",
                      re.IGNORECASE)
#: "THAT RUN": a criterion speaking of the run an earlier criterion of the card is seen after the
#: merge in.
_THAT_RUN = re.compile(r"\b(?:that|the\s+same|this|essa|esta|mesma)\s+(?:\w+\s+)?"
                       r"(?:run|execu[çc][ãa]o)\b", re.IGNORECASE)
#: WHAT A RUN DOES OR LEAVES BEHIND — it builds, publishes, records, tags, skips, produces an
#: artefact or a digest, answers with something. The watch sees only that the watched run on a
#: commit containing the merge went green (and the deploy's own health, where declared): a run can
#: be green and have published nothing. So such a claim is proven by a check that FAILS without it
#: — a pipeline step or a test the change adds — and a green run then proves it: a `test`.
_WHAT_A_RUN_DOES = re.compile(
    r"\b(?:publish\w*|records?|recorded|digests?|artefacts?|artifacts?|images?|tag(?:s|ged)?|"
    r"push(?:es|ed)?|produc(?:es?|ed|ing)|builds?|built|skips?|upload\w*|generat\w*|creates?|"
    r"stores?|"
    r"writes?|emits?|sbom|packages?|answers?|respond\w*|returns?|shows?|displays?|consumes?|"
    r"publica\w*|regist\w*|artefatos?|imagens?|gera\w*|cria\w*|grava\w*|retorna\w*)\b"
    r"|\b[\w.\-]{1,200}\.(?:json|xml|zip|tgz|whl|jar|nupkg|sbom)\b", re.IGNORECASE)
#: What an after-merge proof names: the artefacts the criterion names by file. A name is BOUNDED:
#: unbounded, a card holding one long run of dots and letters was read in quadratic time.
_ARTEFACT = re.compile(r"\b[\w.\-]{1,200}\.(?:json|xml|zip|tgz|tar\.gz|whl|jar|nupkg|txt|csv|"
                       r"sbom)\b", re.IGNORECASE)

#: …AND THE ONES IT NAMES IN QUOTES beside the word: the artefact `image-records`, the `drop`
#: artifact.
_AN_ARTEFACT = r"(?:artefacts?|artifacts?|artefatos?)"
_QUOTED_ARTEFACT = re.compile(
    rf"\b{_AN_ARTEFACT}\s+[`\"“'](?P<after>[\w.\-]+)[`\"”']"
    rf"|[`\"“'](?P<before>[\w.\-]+)[`\"”']\s+(?:\w+\s+)?{_AN_ARTEFACT}\b", re.IGNORECASE)
#: A CLAIM THAT A RUN LEFT SOMETHING, though it names nothing: an artefact, a digest.
_LEFT_SOMETHING = re.compile(rf"\b(?:{_AN_ARTEFACT}|digests?)\b", re.IGNORECASE)
#: WHAT PUBLISHING A NAMED FILE SAYS AND NOTHING MORE: of all a run does (`_WHAT_A_RUN_DOES`), the
#: words a listing of the run settles. Any other ("builds", "skips", "records", "tags") is a claim
#: the presence of a file does not prove.
_ONLY_PUBLISHED = re.compile(rf"^(?:publish\w*|publica\w*|upload\w*|produc\w*|{_AN_ARTEFACT}|"
                             r".*\.\w+)$", re.IGNORECASE)


def artefacts_named(text: str) -> list[str]:
    """The artefacts `text` names — by file (`refunds.json`), or in quotes beside the word (the
    artefact `image-records`) — in order, at most four."""
    found = [(m.start(), m.group(0)) for m in _ARTEFACT.finditer(text or "")]
    found += [(m.start(), m.group("after") or m.group("before"))
              for m in _QUOTED_ARTEFACT.finditer(text or "")]
    return list(dict.fromkeys(name for _at, name in sorted(found)))[:4]


def expected_artefacts(card) -> list[tuple[int, list[str]]]:
    """WHAT THE WATCHED RUN MUST HAVE LEFT for each criterion seen after the merge, as its card
    fixed it: `(criterion, from 1, the artefacts it names)` — its proof's own words first
    (`after-merge: refunds.json`), else the criterion's. `[]` for the names is a claim that the run
    left SOMETHING (a digest, "the trunk artefact") and says not what: a run that published
    nothing does not meet it. A criterion about the run or the deploy alone expects none."""
    out: list[tuple[int, list[str]]] = []
    for n, (criterion, d) in enumerate(zip(card.acceptance_criteria, fixed_at_the_start(card),
                                           strict=True), 1):
        if d is None or d.proof is None or d.proof.kind != AFTER_MERGE:
            continue
        text = _text(criterion)
        names = artefacts_named(d.proof.what) or artefacts_named(text)
        if names or _LEFT_SOMETHING.search(f"{d.proof.what} {text}"):
            out.append((n, names))
    return out


def _only_publishes(text: str) -> bool:
    """Whether all `text` claims of a run is that it publishes the files it names: what they hold
    (`_SAYS_WHAT_IT_HOLDS`), or anything else the run does, is not settled by finding them."""
    return (bool(artefacts_named(text)) and not _SAYS_WHAT_IT_HOLDS.search(text)
            and all(_ONLY_PUBLISHED.match(m.group(0)) for m in _WHAT_A_RUN_DOES.finditer(text)))


#: A DOCUMENT AS THE SUBJECT OF THE CRITERION, saying what the document holds: "The ADR states",
#: "A written assessment … covers", "Each table states", "There is one decision table for each".
_DOCUMENT_NOUN = (r"(?:ADRs?(?:[\s\-]*\d+)?|architecture\s+decision\s+records?|documents?|"
                  r"assessments?|analys[ie]s|reports?|runbooks?|guides?|memos?|write-?ups?|"
                  r"tables?|packages?|mappings?|catalogues?|catalogs?|specifications?|sections?|"
                  r"READMEs?|CHANGELOGs?|documentos?|relat[óo]rios?|an[áa]lises?|tabelas?|guias?|"
                  r"se[çc](?:ão|ao|ões|oes)|pacotes?|mapeamentos?|cat[áa]logos?)")
_DOCUMENT_SUBJECT = re.compile(
    r"^(?:(?:the|a|an|one|each|every|this|that|new|o|a|os|as|um|uma|cada|todo|toda|novo|nova)\s+)?"
    rf"(?:[\w'’\-]+[\s,]+){{0,5}}?{_DOCUMENT_NOUN}\b"
    r"|^there\s+(?:is|are)\s+(?:\w+\s+){0,3}?" + _DOCUMENT_NOUN + r"\b"
    r"|^(?:docs?/\S+\.(?:md|rst|txt|adoc))", re.IGNORECASE)
_SAYS_WHAT_IT_HOLDS = re.compile(
    r"\b(?:states?|defines?|sets?|lists?|names?|records?|describes?|explains?|says?|proposes?|"
    r"identif(?:y|ies)|maps?|covers?|recommends?|accounts?\s+for|confirms?|cites?|shows?|contains?|"
    r"has|have|includes?|agrees?|exists?|analy[sz]es?|flags?|marks?|documents?|gives?|references?|"
    r"specif(?:y|ies)|summari[sz]es?|answers?|notes?|adds?|replaces?|reuses?|claims?|invents?|"
    r"(?:is|are)\s+(?:proposed|listed|written|filed|kept|analy[sz]ed|stated|named|marked)|"
    r"afirma|define|lista|nomeia|registra|descreve|explica|diz|prop[õo]e|identifica|mapeia|cobre|"
    r"recomenda|confirma|cita|mostra|cont[ée]m|tem|inclui|concorda|existe|documenta)\b",
    re.IGNORECASE)
#: WHAT THE CODE RUNS as the subject: on a document card, a criterion about a configuration, a
#: schema or a pipeline is still about behaviour (a test loads it).
_RUNS_SUBJECT = re.compile(
    r"^(?:(?:the|a|an|each|every|this|that|its|o|a|cada)\s+)?(?:[\w'’\-]+\s+){0,3}?"
    r"(?:configuration|config|schema|pipeline|endpoint|API|service|image|script|job|module|"
    r"function|command|migration|query|component|screen|page|form|button|application|server|CLI|"
    r"library|configura[çc][ãa]o|servi[çc]o|tela|fun[çc][ãa]o|comando)\b", re.IGNORECASE)
#: A CRITERION THAT SPEAKS OF THE ONE BEFORE IT: "It defines …", "They list …".
_PRONOUN = re.compile(r"^(?:it|they|its|their|ele|ela|eles|elas)\b", re.IGNORECASE)
#: WHAT A CRITERION SAYS IS NOT ASKED is not behaviour it asks for: "no test is required whose only
#: purpose is …". Read out before the behaviour words are looked for.
_NOT_ASKED = re.compile(
    r"\bno\s+(?:\w+\s+){0,3}?(?:tests?|checks?)\b[^.;]*?\b(?:is|are)\s+(?:required|needed|asked)"
    r"|\bnenhum\s+(?:\w+\s+){0,3}?testes?\b[^.;]*?\b(?:é|s[ãa]o)\s+(?:exigid|necess[áa]ri)\w*",
    re.IGNORECASE)
_CHECKBOX = re.compile(r"^\s*(?:[-*]\s*)?\[[ xX]\]\s*")

# ── a proof asked for in words ─────────────────────────────────────────────────────────────────
#
# A PERSON SAID "PROVEN BY READING" AND THE CARD FORGOT IT (2026-12-13): the conversation's card had
# no place for a proof, the start check decided `test` for a line of configuration, and the builder
# wrote a test of a comment's wording to satisfy it. What the card's own words ask for is the proof.

#: THE MARK A CARD CARRIES ITS PROOF BY, at the end of a criterion a person reads: `(proof:
#: reading)`, `(prova: leitura)` — what it names is read as any named proof is (`parse`).
_MARKED = re.compile(r"\(\s*(?:proof|prova)\s*:\s*(?P<said>[^()\s][^()]*)\)[\s.]*$", re.IGNORECASE)
#: A file, as each language names it: Portugal's word beside Brazil's.
_FILES = {"en": r"files?", "pt-BR": r"arquivos?", "pt-PT": r"ficheiros?"}
_FILES_PT = f"(?:{_FILES['pt-BR']}|{_FILES['pt-PT']})"
#: WHAT A READING READS, after the words: "by reading it", "pela leitura do arquivo".
_A_READ_THING = {
    "en": (r"(?:it|them|that|(?:the|this|that|both|each|every)\s+(?:\w+\s+){0,2}?"
           r"(?:documents?|files?|texts?|pages?|diff|change|manifest|comments?|lines?|sections?))"),
    "pt-BR": (r"d[oa]s?\s+(?:\w+\s+){0,1}?(?:documentos?|" + _FILES_PT + r"|textos?|p[áa]ginas?|"
              r"diff|mudan[çc]a|manifesto|coment[áa]rios?|linhas?)"),
}
#: The claim ends there: "verified by reading 100 rows from the file" is the importer at work.
_ENDS_THERE = r"(?=\s*(?:$|[.,;:!)\]]|(?:and|e)\b|(?:against|contra)\b))"
#: "PROVEN BY READING", in the words people use, per language: the proof itself first, which needs
#: nothing beside it, and the looser verbs, which on a whole card need the criteria named.
_PROVEN_BY_READING = {
    "en": rf"(?:proven|proved)\s+(?:only\s+|just\s+)?by\s+reading(?:\s+{_A_READ_THING['en']})?"
          + _ENDS_THERE,
    "pt-BR": rf"(?:(?:com)?provad[oa]s?|prova)\s+(?:s[óo]\s+|apenas\s+)?(?:por|pela)\s+leitura"
             rf"(?:\s+{_A_READ_THING['pt-BR']})?" + _ENDS_THERE,
}
_CHECKED_BY_READING = {
    "en": rf"(?:verified|checked|confirmed|validated)\s+(?:only\s+|just\s+)?by\s+reading"
          rf"(?:\s+{_A_READ_THING['en']})?" + _ENDS_THERE,
    "pt-BR": rf"(?:verificad|conferid|confirmad|validad)[oa]s?\s+(?:s[óo]\s+|apenas\s+)?"
             rf"(?:por|pela)\s+leitura(?:\s+{_A_READ_THING['pt-BR']})?" + _ENDS_THERE,
}
#: …AND AS AN ORDER, "read it and check", which is one only where a clause begins and ends with it:
#: "the operator can read it and check the total" is what the screen is for.
_READ_AND_CHECK = {
    "en": rf"read\s+{_A_READ_THING['en']}\s+(?:and|to)\s+(?:check|confirm|verify)"
          r"(?:\s+(?:it|them))?",
    "pt-BR": r"(?:leia|ler)(?:\s+[oa]s?\s+\w+)?\s+e\s+(?:conf(?:ira|erir)|verifi(?:que|car)|"
             r"confirm(?:e|ar))",
}
_AN_ORDER = re.compile(r"(?:^|[.;:,(—–-])\s*(?:" + "|".join(_READ_AND_CHECK.values())
                       + r")(?=\s*(?:$|[.,;:!)]))", re.IGNORECASE)
_STRONGLY = re.compile(r"\b(?:" + "|".join(_PROVEN_BY_READING.values()) + ")", re.IGNORECASE)
_BY_READING = re.compile(r"\b(?:" + "|".join([*_PROVEN_BY_READING.values(),
                                              *_CHECKED_BY_READING.values()]) + ")", re.IGNORECASE)
_THE_CRITERIA = re.compile(r"\b(?:criteri(?:a|on)|crit[ée]rios?)\b", re.IGNORECASE)
#: "It is NOT proven by reading": the words said of what it is not.
_NOT_BY = re.compile(r"\b(?:not|never|n[ãa]o|nunca)\b[^.;:,]{0,20}$", re.IGNORECASE)


def _read_as_asked(pattern: re.Pattern[str], text: str) -> bool:
    return any(not _NOT_BY.search(text[max(0, m.start() - 30):m.start()])
               for m in pattern.finditer(text))


def proof_in_words(text: str) -> Proof | None:
    """The proof `text` — one criterion — ASKS FOR in its own words: the mark a card carries it by
    (`(proof: …)`, `(prova: …)`), or "proven by reading" as people say it. None when it asks for
    none; a test a criterion names ("a test shows …") is `decide`'s to read."""
    marked = _MARKED.search(text or "")
    if marked:
        return parse(marked.group("said"))
    return (Proof(READING) if _AN_ORDER.search(text or "")
            or _read_as_asked(_BY_READING, text or "") else None)


def proof_for_the_card(texts) -> Proof | None:
    """The proof the card's own prose (`texts`: its sections but for the criteria) asks for EVERY
    criterion: "the criteria are proven by reading", a line `Proof: reading`, or the person's
    quoted "…, proven by reading". The looser verbs ("the bug was verified by reading the log")
    count only in a sentence about the criteria."""
    for text in texts or ():
        for line in str(text or "").splitlines():
            named = re.match(r"^[\s>*\-]*(?:proof|prova)\**\s*:\s*(.+)$", line, re.IGNORECASE)
            if named and (proof := parse(named.group(1).strip(" .*"))) is not None:
                return proof
        for sentence in re.split(r"(?<=[.;!?])\s|\n", str(text or "")):
            about_them = _THE_CRITERIA.search(sentence)
            if _read_as_asked(_BY_READING if about_them else _STRONGLY, sentence):
                return Proof(READING)
    return None


# ── a limit on the files, and a criterion about a file ─────────────────────────────────────────

#: A path is ONE token, never given back once read, and the words between two need their spaces: a
#: card's text is somebody else's, and each of these reads it in time linear in its size.
_A_PATH = r"[`'\"]?(?=[\w./\-]*\w\.\w)[\w./\-]++[`'\"]?"
_PATHS = rf"{_A_PATH}(?:(?:\s*,\s*(?:(?:and|e)\s+)?|\s+(?:and|e)\s+){_A_PATH})*+"
_CLAUSE_ENDS = (r"(?=\s*(?:$|[.,;:)]|(?:by|in|por|n)\s*(?:this|the|est[ea]|ess[ea])\s+"
                r"(?:card|change|cart[ãa]o)))")
_CHANGES = {
    "en": (r"(?:(?:is|are|was|were|gets?)\s+)?"
           r"(?:changed?|changes|altered|touched|edited|modified)"),
    "pt-BR": r"(?:mudam?|(?:é|s[ãa]o|foi|foram)\s+(?:alterad|modificad|mudad|tocad|editad)[oa]s?)",
}
#: THE FILES A LIMIT NAMES, per language: "these three files (a.yaml, b.md)", "the files listed".
_THESE_FILES = {
    "en": (r"(?:(?:the|these|those|this|that)\s+)?(?:\w+\s+){0,2}?files?"
           r"(?:\s*\([^()]{0,300}\))?(?:\s+(?:listed|named|above|below))?"),
    "pt-BR": (r"(?:(?:[oa]s|est[ea]s|ess[ea]s|aquel[ea]s)\s+)?(?:\w+\s+){0,2}?" + _FILES_PT
              + r"(?:\s*\([^()]{0,300}\))?(?:\s+(?:listados|citados|acima|abaixo))?"),
}
_ONLY = {"en": r"only", "pt-BR": r"(?:s[óo]|somente|apenas)"}
#: "ONLY THESE THREE FILES CHANGE", per language: a claim about the change itself, which only the
#: change answers — and one a test file added to prove something else would break.
_LIMITS_THE_FILES = {
    "en": rf"{_ONLY['en']}\s+(?:{_THESE_FILES['en']}|{_PATHS})\s+{_CHANGES['en']}" + _CLAUSE_ENDS
          + rf"|no\s+other\s+files?\s+{_CHANGES['en']}"
          + rf"|nothing\s+else\s+{_CHANGES['en']}" + _CLAUSE_ENDS
          + r"|no\s+files?\s+(?:other\s+than|besides|except)\s+(?:the|these|those)\b"
          + r"|(?:the|this)\s+(?:change|card|pull\s+request|diff)\s+"
            r"(?:(?:changes|touches|alters|edits|modifies)\s+only\b|"
            rf"is\s+limited\s+to\s+{_THESE_FILES['en']}{_CLAUSE_ENDS})",
    "pt-BR": rf"{_ONLY['pt-BR']}\s+(?:{_THESE_FILES['pt-BR']}|{_PATHS})\s+{_CHANGES['pt-BR']}"
             + _CLAUSE_ENDS
             + rf"|{_ONLY['pt-BR']}\s+mudam?\s+(?:{_THESE_FILES['pt-BR']}|{_PATHS})" + _CLAUSE_ENDS
             + rf"|(?:altera|muda|toca)m?\s+{_ONLY['pt-BR']}\s+"
               rf"(?:{_THESE_FILES['pt-BR']}|{_PATHS})" + _CLAUSE_ENDS
             + rf"|nenhum\s+outro\s+{_FILES_PT}\s+{_CHANGES['pt-BR']}"
             + rf"|nenhum\s+{_FILES_PT}\s+al[ée]m\s+d(?:[oa]s|est[ea]s|ess[ea]s)\b"
             + rf"|nada\s+mais\s+{_CHANGES['pt-BR']}" + _CLAUSE_ENDS,
}
_A_LIMIT = re.compile(r"(?:^|(?<=\W))(?:" + "|".join(_LIMITS_THE_FILES.values()) + ")",
                      re.IGNORECASE)


def limits_the_files(text: str) -> bool:
    """Whether a criterion limits WHICH FILES the change touches ("only these three files
    change", "nenhum outro arquivo é alterado")."""
    return bool(_A_LIMIT.search(text or ""))


#: A limit that speaks of tests ("…, except its tests") leaves room for one.
_SAYS_TESTS = re.compile(r"\b(?:tests?|testes?)\b", re.IGNORECASE)


def leaves_no_room_for_a_test(card) -> bool:
    """Whether `card` limits the files its change touches and lists no test among them: no check of
    the platform's may then ask for a test file, which the card itself does not allow."""
    texts = [str(c.text) for c in card.acceptance_criteria]
    limits = [t for t in texts if limits_the_files(t)]
    if not limits or any(_SAYS_TESTS.search(t) for t in limits):
        return False
    named = re.findall(r"[\w./\-]+", " ".join([*texts, *(getattr(card, "in_scope", None) or [])]))
    return not any(is_a_test_path(p) for p in named if "." in p)


#: A FILE, OR WHAT ONE HOLDS, as the subject of a criterion — read only on a card that changes
#: nothing but configuration and documents (`readiness.changes_only_text`): the manifest, its
#: comment, a line of a page, a key and its value.
_FILE_NOUN = {
    "en": (r"manifest|config(?:uration)?|settings?|comment|file|line|key|value|policy|entry|option|"
           r"paragraph|sentence|heading|title|section|document|README|CHANGELOG|table|field"),
    "pt-BR": (r"manifesto|configura[çc][ãa]o|coment[áa]rio|arquivo|linha|chave|valor|"
              r"pol[íi]tica|par[áa]grafo|frase|t[íi]tulo|se[çc][ãa]o|documento|tabela|campo"),
    "pt-PT": r"ficheiro",
}
TEXT_FILE = re.compile(r"(?<![\w./\-])[\w./\-]*\w\.(?:md|markdown|rst|txt|adoc|ya?ml|toml|ini|cfg|"
                       r"conf|json|env|properties)\b", re.IGNORECASE)
_A_FILE_SUBJECT = re.compile(
    r"^(?:(?:in|on|at|em|n[oa]s?)\s+)?(?:"
    r"[`'\"]?" + TEXT_FILE.pattern
    + r"|(?:(?:the|a|an|each|every|this|that|its|o|a|os|as|cada|ess[ea]|est[ea])\s+)?"
      r"(?:[\w'’\-]+\s+){0,3}?(?:" + "|".join(_FILE_NOUN.values()) + r")s?\b)", re.IGNORECASE)
#: WHAT A FILE SAYS is what it holds, whatever it says: "the comment says the checks pass".
_REPORTS = re.compile(r"\b(?:says?|states?|explains?|describes?|reads|tells|diz(?:em)?|afirma|"
                      r"explica|descreve|informa)\b", re.IGNORECASE)
#: BEHAVIOUR, on such a card: without the words a file's own name and format would trip
#: (`_ABOUT_BEHAVIOUR` counts `yaml`, `config` and `schema`).
_WORKS = {
    "en": (r"tests?|tested|runs?|running|execut\w*|returns?|respond\w*|pass(?:es|ed)?|fails?|"
           r"build\w*|compil\w*|endpoints?|api|requests?|responses?|commands?|exits?|pipelines?|"
           r"valid\w*|loads?|loaded|pars\w*|starts?|deploys?|deployed"),
    "pt-BR": (r"testes?|testad\w*|execut\w*|roda\w*|retorn\w*|respond\w*|"
              r"passa\w*(?!\s+(?:a\s+ser|de|para)\b)|falha\w*|compil\w*|v[áa]lid\w*|carrega\w*|"
              r"inicia\w*"),
}
_BEHAVES = re.compile(r"\b(?:" + "|".join(_WORKS.values()) + r")\b", re.IGNORECASE)
_A_CODE_SPAN = re.compile(r"`[^`]*`")


def about_a_file(text: str, before: bool = False) -> bool:
    """Whether a criterion's subject is a file or something one holds — `before` when it starts
    with a pronoun for the criterion before it — or the files the change touches."""
    said = _text(text)
    return before if _PRONOUN.match(said) else bool(
        _A_FILE_SUBJECT.match(said) or limits_the_files(said))


def _says_what_a_file_holds(text: str) -> bool:
    """Whether a criterion about a file is settled by reading it: what the file SAYS is, and so is
    anything else of it that names no behaviour once its path and its quoted values are out."""
    bare = TEXT_FILE.sub(" ", _A_CODE_SPAN.sub(" ", text))
    return bool(_REPORTS.search(bare)) or not _BEHAVES.search(bare)


def _text(criterion) -> str:
    return _CHECKBOX.sub("", " ".join(str(getattr(criterion, "text", criterion) or "").split()))


def _after_the_merge(text: str) -> str | None:
    """What of `text` is seen after the merge — its artefacts by name, else "run" — or None when
    nothing is, or only what is negated ("is not deployed to DEV")."""
    for found in _AFTER.finditer(text):
        if _NEGATED.search(text[:found.start()][-40:]):
            continue
        return _what_is_seen(text)
    return None


def _what_is_seen(text: str) -> str:
    """The artefacts `text` names by file, or "run" when it names none."""
    named = list(dict.fromkeys(_ARTEFACT.findall(text)))
    return ", ".join(named[:4]) if named else "run"


#: What a criterion's subject is, for the one after it to inherit when it starts with a pronoun.
_DOCUMENT_SUBJECTED, _RUNS_SUBJECTED = "document", "runs"


def _subject(text: str, before: str) -> str:
    if _PRONOUN.match(text):
        return before
    if _RUNS_SUBJECT.match(text):
        return _RUNS_SUBJECTED
    if _DOCUMENT_SUBJECT.match(text):
        return _DOCUMENT_SUBJECTED
    return ""


def decide(criteria, *, document: bool, documents_only: bool = False,
           artefacts: bool = False, only_text: bool = False,
           for_all: Proof | None = None) -> list[Decided]:
    """EACH CRITERION'S PROOF, in order: as its writer named it (`declared`), else AS ITS OWN WORDS
    ASK (`proof_in_words`: "proven by reading", `(proof: …)`) — neither is ever replaced — else
    decided from its text, DETERMINISTICALLY and conservatively. A criterion that limits which
    files change is read off the change (`limits_the_files`), and where the card's prose asks one
    proof for all of them (`for_all`, `proof_for_the_card`) that is each one's, but for a criterion
    that names its test. Then, in this order:

      1. a card that delivers ONLY documents into the product's context repository: a reading
         (a check would make it a card that also changes code);
      2. a person's judgement (how it looks, who approves it): UNDECIDED — nothing can prove it;
      3. the criterion names the test that proves it: `test`;
      4. what only the default branch's pipeline shows — its run, its artefacts, a registry it
         publishes to, a deployed environment — or "that run" after such a criterion: `after-merge`
         when all it claims is what the watch observes (the watched run goes green, the change is
         deployed) — or, where the project's forge can list what a run published (`artefacts`),
         that the run publishes the files it names (`THE_ARTEFACT`), which the watch looks for;
         a `test` when it claims what the run DOES or leaves (`WHAT_THE_RUN_DOES`: an
         artefact, a digest, a step) — a green run alone does not prove that, a check the change
         adds that fails without it does;
      5. on a card that changes only configuration or documents (`only_text`,
         `readiness.changes_only_text`): a `reading` for a criterion about what a file holds
         (`about_a_file`) — its being YAML, or outside `docs/`, is no behaviour; any other
         criterion of it goes on below;
      6. on a card that delivers a document: about what the document holds (the document, or a
         pronoun for it, is the subject; or nothing in it is about behaviour) a `reading`; about
         what runs (a configuration, a schema, a pipeline; behaviour words) a `test`;
      7. on a card that delivers code: `test` — about what the code it changes does, whether or
         not a word of it says so (`CODE_CARD` when none does: the weakest decision, and said).

    `criteria` are `AcceptanceCriterion`s (their `verified_by` is the writer's) or texts."""
    out: list[Decided] = []
    subject, of_a_file = "", False
    for criterion in criteria or ():
        text = _text(criterion)
        named = declared(getattr(criterion, "verified_by", None))
        subject = _subject(text, subject)
        of_a_file = about_a_file(text, of_a_file)
        if named is not None:
            out.append(named)
            continue
        asked = proof_in_words(text)
        if asked is not None:
            out.append(Decided(asked, SAID_IN_WORDS))
            continue
        if limits_the_files(text):
            out.append(Decided(Proof(READING), THE_FILES_IT_CHANGES))
            continue
        if for_all is not None and not _A_TEST.search(_NOT_ASKED.sub(" ", text)):
            out.append(Decided(for_all, SAID_IN_WORDS))
            continue
        out.append(_decided(text, subject, document=document, documents_only=documents_only,
                            artefacts=artefacts, of_a_file=only_text and of_a_file,
                            ran_after=any(d.because in (THE_RUN_AFTER, WHAT_THE_RUN_DOES,
                                                        THE_ARTEFACT) for d in out)))
    return out


def _decided(text: str, subject: str, *, document: bool, documents_only: bool,
             ran_after: bool, artefacts: bool = False, of_a_file: bool = False) -> Decided:
    if documents_only:
        return Decided(Proof(READING), DOCUMENTS_ONLY)
    if _JUDGEMENT.search(text):
        return Decided(None, JUDGEMENT)
    if _A_TEST.search(_NOT_ASKED.sub(" ", text)):
        return Decided(Proof(TEST), A_TEST_IS_NAMED)
    seen = _after_the_merge(text)
    if seen is None and ran_after and _THAT_RUN.search(text):
        seen = _what_is_seen(text)
    if seen is not None:
        if artefacts and _only_publishes(text):
            named = ", ".join(artefacts_named(text))
            return Decided(Proof(AFTER_MERGE, named), THE_ARTEFACT, about=named)
        if _WHAT_A_RUN_DOES.search(text):
            return Decided(Proof(TEST), WHAT_THE_RUN_DOES, about=seen)
        return Decided(Proof(AFTER_MERGE, seen), THE_RUN_AFTER)
    if of_a_file:
        return (Decided(Proof(READING), ABOUT_A_FILE) if _says_what_a_file_holds(text)
                else Decided(Proof(TEST), BEHAVIOUR))
    if document:
        if subject == _DOCUMENT_SUBJECTED and (_PRONOUN.match(text)
                                               or _SAYS_WHAT_IT_HOLDS.search(text)):
            return Decided(Proof(READING), THE_DOCUMENT)
        if subject == _RUNS_SUBJECTED or _BEHAVIOUR.search(_NOT_ASKED.sub(" ", text)):
            return Decided(Proof(TEST), BEHAVIOUR)
        return Decided(Proof(READING), DOCUMENT_CARD)
    if subject == _RUNS_SUBJECTED or _BEHAVIOUR.search(text):
        return Decided(Proof(TEST), BEHAVIOUR)
    return Decided(Proof(TEST), CODE_CARD)


# ── what a project can run ──────────────────────────────────────────────────────────────────────

#: A COMMAND THAT RUNS TESTS, by its runner: what a `test` proof needs a gate of the project to be.
_TEST_RUNNER = re.compile(
    r"\b(?:pytest|py\.test|unittest|nose2?|tox|nox|jest|vitest|mocha|jasmine|karma|"
    r"playwright\s+test|cypress\s+run|go\s+test|cargo\s+(?:test|nextest)|dotnet\s+test|"
    r"mvn\s+(?:\S+\s+)*?(?:test|verify)|gradlew?\s+(?:\S+\s+)*?(?:test|check)|"
    r"(?:npm|yarn|pnpm|bun)\s+(?:\S+\s+)*?(?:run\s+)?(?:test|tests|spec)(?::\S+)?|rspec|"
    r"minitest|phpunit|pest|ctest|bats|swift\s+test|mix\s+test|sbt\s+test|deno\s+test|"
    r"make\s+(?:test|check)|e2e\.sh|run[-_]tests?)\b", re.IGNORECASE)
#: …or by its name: a gate the project calls `test`, `unit`, `integration`, `e2e`.
_TEST_GATE = re.compile(r"^(?:tests?|unit|integration|spec|e2e|end-to-end)$", re.IGNORECASE)


def runs_tests(gates) -> bool:
    """Whether a gate of `gates` runs tests — what a `test` proof needs to be executed before the
    merge. A gate is `name: command` (`readiness.gates_of`) or a bare name."""
    return bool(test_gates(gates))


def name_and_command(gate) -> tuple[str, str]:
    """A gate written `name: command`, or by its bare name. `: ` ends the name and a colon alone
    does not: a project may call a gate `test:web`."""
    name, _, command = str(gate).partition(": ")
    return name.strip(), command


def test_gates(gates) -> list[str]:
    """The names of the gates of `gates` that run tests, by their name or their runner."""
    out: list[str] = []
    for gate in gates or ():
        name, command = name_and_command(gate)
        if _TEST_GATE.match(name) or _TEST_RUNNER.search(command):
            out.append(name)
    return out


def is_a_gate(name: str, gates) -> bool:
    """Whether `name` is what the project calls one of its `gates` (each `name: command`, or a bare
    name) — what the proof `gate:<name>` names. ONE RULE, where a card is written and where it
    starts, and the one its end looks for the result by: a word of a gate's command (`check` of
    `ruff check`) is no name, nor is what a gate does (`e2e`, for one that runs a browser), and a
    card that started on one waited for a person with every gate green."""
    said = " ".join(str(name or "").split()).lower()
    return bool(said) and any(said == name_and_command(g)[0].lower() for g in gates or ())


#: THE KINDS OF FILE EACH RUNNER RUNS, by the runner's word in a gate's command — what tells, with
#: nothing executed again, that a green `dotnet test` says nothing about a Python test.
_JS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte")
_RUNS_FILES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"pytest|py\.test|unittest|nose2?|tox|nox", (".py",)),
    (r"jest|vitest|mocha|jasmine|karma|playwright|cypress|deno\s+test", _JS),
    (r"go\s+test", (".go",)),
    (r"cargo\s+(?:test|nextest)", (".rs",)),
    (r"dotnet\s+test", (".cs", ".fs", ".vb")),
    (r"mvn|gradlew?|sbt\s+test", (".java", ".kt", ".kts", ".groovy", ".scala")),
    (r"rspec|minitest", (".rb",)), (r"phpunit|pest", (".php",)),
    (r"bats", (".bats", ".sh", ".bash")), (r"swift\s+test", (".swift",)),
    (r"mix\s+test", (".ex", ".exs")),
    (r"ctest", (".c", ".cc", ".cpp", ".cxx", ".h", ".hpp")),
)
#: A PACKAGE SCRIPT, whose name says what it runs or does not: one called for anything but linting,
#: building, formatting or typing may run the tests (`npm run verify`).
_A_SCRIPT = re.compile(r"\b(?:npm|yarn|pnpm|bun)\b(?:\s+\S+)*?\s+(?P<run>run\s+)?"
                       r"(?P<script>\w[\w:.\-]*)(?=\s*(?:$|&&|\|\||;|\|)|\s+--(?:\s|$))",
                       re.IGNORECASE)
_NOT_TESTS = re.compile(r"^(?:lint|build|format|fmt|type|types|typecheck|tsc|prettier|eslint|"
                        r"install|start|dev)(?:$|[:.\-])", re.IGNORECASE)


def gates_that_run(path: str, gates) -> list[str]:
    """The names of the gates of `gates` (each `name: command`) that run a test kept in `path`, by
    the runner their command names and the kind of file it runs. A TEST GATE WHOSE COMMAND HIDES
    ITS RUNNER (`make test`, a script of the project's own) may run any: what cannot be told is
    never said to be "not run", because a hold on a guess asks for a test that is already there."""
    kind = "." + str(path or "").rpartition(".")[2].lower()
    tests = set(test_gates(gates))
    out: list[str] = []
    for gate in gates or ():
        name, command = name_and_command(gate)
        runs = {ext for word, files in _RUNS_FILES
                if re.search(rf"\b(?:{word})\b", command, re.IGNORECASE) for ext in files}
        if any(not _NOT_TESTS.match(m["script"]) and (m["run"] or m["script"].lower() != "ci")
               for m in _A_SCRIPT.finditer(command)):       # `npm ci` installs; `npm run ci` runs
            runs |= set(_JS)
        if kind in runs or (name in tests and not runs):
            out.append(name)
    return out


def gates_that_prove(path: str, listed: bool | None, gates) -> list[str]:
    """The gates of `gates` that show a test kept in `path` was run: ONE RULE, asked where the end
    checks a named test and where the start asks whether the end could ever see it. `listed` is
    what the project's own list of its tests says of the file (None: it says nothing of it): a
    list that names other files of its kind and not this one says no gate runs it."""
    return [] if listed is False else gates_that_run(path, gates)


#: A PATH THAT IS A TEST: under a tests folder, or named as one in the common conventions.
_A_TEST_PATH = re.compile(
    r"(?:^|/)(?:tests?|specs?|__tests__|e2e|testing)/|(?:^|/)test_[^/]+$|_test\.[^/]+$|"
    r"\.(?:test|spec)\.[^/]+$|Tests?\.[^/.]+$|(?:^|/)[^/]+\.Tests?/", re.IGNORECASE)


def is_a_test_path(path: str) -> bool:
    """Whether `path` is a test file — what a change must add or change for a `test` proof to have
    happened."""
    return bool(_A_TEST_PATH.search(str(path or "").strip().lstrip("./")))


# ── a build step is no criterion ─────────────────────────────────────────────────────

#: HOW THE CHANGE IS BUILT, written where a criterion goes: the order tests and code are written in,
#: how commits are laid out, what the pull request describes. No gate, new test, reading or
#: person's verification shows one, so it is not a criterion: it is read as an instruction for the
#: builder (`Ticket.how_to_build`) and no check grades it.
#:
#: A LINE IS ONE ONLY WHEN EVERY PART OF IT IS. A criterion taken for a build step is graded by
#: nobody, and nobody is told; a build step taken for a criterion is at worst asked about. So a line
#: that says a build step AND what must be true ("tests first; an unknown order answers 404"), or
#: that says what the product does with commits and tests ("the release is written in a single
#: commit", "the brief asks for the failing tests first"), stays a criterion.
_TESTS = r"(?:(?:the|new|its|their)\s+)*(?:(?:failing|red|unit)\s+)*tests?"
_WORK = (r"(?:(?:the|a|its|their|and)\s+)*"
         r"(?:fix|code|change|changes|implementation|refactor(?:ing)?|work|build)")
_COMMIT = (r"(?:in|as)\s+(?:(?:its|their|a|an|one|the|same|separate|single|first|own)\s+)+"
           r"commits?")
_BUILD_PART = re.compile(
    r"(?:(?:then|and|with|write|commit)\s+)*(?:"
    rf"{_TESTS}[\s-]+first|tdd|red[\s/-]+green(?:[\s/-]+refactor)?"
    rf"|{_TESTS}\s+(?:(?:are|is)\s+)?(?:written\s+)?before\s+{_WORK}"
    rf"|(?:(?:{_TESTS}|{_WORK})\s+(?:(?:are|is|go|goes)\s+)?)?{_COMMIT}"
    rf"|(?:one|a\s+single)\s+commit\s+per\s+\w+|own\s+commits?|{_WORK}"
    r")(?:\s+(?:first|after|afterwards|last))?", re.IGNORECASE)
#: The same steps as a Portuguese card writes them: the parser reads its headings too.
_TESTS_PT = r"(?:(?:os|seus)\s+)?testes(?:\s+(?:que\s+falham|falhando|novos|unit[aá]rios))*"
_WORK_PT = (r"(?:(?:a|o|as|sua|seu)\s+)?"
            r"(?:corre[cç][aã]o|c[oó]digo|mudan[cç]as?|altera[cç][aã]o|implementa[cç][aã]o)")
_COMMIT_PT = r"(?:em|no|num)\s+(?:(?:um|o|seu|mesmo|pr[oó]prio|[uú]nico)\s+)*commits?"
_BUILD_PART_PT = re.compile(
    r"(?:(?:e|com|escrev(?:a|er)|depois|ent[aã]o)\s+)*(?:"
    rf"{_TESTS_PT}\s+(?:v[eê]m\s+)?(?:primeiro|antes)|primeiro\s+{_TESTS_PT}"
    rf"|{_TESTS_PT}\s+(?:(?:s[aã]o\s+)?escritos\s+)?antes\s+d(?:a|o|e|as)\s+{_WORK_PT}"
    rf"|(?:(?:{_TESTS_PT}|{_WORK_PT})\s+(?:(?:vai|v[aã]o|fica|ficam)\s+)?)?"
    rf"{_COMMIT_PT}(?:\s+(?:pr[oó]prio|separado|[uú]nico)s?)?"
    rf"|um\s+commit\s+por\s+\w+|{_WORK_PT}"
    r")(?:\s+(?:primeiro|depois))?", re.IGNORECASE)
_BUILD_PARTS = re.compile(r"[,;:.()]+|\s+[\u2013\u2014-]\s+|\s+then\s+", re.IGNORECASE)


def _nouns(noun: str, also: str) -> str:
    """One `noun`, or several in a list: "the actions or reads", "actions, reads and failures"."""
    return rf"{noun}(?:(?:\s*,\s*|\s+)(?:{also}\s+)?{noun})*"


#: What the pull request of this change says, the one line read whole: "the PR lists the actions it
#: relies on", and the project's own rule, "… the platform actions or reads the change relies on and
#: how each failure is handled". THE LINE ITSELF SAYS THE PULL REQUEST IS THIS CHANGE'S OWN, by what
#: the change relies on or how each failure is handled: "the pull request lists the failures" is
#: what a product that writes pull requests must do, and stays a criterion. What the platform does
#: with one ("the pull request opened for a held card carries the reason") is behaviour too.
_HANDLED = (r"(?:\s*,?\s+and\s+how\s+(?:(?:each|every|the|their|its)\s+)?(?:one|failures?)"
            r"(?:\s+of\s+(?:them|each))?\s+(?:is|are)\s+handled)")
_THE_PR_SAYS = re.compile(
    r"(?:the\s+|this\s+)?(?:pr|pull\s+request)(?:'s)?\s+(?:body\s+|description\s+)?"
    r"(?:lists|describes|names|states|explains|mentions|says)\s+(?:(?:the|its|each|every|all)\s+)+"
    + _nouns(r"(?:(?:the|its)\s+)?(?:(?:platform|core)\s+)?"
             r"(?:actions?|reads?|changes?|failures?|tests?)", "(?:and|or)")
    + r"(?:\s+(?:that\s+)?(?:it|they|the\s+change)\s+(?:relies|rely|depends?|makes?|adds?)"
      rf"(?:\s+on)?{_HANDLED}?|{_HANDLED})",
    re.IGNORECASE)
_HANDLED_PT = r"(?:\s*,?\s+e\s+como\s+(?:cada\s+)?(?:uma|falha)\s+[eé]\s+tratada)"
_THE_PR_SAYS_PT = re.compile(
    r"(?:o\s+|este\s+)?(?:pr|pull\s+request)\s+"
    r"(?:lista|descreve|nomeia|diz|explica|menciona)\s+(?:(?:as?|os?|suas?|seus?|cada|tod[ao]s)\s+)+"
    + _nouns(r"(?:(?:as|os|suas|seus)\s+)?(?:a[cç](?:[aã]o|[oõ]es)|leituras?|mudan[cç]as?|falhas?|"
             r"testes?)(?:\s+da\s+plataforma)?", "(?:e|ou)")
    + r"(?:\s+(?:de|em)\s+que\s+(?:(?:ele|ela|a\s+mudan[cç]a)\s+)?depende"
      rf"{_HANDLED_PT}?|{_HANDLED_PT})",
    re.IGNORECASE)


def is_a_build_step(text: str | None) -> bool:
    """Whether `text`, written as an acceptance criterion, says HOW the change is built and nothing
    of what must be true of it: every part of the line is a build step (`_BUILD_PART`), or it is
    what the change's own pull request says (`_THE_PR_SAYS`)."""
    line = " ".join(str(text or "").split()).strip(" .*_`")
    if _THE_PR_SAYS.fullmatch(line) or _THE_PR_SAYS_PT.fullmatch(line):
        return True
    parts = [part.strip(" *_`") for part in _BUILD_PARTS.split(line)]
    parts = [part for part in parts if part]
    # "the fix" alone is no step: one part at least says an order or a commit
    return bool(parts) and (
        (all(_BUILD_PART.fullmatch(part) for part in parts)
         and bool(re.search(r"\b(?:first|before|commits?|tdd|red)\b", line, re.IGNORECASE)))
        or (all(_BUILD_PART_PT.fullmatch(part) for part in parts)
            and bool(re.search(r"\b(?:primeiro|antes|commits?)\b", line, re.IGNORECASE))))


#: A changes/ file, as a release note names it: `changes/42.fix.md`, `changes/ABC-12.fix.md`.
_A_CHANGES_FILE = re.compile(r"changes/[\w.\-]+\.md\b")


def release_note_mark(text: str | None) -> str:
    """The mark a split child's release-note criterion carries its proof by: always a reading, of
    the `changes/` file the criterion names, or of the change when it names none (`n/a because …`).
    Appended to the criterion's text, where `proof_in_words` reads it."""
    file = _A_CHANGES_FILE.search(str(text or ""))
    return f"(proof: read: {file.group(0)})" if file else "(proof: reading)"
