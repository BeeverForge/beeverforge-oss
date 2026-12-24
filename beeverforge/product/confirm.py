"""What a confirmation DOES — the executor behind every "yes", wherever the yes arrives from.

MOVED OUT OF THE SLACK PACKAGE (#105). It was never Slack-specific: it reads a staged entry, asks
`may_act`, pops by compare-and-swap and calls the product module, composing the reply from
`product/voice.py`. Its home in `runtime/slack/product_channel.py` was an accident of what was
written first — and it was the last thing keeping that file an implementation rather than a
mapping, because `answer_staged` (the panel's gate) had to reach into a vendor package to run it.

THE PREAMBLE IS INSIDE, NOT IN THE CALLER, and that is the whole design of this module. Every one
of the eight typed branches used to open with the identical four lines:

    if not may_act(project, user):      → the refusal, said out loud
    entry = _consume()                  → compare-and-swap, not a pop by key
    if entry is None:                   → somebody else answered first
        return _someone_beat_us()

Only the body differed. Leaving those four in the caller would mean re-writing them in every new
transport — and the second line is not boilerplate: `consume` is a COMPARE-AND-SWAP on the staged
object's identity plus the fingerprint the button was posted for, because a proposal staged while
the receipt or the judge was in flight made a "yes" that had been shown approve something else.
That window is closed here, once, for everybody.

THREE CALLERS, ONE IMPLEMENTATION (ADR-0039):

    the typed "sim"   →  `product_channel._handle`, whose confirm section is now one call
    a click / the panel →  `answer_staged`, which no longer routes through the Slack `handle`
    any other surface →  the `product_answer` row, the pair of `product_pending`

`may_act` is asked here even though `answer_staged` asked it one frame up. The duplication is
deliberate: the gate needs the OUTCOME NAME (`unauthorized`, which the panel maps to a 403), and
this needs the client's sentence — and a transport that forgets the first must still be refused.
"""

from __future__ import annotations

import logging
import re
import uuid

log = logging.getLogger("beeverforge.product.confirm")


#: WHAT THIS MODULE SAYS IN ITS OWN WORDS, per language (#429) — the replies after a yes that no
#: voice function composes: the requirement's breakdown, and the queue and the order when nothing
#: landed. They were Portuguese under English frames. `one` and `many` are the two numbers a count
#: agrees with.
_SAID = {
    "pt-BR": {
        "not_queued": "não consegui colocar na fila.",
        "not_queued_some": "\n\n{n} não entraram: ",
        "not_ordered": "não consegui gravar a ordem.",
        "not_ordered_some": "\n\n{n} não entraram na ordem: ",
        "no_breakdown": "Ainda não consegui transformar isso em frentes de trabalho",
        "no_breakdown_now": " agora",
        "agreement_holds": (". O acordo está registrado do mesmo jeito — é só me pedir para "
                            "quebrar em tarefas que eu tento de novo."),
        "no_task": ("Não consegui tirar nenhuma tarefa do requisito {number}. Me diga o que ele "
                    "deveria produzir na prática e eu tento de novo."),
        "task": ("tarefa", "tarefas"),
        "became": "O requisito {number} virou {count} {noun}{tail}.",
        "already_split": ("O requisito {number} já estava dividido em {count} {noun}{tail} — "
                          "não criei nada novo e não mudei nada de lugar."),
        "it_is": ("Está", "Estão"), "is": ("está", "estão"),
        "in_backlog": ("\n\n{where} na coluna {backlog} — começar a trabalhar {them} continua "
                       "sendo decisão de uma pessoa."),
        "them": ("nela", "nelas"),
        "existed": ("\n\n{refs} já {existed} de antes — não criei de novo, e {stays} onde "
                    "{was}."),
        "existed_words": (("existia", "existiam"), ("continua", "continuam"),
                          ("estava", "estavam")),
        "about": "\n\nSobre {refs}:",
        "not_registered_some": "\n\n{n} não deu para registrar: ",
    },
    "en": {
        "not_queued": "I could not put it in the queue.",
        "not_queued_some": "\n\n{n} did not go in: ",
        "not_ordered": "I could not save the order.",
        "not_ordered_some": "\n\n{n} did not go into the order: ",
        "no_breakdown": "I could not turn this into streams of work yet",
        "no_breakdown_now": "",
        "agreement_holds": (". The agreement is recorded all the same — just ask me to break it "
                            "into tasks and I will try again."),
        "no_task": ("I could not get any task out of requirement {number}. Tell me what it should "
                    "produce in practice and I will try again."),
        "task": ("task", "tasks"),
        "became": "Requirement {number} became {count} {noun}{tail}.",
        "already_split": ("Requirement {number} was already split into {count} {noun}{tail} "
                          "— I created nothing new and moved nothing."),
        "it_is": ("It is", "They are"), "is": ("is", "are"),
        "in_backlog": ("\n\n{where} in the {backlog} — starting work on {them} is still a "
                       "person's decision."),
        "them": ("it", "them"),
        "existed": ("\n\n{refs} already {existed} — I did not create {it} again, and {stays} "
                    "where {was}."),
        "existed_words": (("existed", "existed"), ("it stays", "they stay"),
                          ("it was", "they were")),
        "about": "\n\nAbout {refs}:",
        "not_registered_some": "\n\n{n} could not be registered: ",
    },
}


def _said(lang) -> dict:
    # the conversation's language, resolved by its variant in `_pick` (#491): `pt` reads pt-BR
    from beeverforge.product.voice import _pick

    return _pick(_SAID, lang)


# ── the sanitising boundary ──────────────────────────────────────────────────────────────────────

def _client_detail(detail: str, lang, *, project=None, refused: bool = False) -> str:
    """A failure detail the client may read, with the raw diagnosis sent to the log instead.

    `refused` IS THE OUTCOME'S TO SAY — the module's word (`_why`), the Tech Lead's answer
    (`queueing.Outcome.refused`) — never read off the words: a card held for a question that named
    a file was told as "the problem is on my side". A refusal's reason is read
    (`client_safe_refusal`).

    `WriteResult.detail` is written for whoever reads it, and BOTH the team's log and the client's
    channel read it — so git stderr, a branch name or a file path went straight into a business
    conversation. Sanitised at the boundary rather than at every raise site: there are a dozen of
    those and one of this.
    """
    from beeverforge.product.voice import client_safe_detail, client_safe_refusal

    safe, raw = (client_safe_refusal if refused else client_safe_detail)(detail, language=lang)
    if raw:
        log.warning("[%s] a write %s with a detail the client must not read: %s",
                    getattr(project, "name", "?"), "was refused" if refused else "failed",
                    raw[:400])
    return safe


def _why(result, lang, *, project=None, detail: str | None = None) -> str:
    """Why `result` — a write that did not happen — did not, as the client reads it: the reason of a
    refusal (`WriteResult.refusal`), or a failure's sentence."""
    said = getattr(result, "detail", "") if detail is None else detail
    if getattr(result, "stale", False):
        return said     # …the platform's own sentences about the text they asked for, whole
    return _client_detail(said or "", lang, project=project,
                          refused=bool(getattr(result, "refusal", "")))


#: A success detail that MEASURES what was written — "3 critérios" — rather than reporting what was
#: not. A count and the thing counted, and nothing else: a sentence about a failed second write
#: never has that shape, so what this recognises is safe to leave unsaid. Its holes cost an extra
#: honest fragment at the end of a reply; the opposite rule's holes cost a swallowed truth, and
#: this surface has already told a client "escrevi nos dois" about a note that did not exist.
_A_MEASURE = re.compile(r"\d+\s+\S+")


def _unfinished(result) -> str:
    """What a SUCCESSFUL write did NOT do, in the module's own words — "" when it did all of it.

    ONE READING FOR EVERY SUCCESS BRANCH, because `WriteResult.detail` carries three different
    meanings on `ok` and each branch was left to guess which it had. `close` guessed by testing the
    detail for emptiness (right, for the one method whose happy path leaves it empty), `defect`
    said everything (so "já registrei esse problema antes" was appended to a headline that already
    led with it), and `align` said nothing (so "não consegui deixar escrito nele que o texto
    anterior foi substituído" was computed, logged for us, and never reached the person it was
    written for — under a sentence claiming the note was left).

    The two meanings that are NOT a residue are recognisable without reading Portuguese: `existed`
    is the module saying the thing was already there, and the reply that carries `existed` leads
    with that fact itself; a measure is the module counting what it wrote. Both are ruled out
    here, once, and everything else is something the client has not been told.

    The two never overlap in the module: an `existed` result returns before the second write that
    could fail, so nothing is dropped by ruling it out.
    """
    detail = (getattr(result, "detail", "") or "").strip()
    if not detail or getattr(result, "existed", False) or _A_MEASURE.fullmatch(detail):
        return ""
    return detail


def _still_to_say(text: str, result, lang, *, project=None) -> str:
    """`text`, plus whatever the module still has to say about a write that SUCCEEDED.

    A `WriteResult` that is `ok` can carry a sentence written for the client: the card was closed
    and the pointer on the survivor was not, the problem was filed and the board refused to place
    the card. Every success branch composed its own headline and returned it, so those sentences
    were computed, logged for us, and never said to the person they were written for — the client
    was told "escrevi nos dois" about a note that does not exist.

    Read here, through the same sanitiser the failure branches use, so a detail that turns out to
    carry a path or a git error still cannot reach a business conversation.
    """
    detail = _unfinished(result)
    if not detail:
        return text
    return f"{text}\n\n{_client_detail(detail, lang, project=project)}"


class Refused(str):
    """The sentence an executor says for a write the module did NOT make, carrying its word (#187).

    A `str`, so every caller that says it — the typed path, the Slack click — still says it as it
    did. What it adds is `refusal`, the module's word for why (`WriteResult.refusal`, `""` when it
    named none), so `answer_staged` can name the outcome `refused` instead of `done`, and the row
    that maps it onto a code reads the word rather than the prose."""

    refusal: str

    def __new__(cls, sentence: str, *, refusal: str = ""):
        said = super().__new__(cls, sentence)
        said.refusal = str(refusal or "")
        return said


class Performed(str):
    """The sentence a yes says, carrying WHAT IT PERFORMED, card by card (the sandbox check of
    2026-12-12): `performed`, each `{act, card, written, said}`. A `str`, so every caller says it as
    before; the turn and the click record `performed` on the answer's row
    (`transcript.PERFORMED_MARK`), the role reads that row at its next turn as the platform's record
    of the write, and the reply frame carries it. A `Refused`, a `NotDone` or a `Filings` carries
    it as an attribute and keeps its own type (`_with_performed`)."""

    performed: list

    def __new__(cls, sentence: str, *, performed=()):
        said = super().__new__(cls, sentence)
        said.performed = list(performed or ())
        return said


def _with_performed(said, rows):
    """`said` carrying `rows` as what it performed — a `Performed` for a plain `str`, the same
    object for an executor's own sentence type."""
    if not rows or said is None:
        return said
    try:
        said.performed = list(rows)
        return said
    except AttributeError:
        return Performed(str(said), performed=rows)


#: The acts whose `number` is a REQUIREMENT's, said `REQ-NNNN` in what a yes performed.
_ON_A_REQUIREMENT = frozenset({"accept", "drop", "decision", "breakdown", "supersede"})


def _performed_row(entry: dict, said) -> dict:
    """What one act a yes performed did, as the platform records it: the act, what it was on — the
    card as the board spells it, a requirement as `REQ-NNNN`, or "" — whether it was written now,
    whether it was found unchanged (`Already`), and the executor's own sentence."""
    from beeverforge.contracts.refs import ref_label

    kind = str(entry.get("kind") or "draft")
    number = entry.get("number") or entry.get("for_card") or ""
    if kind == "draft":
        # A REQUIREMENT BEING WRITTEN, whose `number` is the staged prediction the write may not
        # mint (the second review of the fix): no card, and no number the record cannot vouch for
        on = ""
    elif kind in _ON_A_REQUIREMENT and str(number).isdigit():
        on = f"REQ-{int(number):04d}"
    else:
        on = ref_label(number) if number else ""
    return {"act": kind, "card": on, "written": _written(said),
            "unchanged": isinstance(said, Already), "said": str(said)}


def _written(said) -> bool:
    """Whether a yes's sentence is of a write made NOW: not refused, not broken, not found there,
    not said as nothing written — and, for files, at least one filed."""
    if isinstance(said, Filings) and not said.filed:
        return False
    return not isinstance(said, Refused | NotDone | Already | Unwritten)


class Filings(str):
    """The sentence a yes that filed documents says, carrying WHAT it filed (K3): `filed`, each
    `{id, name, cards}` — the document's id as the Documents rows give it, the title the person
    agreed to, the cards the filing was cited on. A `str`, so every caller says it as before; the
    turn and the click record `filed` on the reply's row, and the reply carries it."""

    filed: list

    def __new__(cls, sentence: str, *, filed=()):
        said = super().__new__(cls, sentence)
        said.filed = list(filed or ())
        return said


class Already(str):
    """The sentence an executor says for a yes that WROTE NOTHING NEW and was not refused (the
    review of the fix of 2026-12-12): what it asked for was already so — a card or a defect filed
    before, a decision already in the register, an acceptance given before, criteria the card
    already had, a Tech Lead answer given before — or it waits for the code before it can be (a
    breakdown). The person hears the same sentence; what the yes performed records the act as
    `unchanged`, never `written` — the role reads that record as the platform's, and a "written"
    nobody wrote would be a false "Done" it can no longer correct."""


def _unchanged(said, result):
    """`said` as an `Already` when the write found it there (`result.existed`)."""
    found = bool(getattr(result, "existed", False))
    return Already(str(said)) if found and said is not None else said


class Unwritten(str):
    """The sentence an executor says for a yes after which NOTHING WAS WRITTEN, said as its answer
    rather than as a refusal (the second review of the fix): an instruction empty or not written
    on its card. What the yes performed records it `written: False`, with the sentence as why; the
    outcome a click is told stays what it was."""


class NotDone(str):
    """The sentence an executor says for a write that BROKE before it was made (review of #440).

    `Refused`'s sibling, for the act the executor itself caught raising: the person hears the
    executor's own sentence (`breakdown_not_begun`, not `broke()`), and `answer_staged` names the
    outcome `failed` — never `done` for a yes after which nothing was filed."""


class PutBack(str):
    """The sentence of a yes THE PRODUCT'S SEMAPHORE REFUSED: nothing was written, and the proposal
    waits again as it was. THE ONE THING THAT MAY BE TRIED AGAIN ON THE SAME YES (`put_back`): what
    is merely still staged may have been done."""


def put_back(said) -> bool:
    """Whether `said` is of a yes after which nothing was written and the same act waits again."""
    return isinstance(said, PutBack)


class Unread(NotDone):
    """The sentence of a write that was SENT AND COULD NOT BE READ BACK (2026-12-14): neither done
    nor refused, so it is never recorded as written, and the person is told to look at the card
    before asking for it again."""


def _refused(result, lang, *, project=None, head: str = "") -> Refused:
    """What a write the module did not make says: its detail, sanitised like every other one, and
    its refusal word. For a list of results, the one word every failed result shares, or `""` —
    the `_none_done` rule, so mixed words are nobody's single decision."""
    results = list(result) if isinstance(result, list | tuple) else [result]
    failed = [r for r in results if not getattr(r, "ok", False)]
    words = {str(getattr(r, "refusal", "") or "") for r in failed}
    word = next(iter(words)) if len(words) == 1 else ""
    why = _why(failed[0], lang, project=project) if failed else ""
    return Refused(head + why, refusal=word)


# ── provenance and the receipt ───────────────────────────────────────────────────────────────────

def _where_it_came_from(project, channel: str) -> str:
    """The provenance cell of a decision row: the conversation it was decided in.

    A channel ID is not provenance — `C0BLR9Z4H0Q` tells the person opening the document in three
    months nothing they can act on. So the configured product channel is named by its ROLE, and an
    id that is not the one we know about is reported as the raw reference rather than dressed up
    as something it may not be.
    """
    from beeverforge.adapters.channel.registry import channel_destination
    from beeverforge.product.voice import _pick

    room = _pick(_PRODUCT_ROOM, getattr(project, "language", None))
    # the product's own room, wherever its channel keeps it (#266 slice 6): the add-on's address,
    # or the project's name on the panel
    known = channel_destination(project, product=True)
    if channel and known and channel == known:
        return room
    return f"{room} ({channel})" if channel else room


#: The provenance cell a decision row names its conversation by, in the project's language (#535):
#: the decision register is the requirement's own document, read in three months by its team.
_PRODUCT_ROOM = {"pt-BR": "conversa com o time de produto",
                 "en": "conversation with the product team"}


