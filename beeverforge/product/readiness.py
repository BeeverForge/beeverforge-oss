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

THE FOUR PROBLEMS, plus the one a person clears:

  UNDECLARED_REFERENCE  a criterion names another card (`#29`, `card 31`, a Jira key of the
                        project's own; a `REQ-12` is a requirement, not a card) that the card
                        does not declare in `depends_on`. The queue honours `depends_on` and
                        nothing a sentence says.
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

WHERE EACH BITES. `WRITE_REFUSES` is what the floor of a written card refuses (the writer can fix
each by redrafting); `START_BLOCKS` is what stops a card from starting. A judge-only finding is
neither: it warns, and a warning never holds a queue.

WHAT IS NOT KNOWN IS NOT JUDGED. `gates=None` (the manifest was not read), `board=None` (the board
was not asked) and `builder_reach=None` each mean "no data": the check that needs it says nothing,
because a false positive here would starve the queue, which is the one thing this gate must not do.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

UNDECLARED_REFERENCE = "undeclared_reference"
UNCITED_MATERIAL = "uncited_material"
NO_CHECK = "no_check"
NOT_CODE = "not_code"
MANUAL_UNACCEPTED = "manual_verify_unaccepted"
#: A WARNING, NEVER A BLOCK: the manifest declares no gate at all, which is unknown data (a silent
#: manifest keeps working as it always did), so a criterion with no named check is not judged.
NO_GATES_KNOWN = "no_gates_known"

#: The kinds, in the order a card is told them: what the card is comes first.
ORDER = (NOT_CODE, UNDECLARED_REFERENCE, UNCITED_MATERIAL, NO_CHECK, MANUAL_UNACCEPTED,
         NO_GATES_KNOWN)

#: What stops a card from STARTING. Every kind is deterministic; none is a judgement. The warning
#: (`NO_GATES_KNOWN`) is in neither set: it is said, and the card starts.
START_BLOCKS = frozenset(ORDER) - {NO_GATES_KNOWN}
#: What the floor of a WRITTEN card refuses. A manual-verify card is written with its marker and
#: accepted afterwards, by a person, before it may start.
WRITE_REFUSES = frozenset(ORDER) - {MANUAL_UNACCEPTED, NO_GATES_KNOWN}

#: `deliverable` as the writer says it, and the two that are not the builder's.
DELIVERABLES = ("code", "document", "decision")
NOT_FOR_THE_BUILDER = frozenset({"document", "decision"})

#: The check a criterion names when a person verifies it.
MANUAL = "manual-verify"


@dataclass(frozen=True)
class Problem:
    kind: str
    #: one plain sentence, for the writer who redrafts and for whoever reads the card
    text: str
    #: the references, passages or criteria it is about, as written
    refs: tuple[str, ...] = ()


# ── references to other cards ──────────────────────────────────────────────────────────────────

_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
_HASH = re.compile(r"(?<![\w&#/])#(\d{1,5})\b")
_NAMED = re.compile(r"\b(?:card|cards|cartão|cartao|cartões|ticket|issue)\s+#?(\d{1,5})\b",
                    re.IGNORECASE)
_CLOSED = frozenset({"closed", "done", "merged", "completed", "resolved", "delivered"})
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


def _mentions(text: str, jira_prefix: str) -> list[str]:
    plain = _CODE.sub(" ", text or "")
    found = [f"#{n}" for n in _HASH.findall(plain)]
    found += [f"#{n}" for n in _NAMED.findall(plain)]
    if jira_prefix:
        found += [f"{jira_prefix}-{n}" for n in re.findall(rf"\b{jira_prefix}-(\d+)\b", plain)]
    return list(dict.fromkeys(found))


def mentioned(card) -> list[str]:
    """Every card reference the criteria of `card` make, as `ref_key` spells them — what a caller
    that wants `board` states looks up (the references, not the board)."""
    own = ref_key(card.id)
    jira = re.fullmatch(r"([A-Z][A-Z0-9]+)-\d+", own)
    found: list[str] = []
    for criterion in card.acceptance_criteria:
        found += [r for r in _mentions(criterion.text, jira.group(1) if jira else "")
                  if r != own and r not in found]
    return found


def _undeclared(card, siblings, board) -> tuple[str, ...]:
    own = ref_key(card.id)
    declared = {ref_key(d) for d in card.depends_on or []}
    jira = re.fullmatch(r"([A-Z][A-Z0-9]+)-\d+", own)
    prefix = jira.group(1) if jira else ""
    known = None if board is None else (
        {ref_key(k) for k in board} | {ref_key(s.id) for s in siblings})
    states = {ref_key(k): str(v or "").lower() for k, v in (board or {}).items()}
    out: list[str] = []
    for criterion in card.acceptance_criteria:
        for ref in _mentions(criterion.text, prefix):
            if ref == own or ref in declared or ref in out:
                continue
            if known is not None and ref not in known:
                continue        # a number the board does not know is not a card
            if states.get(ref, "") in _CLOSED:
                continue        # delivered: nothing to wait for
            out.append(ref)
    return tuple(out)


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


def _openable(sentence: str, relevant_docs: Sequence[str], reach: Callable[[str], bool] | None):
    """Whether a path in `sentence` is one the builder can open (a path the card names in
    `relevant_docs` counts; with no way to ask, a relative path gets the benefit of the doubt)."""
    if any(doc and doc in sentence for doc in relevant_docs) or _PUBLIC.search(sentence):
        return True
    for path in _PATH.findall(sentence):
        if "://" in path:
            continue
        if reach is None or reach(path):
            return True
    return False


def _uncited(card, reach) -> tuple[str, ...]:
    fields = [card.title, card.objective, card.context or "", card.from_parent or "",
              *card.in_scope, *(c.text for c in card.acceptance_criteria)]
    if _quotes_something("\n".join([*fields, card.raw or ""])):
        return ()
    docs = list(card.relevant_docs or [])
    out: list[str] = []
    for field in fields:
        for sentence in re.split(r"(?<=[.!?])\s+|\n", field or ""):
            hit = None
            located = _LOCATED.search(sentence)
            if located and not _NOT_A_DOCUMENT.match(located.group("doc")):
                hit = f"{located.group('locator')} of {located.group('doc')}"
            elif _AS_WRITTEN.search(sentence):
                tail = _AS_WRITTEN.search(sentence).group("tail").strip()
                hit = f"as written in {tail[:40]}".strip()
            elif _ATTACHED.search(sentence):
                hit = _ATTACHED.search(sentence).group(0)
            if hit and not _openable(sentence, docs, reach) and hit not in out:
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
_BROWSER = re.compile(r"playwright|cypress|selenium|puppeteer|webdriver|e2e|end-to-end|browser|"
                      r"storybook|chromatic|percy|visual", re.IGNORECASE)
_OWN_TEST = re.compile(r"^(?:a\s+)?new\s+test|^tests?\s*[:/]|\btests?/", re.IGNORECASE)


def _names(gates: Sequence[str]) -> str:
    return ", ".join(g.split(":", 1)[0].strip() for g in gates) or "none"


def _is_manual(proves_with: str | None) -> bool:
    return "manual" in (proves_with or "").lower()


def _clip(text: str, limit: int = 70) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= limit else one[:limit].rsplit(" ", 1)[0] + "…"


def _unprovable(card, gates: Sequence[str] | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """`(blocking, unknown)`: the criteria no check of the project can execute, and the criteria
    that were not judged because the manifest declares no gate at all.

    A silent manifest is unknown data. It blocks only a criterion that NAMES a check the project
    lacks (`gate:<name>`); one that names none, or brings its own test, is `unknown` there. With
    gates declared, a layout criterion needs a browser or end-to-end gate."""
    if gates is None:
        return (), ()
    has_browser = any(_BROWSER.search(g) for g in gates)
    blocking: list[str] = []
    unknown: list[str] = []
    for criterion in card.acceptance_criteria:
        named = (criterion.verified_by or "").strip()
        label = _clip(criterion.text) + (f" [{named}]" if named else "")
        if _is_manual(named):
            continue
        if named.lower().startswith("gate:"):
            token = named[5:].strip().lower()
            ok = has_browser if token in {"browser", "e2e", "ui"} else any(
                token and token in g.lower() for g in gates)
            if not ok:
                blocking.append(label)
        elif not gates:
            unknown.append(label)
        elif named and _OWN_TEST.search(named):
            continue            # the card brings its test; a gate is declared to run it
        elif not named and _UI.search(criterion.text) and not has_browser:
            blocking.append(label)
    return tuple(blocking), tuple(unknown)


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
    document, else `code`. An ADR or a runbook is a document that lives in the code repository, so
    it stays a card."""
    said = (card.deliverable or "").strip().lower()
    if said in DELIVERABLES:
        return said
    title = card.title or ""
    if (_DOCUMENT_TITLE.match(title) and not _OF_THE_CODE.search(title)
            and not _IN_THE_CODE_REPOSITORY.search(title)):
        return "document"
    return "code"


# ── the function ───────────────────────────────────────────────────────────────────────────────

def readiness(card, siblings: Sequence = (), board: Mapping[str, str | None] | None = None,
              gates: Sequence[str] | None = None,
              builder_reach: Callable[[str], bool] | None = None) -> list[Problem]:
    """What stops `card` from starting, in `ORDER` — `[]` when nothing does.

    `card` is a `Ticket`; `siblings` the other cards of its requirement; `board` the cards the
    caller knows, by reference, with their tracker state (None: not asked, every reference counts);
    `gates` the project's blocking checks as `name: command` (None: not read, nothing is judged on
    them); `builder_reach` answers whether a path is one the builder can open (None: not known)."""
    problems: list[Problem] = []
    kind = deliverable_of(card)
    if kind in NOT_FOR_THE_BUILDER:
        problems.append(Problem(
            NOT_CODE,
            f"The deliverable of this card is a {kind}, which belongs with the product's "
            f"requirements and not with the builder, who can only change the code repository: "
            f"write it with the requirements, and open a card only for what changes the code.",
            (kind,)))
    refs = _undeclared(card, siblings, board)
    if refs:
        problems.append(Problem(
            UNDECLARED_REFERENCE,
            f"A criterion names {', '.join(refs)} without waiting on it, so the card can start "
            f"before that work is delivered: add it to `depends_on`, or move the criterion to the "
            f"card that delivers it.", refs))
    cited = _uncited(card, builder_reach)
    if cited:
        problems.append(Problem(
            UNCITED_MATERIAL,
            f"The card points at {', '.join(cited)}, which the builder cannot open: quote the part "
            f"it needs on the card, or name a file of the code repository that holds it.", cited))
    lacking, unknown = _unprovable(card, gates)
    if lacking:
        browser = any(_UI.search(c.text) for c in card.acceptance_criteria
                      if not c.verified_by) and not any(_BROWSER.search(g) for g in gates or ())
        why = ("the project has no browser or end-to-end gate" if browser
               else f"no gate of the project can execute it (it has: {_names(gates or ())})")
        problems.append(Problem(
            NO_CHECK,
            f"Nothing can prove {'; '.join(f'“{c}”' for c in lacking)}: {why}. Rewrite the "
            f"criterion so a check executes it, give the card its own test, or mark it "
            f"{MANUAL} so a person accepts verifying it.", lacking))
    manual = _manual(card)
    if unknown:
        problems.append(Problem(
            NO_GATES_KNOWN,
            f"The project declares no gate, so nothing was checked about how "
            f"{'; '.join(f'“{c}”' for c in unknown)} will be proven: the card starts, and a gate "
            f"(or a manual-verify acceptance) is what lets it merge by itself.", unknown))
    if manual:
        problems.append(Problem(
            MANUAL_UNACCEPTED,
            f"{'; '.join(manual)} will be verified by a person, and no person has accepted that "
            f"yet: the card does not start before one does. A person accepts it by writing "
            f"`manual_verify_accepted_by: <name>` in the card's front matter.", manual))
    return sorted(problems, key=lambda p: ORDER.index(p.kind))


# ── what a person is told ──────────────────────────────────────────────────────────────────────

_SAID = {
    "pt-BR": {
        NOT_CODE: "o entregável é {0}, que fica com os requisitos e não com quem constrói o "
                  "código",
        UNDECLARED_REFERENCE: "um critério cita {all} sem esperar por {it}",
        UNCITED_MATERIAL: "o cartão cita {all}, que quem constrói não consegue abrir",
        NO_CHECK: "nenhuma verificação do projeto consegue provar: {all}",
        MANUAL_UNACCEPTED: "uma pessoa precisa aceitar verificar à mão: {all}",
        NO_GATES_KNOWN: "o projeto não declara nenhuma verificação: {all}",
    },
    "en": {
        NOT_CODE: "the deliverable is a {0}, which belongs with the requirements and not with the "
                  "builder",
        UNDECLARED_REFERENCE: "a criterion names {all} without waiting on {it}",
        UNCITED_MATERIAL: "the card cites {all}, which the builder cannot open",
        NO_CHECK: "no check of the project can prove: {all}",
        MANUAL_UNACCEPTED: "a person must accept verifying this by hand: {all}",
        NO_GATES_KNOWN: "the project declares no gate: {all}",
    },
}
_DELIVERABLE_NAMES = {"pt-BR": {"document": "um documento", "decision": "uma decisão"},
                      "en": {"document": "document", "decision": "decision"}}
_PREFIX = {"pt-BR": "Não pode começar ainda: ", "en": "It cannot start yet: "}
_IT = {"pt-BR": "eles", "en": "them"}


def said(problem: Problem, language: str | None = None) -> str:
    """`problem` as a person reads it, in `language` — one clause, no markup."""
    from beeverforge.product.voice import _pick

    template = _pick(_SAID, language)[problem.kind]
    every = ", ".join(problem.refs)
    first = problem.refs[0] if problem.refs else ""
    if problem.kind == NOT_CODE:
        first = _pick(_DELIVERABLE_NAMES, language).get(first, first)
    return template.format(first, all=every, it=_pick(_IT, language))


def start_reason(problems: Iterable[Problem], language: str | None = None) -> str:
    """The one plain sentence a card that cannot start is returned with (at most the first
    three problems; the card comment and the skip note carry this and nothing else)."""
    from beeverforge.product.voice import _pick

    clauses = [said(p, language) for p in list(problems)[:3]]
    return (_pick(_PREFIX, language) + "; ".join(clauses) + ".")[:380]


# ── the manifest, and the person's acceptance ──────────────────────────────────────────────────

def gates_of(manifest) -> list[str]:
    """The project's BLOCKING gates as `name: command` — the repository-wide ones and each
    component's. An advisory gate runs and reports, and proves nothing a merge may rest on."""
    out: list[str] = []
    scopes = [manifest.validation, *[c.validation for c in manifest.components.values()]]
    for scope in scopes:
        for name, gate in scope.items():
            if getattr(gate, "advisory", False):
                continue
            command = getattr(gate, "command", gate)
            out.append(f"{name}: {command}")
    return out


def accept_manual_verify(body: str, by: str) -> str:
    """`body` with `by` written into its front matter as the person who accepted that this card is
    verified by hand — ONCE PER CARD: a body that already has an acceptance is returned as it is.

    The pure half of the acceptance. What calls it is the chat's, not this module's: the product
    role asks the requester, and the yes is written here and saved with the tracker's own edit."""
    line = f"manual_verify_accepted_by: {json.dumps(by, ensure_ascii=False)}"
    text = (body or "").replace("\r\n", "\n")
    fenced = text.startswith("---") and text.count("---") >= 2
    if fenced:
        _, fence, rest = text.split("---", 2)
        if re.search(r"^manual_verify_accepted_by:", fence, re.MULTILINE):
            return body
        return f"---{fence.rstrip()}\n{line}\n---{rest}"
    return f"---\n{line}\n---\n{text}"
