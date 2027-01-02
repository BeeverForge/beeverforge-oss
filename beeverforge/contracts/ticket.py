"""The ticket — the atomic unit of work (ADR-0001 D-5: one ticket = one PR).

A ticket is born on the board (GitHub Issue / Jira). The BoardAdapter parses the
board's native representation into this shape. The ticket-level spec is always
required; the SPEC_VALIDATION gate checks its quality deterministically (D-8).
"""

from __future__ import annotations

from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, model_serializer


class AcceptanceCriterion(BaseModel):
    text: str
    # Optional pointer to the test/evidence expected to satisfy it. The reviewer
    # maps criteria to evidence; the platform runs the tests independently.
    verified_by: str | None = None
    #: WHAT THE CRITERION RELIES ON, AS RESOLVABLE REFERENCES (ready-before-the-lane §2): `code:`
    #: a path of the code repository, `context:` a document of the product's context repository
    #: (`@<commit>` when the writer pinned one), `requirement:` a section of the requirement the
    #: card executes, `card:#N` another card's delivery (a wait), `attachment:` a file filed with
    #: the requirement, `body:` a passage of the card's own body (`product/contract.py` resolves
    #: each). None: the writer declared nothing (a card written by hand, or before the field);
    #: `[]`: it declared that the criterion relies on nothing outside the card. The default keeps a
    #: payload serialised before this field existed valid.
    needs: list[str] | None = None

    def bullet(self) -> str:
        """The criterion as ONE markdown bullet, however many lines it has.

        A Gherkin scenario is one criterion whose text is the whole scenario, a line per step
        (#150). Written as `f"- {text}"` its second line fell out of the bullet and read as a
        sentence of its own. Its later lines are indented under the first instead, which is also
        the shape the ticket parser reads back as the same single criterion."""
        first, *rest = self.text.splitlines() or [""]
        return "\n".join([f"- {first}", *(f"  {line}" for line in rest)])


#: THE NAME THE TECH LEAD DECIDES UNDER, written as `depends_on_decided_by` when the decision about
#: what a card waits for is its own (#1025): the breakdown's, a split's, or its judgement at start.
TECH_LEAD = "tech-lead"
#: …and the name the tools that write a card from a session record it under. The two read alike
#: (`product/new_text.py`), and the cards on the boards carry it.
PRODUCT_OWNER = "product-owner"

#: The front-matter keys the decision is written under, beside `depends_on`.
DECIDED_BY = "depends_on_decided_by"
DECIDED_AT = "depends_on_decided_at"
DECIDED_BECAUSE = "depends_on_because"
#: …and WHAT ITS WRITER SAID IT WAITS FOR IN WORDS THAT NAME NO CARD, kept apart from `depends_on`
#: with nobody written as having decided, until somebody says which cards they mean.
WAITS_UNREAD = "depends_on_unread"

#: The front-matter key of a card WRITTEN FROM AN EARLIER TEXT of the requirement it names: that
#: requirement was written anew after it, under the same number (`product/new_text.py`).
EARLIER_TEXT = "written_from_an_earlier_text_of"


class WaitsDecision(BaseModel):
    """WHO DECIDED WHAT A CARD WAITS FOR, WHEN, AND FROM WHICH SENTENCE (#1025).

    What a card waits for used to be guessed from its text — a criterion that said "they belong to
    #146" held the card behind #146 — and nobody had decided it, so nobody could say no. A card now
    carries the decision as data: `Ticket.waits_decided` is None when nobody decided (the key is
    not on the card), and this when somebody did, with `Ticket.depends_on` the cards decided — an
    empty list is the lasting answer "nothing". Every field may be empty: a `depends_on` a person
    wrote by hand is a decision with no name on it."""

    #: `tech-lead` (`TECH_LEAD`), or the person who decided, as the platform knows them
    by: str = ""
    #: when, ISO-8601 in UTC
    at: str = ""
    #: the sentence of the card the decision relied on, or the reason the person gave
    because: str = ""


