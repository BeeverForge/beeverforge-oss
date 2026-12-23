"""What should be worked on next — the question a product owner actually loses sleep over.

Everything else this role does keeps the requirements honest. This is the part that keeps the
FACTORY BUSY, and the two are not the same job. A tidy backlog beside an idle floor is not a
success; it is a week of capacity nobody spent, and noticing that is the most valuable thing a
product owner does in a week.

THE SHAPE OF THE ANSWER IS DETERMINISTIC; THE ORDER IS A JUDGEMENT.

Whether the floor is idle, how much is queued, which tickets state something testable — all of that
is arithmetic over the board and is decided here, without a model. What to do FIRST is not: it
depends on what unblocks what, what the product already promised, and what a person is waiting for.
That part is asked, with this analysis as the evidence.

Splitting it that way matters because the arithmetic is what makes the proposal trustworthy. A model
asked "what should we do next?" against 53 tickets will produce a confident list every time,
including when the honest answer is "nothing is ready — these ten need criteria first".

AND IT PROPOSES, NEVER PROMOTES. TO-DO is what the poller pulls, so moving a card there commits real
money. The proposal is the argument; a person's yes is the decision (ADR-0019 §5).
"""

from __future__ import annotations

import logging
import re

from pydantic import BaseModel, Field, field_validator

from beeverforge.contracts.refs import canonical_ref
from beeverforge.product.triage import Ticket, has_criteria, stage_of

log = logging.getLogger("beeverforge.product.queue")


class Readiness(BaseModel):
    """The board's arithmetic: what is queued, what could be, and what is in the way."""

    in_progress: int = 0
    #: cards a work column holds with NO JOB behind them (`card_state.stranded_among`): they are not
    #: the factory working, so they are not in `in_progress` — counted there, an idle floor read as
    #: busy for as long as a stopped job's card sat in In progress
    stranded: list[str] = Field(default_factory=list)
    #: WHICH cards are queued — never in what order they start (T6). The board read lists the
    #: most recently updated card first, and that listing was read as the queue's order: the board
    #: numbered a confirmed queue upside down and an ask to reorder judged and wrote by it. Sorted
    #: by ref so no reader can mistake it for an order; the order cards start in is the pickup's
    #: own, read once by `techlead/sight.py::queue` (`pickup_order.start_order`).
    todo: list[str] = Field(default_factory=list)
    #: backlog tickets that state something testable — the ones worth proposing
    ready: list[str] = Field(default_factory=list)
    #: backlog tickets that would fail the sizing gate as written. Refining these is work the
    #: product role can do; proposing them is spending a job to be told so.
    needs_refinement: list[str] = Field(default_factory=list)
    #: open tickets a person is holding — never proposed, and never counted as idle capacity
    parked: list[str] = Field(default_factory=list)
    #: backlog tickets filed waiting on a front of their breakdown that is not filed (#487) — not
    #: ready work, so never "idle beside ready work" over them (review of PR #867)
    waiting: list[str] = Field(default_factory=list)

    @property
    def idle(self) -> bool:
        """Nothing being worked on and nothing queued to start."""
        return self.in_progress == 0 and not self.todo

    @property
    def wasting_capacity(self) -> bool:
        """THE finding. An idle floor beside a backlog that has ready work is the one thing here
        that costs something every hour it stays true."""
        return self.idle and bool(self.ready)

    @property
    def blocked_by_refinement(self) -> bool:
        """Idle, with a backlog, and nothing in it is ready. The answer is not "pick something" —
        it is "these need criteria first", which is the product role's own job."""
        return self.idle and not self.ready and bool(self.needs_refinement)



    @field_validator("todo", "ready", "needs_refinement", "parked", "waiting", "stranded",
                     mode="before")
    @classmethod
    def _ref_lists_are_strings(cls, v):
        """Same rule as the scalar refs above, for the collections of them."""
        from beeverforge.contracts.refs import canonical_ref

        return [canonical_ref(x) for x in v] if isinstance(v, list) else v

