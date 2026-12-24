"""A card the product role opens is DRAFTED, CHECKED and JUDGED before a person is asked to
confirm it (#383).

THE CARD IS THE ONLY THING THE CODING AGENT READS. The ticket gesture used to write the message that
asked for the card — "pode criar um card novo e siga para a correção" — as the card's whole body,
with the title cut at 80 characters, after a conversation in which the role had read a screenshot,
found the earlier card about the same screen and restated the defect precisely. None of that reached
the board, the person had said yes to a title, and triage then flagged the card as having nothing
that says when it is done. A product owner who files that card is failing at the one job the role
exists for.

So the gesture no longer writes what was said last. It runs one bounded loop, the one the other
judged artefacts of this platform already run (ADR-0006's review → repair):

1. **Draft** — the product role's engine writes the card as JSON from the conversation, the
   role's own reply and the triggering message, in a room with nothing to open (`in_a_room`): the
   prompt carries everything a card is written from.
2. **Floor** — deterministic checks that no rubric can switch off: a title within `TITLE_LIMIT`, a
   description that is not the request to open a card, something that says when it is done, a quote
   that was really said, and the pickup gate's own verdict on the rendered body (`spec_verdict`). A
   draft that fails the floor is redrafted without spending the judge.
3. **Judge** — a model that did not write the card scores it against the rubric: one level per
   criterion, with evidence, and any critical failure. It runs on the REVIEWER axis
   (`build_asker(role="reviewer")`), so a deployment can put it on a different engine from the
   product role — a judge sharing its author's model shares its blind spots.
4. **Verdict in code** — the average, the floor and the critical failures are computed here, never
   by the model, so a verdict is one a person can recompute from the scores in the log.
5. **One redraft** with the floor's problems or the judge's findings (a title that is only too
   long gets up to `TITLE_REDRAFTS` rewrites, every other problem one). A last failure files
   nothing: the role asks the person the question the judge said is missing.

A card that clears is shown WHOLE in the confirmation, so the yes approves the body that will be
written — the trust contract the defect path already keeps with its restatement.

THE BAR IS THE PRODUCT'S. The template and the rubric ship in `org_defaults/cards/`; a product
replaces either by committing `cards/template.md` or `cards/rubric.yaml` to its context repository
(`product.docs_repo`) — or `cards/template.<language>.md`, one per language it speaks (#429).
A card is product guidance — a product of N source repositories has one
context repository, which is where the role already reads and writes requirements. A file that
cannot be used is refused by name in the log and the shipped one is used instead.
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.contracts.labels import label_key, labels_of
from beeverforge.language import variant
from beeverforge.observability import limits
from beeverforge.product import readiness
from beeverforge.util import utf8, yaml_io
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger(__name__)

#: THE BOUND ON A CARD'S TITLE, told to the role and checked before anything is staged. It used to
#: be a blind `[:80]` applied twice (the gesture and `file_ticket`), so a title the person had
#: confirmed reached the board cut mid-word. Nothing slices it now: a longer title is a floor
#: problem and the draft is asked again.
TITLE_LIMIT = 80

#: The line said when a title that could not be written within `TITLE_LIMIT` is filed shortened.
TITLE_SHORTENED = "BEEVERFORGE_CARD_TITLE_SHORTENED"

_ELLIPSIS = "…"


def labels_in_use(project, tickets) -> list[str]:
    """The labels a card of this project may be filed with: those its board's cards carry and those
    its `pickup_priority` names, each in its first spelling; the platform's own marks left out."""
    kept: dict[str, str] = {}
    named = [*(getattr(project, "pickup_priority", None) or []),
             *(label for t in tickets or () for label in getattr(t, "labels", None) or ())]
    for label in named:
        if not label_key(label).startswith("beeverforge"):
            kept.setdefault(label_key(label), str(label).strip())
    return list(kept.values())


def spelled_labels(project, tickets, wanted) -> tuple[list[str], list[str]]:
    """`(the labels as the board spells them, those it does not use)` of `wanted`."""
    known = {label_key(label): label for label in labels_in_use(project, tickets)}
    asked = labels_of(wanted)
    return ([known[label_key(a)] for a in asked if label_key(a) in known],
            [a for a in asked if label_key(a) not in known])


def label_card(tracker, ref: str, labels) -> list[str]:
    """Put `labels` on card `ref`; the ones the tracker did not take, said in the log."""
    failed: list[str] = []
    for label in labels:
        try:
            tracker.add_label(str(ref), label)
        except Exception as exc:  # noqa: BLE001 — the card exists; the label is what is lost
            log.warning("BEEVERFORGE_PRODUCT_LABEL_NOT_WRITTEN card=%s label=%s (%s)", ref, label,
                        str(exc)[:160])
            failed.append(label)
    return failed


def shortened(title: str, limit: int = TITLE_LIMIT) -> str:
    """`title` cut at a word boundary to fit `limit` characters, with `…` at the end — the title as
    it is when it fits already. A first word longer than the limit is cut where it stands. THE ONE
    CUT THE CARD LOOP MAKES, and only after the writer was asked to write a shorter one
    `TITLE_REDRAFTS` times (`vet_issue`): the whole title goes at the top of the card's body
    (`IssueDraft.title_whole`), so the part is not lost."""
    whole = " ".join(str(title or "").split())
    if len(whole) <= limit:
        return whole
    room = limit - len(_ELLIPSIS)
    kept = ""
    for word in whole.split(" "):
        following = f"{kept} {word}" if kept else word
        if len(following) > room:
            break
        kept = following
    kept = kept.rstrip(" ,;:-—–(/") if kept else whole[:room].rstrip()
    return kept + _ELLIPSIS


def _title_shortened(fields: dict, project_name: str) -> dict:
    """`fields` with its title shortened (`shortened`) and the whole one kept beside it."""
    whole = " ".join(str(fields.get("title") or "").split())
    log.warning("%s project=%s — the title has %d characters and the writer could not make it fit "
                "%d: it is filed cut at a word, and the whole title is the first thing the card "
                "says", TITLE_SHORTENED, project_name or "?", len(whole), TITLE_LIMIT)
    return {**fields, "title": shortened(whole), "title_whole": whole}

#: The rubric's critical failure for a card that decides what its requirement leaves open (#487):
#: a refusal naming it asks the judge's question, with the answer it proposes.
OPEN_QUESTION = "decides_open_question"

#: One draft, and one redraft with what the floor or the judge found — ADR-0006's bound. A third try
#: at the same conversation is a loop; what is missing then is information only the person has. NOT
#: A SETTING: each is two paid calls, and more of them have not written a card two could not. One
#: given up is counted (`_drafts_spent`), and whoever waits for it reads who writes it next.
ATTEMPTS = 2

#: WHO WRITES THE CARDS OF A REQUIREMENT'S BREAKDOWN (ADR-0054, amended 2026-12-09): the tech-lead
#: by default, the product role when the project says `cards: {author: product}`. The judge is on
#: the reviewer's axis either way, so the judge is never the author.
AUTHOR_TECHLEAD = "techlead"
AUTHOR_PRODUCT = "product"


def author_of(project) -> str:
    """Who writes the cards of `project`'s requirements: `AUTHOR_TECHLEAD` unless its registry row
    says `cards.author: product`. A row with no `cards` (an older one, a double) is the default."""
    said = getattr(getattr(project, "cards", None), "author", AUTHOR_TECHLEAD)
    return AUTHOR_PRODUCT if said == AUTHOR_PRODUCT else AUTHOR_TECHLEAD

#: A title over `TITLE_LIMIT` is sent back to be written shorter this many times (#993): the
#: model's first rewrite often still carried the `REQ-NNNN: ` it writes in front, and one rewrite
#: dropped the card. Length is the one problem a model fixes by itself, so it gets more tries.
TITLE_REDRAFTS = 3

#: The phases of the two model calls, metered like every other product call.
DRAFT_PHASE = "product_card_draft"
JUDGE_PHASE = "product_card_judge"

#: The judge's axis. Not the product role's own: see this module's docstring, step 3.
JUDGE_ROLE = "reviewer"

#: Where a product's own template and rubric live, relative to its context repository.
OVERRIDE_DIR = "cards"
TEMPLATE_FILE = "template.md"
#: THE TWO KINDS OF CARD THE ROLE WRITES, each with its own template (#392): a card a person asked
#: for, and a defect — reality disagreeing with a promise. The same loop, the same rubric; the
#: layout differs where the card's readers look for different sections (`module._WHAT_WAS_ASKED`).
_TEMPLATES = {"ticket": TEMPLATE_FILE, "defect": "defect-template.md"}
_SECTION_OF = {"ticket": "request", "defect": "defect"}
#: THE LAYOUT IS WRITTEN IN A LANGUAGE, AND THE MODEL WRITES IN THE LAYOUT'S (#429). The shipped
#: templates were Portuguese only: a project speaking English got English frames around a card
#: whose headings — and, following them, every sentence the drafter wrote — were Portuguese. So a
#: template exists per language, `template.<language>.md` beside the unsuffixed one, which is in
#: `voice.DEFAULT_LANGUAGE`; a language with no file of its own gets the default's.
RUBRIC_FILE = "rubric.yaml"

_DEFAULTS = Path(__file__).resolve().parent.parent / "org_defaults" / OVERRIDE_DIR

#: The fields a draft carries and a template may place — the whole vocabulary of `{name}`.
FIELDS = ("objective", "description", "done_when", "out_of_scope", "related", "source_quote")

Judge = Callable[[str], "str | None"]


# ── the draft ───────────────────────────────────────────────────────────────────────────────────

@dataclass
class CardDraft:
    """What the role wrote for one card — the JSON it answered, typed."""

    title: str = ""
    objective: str = ""
    description: str = ""
    done_when: list[str] = field(default_factory=list)
    #: THE PROOF THE PERSON ASKED FOR, one per `done_when` in order — `""` where they said nothing,
    #: which the start check decides. Their "proven by reading" had no place on this draft, so the
    #: card lost it and the factory chose a test (2026-12-13).
    proves_with: list[str] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    source_quote: str = ""
    questions: list[str] = field(default_factory=list)

    @classmethod
    def from_answer(cls, raw: dict | None) -> CardDraft | None:
        """The draft in `raw`, or None when the answer carried none — never a half-typed default
        that would look like a card somebody wrote."""
        if not isinstance(raw, dict):
            return None

        def text(key: str) -> str:
            value = raw.get(key)
            return " ".join(str(value).split()) if isinstance(value, (str, int, float)) else ""

        def items(key: str) -> list[str]:
            value = raw.get(key)
            if not isinstance(value, list):
                return []
            out = []
            for item in value:
                if isinstance(item, dict):
                    # `related` may come as {ref, why}: said as one line, the reference first
                    ref = str(item.get("ref") or "").strip()
                    why = str(item.get("why") or "").strip()
                    item = f"{ref} — {why}" if ref and why else (ref or why)
                line = " ".join(str(item).split())
                if line:
                    out.append(line)
            return out

        def proofs() -> list[str]:
            """One per criterion KEPT, by its place in the answer: an empty criterion is dropped
            with its own proof, never shifting the next one's."""
            given, asked = raw.get("done_when"), raw.get("proves_with")
            if not isinstance(given, list) or not isinstance(asked, list):
                return []
            return [" ".join(str(asked[i] or "").split()) if i < len(asked) else ""
                    for i, item in enumerate(given) if " ".join(str(item).split())]

        draft = cls(title=text("title"), objective=text("objective"),
                    description=str(raw.get("description") or "").strip(),
                    proves_with=proofs(), done_when=items("done_when"),
                    out_of_scope=items("out_of_scope"),
                    related=items("related"), source_quote=text("source_quote"),
                    questions=items("questions"))
        return draft if (draft.title or draft.description) else None