#: WHERE WHAT A CARD DELIVERS GOES (T7), as `Ticket.delivers` spells it: a change of the code
#: repository by its pull request, documents filed into the product's context repository, or both.
CODE, DOCUMENTS, BOTH = "code", "documents", "both"
DELIVERIES = (CODE, DOCUMENTS, BOTH)


class Ticket(BaseModel):
    id: str  # board-native ref, e.g. "#142" or "PROJ-31"
    title: str
    objective: str
    context: str | None = None
    #: WHAT A SPLIT CHILD'S PARENT SAID BEYOND ITS OBJECTIVE AND CRITERIA (#624): the block under
    #: `## From the parent card (#N)`, as written. A field and not only body text because the job's
    #: brief and the reviewer render FIELDS, never `raw` — a child whose body carried the parent's
    #: Scope still handed nobody the Scope. None means the card is not a split child (or its parent
    #: had nothing else to say); the default also keeps a payload serialised before this field
    #: existed (a Temporal history from an older worker) valid.
    from_parent: str | None = None

    in_scope: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)
    #: HOW THE CHANGE IS BUILT (BOSS-170): the lines of the card's `## How to build it`, and any
    #: build step its writer put among the criteria ("failing tests first, in their own commit").
    #: The builder reads them as instructions and no check grades them: they are no criterion, the
    #: review does not count them and the pre-flight does not hold the card for them. The default
    #: keeps a payload serialised before this field existed (a Temporal history) valid.
    how_to_build: list[str] = Field(default_factory=list)

    # Declared dependencies are deterministic truth (D-7). A card a text names is never one by
    # itself (#1025): what lands here is somebody's decision, `waits_decided` says whose.
    depends_on: list[str] = Field(default_factory=list)
    #: WHETHER WHAT THE CARD WAITS FOR WAS DECIDED, and by whom (#1025): None when the card does not
    #: say (no `depends_on` in its front matter), else the decision — `depends_on` empty is "it
    #: waits for nothing", which no later read or poll undoes. The default keeps a payload
    #: serialised before this field existed (a Temporal history from an older worker) valid.
    waits_decided: WaitsDecision | None = None
    #: What the card waits for in words that name no card (`WAITS_UNREAD`), as its writer left them:
    #: they hold nothing, the card is undecided while it carries them, and at its start somebody
    #: says which cards they mean (`runtime/waits.py::unread_of`).
    waits_unread: list[str] = Field(default_factory=list)

    # Human-curated pointers to reference docs relevant to this ticket. ADRs are
    # loaded regardless; this is for the large architecture docs (D-9).
    relevant_docs: list[str] = Field(default_factory=list)

    #: WHAT THE CARD DELIVERS — `code`, `document` or `decision` — as its writer said it in the
    #: front matter; None when nobody did (a card written by hand, or before the field existed).
    #: `product/readiness.py` reads it: a card whose deliverable is not code is not for the builder.
    deliverable: str | None = None
    #: WHERE THE CARD'S DOCUMENT IS WRITTEN IN THE CODE REPOSITORY, when its writer declared one
    #: (`deliverable_path:` in the front matter): an analysis, an ADR, a mapping the builder writes
    #: as a document (`readiness.document_in_the_repository`). The contract checks it has a place —
    #: a path inside the repository whose folder exists (`product/contract.py`). None: not declared.
    deliverable_path: str | None = None
    #: WHERE WHAT THE CARD DELIVERS GOES (T7) — `code` (a pull request in the code repository),
    #: `documents` (filed into the product's context repository: no pull request, no merge, no
    #: deploy) or `both` — as the card says it in its front matter (`delivers:`), written before it
    #: starts by the start check or its writer (`product/delivery.py`). None when the card does not
    #: say: the run decides from the card by the same rule, before the builder starts.
    delivers: str | None = None
    #: THE CARD CARRIES A CRITERION A PERSON VERIFIES (`manual_verify:` in the front matter), and
    #: the person who accepted that, once per card (`manual_verify_accepted_by:`), and when
    #: (`manual_verify_accepted_at:`, None on a card accepted before it was written). The card
    #: does not start before one did; each criterion's own check is its `verified_by`.
    manual_verify: bool = False
    manual_verify_accepted_by: str | None = None
    manual_verify_accepted_at: str | None = None
    #: THE REQUIREMENT WHOSE TEXT WAS WRITTEN ANEW AFTER THIS CARD (`EARLIER_TEXT`), None for every
    #: other card: what it asks is from the text of before, so it does not start until it is written
    #: again, which takes the mark away.
    earlier_text: str | None = None

    @model_serializer(mode="wrap")
    def _without_the_mark_nobody_set(self, handler: SerializerFunctionWrapHandler) -> dict:
        """A card no new text touched carries no `earlier_text` key: the builder's and the
        reviewer's briefs are this dump, and a key that is null for every card is words they
        never had."""
        said = handler(self)
        if said.get("earlier_text") is None:
            said.pop("earlier_text", None)
        if not said.get("how_to_build"):
            # the same for a card with no build step: its brief is what it was before the field
            said.pop("how_to_build", None)
        return said

    #: WHERE THE TRACKER KEEPS THE CARD — never read as the repository a pull request lives in
    #: (#403). A GitHub issue lives in a repository, so there the two coincide; the local board
    #: says the project's registry name, Azure Boards its project, Jira its project key. The
    #: repository a job's change is in is the one its forge was built for (`repo_of` of the C-18
    #: view, `JobRunner._change_repo`).
    repo: str
    base_branch: str | None = None  # falls back to the manifest's base_branch
    #: THE REPOSITORY THE CARD'S CHANGE BELONGS TO, when a board that keeps every card in one
    #: place filed it outside it (#665): a front the breakdown meant for another repository of
    #: the product. None for a card whose change is in the repository its project runs in.
    #: Read from the card's front matter (`belongs_to:`), never from its title.
    belongs_to: str | None = None

    #: THE AREAS OF THE REPOSITORY THE CARD IS EXPECTED TO TOUCH, and where they came from
    #: (#1162): a person's `areas:` (source `card`), else what the platform recorded in the fence
    #: (`areas_found`, with its `areas_source`). A card written before the field existed reads
    #: `["unknown"]` and `"unknown"` (`beeverforge.areas.record_of`); `[]` and `""` are only what a
    #: `Ticket` built by hand carries.
    areas: list[str] = Field(default_factory=list)
    areas_source: str = ""

    #: Whether the tracker still considers this ticket OPEN — `"open"` / `"closed"`, or None when
    #: the provider was not asked.
    #:
    #: THE FIELD DID NOT EXIST AND THREE LAYERS HID IT. `scan_todo` guards against re-running a
    #: delivered ticket with `getattr(ticket, "state", "open")`; `GitHubTracker.get_ticket` never
    #: requested `state` from `gh`; and pydantic drops unknown keys silently, so even the one
    #: place that passed `state=` was discarded. The getattr default therefore always answered
    #: "open", the stale-card branch could never execute, and the tests were green because every
    #: double invented the attribute the real contract lacked (`type("_Tk", (), {"state": ...})`).
    #:
    #: The cost was live: a closed card left in the pickup column re-ran, burned a full agent
    #: pass, and parked the single job slot — which is the exact waste the guard was written to
    #: stop. A promise the answer SHAPE cannot express is one no call site can keep.
    state: str | None = None

    #: HOW a closed ticket was closed, in the row's own word (`completed`, `not_planned`) — `""`
    #: when it is open or the row cannot say (#413). The card's lifecycle reads it to tell finished
    #: work from withdrawn work: the stale-pickup healer filed every closed card under Done, so a
    #: card closed as not planned was reported as delivered.
    state_reason: str = ""

    # Board/issue labels — used to route special tickets (e.g. an `e2e` label means "just run
    # the e2e suite", no plan/execute — ADR-0008). Lowercased for stable matching.
    labels: list[str] = Field(default_factory=list)

    # Who opened the ticket. There is no assignee in a lights-out flow (the bot is a GitHub App,
    # not a user), so on a park (Needs Action) the escalation is routed back to the CREATOR —
    # @-mentioned on the ticket and spoken by the coordinator (portal toast now, Slack later).
    author: str | None = None

    #: Who ASKED for this card — not who created it. On a hand-written card the two are the same
    #: person; on a card the factory opened, `author` is the platform's own App and the requester
    #: is the person it was opened for. Read from a `requester:` front-matter key every body the
    #: factory writes now carries, else from the `Pedido por` / `Reportado por` / `Awaiting the
    #: acceptance of` lines older cards carry in prose; None when nothing says. Issue #33,
    #: decision 2 (2026-09-06): the person the plan calls is the card's requester, whoever wrote
    #: the card — so a card has to say, machine-readably, who that is.
    requester: str | None = None
    #: The same person, in the TRACKER's own namespace — a GitHub login, an Azure DevOps
    #: `uniqueName`, a Jira display name — when the deployment could resolve one at the time the
    #: card was opened (`Project.people`, forge login → channel id, read backwards). `requester`
    #: is a chat identity (a Slack user id, a panel principal, `cli`) and no tracker can mention or
    #: match it; ADR-0048 §5: where nobody the tracker knows resolves, the factory does not ask.
    requester_forge: str | None = None

    raw: str = ""  # the original board body, kept for the executor's full context