def receipt(project, notify, *, seed: str = ""):
    """A callable that says "we are on it" BEFORE the slow part — at most once, ever.

    A FACTORY RATHER THAN A CLOSURE IN THE HANDLER, because a confirmed write is the slow path
    whichever transport it arrives on, and the click path had no way to send one at all: the person
    who used the affordance we built got minutes of nothing while a checkout ran.

    NOT recorded in the transcript on purpose. Layer 0 keeps what was SAID (ADR-0024); this is a
    receipt, carrying no information for either audit or recall. Recording it would inject "deixa
    eu olhar isso" into every later prompt and teach the model to echo it back.
    """
    said = [False]
    lang = getattr(project, "language", None)
    cfg = getattr(project, "product", None)

    def _say() -> None:
        if said[0] or notify is None:
            return
        said[0] = True
        from beeverforge.product.voice import on_it

        try:
            # seeded by the MESSAGE, so consecutive questions get different receipts while the
            # same message always gets the same one (deterministic tests, answerable support)
            notify(on_it(language=lang, agent_name=getattr(cfg, "agent_name", "") or "",
                         seed=seed))
        except Exception:  # noqa: BLE001 — a receipt must never cost us the real answer
            log.warning("could not send the acknowledgement", exc_info=True)

    return _say


def _on_own_behalf(write, own: bool) -> dict:
    """`{"on_own_behalf": True}` for a person recording their own request, to a write that takes it
    — `{}` otherwise: a module that does not (a double, an add-on's) is called exactly as before,
    and refuses the person as it always did. Read from the signature, like `_checked`."""
    import inspect

    if not own:
        return {}
    try:
        params = inspect.signature(write).parameters
    except (TypeError, ValueError):
        return {}
    return {"on_own_behalf": True} if "on_own_behalf" in params else {}


def _checked(write, entry: dict) -> dict:
    """`{"seen": …}` for a write that re-checks what was saved after the staged proposal's own
    check (ADR-0051 D8) — `{}` for an entry that carries no sequence, or a module whose write does
    not take one (a double, an add-on's module), which is then called exactly as before.

    Read from the signature, like the engine's `_accepts_intake`, and for its reason: trying the
    call and catching a `TypeError` would mistake one raised INSIDE the write for a module that
    does not take the keyword, and write a second time."""
    import inspect

    seen = entry.get("seq")
    if not isinstance(seen, int):
        return {}
    try:
        params = inspect.signature(write).parameters
    except (TypeError, ValueError):
        return {}
    takes = "seen" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD
                                    for p in params.values())
    return {"seen": seen} if takes else {}


def as_read(write, entry: dict) -> dict:
    """`{"as_read": …}`, WHAT THE PERSON READ OF WHAT THEIR YES TOUCHES, for a write that holds it
    against what is there: the text agreed to, the requirement written anew. "" for an entry staged
    by a version that did not carry it, which is then performed as it was shown. `{}` for a module
    whose write does not take it (a double, an add-on's), called as before. With it, for a write
    that tells others (`events.requirement_gone`), the conversation the yes was given in, whose role
    knows it already."""
    import inspect

    try:
        params = inspect.signature(write).parameters
    except (TypeError, ValueError):
        return {}
    given = {"as_read": entry.get("as_read") or "",
             "said_in": str(entry.get("conversation") or entry.get("asked_in") or "")}
    return {name: said for name, said in given.items() if name in params}


def asked_again(entry: dict, result):
    """`result`, of a write on a yes to the text of a requirement (`as_read`). When another text
    was there nothing was done: it says that text and asks the question again
    (`WriteResult.stale`), so the next yes is staged to it."""
    if getattr(result, "stale", False):
        entry["next"] = {**{k: v for k, v in entry.items() if k not in _STAGED_ON_IT},
                         "as_read": result.text}
    return result


def not_written(result, lang) -> str:
    """Why a proposal was not written, where it is shown again only when they ask."""
    from beeverforge.product.voice import show_it_again

    said = str(result.detail or "")
    return f"{said} {show_it_again(lang)}" if getattr(result, "stale", False) else said


#: What the staging writes on an entry, and what an executor leaves on it: not the act.
_STAGED_ON_IT = ("next", "staged_at")


def _whose(write, entry: dict) -> dict:
    """`{"conversation": …, "requester": …}` for a write that opens a delivery loop — WHERE the
    staged record says this was asked, and by whom (#267 slice 3) — so the delivery is announced
    in that conversation when the work is done, and not in the room at the next sweep. `{}` for a
    module whose write does not take them (a double, an add-on's module), called as before.

    From the STAGED record, never from who said yes: an admin's yes on somebody's behalf
    (`accept_on_behalf`) still owes the announcement to the person who asked, where they asked. An
    entry staged before either was recorded says nothing, and its delivery goes to the room."""
    import inspect

    from beeverforge.product.staging import requester_of

    try:
        params = inspect.signature(write).parameters
    except (TypeError, ValueError):
        return {}
    wild = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    if not wild and not ("conversation" in params and "requester" in params):
        return {}
    return {"conversation": str(entry.get("conversation") or ""),
            "requester": requester_of(entry)}


# ── the eight typed acts, one function each ──────────────────────────────────────────────────────
#
# THE CHAIN OF `if` WAS A DISPATCH TABLE IN DISGUISE — the same shape `_run_intent` had before the
# intent→row map replaced it. Each of these receives an entry that has ALREADY been authorised and
# popped, so none of them may refuse and none of them may pop again: what they do is perform and
# compose. An unknown kind falls to `_confirm_draft`, exactly as the old chain's final `if` did.

def _confirm_queue(project, entry, *, module, user, lang) -> str:
    """the action that spends money."""
    if entry.get("named"):
        return _confirm_named_queue(project, entry, module=module, user=user, lang=lang)
    numbers = entry["numbers"]
    results = module.promote(numbers, actor=user)
    from beeverforge.contracts.refs import canonical_ref

    # EVERY CARD THAT MOVED, AS THE TRACKER SPELLS IT (#491), IN THE ORDER IT WAS APPROVED, NEVER
    # SORTED (#497). `ref_numbers` kept only the refs that are numbers, and `promote` answers
    # `#CONT-412` on Jira: every card went into the queue and the person was told nothing had. And
    # `promote` moves the cards in the sequence the person approved, while `queued` says "nesta
    # ordem" over what it is handed: a sorted list read "3, 1, 2" back as "#1, #2, #3".
    landed = list(dict.fromkeys(canonical_ref(r.ref) for r in results if r.ok and r.ref))
    failed = [r for r in results if not r.ok]
    if not landed:
        return _card_by_card(_refused(results, lang, project=project) if failed
                             else _said(lang)["not_queued"], "queue", results, numbers, lang,
                             project=project)
    from beeverforge.product.voice import queued

    # THE ORDER IS PROMISED ONLY WHERE IT WAS WRITTEN (#512): the cards stand in it only on a board
    # that ranked every card named. One card the board would not place, or a board that keeps no
    # order, and the reply says the factory takes them in the board's own order — READ BACK where
    # it can be. WHAT STARTS NEXT IS THE WHOLE QUEUE'S TO SAY, read back once below: these cards
    # joined it after the ones already authorised. A module
    # that says nothing of the order (`ranked` empty — a double, or one written before #512) is
    # read as it always was.
    ranks = {getattr(r, "ranked", "") or "kept" for r in results if r.ok and r.ref}
    ranked = next((why for why in ("unrankable", "not_kept") if why in ranks), "kept")
    if ranked == "not_kept":
        landed, read = _read_back(project, landed)
        ranked = "not_kept" if read else "not_read"
    cfg = getattr(project, "product", None)
    out = queued(landed, language=lang, agent_name=getattr(cfg, "agent_name", "") or "",
                 ranked=ranked)
    if ranked == "kept":
        from beeverforge.product import queueing

        out += "\n" + (queueing.queue_said(project, lang, about=landed)
                       or queueing.say("unread", lang))
    if failed:
        out += (_said(lang)["not_queued_some"].format(n=len(failed))
                + _each_with_its_reason(failed, lang, project=project))
    return _card_by_card(out, "queue", results, numbers, lang, project=project)


def _confirm_named_queue(project, entry, *, module, user, lang) -> str:
    """The cards a person named, in the queue where they asked (`queueing`): each asked of the Tech
    Lead with its start check, then placed — and the queue said once, AS IT IS NOW, with every card
    that is not where it was asked and its reason. The cards past the bound of one yes are asked
    for next, by name (`entry["next"]`, ADR-0047)."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.product import queueing
    from beeverforge.product.role import BATCH_LIMIT

    done: list = []
    for move in queueing.moves_of(entry):
        done += queueing.put_in_queue(project, [str(n) for n in move["numbers"]],
                                      place=move["place"], anchor=move["anchor"], by=user,
                                      language=lang)
    inside = [c for c in done if c.queued]
    kept = [queueing.say("not_placed" if c.queued else "not_queued", lang, card=ref_label(c.ref),
                         why=_client_detail(c.why, lang, project=project, refused=c.refused))
            for c in done if c.why]
    asked = ""
    rest = queueing.rest_of(entry, done)
    if rest:
        follow = entry["next"] = queueing.staged(rest, channel=str(entry.get("channel") or ""),
                                                 limit=BATCH_LIMIT)
        left = len(follow["numbers"]) + len(follow.get("more") or ())
        asked = (f"\n\n{queueing.say('ask.next', lang, m=left)} "
                 f"{queueing.ask_to_queue_text(follow, module, lang)}")
    if not inside:
        said: str = Refused(("\n".join(kept) or _said(lang)["not_queued"]) + asked)
    else:
        now = queueing.queue_said(project, lang, about=[c.ref for c in inside]) or " ".join((
            queueing.say("took", lang, cards=queueing.listed(c.ref for c in inside)),
            queueing.say("unread", lang)))
        said = _signed(project, "\n".join((now, *kept)) + asked)
    return _with_performed(said, [
        {"act": "queue", "card": ref_label(c.ref), "written": c.moved,
         "unchanged": c.queued and not c.moved,
         "said": str(said) if not c.why else _client_detail(c.why, lang, project=project,
                                                            refused=c.refused)}
        for c in done])


def _signed(project, text: str) -> str:
    """`text` under the role's name, where the product gave it one."""
    name = str(getattr(getattr(project, "product", None), "agent_name", "") or "").strip()
    return f"{name}: {text}" if name else text


#: How many cards a reply names one by one with why each is not where it was asked.
REASONS_MAX = 10


def _each_with_its_reason(failed, lang, *, project=None) -> str:
    """EVERY CARD NAMED WITH ITS REASON, one a line — the first one's stood for all of them. A
    reason that names its card already is not given the name twice; one shared is said once."""
    from beeverforge.contracts.refs import ref_label

    said: list[str] = []
    for r in failed:
        detail = _why(r, lang, project=project)
        name = ref_label(getattr(r, "ref", "") or "")
        line = detail if not name or name in detail else f"{name} — {detail}"
        if line and line not in said:
            said.append(line)
    if len(said) == 1:
        return said[0]
    more = len(said) - REASONS_MAX
    return "".join(f"\n• {line}" for line in said[:REASONS_MAX]) + (f"\n• +{more}" if more > 0
                                                                    else "")


def _card_by_card(said, kind: str, results, numbers, lang, *, project=None):
    """`said` carrying ONE ROW PER CARD a queue or an order was asked for (the second review of the
    fix): a card the board took is written, one it refused is not, with its reason — one row
    reading `written` over a partial failure was a write claimed on a card that has none. A yes
    the board answered nothing for is every card asked for, not written."""
    from beeverforge.contracts.refs import ref_label

    rows = [{"act": kind, "card": ref_label(r.ref) if getattr(r, "ref", "") else "",
             "written": bool(getattr(r, "ok", False)), "unchanged": False,
             "said": str(said) if getattr(r, "ok", False)
             else _why(r, lang, project=project)}
            for r in results or ()]
    if not rows:
        rows = [{"act": kind, "card": ref_label(n), "written": False, "unchanged": False,
                 "said": str(said)} for n in numbers or ()]
    return _with_performed(said, rows)


def _read_back(project, refs: list[str]) -> tuple[list[str], bool]:
    """`(refs, just queued, IN THE ORDER THEY WILL START, whether the queue was read)` — read back
    from the one function every reader of the queue asks (`sight.queue`, the pickup's own order,
    T6): a project's `pickup_priority` or a card that waits for another can put another of them
    first. A queue that could not be read keeps the order given."""
    try:
        from beeverforge.techlead import sight

        found = sight.queue(project)
    except Exception as exc:  # noqa: BLE001 — the sentence stands in the order given
        log.info("the queue could not be read back to say its order (%s)", str(exc)[:120])
        return refs, False
    return sight.in_the_order_they_start(found, refs), found.cards is not None


def _confirm_defect(project, entry, *, module, user, lang) -> str:
    """files it, classified, against the promise it breaks — and, after a delivery that did not
    work, linked to the cards it was about (#448 slice 5)."""
    shown: dict = {}
    # THE DEFECT CARD THE PERSON READ (#392), written as shown — like a requested card's
    if entry.get("card") and _takes_card(module, "file_defect"):
        shown.update(card=entry["card"], title=entry.get("title", ""))
    # THE CARDS A DELIVERY THAT DID NOT WORK WAS ABOUT, and the title it was staged under: a
    # three-word "it still does not work" would otherwise title the card (#448 slice 5)
    if entry.get("linked") and _takes_card(module, "file_defect", "linked"):
        shown.update(linked=entry["linked"], title=entry.get("title", "") or shown.get("title", ""))
    result = module.file_defect(
        restated=entry["restated"], reported_by=entry.get("reported_by", ""),
        violates=entry.get("violates"), severity=entry.get("severity", ""),
        source=entry.get("source", ""), **_checked(module.file_defect, entry),
        **_whose(module.file_defect, entry), **shown)
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import defect_filed

    # the sibling of the close below: `file_defect` returns ok with a sentence when the card
    # was created and the board refused to place it, and that card is invisible to the queue
    # until a person moves it
    return _unchanged(_still_to_say(
        defect_filed(ref=result.ref, violates=entry.get("violates"),
                     language=lang, existed=result.existed,
                     # found among what was saved after this report was checked — somebody else
                     # reported it moments ago, and the reply says so without saying who
                     just_asked=bool(getattr(result, "just_asked", False)),
                     url=getattr(result, "url", "") or ""),
        result, lang, project=project), result)


def _board_word(module, key: str) -> str:
    """What the module's board calls the stage `key` — `""` from a module that cannot say, and the
    sentence then names the platform's word (`voice.column_said`, #502).

    ASKED OF THE MODULE, NEVER OF A BOARD BUILT HERE: the module holds the board its cards were
    just filed on, and a reply naming a column must name that one. A double standing in for the
    module, an older build, a board that cannot be built — each is a sentence with the platform's
    word in it, never a reply lost to a traceback."""
    ask = getattr(module, "board_words", None)
    if not callable(ask):
        return ""
    try:
        said = ask()
    except Exception:  # noqa: BLE001 — a column's name is a courtesy; the reply is not
        log.info("could not ask the board what it calls %s", key, exc_info=True)
        return ""
    named = said.get(key, "") if isinstance(said, dict) else ""
    return named if isinstance(named, str) else ""


def _takes_card(module, verb: str = "file_ticket", param: str = "card") -> bool:
    import inspect

    try:
        return param in inspect.signature(getattr(module, verb)).parameters
    except (TypeError, ValueError):
        return False


def _confirm_ticket(project, entry, *, module, user, lang) -> str:
    """opens the card the person asked for, as described, and says where it is."""
    result = module.file_ticket(
        title=entry["title"], described=entry.get("described", ""),
        reported_by=entry.get("reported_by", ""), source=entry.get("source", ""),
        # THE CARD THE PERSON READ (#383), written as it was shown — never re-rendered at the yes,
        # when a template changed in between would write a body nobody confirmed. Passed only when
        # there is one and to a module that takes it: an entry staged before the card was drafted
        # is filed as it always was.
        **({"card": entry["card"]} if entry.get("card") and _takes_card(module) else {}),
        **_checked(module.file_ticket, entry),
        # WHERE IT WAS ASKED, AND BY WHOM (#481) — the card's delivery loop is how its requester
        # hears every event about it, as a defect's is
        **_whose(module.file_ticket, entry))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import ticket_filed
    return _unchanged(_still_to_say(
        ticket_filed(ref=result.ref, url=getattr(result, "url", ""), language=lang,
                     existed=result.existed,
                     just_asked=bool(getattr(result, "just_asked", False)),
                     backlog=_board_word(module, "backlog")),
        result, lang, project=project), result)