def readiness(tickets: list[Ticket], *, todo_key: str = "todo",
              active_keys: tuple[str, ...] = ("in_progress",),
              backlog_key: str = "backlog",
              stages: dict[str, str] | None = None,
              stranded: frozenset[str] | set[str] = frozenset()) -> Readiness:
    """Read the board's state. Pure, so the claim "the factory is idle and could be working" is
    arithmetic a human can check rather than something a model asserted.

    BY KEY, THROUGH THE BOARD'S OWN MAP (#502). The three arguments were the platform's names —
    `TO-DO`, `In progress`, `Backlog` — compared with each card's column as its board spells it.
    On a Jira project whose `status_map` says `A Fazer` and `Pendências`, no queued card and no
    filed card was counted: the floor read idle beside a full queue, and `propose_queue` proposed
    from a backlog it could not see — while the product role itself had just filed the cards into
    the board's own `Pendências` (#496). `stages` is that board's answer for each of its columns
    (`triage.stage_of`); a caller with no board to ask passes none and is read by the platform's
    own seven names, as before.

    `stranded` ARE THE REFS THE ENGINE FOUND WITH NO JOB (`card_state.stranded_among`), handed in so
    this stays arithmetic: a card in an active column that is one is not being worked on."""
    from beeverforge.product.new_text import is_held

    out = Readiness()
    for t in tickets:
        if t.state != "open":
            continue
        stage = stage_of(t.column, stages)
        if stage in active_keys:
            # a human-owned ticket is not the factory working — counting it as busy would hide an
            # idle floor behind a spike somebody parked there months ago
            if t.human_owned or t.is_container:
                out.parked.append(t.number)
            elif canonical_ref(t.number) in stranded:
                out.stranded.append(t.number)
            else:
                out.in_progress += 1
        elif stage == todo_key:
            out.todo.append(t.number)
        elif stage == backlog_key:
            if t.human_owned or t.is_container:
                out.parked.append(t.number)
            elif has_criteria(t) and not is_held(t.body or ""):
                out.ready.append(t.number)
            else:
                out.needs_refinement.append(t.number)
    from beeverforge.contracts.refs import ref_sort_key

    out.todo = sorted(out.todo, key=ref_sort_key)
    return _waiting_apart(out, tickets)


def _waiting_apart(out: Readiness, tickets: list[Ticket]) -> Readiness:
    """`out` with the ready cards filed waiting on a front not filed moved to `waiting`.

    A CARD FILED WAITING IS NOT READY WORK (review of PR #867, #487): the queue never offers it
    (`waiting`), so counting it as ready had the reply call the floor idle beside ready work while
    proposing nothing."""
    by_number = {t.number: t for t in tickets}
    held = waiting([by_number[n] for n in out.ready if n in by_number], tickets)
    out.waiting = [n for n in out.ready if n in held]
    out.ready = [n for n in out.ready if n not in held]
    return out


#: HOW MANY CARDS ONE PROPOSAL HOLDS — what one yes of any act on several cards holds
#: (`role.BATCH_LIMIT`). It was five, over a backlog of 175, and the sixth ready card was said to
#: be past a limit of the recommendation all day; the ones past this are counted and asked for.
PROPOSED_AT_ONCE = 20
#: How many candidates the model reads whole; the ones after them it reads by title, so each can be
#: proposed. Past `NAMED_CANDIDATES` a prompt only says how many more there are.
READ_WHOLE = 40
NAMED_CANDIDATES = 500


class Proposed(BaseModel):
    ticket: str
    why: str = ""

    #: WHAT THE CLIENT WILL BE ABLE TO TEST when this and its siblings land — named in their terms,
    #: empty when the item delivers something testable on its own.
    #:
    #: The product owner, 2026-07-31: *"it has to be able to organise logical batches of tasks"*.
    #: The queue was an ordered list cut at five, with no way to say "these three only make sense
    #: delivered together" — and half a change in staging is precisely the thing a client CANNOT
    #: test. Their test is what becomes the production approval, so a queue that can split a
    #: deliverable does not merely look untidy: it produces a staging environment nobody can sign
    #: off, which is the one thing this whole surface exists to reach.
    batch: str = ""



    @field_validator("ticket", mode="before")
    @classmethod
    def _ref_is_a_string(cls, v):
        """A ticket ref is the provider's own string (C-05); an int still constructs, because
        every producer reads a tracker that may hand back either and hundreds of call sites pass
        a bare number."""
        from beeverforge.contracts.refs import canonical_ref

        return None if v is None else canonical_ref(v)

class QueueProposal(BaseModel):
    """An ordered suggestion for what to start next, and what is deliberately left out."""

    items: list[Proposed] = Field(default_factory=list)
    #: candidates held back, with the reason. Stated because "why not this one?" is the first thing
    #: anyone asks of a proposed queue, and a silent omission reads as an oversight.
    held_back: list[Proposed] = Field(default_factory=list)
    note: str = ""
    #: the sentence naming the cards left out because each waits on a front not filed (#487) —
    #: set by `propose_queue`, never by the role
    left_waiting: str = ""
    #: the cards the person named that still wait in the backlog and are not in `items` — said to
    #: them, with how to put one in (`queueing.left_out_text`)
    named_left_out: list[str] = Field(default_factory=list)
    #: how many cards could have been proposed, `items` included — the total a person is told
    candidates: int = 0