#: How a criterion says the proof the person asked for, on the card they confirm: what the start
#: check reads back (`criteria.proof_in_words`).
_PROOF_SAID = {"en": "{criterion} (proof: {proof})", "pt-BR": "{criterion} (prova: {proof})"}
_PROOF_WORD = {"en": {}, "pt-BR": {"reading": "leitura"}}


def _with_its_proof(draft: CardDraft, language: str | None) -> list[str]:
    """Each criterion as the card says it, with the proof the person asked for at its end — unless
    its own words already say one, or they asked for none."""
    from beeverforge.contracts.criteria import parse, proof_in_words

    out = []
    for i, criterion in enumerate(draft.done_when):
        proof = parse(draft.proves_with[i]) if i < len(draft.proves_with) else None
        if proof is None or proof_in_words(criterion) is not None:
            out.append(criterion)
            continue
        out.append(_pick(_PROOF_SAID, language).format(
            criterion=criterion.rstrip(" ."),
            proof=_pick(_PROOF_WORD, language).get(proof.spelled, proof.spelled)))
    return out


def render(draft: CardDraft, template: str, *, language: str | None = None) -> str:
    """The card's markdown: `template` with each `{field}` filled — and every section whose fields
    are all empty left out, so a card with nothing out of scope has no empty heading saying so.
    A criterion carries the proof the person asked for, in `language`, so they confirm that too.

    A SECTION is a `## ` heading and what follows it up to the next one. Text before the first
    heading is kept as it is."""
    values = {
        "objective": draft.objective or draft.title,
        "description": draft.description,
        "done_when": "\n".join(f"- {c}" for c in _with_its_proof(draft, language)),
        "out_of_scope": "\n".join(f"- {c}" for c in draft.out_of_scope),
        "related": "\n".join(f"- {c}" for c in draft.related),
        "source_quote": "\n".join(f"> {line}" for line in draft.source_quote.splitlines()
                                  if line.strip()),
    }
    kept = []
    for section in _sections(template):
        named = _placeholders(section)
        if named and not any(values.get(n, "").strip() for n in named):
            continue
        kept.append(_fill(section, values))
    return re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip() + "\n"


def _sections(template: str) -> list[str]:
    return [part for part in re.split(r"(?m)^(?=## )", template) if part]


def _placeholders(text: str) -> list[str]:
    return re.findall(r"\{([a-z_]+)\}", text)


def _fill(section: str, values: dict[str, str]) -> str:
    # NOT `str.format`: a template is a product's own file, and a literal brace in its prose (a
    # JSON example, a set) must be text, not a KeyError that loses the card
    return re.sub(r"\{([a-z_]+)\}", lambda m: values.get(m.group(1), m.group(0)), section)


# ── the floor: what no rubric can switch off ───────────────────────────────────────────────────