def _confirm_reorder(project, entry, *, module, user, lang) -> str:
    """writes the order the person confirmed — top first, as they said it: THE MOVE FIRST, for the
    backlog cards the proposal said go in the queue (`to_queue`), then the order, and the reply
    says what the board holds after it."""
    from beeverforge.product import queueing

    numbers = [str(n) for n in entry["numbers"]]
    # ONLY WHAT THE PERSON READ IS QUEUED: a card the proposal did not say goes in the queue (one
    # staged before it could say so, or a board that moved since) is named, and spends nothing
    asked = [str(n) for n in entry.get("to_queue") or () if str(n) in numbers]
    out_of_it = [c for c in (queueing.queue_each(project, asked, by=user, language=lang)
                             if asked else ()) if not c.queued]
    left = {c.ref for c in out_of_it}
    results = [*(_not_queued(c, lang) for c in out_of_it),
               *module.reorder([n for n in numbers if n not in left], actor=user)]
    # IN SEQUENCE, NEVER SORTED: the order is what the person asked for. `ref_numbers` would sort
    # it, and a sorted order is not the order anybody asked for.
    placed = [str(r.ref).lstrip("#") for r in results if r.ok and r.ref]
    failed = [r for r in results if not r.ok]
    if not placed:
        said = (Refused(_each_with_its_reason(failed, lang, project=project).strip(),
                        refusal=_refused(results, lang, project=project).refusal) if failed
                else _said(lang)["not_ordered"])
        return _card_by_card(said, "reorder", results, numbers, lang, project=project)
    out = _the_order_now(project, module, placed, lang, whole=not failed)
    if failed:
        out += (_said(lang)["not_ordered_some"].format(n=len(failed))
                + _each_with_its_reason(failed, lang, project=project))
    return _card_by_card(out, "reorder", results, numbers, lang, project=project)


def _not_queued(card, lang):
    """A card the Tech Lead did not queue, as the failed result of the order it was in."""
    from types import SimpleNamespace

    from beeverforge.contracts.refs import ref_label
    from beeverforge.product import queueing

    return SimpleNamespace(ok=False, ref=f"#{card.ref}", refusal="", detail=queueing.say(
        "not_queued", lang, card=ref_label(card.ref), why=card.why))


def _the_order_now(project, module, placed: list[str], lang, *, whole: bool) -> str:
    """THE ORDER, ONCE, AS THE BOARD HOLDS IT. "Recorded" is said of an order of backlog cards the
    board took whole and holds, read back, and of nothing else; any other order is the touched
    columns as they read now; one that cannot be read back — a failed read, or a module that has
    no word for it — is said as that."""
    from beeverforge.product import queueing
    from beeverforge.product.voice import reordered

    found = queueing.where(module, placed)
    stages = {stage or queueing.BACKLOG for _ref, stage, _column in (found or {}).values()}
    if stages == {queueing.BACKLOG} and whole:
        now = queueing.backlog_now(module)
        if now is not None and now[:len(placed)] == placed:
            cfg = getattr(project, "product", None)
            return reordered(placed, language=lang,
                             agent_name=getattr(cfg, "agent_name", "") or "")
    said = queueing.order_said(project, module, lang, stages=stages, about=placed) if stages else ""
    return _signed(project, said or " ".join((
        queueing.say("took", lang, cards=queueing.listed(placed)), queueing.say("unread", lang))))


def _answer_written(project, module, *, where, user: str, channel: str) -> None:
    """The decisions this write answers become ANSWERED, naming the place (#687) — the only thing
    that does. Bookkeeping: a ledger that cannot be written never costs the person their write,
    and a module that predates the verb is left as it was. `where()` gives `(place, text)` and is
    CALLED INSIDE the guard (the review of #813): an entry whose number is a string, or a fact
    with no body, would otherwise raise after the write it records had already succeeded."""
    close = getattr(module, "close_decisions_written", None)
    if close is None:
        return
    try:
        place, text = where()
        close(place=place, text=text, channel=channel, person=user)
    except Exception:  # the write is done; this is its record in the ledger
        log.warning("[%s] could not record where a decision was answered",
                    getattr(project, "name", "?"), exc_info=True)


def _plan_moved(project, move) -> None:
    """The conversation's plan moved on by a write that happened (#485) — `move()` CALLED INSIDE
    the guard, like `_answer_written`: a plan that cannot be written never costs the write."""
    try:
        move()
    except Exception:  # the write is done; this is its record in the plan
        log.warning("[%s] could not move the plan on after a write",
                    getattr(project, "name", "?"), exc_info=True)


def _requirement_moved(project, number, state: str) -> None:
    """Every plan item written as REQ-`number`, moved forward to `state` (#485)."""
    from beeverforge.product import plans

    _plan_moved(project, lambda: plans.advance_requirement(project, int(number), state))


def _plan_written(project, entry: dict, number, lang) -> str:
    """The plan item a draft wrote, marked written as REQ-`number`, and the sentence about where
    the plan stands now (#485) — "" for a draft that wrote no item of a plan. The entry's
    `plan_item` is the item's id (`engine._plan_link`), resolved in the plan as it stands now."""
    from beeverforge.product import plans
    from beeverforge.product.voice import plan_progress

    item_id, conversation = entry.get("plan_item"), entry.get("plan_conversation")
    if not item_id or not conversation or not number:
        return ""
    said: list[str] = []

    def move() -> None:
        plans.mark_written(project, conversation, int(item_id), int(number))
        plan = plans.current(project, conversation)
        following = plans.next_unwritten(plan)
        said.append(plan_progress(
            next_position=following.position if following else 0,
            next_title=following.title if following else "",
            remaining=plans.remaining(plan), total=len(plan.items) if plan else 0,
            language=lang))

    _plan_moved(project, move)
    return "\n\n" + said[0] if said else ""


def _requirement_title(module, number) -> str:
    """The title of requirement `number` as the module reads it, or "" — which answers no decision:
    a written answer that cannot be tied to a question is not shown as one's answer."""
    try:
        req = module.context().corpus.by_number(int(number))
        return str(getattr(req, "title", "") or "")
    except Exception:  # a double, or a product not readable right now
        log.warning("could not read the title of REQ-%s", number, exc_info=True)
        return ""


def _confirm_accept(project, entry, *, module, user, lang) -> str:
    """the act that creates a promise."""
    # the RAW id, like every other actor this handler passes: `module.accept` re-checks
    # `may_act` against the configured ids, and a decorated `<@U…>` failed that lookup — the
    # gate that had just admitted the admin refused them one call deeper. The module decorates
    # the id itself, only where a human-readable record is written.
    result = asked_again(entry, module.accept(entry["number"], actor=user,
                                              **as_read(module.accept, entry)))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import accepted

    _answer_written(project, module, where=lambda: (
        f"the accepted requirement REQ-{int(entry['number']):04d}",
        _requirement_title(module, entry["number"])), user=user, channel=entry.get("channel", ""))
    cfg = getattr(project, "product", None)
    head = accepted(number=entry["number"], language=lang,
                    agent_name=getattr(cfg, "agent_name", "") or "")
    if result.existed:
        # nothing was agreed just now, so there is nothing new to break down — and nothing written
        return Already(head)
    from beeverforge.product.plans import AGREED

    _requirement_moved(project, entry["number"], AGREED)
    # THE SECOND YES WAS GIVEN ON THE CARD (ADR-0047 §3): the acceptance is written on it, in the
    # requester's name. A card exists for every requirement the conversation wrote since then;
    # an acceptance reaching here with none — the panel's, the CLI's, an older requirement — still
    # gets the breakdown below, so no path is left with an agreement and no work.
    cards = [str(c) for c in (entry.get("cards") or []) if c]
    if cards:
        return _stamped_on_the_cards(module, entry, cards, user, head, lang, project)
    if getattr(result, "nothing_to_build", False):
        # WHAT WAS AGREED TO IS ALREADY BUILT (#182): a baseline pass read this entry off the code,
        # and the acceptance says so itself — the same field the catalog row reads, so the page
        # and the conversation cannot answer one requirement two ways. The breakdown below would
        # have asked the role to break built behaviour into tasks: a model call at best, a Backlog
        # of cards for delivered work at worst.
        from beeverforge.product.voice import nothing_to_build

        return head + "\n\n" + nothing_to_build(number=entry["number"], language=lang)
    # A PRODUCT OWNER DOES NOT ASK PERMISSION TO DECOMPOSE (the product owner, 2026-07-31).
    # "break requirement N into tasks" is operator vocabulary; a client says "can we start?" —
    # and until this line the agreement produced a sentence and no work, so somebody had to
    # know the magic phrase for anything to exist. Filing costs nothing: Backlog is inert, and
    # the money gate is `promote`, which stays staged and gated (ADR-0019 §5).
    #
    # No receipt call here: `confirm` already fired it for every confirmed write, which is the
    # whole reason it lives there instead of in each branch.
    return _also_broke_it_down(entry["number"], user, head, lang, project, entry=entry)


def _confirm_drop(project, entry, *, module, user, lang) -> str:
    """the act that takes something OFF the table."""
    result = asked_again(entry, module.drop(
        entry["number"], actor=user, reason=entry.get("reason", ""),
        **({"replaced": entry["replaced"]} if entry.get("replaced") else {}),
        **as_read(module.drop, entry)))
    if getattr(result, "stale", False):
        entry["next"]["was_a_promise"] = module.context().corpus.by_number(
            int(entry["number"])).is_promise
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import dropped

    cfg = getattr(project, "product", None)
    # DROPPED BEFORE: nothing written now (the second review of the fix)
    said = dropped(number=entry["number"], was_a_promise=entry.get("was_a_promise", False),
                   language=lang, agent_name=getattr(cfg, "agent_name", "") or "")
    return _unchanged(f"{said} {result.also}".strip(), result)


def _confirm_supersede(project, entry, *, module, user, lang) -> str:
    """the act that says which requirement took the place of another, when both exist (#1308)."""
    from beeverforge.product.voice import superseded

    number, by = int(entry["number"]), int(entry["in_favour_of"])
    result = asked_again(entry, module.supersede(number, by=by, actor=user,
                                                 **as_read(module.supersede, entry)))
    if getattr(result, "stale", False):
        # BOTH ARE READ AGAIN, and what the yes does now is said and asked as it was
        from beeverforge.product.voice import supersede_confirmation

        again, refused = module.prepare_supersede(number, by, language=lang)
        if again is None:
            del entry["next"]
            return Refused(refused, refusal=result.refusal)
        entry["next"].update(again)
        return Refused(f"{_why(result, lang, project=project)}\n\n"
                       f"{supersede_confirmation(again, language=lang)}", refusal=result.refusal)
    if not result.ok:
        return _refused(result, lang, project=project)
    if result.existed:
        return Already(_why(result, lang, project=project))
    cfg = getattr(project, "product", None)
    return superseded(number=number, by=by, language=lang,
                      agent_name=getattr(cfg, "agent_name", "") or "")


def _confirm_decision(project, entry, *, module, user, lang) -> str:
    """the act that puts words in a person's mouth, for keeps."""
    from beeverforge.product import action_sessions

    # A DECISION ANSWERS OPEN QUESTIONS OF ITS REQUIREMENT, WHEREVER IT IS TAKEN: which ones is
    # said by the model, by index, and they leave the document's open questions with the decision
    settles, spoken = action_sessions.settles_of(project, module, entry["number"],
                                                 entry.get("decision", ""), language=lang)
    result = module.record_decision(
        entry["number"], decision=entry.get("decision", ""), actor=user,
        # WHERE IT CAME FROM, which is half of what this register answers. A decision whose
        # provenance says only "a person" sends the next reader back to a Slack search.
        where=_where_it_came_from(project, entry.get("channel", "")),
        **({"settles": settles} if settles else {}),
        **({k: entry[k] for k in ("criteria", "instead_of") if k in entry}
           if entry.get("criteria") else {}),
        **({"knowing": entry["knowing"]} if "knowing" in entry else {}),
        **_checked(module.record_decision, entry))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import decision_recorded

    _answer_written(project, module, where=lambda: (
        f"the decision register of REQ-{int(entry['number']):04d}", entry.get("decision", "")),
        user=user, channel=entry.get("channel", ""))
    cfg = getattr(project, "product", None)
    said = decision_recorded(number=entry["number"], existed=result.existed, language=lang,
                             agent_name=getattr(cfg, "agent_name", "") or "")
    if settles:
        follow = action_sessions.after_an_answer(project, module, int(entry["number"]),
                                                 language=lang, spoken=spoken, by=user)
        if follow:
            said += "\n\n" + follow
    return _unchanged(said, result)


def _confirm_close(project, entry, *, module, user, lang) -> str:
    """the act that takes a card off the client's board."""
    # the RAW id, like every sibling branch: `may_act` is re-checked against the configured ids
    # one call deeper, and a decorated `<@U…>` fails that lookup. The module decorates it
    # itself, where the human-readable record is written.
    result = module.close_card(entry["number"], actor=user,
                              in_favour_of=entry.get("in_favour_of"),
                              reason=entry.get("reason", ""))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import card_closed

    cfg = getattr(project, "product", None)
    # AN OK CLOSE CAN STILL BE HALF DONE. `close_card` closes the card and then writes the
    # pointer on the survivor, and it deliberately reports the second half failing as a
    # SUCCESS with a sentence for the client — the close happened and must not be re-offered.
    # Announcing "escrevi nos dois" over that sentence told somebody a link exists that does
    # not, on the one card the next person will pick up.
    return _still_to_say(
        card_closed(number=entry["number"], in_favour_of=entry.get("in_favour_of"),
                    linked=not _unfinished(result),
                    reasoned=bool((entry.get("reason") or "").strip()),
                    language=lang, agent_name=getattr(cfg, "agent_name", "") or ""),
        result, lang, project=project)


def _confirm_correct(project, entry, *, module, user, lang) -> str:
    """the act that changes what somebody asked for, in the words they confirm (#156)."""
    result = module.correct_card(entry["number"], actor=user, text=entry.get("text", ""),
                                 title=entry.get("new_title", ""),
                                 **({"parts": entry["parts"]} if entry.get("parts") else {}))
    if not result.ok:
        # SAID FIRST THAT NOTHING WAS APPLIED: the refusal's own sentence ("it carries out a
        # requirement") does not say what happened to the correction the person just confirmed
        from beeverforge.product.voice import correction_not_applied

        refused = _refused(result, lang, project=project)
        return Refused(correction_not_applied(number=entry["number"], why=str(refused),
                                              language=lang), refusal=refused.refusal)
    from beeverforge.product.voice import card_corrected

    cfg = getattr(project, "product", None)
    # THE SAME TWO READINGS OF AN OK AS CLOSE AND ALIGN. A measure is how many criteria went with
    # the old text; anything else is what did not happen, said after the headline.
    measured = bool(_A_MEASURE.fullmatch((getattr(result, "detail", "") or "").strip()))
    said = _still_to_say(
        card_corrected(number=entry["number"], existed=bool(result.existed),
                       noted=not _unfinished(result), criteria_removed=measured, language=lang,
                       agent_name=getattr(cfg, "agent_name", "") or ""),
        result, lang, project=project)
    return _unchanged("\n\n".join(filter(None, [said, getattr(result, "also", "")])), result)


def _confirm_adjust(project, entry, *, module, user, lang) -> str:
    """the act that sends a change back for another pass and moves its bar with it (#448)."""
    result = module.send_back(entry["number"], actor=user,
                              instruction=entry.get("instruction", ""),
                              criteria=list(entry.get("criteria") or ()))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.adjust import headline

    # WHICH PASS OF HOW MANY AND WHETHER THE BAR MOVED, from the act's own facts — then whatever
    # did not land after it (a correction whose note could not be left), through the one path
    return _still_to_say(headline(result, instruction=entry.get("instruction", ""), language=lang),
                         result, lang, project=project)


def _confirm_accept_change(project, entry, *, module, user, lang) -> str:
    """the act that records a requester's "that's it" against the head they tried — and, when the
    look is all that holds the merge, puts the change in (#448 slice 3)."""
    # WHERE IT WAS SAID: the conversation the staged record names (`staging.remember`), the way
    # back to the requester when no delivery of the card names one (`events.merged_for_you`)
    result = module.accept_change(entry["number"], actor=user, head=entry.get("head", ""),
                                  pr_url=entry.get("pr_url", ""),
                                  where=str(entry.get("conversation") or ""))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.accept import headline

    # WHETHER IT IS GOING IN, from the act's own facts — then whatever did not land after the
    # record (the note on the card), through the one path
    return _still_to_say(headline(result, language=lang), result, lang, project=project)


def _confirm_tests(project, entry, *, module, user, lang) -> str:
    """the act that runs the project's pipeline for the evidence of a card's tests."""
    from beeverforge.runtime import test_evidence

    begun, said = test_evidence.start(
        project, entry["number"], pipeline=str(entry.get("pipeline") or ""),
        branch=str(entry.get("branch") or ""), by=user,
        conversation=str(entry.get("conversation") or ""), language=lang)
    return said if begun else Refused(said)