def waiting(candidates: list[Ticket], tickets: list[Ticket]) -> dict[str, str]:
    """`{card: the title it waits on}` for every candidate that carries a breakdown's waiting mark
    (`authoring.waiting_section`) while the front it names is unresolved — no card on the board
    carries that title, so it was never filed (#487).

    #576's CONCERN, KEPT: #487 files a front standing on a refused one in the Backlog, waiting,
    instead of holding it, because Backlog cards are not queued. A queue proposal offering it
    would queue a card on a foundation that is not there — the run #576 saw parked a move later."""
    from beeverforge.product.authoring import waiting_on_in

    # A TITLE IS COMPARED AS A PERSON READS IT — spacing and case are not what names a front — and
    # a card with no title carries none, never the empty one every unmarked card would match
    on_the_board = {_as_titled(t.title) for t in tickets if _as_titled(t.title)}
    marked = {t.number: waiting_on_in(t.body) for t in candidates
              if not _a_person_decided_its_waits(t)}
    return {n: title for n, title in marked.items()
            if title and _as_titled(title) not in on_the_board}


def _as_titled(title: str | None) -> str:
    return " ".join(str(title or "").split()).casefold()


def _a_person_decided_its_waits(ticket: Ticket) -> bool:
    """Whether a PERSON decided what `ticket` waits for — which overrules the breakdown's title
    mark (the call of 2026-12-12).

    WHAT A CARD WAITS FOR IS A DECISION WRITTEN ON THE CARD (#1025), and a person's is the last
    word on it. The breakdown writes its mark (`## Waiting on “<title>”`, #487) beside its own
    decision, the Tech Lead's or the product role's, so those two hold the card until the front is
    filed, as before. A person who then decides — "#78 waits on #123", through the waits act — has
    named the card the front is: #78 was still left out of the queue for a title the board did not
    carry, and the role said so. A card whose front matter cannot be read has no decision."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.contracts.ticket import PRODUCT_OWNER, TECH_LEAD

    try:
        decided = parse_ticket_body(id=f"#{ticket.number}", title=ticket.title or "",
                                    body=ticket.body or "", repo="").waits_decided
    except Exception as exc:  # noqa: BLE001 — an unreadable fence is no decision, said
        log.info("BEEVERFORGE_QUEUE_WAITS_UNREAD card=#%s (%s) — its title mark holds it",
                 ticket.number, str(exc)[:120])
        return False
    return decided is not None and decided.by not in (TECH_LEAD, PRODUCT_OWNER)


def whole_batches(items: list[Proposed], limit: int) -> tuple[list[Proposed], list[Proposed]]:
    """`(kept, cut)` — the proposal truncated at a BATCH boundary, never inside one.

    THE LIMIT WAS THE DEFECT, not the absence of a label. `items[:limit]` is applied after the
    ordering, so a batch straddling position five was silently cut in half: two of its three
    tickets queued, the third left in the backlog, and staging carrying a change the client cannot
    exercise. A group that only means something whole must be admitted whole or not at all.
    N BIGGER THAN THE LIMIT IS ADMITTED ANYWAY when it comes first, because the alternative is
    proposing nothing at all while the floor sits idle — the limit is a courtesy about message
    length, and the batch is a statement about testability. The caller says so in the note; it is
    never a silent stretch.

    Ungrouped items (`batch == ""`) are their own unit of one: an item that delivers something on
    its own is exactly what the limit was written for.
    """
    order: list[str] = []
    groups: dict[str, list[Proposed]] = {}
    for index, item in enumerate(items):
        # an unlabelled item is its own group — keyed by position so two of them never merge
        key = item.batch.strip() or f"\x00{index}"
        if key not in groups:
            order.append(key)
            groups[key] = []
        groups[key].append(item)

    kept: list[Proposed] = []
    cut: list[Proposed] = []
    for key in order:
        group = groups[key]
        if not kept or len(kept) + len(group) <= limit:
            kept += group
        else:
            cut += group
    return kept, cut


_SCHEMA = """\
Return ONLY a JSON object (no prose, no code fences):
{"items": [{"ticket": int, "why": str, "batch": str}],
 "held_back": [{"ticket": int, "why": str}],
 "note": str}