#: WHY A PERSON'S WORDS ON A CARD INSTRUCT ITS NEXT RUN — the people whose word may send the card
#: back to work (`ProductModule.may_send_back`) and the one who answered the card's own question,
#: as the builder's brief says each. A CLOSED SET: a comment with any other standing, or none, is
#: CONTEXT and never an instruction (`runtime/endings.py` decides it, `adapters/agent/base.py`
#: renders it).
REQUESTER, PRODUCT_ADMIN, ANSWERED = "requester", "product-admin", "answered"
INSTRUCTS = {REQUESTER: "who asked for this card", PRODUCT_ADMIN: "a product admin",
             ANSWERED: "who answered this card's question"}

#: The value the factory writes when nobody was recorded — never a person.
NOBODY = ("não registrado", "nao registrado", "not recorded", "unknown", "")

#: …and the factory's own roles, which write cards and are never a person to ask: a question about
#: the card the Tech Lead had written to repair a deploy went to the Tech Lead, and nobody heard it.
ITS_OWN_ROLES = ("techlead", "tech-lead", "the tech lead", "product-owner", "product owner")


def _a_person(name: object) -> str:
    """`name` when it is somebody who can be asked, else ""."""
    said = str(name or "").strip()
    return "" if said.lower() in NOBODY or said.lower() in ITS_OWN_ROLES else said


def requester_of(ticket) -> str | None:
    """The person a question about this card goes to: the requester when the card names one,
    else the creator — a hand-written card's creator IS its requester; a factory-opened card's
    creator is the bot, which is why the requester is read first."""
    return (_a_person(getattr(ticket, "requester", None))
            or _a_person(getattr(ticket, "author", None)) or None)


def tracker_requester_of(ticket) -> str:
    """The requester as the TRACKER knows them — the only identity a comment author can be matched
    against, and the only one a mention can reach (ADR-0048 §5). "" when there is none.

    Three cases, in order. A card carrying `requester_forge:` names the person in the tracker's own
    namespace. A card carrying only a chat requester was opened BY THE FACTORY for somebody the
    tracker cannot name — its `author` is the platform's own identity, and returning that would
    address the question to the bot that asked it. A card carrying neither was written by hand,
    and its author is its requester."""
    if forge := _a_person(getattr(ticket, "requester_forge", None)):
        return forge
    chat = (getattr(ticket, "requester", None) or "").strip()
    if chat and chat.lower() not in NOBODY:
        return ""
    return _a_person(getattr(ticket, "author", None))