def _confirm_align(project, entry, *, module, user, lang) -> str:
    """the act that changes what gets BUILT."""
    result = module.align_card(entry["number"], requirement=entry["requirement"], actor=user)
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import card_aligned

    cfg = getattr(project, "product", None)
    # THE SIBLING OF THE CLOSE ABOVE, and it was the branch left behind. `align_card` rewrites
    # the card and then comments to say what happened to it; the comment failing is reported as
    # a SUCCESS with a sentence for the client, because the criteria really were replaced. The
    # headline announced the note anyway — so the card's criteria changed, nothing on the card
    # said so, and the person who authorised it was told the opposite.
    return _still_to_say(
        card_aligned(number=entry["number"], requirement=entry["requirement"],
                     noted=not _unfinished(result), language=lang,
                     agent_name=getattr(cfg, "agent_name", "") or ""),
        result, lang, project=project)


def _confirm_waits(project, entry, *, module, user, lang) -> str:
    """what a card waits for, decided by the person who said yes (#1025): written on the card
    through `correct_split`, the one door, with their reason."""
    waits = [str(r) for r in entry.get("depends_on") or []]
    reason = str(entry.get("reason") or "").strip()
    result = module.correct_split(entry["number"], actor=user, depends_on=waits,
                                  **({"because": reason} if reason else {}))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import waits_not_there, waits_recorded

    # WHAT THE CARD SAYS NOW IS WHAT IS REPORTED, never that the call came back: read back, and a
    # card that does not hold the decision, or could not be read, is said as that
    held = getattr(module, "waits_held", None)
    if callable(held):
        # read by the card's own spelling, which `correct_split` answers (a key typed in lowercase)
        from beeverforge.contracts.refs import canonical_ref

        now = held(canonical_ref(getattr(result, "ref", "")) or str(entry["number"]))
        if now is None or {_bare_ref(w) for w in now} != {_bare_ref(w) for w in waits}:
            log.warning("BEEVERFORGE_PRODUCT_WAITS_NOT_HELD project=%s card=%s read=%s — a "
                        "decision was sent to the card and is not confirmed",
                        getattr(project, "name", "?"), entry["number"], now is not None)
            kind = Unread if now is None else NotDone
            return kind(waits_not_there(number=entry["number"], read=now is not None,
                                        language=lang))
    # TWO MARKS, `align`'s pattern: the card's fence, then the note saying who decided it — a note
    # that could not be left is said, never claimed
    # …AND A DECISION THE CARD ALREADY HELD IS NOT ONE WRITTEN NOW, like every other act's
    return _unchanged(_still_to_say(
        waits_recorded(number=entry["number"], waits=waits, noted=not _unfinished(result),
                       already=bool(result.existed), language=lang),
        result, lang, project=project), result)


def _confirm_breakdown(project, entry, *, module, user, lang) -> str:
    """the requirement's cards, started on the worker (#565 slice c, #563 slice 18b): the yes is
    the person's, so `asked_for` is True, and the conversation the entry was asked in is told what
    was filed when the breakdown ends."""
    from beeverforge.product import breaking, unfiled
    from beeverforge.product.staging import requester_of
    from beeverforge.product.voice import (
        breakdown_begun,
        breakdown_not_begun,
        parts_kept,
        parts_not_kept,
    )

    number = int(entry["number"])
    missing = list(entry.get("missing") or ())
    if missing:
        # WRITTEN DOWN FIRST, AND NOTHING STARTS WITHOUT IT (`product/lacking.py`): a breakdown that
        # finds no part named is of the whole requirement, which is not what the yes answered
        try:
            unfiled.name(project, number, missing, language=lang)
        except Exception:  # noqa: BLE001 — a ledger that took nothing is a sentence
            log.exception("BEEVERFORGE_PRODUCT_PARTS_NOT_KEPT project=%s req=%s — the breakdown "
                          "was not started", getattr(project, "name", "?"), number)
            return NotDone(parts_not_kept(number=number, language=lang))
    try:
        how = breaking.start_now(project, number, actor=user, asked_for=True,
                                 conversation=str(entry.get("conversation") or ""),
                                 room=str(entry.get("channel") or ""),
                                 requester=requester_of(entry), language=lang or "")
    except Exception:  # noqa: BLE001 — an engine that does not answer is a sentence
        log.exception("BEEVERFORGE_PRODUCT_BREAKDOWN_NOT_STARTED project=%s req=%s — a person "
                      "said yes and nothing was filed", getattr(project, "name", "?"), number)
        return NotDone(breakdown_not_begun(number=number, language=lang))
    if how == breaking.WAITS:
        from beeverforge.product.before_code import breakdown_wait
        from beeverforge.product.voice import breakdown_waits_for_code

        # NOTHING WRITTEN NOW: the requirement's cards wait for its code, or for the box proof of
        # onboarding (the review of the fix)
        return Already(breakdown_wait(project, number, lang)
                       or breakdown_waits_for_code(number=number, language=lang))
    from beeverforge.product.plans import BROKEN_DOWN

    _requirement_moved(project, number, BROKEN_DOWN)
    running = how == breaking.RUNNING
    return (breakdown_begun(number=number, running=running, language=lang)
            + (" " + parts_kept(language=lang) if missing and running else ""))


def _confirm_refine(project, entry, *, module, user, lang) -> str:
    """the criteria of a card that has none, written (#565 slice c)."""
    cfg = getattr(project, "product", None)
    return _refine_reply(module.refine(entry["number"], actor=user), entry["number"],
                         getattr(cfg, "agent_name", "") or "", lang, project)


def _confirm_fact(project, entry, *, module, user, lang) -> str:
    """writes it down, attributed, as `aprendido`."""
    result = module.note_fact(term=entry["term"], body=entry["body"],
                              said_by=entry.get("said_by", ""),
                              where=entry.get("source", ""),
                              **_checked(module.note_fact, entry))
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import fact_noted

    _answer_written(project, module, where=lambda: (
        f"the fact `{entry['term']}`", f"{entry['term']} {entry.get('body', '')}"),
        user=user, channel=entry.get("channel", ""))
    return fact_noted(term=entry["term"], language=lang)


def _confirm_draft(project, entry, *, module, user, lang) -> str:
    """a yes on a pending draft: the requirement itself."""
    from beeverforge.product.module import approvers_of, may_act
    from beeverforge.product.voice import written_up

    # RECORDED ON THEIR OWN BEHALF when the person is not on the allowlist (#1012): `proposed`,
    # waiting for an admin to accept. The gate that let this yes through checked it is theirs
    own = not may_act(project, user, via=getattr(module, "_via", "api"))
    result = module.propose(entry["answer"], actor=user,
                            asked_by=entry.get("asked_by", ""), date=entry.get("date", ""),
                            source=entry.get("source", ""),
                            **_on_own_behalf(module.propose, own),
                            **as_read(module.propose, entry), **_checked(module.propose, entry))
    if getattr(result, "stale", False):
        return _shown_as_it_is_now(project, entry, result, module=module, user=user, lang=lang)
    if not result.ok:
        return _refused(result, lang, project=project)
    number = getattr(result, "number", 0) or entry.get("number") or 0
    if entry.get("document"):
        # A DOCUMENT THE TECH LEAD ROUTED HERE (S3): recorded with the requirements and nothing
        # more — no cards are opened for it, and the requirement it came from still waits for its
        # second yes (`then`, staged by `confirm` after this)
        return written_up(title=entry["answer"].draft.title, url=result.url,
                          merged=getattr(result, "merged", True), number=number, language=lang,
                          questions=getattr(entry["answer"].draft, "questions", None))
    said = written_up(title=entry["answer"].draft.title, url=result.url,
                      # "landed in the base" and "still a proposal nobody merged" are different
                      # facts and get different sentences — the second one also warns that she
                      # cannot read it yet, which is true and was previously invisible
                      merged=getattr(result, "merged", True),
                      # WHAT THE WRITE MINTED, not what was predicted before it. The staged
                      # number is derived from the base corpus alone; the mint also consults
                      # the unlanded `req/*` branches, so a pushed-but-unmerged proposal made
                      # the two disagree — and the client was told "o requisito 7 está
                      # registrado" about a file called `0008-…md`. Their very next sentence
                      # is `aceita o requisito 7`, which finds nothing. The staged value stays
                      # as a fallback for a result that carries none, never as a correction of
                      # one that does.
                      number=number,
                      language=lang,
                      # NOT OFFERED FOR AGREEMENT WHILE A QUESTION OF IT IS OPEN
                      questions=getattr(entry["answer"].draft, "questions", None))
    if getattr(result, "revised", False):
        from beeverforge.product.voice import a_revision

        said += "\n\n" + a_revision("done", number=number, language=lang)
    behind = _the_cards_left_behind(result, lang)
    # WHERE THE PLAN STANDS (#485), on the write that happened — merged or not, it is written
    plan = _plan_written(project, entry, number, lang)
    said += plan
    if own and getattr(result, "merged", False):
        # NO CARD AND NO SECOND YES: both belong to the acceptance, which is an admin's. The
        # requirement says what it waits for; the admin's acceptance opens the work (the breakdown)
        from beeverforge.product.voice import written_up_awaiting

        waits = written_up_awaiting(title=entry["answer"].draft.title, number=number,
                                    approvers=approvers_of(project), language=lang)
        return waits + plan + behind([])
    if not getattr(result, "merged", False):
        # not in the base yet — no card can cite what the role cannot read. The default is the
        # field's own (`WriteResult.merged = False`): a result that cannot say it landed did not.
        return said
    # THE OFFICIAL CARD, BEFORE THE PROMISE (ADR-0047 §2). The requester's second yes is given on
    # the thing that will be worked, so it is opened now — in Backlog, saying whose acceptance it
    # awaits — and the acceptance is staged as the next thing this conversation is waiting for.
    # A PRODUCT BEFORE ITS CODE HAS NOTHING TO OPEN ONE IN (#992): the second yes is staged on the
    # requirement itself, and the cards wait for the code — the acceptance does not.
    from beeverforge.contracts.project import before_its_code

    code_less = before_its_code(project)
    results: list = []
    # THE DOCUMENTS THE DRAFT CITES ARE FILED AT THIS YES (S3, #1020), before the cards are
    # written, so the Tech Lead's breakdown is handed their text and the person is told where.
    # A PRODUCT BEFORE ITS CODE FILES THEM TOO (#1085, review): the file stayed with the
    # conversation there, because this ran only where cards are opened
    documents, said = _the_documents(module, project, entry, user, lang, said)
    # THE SECOND YES IS ASKED ONLY WHEN IT WOULD BE TAKEN (2026-12-13): this yes writes the draft's
    # open questions and, with them, what refuses the agreement — which was asked for right here
    # and then refused. What is said instead names each question, to be answered right here
    from beeverforge.product.action_sessions import why_not_agreed_yet
    from beeverforge.product.staging import requester_of

    held = why_not_agreed_yet(module, number, actor=requester_of(entry) or user, language=lang)
    if code_less:
        from beeverforge.product.voice import written_before_code

        said, cards = said + "\n\n" + written_before_code(number=number, held=held,
                                                          language=lang), []
    else:
        said, cards = _the_official_cards(module, number, user, project, lang, said, entry=entry,
                                          documents=documents, into=results, held=held)
    said += behind(results)
    follow = _what_waits_after_the_cards(project, entry, results, number,
                                         [] if held else cards, code_less and not held, lang,
                                         text=getattr(result, "text", ""))
    if follow:
        said += "".join(text for _entry, text in follow)
        entry["next"] = _chained([e for e, _text in follow])
    return said


def _shown_as_it_is_now(project, entry: dict, result, *, module, user: str, lang) -> Refused:
    """WHAT THE PERSON READ BEFORE THEIR YES DECIDES THE WRITE, and what is there is another thing
    by now: nothing was written. What changed is said, with what a yes to the same draft does now,
    and that is what the next yes does."""
    from beeverforge.product import semaphore
    from beeverforge.product.engine import shown_of, what_it_touches
    from beeverforge.product.voice import now_it_does

    again = {k: v for k, v in entry.items() if k not in _STAGED_ON_IT}
    # WHAT WAS SAVED UNTIL NOW IS IN WHAT THEY READ, so the next yes is checked from here
    again["seq"] = semaphore.sequence(project)
    again.update(what_it_touches(module, entry["answer"].draft, lang=lang,
                                 asked_by=str(entry.get("asked_by") or "")))
    entry["next"] = again
    return Refused(f"{_why(result, lang, project=project)} {now_it_does(language=lang)}\n\n"
                   f"{shown_of(project, again)}", refusal=result.refusal)


def _the_cards_left_behind(result, lang):
    """`said(the breakdown's results)`: the sentences about the cards written from the text of
    before, once the new one is in the base — the ones written again by then, the ones that stay
    stopped, the ones that could not be stopped. "" for every write that left none."""
    from beeverforge.product.voice import earlier_cards

    held = list(getattr(result, "held", None) or [])
    unheld = list(getattr(result, "unheld", None) or [])

    def said(results) -> str:
        from beeverforge.contracts.refs import ref_label

        again = [ref_label(r.ref) for r in results if getattr(r, "rewritten", False)]
        return "".join("\n\n" + earlier_cards(kind, cards, language=lang) for kind, cards in (
            ("again", again), ("left", [c for c in held if c not in again]),
            ("unheld", [c for c in unheld if c not in again])) if cards)

    return said


def _the_official_cards(module, number: int, user: str, project, lang, said: str, *,
                        entry: dict | None = None, documents=None, into: list | None = None,
                        held: str = ""):
    """`said` plus the card sentence, and the refs of the cards opened for a just-written
    requirement — ([], unchanged) when none could be. `entry` is the draft that was confirmed:
    where it was asked, and by whom, is where its delivery is announced (`_whose`). `held` is what
    is said instead of asking for the agreement, when it would be refused.

    NEVER COSTS THE WRITE: the requirement is in the base when this runs; a card that could not
    be opened is logged under its own code and the person is told what did land. TWO MARKS PER
    CARD, like `break_down`: `_file_one` creates the issue and then places it, and a placement the
    board refused comes back as a success carrying a sentence — read through `_still_to_say`, the
    one path, so "abri o cartão" is never said over a card with no column."""
    from beeverforge.product.voice import cards_opened_awaiting

    try:
        results = module.open_cards_for(
            number, actor=user, **_whose(module.open_cards_for, entry or {}),
            **({"documents": documents} if documents else {}))
    except Exception:  # noqa: BLE001 — the requirement is written; the card is the second act
        log.error("BEEVERFORGE_PRODUCT_CARDS_NOT_OPENED project=%s req=%s — the requirement is "
                  "written and no card was opened for it; the acceptance can still be given on "
                  "the requirement", getattr(project, "name", "?"), number, exc_info=True)
        return said, []
    if into is not None:
        into.extend(results)
    cards = [str(r.ref) for r in results if getattr(r, "ok", False) and getattr(r, "ref", "")]
    # …AND NOT OF ONE WRITTEN AGAIN: that one was there, and `_the_cards_left_behind` says so
    opened = [str(r.ref) for r in results if getattr(r, "ok", False) and getattr(r, "ref", "")
              and not getattr(r, "rewritten", False)]
    if cards:
        said += "\n\n" + cards_opened_awaiting(cards=opened, number=number, language=lang,
                                                held=held, backlog=_board_word(module, "backlog"),
                                                opened=bool(opened))
    for result in results:
        if getattr(result, "ok", False):
            said = _still_to_say(said, result, lang, project=project)
    return _with_the_documents(said, results), cards


def _with_the_documents(said: str, results) -> str:
    """`said`, and what of the person's documents the breakdown was not written from, by name and
    by how much (`WriteResult.left_out`)."""
    left = [text for r in results or () if (text := str(getattr(r, "left_out", "") or ""))]
    return "\n\n".join([said, *left])


def _the_documents(module, project, entry: dict, user: str, lang, said: str):
    """`(documents, said)` — the attachments the draft cites, filed at the first yes (S3,
    #1020): into the product's documents (`from-chat/`, internal by default) by the one function
    the catalogue's row uses, the person told where each one is, and the documents handed back so
    the breakdown carries the part of them a card needs. NEVER COSTS THE WRITE: a module that does
    not file (a double), or a file that cannot be, is said and the requirement stands."""
    filer = getattr(module, "file_cited_documents", None)
    conversation = str(entry.get("conversation") or "")
    if not callable(filer) or not conversation:
        return [], said
    try:
        documents = list(filer(_what_the_draft_says(entry["answer"].draft),
                               conversation=conversation, brought_by=user))
    except Exception:  # noqa: BLE001 — the requirement is written; the file is the second act
        log.error("BEEVERFORGE_PRODUCT_DOCUMENTS_NOT_FILED project=%s — the requirement is "
                  "written and the files it cites were not filed", getattr(project, "name", "?"),
                  exc_info=True)
        return [], said
    if documents:
        from beeverforge.product.voice import documents_filed

        said += "\n\n" + documents_filed(documents, language=lang)
    return [d for d in documents if getattr(d, "path", "")], said