`items` is ORDERED — first is what should start first. Only propose tickets from the candidate list.
`why` is one short sentence in the product's terms: what it unblocks, who is waiting, what it
completes. Never a technical reason.
`batch` groups tickets that ONLY MAKE SENSE DELIVERED TOGETHER — name what the client will be able
to try once the whole group is done, in their words ("issue and cancel an invoice", not "the tax
module's backend"). Keep grouped items adjacent in the order. Leave it empty when a ticket delivers
something testable on its own, which is the common case: group only when half of it would be
untestable, never to tidy the list up.
Hold something back when starting it now would be wasteful — it duplicates work already in flight,
it depends on something not done, or it reverses a decision somebody should reconsider first."""


def _named(numbers: list[str], titles: dict[str, str] | None = None) -> str:
    """`#31: título · #32: título` — identity first, description when the caller has it.

    Bare numbers are what made the "not candidates" block unanswerable: the prompt asks whether one
    of them looks MORE VALUABLE than what was proposed, over a list of integers. The role said so
    itself, once: *"tenho só os identificadores dos itens, não o texto de cada um… não consigo
    dizer o que é duplicado, o que ficou obsoleto ou o que é urgente."*"""
    # KEYS NORMALISED BEFORE THE LOOKUP (C-05). A ref is a string now, but `titles` is built by
    # callers from whatever they were holding, and `{47: "…"}.get("47")` is None — so a mismatch
    # would not raise, it would silently hand the role a list of bare numbers and ask it to judge
    # them. It said so itself once: "tenho só os identificadores dos itens, não o texto de cada
    # um… não consigo dizer o que é duplicado". That sentence is the bug report for this line.
    by_ref = {canonical_ref(k): v for k, v in (titles or {}).items()}
    return " · ".join(f"#{n}" + (f": {by_ref[canonical_ref(n)]}" if by_ref.get(canonical_ref(n))
                                 else "") for n in numbers) \
        or "nothing"


#: HOW MUCH OF A CANDIDATE THE ROLE READS (#567), per card, so forty candidates stay a prompt.
_OBJECTIVE_CHARS = 240
_CRITERIA_PER_CARD = 4
_CRITERION_CHARS = 160


def _cut(text: str, at: int) -> str:
    said = " ".join(str(text or "").split())
    return said if len(said) <= at else said[:at - 1].rstrip() + "…"


def _opening(body: str) -> str:
    """The body's first paragraph of prose — what a card without an `## Objective` section opens
    with, which is where "building on …" is written."""
    body = body.replace("\r\n", "\n").replace("\r", "\n")     # a CRLF body keeps its front matter
    for paragraph in re.split(r"\n\s*\n", re.sub(r"\A---\n.*?\n---\n", "", body, flags=re.S)):
        text = paragraph.strip()
        if text and not text.startswith(("#", "<!--", "- ", "* ")):
            return text
    return ""


def what_it_asks(ticket: Ticket) -> list[str]:
    """A candidate in its own words, bounded: what it asks (its objective, or the opening of its
    body), the requirement it executes, and its first criteria — one line each, under the card.

    A TITLE CARRIES NEITHER WHAT A CARD DELIVERS NOR WHAT IT BUILDS ON (#567), and ordering turns on
    both. On a live run the role advised closing the only card that carried a requirement's first
    front; its neighbour's body opened with "building on the per-version storage introduced for
    REQ-0066", and nothing the role was given said so."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.module import _cited_requirement

    body = str(ticket.body or "")
    if not body.strip():
        return []
    parsed = parse_ticket_body(id="", title=ticket.title, body=body, repo="")
    asks = parsed.objective.strip()
    if not asks or asks == ticket.title.strip():
        asks = _opening(body)
    lines = [f"  - asks: {_cut(asks, _OBJECTIVE_CHARS)}"] if asks else []
    executes = _cited_requirement(body)
    if executes is not None:
        lines.append(f"  - executes: REQ-{executes:04d}")
    # THE CHECKBOX IS THE CARD'S MARKDOWN, NOT WHAT IT ASKS: every card the platform files writes
    # its criteria as `- [ ] …`, and the parser reads each without its box
    criteria = [c.text.strip() for c in parsed.acceptance_criteria]
    criteria = [c for c in criteria if c]
    lines += [f"  - criterion: {_cut(c, _CRITERION_CHARS)}" for c in criteria[:_CRITERIA_PER_CARD]]
    if len(criteria) > _CRITERIA_PER_CARD:
        lines.append(f"  - (+{len(criteria) - _CRITERIA_PER_CARD} more criteria not shown)")
    return lines


def proposal_prompt(*, readiness: Readiness, candidates: list[Ticket], limit: int,
                    titles: dict[str, str] | None = None, total_candidates: int = 0,
                    named: list[str] | None = None, by_title: list[Ticket] = ()) -> str:
    """What the role is asked, with the arithmetic already done for it.

    EACH CANDIDATE IS GIVEN IN ITS OWN WORDS, BOUNDED (#567): what it asks, the requirement it
    executes, its first criteria (`what_it_asks`). They were titles alone — "the bodies would cost
    more than they add" — while the prompt asked the role to hold back what depends on something
    not done, a judgement a title cannot support. The cost is met by the bound, not by leaving the
    content out.

    TWO FACTS, NEVER ONE BOOLEAN. The opening line used to read "The factory has nothing queued and
    {nothing|work} in flight" — with "nothing queued" HARD-CODED and the single variable choosing
    the word for the OTHER fact. With TO-DO holding two cards and nothing running, it said "nothing
    queued and work in flight" and BOTH clauses were false: the role ordered a queue while reading
    that the queue did not exist, and proposed as "next to start" a card the poller was about to
    pull. `readiness.idle` collapses two independent facts (`todo`, `in_progress`) into one
    boolean; it is a predicate for deciding WHETHER to propose, never a sentence.

    AND NOTHING IS CUT IN SILENCE. `role._board_section` learned this the expensive way — "a cut
    that does not explain itself makes an agent misdiagnose its own blindness" — and the lesson had
    not reached here: the caller sliced the candidates and this rendered the slice under a heading
    that reads as the whole. `total_candidates` is what makes the overflow sayable, and it belongs
    to the renderer because a caller that forgets it is a caller that goes quiet.
    """
    lines = [
        f"Right now — queued in TO-DO: {_named(readiness.todo, titles)}. "
        f"Being worked on: {readiness.in_progress or 'nothing'}. "
        f"Propose what should start next, in order, at most {limit} items. They join the queue "
        "AFTER the cards already in it, which were authorised and keep their order: never propose "
        "one of those.",
        "",
        "You are choosing what the product gains soonest — what unblocks other work, what finishes "
        "something half-delivered, what somebody is waiting on. Never order by technical "
        "convenience; that is not yours to judge.",
        "",
        "Ask of every group you form: could the client TRY the result of half of it? Where the "
        "answer is no, those tickets are one batch and go out together — half a change in staging "
        "is something nobody can sign off, and their sign-off is what releases it to production.",
        "",
        "Read what each candidate builds on in its own words below — what it asks and its "
        "criteria. A card that builds on something no card already done, being worked on, or "
        "ahead of it in your order delivers is held back, saying what it waits for.",
        "",
        "## Candidates (already checked: each states something testable)",
    ]
    for t in candidates:
        lines += [f"- #{t.number}: {t.title}", *what_it_asks(t)]
    # THE CANDIDATES PAST THE ONES READ WHOLE, by title: each can be proposed
    lines += [f"- #{t.number}: {t.title}" for t in by_title]
    hidden = max(0, (total_candidates or len(candidates)) - len(candidates) - len(by_title))
    if hidden:
        lines.append(
            f"- (+{hidden} more candidates left out for this prompt's budget, NOT for lack of "
            f"access — do not claim this list is everything that is ready)")
    if readiness.parked:
        # CALCULATED AND THEN THROWN AWAY. `readiness()` reads labels and bodies to decide these
        # are somebody's (triage.human_owned / is_container) — the expensive part — and the prompt
        # never mentioned them. For the role they did not exist, so "não achei mais nada
        # aproveitável no backlog" was a claim of completeness she had no way to make.
        lines += ["", "## Held by people — not candidates, and NOT non-existent",
                  _named(readiness.parked, titles)]
    if readiness.needs_refinement:
        lines += [
            "",
            "## Not candidates — they state nothing testable yet",
            _named(readiness.needs_refinement, titles),
            "Do not propose these. Mention in `note` if one of them looks more valuable than what "
            "you did propose, so a person can decide whether to fix it first.",
        ]
    if named:
        # WHAT THE PERSON ASKED FOR IS NOT AN OPINION TO WEIGH: a card they asked to start was held
        # back as "internal clean-up", and the proposal they approved did not hold it
        lines += ["", "## The cards the person named",
                  f"The person named: {_named(named, titles)}. Every one of them they ask to start "
                  f"is in `items`, at the place they gave it, whatever you think of the order — "
                  f"say your reservation in its `why`. Leave one out only when THEIR words leave "
                  f"it out."]
    lines += ["", _SCHEMA]
    return "\n".join(lines)
