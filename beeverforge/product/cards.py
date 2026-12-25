"""The checks a card the platform writes passes before it is filed (#383).

THE CARD IS THE ONLY THING THE CODING AGENT READS. The role is a session with tools (ADR-0061) and
writes the card's words itself; what is here decides whether they are filed: the floor (`floor`),
deterministic checks of a title within `TITLE_LIMIT`, something that says when it is done, and the
pickup gate's own verdict on the rendered body (`spec_verdict`).
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from beeverforge.contracts.labels import label_key, labels_of
from beeverforge.memory import in_memory
from beeverforge.product import readiness
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger(__name__)

#: THE BOUND ON A CARD'S TITLE, told to the role and checked before anything is staged. It used to
#: be a blind `[:80]` applied twice (the gesture and `file_ticket`), so a title the person had
#: confirmed reached the board cut mid-word. Nothing slices it now: a longer title is a floor
#: problem and the draft is asked again.
TITLE_LIMIT = 80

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


#: How many times the role writes a card again with what the floor found — said to whoever is told
#: a card could not be written.
ATTEMPTS = 2

#: WHO WRITES THE CARDS OF A REQUIREMENT'S BREAKDOWN (ADR-0054, amended 2026-12-09): the tech-lead
#: by default, the product role when the project says `cards: {author: product}`.
AUTHOR_TECHLEAD = "techlead"
AUTHOR_PRODUCT = "product"


def author_of(project) -> str:
    """Who writes the cards of `project`'s requirements: `AUTHOR_TECHLEAD` unless its registry row
    says `cards.author: product`. A row with no `cards` (an older one, a double) is the default."""
    said = getattr(getattr(project, "cards", None), "author", AUTHOR_TECHLEAD)
    return AUTHOR_PRODUCT if said == AUTHOR_PRODUCT else AUTHOR_TECHLEAD

#: The axis of a call that reads what the role did not write (a summary, a scoring).
JUDGE_ROLE = "reviewer"

#: The two kinds of card the role writes: one a person asked for, and a defect — reality
#: disagreeing with a promise.
_KINDS = ("ticket", "defect")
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

# ── the floor ──────────────────────────────────────────────────────────────────────────────────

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


def floor(draft: CardDraft, body: str, *, request: str, conversation: str,
          described: bool = True, language: str | None = None, ready: bool = False,
          gates: list[str] | None = None, board: dict | None = None,
          product_reach: Callable[[str], bool] | None = None,
          requirement: str | None = None, records=None,
          deliverable_path: str = "", reach=None, waits: bool = False) -> list[str]:
    """What is wrong with `draft`, read with no model: `[]` when nothing is.

    `records` IS WHERE THE PROJECT KEEPS ITS DESIGN RECORDS (`design_records.Home`): a draft that
    puts one elsewhere is sent back here, with the right place, before a person reads it.

    Written for the role that wrote the draft to read, so each problem says what to change.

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
        # echo — the instruction to break the requirement down is ours.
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


# ── a call in a room of its own ────────────────────────────────────────────────────────────────

def in_a_room(project, harness, phase: str) -> Judge:
    """`harness.ask` as a prompt in and the text out, in an empty directory of its own, metered as
    `phase` and refused under the product's semaphore. For a call whose prompt carries all it
    needs: with a checkout to open, a model explores it.

    None WHEN THE HARNESS GAVE NO ANSWER, AND THE LOG SAYS WHY (#462): the callers read None as
    "could not tell", and a harness that was refused or crashed left no trace of it."""
    from beeverforge.adapters.agent.base import final_text
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.registry import judging_worktree
    from beeverforge.product.model import scrub_credentials
    from beeverforge.product.role import meter
    from beeverforge.product.semaphore import refuse_a_model_here

    def ask(prompt: str) -> str | None:
        from beeverforge.product import stop, streaming

        refuse_a_model_here(phase)
        # A STOPPED TURN ASKS NOTHING MORE, its run is one the turn's stop can kill, and nothing
        # is read of a run that ended as the person pressed Stop (#1016): what the role's one
        # `_ask` does, done here because these two calls do not pass it
        stop.checkpoint()
        with in_memory.scratch("beeverforge-card-") as room:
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
        if getattr(res, "ok", False):
            return final_text(res)
        # SCRUBBED, THEN CUT: a harness's words may echo a credential. A refused harness can leave
        # only the kind of its refusal (`auth`, `rate_limit`) and no words
        words = scrub_credentials(str(getattr(res, "summary", "") or "").strip())[:400]
        why = ": ".join(w for w in (getattr(res, "pause_reason", None), words) if w)
        log.warning("BEEVERFORGE_MODEL_CALL_FAILED project=%s phase=%s — %s",
                    getattr(project, "name", "?"), phase, why or "no cause declared")
        return None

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
            log.info("the answer was not JSON (%s) — read as none", exc)
            return None
        return parsed if isinstance(parsed, dict) else None

    return call


# ── the loop ───────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class OpenQuestion:
    """A card the loop could not show yet, waiting for the person's answer to one question."""

    request: str
    ask: str
    draft: CardDraft
    findings: tuple[str, ...]
    at: float
    #: which card the question was held for (`_KINDS`), and what the gesture carried beside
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

    CLOSED WITH THE REDRAFT IN HAND, NOT WHEN IT IS READ (#452). The redraft is minutes of
    model calls, and a worker that dies in them has its turn run again on another
    (`conversation.TURN_RETRY`). A question closed on read was gone for that retry, and the
    person's answer reached it as a new message: the restart this record exists for, inside one
    turn."""
    _OPEN.pop(key, None)
    if project is None:
        return
    from beeverforge.memory import messages
    from beeverforge.product.waiting import question_token

    messages.release(getattr(project, "name", "") or "", token=question_token(key), answer=TAKEN)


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


def _thaw_question(payload: str) -> OpenQuestion | None:
    """The held question back, or None — never a half-built one: a redraft from a draft that lost
    its criteria would be the card the person already answered for, worse."""
    from dataclasses import fields

    try:
        raw = json.loads(payload)
        kind = str(raw.get("kind") or "ticket")
        if kind not in _KINDS:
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