def _what_the_draft_says(draft) -> str:
    """Every sentence of a requirement draft, as one text — what names the files it cites."""
    parts = [draft.title, draft.why, *draft.must_be_true, *draft.out_of_scope, *draft.affects,
             *draft.questions, *draft.fields.values(), *draft.sections.values()]
    return "\n".join(str(p) for p in parts if p)


def _what_waits_after_the_cards(project, entry: dict, results, number: int, cards, code_less,
                                lang, *, text: str = "") -> list[tuple[dict, str]]:
    """What the conversation asks next, in order, each with the words it is asked in: the
    requester's question about each card verified by a person, ONCE PER CARD (S3, readiness's
    `manual-verify`); each deliverable the Tech Lead routed to the product role, as a requirement
    draft to confirm; and the requirement's own second yes — the same one as before, last.

    A card that already existed is not asked about again: it was asked when it was written.
    `text` is the one just written, which that second yes agrees to."""
    from beeverforge.product.staging import requester_of
    from beeverforge.product.voice import (
        confirmation_request,
        manual_verify_question,
        routed_to_the_requirements,
    )

    who = {"asked_by": entry.get("asked_by", ""), "channel": entry.get("channel", ""),
           # THE SAME PERSON'S YES (ADR-0047 §4): staged under the first's key, for the
           # requester, in their conversation — whoever gave the first yes on their behalf
           "requester": requester_of(entry), "conversation": entry.get("conversation", "")}
    out: list[tuple[dict, str]] = []
    for r in results:
        marked = list(getattr(r, "manual_verify", None) or [])
        if marked and getattr(r, "ok", False) and getattr(r, "ref", "") and not getattr(
                r, "existed", False):
            out.append(({"kind": "manual_verify", "card": str(r.ref), "criteria": marked,
                         "number": number, **who},
                        "\n\n" + manual_verify_question(ref=str(r.ref), criteria=marked,
                                                          language=lang)))
    for r in results:
        routed = getattr(r, "routed", None)
        if routed:
            out.append((_the_routed_draft(routed, number, entry, who),
                        "\n\n" + routed_to_the_requirements(
                            title=routed["title"], kind=routed["kind"], language=lang)
                        + "\n\n" + confirmation_request(
                            title=routed["title"], must_be_true=_must_be_true(routed),
                            language=lang)))
    if cards or code_less:
        out.append(({"kind": "accept", "number": number, "cards": cards, "as_read": text,
                     "title": entry["answer"].draft.title, **who}, ""))
    return out


def _must_be_true(routed: dict) -> list[str]:
    return [str(c) for c in routed.get("criteria") or [] if str(c).strip()] or [
        str(routed.get("objective") or routed["title"])]


def _the_routed_draft(routed: dict, number: int, entry: dict, who: dict) -> dict:
    """A deliverable that belongs with the requirements, as a requirement draft staged for the
    person's yes — recorded through `propose` like any requirement, and opening no card."""
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    draft = RequirementDraft(title=routed["title"], why=str(routed.get("objective") or ""),
                             must_be_true=_must_be_true(routed))
    return {"kind": "draft", "document": True, "answer": ProductAnswer(ok=True, draft=draft),
            "from_requirement": number, "date": entry.get("date", ""),
            "source": entry.get("source", ""), **who}


def _chained(entries: list[dict]) -> dict:
    """`entries` as one staged question, the others waiting behind it: each entry's `then` is the
    next. A yes performs the entry and stages `then`; a no drops it and stages `then` too, so a
    question the person declines never loses the requirement's second yes (`staging.consume`)."""
    head, *rest = entries
    nxt = _chained(rest) if rest else None
    return {**head, "then": nxt} if nxt else dict(head)


def _confirm_manual_verify(project, entry, *, module, user, lang) -> str:
    """the requester's yes on a card whose criteria a person verifies (S3): written into the card
    by the tracker's own edit (`readiness.accept_manual_verify`); only then may it start."""
    result = module.accept_manual_verify(entry["card"], by=user)
    if not result.ok:
        return _refused(result, lang, project=project)
    from beeverforge.product.voice import manual_verify_accepted, manual_verify_already

    if getattr(result, "existed", False):
        # NOTHING WAS WRITTEN: somebody had accepted it already, and "noted" would be a claim
        return manual_verify_already(ref=entry["card"], language=lang)
    return manual_verify_accepted(ref=entry["card"], language=lang)


def _confirm_tl_answer(project, entry, *, module, user, lang) -> str:
    """The person's answer to the Tech Lead's question, given from the needs-action conversation
    (#1033): the module does what the sweep does for an answer on the card —
    the decision on the requirement, the answer on the card, the card requeued or resumed — and
    appends the Tech Lead's acknowledgement to the conversation."""
    from beeverforge.product.voice import tl_answer_said

    result = module.answer_the_tech_lead(entry, by=user)
    if not result.ok:
        return _refused(result, lang, project=project)
    already = getattr(result, "already", "")
    if already:
        return Already(tl_answer_said("already", language=lang, where=already))
    return tl_answer_said("given", language=lang, ack=getattr(result, "ack", "") or "")


def _confirm_file(project, entry, *, module, user, lang) -> str:
    """What a person shared, filed on their yes (K3): each file into the product's documents with
    its title, audience and provenance, and — for a card — cited on it through its door."""
    from beeverforge.product import shared_files
    from beeverforge.product.documents_view import doc_id
    from beeverforge.product.voice import files_filed

    filed, failed = shared_files.file_them(project, module, entry, by=user)
    card = str(entry.get("for_card") or "")
    cited = shared_files.cite_on_card(project, card, filed, by=user) if (card and filed) else None
    said = files_filed(filed=filed, failed=failed, card=card,
                       cited=cited is None or cited.ok,
                       why=getattr(cited, "why", "") if cited is not None else "", language=lang)
    on = [card] if (cited is not None and cited.ok) else []
    return Filings(said, filed=[{"id": doc_id(f.path), "name": f.title or f.name or f.path,
                                 "cards": list(on)} for f in filed])


def _confirm_instruct(project, entry, *, module, user, lang) -> str:
    """A card's instruction, written as the person's on their yes, and the ask to queue it (K3)."""
    from beeverforge.product import shared_files
    from beeverforge.product.voice import instruction_refused, instruction_written

    card = str(entry.get("number") or "").lstrip("#")
    text = str(entry.get("instruction") or "")
    if not text.strip():
        # NEVER A HEADER WITH NOTHING UNDER IT, and never "I wrote" for it
        return Unwritten(instruction_refused("empty", card=card, language=lang))
    told = shared_files.instruct_card(project, card, text, by=user,
                                      conversation=str(entry.get("conversation") or ""))
    if not told.ok:
        return Unwritten(instruction_written(card=card, written=False, why=told.why,
                                             language=lang))
    queued = shared_files.ask_to_queue(project, card, by=user)
    # NOTHING SAID BY THE TECH LEAD AND A REASON GIVEN: it was never asked (`ask_to_queue` says why)
    asked = bool(queued.said or queued.ok)
    return instruction_written(card=card, written=True, queued=queued.ok, first=text,
                               said=queued.said or queued.why, why=queued.why, asked=asked,
                               language=lang)


def _bare_ref(ref) -> str:
    from beeverforge.contracts.refs import canonical_ref

    return canonical_ref(ref).upper()


def _confirm_together(project, entry, *, module, user, lang) -> str:
    """SEVERAL PROPOSALS UNDER ONE YES (`engine._stage_together`): each part performed by its own
    executor, in the order shown, and what each did said and recorded card by card. A part that
    broke never loses the next one; what a part leaves to ask next — the cards past the bound, the
    ones the product's semaphore refused — is asked next, whole."""
    from beeverforge.product.voice import batch_broke
    said, rows, follow = [], [], []
    for part in [dict(p) for p in entry.get("parts") or [] if isinstance(p, dict)]:
        kind = str(part.get("kind") or "")
        before = _writes_so_far(module)
        try:
            done = _EXECUTORS[kind](project, part, module=module, user=user, lang=lang)
        except Exception:  # noqa: BLE001 — one part's write must never cost the others theirs
            log.exception("BEEVERFORGE_PRODUCT_TOGETHER_PART_BROKE project=%s act=%s — the other "
                          "parts go on", getattr(project, "name", "?"), kind)
            done = NotDone(batch_broke(language=lang))
        if kind != "batch" and _refused_for_contention(module, before):
            follow.append({k: v for k, v in part.items() if k != "next"})
            entry[_PUT_BACK] = True
        elif isinstance(part.get("next"), dict):
            follow.append(part["next"])
            entry[_PUT_BACK] = entry.get(_PUT_BACK) or bool(part.get(_PUT_BACK))
        mine = list(getattr(done, "performed", None) or []) or [_performed_row(part, done)]
        if kind != "batch" and any(r.get("written") for r in mine):
            wrote(module)
        rows += mine
        said.append(str(done))
    if follow:
        entry["next"] = follow[0] if len(follow) == 1 else {
            "kind": "together", "parts": follow, "channel": entry.get("channel") or "",
            "asked_by": entry.get("asked_by") or ""}
    text = "\n\n".join(said)
    stands = any(r.get("written") or r.get("unchanged") for r in rows)
    return _with_performed(text if stands else Refused(text), rows)


def _confirm_session(project, entry, *, module, user, lang) -> str:
    """AN ACT ONLY A SESSION STAGES (#1276): a proposal with its cards, an agreement to a written
    requirement, a delivery answered. Its own executor over the module's verbs
    (`roles/door_acts.py`), staged, confirmed and performed by this one path like every other."""
    from beeverforge.roles import door_acts

    return door_acts.perform(project, entry, module=module, user=user, lang=lang)


def _confirm_batch(project, entry, *, module, user, lang) -> str:
    """SEVERAL DECISIONS OF ONE KIND, ON ONE YES (the call of 2026-12-12): each item performed by
    its own act's executor — what a card waits for through `correct_split`, a close through
    `close_card`: each card's own door, with its own note that the decision was the person's — and
    what each did said card by card.

    A FAILURE ON ONE CARD NEVER LOSES THE OTHERS. An item its door refused, or whose write raised,
    is said with its reason and what to do about it, and the next item is written all the same;
    an item the product's semaphore refused (`_refused_for_contention`) is staged again under the
    same key (`next`), so the person's next yes writes it. Nothing written at all is a refusal —
    the one word every refused card shared, or none — so a click is told `refused`, never
    `done`."""
    from beeverforge.product.voice import batch_broke, batch_written

    kind = str(entry.get("of") or "")
    run = _EXECUTORS.get(kind)
    items = [i for i in entry.get("items") or [] if isinstance(i, dict)]
    if run is None or run is _confirm_batch or not items:
        log.error("BEEVERFORGE_PRODUCT_BATCH_UNREADABLE project=%s act=%r items=%d — a yes found "
                  "a batch it cannot perform; nothing was written", getattr(project, "name", "?"),
                  kind, len(items))
        return NotDone(batch_written(kind, written=[], failed=[], language=lang))
    written: list[tuple[str, str]] = []
    failed: list[tuple[str, str]] = []
    refusals: list[str] = []
    unread: list[tuple[str, str]] = []
    busy: list[dict] = []
    for item in items:
        card = str(item.get("number") or "")
        before = _writes_so_far(module)
        try:
            said = run(project, item, module=module, user=user, lang=lang)
        except Exception:  # noqa: BLE001 — one card's write must never cost the others theirs
            log.exception("BEEVERFORGE_PRODUCT_BATCH_ITEM_BROKE project=%s act=%s card=%s — the "
                          "other cards go on", getattr(project, "name", "?"), kind, card)
            failed.append((card, batch_broke(language=lang)))
            refusals.append("")
            continue
        if _refused_for_contention(module, before):
            busy.append(item)
        elif isinstance(said, Unread):
            unread.append((card, str(said)))
        elif isinstance(said, Refused | NotDone):
            failed.append((card, str(said)))
            refusals.append(str(getattr(said, "refusal", "") or ""))
        else:
            # the sentence itself, so a card found unchanged is recorded so (`Already`)
            written.append((card, said))
            if _written(said):
                # EACH CARD THE BATCH WROTE IS A WRITE OF THE TURN, counted as it is written
                # (#1016): the batch runs the table's executors itself, so it counts them as
                # `confirm` does — a Stop heard at a later card ends the batch there, and the line
                # it says knows that the cards already written stay
                wrote(module)
    if busy:
        # STAGED AGAIN FOR THE NEXT YES: `confirm` stages what an executor leaves in `next` — PUT
        # BACK, as a single act refused for contention is (`_PUT_BACK`)
        entry["next"] = {**{k: v for k, v in entry.items()
                            if k not in ("next", "items", "more", "staged_at", _PUT_BACK)},
                         "items": busy, "more": []}
        entry[_PUT_BACK] = True
    log.info("BEEVERFORGE_PRODUCT_BATCH_WRITTEN project=%s act=%s written=%d refused=%d unread=%d "
             "busy=%d", getattr(project, "name", "?"), kind, len(written), len(failed),
             len(unread), len(busy))
    said = batch_written(kind, written=written, failed=failed, unread=unread,
                         busy=[str(i.get("number") or "") for i in busy], language=lang)
    # WHAT IT PERFORMED, CARD BY CARD, in the order the cards were written (the sandbox check of
    # 2026-12-12): the role reads it at its next turn as the platform's record of each write
    from beeverforge.contracts.refs import ref_label
    from beeverforge.product.voice import batch_busy

    rows = ([{"act": kind, "card": ref_label(card), "written": _written(s),
              "unchanged": isinstance(s, Already), "said": str(s)} for card, s in written]
            + [{"act": kind, "card": ref_label(card), "written": False, "unchanged": False,
                "said": s} for card, s in [*failed, *unread]]
            + [{"act": kind, "card": ref_label(i.get("number")), "written": False,
                "unchanged": False, "said": batch_busy(language=lang)} for i in busy])
    if written:
        return _with_performed(said, rows)
    words = set(refusals)
    return _with_performed(Refused(said, refusal=next(iter(words)) if len(words) == 1 else ""),
                           rows)


#: Set on a batch whose cards the product's semaphore refused (`_confirm_batch`): its `next` is
#: those cards PUT BACK under the person's yes, not a new question, and `confirm` stages it so.
_PUT_BACK = "_put_back"


def _bare_id(decorated: str) -> str:
    return str(decorated or "").strip("<@>")


#: kind → what performing it means. The DEFAULT is the draft, not a refusal: the original chain
#: ended with a bare `if waiting and is_yes(...)`, so an entry whose kind nobody typed is a
#: requirement draft. Changing that here would silently stop writing requirements.
_EXECUTORS = {
    "file": _confirm_file,
    "instruct": _confirm_instruct,
    "queue": _confirm_queue,
    "defect": _confirm_defect,
    "ticket": _confirm_ticket,
    "reorder": _confirm_reorder,
    "accept": _confirm_accept,
    "drop": _confirm_drop,
    "supersede": _confirm_supersede,
    "decision": _confirm_decision,
    "close": _confirm_close,
    "align": _confirm_align,
    "waits": _confirm_waits,
    "correct": _confirm_correct,
    "adjust": _confirm_adjust,
    "accept_change": _confirm_accept_change,
    "fact": _confirm_fact,
    "breakdown": _confirm_breakdown,
    "refine": _confirm_refine,
    "manual_verify": _confirm_manual_verify,
    "tl_answer": _confirm_tl_answer,
    "tests": _confirm_tests,
    "batch": _confirm_batch,
    "together": _confirm_together,
    "session": _confirm_session,
}

#: THE PROPOSALS A CARD'S OWN REQUESTER MAY SAY YES TO, though no allowlist names them (#448). The
#: yes here is not "may this person make the role write" but "is this their card": another pass on
#: the change THEY asked for, judged by the one person who tried it — `withdraw_card`'s rule for the
#: card's own controls (#384), asked of the module that reads the card (`may_send_back`). Every
#: other kind still needs an approver. Its other half since slice 3: their "that's it" on it.
_THE_REQUESTERS_OWN = frozenset({"adjust", "accept_change", "instruct"})


def _their_own_files(entry: dict, user: str) -> bool:
    """Filing what THEY shared (K3): every file of the act was sent by this person, here. A guest is
    nobody (`is_guest`): the chat user an add-on could not map to a person files nothing on their
    own word."""
    from beeverforge.product.speaker import is_guest

    files = entry.get("files") or []
    return (str(entry.get("kind") or "") == "file" and bool(user) and not is_guest(user)
            and bool(files) and all(str(f.get("shared_by") or "") == user for f in files))


def _their_delivery_did_not_work(entry: dict, user: str) -> bool:
    """Whether this is a defect a delivery's OWN REQUESTER staged by saying it did not work, and
    this yes is theirs (#448 slice 5) — the other proposal, beside `_THE_REQUESTERS_OWN`, that no
    allowlist needs to name.

    THE SAME RULE AS ANOTHER PASS, AND A SMALLER ACT. The requester may send their own change back
    for a pass, which spends; a defect linked to what was delivered to them lands in Backlog and
    spends nothing until a person promotes it (ADR-0019 §5). Whose delivery it was is settled when
    it is staged — the acceptance they answered names its requester (`engine._a_defect_for_what_
    did_not_work`) — and the yes must be the person it was staged for. Anybody else's "it did not
    work" is staged like any other report, for an approver's yes."""
    return (str(entry.get("kind") or "") == "defect" and bool(entry.get("linked"))
            and bool(entry.get("their_delivery")) and _is_requester(entry, user))