def _said(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


class Problem(str):
    """A problem the floor found: the string itself is the instruction the redraft reads, written
    for a model, in English; `kind` and `fields` say what it is, so a person can be told it in
    their own language (#677) — the redraft's instruction is never what a person reads."""

    kind: str
    fields: dict

    def __new__(cls, text: str, kind: str = "", **fields):
        made = super().__new__(cls, text)
        made.kind, made.fields = kind, fields
        return made


def _problem(kind: str, text: str, **fields) -> Problem:
    return Problem(text, kind, **fields)


#: WHAT THE REVIEW FOUND, SAID TO A PERSON (#677). The floor's problems and the judge's findings are
#: written for the model that redrafts the card, in English, and a breakdown's refusal pasted them
#: after "O que falta:" in a pt-BR conversation and on the owner's page. A person reads these
#: instead: the floor's problem by its kind, the judge's own `told` (asked of it in the person's
#: language), or, when the judge gave none, `_REVIEW_UNSAID`.
_FLOOR_SAID = {
    "pt-BR": {
        "untitled": "o cartão não tem título",
        "title_too_long": "o título tem {length} caracteres, e o limite é {limit}",
        "undescribed": "o cartão não descreve o trabalho",
        "echo": "a descrição só repete o pedido, sem dizer o que foi visto ou pedido",
        "no_done_when": "nada diz quando o trabalho estará pronto",
        "quote_not_said": "a citação não está na conversa",
        "proof_unknown": "a prova pedida para um critério não é uma das cinco que existem",
        "gate_refuses": "a entrada da fábrica recusaria o cartão como está",
        "wrong_language": "o cartão não está escrito na língua da conversa",
        "record_misplaced": "o cartão põe o registro de design fora do lugar onde este projeto "
                            "guarda os seus",
    },
    "en": {
        "untitled": "the card has no title",
        "title_too_long": "the title has {length} characters, and the limit is {limit}",
        "undescribed": "the card does not describe the work",
        "echo": "the description only repeats the request, without saying what was seen or asked "
                "for",
        "no_done_when": "nothing says when the work is done",
        "quote_not_said": "the quote is not in the conversation",
        "proof_unknown": "the proof asked for a criterion is not one of the five there are",
        "gate_refuses": "the factory's intake would refuse the card as it is",
        "wrong_language": "the card is not written in the conversation's language",
        "record_misplaced": "the card puts its design record somewhere other than where this "
                            "project keeps them",
    },
}
_REVIEW_UNSAID = {"pt-BR": "a revisão automática ainda não aceitou o cartão",
                  "en": "the automatic review has not accepted the card yet"}


def review_said(feedback: list[str], said: Ruling | None, language: str | None) -> list[str]:
    """What the review found, as a person is told it, in `language`: the judge's `told`, the
    floor's problems by their kind, or the language's own sentence — never the redraft's English."""
    if said is not None and said.told:
        return list(said.told[:3])
    by_kind = _pick(_FLOOR_SAID, language)
    told = []
    for p in feedback[:3]:
        if isinstance(p, Problem) and p.kind in by_kind:
            told.append(by_kind[p.kind].format(**p.fields))
        elif isinstance(p, Problem) and "problem" in p.fields:
            told.append(readiness.said(p.fields["problem"], language))   # the readiness kinds
        elif isinstance(p, Problem) and "missing" in p.fields:
            from beeverforge.product import contract

            told.append(contract.said(p.fields["missing"], language))    # the contract's kinds
    return told or [_pick(_REVIEW_UNSAID, language)]


def floor(draft: CardDraft, body: str, *, request: str, conversation: str,
          described: bool = True, language: str | None = None, ready: bool = False,
          gates: list[str] | None = None, board: dict | None = None,
          product_reach: Callable[[str], bool] | None = None,
          requirement: str | None = None, records=None,
          deliverable_path: str = "", reach=None, waits: bool = False) -> list[str]:
    """What is wrong with `draft` before any model looks at it — `[]` when nothing is.

    `records` IS WHERE THE PROJECT KEEPS ITS DESIGN RECORDS (`design_records.Home`): a draft that
    puts one elsewhere is sent back here, with the right place, before a person reads it.

    Written for the drafting model to read on its redraft, so each problem says what to change.

    `ready` ASKS THE READINESS QUESTION TOO (S1, `product/readiness.py`): material the builder
    cannot open, a criterion no gate can execute, a deliverable that is not code. Asked for the
    cards of a requirement, whose writer can declare a dependency and name a check; the
    conversation's card has no field for either. `gates` and `board` are what the caller knows
    (None: not read, so nothing is judged on them), and `product_reach` what the product's context
    repository holds, which the builder is lent read only (None: not asked). A card marked for a
    person to verify is written, and waits for its acceptance at the start
    (`readiness.WRITE_REFUSES`).

    THE CONTRACT IS CHECKED HERE TOO, BY THE ONE FUNCTION THE START DOORS ASK (ready-before-the-
    lane §2, `product/contract.py::validate`): every reference a criterion `needs` must resolve in
    what the builder will have — the product's documents the writer reads, the requirement's text
    (`requirement`) — every check it names must be one the project can execute, and the document
    it writes must have a place. A reference that does not resolve refuses the card and names
    itself, so the redraft fixes exactly that.

    THE CODE IS JUDGED HERE TOO, as the door judges it: `reach` is what the builder will have, built
    by the one function every door builds it with (`runtime/builders_reach.py`) — the code at the
    head of its base, the context at the commit a run is lent, the requirement, the gates. A file,
    a folder or a document a criterion needs that exists nowhere the builder will look refuses the
    card, by name — only what is CERTAINLY nowhere. A card that waits for another (`waits`, or a
    wait its text declares) may rely on what that card will create, which nobody can tell here, so
    its code is left to the start door. A `reach` of None (a part that could not be read just now)
    judges nothing on that part and refuses nothing; the other arguments, when given, win over
    what `reach` holds."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.orchestrator.machine import spec_verdict

    problems = []
    if not draft.title:
        problems.append(_problem("untitled", "the card has no title"))
    elif len(draft.title) > TITLE_LIMIT:
        problems.append(_problem(
            "title_too_long", f"the title has {len(draft.title)} characters; the limit is "
            f"{TITLE_LIMIT} — write a shorter one, never a cut one",
            length=len(draft.title), limit=TITLE_LIMIT, title=draft.title))
    description = _said(draft.description)
    if not described:
        # A CARD OF A REQUIREMENT CARRIES NO DESCRIPTION OF ITS OWN (#392): its objective and its
        # criteria are the work, and the requirement it cites is the rest. The echo check goes
        # with the description check, and on purpose: there is no message here for a card to
        # echo — the instruction to break the requirement down is ours. Whether the card is
        # faithful to its front of the requirement is the judge's to score (`REQUIREMENT_NOTE`).
        pass
    elif not description:
        problems.append(_problem("undescribed", "the card has no description of the work"))
    elif description == _said(request) or len(description) < 20:
        # THE DEFECT THIS MODULE EXISTS FOR: the message that asked for the card, as the card
        problems.append(_problem(
            "echo", "the description is the request to open the card, not a description of the "
            "work — say what was observed or asked for, where and under which conditions, as the "
            "conversation established it"))
    if not draft.done_when:
        problems.append(_problem(
            "no_done_when", "nothing says when the work is done — write the observable behaviour "
            "the conversation said 'fixed' means"))
    misplaced = records.misplaced(
        title=draft.title, objective=draft.objective,
        texts=(draft.description, *draft.done_when),
        deliverable_path=deliverable_path) if records is not None else ""
    if misplaced:
        problems.append(_problem("record_misplaced", misplaced))
    from beeverforge.contracts.criteria import parse as a_proof

    unknown = [w for w in draft.proves_with if w and a_proof(w) is None]
    if unknown and described:
        problems.append(_problem(
            "proof_unknown", f"`proves_with` holds {', '.join(repr(w[:60]) for w in unknown)}, "
            f"which is no proof: write `reading`, `test`, `gate:<name>`, `after-merge` or "
            f"`manual-verify` for what the person asked, or \"\" where they asked for none"))
    if draft.source_quote and _said(draft.source_quote) not in _said(f"{conversation}\n{request}"):
        # A QUOTE IS PROVENANCE: attributed words somebody did not say are an invented source
        problems.append(_problem(
            "quote_not_said", "the quote in source_quote is not in the conversation — quote the "
            "person's words exactly, or leave it empty"))
    ticket = parse_ticket_body(id="draft", title=draft.title, body=body, repo="")
    refused = spec_verdict(ticket)
    if ready:
        from beeverforge.product import contract
        from beeverforge.runtime.waits import unread_of, waits_of

        # A CARD THE ROLES WRITE NAMES EVERY CRITERION'S PROOF (proof at the source): `writing`
        # asks readiness the written question, and one that names none is refused with the five
        # choices. A CARD THE PRODUCT ROLE WRITES IS A CARD OF A PRODUCT WITH ITS DOCUMENTS: the
        # context repository is there whether or not it could be read just now (`product_reach`
        # None is "not asked", which resolves nothing and refuses nothing)
        base = reach if reach is not None else contract.Reach()
        seen = replace(
            base, context=product_reach if product_reach is not None else base.context,
            context_repo=base.context_repo or "the product's documents",
            requirement=requirement if requirement is not None else base.requirement,
            gates=tuple(gates) if gates is not None else base.gates)
        if seen.code is not None and (waits or waits_of(ticket) or unread_of(ticket)):
            # NOT CERTAIN IS NOT REFUSED: what the card waits for may create the file
            seen = replace(seen, code=None)
        if seen.code is not None:
            # WHAT THE CARD WRITES ITSELF IS NEVER MISSING (`contract.writes_it`)
            there, mine = seen.code, contract.writes_it(ticket)
            seen = replace(seen, code=lambda path: there(path) or mine(path))
        checked = contract.validate(ticket, seen, writing=True)
        for found in checked.problems:
            if found.kind in readiness.WRITE_REFUSES:
                problems.append(_problem(found.kind, found.text, problem=found))
        for missing in checked.missing:
            if missing.kind in readiness.ORDER:
                continue
            problems.append(_problem(
                missing.kind, f"criterion {missing.criterion}: {missing.needed}"
                + (f" — {missing.proposed}" if missing.proposed else ""), missing=missing))
    if refused:
        problems.append(_problem("gate_refuses",
                                 f"the factory's pickup gate would refuse this card: {refused}"))
    # THE CARD IS IN THE LANGUAGE IT WAS ASKED FOR (#429). The layout and the instruction name it;
    # this is what checks the model obeyed — an English conversation got a Portuguese card because
    # nothing did. Only a CLEAR miss refuses (`language.written`): a refusal costs a redraft.
    from beeverforge.language.written import base, not_in

    written = "\n".join([draft.title, draft.objective, draft.description, *draft.done_when])
    other = not_in(written, language)
    if other:
        wanted = _LANGUAGE_NAMES.get(base(language), language)
        problems.append(_problem(
            "wrong_language", f"the card is written in {_LANGUAGE_NAMES.get(other, other)}, and "
            f"the conversation's language is {wanted} — write every field in {wanted}, except the "
            f"person's own words in source_quote"))
    return problems


#: The names the floor's feedback uses for a language `language.written` recognised.
_LANGUAGE_NAMES = {"en": "English", "pt": "Portuguese"}


# ── the rubric and the template: shipped, or the product's own ─────────────────────────────────

@dataclass(frozen=True)
class Criterion:
    id: str
    name: str
    question: str
    levels: dict[int, str]


@dataclass(frozen=True)
class Rubric:
    id: str
    version: str
    low: int
    high: int
    average: float
    lowest: int
    criteria: tuple[Criterion, ...]
    critical: dict[str, str]
    #: where it was read from — the shipped file or the product's — said in every verdict's log line
    source: str = ""

    @classmethod
    def parse(cls, text: str, *, source: str = "") -> Rubric:
        """The rubric in `text`, or ValueError naming what is wrong with it."""
        raw = yaml_io.load(text)
        if not isinstance(raw, dict):
            raise ValueError("the rubric is not a mapping")
        scale = raw.get("scale") or {}
        passing = raw.get("pass") or {}
        low, high = int(scale.get("min", 1)), int(scale.get("max", 5))
        if low >= high:
            raise ValueError(f"the scale runs from {low} to {high}")
        criteria = []
        for item in raw.get("criteria") or []:
            if not isinstance(item, dict) or not str(item.get("id") or "").strip():
                raise ValueError("a criterion has no id")
            levels = {int(k): " ".join(str(v).split())
                      for k, v in (item.get("levels") or {}).items()}
            criteria.append(Criterion(id=str(item["id"]).strip(),
                                      name=str(item.get("name") or item["id"]).strip(),
                                      question=" ".join(str(item.get("question") or "").split()),
                                      levels=levels))
        if not criteria:
            raise ValueError("the rubric names no criteria")
        if len({c.id for c in criteria}) != len(criteria):
            raise ValueError("two criteria share an id")
        critical = {str(c["id"]).strip(): " ".join(str(c.get("description") or "").split())
                    for c in raw.get("critical_failures") or [] if isinstance(c, dict)
                    and str(c.get("id") or "").strip()}
        average, lowest = float(passing.get("average", high)), int(passing.get("floor", low))
        if not (low <= average <= high and low <= lowest <= high):
            raise ValueError(f"the pass bar ({average}, floor {lowest}) is outside the scale")
        return cls(id=str(raw.get("id") or "rubric"), version=str(raw.get("version") or "0"),
                   low=low, high=high, average=average, lowest=lowest,
                   criteria=tuple(criteria), critical=critical, source=source)


def _shipped(name: str) -> str:
    return (_DEFAULTS / name).read_text(encoding="utf-8")


def _in_language(name: str, language: str | None, where: Path | None = None, *,
                 another_region: bool = True) -> str:
    """`template.md` as `template.<language>.md`; the name itself for no language.

    With `where`, the file of that directory whose code serves the language (#491), by the
    resolver the phrasebooks use: `template.pt-BR.md` for a `pt` conversation. The name was built
    from the code as typed, so `pt` asked for `template.pt.md`, which nobody ships, and the card
    of a Portuguese conversation got English headings. `another_region` is the resolver's."""
    lang = (language or "").strip()
    if not lang:
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot:
        return f"{name}.{lang}"
    if where is not None:
        files = {p.name[len(stem) + 1:-len(ext) - 1]: p.name
                 for p in where.glob(f"{stem}.*.{ext}")}
        served = variant.serving(files, lang, another_region=another_region)
        if served:
            return files[served]
    return f"{stem}.{lang}.{ext}"


def _shipped_for(name: str, language: str | None) -> str:
    """The shipped layout for `language` — its own file when one ships, the default's otherwise."""
    own = _in_language(name, language, _DEFAULTS)
    return _shipped(own) if (_DEFAULTS / own).is_file() else _shipped(name)


def _own(docs_path: str, name: str) -> Path | None:
    if not docs_path:
        return None
    path = Path(docs_path) / OVERRIDE_DIR / name
    return path if path.is_file() else None


def load_rubric(docs_path: str = "") -> Rubric:
    """The product's rubric when its context repository has a usable one, the shipped one
    otherwise — and a product file that cannot be used is SAID, never silently replaced: a product
    that believes it raised its bar and runs on the default is the quiet failure."""
    own = _own(docs_path, RUBRIC_FILE)
    if own is not None:
        try:
            return Rubric.parse(utf8.text_of(own, str(own)), source=f"{OVERRIDE_DIR}/{RUBRIC_FILE}")
        except Exception as exc:  # noqa: BLE001 — a product's file must never lose the card
            log.warning("BEEVERFORGE_CARD_RUBRIC_REFUSED path=%s — %s; the shipped rubric is used",
                        own, exc)
    return Rubric.parse(_shipped(RUBRIC_FILE), source="shipped")


def load_template(docs_path: str = "", kind: str = "ticket", language: str | None = None) -> str:
    """The product's card template when its context repository has a usable one, the shipped one
    otherwise — each in `language` when there is one in it (#429): the product's
    `cards/template.<language>.md` first, then its `cards/template.md`, then the shipped layout in
    that language. THE PRODUCT'S OWN STILL WINS over a shipped one in the right language: a product
    that wrote its layout decided what its cards look like.

    USABLE IS MEASURED, NOT ASSUMED: a sample card is rendered through it and must keep every
    field, pass the pickup gate, and keep the section `correct_card` rewrites (#156). A template
    that renamed the criteria heading to one the parser does not know would otherwise make every
    card fail the floor — and the product would never get a card at all."""
    name = _TEMPLATES[kind]
    theirs = Path(docs_path) / OVERRIDE_DIR if docs_path else None
    # THE PRODUCT'S OWN TIER NEVER REACHES FOR ANOTHER REGION (#491): a product that keeps only
    # `template.pt-PT.md` would give that layout to a Brazilian conversation, ahead of its own
    # `template.md` and of the Brazilian layout that ships. The shipped tier, the last, does.
    in_language = _in_language(name, language, theirs, another_region=False)
    for candidate in dict.fromkeys((in_language, name)):
        own = _own(docs_path, candidate)
        if own is None:
            continue
        text, problem = _own_template(own, kind)
        if not problem:
            return text
        log.warning("BEEVERFORGE_CARD_TEMPLATE_REFUSED path=%s — %s; the shipped template is used",
                    own, problem)
    return _shipped_for(name, language)


def _own_template(own: Path, kind: str) -> tuple[str, str]:
    """A product's template file and why it cannot be a template for `kind` — `""` when it can.
    Bytes that are not UTF-8 text cannot: the decoder's sentence names the file, the offset and
    the remedy, so the refusal tells its author what to re-save."""
    text, unread = utf8.decode(own.read_bytes(), str(own))
    if text is None:
        return "", unread
    return text, template_problem(text, kind)


def template_problem(text: str, kind: str = "ticket") -> str:
    """Why `text` cannot be a template for a card of `kind` — `""` when it can."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.orchestrator.machine import spec_verdict
    from beeverforge.product.module import _WHAT_WAS_ASKED, _section_re

    unknown = sorted(set(_placeholders(text)) - set(FIELDS))
    if unknown:
        return (f"it names fields no draft has: {', '.join(unknown)} "
                f"(the fields: {', '.join(FIELDS)})")
    missing = [f for f in ("description", "done_when") if f"{{{f}}}" not in text]
    if missing:
        return f"it leaves out {', '.join(missing)}, which every card must carry"
    sample = CardDraft(title="t", objective="o", description="d " * 12, done_when=["c"],
                       out_of_scope=["x"], related=["r"], source_quote="q")
    body = render(sample, text)
    refused = spec_verdict(parse_ticket_body(id="sample", title="t", body=body, repo=""))
    if refused:
        return f"the pickup gate refuses what it renders: {refused}"
    # FOUND BY WHAT IT MEANS, UNDER ANY NAME IT HAS (#429): `_section_re` is the reader a
    # correction uses, so a layout it can read is one a correction can rewrite — in either language
    section = _WHAT_WAS_ASKED[_SECTION_OF[kind]]
    if not _section_re(section).search(body):
        return (f"it has no '## {section}' section around {{description}} (or that section "
                f"under another name the platform reads), which is the section a correction of "
                f"the card rewrites")
    return ""


# ── the judge ──────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Ruling:
    """What the judge said and what the code concluded from it."""

    scores: dict[str, int]
    evidence: dict[str, str]
    critical: tuple[str, ...]
    findings: tuple[str, ...]
    ask: str
    average: float
    passed: bool
    #: why it did not pass, in the code's words — `()` when it passed
    because: tuple[str, ...] = ()
    #: the findings as the PERSON is told them, in their language (#677) — `()` when the judge
    #: gave none; `findings` stay the redraft's
    told: tuple[str, ...] = ()
    #: the answer the judge proposes to its own `ask` when the card decides an open question
    #: (#487) — `""` when it proposed none
    proposed: str = ""


def judge_prompt(rubric: Rubric, *, conversation: str, request: str, card: str,
                 source_note: str = "", reply: str = "", answer: str = "",
                 language: str | None = None, names_a_check: bool = True,
                 known: str = "") -> str:
    """The judge's whole prompt: the rubric, the conversation, the card, and the answer's shape.
    SELF-CONTAINED — the judge stands in an empty directory and has nothing else to open.

    `names_a_check` is False for a card drafted from a conversation (a ticket, a defect): it names
    the proof of a criterion only where the person asked for one, and the start check decides the
    others, so `names_its_check` is not held against it. `known` is what the platform knows
    (`known.Known.rule`), which the author was given too."""
    criteria = []
    for c in rubric.criteria:
        ladder = "\n".join(f"    {n}: {text}" for n, text in sorted(c.levels.items()))
        criteria.append(f"- `{c.id}` — {c.name}. {c.question}\n{ladder}")
    critical = "\n".join(f"- `{k}` — {v}" for k, v in rubric.critical.items()) or "- (none)"
    ids = ", ".join(f'"{c.id}": {rubric.low}-{rubric.high}' for c in rubric.criteria)
    return (
        "You are an impartial reviewer of a card that another agent drafted for a software "
        "factory's board, from a conversation with a person. The card is the ONLY thing the coding "
        "agent will read. You do not rewrite the card and you do not suggest a better one: you "
        "score it.\n\n"
        + (f"{source_note.strip()}\n\n" if source_note.strip() else "")
        + "Rules:\n"
        "- Score each criterion by the level whose description fits the card best. For a level "
        "below the top, name in `evidence` what keeps it from the next level up; for any level, "
        "quote the card or the conversation. A score without a quote is not a score.\n"
        "- Judge against THIS conversation: a fact the card states that the conversation never "
        "established is invented, however plausible it is.\n"
        "- Do not penalise the card for what the conversation never said; penalise it for what the "
        "conversation said and the card lost.\n"
        "- Do not soften a score to let a card pass.\n"
        "- The card's title is shown WHOLE. Never raise its length, a limit on it or its being "
        "shortened: the platform decides that and holds none of it against the card.\n"
        "- Do not compute an average or a verdict — that is done from your scores.\n"
        "- BE BRIEF: `evidence` is one short sentence per criterion, quoting at most a dozen "
        "words; at most three `findings`, one line each. Nothing outside the JSON.\n"
        "- Describing a screen, a control or a message by what it shows is as good as its name: "
        "never mark a card down for a name the conversation did not give.\n"
        + ("" if names_a_check else
           "- `names_its_check`: this card was drafted from a conversation and names a check "
           "(`(proof: …)`) only where the person asked for one. Score it 5 when each statement is "
           "something a check could execute, or that reading the change settles, whether or not "
           "the card says which.\n")
        +
        "- `proposed`: ONLY with an `ask`, when the card decides something the requirement leaves "
        "open — the answer you would propose to that question, in the person's language, one "
        "line. Otherwise \"\".\n"
        f"- `ask`: ONLY when a fact without which an implementer cannot start, or cannot tell "
        f"when the work is done, was never said in the conversation — the ONE question that gets "
        f"it, in the person's language. Never for a name, a label or wording. Otherwise \"\".\n\n"
        f"## Rubric `{rubric.id}` v{rubric.version} (levels {rubric.low}-{rubric.high})\n\n"
        + "\n\n".join(criteria)
        + f"\n\n## Critical failures (any one fails the card)\n\n{critical}\n\n"
        f"## The conversation (oldest first)\n\n{conversation.strip() or '(no earlier messages)'}"
        f"\n\n## The message that asked for the card\n\n{request.strip()}\n\n"
        # THE JUDGE SEES WHAT THE AUTHOR SAW. Measured live: the draft was written from the role's
        # reply (it had read the code and the board) and from the person's answer to the held
        # question, and the judge was shown neither. It scored the CSS analysis and the related
        # cards "invented", and the person's own "claramente isso é um bug" "a claim never
        # made", and the person was shown both as the review's objections.
        + (f"## What the product role replied (it read the code and the board; what it "
           f"established there counts as context, but nothing in it is the person's words)"
           f"\n\n{reply.strip()}\n\n" if reply.strip() else "")
        + (f"## The person's answer to the question the card was held on\n\n"
           f"{answer.strip()}\n\n" if answer.strip() else "")
        + (f"## What the platform knows (as established as the conversation: never invented, "
           f"never a finding, never an `ask`)\n\n{known.strip()}\n\n" if known.strip() else "")
        + f"## The card\n\n{card.strip()}\n\n"
        "## Answer\n\nReturn ONLY a JSON object (no prose, no code fences):\n"
        f'{{"scores": {{{ids}}}, "evidence": {{"<criterion id>": str}}, '
        '"critical": ["<critical failure id>"], "findings": [str], "told": [str], "ask": str}\n'
        "The object also carries `\"proposed\": str`. "
        "`findings` are what the author must change, one per line, most important first. "
        f"`told` is the same findings said to the person who asked, one line each, in "
        f"{_told_in(language)} — plain words, no criterion ids; empty when `findings` is."
    )


def _told_in(language: str | None) -> str:
    """The language the judge writes `told` in, named for it (#677)."""
    from beeverforge.language.written import base

    named = _LANGUAGE_NAMES.get(base(language), "") if language else ""
    return named or "the language the conversation is written in"


def ruling(answer: str | None, rubric: Rubric) -> Ruling | None:
    """The judge's answer read against `rubric`, with the verdict computed — or None when the
    answer is not a complete scoring. PARTIAL IS NONE: a missing criterion read as a default level
    would be a score nobody gave."""
    from beeverforge.adapters.reviewer.harness import extract_json

    if not answer:
        return None
    try:
        raw = json.loads(extract_json(answer))
    except Exception as exc:  # noqa: BLE001 — a judge that answered in prose
        log.info("the card judge's answer was not JSON (%s) — read as no scoring", exc)
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("scores"), dict):
        return None
    scores: dict[str, int] = {}
    for c in rubric.criteria:
        value = raw["scores"].get(c.id)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
            return None
        if not rubric.low <= int(value) <= rubric.high:
            return None
        scores[c.id] = int(value)
    evidence = raw.get("evidence") if isinstance(raw.get("evidence"), dict) else {}
    critical = tuple(str(k) for k in (raw.get("critical") or []) if str(k) in rubric.critical)
    findings = tuple(" ".join(str(f).split()) for f in (raw.get("findings") or [])
                     if str(f).strip())
    average = round(sum(scores.values()) / len(scores), 2)
    because = []
    if critical:
        because.append(f"critical failure: {', '.join(critical)}")
    if average < rubric.average:
        because.append(f"average {average} below {rubric.average}")
    low = sorted(k for k, v in scores.items() if v < rubric.lowest)
    if low:
        because.append(f"below the floor of {rubric.lowest}: {', '.join(low)}")
    told = tuple(" ".join(str(t).split()) for t in (raw.get("told") or [])
                 if isinstance(raw.get("told"), list) and str(t).strip())
    return Ruling(scores=scores, evidence={str(k): str(v) for k, v in evidence.items()},
                  critical=critical, findings=findings,
                  proposed=_one_line(raw.get("proposed")),
                  ask=" ".join(str(raw.get("ask") or "").split()), average=average,
                  passed=not because, because=tuple(because), told=told)


#: A finding of the judge that is about a title's LENGTH or its being shortened: the title and a
#: word of size or cutting, or a number of characters. The judge's `findings` are the author's
#: instructions, written in the prompt's language.
_TITLE = re.compile(r"(?i)\btitle")
_SIZE = re.compile(r"(?i)(short|cut\b|truncat|\blong|length|characters?|\blimit|\bwhole\b|"
                   r"\bfull\b|\b\d+\s*(?:-\s*)?(?:char|letters))")
_CHARACTERS = re.compile(r"(?i)\b\d+\s*(?:-\s*)?(?:characters?|chars?|letters)\b")


def about_the_titles_length(finding: str) -> bool:
    """Whether a finding of the judge is about the length of a card's title, or its being
    shortened — a reason the platform never refuses a card for."""
    text = str(finding or "")
    return bool(_CHARACTERS.search(text) or (_TITLE.search(text) and _SIZE.search(text)))


def without_title_length(said: Ruling | None, project_name: str = "") -> Ruling | None:
    """THE LENGTH OF A TITLE IS NEVER A REASON TO REFUSE A CARD, said by the floor and unsaid by
    the judge: `said` without the findings that are about a title's length or its shortening (and
    the `told` beside each, which is the same finding said to a person). When nothing else was
    found the card passes: what blocked it was scored on the title. Said in the log."""
    from dataclasses import replace

    if said is None or not any(about_the_titles_length(f) for f in said.findings):
        return said
    drop = [i for i, f in enumerate(said.findings) if about_the_titles_length(f)]
    kept = tuple(f for i, f in enumerate(said.findings) if i not in drop)
    # `told` is the findings one for one; when it is not, nothing says which is which, and the
    # findings' own words are what a person reads
    told = (tuple(t for i, t in enumerate(said.told) if i not in drop)
            if len(said.told) == len(said.findings) else ())
    log.warning("BEEVERFORGE_CARD_JUDGE_TITLE_LENGTH_IGNORED project=%s — the judge's reason about "
                "the title's length or its shortening is not held against the card: “%s”%s",
                project_name or "?", "; ".join(said.findings[i][:100] for i in drop),
                "" if kept else " (nothing else was found: the card passes)")
    if kept:
        return replace(said, findings=kept, told=told)
    return replace(said, findings=(), told=(), critical=(), because=(), passed=True)


def _one_line(value: object) -> str:
    """A value of the judge's answer as one line of text — `""` for none."""
    return " ".join(str(value or "").split())


def in_a_room(project, harness, phase: str) -> Judge:
    """`harness.ask` as a prompt in and the text out, in an empty directory of its own, metered as
    `phase` and refused under the product's semaphore.

    BOTH CALLS OF THE LOOP STAND HERE, AND THE DRAFT'S FIRST RUN IS WHY. On the first live card
    the draft ran in the role's workspace — the docs, every source, the facts — and spent 27 turns
    and two minutes exploring the code before writing a card whose every fact was already in the
    prompt; the redraft spent 20 more. A card is written from the conversation, and the prompt
    carries the conversation: there is nothing in a checkout it needs, and a directory with nothing
    to open is the cheapest way to say so."""
    from beeverforge.adapters.agent.base import final_text
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.registry import judging_worktree
    from beeverforge.product.role import meter
    from beeverforge.product.semaphore import refuse_a_model_here

    def ask(prompt: str) -> str | None:
        from beeverforge.product import stop, streaming

        refuse_a_model_here(phase)
        # A STOPPED TURN ASKS NOTHING MORE, its run is one the turn's stop can kill, and nothing
        # is read of a run that ended as the person pressed Stop (#1016): what the role's one
        # `_ask` does, done here because these two calls do not pass it
        stop.checkpoint()
        with tempfile.TemporaryDirectory(prefix="beeverforge-card-") as room:
            # A Path, whatever the box does with a str: correct at every merge order, and harmless
            # beside the box's own normalisation (#380, in #382) — review of #390
            sandbox = judging_worktree(project, root=Path(room))
            workspace = Workspace(path=Path(room), branch="main", base_branch="main")
            started = time.monotonic()
            with streaming.lent():
                res = harness.ask(sandbox=sandbox, workspace=workspace, prompt=prompt,
                                  phase=phase)
            meter(getattr(project, "name", "") or "", getattr(harness, "name", "") or "", res,
                  phase, wall_s=round(time.monotonic() - started, 2), prompt_chars=len(prompt))
        stop.checkpoint()
        return final_text(res) if getattr(res, "ok", False) else None

    return ask


def as_json(ask: Judge) -> Callable[[str], dict | None]:
    """A text call read as one JSON object — None when the answer is not one."""
    from beeverforge.adapters.reviewer.harness import extract_json

    def call(prompt: str) -> dict | None:
        text = ask(prompt)
        if not text:
            return None
        try:
            parsed = json.loads(extract_json(text))
        except Exception as exc:  # noqa: BLE001 — a model that answered in prose
            log.info("the card draft was not JSON (%s) — read as no draft", exc)
            return None
        return parsed if isinstance(parsed, dict) else None

    return call


def build_judge(project) -> Judge | None:
    """The judge, on the reviewer axis, in a room of its own. None when this deployment has no
    harness that can judge: the card is then shown unjudged, and says so (see `compose`)."""
    from beeverforge.adapters.agent.registry import build_asker

    try:
        harness = build_asker(project, role=JUDGE_ROLE)
    except Exception as exc:  # noqa: BLE001 — a misconfigured judge must not lose the card
        log.warning("BEEVERFORGE_CARD_JUDGE_UNAVAILABLE project=%s — %s",
                    getattr(project, "name", "?"), exc)
        return None
    return in_a_room(project, harness, JUDGE_PHASE)


# ── the loop ───────────────────────────────────────────────────────────────────────────────────

@dataclass
class Composed:
    """What the loop ended with. `card` is set when there is a card to show for the yes; `ask` when
    there is not, and the person must be asked something first."""

    draft: CardDraft | None = None
    card: str = ""
    ruling: Ruling | None = None
    #: the card was not judged — no judge, or an answer that could not be read — and the
    #: confirmation must say so
    unjudged: bool = False
    ask: str = ""
    attempts: int = 0
    rubric: str = ""
    #: the card is shown although the judge still blocks it — the person already answered the
    #: judge's question once, and the remaining findings travel with the card for their yes
    disputed: bool = False

    @property
    def ok(self) -> bool:
        return bool(self.card) and self.draft is not None


@dataclass(frozen=True)
class Answered:
    """The person's answer to the question a card was held on, with what the loop had then."""

    question: str
    answer: str
    draft: CardDraft
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class OpenQuestion:
    """A card the loop could not show yet, waiting for the person's answer to one question."""

    request: str
    ask: str
    draft: CardDraft
    findings: tuple[str, ...]
    at: float
    #: which card the question was held for (`_TEMPLATES`), and what the gesture carried beside
    #: it — a defect's cited requirement — so the answer stages the same kind of card
    kind: str = "ticket"
    extra: tuple[tuple[str, object], ...] = ()


#: HOW LONG A HELD QUESTION WAITS — the staged proposal's own TTL
#: (`staging.PROPOSAL_TTL_SECONDS`), because a question is answered on the same clock a proposal
#: is confirmed on; a guard holds the two together. WRITTEN ON THE RECORD as its deadline (#452),
#: so every process ages a question by the deadline it was held with.
QUESTION_TTL_SECONDS = 2 * 60 * 60
#: This process's copy of the questions it held, one per person and conversation, the oldest
#: evicted past the bound. A COPY (#452): the record is the store's (`hold_question`), and the copy
#: is read only where there is no store to ask, or the store missed the hold's write.
_OPEN: BoundedDict[str, OpenQuestion] = BoundedDict(500)

#: How a held question's record is closed: taken by the answer, aged out on read, or replaced by a
#: later hold of this process whose own record did not land. `TOLD` follows `EXPIRED`: the person
#: was told that it ended.
TAKEN, EXPIRED, REPLACED, TOLD = "taken", "expired", "replaced", "told"


def hold_question(key: str, composed: Composed, request: str, *, kind: str = "ticket",
                  extra: dict | None = None, project=None, conversation: str = "") -> None:
    """Keep the card a blocked loop ended with, so the person's next message ANSWERS its question.

    THE ANSWER USED TO START THE WHOLE TURN AGAIN. On the first live card the judge blocked twice
    and asked; the person answered, and that answer was a new message like any other: the product
    role's full answer (143 s, 16 turns exploring the code), a new gesture, and the whole loop from
    the first draft — nine model calls and about ten minutes for one card. The question is held
    here instead, under the person's own key in that conversation, and the answer goes straight to
    one redraft (`compose(answered=...)`).

    IN THE STORE, AS A HOLD — NOT IN THIS PROCESS ALONE, AND NOT AS A STAGED PROPOSAL (#452). It
    was kept in this process on purpose, the cost written as "only the shortcut". Measured, the
    cost was the answer: the worker restarted, the person's "it's the Home screen" arrived as a new
    message, and the role started the card over — the question forgotten in public. A staged entry
    is still the wrong record: it carries buttons on the panel, a place in the product's write
    sequence and an intake transition, and a question is none of those. So it is a `held` row
    (`messages.HELD`) under `waiting.question_token(key)`, carrying the request, the draft, the
    findings and its written deadline, read by whichever process the answer reaches
    (`held_question`). `conversation` is where it was asked, said on the record for the readers
    that list a conversation's waits (`waiting.in_conversation`)."""
    if composed.draft is None:
        return
    _hold(key, OpenQuestion(
        request=request, ask=composed.ask, draft=composed.draft,
        findings=tuple(composed.ruling.findings) if composed.ruling else (),
        at=time.time(), kind=kind, extra=tuple(sorted((extra or {}).items()))),
        project=project, conversation=conversation)


def hold_again(key: str, held: OpenQuestion, *, project=None, conversation: str = "") -> None:
    """A question that ended (`ended_question`), held from now on as it was."""
    _hold(key, replace(held, at=time.time()), project=project, conversation=conversation)


def _hold(key: str, held: OpenQuestion, *, project, conversation: str) -> None:
    _OPEN[key] = held
    if project is None:
        return
    from beeverforge.memory import messages
    from beeverforge.product.waiting import question_token

    # THE ROW'S STAMP IS THE HOLD'S OWN MOMENT, so a copy and its record compare as one hold
    if not messages.hold(getattr(project, "name", "") or "", held.ask,
                         token=question_token(key), channel=conversation or key,
                         payload=_freeze_question(held),
                         expires=_iso(held.at + QUESTION_TTL_SECONDS), now=_iso(held.at)):
        log.warning("the card question held for %s was not written — its answer reaches only "
                    "this process, and a restart reads it as a new message", key)


def held_question(key: str, *, project=None) -> OpenQuestion | None:
    """The question held under `key` — or None when there is none or it is too old. Read, not
    taken: the answer closes it (`close_question`) once its redraft is in hand.

    THE STORE'S RECORD FIRST (#452), so the process the answer reaches — a restarted worker, a
    second one — finds the question another process asked. This process's copy decides only where
    the store cannot (`_from_the_store`). One conversation's turns are taken one at a time
    (`ConversationWorkflow`), so no second process reads the record between this read and the
    write that closes it."""
    local = _OPEN.get(key)
    stored = _from_the_store(key, project, local)
    if stored is not _NOT_ASKED:
        if stored is None:
            _OPEN.pop(key, None)
        return stored
    held = local
    if held is None or time.time() - held.at > QUESTION_TTL_SECONDS:
        _OPEN.pop(key, None)
        return None
    return held


def close_question(key: str, *, project=None) -> None:
    """The question held under `key`, closed: answered, or declined.

    CLOSED WITH THE REDRAFT IN HAND, NOT WHEN IT IS READ (#452). The redraft is a draft and a
    judgement — one to four minutes of model calls — and a worker that dies in them has its turn
    run again on another (`conversation.TURN_RETRY`). A question closed on read was gone for that
    retry, and the person's answer reached it as a new message: the restart this record exists
    for, inside one turn."""
    _OPEN.pop(key, None)
    if project is None:
        return
    from beeverforge.memory import messages
    from beeverforge.product.waiting import question_token

    messages.release(getattr(project, "name", "") or "", token=question_token(key), answer=TAKEN)


def ended_question(key: str, *, project=None) -> tuple[OpenQuestion, bool] | None:
    """The card's question that waited its time with no answer under `key`, and whether the person
    was told: the store's row says it, so a restart loses neither the question nor the draft. None
    for one that was answered or asked again, and past a week (`staging.LAPSED_KEPT_S`)."""
    if project is None:
        return None
    from beeverforge.memory import messages
    from beeverforge.product.staging import LAPSED_KEPT_S
    from beeverforge.product.waiting import question_token

    try:
        row, closed = next(((m, c) for m, c in messages.held(getattr(project, "name", "") or "")
                            if m.token == question_token(key)), (None, None))
    except Exception:  # noqa: BLE001 — the message is a conversation like any other
        log.info("could not read the card questions that ended", exc_info=True)
        return None
    if row is None or closed is None or closed.answer not in (EXPIRED, TOLD):
        return None
    held = _thaw_question(row.payload)
    if held is None or time.time() - held.at > LAPSED_KEPT_S:
        return None
    return held, closed.answer == TOLD


def tell_ended(key: str, *, project=None) -> None:
    """The person was told that the question under `key` ended: it is not said again."""
    from beeverforge.memory import messages
    from beeverforge.product.waiting import question_token

    messages.release(getattr(project, "name", "") or "", token=question_token(key), answer=TOLD)


#: The store had nothing to say about this key, and this process's copy decides.
_NOT_ASKED = object()


def _from_the_store(key: str, project, local: OpenQuestion | None):
    """The held question as the store says it — the question, None, or `_NOT_ASKED` when there is
    no store to ask, it holds nothing under `key`, or `local` was held after its latest record
    (that hold's own write did not land; the older record is closed as `REPLACED`)."""
    if project is None:
        return _NOT_ASKED
    from beeverforge.memory import messages
    from beeverforge.product.waiting import past, question_token, seconds

    name = getattr(project, "name", "") or ""
    token = question_token(key)
    try:
        found = [(m, closed) for m, closed in messages.held(name) if m.token == token]
    except Exception:  # noqa: BLE001 — a store that cannot be read leaves this process's copy
        log.info("could not read the card question held for %s", key, exc_info=True)
        return _NOT_ASKED
    if not found:
        return _NOT_ASKED
    row, closed = found[-1]
    asked_at = seconds(row.ts)
    # the record is stamped with the hold's own moment (`hold_question`), to the microsecond the
    # stamp keeps: a copy more than a millisecond younger is a later hold, never the same one
    if local is not None and (asked_at is None or local.at > asked_at + 0.001):
        if closed is None:
            messages.release(name, token=token, answer=REPLACED)
        return _NOT_ASKED
    if closed is not None:
        # TAKEN OR AGED OUT ELSEWHERE — a copy this process kept is that same question, stale
        return None
    if past(row.expires, time.time()):
        messages.release(name, token=token, answer=EXPIRED)
        return None
    return _thaw_question(row.payload)


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat()


def _freeze_question(held: OpenQuestion) -> str:
    """The held question as JSON another process rebuilds whole (`_thaw_question`)."""
    from dataclasses import asdict

    return json.dumps({"request": held.request, "ask": held.ask, "draft": asdict(held.draft),
                       "findings": list(held.findings), "at": held.at, "kind": held.kind,
                       "extra": [list(pair) for pair in held.extra]},
                      ensure_ascii=False, default=str)


def _thaw_question(payload: str) -> OpenQuestion | None:
    """The held question back, or None — never a half-built one: a redraft from a draft that lost
    its criteria would be the card the person already answered for, worse."""
    from dataclasses import fields

    try:
        raw = json.loads(payload)
        kind = str(raw.get("kind") or "ticket")
        if kind not in _TEMPLATES:
            raise ValueError(f"no card of kind {kind!r}")
        names = {f.name for f in fields(CardDraft)}
        draft = CardDraft(**{k: v for k, v in dict(raw["draft"]).items() if k in names})
        return OpenQuestion(request=str(raw["request"]), ask=str(raw.get("ask") or ""),
                            draft=draft, findings=tuple(str(f) for f in raw.get("findings") or ()),
                            at=float(raw["at"]), kind=kind,
                            extra=tuple((str(k), v) for k, v in raw.get("extra") or ()))
    except Exception:  # noqa: BLE001 — an unreadable record is a question gone, said
        log.warning("could not read a held card question back — its answer is read as a new "
                    "message", exc_info=True)
        return None


#: What the role is told it is writing, by kind — the one sentence that differs (#392).
_ASKED = {
    "ticket": ("The person asked you to open a card on the board, and you agreed. Write that card "
               "now. "),
    "defect": ("The person reported something the product does wrong, and you read it as a broken "
               "promise to register for a fix. Write that defect card now: `description` says what "
               "is happening — what was observed, where, under which conditions, and what should "
               "happen instead — and `done_when` is the behaviour the fix restores. "),
}


#: WHAT A REDRAFT IS WRITTEN FROM (#661), shared with the requirement's drafter (`role.draft`): the
#: draft the person was shown, kept whole except where they changed it. An adjustment drafted from
#: the last message alone dropped everything the adjustment did not repeat.
REPLACING_HEADING = "The draft this replaces, as the person was shown it"
REPLACING_RULE = ("The person's last message adjusts it, or answers it. Write the WHOLE draft the "
                   "conversation has now established: this one, with what they changed applied, "
                   "and everything they did not change kept. Never the adjustment alone. What you "
                   "write must say what your reply to them said it would.")


def draft_prompt(*, conversation: str, request: str, reply: str, intake: str, title: str,
                 template: str, feedback: list[str], kind: str = "ticket",
                 language: str | None = None, replacing: str = "",
                 records_rule: str = "", known: str = "") -> str:
    """What the role is asked when it drafts (or redrafts) a card — in `language` when one is
    named (#429): "the person's language" left the model to infer it, and it inferred it from
    the layout."""
    from beeverforge.product.voice import language_rules

    written_in = (f"Write every field in {language}, the conversation's language — whatever "
                  f"language the layout below or the documents are in — except `source_quote`, "
                  f"which is the person's words as they said them."
                  if language else "Write it in the person's language.")
    rules = language_rules(language) if language else ""
    again = ""
    if feedback:
        again = ("\n\n## Your previous draft was not good enough\n\nChange exactly this, and keep "
                 "what was right:\n" + "\n".join(f"- {f}" for f in feedback))
    return (
        _ASKED[kind]
        + "The card is the ONLY thing the coding agent will read: it never sees this conversation, "
        "so everything the conversation established that an implementer needs must be on the card "
        "— what was observed or asked for, where, under which conditions, what an attached file "
        "showed, which earlier card it relates to and why — and nothing the conversation did not "
        f"establish. {written_in}\n\n"
        + (f"{rules}\n\n" if rules else "")
        + "Rules:\n"
        f"- `title`: at most {TITLE_LIMIT} characters, naming the part of the product and the "
        "problem or wish. Never the request itself.\n"
        "- `description`: your restatement of the work. NEVER the message that asked for the card "
        "(\"cria um card\", \"pode seguir\") — that message is the gesture, not the work.\n"
        "- `done_when`: observable statements a reviewer can check without opening the code, "
        "covering what the conversation said 'fixed' means. Never HOW to build it.\n"
        "- `proves_with`: one entry per `done_when`, in order: HOW THE PERSON SAID it is proven, "
        "and only that. `reading` when they said it is proven by reading (\"proven by reading\", "
        "\"provado por leitura\", \"read it and check\"), `test` when they asked for a test, "
        "`manual-verify` when they said they check it themselves. Said of the whole request, it is "
        "every entry's. Never choose one for them: leave \"\" where they said nothing — the "
        "factory decides those.\n"
        "- `out_of_scope`: only what the conversation excluded; [] otherwise.\n"
        "- `related`: earlier cards or requirements the conversation connected to this one, each "
        "as {\"ref\": \"#N\", \"why\": str}; [] otherwise.\n"
        "- `source_quote`: the person's own words that best describe the problem, copied EXACTLY "
        "from the conversation; \"\" if none describe it.\n"
        "- `questions`: what an implementer needs that the conversation never said"
        + (", and that what the platform knows (below) does not answer" if known else "")
        + ". Do not invent an answer to fill a field — ask.\n"
        "- Nothing private or unrelated to the work from the conversation goes on the card.\n"
        + (f"- {records_rule}\n" if records_rule and not known else "") + "\n"
        + (f"## What the platform knows\n\n{known}\n\n" if known else "") +
        f"## The card's layout (for your orientation; you only fill the fields)\n\n{template}\n"
        f"\n## The conversation (oldest first)\n\n{conversation.strip() or '(no earlier messages)'}"
        + (f"\n\n## What you know about this request so far\n\n{intake.strip()}" if intake else "")
        + f"\n\n## The message that asked for the card\n\n{request.strip()}"
        + (f"\n\n## Your reply to it\n\n{reply.strip()}" if reply else "")
        + (f"\n\n## The title you proposed\n\n{title.strip()}" if title else "")
        + (f"\n\n## {REPLACING_HEADING}\n\n{REPLACING_RULE}\n\n{replacing.strip()}"
           if replacing else "")
        + again
        + "\n\n## Answer\n\nAnswer at once with ONLY a JSON object (no prose, no code fences, "
        "nothing to look up — everything the card is written from is above):\n"
        '{"title": str, "objective": str, "description": str, "done_when": [str], '
        '"proves_with": [str], "out_of_scope": [str], "related": [{"ref": str, "why": str}], '
        '"source_quote": str, "questions": [str]}'
    )


def compose(*, draft: Callable[[str], dict | None], judge: Judge | None, rubric: Rubric,
            template: str, conversation: str, request: str, reply: str = "", intake: str = "",
            title: str = "", project_name: str = "",
            answered: Answered | None = None, kind: str = "ticket",
            language: str | None = None, replacing: str = "", records=None,
            known: str = "") -> Composed:
    """Draft, check and judge one card — at most `ATTEMPTS` drafts — and say what came of it.

    `draft` is the role's JSON call (a prompt in, a dict or None out); `judge` the judge's text
    call, or None when there is none. Neither runs under the product's semaphore: nothing here
    writes (ADR-0051 D8).

    `answered` is the person's answer to the question an earlier run was held on: ONE redraft from
    the draft it held, with the answer and the findings, and — when the judge still blocks — the
    card is shown anyway with what the judge still says (`disputed`). The person was asked once;
    asking again is the loop the answer exists to end, and their yes is still the only write."""
    feedback: list[str] = []
    rounds = ATTEMPTS
    if answered is not None:
        rounds = 1
        feedback = [f"You asked the person: {answered.question or 'what was missing'} — and they "
                    f"answered: {answered.answer.strip()}. Use their answer.",
                    "Your previous draft, to keep what was right and change what the answer "
                    "changes: " + json.dumps(answered.draft.__dict__, ensure_ascii=False),
                    *answered.findings]
    last: Composed = Composed(rubric=f"{rubric.id}@{rubric.version}")
    from beeverforge.product import progress

    for attempt in range(1, rounds + 1):
        # WHAT THE PERSON WAITS THROUGH, SAID WHILE THEY WAIT (#395): the loop is minutes of model
        # calls, and each names itself on the surface that can show it
        progress.stage("card_draft", step=attempt, of=rounds)
        card = CardDraft.from_answer(draft(draft_prompt(
            conversation=conversation, request=request, reply=reply, intake=intake, title=title,
            template=template, feedback=feedback, kind=kind, language=language,
            replacing=replacing,
            records_rule=records.rule() if records is not None else "", known=known)))
        if card is None:
            log.info("[%s] the card draft could not be read (attempt %s)", project_name, attempt)
            feedback = ["your answer was not the JSON object asked for"]
            continue
        body = render(card, template, language=language)
        last = Composed(draft=card, attempts=attempt, rubric=f"{rubric.id}@{rubric.version}")
        problems = floor(card, body, request=request, conversation=conversation,
                         language=language, records=records)
        if problems:
            log_verdict(project_name, attempt, rubric, floor=problems)
            feedback = problems
            continue
        if judge is None:
            return Composed(draft=card, card=body, unjudged=True, attempts=attempt,
                            rubric=last.rubric)
        progress.stage("card_review", step=attempt, of=rounds)
        said = ruling(judge(judge_prompt(
            rubric, conversation=conversation, request=request, card=f"# {card.title}\n\n{body}",
            reply=reply, answer=answered.answer if answered is not None else "",
            language=language, names_a_check=False, known=known)), rubric)
        if said is None:
            log.warning("BEEVERFORGE_CARD_JUDGE_UNREADABLE project=%s attempt=%s — the card is "
                        "shown unjudged", project_name, attempt)
            return Composed(draft=card, card=body, unjudged=True, attempts=attempt,
                            rubric=last.rubric)
        log_verdict(project_name, attempt, rubric, said=said)
        if said.passed:
            return Composed(draft=card, card=body, ruling=said, attempts=attempt,
                            rubric=last.rubric)
        last.ruling = said
        feedback = list(said.findings) or list(said.because)
    if (answered is not None and last.draft is not None and last.ruling is not None
            and not last.ruling.passed):
        return Composed(draft=last.draft, ruling=last.ruling,
                        card=render(last.draft, template, language=language),
                        attempts=last.attempts, rubric=last.rubric, disputed=True)
    _drafts_spent(project_name)
    # TWO FAILURES FILE NOTHING. What is missing now is something only the person knows, and the
    # judge said which question gets it; the draft's own questions are the second source.
    ask = ""
    if last.ruling is not None and last.ruling.ask:
        ask = last.ruling.ask
    elif last.draft is not None and last.draft.questions:
        ask = " ".join(last.draft.questions[:2])
    last.ask = ask
    return last


def log_verdict(project_name: str, attempt: int, rubric: Rubric, *, said: Ruling | None = None,
                floor: list[str] | None = None) -> None:
    _record_verdict(project_name, attempt, rubric, said=said, floor=floor)
    _say_verdict(project_name, attempt, rubric, said=said, floor=floor)


#: HOW LONG A BREAKDOWN MAY SPEND CHECKING ITS CARDS (review of #390). Each card of a requirement
#: costs up to three model calls here (judge, redraft, judge — about 100 to 234 s measured live),
#: and the breakdown's activity has one attempt, because a retry after a partial success would
#: file the same work twice. So the breakdown stops starting new cards past this budget and says
#: which fronts it did not reach, instead of dying at its timeout with cards on the board that
#: nothing reports. The activity's own timeout (`ProductBreakdownWorkflow`) sits above it.
#: NOT A SETTING: a requirement with more cards than fit in it is gone on with by the next round
#: (`ProductBreakdownWorkflow`), so what it bounds is one activity, never the requirement.
BREAKDOWN_BUDGET_SECONDS = 45 * 60
#: How long one of them may take, with room over the longest measured (234 s): what a breakdown in a
#: person's turn keeps back, so that the card it starts last is filed inside the turn.
A_CARD_SECONDS = 4 * 60


#: What the judge is told when the card executes a requirement instead of a conversation (#392).
REQUIREMENT_NOTE = (
    "HERE THE SOURCE IS NOT A CONVERSATION: it is the accepted requirement below, and the card "
    "executes one front of it. Read \"the conversation\" as that requirement and \"the message "
    "that asked for the card\" as the instruction to break it into cards. A card that promises "
    "less than its front of the requirement lost something; one that promises more invented it.")


#: Why a breakdown's card was held when its judge could not be read — said to the person who asked
#: for the breakdown, in the project's language (#535).
_JUDGE_UNREAD = {"pt-BR": "a revisão automática não respondeu",
                 "en": "the automatic review did not answer"}


def _pick(catalogue: dict[str, str], language: str | None) -> str:
    from beeverforge.product.voice import _pick as pick

    return pick(catalogue, language)


#: The line that names a card filed with a wait its writer could not say as a card.
WAIT_UNREAD = "BEEVERFORGE_CARD_WAIT_NAMES_NO_CARD"


@dataclass(frozen=True)
class Front:
    """One card of a breakdown, as the writer of another is shown it: its title, its place in the
    breakdown's list (1 the first; 0 for a card of the requirement filed before this breakdown),
    its card on the board once it has one, and whether it is the card being written."""

    title: str
    position: int = 0
    ref: str = ""
    own: bool = False


def _what_it_can_wait_for(fronts: list[Front] | None) -> str:
    """THE CARDS A CARD'S WRITER MUST BE ABLE TO NAME, and how. A card written again was shown
    itself and the requirement, asked for the cards it waits for, and answered "card 3 — the list":
    a position of a list it could not see, which no reader of the board can find."""
    def line(f: Front) -> str:
        where = "this card" if f.own else f"on the board as {f.ref}" if f.ref else "not filed yet"
        return f"{f.position}. “{f.title}” — {where}" if f.position else f"- {f.ref} “{f.title}”"

    said = ("## What this card waits for\n\n`depends_on` lists cards of the board, each by its "
            "number alone (\"#12\"), one entry per card: never a title, a position, a range or a "
            "sentence.")
    if not fronts:
        return said
    listed = [line(f) for f in fronts if f.position]
    before = [line(f) for f in fronts if not f.position]
    return (said + " A card of THIS BREAKDOWN goes in `builds_on`, by its position below ([3]), "
            "filed or not: it is filed before this one, and its number is written for you.\n\n"
            "The cards of this breakdown:\n" + "\n".join(listed)
            + ("\n\nCards of the same requirement already on the board:\n" + "\n".join(before)
               if before else ""))


def _waits_read(fields: dict, keys, board: dict | None = None) -> tuple[dict, list[str]]:
    """`fields` with each wait that names a card read as that card (`refs.card_named`), and the ones
    that name none — as written, still in the list, so whoever files the card keeps them.

    A CRITERION THAT NEEDS A CARD MAKES THE CARD WAIT FOR IT. A writer said `card:#12` of a
    criterion and left #12 out of `depends_on`, and the card was refused for contradicting itself,
    twice over, until the breakdown ended without it. What the criterion says is the stronger
    half: the delivery of a card of this board (`board`) is needed, so the card waits for it. A
    card the board does not hold is not added: the writer is told, as before."""
    from beeverforge.contracts.refs import board_key, read_entries, ref_label
    from beeverforge.product.contract import read_reference

    if not isinstance(fields.get("depends_on"), list):
        return fields, []
    named, unread = read_entries(fields["depends_on"], keys)
    here = {str(n): "here" for n in board or ()}
    have = {str(n).strip().lstrip("#").casefold() for n in named}
    needed = [board_key(here, ref.target) for needs in fields.get("needs") or ()
              if isinstance(needs, (list, tuple))
              for ref in map(read_reference, needs) if ref.scheme == "card"]
    added = [ref_label(n) for n in dict.fromkeys(needed) if n and n.casefold() not in have]
    if added:
        log.info("BEEVERFORGE_CARD_WAITS_FOR_WHAT_IT_NEEDS “%s” — a criterion needs %s, which its "
                 "writer left out of what the card waits for: it waits for it",
                 str(fields.get("title") or "")[:80], ", ".join(added))
    return {**fields, "depends_on": [*named, *added, *unread]}, unread


def _names_no_card(entry: str) -> str:
    """A wait that names no card, as its writer is told it — never a person."""
    return (f"`depends_on` says “{entry}”, which names no card: write the card it means, by its "
            f"number on the board in `depends_on` or by its position in `builds_on`, or leave it "
            f"out if this card waits for none")


def _written_again(fields: dict, again: dict, fronts: list[Front] | None,
                   unread: list[str]) -> dict:
    """`fields` with what the writer's next draft says, EACH FIELD READ AS THE FIRST DRAFT'S WAS
    (`IssueDraft`), never raw: what the card waits for, what it builds on and how each criterion is
    proven. No answer about the waits never loses the ones that name no card (`unread`): they stay
    for whoever can say which they mean."""
    from beeverforge.product.role import IssueDraft, positions_of_others

    out = {**fields, **{k: again[k] for k in
                        ("title", "objective", "acceptance_criteria", "out_of_scope",
                         "proves_with", "depends_on", "needs", "deliverable_path") if k in again}}
    for key, read in (("depends_on", IssueDraft._cards_as_text),
                      ("proves_with", IssueDraft._entries_as_text)):
        if key in again:
            out[key] = read(out[key])
    if unread and out.get("depends_on") is None:
        out["depends_on"] = fields["depends_on"]
    listed = [f for f in fronts or () if f.position]
    if isinstance(again.get("builds_on"), list) and listed:
        # A SHAPE THAT IS NO LIST IS NO ANSWER, and what the first draft builds on stands
        own = next((f.position for f in listed if f.own), 0)
        out["builds_on"] = positions_of_others(IssueDraft._positions(again["builds_on"]), own,
                                               len(listed))
    return out


def vet_issue(fields: dict, *, body_of: Callable[[dict], str], source: str, rubric: Rubric,
              judge: Judge | None, redraft: Callable[[str], dict | None] | None,
              project_name: str = "", language: str | None = None,
              gates: list[str] | None = None,
              board: dict | None = None,
              product_reach: Callable[[str], bool] | None = None,
              requirement: str | None = None, records=None,
              fronts: list[Front] | None = None, reach=None) -> tuple[dict | None, str]:
    """One card of a requirement's breakdown, checked by the floor and the judge before it is
    filed — `(fields, "")` to file (possibly redrafted once), `(None, why)` to refuse (#392).

    THE THIRD PEN. A requested card and a defect go through `compose`; the cards a requirement is
    broken into were written straight to the board, with nothing between the role's first answer and
    the tracker. `fields` is the issue as the role drafted it (title, objective,
    acceptance_criteria, out_of_scope); `body_of` renders the body the tracker will receive, so the
    floor's pickup-gate check reads exactly that. No person is in this loop, so a card the judge
    still blocks after its redraft (a title only too long: after `TITLE_REDRAFTS` rewrites) is
    NOT filed: the breakdown says which front and why.

    `fronts` is the breakdown the card is one of (`Front`), which its writer is shown on every
    rewrite: what it waits for is then a number or a position, never a sentence.

    `reach` is what the builder will have (`runtime/builders_reach.py`), which the floor judges the
    code with (`floor`).

    A WAIT THAT NAMES NO CARD GOES BACK TO THE WRITER ONCE, with whatever else is sent back or, when
    nothing else is, alone — for the waits only: the text the review passed is not written again.
    IT NEVER REFUSES THE CARD. A refusal drops reviewed work from the board and asks for the whole
    breakdown again, over a fact the board answers better later, when every card of the breakdown
    has its number; and the person who asked could mend nothing of it (`the_requesters`). Still
    there, it stays in `depends_on`, and the card is filed undecided with it kept apart
    (`authoring.issue_body`), for the Tech Lead to settle before the card starts."""
    from beeverforge.contracts.refs import project_keys

    ask = "Break the requirement into cards; this card executes one front of it."
    feedback: list[str] = []
    keys = project_keys(board or ())
    sent_back = False
    cut = False

    def found_in(fields: dict) -> tuple[CardDraft, str, list[str]]:
        """The card of `fields`, its body, and what the floor says of them."""
        card = CardDraft(title=str(fields.get("title") or "").strip(),
                         objective=str(fields.get("objective") or "").strip(),
                         done_when=[str(c) for c in fields.get("acceptance_criteria") or []],
                         out_of_scope=[str(c) for c in fields.get("out_of_scope") or []])
        body = body_of(fields)
        return card, body, floor(card, body, request=ask, conversation=source, described=False,
                                 ready=True, gates=gates, board=board, product_reach=product_reach,
                                 requirement=requirement, records=records,
                                 deliverable_path=str(fields.get("deliverable_path") or ""),
                                 reach=reach,
                                 waits=bool(fields.get("builds_on") or fields.get("depends_on")))

    def accepted(fields: dict, unread: list[str]) -> tuple[dict, str]:
        """`fields`, whose text passed, to file — its waits asked of the writer first when some name
        no card and nobody asked yet. An answer the floor refuses is not taken: the card that
        passed stands, with those words."""
        if unread and not sent_back and redraft is not None:
            again = redraft(
                "This card of the requirement below is accepted as it is written. One thing is "
                "left: what it waits for. Answer ONLY that.\n\n## What to change\n\n"
                + "\n".join(f"- {_names_no_card(e)}" for e in unread)
                + f"\n\n{_what_it_can_wait_for(fronts)}"
                f"\n\n## The card\n\n{json.dumps(fields, ensure_ascii=False)}"
                f"\n\n## The requirement\n\n{source.strip()}\n\n## Answer\n\nAnswer at once with "
                "ONLY a JSON object (no prose, no code fences): {\"depends_on\": [str], "
                "\"builds_on\": [int]}")
            if isinstance(again, dict):
                waits = {k: again[k] for k in ("depends_on", "builds_on") if k in again}
                settled, still = _waits_read(_written_again(fields, waits, fronts, unread), keys,
                                             board)
                if not found_in(settled)[2]:
                    fields, unread = settled, still
        if unread:
            log.warning("%s project=%s “%s” waits for %s — its writer could not say which card: it "
                        "is filed undecided, with those words kept on it", WAIT_UNREAD,
                        project_name, str(fields.get("title") or "")[:80],
                        "; ".join(f"“{e[:80]}”" for e in unread))
        return fields, ""

    for attempt in range(1, TITLE_REDRAFTS + 3):
        fields, unread = _waits_read(fields, keys, board)
        card, body, problems = found_in(fields)
        said = None
        if problems:
            log_verdict(project_name, attempt, rubric, floor=problems)
            feedback = problems
        elif judge is None:
            return accepted(fields, unread)
        else:
            said = without_title_length(
                ruling(judge(judge_prompt(
                    rubric, conversation=source, request=ask,
                    # THE JUDGE READS THE WHOLE TITLE: the short one is only the board's label
                    card=f"# {fields.get('title_whole') or card.title}\n\n{body}",
                    source_note=REQUIREMENT_NOTE, language=language,
                    known=records.rule() if records is not None else "")), rubric), project_name)
            if said is None:
                # UNREAD IS NOT FILED (review of #390). The requested card and the defect show an
                # unjudged card to a person before the yes; here nobody is in the loop, so a judge
                # that could not be read must not become a write on the client's board. The cost
                # is stated: a judge that cannot answer holds the breakdown's cards back, and the
                # breakdown says which and why — the direction an unknown must fail in.
                log.warning("BEEVERFORGE_CARD_JUDGE_UNREADABLE project=%s attempt=%s — the "
                            "requirement's card is NOT filed", project_name, attempt)
                return None, _pick(_JUDGE_UNREAD, language)
            log_verdict(project_name, attempt, rubric, said=said)
            if said.passed:
                return accepted(fields, unread)
            feedback = list(said.findings) or list(said.because)
        only_length = bool(problems) and all(
            isinstance(f, Problem) and f.kind == "title_too_long" for f in feedback)
        exhausted = attempt >= (TITLE_REDRAFTS + 1 if only_length else ATTEMPTS) or redraft is None
        # THE LENGTH OF A TITLE IS NEVER A REASON TO REFUSE A CARD, whatever else is wrong with it:
        # the card is refused for those other problems alone, and says only those
        over_the_limit = bool(problems) and any(
            f.kind == "title_too_long" for f in feedback if isinstance(f, Problem))
        if exhausted and over_the_limit and not cut:
            # A TITLE THE WRITER COULD NOT MAKE FIT NEVER STOPS A CARD: it is cut at a word, the
            # whole one goes at the top of the card, and the card is judged as it will be filed
            cut, fields = True, _title_shortened(fields, project_name)
            continue
        if exhausted:
            break
        sent_back = sent_back or bool(unread)
        again = redraft(
            "Rewrite this ONE card of the requirement below so it can be filed. Change exactly "
            "what is listed, keep what was right, and never promise more than the requirement.\n\n"
            "## What to change\n\n"
            + "\n".join(f"- {f}" for f in [*feedback, *(_names_no_card(e) for e in unread)])
            + f"\n\n{_what_it_can_wait_for(fronts)}"
            + f"\n\n## The card as drafted\n\n{json.dumps(fields, ensure_ascii=False)}"
            f"\n\n## The requirement\n\n{source.strip()}\n\n## Answer\n\nAnswer at once with "
            "ONLY a JSON object (no prose, no code fences): {\"title\": str, \"objective\": str, "
            "\"acceptance_criteria\": [str], \"out_of_scope\": [str], \"proves_with\": [str], "
            "\"depends_on\": [str], \"builds_on\": [int], \"needs\": [[str]], "
            "\"deliverable_path\": str}")
        if not isinstance(again, dict):
            # the same input would reach the same verdict: a judge call spent for nothing
            if over_the_limit and not cut:
                cut, fields = True, _title_shortened(fields, project_name)
                continue
            break
        fields = _written_again(fields, again, fronts, unread)
    _drafts_spent(project_name)
    return None, _refused_why(feedback, said, language)


def _drafts_spent(project_name: str) -> None:
    """A card given up after its `ATTEMPTS` drafts, counted: whoever waits for it is told by whom it
    is written next, or asked what is missing."""
    limits.reached("card.drafts", project_name, shown=0,
                   said=f"no draft of a card passed its review in {ATTEMPTS}")


def _refused_why(feedback: list[str], said: Ruling | None, language: str | None) -> str:
    """Why `vet_issue` refused, as a person is told it — and, when the last draft's floor said its
    title is over `TITLE_LIMIT`, a `Problem` of kind `title_too_long` carrying the length, the limit
    and that draft's title WHOLE (#476), so the breakdown names the front and the cause instead of
    a generic "did not pass the review". The text is the same sentence either way. Only when the
    length is ALL the floor found: with other gaps beside it, the plain refusal names every gap,
    never only "ask for a shorter title" (review of #476).

    A RULING THAT DECIDES AN OPEN QUESTION (#487) — the rubric's `decides_open_question`, with the
    judge's one question — is a `Problem` of kind `open_question` carrying the question and the
    answer the judge proposes, so the breakdown asks it in the same message."""
    why = "; ".join(review_said(feedback, said, language))
    asked = _open_question(why, said)
    return asked if asked is not None else _over_the_limit(why, feedback)


def the_requesters(why) -> bool:
    """WHO MENDS A CARD OF A REQUIREMENT THAT `vet_issue` REFUSED: True when only the requester
    can — the card decides what the requirement itself leaves open (`OPEN_QUESTION`), and the one
    question is theirs to answer. False for every other refusal, which the card's WRITER mends by
    writing it again: a criterion that names no proof, a title still over the limit after its
    rewrites, a reference that does not resolve, any other finding of the floor or the judge, a
    judge that could not be read. A person was handed those as theirs ("its proof: 1 “c”"), and
    could do nothing with them."""
    return isinstance(why, Problem) and why.kind == "open_question"


def _open_question(why: str, said: Ruling | None) -> Problem | None:
    """The refusal as an open question to ask (#487), or None when the ruling is not one."""
    if said is None or OPEN_QUESTION not in said.critical or not said.ask:
        return None
    return Problem(why, "open_question", question=said.ask, proposed=said.proposed)


def _over_the_limit(why: str, feedback: list[str]) -> str:
    """The refusal as a title over the limit (#476), or `why` as it is."""
    [over] = feedback if len(feedback) == 1 else [None]
    if not (isinstance(over, Problem) and over.kind == "title_too_long"):
        return why
    return Problem(why, "title_too_long", **over.fields)


def _record_verdict(project_name: str, attempt: int, rubric: Rubric, *,
                    said: Ruling | None = None, floor: list[str] | None = None) -> None:
    """THE VERDICT AS A ROW, BESIDE THE CALL'S COST. The log line alone was the calibration record,
    and on the first deployment that ran it the worker logged warnings only: two verdicts that
    blocked a card left nothing anybody could read back. A row in the metrics store is kept
    whatever the log level, and it is where the draft's and the judge's costs already are.
    Best-effort, like every row there."""
    try:
        from beeverforge.observability.metrics import MetricRecord
        from beeverforge.observability.registry import deployment_metrics_sink

        extra: dict = {"rubric": f"{rubric.id}@{rubric.version}", "source": rubric.source,
                       "attempt": attempt}
        if said is None:
            extra.update(verdict="floor", problems=list(floor or []))
        else:
            extra.update(verdict="pass" if said.passed else "block", average=said.average,
                         scores=dict(said.scores), critical=list(said.critical),
                         because=list(said.because), findings=list(said.findings),
                         ask=said.ask)
        deployment_metrics_sink().record(MetricRecord(
            project=project_name, ticket="_product_card_verdict_",
            ts=datetime.now(UTC).isoformat(), kind="card_verdict", role="product_card_verdict",
            extra=extra))
    except Exception as exc:  # noqa: BLE001
        log.warning("could not record the card verdict (%s)", exc)


def _say_verdict(project_name: str, attempt: int, rubric: Rubric, *, said: Ruling | None = None,
                 floor: list[str] | None = None) -> None:
    """ONE LINE PER VERDICT, with everything needed to recompute it — the calibration record. A
    rubric whose verdicts cannot be read back against the conversations they judged cannot be
    tuned; it can only be argued about."""
    if said is None:
        log.info("BEEVERFORGE_CARD_JUDGED project=%s attempt=%s rubric=%s@%s source=%s "
                 "verdict=floor problems=%s", project_name, attempt, rubric.id, rubric.version,
                 rubric.source, json.dumps(floor or [], ensure_ascii=False))
        return
    log.info("BEEVERFORGE_CARD_JUDGED project=%s attempt=%s rubric=%s@%s source=%s verdict=%s "
             "average=%s scores=%s critical=%s", project_name, attempt, rubric.id, rubric.version,
             rubric.source, "pass" if said.passed else "block", said.average,
             json.dumps(said.scores), ",".join(said.critical) or "-")