def _their_own_draft(entry: dict, user: str) -> bool:
    """Whether this is a requirement draft the person asked for and this yes is THEIRS (#1012).

    ADR-0047 §4 (amended): the first yes writes `proposed` text that promises nothing, and the
    person who asked gives it whether or not an allowlist names them — otherwise a client was shown
    the buttons and refused at every yes, and conversations ended with nothing recorded. The
    acceptance (the second yes) keeps asking `may_act`. A guest is nobody: `is_guest`."""
    from beeverforge.product.speaker import is_guest

    return (str(entry.get("kind") or "") == "draft" and bool(user) and not is_guest(user)
            and _is_requester(entry, user))


def not_theirs_to_refuse(project, entry: dict, user: str) -> str:
    """The refusal of this person's NO to a question that is somebody else's alone — "" when the
    usual rule of a no decides (an admin, or the requester taking their own proposal back).

    ONE QUESTION IS THE REQUESTER'S ALONE, YES AND NO (#1085, review): what was asked about a card
    a person verifies. `_may_say_yes` refused an admin's yes, and an admin's no was taken: it
    dropped the question, nothing asked again, and the card stayed held at the start
    (`readiness.MANUAL_UNACCEPTED`). Asked by the typed no (`engine.settle`) and by the clicked one
    (`answer_staged`), before either drops anything."""
    asked_of_another = (str(entry.get("kind") or "") == "manual_verify"
                        and not _their_own_question(entry, user))
    if asked_of_another:
        from beeverforge.product.voice import manual_verify_not_theirs

        return manual_verify_not_theirs(ref=str(entry.get("card") or ""),
                                        language=getattr(project, "language", None))
    return ""


def _their_own_question(entry: dict, user: str) -> bool:
    """Whether this is the question about a card verified by hand that was asked of THIS person,
    the requester of the work (S3): whoever asked for it is the one who may start it that way,
    whether or not an allowlist names them. A guest is nobody."""
    from beeverforge.product.speaker import is_guest

    return (str(entry.get("kind") or "") == "manual_verify" and bool(user)
            and not is_guest(user) and _is_requester(entry, user))


def _their_own_answer(entry: dict, user: str) -> bool:
    """Whether this is the answer to the Tech Lead's question that THIS person gave in their own
    needs-action conversation (flow v2 lot 5): the one asked is the one who confirms what they
    said, whether or not an allowlist names them. A guest is nobody."""
    from beeverforge.product.speaker import is_guest

    return (str(entry.get("kind") or "") == "tl_answer" and bool(user) and not is_guest(user)
            and _is_requester(entry, user))


def _asked_them(project, entry: dict, user: str) -> bool:
    """Whether the needs-action conversation the answer `entry` was given in asked `user`."""
    from beeverforge.product import action_sessions

    item = action_sessions.session_of(project, str(entry.get("thread") or ""))
    return item is not None and action_sessions.is_the_person_asked(project, item, user)


def _not_the_person_asked(project) -> str:
    from beeverforge.product.voice import tl_answer_said

    return tl_answer_said("not_yours", language=getattr(project, "language", None))


def _may_say_yes(project, entry: dict, user: str, *, via: str, module=None) -> str:
    """The refusal of this person's yes before anything is consumed — "" when it may go ahead.
    AUTHZ BEFORE POP, as `confirm` says: asked of the entry the caller read."""
    from beeverforge.product.module import may_act, unauthorized_message

    if str(entry.get("kind") or "") == "session":
        # THE ACT'S OWN RULE (#1276): whose answer a delivery takes is not who may agree
        from beeverforge.roles import door_acts

        return door_acts.refused(project, entry, user, via=via, module=module)
    if str(entry.get("kind") or "") == "manual_verify" and not _their_own_question(entry, user):
        # ONLY THE REQUESTER ANSWERS IT (#1085), an admin included: whoever asked for the work is
        # the one who says it may start with a person verifying it, and nobody says it for them
        from beeverforge.product.voice import manual_verify_not_theirs

        return manual_verify_not_theirs(ref=str(entry.get("card") or ""),
                                        language=getattr(project, "language", None))
    if str(entry.get("kind") or "") == "tl_answer":
        # THE PERSON ASKED, AND NOBODY ELSE — AN ADMIN INCLUDED (#1094): the answer is theirs to
        # give the Tech Lead, so the yes that sends it is theirs too
        return "" if _their_own_answer(entry, user) and _asked_them(project, entry, user) else (
            _not_the_person_asked(project))
    if may_act(project, user, via=via):
        return ""
    if _their_delivery_did_not_work(entry, user):
        return ""
    if (_their_own_draft(entry, user) or _their_own_question(entry, user)
            or _their_own_answer(entry, user) or _their_own_files(entry, user)):
        return ""
    if str(entry.get("kind") or "") in _THE_REQUESTERS_OWN and user:
        if module is None:
            from beeverforge.product.module import ProductModule

            module = ProductModule(project, via=via)
        asks = getattr(module, "may_send_back", None)
        if callable(asks) and asks(str(entry.get("number") or ""), user):
            return ""
        from beeverforge.product.voice import accept_change_said, adjust_said, instruction_refused

        if entry.get("kind") == "instruct":
            # NOT "nothing was sent back": they tried to instruct a card, not to send one back
            return instruction_refused("not_yours", card=str(entry.get("number") or ""),
                                       language=getattr(project, "language", None))
        # THE REFUSAL OF THE ACT THEY TRIED, never another's: "nothing was sent back" to a yes
        said = accept_change_said if entry.get("kind") == "accept_change" else adjust_said
        from beeverforge.product.module import approvers_of

        return said("not_yours", ref=str(entry.get("number") or ""),
                    language=getattr(project, "language", None), approvers=approvers_of(project))
    return unauthorized_message(project)


def confirm(project, *, key: str, entry: dict, fingerprint: str = "", module, user: str,
            lang=None, on_it=None, via: str = "api", restated: str = "") -> str:
    """A person said yes to what is staged at `key`. Returns what to say back.

    `may_act` → `consume` (compare-and-swap) → perform → compose, in that order and never another.

    `via` is the transport the yes arrived through — provenance for the gate, never permission
    (`may_act` documents why). Defaulted like `may_act` is, so the chat callers keep saying what
    they said; the worker hands down what the panel sent, so an approval typed there is no longer
    recorded as a Slack one.

    AUTHZ BEFORE POP. An unauthorised "yes" must not consume the proposal — the actual approver's
    later yes still has to find it. (The tech-lead's action path learned this the same way.) Two
    questions, in this order: may this person make the role write at all (`may_act`), and is this
    proposal theirs to confirm (`not_theirs`) — the requester's own, or one an admin may accept on
    their behalf because the product says so.

    `entry` is what the CALLER read and judged, and it is what gets swapped out: `consume` compares
    identity, so a proposal staged during the receipt or the judge cannot be performed by a yes
    that was shown, and approved, something else. `fingerprint` carries what a CLICK verified two
    round-trips earlier, because a check that does not travel to the act is not a check.

    THE RECEIPT GOES FIRST, before the authorisation and before the write. Every branch below
    reaches a checkout, the client's board or an agent — `align` runs two checkouts and a model
    call — and the person has just approved something irreversible. None of the branches said
    anything first, so a yes bought minutes of silence at the exact moment somebody most needs to
    know they were heard: the platform's standing invariant is that a stall self-heals or speaks,
    never a quiet nothing.
    """
    if on_it is not None:
        on_it()
    # AN APPROVER — or, for the requester's own proposals, the card's requester (#448)
    refusal = _may_say_yes(project, entry, user, via=via, module=module)
    if refusal:
        return refusal

    from beeverforge.product.staging import NotRecorded, consume

    # BOUND TO THE REQUESTER, AND STILL BEFORE THE POP (#266 slice 4, ADR-0047 §4, ADR-0051 D11).
    # The allowlist says who may make the role write at all; this says whose proposal it is. In a
    # room every admin's "sim" confirmed whatever was staged, so one person's draft was written on
    # somebody else's word. Refused out loud, and the proposal stays staged for its requester.
    refused = not_theirs(project, entry, user)
    if refused:
        return refused

    # exactly the entry the caller read and judged, and None when anything replaced it since. The
    # old shape popped by KEY — so a proposal staged during the receipt or the judge was written
    # from by a yes that had been shown, and had approved, something else.
    try:
        performed = consume(key, entry, fingerprint=fingerprint, project=project, by=user,
                            approved=True)
    except NotRecorded:
        from beeverforge.product.voice import yes_not_recorded

        return Refused(yes_not_recorded(language=lang))
    if performed is None:
        from beeverforge.product.voice import proposal_already_handled

        return proposal_already_handled(language=lang)

    # WHAT THE TURN IS DOING NOW, where a surface can show it (#395) — once the yes is this
    # person's and the proposal is theirs to perform, so a refused or late yes is never shown as a
    # write under way. The write is the slow part: a checkout, the client's board, an agent.
    from beeverforge.product.progress import stage

    stage("writing")
    if restated and str(performed.get("kind") or "") == "instruct":
        # THE PERSON'S YES POINTED AT THEIR OWN MESSAGE ("as stated in my previous message"): what
        # is written is that message, read from the conversation by the caller (the live defect of
        # 2026-12-12) — never the role's rendering of it
        performed = {**performed, "instruction": restated}
    run = _EXECUTORS.get(str(performed.get("kind") or ""), _confirm_draft)
    before = _writes_so_far(module)
    said = run(project, performed, module=module, user=user, lang=lang)
    # A BATCH KEEPS ITS OWN ACCOUNT, card by card (`_confirm_batch`): read whole here, one card the
    # semaphore refused before others were written would stage the written ones again
    if str(performed.get("kind") or "") != "batch" and _refused_for_contention(module, before):
        # A YES IS NEVER LOST TO CONTENTION (#269 slice 3, ADR-0051 D10). The write waited for
        # the product's semaphore and did not get it, or the write sequence kept moving past every
        # round — nothing was written, and the person was told to ask again. The proposal was
        # already consumed, so "ask again" meant describing it all over: what they confirmed was
        # in no record and in no staging. It waits again, as it was — the check's sequence
        # included, so the next yes re-checks everything saved since — and that yes writes it.
        from beeverforge.product import stop
        from beeverforge.product.staging import remember

        again = {k: v for k, v in performed.items() if k != "next"}
        # PUT BACK, NOT STAGED (#1016): a Stop pressed meanwhile does not lose the yes either —
        # this is the proposal the person already had, and the staging door's stop is not its
        with stop.holding(None):
            return PutBack(remember(key, again, lang=lang, project=project) + said)
    some_put_back = bool(performed.pop(_PUT_BACK, False))
    # WHAT THIS YES PERFORMED, card by card, travels on its sentence (the sandbox check of
    # 2026-12-12): a batch said its own (`_confirm_batch`), and any other act is one row
    if not getattr(said, "performed", None):
        said = _with_performed(said, [_performed_row(performed, said)])
    # A YES THAT WAS CARRIED OUT IS A WRITE (#1016). Counted HERE, where every executor of the
    # table runs (and, card by card, in the batch that runs them itself), so an executor written
    # tomorrow cannot forget it, whatever door its writes go through: a Stop heard after a close —
    # at the second yes staged just below — said "nothing was recorded" over a card already
    # closed. WRITTEN AS WHAT IT PERFORMED SAYS (`_written`): an act refused or broken, one that
    # found it already so, or one after which nothing was written is the platform's record of no
    # write, and the line a stopped turn says agrees with it. (An act a Stop ends part-way is
    # counted by the doors it went through; the yes itself was recorded when it was taken.)
    for row in getattr(said, "performed", None) or ():
        row.setdefault("by", user)   # WHOSE YES, kept with what it did (`facts.render_written`)
    if any(row.get("written") for row in getattr(said, "performed", None) or ()):
        wrote(module)
    # THE SECOND YES IS STAGED BY THE FIRST (ADR-0047). An executor that leaves `next` on what it
    # performed is asking the conversation one more question; it waits under the same key, so the
    # person's next yes finds it exactly where this one was found.
    follow = performed.get("next") or performed.get("then")
    if isinstance(follow, dict) and follow:
        from beeverforge.product import stop
        from beeverforge.product.staging import remember

        try:
            if some_put_back:
                # A BATCH'S CARDS THE SEMAPHORE REFUSED ARE PUT BACK, NOT STAGED (#1016), as a
                # single act refused for contention is: a Stop pressed meanwhile does not lose the
                # person's yes to them
                with stop.holding(None):
                    remember(key, follow, lang=lang, project=project)
            else:
                remember(key, follow, lang=lang, project=project)
        except Exception:  # noqa: BLE001 — THE ACT IS DONE: raised, it was told as "try again"
            log.exception("BEEVERFORGE_PRODUCT_NEXT_UNSTAGED project=%s: what the yes did stands "
                          "and is said; what it asks next could not be staged",
                          getattr(project, "name", "?"))
    # THE CASE IS FILED with what the executor said — the ref and the URL a person can follow.
    from beeverforge.product import case as _case
    _case.hook("filed", project, key, performed, said=said)
    return said


def wrote(module) -> None:
    """An act this turn carried out, counted where every executor of the confirmation's table
    runs (`confirm`), whatever its writer: the doors the act went through count it too, and an
    executor written tomorrow is counted here even if its door does not. Counted on the turn
    (`stop.wrote`, what the line a stopped turn says reads) and on the module. A module that
    cannot be written on (a stand-in) keeps no count."""
    from beeverforge.product import stop

    stop.wrote()
    try:
        vars(module).setdefault("_write_outcomes", []).append("written")
    except TypeError:
        pass


def _writes_so_far(module) -> int:
    """How many writes this module has counted so far, whatever became of them
    (`ProductModule._checked_write`, and the acts `wrote` counts) — 0 for a module that keeps no
    count, a double's."""
    return len(vars(module).get("_write_outcomes") or ()) if hasattr(module, "__dict__") else 0


def _refused_for_contention(module, before: int) -> bool:
    """Whether the act just performed wrote NOTHING because the product's semaphore refused it —
    its first write refused for contention, and none after it written."""
    outcomes = list((vars(module).get("_write_outcomes") or ()) if hasattr(module, "__dict__")
                    else ())[before:]
    return bool(outcomes) and outcomes[0] == "refused" and "written" not in outcomes


def _stamped_on_the_cards(module, entry, cards, user: str, head: str, lang, project) -> str:
    """The acceptance sentence, plus where it was written for whoever picks the card up."""
    from beeverforge.product.voice import acceptance_not_stamped, acceptance_stamped

    try:
        results = module.stamp_acceptance(
            entry["number"], cards, actor=user, requester=_bare_id(entry.get("asked_by", "")),
            where=_where_it_came_from(project, entry.get("channel", "")))
    except Exception:  # noqa: BLE001 — the promise is written; this is the visible copy
        log.error("BEEVERFORGE_PRODUCT_ACCEPTANCE_NOT_STAMPED project=%s req=%s — the agreement "
                  "stands and the cards do not show it", getattr(project, "name", "?"),
                  entry.get("number"), exc_info=True)
        results = []
    done = [r.ref for r in results if getattr(r, "ok", False)]
    if done:
        return head + "\n\n" + acceptance_stamped(cards=done, language=lang)
    return head + "\n\n" + acceptance_not_stamped(language=lang)


# ── the acceptance's second act ──────────────────────────────────────────────────────────────────

def _also_broke_it_down(number: int, user: str, head: str, lang, project, *,
                        entry: dict | None = None) -> str:
    """The acceptance sentence, plus the breakdown it starts (#563 slice 18b, ADR-0051 D18).

    STARTED, NEVER RUN HERE. The breakdown ran in this process — the worker's activity, or the
    panel's for a click — while the panel's own acceptance started `ProductBreakdownWorkflow` under
    one id per requirement, and nothing shared told the two apart: accepting from the panel while
    the conversation said yes broke the requirement down twice. Both start the same workflow now,
    and the engine runs one of it at a time. The conversation the staged entry was asked in, and
    who asked (as `_whose` reads them), go with it: that conversation is told what was filed when
    it ends (`breakdown_told`), and the delivery loop is announced there.

    THE BREAKDOWN MUST NEVER BE ABLE TO COST THE AGREEMENT. The promise is already written and
    pushed when this runs, so an engine that does not answer ends with the client still told,
    plainly, that the requirement is agreed — what still holds before what did not happen."""
    from beeverforge.product import breaking
    from beeverforge.product.staging import requester_of
    from beeverforge.product.voice import breakdown_begun

    entry = entry or {}
    conversation = str(entry.get("conversation") or "")
    try:
        # `asked_for=False`: this is the acceptance's own second act and nobody typed a request for
        # it — the one fact that lets the module refuse a reading of the code (#182)
        how = breaking.start_now(project, number, actor=user, asked_for=False,
                                 conversation=conversation, room=str(entry.get("channel") or ""),
                                 requester=requester_of(entry), language=lang or "")
    except Exception:  # noqa: BLE001 — the promise is written; this is a courtesy on top of it
        # ERROR, AND UNDER ITS OWN CODE: wide enough to swallow a renamed workflow, and the grep
        # that finds it at runtime
        log.error("BEEVERFORGE_PRODUCT_AUTOBREAK_FAILED project=%s req=%s — the acceptance stands "
                  "and no work was filed", getattr(project, "name", "?"), number, exc_info=True)
        said = _said(lang)
        return (f"{head}\n\n{said['no_breakdown']}{said['no_breakdown_now']}"
                f"{said['agreement_holds']}")
    if how == breaking.WAITS:
        # AGREED NOW, BROKEN DOWN LATER (#992): the product started before its code, so the
        # acceptance stands and the cards wait for the code repository they would be worked in —
        # or for the box proof of onboarding after a created first source
        from beeverforge.product.before_code import breakdown_wait
        from beeverforge.product.voice import breakdown_waits_for_code

        return head + "\n\n" + (breakdown_wait(project, number, lang)
                                   or breakdown_waits_for_code(number=number, language=lang))
    from beeverforge.product.plans import BROKEN_DOWN

    _requirement_moved(project, number, BROKEN_DOWN)
    return head + "\n\n" + breakdown_begun(number=number, running=how == breaking.RUNNING,
                                           language=lang)


def breakdown_told(project, number: int, results, *, asked_for: bool, module=None,
                   language: str | None = None) -> str:
    """What a breakdown filed, as the conversation that started it is told when it ends (#563 slice
    18b, ADR-0051 D18 item 3) — the sentences the turn and the acceptance answered with while each
    ran the breakdown in its own process, unchanged. `results` is `break_down`'s list, None for a
    breakdown that did not finish; `module` names the board's columns, built here when not handed
    one;
    `language` is the conversation's, the project's when not given.

    Two shapes, and they are not the same news:
      - a person asked (`asked_for`): the breakdown sentence, which says what landed, what was
        already there, what failed and why — the module's refusal of an unagreed requirement too;
      - an acceptance's second act: the same sentence when something landed, or when a card only
        its writer can mend is asked for again or told to the operators (`retry`, `notice`); the
        module's own refusal of a reading of the code (#182); and otherwise that nothing was
        filed, that the agreement holds, and that asking again retries."""
    lang = language or getattr(project, "language", None)
    if results is None:
        # IT DID NOT FINISH, AND MAY HAVE FILED SOME (review of #619): never "nothing was filed"
        from beeverforge.product.voice import breakdown_did_not_finish

        return breakdown_did_not_finish(number=number, agreed=not asked_for, language=lang)
    if gone := next((r for r in results if getattr(r, "no_longer_stands", False)), None):
        # said once, as the writer said it (`prepared.standing`)
        return _client_detail(str(gone.detail), lang, project=project, refused=True)
    if any(getattr(r, "nothing_to_build", False) for r in results):
        # THE MODULE'S OWN REFUSAL, NEVER COUNTED AS A CARD: `ok` with no ref, so the breakdown
        # sentence would have announced "virou 1 tarefa" over it
        from beeverforge.product.voice import nothing_to_build

        return nothing_to_build(number=number, language=lang)
    waiting = next((r for r in results if getattr(r, "waits_for_code", False)), None)
    if waiting is not None:
        # THE SINK'S OWN WAIT (#992), said as the module said it — never "nothing was filed"
        return str(getattr(waiting, "detail", "") or "")
    # A CARD ONLY ITS WRITER CAN MEND is asked for again, or told to the operators: never "ask me
    # to break it down again" over it, which would hand the person what is not theirs to do
    if asked_for or any(getattr(r, "ok", False) or getattr(r, "retry", False)
                        or getattr(r, "notice", "") for r in results):
        if module is None:
            from beeverforge.product.module import ProductModule

            module = ProductModule(project, via="api")
        return _with_the_documents(
            _breakdown_reply(results, number, "", lang, project=project,
                             backlog=_board_word(module, "backlog")), results)
    failed = [r for r in results if not getattr(r, "ok", False)]
    detail = _why(failed[0], lang, project=project) if failed else ""
    said = _said(lang)
    return _with_the_documents(
        said["no_breakdown"] + (f": {detail}" if detail else said["no_breakdown_now"])
        + said["agreement_holds"], results)


def _refine_reply(result, number: str, name: str, lang=None, project=None) -> str:
    """What the client reads after a ticket was given something testable to be judged against.

    Composed from the real `WriteResult`, like every other write reply — the agent never narrates
    this (ADR-0028). Three outcomes, three sentences: written, already had criteria, failed.

    THE REFUSAL POINTS SOMEWHERE. It is still a refusal — this act unblocks a card with nothing
    written, and amending criteria somebody may already be working from is a different risk that
    costs a model call and changes what gets built. But it now names that other act, because a
    refusal with no alternative reads as "this cannot be done", and the person who hit it in
    production was holding exactly the card the other act was built for.

    THE FOURTH TWO-WRITE BRANCH, and the one left out when `close`, `defect` and `align` learned
    the rule. `refine` writes the criteria and then comments to say who wrote them, and the comment
    failing comes back as a SUCCESS carrying the module's own sentence about it. This line
    announced the comment regardless AND put that sentence where the count goes, so the client read
    a denial and an assertion of the same note eight words apart.
    """
    head = f"{name}: " if name else ""
    if not result.ok:
        return _refused(result, lang, project=project, head=head)
    if getattr(result, "existed", False):
        from beeverforge.product.voice import refine_refused

        return Already(head + refine_refused(number=number, language=lang))
    from beeverforge.product.voice import criteria_written

    # the count is shown only when there is a count: the same field carries the residue instead
    # whenever the second write failed, and `_unfinished` is the one reading that tells them apart.
    # Through the sanitiser even on SUCCESS — every detail a client reads is sanitised, with no
    # exception anybody has to remember.
    residue = _unfinished(result)
    return _still_to_say(
        head + criteria_written(
            number=number, noted=not residue,
            measure="" if residue else _client_detail(result.detail, lang, project=project),
            language=lang),
        result, lang, project=project)


def _breakdown_reply(results, number: int, name: str, lang=None, project=None, *,
                     backlog: str = "", marked: bool = True) -> str:
    """What the client reads after a requirement was broken into tasks.

    BOTH failure branches pass through `_client_detail` (`_why`): the guard that found the second
    one is the reason it exists — four sites were sanitised by hand and this fifth, inside a reply
    builder rather than a handler branch, was missed. A per-site fix would have shipped looking
    complete.

    AND `ok` IS THREE OUTCOMES HERE, NOT ONE — the FIFTH two-write branch, and the last to learn the
    rule `close`, `defect`, `align` and `refine` share. `_file_one` creates the issue and then
    places it on the board, and it reports the placement failing as a SUCCESS carrying a sentence
    written for the client (no Backlog column, no card for the issue, no Status field, a refused
    `item-edit` — all real). It also returns EARLY, having placed nothing, when an issue with that
    title already exists. Both were announced as "estão no Backlog", about cards that have no
    column — invisible to `readiness` and `propose_queue`, which match the column exactly and have
    no else-branch, so the role can never surface that work again.

    So: the residue goes through `_still_to_say`, like every other two-write branch. The card that
    was already there needs the reply ITSELF to say so, because `_unfinished` stays deliberately
    quiet on `existed` — the same split `defect_filed(existed=True)` makes one layer up.

    A FRONT NOT FILED IS SAID IN ONE SUMMARY (#487): when the results carry their fronts
    (`WriteResult.front`), "k of n filed", each front not filed with its cause, and the fronts filed
    waiting on it — `_summary`. A row that carries no front (an older worker's) is said as before.
    """
    from beeverforge.product.voice import breakdown_routed, column_said, parts_already_there
    from beeverforge.product.voice import parts_have_cards as have_cards

    head = f"{name}: " if name else ""
    # A PART A PERSON NAMED THAT TURNED OUT TO HAVE ITS CARD (`product/lacking.py`) is said by name,
    # with the card: "already split into tasks" answers another question
    carried = [(r.part, r.ref) for r in results
               if r.ok and r.ref and getattr(r, "existed", False) and getattr(r, "part", "")]
    if carried and len(carried) == len(results):
        return head + have_cards(carried, number=number, language=lang)
    if carried:
        others = [r for r in results if not (r.ok and getattr(r, "part", "")
                                             and getattr(r, "existed", False))]
        return (_breakdown_reply(others, number, name, lang, project, backlog=backlog,
                                 marked=marked)
                + "\n\n" + parts_already_there(carried, language=lang))
    # A FRONT THAT WAS A DELIVERABLE FOR THE REQUIREMENTS AND NOT A CARD (S3) is said in its own
    # sentence, and is never counted among the cards
    routed = [r for r in results if getattr(r, "routed", None)]
    if routed:
        cards = [r for r in results if not getattr(r, "routed", None)]
        said_of_them = breakdown_routed([r.routed["title"] for r in routed],
                                        [r.routed["kind"] for r in routed], language=lang)
        if not cards:
            return head + said_of_them
        return _breakdown_reply(cards, number, name, lang, project, backlog=backlog,
                                marked=marked) + " " + said_of_them
    failed = [r for r in results if not r.ok]
    if _in_one_summary(failed, results):
        return _summary(results, head, lang, project=project)
    # EVERY FRONT THAT WAS NOT OPENED, each in its own sentence (#576): the first alone was said,
    # and a front held because the one it builds on was refused went unnamed behind it
    told = list(dict.fromkeys(_why(r, lang, project=project) for r in failed))
    if failed and len(failed) == len(results):
        return head + " ".join(told)
    if not results:
        # no drafts and no errors: the breakdown ran and produced nothing. Counting that as "virou
        # 0 tarefas" and announcing the Backlog was the shape this whole function is being fixed
        # for — a sentence about cards that do not exist.
        return head + _said(lang)["no_task"].format(number=number)

    landed = [r for r in results if r.ok]
    already = [r for r in landed if getattr(r, "existed", False)]
    fresh = [r for r in landed if not getattr(r, "existed", False)]
    # a card this call filed AND placed. The board refusing the placement comes back as `ok` with a
    # sentence, and `_unfinished` is the one reading that tells a residue from a measure.
    placed = [r for r in fresh if not _unfinished(r)]

    said = _said(lang)
    # A CARD THAT WAS THERE IS NAMED ONCE, in its own sentence below, not also in this list: this
    # turn made the others
    made = fresh or landed
    listed = ", ".join(r.ref for r in made if r.ref)
    noun = said["task"][0 if len(made) == 1 else 1]
    tail = f": {listed}" if listed else ""
    # nothing was created and nothing was moved: "became" would claim this turn did something
    # THE EMPHASIS IS THE CONVERSATION'S: the catalog's surfaces print it as literal asterisks
    # (`breakdown_outcome`, `test_the_layer_does_not_learn_a_transport`)
    count = f"**{len(made)}**" if marked else str(len(made))
    out = head + said["became" if fresh else "already_split"].format(
        number=number, count=count, noun=noun, tail=tail)
    if placed:
        n = 0 if len(placed) == 1 else 1
        where = (said["it_is"][n] if len(placed) == len(landed)
                 else f"{', '.join(r.ref for r in placed if r.ref)} {said['is'][n]}")
        # THE BACKLOG AS THIS BOARD CALLS IT (#502): the cards are in its `Pendências`, not in a
        # column the platform names and the person's board does not have
        out += said["in_backlog"].format(where=where, them=said["them"][n],
                                         backlog=column_said(backlog, "backlog"))
    if already and fresh:
        n = 0 if len(already) == 1 else 1
        existed, stays, was = (words[n] for words in said["existed_words"])
        out += said["existed"].format(refs=", ".join(r.ref for r in already if r.ref),
                                      existed=existed, stays=stays, was=was,
                                      it=said["them"][n])
    # the module's own sentence about the cards it could not place, said to the person it was
    # written for. First result only, like the failure line below: one voice per outcome — so when
    # the batch has siblings that DID land, the cards it is about have to be named, or the client
    # reads a caveat with no subject and cannot tell which of them to go and look at.
    out, unplaced = _about_the_unplaced(out, fresh, landed, lang)
    if unplaced is not None:
        out = _still_to_say(out, unplaced, lang, project=project)
    if failed:
        out += said["not_registered_some"].format(n=len(failed)) + " ".join(told)
    return out


def _about_the_unplaced(out: str, fresh, landed, lang) -> tuple[str, object]:
    """`out`, and the first card filed and not placed — whose sentence the module wrote for the
    person, said through `_still_to_say` — or None. First result only, like the failure line: one
    voice per outcome — so when the batch has siblings that DID land, the cards it is about are
    named, or the client reads a caveat with no subject and cannot tell which to go and look at."""
    unplaced = [r for r in fresh if _unfinished(r)]
    if not unplaced:
        return out, None
    if len(landed) > 1:
        out += _said(lang)["about"].format(refs=", ".join(r.ref for r in unplaced if r.ref))
    return out, unplaced[0]


def _in_one_summary(failed, results) -> bool:
    """Whether a breakdown is said as one summary (#487): a front was not filed, and every result
    carries its front — a row an older worker wrote carries none, and is said as before."""
    return bool(failed) and all(getattr(r, "front", "") for r in results)


def _summary(results, head: str, lang, *, project=None) -> str:
    """A breakdown that did not file every front, in one summary (#487): `voice.breakdown_summary`
    over the fronts not filed, each with the fronts filed waiting on it — and then what the module
    still has to say about a card it filed and could not place (`_still_to_say`)."""
    from beeverforge.product.voice import breakdown_summary

    landed = [r for r in results if r.ok]
    # BY POSITION, NEVER BY TITLE (#487): two fronts of one title would each be said with the
    # other's waiting fronts
    not_filed = [(r.front, _why(r, lang, project=project, detail=r.because or r.detail),
                  [w.front for w in landed if getattr(w, "waiting_at", 0) == at],
                  getattr(r, "question", ""), getattr(r, "proposed", ""))
                 for at, r in enumerate(results, 1) if not r.ok]
    # "k OF n FILED" COUNTS WHAT THIS BREAKDOWN FILED (review of PR #867): a card already on the
    # board is said in its own sentence, by its ref, never counted as filed
    fresh = [r for r in landed if not getattr(r, "existed", False)]
    already = [r.ref or f"'{r.front}'" for r in landed if getattr(r, "existed", False)]
    out = head + breakdown_summary(len(fresh), len(results), not_filed, language=lang,
                                   already=already)
    out, unplaced = _about_the_unplaced(out, fresh, landed, lang)
    return out if unplaced is None else _still_to_say(out, unplaced, lang, project=project)


def asked_after_a_breakdown(project, number: int, results, *, conversation: str = "",
                            room: str = "", requester: str = "",
                            language: str | None = None) -> str:
    """THE QUESTION EVERY BREAKDOWN OWES A CARD A PERSON VERIFIES (#1085, review), staged and
    said: "" when no card of `results` needs it.

    THE FIRST YES ASKED IT AND NO OTHER BREAKDOWN DID. `_what_waits_after_the_cards` stages the
    requester's question after `open_cards_for`. A breakdown somebody asked for, a retry, an
    acceptance's second act and a product whose code arrived all file through `break_down`, whose
    results carry `manual_verify` as well: their card was filed marked, nobody was asked, and
    `readiness.MANUAL_UNACCEPTED` held it at the start with nothing left to ask.

    WITH A CONVERSATION AND A REQUESTER the questions are staged for that person in that
    conversation, the first waiting and the others behind it (`_chained`), and their words come
    back to be said after the breakdown's own sentence, with what the staging displaced.

    WITH NEITHER, NOBODY CAN BE ASKED, AND THE REPLY SAYS SO: the catalogue's row, and a breakdown
    no conversation started, name each card and say it waits for its requester
    (`voice.manual_verify_unasked`), logged as `BEEVERFORGE_PRODUCT_MANUAL_VERIFY_UNASKED`. So
    does a staging that raised: a question said and not staged is a yes that finds nothing.

    A card that already existed is not asked about: it was asked when it was written."""
    from beeverforge.product.voice import manual_verify_question, manual_verify_unasked

    lang = language or getattr(project, "language", None)
    marked = [(str(r.ref), [str(c) for c in r.manual_verify]) for r in results or []
              if getattr(r, "manual_verify", None) and getattr(r, "ok", False)
              and getattr(r, "ref", "") and not getattr(r, "existed", False)]
    if not marked:
        return ""
    refs = [ref for ref, _criteria in marked]
    name = getattr(project, "name", "?")
    if conversation and requester:
        from beeverforge.product import staging

        who = {"asked_by": requester, "channel": room, "requester": requester,
               "conversation": conversation}
        asks = [{"kind": "manual_verify", "card": ref, "criteria": criteria, "number": number,
                 **who} for ref, criteria in marked]
        try:
            displaced = staging.remember(staging.key_for(conversation, requester), _chained(asks),
                                         lang=lang, project=project, person=requester)
        except Exception:  # noqa: BLE001 — the cards stand; the question was not staged, and says so
            log.exception("BEEVERFORGE_PRODUCT_MANUAL_VERIFY_UNASKED project=%s req=%s cards=%s "
                          "— the question could not be staged", name, number, ", ".join(refs))
        else:
            return "".join("\n\n" + manual_verify_question(ref=ref, criteria=criteria,
                                                            language=lang)
                           for ref, criteria in marked) + (f"\n\n{displaced}" if displaced
                                                           else "")
    else:
        log.warning("BEEVERFORGE_PRODUCT_MANUAL_VERIFY_UNASKED project=%s req=%s cards=%s — "
                    "written with a criterion a person verifies, by a breakdown with no "
                    "conversation or no requester to ask", name, number, ", ".join(refs))
    return "\n\n" + manual_verify_unasked(refs=refs, language=lang)


def breakdown_outcome(rows, *, number: int, project=None, backlog: str = "") -> str:
    """THE ONE RENDERING OF A BREAKDOWN'S OUTCOME, for the catalog's two doors (#564) — the
    conversation's own `_breakdown_reply`, so every surface says what landed, what already
    existed, what could not be placed, and what was NOT FILED and why, in the module's sentence.

    THE CATALOG SAID ONLY WHAT LANDED. The acceptance (`_with_the_work_filed`) and the
    `product_break_down` row read the failed rows only when nothing landed, so a front the vet
    refused — or one the breakdown ran out of time for — was dropped without a word whenever
    another landed: a person learned of the missing front from a parked job an hour later, while
    the conversation's reply named it from the same rows. `rows` are the workflow's rows (dicts) or
    the module's `WriteResult`s; the text is plain, because emphasis is a surface's, not the
    action layer's.

    A REFUSAL WORD THIS PANEL DOES NOT KNOW is read as nobody's decision (`NOT_REFUSED`) and
    logged as `BEEVERFORGE_PRODUCT_REFUSAL_UNKNOWN`, the line the catalog's `_not_done` logs —
    a worker newer than the panel, mid-upgrade, is said, not raised on (#908)."""
    import dataclasses

    from beeverforge.product.authoring import NOT_REFUSED, REFUSALS, WriteResult

    known = {f.name for f in dataclasses.fields(WriteResult)}

    def _rebuilt(r) -> WriteResult:
        fields = {k: v for k, v in dict(r).items() if k in known}
        why = fields.get("refusal") or NOT_REFUSED
        if why not in REFUSALS and why != NOT_REFUSED:
            # A WORKER NEWER THAN THIS PANEL: `WriteResult` refuses a word outside `REFUSALS`, and
            # that raise answered a breakdown whose other front HAD landed as HTTP 500 `raised`
            # (measured on 37d4ebf3, 2026-10-20). The word is dropped here, never guessed at.
            log.error("BEEVERFORGE_PRODUCT_REFUSAL_UNKNOWN did=%s refusal=%r — answered as a "
                      "failure; this panel knows %s", "break the requirement down", why,
                      ", ".join(sorted(REFUSALS)))
            fields["refusal"] = NOT_REFUSED
        return WriteResult(**fields)

    results = [r if isinstance(r, WriteResult) else _rebuilt(r) for r in rows or []]
    said = _breakdown_reply(results, number, "", getattr(project, "language", None),
                            project=project, backlog=backlog, marked=False)
    # NO CONVERSATION REACHES THESE DOORS, so a card a person verifies is said to wait (#1085)
    return _with_the_documents(said, results) + asked_after_a_breakdown(project, number, results)


# ── the gate a token arrives at: a click, the panel, the `product_answer` row ────────────────────

def _clicked_but_gone(project) -> str:
    from beeverforge.product.voice import proposal_gone

    return proposal_gone(language=getattr(project, "language", None))


def _clicked_but_replaced(project) -> str:
    from beeverforge.product.voice import proposal_replaced

    return proposal_replaced(language=getattr(project, "language", None))


def _clicked_reject(project) -> str:
    from beeverforge.product.voice import proposal_rejected

    return proposal_rejected(language=getattr(project, "language", None))


def _is_requester(entry: dict, user: str) -> bool:
    """Whether `user` is the person this staged proposal came from.

    Staged entries record who spoke under different keys — a draft has `asked_by`, a dictated fact
    has `said_by`, a defect has `reported_by` — and since #266 slice 4 every turn also writes the
    speaker's own id as `requester`; `staging.requester_of` reads whichever is there.

    COMPARED EXACTLY. This matched the id INSIDE the mention, so `ana` was the requester of a draft
    `<@joana>` asked for — harmless while it only decided who may take a proposal back, and not
    harmless once the same answer decides whose yes confirms it.
    """
    from beeverforge.product.staging import requester_of

    return bool(user) and requester_of(entry) == user


def not_theirs(project, entry: dict, user: str) -> str:
    """The refusal of a yes given on somebody else's proposal — "" when the yes may go ahead.

    THE FIRST YES IS THE REQUESTER'S, like the second (ADR-0047 §4; ADR-0051 D11 extends
    `product.accept_on_behalf` from the second yes to the first). The person who asked confirms
    what was staged for them; an admin who did not ask confirms it only where the product's
    configuration says so. A proposal nobody is recorded as having asked for — a caller that named
    nobody, a row staged before this rule — has nobody to defer to, which is the reading
    `module._not_the_requester` gives the second yes.

    NAMES NOBODY. The requester may have staged it from a thread of the room the refused person
    is not in, and whose proposal it is is not the refused person's to learn from a refusal: the
    sentence says it is the requester's, and what to do instead."""
    from beeverforge.product.staging import requester_of

    requester = requester_of(entry)
    if not requester or requester == user:
        return ""
    if getattr(getattr(project, "product", None), "accept_on_behalf", False):
        return ""
    from beeverforge.product.voice import only_the_requester_confirms

    return only_the_requester_confirms(language=getattr(project, "language", None))


def answer_staged(project, *, token: str, approved: bool, user: str, module=None,
                  notify=None, via: str = "api", message_id: str = "",
                  typed: bool = False) -> tuple[str, str]:
    """`(outcome, sentence)` — a staged proposal resolved by TOKEN, with the outcome NAMED.

    `typed` says the answer came in a message the person wrote, which their turn records with its
    reply (a session's tool, ADR-0061): the two rows a click leaves are then not written, or the
    conversation would show a "yes" nobody typed.

    `message_id` is the click's own id, minted by the page that drew it (#402): the person's line
    is recorded under it and the answer as the reply to it, so a page that drew the answer the
    moment the click returned can find it again in the transcript by identity. A caller that has
    none — a chat add-on's button, the CLI — gets one minted here, and the two rows still pair.

    `via` is the transport the click or the call arrived through, handed to each gate below and
    to `confirm` — provenance only. The worker's row passes what the panel sent (2026-08-25); the
    module it builds already carried it, and the gates here did not, so a panel approval was
    recorded as authorised through Slack by the same call that had just built the module right.

    THE SECOND CALLER MADE THIS NECESSARY (C-33, #70). The Slack click renders one sentence and is
    done; the panel's answer route has to map the outcome onto an HTTP status and decide whether
    to record anything — and telling "unauthorized" apart from "done" by comparing prose is how a
    refusal gets recorded as a decision. Outcomes: `done`, `rejected`, `unauthorized`, `gone`,
    `replaced`, `expired` — and, for an approval whose write did not happen (#187), `refused` (the
    module declined it; the sentence is a `Refused` carrying the word) and `failed` (the write
    raised; the person still hears `broke()`, or the executor's own `NotDone` sentence).

    IT NO LONGER ROUTES THROUGH THE SLACK `handle` (#105). That indirection existed for a good
    reason — "exactly one implementation of what a confirmation does, a second one would drift" —
    and the reason survives: `confirm` IS that one implementation, and the typed path calls the
    same function. What the detour cost was the panel reaching into a vendor package to run a
    write, and a second read of the staged entry between the fingerprint check and the pop.
    """
    from beeverforge.product.language import CLICKED_YES, held_where
    from beeverforge.product.staging import (
        _expired_recently,
        conversation_of,
        pending_for,
        proposal_token,
    )

    key, _, fingerprint = (token or "").partition("|")
    entry = pending_for(key, project=project)
    # A CLICK IS ANSWERED IN THE LANGUAGE ITS CONVERSATION IS HELD IN (2026-12-13), as the typed yes
    # is: it was answered in the project's, so a proposal read in Portuguese and confirmed with a
    # button was answered in English. The gates below, the write and its refusals all read it here.
    project, module = held_where(project, conversation_of(key, entry, person=user), module)
    lang = getattr(project, "language", None)
    if entry is None:
        if _expired_recently(key, project=project):
            from beeverforge.product.voice import proposal_expired

            return "expired", proposal_expired(language=lang)
        return "gone", _clicked_but_gone(project)
    # WHAT THIS CALL VERIFIED, computed rather than taken from the token: a button minted before
    # the fingerprint existed carries none, and "no fingerprint on the button" must not mean "no
    # check at the pop". Below this line the only thing that may be performed is the entry above.
    verified = proposal_token(key, entry).split("|", 1)[1]
    if fingerprint and verified != fingerprint:
        # staged, but not the thing on the button — approving it would confirm unread text
        return "replaced", _clicked_but_replaced(project)

    from beeverforge.product.module import may_act, unauthorized_message
    from beeverforge.product.staging import consume

    if not approved:
        # REFUSING BY CLICK IS GATED LIKE THE TYPED "NÃO", not like the approval: the person whose
        # request this is may take their own proposal back ("não, não é isso"), and only a third
        # party would be vandalising a draft an admin was about to approve. Requiring an admin here
        # while the typed path allowed the requester was the same act with two different rules.
        if not may_act(project, user, via=via) and not _is_requester(entry, user):
            return "unauthorized", unauthorized_message(project)
        said = not_theirs_to_refuse(project, entry, user)
        if said:
            # the requester's own question (#1085): an admin's click drops it no more than a yes
            return "unauthorized", said
        if consume(key, entry, fingerprint=verified, project=project, by=user,
                   approved=False) is None:
            # destroying is an act too, and a race here would throw away a proposal this button
            # was never posted for
            return "replaced", _clicked_but_replaced(project)
        return "rejected", _clicked_reject(project)
    said = _may_say_yes(project, entry, user, via=via, module=module)
    if said:
        # AUTHZ BEFORE POP, like every other confirmation path: an unauthorised click must not
        # consume the proposal, or the real approver's later yes finds nothing. `confirm` asks
        # again one frame down — this one exists to NAME the outcome for an HTTP caller. The
        # card's requester passes it for their own card's pass (#448, `_THE_REQUESTERS_OWN`).
        return "unauthorized", said
    # …and whose proposal it is (#266 slice 4), named for the same caller: an admin's click on
    # somebody else's proposal is a refusal the panel maps to a 403, never a decision it records
    refused = not_theirs(project, entry, user)
    if refused:
        return "unauthorized", refused

    # Approved. `module` is the same seam the typed path carries: None in production (a real one is
    # built here) and injected by a test, so the click→write chain is provable without a checkout.
    from beeverforge.product.module import ProductModule

    name = getattr(project, "name", "?")
    # BUILT WITH THE SAME `via` THE GATES WERE TOLD. The panel's route hands no module, so the
    # one built here is the one whose writes are recorded — and `ProductModule`'s default was a
    # chat vendor's name then (`api` since #266 slice 6): with the two gates above saying `panel`,
    # the write they authorised said the vendor, one line down, for the same click (found
    # driving the route, 2026-08-26).
    module = module or ProductModule(project, via=via)
    # ADR-0024 layer 0: A CLICK IS A TURN. It was recorded when this went through `handle`, and
    # dropping it would leave the conversation's memory showing a proposal nobody ever answered —
    # so the next turn would re-offer, or discuss, something the person has already approved. The
    # word is what the typed path would have carried, because that is the act being recorded.
    # IN THE PROPOSAL'S CONVERSATION, not under its key: a key names one person's proposal in it
    # (#266 slice 4), and the conversation's memory is read by the conversation, not by the key.
    where = conversation_of(key, entry)
    # AND WHICH MESSAGE IT IS, AND WHAT ANSWERS IT (#402). This recorded the click's "sim" with no
    # id and its answer with no `in_reply_to` — the one pair of rows in a conversation that could
    # not say which answer answers which message (#266 slice 4). The page had drawn that answer
    # locally the moment the click returned and kept it through its catch-up, since nothing said
    # the store now held it: after a reconnect the person saw it twice, once from the transcript
    # and once from the page (measured live, 2026-09-29). The id is the page's when it sent one.
    said_id = str(message_id or "").strip() or uuid.uuid4().hex
    arrived = ""
    try:
        from beeverforge.memory import transcript

        if not typed:
            arrived = transcript.record(project, thread=where, role="person", text=CLICKED_YES,
                                        actor=user, channel=where, message_id=said_id) or ""
    except Exception:  # noqa: BLE001 — the record must never cost the person their answer
        log.warning("[%s] could not record the confirming turn", name, exc_info=True)

    # THE FINGERPRINT TRAVELS WITH IT, to the pop. Between the check above and the swap below sits
    # the transcript write — a DynamoDB round-trip — and Socket Mode dispatches with
    # concurrency=10, so a second message in the same conversation can replace the staged proposal
    # inside that window. Without carrying what was verified, the button posted for #511 closed the
    # #999 that landed meanwhile, and the check above was decoration.
    #
    # SILENCE IS THE WORST ANSWER, and this catch-all came WITH the executor. Routing through the
    # Slack `handle` used to supply it; without it here, a crash in a write branch would reach the
    # listener as an exception and the person who clicked would get nothing — indistinguishable
    # from being ignored, and invisible to us until they complained.
    # THE PLATFORM'S OWN VOICE, NOT THE ROLE'S ANSWER (#457): a `confirm` result is the role's
    # answer; the `broke` fallback below is a crash reply, recorded with the kind that keeps the
    # distillation from ever reading it as something the role said.
    from beeverforge.memory import transcript

    kind, outcome = transcript.ANSWER, "done"
    try:
        sentence = confirm(project, key=key, entry=entry, fingerprint=verified, module=module,
                           user=user, lang=lang, via=via,
                           on_it=receipt(project, notify, seed=token)) or ""
    except Exception:  # noqa: BLE001 — a bad proposal must never kill the socket or the route
        log.exception("[%s] confirming a staged proposal failed", name)
        # a distinct marker so ONE occurrence pages, rather than blending into the generic error
        # burst threshold — a client hearing nothing is not a transient
        log.error("BEEVERFORGE_PRODUCT_MUTE project=%s thread=%s — the client got no "
                  "answer", name, key)
        from beeverforge.product.voice import broke

        sentence, kind, outcome = broke(language=lang), "broke", "failed"
    if isinstance(sentence, NotDone):
        # THE EXECUTOR CAUGHT ITS WRITE RAISING (review of #440): the person hears its sentence,
        # and the caller is told it failed
        outcome = "failed"
    elif isinstance(sentence, Refused):
        # THE MODULE DID NOT MAKE THE WRITE (#187): the person is told why in the role's words,
        # and the caller is told it was not done — never `done` for a write that did not happen
        outcome = "refused"
    try:
        if sentence and not typed:
            # WHAT THIS ANSWER ASKS NEXT (K2): an executor may have staged the next yes under the
            # same key (a draft that landed stages its cards' acceptance), and the person's typed
            # "sim" answers it only if the record says the last line asked it — as the typed path
            # records it. Nothing staged: it asks nothing.
            from beeverforge.product import last_asked

            still = pending_for(key, project=project)
            asks = (last_asked.staged(proposal_token(key, still)) if still is not None
                    else last_asked.SAID)
            # HOW LONG THE CLICK'S ANSWER TOOK (#1017), from the click to this line
            transcript.record(project, thread=where, role="agent", text=str(sentence),
                              channel=where, in_reply_to=said_id, kind=kind, received=arrived,
                              asks=asks, filed=getattr(sentence, "filed", None),
                              # WHAT THE CLICK'S YES PERFORMED, card by card (2026-12-12)
                              performed=getattr(sentence, "performed", None))
    except Exception:  # noqa: BLE001 — the reply is already earned; the record must not eat it
        log.warning("[%s] could not record the answer to the confirmation", name, exc_info=True)
    return outcome, sentence
