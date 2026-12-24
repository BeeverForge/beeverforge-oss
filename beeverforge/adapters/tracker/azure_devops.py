"""Azure Boards work items as a tracker — the second vendor for the tracker axis after Jira.

Written against a live client Azure DevOps project (process "BeeverForge Basic", type Issue,
states To Do → Doing → Needs Action → In review → Done). Every route below was called there before
it was written down; the shapes the tests assert against were recorded from those calls.

WHAT AZURE DEVOPS DOES DIFFERENTLY, and what each difference cost:

*Refs are integers.* GitHub says `#412`, Jira says `CONT-412`, Azure DevOps says `1234` — and
`contracts/refs.py` already documents that. A ref that is not a number reaches the API as
`GET wit/workitems/DAR-2` and comes back *"The controller for path … was not found or does not
implement IController"*, which sends the reader looking for a routing bug in the platform. So a ref
is normalised and refused here, with a sentence that says what it should have been.

*Writes are JSON Patch.* A work item changes through
`PATCH wit/workitems/{id}` with `application/json-patch+json` and a list of `{op, path, value}`
against `/fields/…`. The content type is not optional; the shared client takes it as
`content_type=`.

*Labels are tags, and the platform's own marker is illegal.* `System.Tags` is one
semicolon-separated string. Azure DevOps ACCEPTS a space inside a tag — the opposite of Jira, whose
adapter has to close the space up — but REFUSES any character outside the BMP: `🤖 sdlc-working`,
`🤖sdlc-working` and a bare `🤖` all answer *"TF401407: The tag name is invalid. It contains invalid
characters"*, while `✓ done` and `→ next` are fine. Verified live, one character at a time. So the
sanitiser here is the exact inverse of Jira's: keep the space, drop the astral characters.

*Adding a tag is a real `add`.* `{"op": "add", "path": "/fields/System.Tags"}` UNIONS with what is
there (proved: writing `sdlc-working` onto an item tagged `sdlc working` left both). That is why
`add_label` does not read-merge-write: a read-merge-write would be a lost-update race against the
human editing tags in the browser at the same moment, and it would be a race we introduced for
nothing. Removal has no such op, so `remove_label` does read-modify-`replace` and says so.

*Comments are on a different API version.* `POST wit/workItems/{id}/comments` under the pinned `7.1`
answers *"The requested version 7.1 of the resource is under preview. The -preview flag must be
supplied"* — a 400 on every comment the platform would ever post. It needs `7.1-preview.4`, and
`?format=markdown` so a multi-line comment is not rendered as one run-on line.

*Descriptions are HTML unless you say otherwise.* `System.Description` is stored as HTML by default
— a ticket a human writes in the browser arrives as `<div>Some intro</div><h2>Objective</h2>…` —
and `parse_ticket_body` reads markdown headings. Unconverted, every human-authored ticket would
parse as a ticket with no objective and no acceptance criteria, and the sizing gate would tell its
author their ticket says nothing. `multilineFieldsFormat` (returned on every read, settable on
every write) is what tells the two apart, so what the platform WRITES is stored as markdown and
what it READS is converted when the field says html.

*…AND THE SANITISER RUNS ANYWAY, WHICH TRUNCATES BODIES.* Saying `markdown` changes how the field
is RENDERED, not how it is stored: descriptions and comments both go through an HTML sanitiser on
every write, and it is not lossy in a tidy way. Measured live on that project's work item #9:

    wrote  'List<String> items and a <placeholder>'   read  'List items and a '
    wrote  '```\nif (a<b) { x }\n```'                 read  '```\nif (a'
    wrote  'A & B, 5 < 6'                             read  'A &amp; B, 5 &lt; 6'

An unknown tag is deleted, an unterminated one EATS THE REST OF THE FIELD, and a bare `&` comes
back as an entity. A split child's acceptance criteria are LLM prose about code — `Dict<str,int>`,
"the `<div>` renders" — so the second line above is a ticket whose criteria silently vanish, and
the sizing gate then tells its author the ticket says nothing, which is the very failure the
paragraph above exists to prevent, arriving from the other side. On the comment route the same cut
lands in the platform's voice: the `close_ticket` sentence that says the work was NOT delivered is
one `<` away from never being written.

So everything this adapter writes into either field is entity-escaped first and un-escaped on the
way back (`for_storage` / `description_text`). Escaping is the INVERSE of what the sanitiser does
— it rewrites exactly the characters that survive escaping untouched — so the round trip is
lossless (verified: byte-identical after `html.unescape`), and a person still reads `<String>`
because markdown renders entities. Escaping BEFORE and unescaping AFTER also composes: a body read
and rewritten unchanged stays unchanged.

STATE IS THE CATEGORY, NEVER THE NAME. `wit/workitemtypes/{type}/states` returns each state with
the vendor's own `category` — Proposed / InProgress / Resolved / Completed / Removed. `Completed`
and `Removed` mean closed; everything else is open. This is the same rule the Jira adapter follows
for `statusCategory`, and it is what keeps `Ticket.state` right on a board whose done column is
called "Donee" — a typo this deployment has actually seen. Reading the name would cost a full agent
pass on a delivered card every time somebody renames a column.

The forward direction — which state a JobState moves the card to — comes from the same table:
`state_map` in the project's tracker options wins, otherwise the category answers (done → the
Completed state, todo → Proposed, in_progress → InProgress, in_review → Resolved). `needs_action`
is the one bucket Azure DevOps has no category for; see `_state_for_key`. `needs_review` (#753) is
`state_map` only, and otherwise takes the whole of `needs_action`'s resolution (`FALLS_BACK_TO`):
it is never derived from the Resolved category, which is `in_review`'s, so a process that has a
Resolved state does not send a person-gated pull request to the column the machine's reviews use.
"""

from __future__ import annotations

import html
import logging
import urllib.parse
from datetime import UTC, datetime
from html.parser import HTMLParser

from beeverforge.adapters.azure_devops import (
    AzureDevOpsClient,
    AzureDevOpsError,
    epic_subtree,
    repo_for_area,
    scope_epic_of,
    within_epic,
)
from beeverforge.adapters.tracker.base import (
    NOT_REPORTED,
    BudgetAnswer,
    CardRelations,
    TicketComment,
    TicketSummary,
    WorkItem,
    WorkItemPage,
    list_state,
)
from beeverforge.adapters.tracker.base import column_keys as _column_keys
from beeverforge.contracts import JobState, Ticket, platform_mark
from beeverforge.contracts.in_part import WHOLE_BOARD_MAX, ListInPart, stopped_at
from beeverforge.contracts.refs import qualify_ref, ref_number, split_repo_ref

log = logging.getLogger("beeverforge.tracker.azure_devops")

#: Work item writes are JSON Patch and Azure DevOps rejects anything else with a 400.
JSON_PATCH = "application/json-patch+json"

#: The comments resource is still preview under 7.1 and says so in the 400 it answers otherwise.
COMMENTS_API_VERSION = "7.1-preview.4"
#: `connectionData` is preview-only at 7.1.
CONNECTION_API_VERSION = "7.1-preview.1"

#: The fields one board row is built from. Named explicitly so the batch read does not drag every
#: process field (and every custom one a client added) across the wire for three hundred cards.
_LIST_FIELDS = ("System.Id,System.Title,System.Description,System.State,System.WorkItemType,"
                "System.Tags,System.AssignedTo,System.ChangedDate,System.Parent")

#: The fields one work item's HISTORY is built from (#934) — what a `WorkItem` carries, no text.
_HISTORY_FIELDS = ("System.Id,System.WorkItemType,System.State,System.Tags,System.Parent,"
                   "System.BoardColumn,System.CreatedDate,Microsoft.VSTS.Common.ClosedDate,"
                   "System.ChangedDate,System.IterationPath")

#: A card's parent, children and predecessors, in that order, among a work item's `relations`.
_RELATION_TYPES = ("System.LinkTypes.Hierarchy-Reverse", "System.LinkTypes.Hierarchy-Forward",
                   "System.LinkTypes.Dependency-Reverse")

#: How many ids one query of a board read asks for. The service answers 20,000 at most and refuses
#: a query that would name more; half of it is one request for nearly every project, and the next
#: page is asked by the key of the last card read (`_older_than`), so a larger one is read to its
#: end too.
_IDS_PAGE = 10_000

#: Past this many ids, a read of the open cards alone (or of the closed ones) is asked of the
#: server by state (`_state_clause`): the fields of five pages are more than the two requests the
#: question costs, and on a project with years of closed cards it is nearly all of them.
_ASK_BY_STATE_ABOVE = 1000

#: The vendor's own answer to "is this finished". `Removed` is a cancelled card — closed, and (via
#: `close_ticket(delivered=False)`) closed WITHOUT having been delivered.
CLOSED_CATEGORIES = frozenset({"completed", "removed"})

#: lifecycle key → the state category that means it. `needs_action` is absent on purpose: Azure
#: DevOps classifies work as Proposed/InProgress/Resolved/Completed/Removed and has no category for
#: "a human must look at this", so no category can answer for it. `needs_review` is absent for a
#: second reason (#753): the category that would look right, Resolved, is `in_review`'s, and
#: deriving both from it would put a pull request a person must review back among the machine's
#: reviews — the very distinction the key exists to draw. Unmapped, it falls back to
#: `needs_action` through the contract's `FALLS_BACK_TO`.
_CATEGORY_FOR_KEY: dict[str, str] = {
    "todo": "proposed",
    "in_progress": "inprogress",
    "in_review": "resolved",
    "done": "completed",
}

#: Last resort for `needs_action` only, and only when the deployment configured no `state_map`:
#: the names a board gives the column a human watches. Matching a state by NAME is the thing this
#: module refuses to do everywhere else — but the two failures are not comparable. Reading "closed"
#: off a name silently marks live work as delivered; failing to find the parking column leaves a
#: parked card painted as in-progress on the board, which is the one place the park is supposed to
#: be visible. Configured `state_map` always wins, and the choice is logged when it is taken.
_NEEDS_ACTION_ALIASES = (
    "needs action", "needs attention", "blocked", "impediment", "on hold", "waiting",
    "precisa de acao", "precisa de ação", "bloqueado", "aguardando", "impedido",
)

#: The most ids the service answers one WIQL query with; a query that reaches it was cut.
_WIQL_CEILING = 20_000

#: Batch reads (`GET wit/workitems?ids=…`) are capped by the service at 200 ids per call.
_BATCH_LIMIT = 200
#: Pages an un-limited comment read will follow before giving up with a warning. The service pages
#: at up to 200 comments; a thread past this cap is not a thread, it is a log.
_COMMENT_PAGES = 25


class AzureBoardsTracker:
    """Azure Boards work items. Satisfies `TrackerAdapter`."""

    #: WHAT THIS ROW CAN REPORT OF A CHANGE MADE ON AZURE BOARDS ITSELF (ADR-0055 D8,
    #: `tracker/base.py::observes`): a close and why (its state's category, `_closed_reason`), a
    #: reopen, and a move between the operator's two columns. Not a deletion: a work item in the
    #: recycle bin answers the way an unreachable one does.
    observes = frozenset({"closed", "reopened", "promoted", "reordered"})

    #: THE LONGEST DESCRIPTION AZURE BOARDS ACCEPTS, in characters (#624; read by the split through
    #: `getattr`). Microsoft's "Work tracking, process, and project limits" lists "Long text field |
    #: 1M characters" for Azure DevOps Services and Server 2022 (learn.microsoft.com/azure/devops/
    #: organizations/settings/work/object-limits, updated 2026-09-23, read 2026-10-17). The body is
    #: written as markdown (`multilineFieldsFormat`), so its characters are the ones counted.
    body_limit = 1_000_000

    def __init__(self, *, organization: str, project: str, token: str | None = None,
                 work_item_type: str = "Issue", state_map: dict[str, str] | None = None,
                 options: dict | None = None, client: AzureDevOpsClient | None = None,
                 language: str | None = None, default_repo: str = "") -> None:
        self.organization = (organization or "").strip()
        #: The PROJECT's language, for the one sentence this row writes to a person in its own
        #: name — the note on a card its process could not record as not delivered. Everything
        #: else it posts was composed by its caller, already in that language.
        self.language = language
        self.project = (project or "").strip()
        #: configurable because the type is the process's vocabulary: Basic calls it "Issue", Agile
        #: "User Story", Scrum "Product Backlog Item". A hardcoded one 400s on every create for
        #: exactly the deployments this is sold to.
        self.work_item_type = (work_item_type or "Issue").strip() or "Issue"
        self.state_map = {str(k): str(v) for k, v in (state_map or {}).items() if v}
        self._me = ""  # `_my_id`
        self.ado = client or AzureDevOpsClient(
            organization=organization, project=project, token=token, options=options)
        #: area → repository, the board's own `areas` option (a JSON map, like `state_map`) — read
        #: backwards here to say which area a card of a repository is filed under
        self._areas = _areas_of((options or {}).get("areas"))
        #: THE REPOSITORY A BARE CARD BELONGS TO, spelled as the board spells it
        #: (`{project}/{repo}`): with it a card filed in another repository is answered by the ref
        #: the board files it under, so the two can be joined. `""` keeps every ref bare (a product
        #: of one repository).
        self._default_repo = (default_repo or "").strip()
        #: The Epic whose subtree is this project's slice of the cards (#235), `""` for all of
        #: them. The board reads the same option through the same normaliser, so the poller's
        #: reads and the panel's cannot drift into two different slices of one project. What the
        #: subtree IS is read once per instance (`_below`), the outcome kept even when it is a
        #: failure — a second attempt inside one tick would only repeat the first.
        self._scope_epic = scope_epic_of(options)
        self._epic_outcome: frozenset[str] | AzureDevOpsError | None = None
        #: type name → ((state name, category), …) in the process's own workflow order. Populated
        #: on demand and refetched when a state we have never seen shows up, because a process
        #: gains a state while a worker is running and answering "unknown" for it would mean
        #: guessing whether live work is finished.
        self._states_by_type: dict[str, tuple[tuple[str, str], ...]] = {}

    def item_space(self, ticket: Ticket) -> tuple[str, str] | None:
        """Where this card's number is unique: the ORGANISATION, whatever project it is filed in
        (#167). The Repos row answers the same tuple — see its `item_space` for why the scope is
        the organisation, and `contracts/item_space.py` for what the answer is used for."""
        org = (self.organization or "").strip()
        return ("azure_devops", org.lower()) if org else None

    # ---- plumbing -------------------------------------------------------------------------

    @staticmethod
    def work_item_id(ref: object) -> str:
        """The bare integer an Azure DevOps ref carries. Raises when it carries none.

        Refs arrive as strings and sometimes with GitHub's `#`. A ref this cannot read must not be
        passed through: the API answers a 404 about a missing *controller*, which reads as a bug in
        the platform's routing rather than as a bad ref."""
        # SPLIT FIRST (C-18). A ref may carry its own repository — `{project}/fx-dsk-ui#12` —
        # because one Azure Boards board routes cards to several repositories in the same project.
        # Without this line `work_item_id` raised on every qualified ref, so a multi-repo product
        # failed at the FIRST read of the ticket rather than doing anything wrong later. The
        # GitHub tracker has had this line since C-18; the Azure one shipped without it.
        #
        # The default repo is `""` because this is a STATIC method and the answer is discarded
        # anyway: all it needs is the number on the right of the `#`. Which repository the card
        # belongs to is the FORGE's question, and the forge already reads it off the ref itself.
        _repo, bare = split_repo_ref(str(ref), "")
        number = ref_number(bare)
        if number is None:
            raise AzureDevOpsError(
                f"{ref!r} is not an Azure DevOps work item ref — they are integers (`1234`, or "
                f"`#1234`). A `PROJ-12` style ref belongs to a different tracker."
            )
        return str(number)

    def _patch(self, ref: str, ops: list[dict]) -> dict:
        """One JSON Patch against a work item. Raises when the server refused it (contract)."""
        return self.ado.call("PATCH", f"wit/workitems/{self.work_item_id(ref)}", body=ops,
                             content_type=JSON_PATCH)

    def _area_for(self, repo: str) -> str:
        """The Area Path a card of `repo` is filed under — `{project}\\{area}`, the area the
        `areas` option maps to the repository, else the repository's own leaf name (the board's
        convention) — or "" for none: this tracker's own place."""
        leaf = (repo or "").replace("\\", "/").strip("/").rsplit("/", 1)[-1].strip()
        if not leaf:
            return ""
        # Azure DevOps names ignore case (#399): `API` is the `api` the map names. The area keeps
        # the map's spelling, and the leaf fallback the ref's.
        area = next((a for a, r in self._areas.items()
                     if r.rsplit("/", 1)[-1].casefold() == leaf.casefold()), leaf)
        return f"{self.project}\\{area}"

    def _description_ops(self, body: str) -> list[dict]:
        """The two ops that store a markdown body intact — used by create and by update alike.

        One helper because the pair is a single decision: the format op without the escape is a
        body cut at its first `<`, and the escape without the format op is a card showing literal
        `## Objective` to the person reading it."""
        return [
            {"op": "add", "path": "/fields/System.Description", "value": for_storage(body)},
            {"op": "add", "path": "/multilineFieldsFormat/System.Description",
             "value": "markdown"},
        ]

    def _work_item(self, ref: str, *, expand: str | None = None) -> dict:
        params = {"$expand": expand} if expand else None
        return self.ado.call("GET", f"wit/workitems/{self.work_item_id(ref)}", params=params)

    def _below(self) -> frozenset[str]:
        """The ids under `scope_epic`, read once per instance. RAISES `AzureDevOpsError` — naming
        the option — when they cannot be told, and keeps that failure too: `list_tickets` turns it
        into its word for "unreadable", `find_ticket` lets it out, and neither ever reads an
        unresolvable scope as "no scope", which would hand the caller the whole project."""
        if self._epic_outcome is None:
            try:
                self._epic_outcome = epic_subtree(self.ado, self._scope_epic)
            except AzureDevOpsError as exc:
                self._epic_outcome = exc
            except Exception as exc:  # noqa: BLE001 — a failed request is the same unresolved scope
                self._epic_outcome = AzureDevOpsError(
                    f"scope_epic {self._scope_epic!r} could not be read: {str(exc)[:200]}")
        if isinstance(self._epic_outcome, AzureDevOpsError):
            raise self._epic_outcome
        return self._epic_outcome

    def _states(self, type_name: str, *, refresh: bool = False) -> tuple[tuple[str, str], ...]:
        """`((name, category), …)` for a work item type, in the process's own workflow order."""
        cached = self._states_by_type.get(type_name)
        if cached is not None and not refresh:
            return cached
        rows = self.ado.values(f"wit/workitemtypes/{urllib.parse.quote(type_name)}/states")
        states = tuple((str(r.get("name") or ""), str(r.get("category") or "").lower())
                       for r in rows if r.get("name"))
        self._states_by_type[type_name] = states
        return states

    def _is_closed(self, type_name: str, state_name: str) -> bool:
        """Whether the vendor considers this state finished — by CATEGORY, never by name."""
        wanted = _fold(state_name)
        was_cached = type_name in self._states_by_type
        for name, category in self._states(type_name):
            if _fold(name) == wanted:
                return category in CLOSED_CATEGORIES
        if was_cached:
            # a state this worker has never seen: the process may have gained one since we looked,
            # and only a cached table can be that stale
            for name, category in self._states(type_name, refresh=True):
                if _fold(name) == wanted:
                    return category in CLOSED_CATEGORIES
        # A state the process does not declare. Answering "closed" would make the platform ignore a
        # live card for ever; answering "open" costs at most one re-read. Neither is silent.
        log.warning("work item type %r does not declare a state named %r — reading the card as "
                    "OPEN. Its lifecycle category is what decides whether work is delivered, so "
                    "this needs looking at before the card is trusted either way",
                    type_name, state_name)
        return False

    def _state_for_key(self, key: str) -> str | None:
        """The board state this deployment means by a lifecycle key, or None when nothing answers.

        Three sources, narrowest first: what the deployment configured, what the vendor's own
        category says, and — for `needs_action` alone — the names a parking column goes by.
        `needs_review` has no category and no alias, so only `state_map` answers it; `set_state`
        then tries `needs_action` (#753)."""
        configured = self.state_map.get(key)
        if configured:
            return configured

        states = self._states(self.work_item_type)
        category = _CATEGORY_FOR_KEY.get(key)
        if category:
            # first match in workflow order: a process that has two InProgress states lists the
            # ordinary one first (Basic: Doing before Needs Action). Ambiguity is what `state_map`
            # is for, and the log below says so.
            for name, cat in states:
                if cat == category:
                    log.debug("azure devops: %r derived from the %s category → %r", key,
                              category, name)
                    return name

        if key == "needs_action":
            for name, _cat in states:
                if _fold(name) in _NEEDS_ACTION_ALIASES:
                    log.info("azure devops: no `state_map` entry for needs_action — using the "
                             "state named %r. Pin it with `state_map` if that is the wrong column",
                             name)
                    return name
        return None

    # ---- the contract ---------------------------------------------------------------------

    def get_ticket(self, ref: str) -> Ticket:
        """Through `parse_ticket_body`, exactly like GitHub and Jira — `Ticket` is the PARSED
        contract (objective, acceptance criteria, budget…), not `{id, title, body}`."""
        from beeverforge.adapters.tracker.parse import parse_ticket_body

        data = self._work_item(ref)
        fields = data.get("fields") or {}
        formats = data.get("multilineFieldsFormat") or {}
        ticket = parse_ticket_body(
            id=str(data.get("id") or self.work_item_id(ref)),
            title=str(fields.get("System.Title") or ""),
            body=description_text(fields.get("System.Description"),
                                  str(formats.get("System.Description") or "html")),
            repo=self.project,
        )
        ticket.labels = [t.lower() for t in split_tags(fields.get("System.Tags"))]
        ticket.author = _identity(fields.get("System.CreatedBy"))
        type_name = str(fields.get("System.WorkItemType") or self.work_item_type)
        state_name = str(fields.get("System.State") or "")
        closed = self._is_closed(type_name, state_name)
        ticket.state = "closed" if closed else "open"
        # AND WHY IT CLOSED, BY THE CATEGORY THE SUMMARY READS (#480). A reader asking for one card
        # read every closed one as "this tracker does not say", so a work item a person moved to
        # Removed was filed as finished work.
        ticket.state_reason = self._closed_reason(type_name, state_name) if closed else ""
        return ticket

    def set_state(self, ref: str, state: JobState, reason: str | None = None, *,
                  needs_person: bool | None = None) -> bool | None:
        """Move the work item to the state this deployment means by the job's lifecycle bucket.

        NOTHING MAPPED IS A NO-OP WITH A WARNING, never a guess: an invented state name is a 400
        (`"The field 'State' contains the value 'Nope' that is not in the list"`) at best and a card
        moved somewhere nobody watches at worst.

        `reason` IS NOT WRITTEN (ADR-0055 D6, #414). A transition's comment is the card's door's,
        the same on every row; posted here it existed on two rows of four and was doubled where the
        caller also commented. The explanation of a move that could not be made is not lost by
        this: it is the door's `Comment`, applied whether or not the move landed."""
        # THE FIRST KEY THAT RESOLVES (#753): `needs_review` by `state_map` alone, then the whole
        # of `needs_action`'s resolution, so a deployment that configured nothing for it keeps
        # sending a person-gated pull request where it always did.
        keys = _column_keys(state, needs_person=needs_person)
        target = next((t for t in map(self._state_for_key, keys) if t), None)
        if not target:
            log.warning("no azure devops state for %s (lifecycle key %r) — work item %s stays "
                        "where it is; add it to the project's tracker option `state_map`",
                        state, keys[-1] if keys else None, ref)
        else:
            self._patch(ref, [{"op": "add", "path": "/fields/System.State", "value": target}])
        return bool(target)

    def comment(self, ref: str, body: str) -> None:
        """A markdown comment. Both the api-version and the format are deliberate — see the module
        docstring: the pinned 7.1 answers 400 here, and the default html format renders a
        multi-line park explanation as one unreadable line.

        Escaped for the same reason a description is, and this route is where it bites hardest,
        because what it carries is the platform's whole voice to a person. Measured live, the
        comment `close_ticket` builds for a card closed as a duplicate of something —

            duplicate: the a<b guard was wrong

            _Closed as NOT delivered. … the card shows **Done** — the work was not done._

        is STORED as `duplicate: the a`. An unterminated `<` in a caller's own reason deletes the
        sentence that says the work did NOT happen, on a card the board now shows as Done. Eleven
        cards closed as duplicates reading downstream as delivered work is the incident behind that
        sentence; here the vendor was quietly reproducing it."""
        self.ado.call("POST", f"wit/workItems/{self.work_item_id(ref)}/comments",
                      body={"text": for_storage(platform_mark.signed(body))},
                      params={"format": "markdown"},
                      api_version=COMMENTS_API_VERSION)

    def comments(self, ref: str, *, limit: int = 0) -> list[TicketComment] | None:
        """`GET wit/workItems/{id}/comments` — the read half of the route `comment` already writes.

        NEWEST FIRST IS THIS VENDOR'S DEFAULT, which is the opposite of GitHub's and of Jira's.
        Measured on work item 1 of that live client project: no `order` gives `[4680928, 4680780,
        4680525, 4680457]`, i.e. 09:26 → 09:11 descending, and `order=asc` reverses it. The port
        promises oldest first, so `order` is always sent rather than inherited — a default that
        differs per provider is a default that will be wrong on the day somebody reads the list.

        `$top` bounds the truncated read at the server, and the page carries a `continuationToken`
        when there is more. THE FULL READ FOLLOWS THAT TOKEN TOO. The first version claimed it did
        not need to "because `totalCount` is authoritative" — and then never compared against it:
        a thread longer than one page came back as its first page, silently, and a caller looking
        for its own question after the requester's answer would never have found it (the slice-2
        design critique, 2026-09-06). `_all_comments` pages until the service stops sending a
        token and WARNS when what it holds is fewer than `totalCount` — the read is handed back
        short and says so, rather than short and confident.

        AND THE SANITISER RUNS ON COMMENTS TOO, which is why every body goes back through
        `description_text`. A comment stores its own `format` (`html` or `markdown` — both are on
        the live item), and even the markdown ones come back entity-escaped: the platform's own
        `🤖 PR ready for review` reads out of the API as `&#129302; PR ready for review` (verified
        on work item 12). Handed to a model raw, a whole thread arrives spelling its emoji and its
        `<`s as entities, and a comment a person wrote with the toolbar arrives as HTML tags.
        """
        try:
            path = f"wit/workItems/{self.work_item_id(ref)}/comments"
            if limit > 0:
                # newest N, then reversed here — `order=asc&$top=N` would give the OLDEST N, which
                # is the wrong end of a thread whose last word is what the caller came for
                got = self._comment_page(ref, path, {"order": "desc", "$top": int(limit)})
                rows = None if got is None else list(reversed(got[0]))
            else:
                rows = self._all_comments(ref, path)
        except Exception as exc:  # noqa: BLE001 — an unread thread is None, never []
            log.warning("could not read the comments of work item %s (%s) — the caller is being "
                        "told UNREADABLE, not empty", ref, str(exc)[:200])
            return None
        if rows is None:
            return None
        texts = [(c, description_text((c or {}).get("text"),
                                      str((c or {}).get("format") or "html"))) for c in rows]
        me = self._my_id() if any(platform_mark.carries(text) for _c, text in texts) else ""
        return [
            TicketComment(
                # `uniqueName` — the sign-in address. Same half `_identity` takes everywhere else
                # here, and unlike Jira's accountId it is legible to the person or model reading it.
                author=_identity((c or {}).get("createdBy")) or "",
                body=platform_mark.unsigned(text),
                created_at=str((c or {}).get("createdDate") or ""),
                marked=platform_mark.carries(text),
                mine=bool(me) and ((c or {}).get("createdBy") or {}).get("id") == me,
            )
            for c, text in texts
        ]

    def _my_id(self) -> str:
        """The identity this credential is, read once; "" when Azure DevOps did not say. Asked only
        of a thread that carries the platform's mark: it says whether the credential wrote it
        (#1471)."""
        if not self._me:
            try:
                data = self.ado.call("GET", "connectionData", project_scoped=False,
                                     api_version=CONNECTION_API_VERSION)
                self._me = str((data.get("authenticatedUser") or {}).get("id") or "")
            except Exception as exc:  # noqa: BLE001 — the thread stands, its marks unproven
                log.warning("could not read which Azure DevOps identity this credential is (%s): "
                            "its own comments are known by BEEVERFORGE_BOT_LOGIN alone",
                            str(exc)[:200])
        return self._me

    def _comment_page(self, ref: str, path: str,
                      params: dict) -> tuple[list[dict], dict] | None:
        """One page of the comments route — `(its rows, the page)`, or None when the 200 is not
        the shape this adapter knows (the preview resource moving under the pinned version is
        exactly how a shape changes, and `[]` would tell a model nobody has commented)."""
        page = self.ado.call("GET", path, params=params, api_version=COMMENTS_API_VERSION)
        raw = page.get("comments")
        if not isinstance(raw, list):
            log.warning("azure devops answered no `comments` field for %s (%r) — reading as "
                        "UNREADABLE", ref, sorted(page))
            return None
        return raw, page

    def _all_comments(self, ref: str, path: str) -> list[dict] | None:
        """Every comment, oldest first, following `continuationToken` until the service stops
        sending one. `totalCount` is compared, not trusted: a read that ends short — the page cap,
        a token the service dropped — is handed back with a WARNING, because the caller is very
        often looking for one particular comment and a silent short read says it is not there."""
        rows: list[dict] = []
        params: dict[str, str | int] = {"order": "asc"}
        total: int | None = None
        for _page in range(_COMMENT_PAGES):
            got = self._comment_page(ref, path, params)
            if got is None:
                return None
            raw, page = got
            rows.extend(raw)
            if isinstance(page.get("totalCount"), int):
                total = int(page["totalCount"])
            token = str(page.get("continuationToken") or "")
            if not token or not raw:
                break
            params = {"order": "asc", "continuationToken": token}
        if total is not None and len(rows) < total:
            log.warning("read %d of the %d comments of work item %s — the thread is being handed "
                        "back SHORT; a caller looking for one comment may not find it", len(rows),
                        total, ref)
        return rows

    def commented_since(self, since: str) -> list[str] | None:
        """The cards with a comment written at or after `since` (`SaysWhatWasCommented`).

        NO ONE REQUEST ANSWERS IT HERE. The service lists comments of one card at a time, and its
        report of changes can be asked for the ones where ONLY a comment was written, which leaves
        out a comment saved together with a change of state: a person's words, lost. So it is asked
        in two steps, and neither can miss one. A comment always changes the card it is on, so the
        cards changed since then are listed, and of those only the ones that have comments at all
        (`System.CommentCount`) are asked for their NEWEST, one small read each. A card moved or
        relabelled and never commented on costs nothing more, and no thread is read whole here.

        UNSURE NAMES THE CARD: one whose count or whose newest comment could not be read is
        answered as commented on, and the caller opens it. Only the list itself failing, or a list
        cut short by the service's own ceiling, is `None`."""
        try:
            moment = datetime.fromisoformat(since).astimezone(UTC)
            clauses = ["[System.TeamProject] = @project",
                       f"[System.ChangedDate] >= '{moment:%Y-%m-%dT%H:%M:%SZ}'"]
            if self._scope_epic:
                below = self._below()
                if not below:
                    return []
                clauses = [*clauses, within_epic(below)]
            found = self.ado.call(
                "POST", "wit/wiql", params={"$top": _WIQL_CEILING, "timePrecision": "true"},
                body={"query": "SELECT [System.Id] FROM WorkItems WHERE " + " AND ".join(clauses)
                      + " ORDER BY [System.ChangedDate] DESC"})
            listed = found.get("workItems")
            if not isinstance(listed, list) or len(listed) >= _WIQL_CEILING:
                raise AzureDevOpsError("the list of changed cards did not come whole")
            ids = [str(row.get("id")) for row in listed]
            quiet: set[str] = set()
            for start in range(0, len(ids), _BATCH_LIMIT):
                rows = self.ado.values("wit/workitems", params={
                    "ids": ",".join(ids[start:start + _BATCH_LIMIT]),
                    "fields": "System.Id,System.CommentCount"})
                quiet |= {str(r.get("id")) for r in rows
                          if (r.get("fields") or {}).get("System.CommentCount") == 0}
        except Exception as exc:  # noqa: BLE001 — an unread list is None, never []
            log.warning("could not read which work items of %s were commented on (%s) — the caller "
                        "is being told UNREADABLE, not empty", self.project, str(exc)[:200])
            return None
        return [ref for ref in ids if ref not in quiet and self._commented_after(ref, moment)]

    def _commented_after(self, ref: str, moment: datetime) -> bool:
        """Whether the card's newest comment was written at or after `moment`: True as well when
        that could not be told."""
        newest = self.comments(ref, limit=1)
        if newest is None:
            return True
        try:
            return bool(newest) and datetime.fromisoformat(newest[-1].created_at) >= moment
        except (TypeError, ValueError):
            return True

    def list_tickets(self, *, state: str = "all", updated_since: str = "",
                     limit: int = 0) -> list[TicketSummary] | None:
        """WIQL for the ids, then one batched field read — the same two-call shape `find_ticket`
        uses, and for the same reason: WIQL answers with ids only, and open-versus-closed is a
        CATEGORY decision no WIQL predicate can express without hardcoding the client's state names.

        `timePrecision=true` GOES ON THE QUERY STRING OR THE WATERMARK IS A 400. A WIQL date literal
        carrying a time is refused by default — *"You cannot supply a time with the date when
        running a query using date precision"* — and the flag that lifts that is a REQUEST
        parameter, not a field of the body. Measured live, same query three ways:

            body {"query": …, "timePrecision": true}   →  400, the message above
            ?$timePrecision=true                       →  400, the message above
            ?timePrecision=true                        →  200, the six items changed since 11:00

        The `$`-prefixed spelling looks right next to `$top` and `$expand` and is wrong. This
        failure is at least LOUD — the Jira adapter's equivalent trap answers 200 with an empty
        page — but a 400 on every incremental board read is still a reader that only ever does the
        expensive thing, if it survives at all.
        """
        wanted = list_state(state)
        # THE CALLER'S LIMIT MAY NOT REACH THE QUERY WHEN A STATE FILTER IS IN PLAY, and that is a
        # correctness rule rather than a tuning one. Open-versus-closed is a CATEGORY decision taken
        # after the field read (`_summaries`), so a WIQL `$top` equal to the limit spends the whole
        # limit on cards the filter then throws away. Measured live on that client project:
        # `list_tickets(state="closed", limit=3)` asked for the three most recently changed work
        # items, all three were open, and the answer was `[]` — on a board holding five closed
        # cards. `[]` is this port's word for *I read, and there is nothing*, so a paging parameter
        # was producing this codebase's signature collapse, and doing it data-dependently: the same
        # call is right whenever the newest cards happen to be closed, which is how it survived a
        # live drive. GitHub spends its limit on the filtered set (`--state` goes to the server) and
        # so does Jira (a `statusCategory` clause inside the JQL); this is the third provider
        # agreeing with them instead of quietly under-answering.
        clauses = ["[System.TeamProject] = @project"]
        if updated_since:
            # the stamp is one THIS adapter produced (`System.ChangedDate`, e.g.
            # `2026-08-06T11:27:51.75Z`) and goes back in the vendor's own spelling; the quote is
            # doubled for the same reason `find_ticket` doubles one, WIQL being SQL-shaped
            clauses.append(
                f"[System.ChangedDate] >= '{str(updated_since).replace(chr(39), chr(39) * 2)}'")
        try:
            if self._scope_epic:
                below = self._below()
                if not below:
                    return []     # an Epic with nothing under it: a read, and nothing there
                clauses.append(within_epic(below))
            return self._walk(clauses, wanted=wanted, limit=limit, dated=bool(updated_since))
        except Exception as exc:  # noqa: BLE001 — an unread board is None, never []
            log.warning("could not list the work items of %s (%s) — the caller is being told "
                        "UNREADABLE, not empty", self.project, str(exc)[:200])
            return None

    def _walk(self, clauses: list[str], *, wanted: str, limit: int,
              dated: bool) -> list[TicketSummary]:
        """The cards `clauses` name, newest changed first, page by page to the end — or to `limit`
        cards of the `wanted` state. A read that ended before the end is a `ListInPart`."""
        out: list[TicketSummary] = []
        size = min(limit, _IDS_PAGE) if (limit > 0 and wanted == "all") else _IDS_PAGE
        read, last, by_state = 0, "", False
        while True:
            params: dict[str, str | int] = {"$top": size}
            if dated or last:
                params["timePrecision"] = "true"
            query = ("SELECT [System.Id] FROM WorkItems WHERE "
                     + " AND ".join([*clauses, *([last] if last else [])])
                     + " ORDER BY [System.ChangedDate] DESC, [System.Id] DESC")
            found = self.ado.call("POST", "wit/wiql", body={"query": query}, params=params)
            ids = [str(row.get("id")) for row in (found.get("workItems") or [])
                   if row.get("id")][:size]
            if wanted != "all" and limit <= 0 and not by_state and len(ids) > _ASK_BY_STATE_ABOVE:
                by_state = True
                if only := self._state_clause(wanted):
                    clauses = [*clauses, only]
                    continue
            kept, key = self._summaries(ids, wanted=wanted,
                                        limit=limit - len(out) if limit > 0 else 0)
            out += kept
            read += len(ids)
            if 0 < limit <= len(out) or len(ids) < size:
                return out
            if not key or key == last or read >= WHOLE_BOARD_MAX:
                log.warning("stopped listing %s after %d work items and there are more — the "
                            "caller is told it holds a part of the board", self.project, read)
                return ListInPart(out, why=stopped_at(read, "work items"))
            last = key

    def _state_clause(self, wanted: str) -> str:
        """The states of the project's own process that are closed, as a condition: what leaves
        them out for `open`, what asks for them for `closed` — or `""` when the process did not
        say. ONLY A SIEVE: each card's own state still decides (`_summaries`), so a name closed
        for one type and live for another is never left out of the open cards."""
        try:
            types = self.ado.values("wit/workitemtypes")
        except Exception as exc:  # noqa: BLE001 — every card is read instead, as it always was
            log.info("the work item types of %s could not be read (%s) — its cards are read "
                     "whatever their state", self.project, str(exc)[:160])
            return ""
        closed: dict[str, str] = {}
        live: set[str] = set()
        for kind in types:
            states = kind.get("states") or []
            if not states:
                return ""      # a type that did not say its states may have one of these names live
            for state in states:
                name = str(state.get("name") or "")
                if str(state.get("category") or "").lower() in CLOSED_CATEGORIES:
                    closed[_fold(name)] = name
                else:
                    live.add(_fold(name))
        names = sorted(n for key, n in closed.items() if wanted == "closed" or key not in live)
        quoted = ["'" + n.replace("'", "''") + "'" for n in names]
        if wanted == "open":
            return " AND ".join(f"[System.State] <> {n}" for n in quoted)
        return f"[System.State] IN ({', '.join(quoted)})" if quoted else ""

    #: Requests one history page costs (#934): the WIQL that lists the ids, and the batch read of
    #: their fields. The history read spends the tracker's budget by it.
    history_page_cost = 2

    def work_items(self, *, updated_since: str = "", cursor: str = "",
                   page_size: int = 50) -> WorkItemPage | None:
        """One page of the project's work items, newest-changed first, in the fields a `WorkItem`
        carries (`HistoryReadable`, #934) — WIQL for the ids, then one batched field read, the
        shape `list_tickets` uses.

        THE CURSOR IS A KEY, NOT AN OFFSET: the change stamp and id of the last item read, and the
        next page is the items older than it, newest first, ties by id. WIQL has no continuation
        and answers at most 20,000 ids; an offset read every id up to its page again (`$top`
        growing with the offset, a backfill's cost growing with its square), could not pass that
        ceiling, and then ended the backfill there and called it complete. Keyed, every query asks
        for one page, a project of any size is walked to its oldest item, and an item deleted
        mid-walk hides nothing behind it. An item changed mid-walk moves above the key; the next
        pass, from the newest stamp this one saw, reads it.

        The column is `System.BoardColumn`, absent on an item that is on no board; open versus
        closed, and done versus won't do, are the STATE'S CATEGORY (`_closed_reason`), never its
        name. Within `scope_epic`, as `list_tickets` is (#235)."""
        stamp, _, last = (cursor or "").rpartition("|")
        if cursor and not (stamp and last.isdigit()):
            log.warning("a work-history cursor %r is not one this adapter wrote — reading the "
                        "pass from its newest item again", cursor)
            stamp, last = "", ""
        size = max(1, min(int(page_size), _BATCH_LIMIT))
        quoted = chr(39) * 2
        clauses = ["[System.TeamProject] = @project"]
        params: dict[str, str | int] = {"$top": size}
        if updated_since:
            clauses.append(
                f"[System.ChangedDate] >= '{str(updated_since).replace(chr(39), quoted)}'")
        if stamp:
            clauses.append(_older_than(stamp, last))
        if updated_since or stamp:
            params["timePrecision"] = "true"
        try:
            if self._scope_epic:
                below = self._below()
                if not below:
                    return WorkItemPage()
                clauses += [within_epic(below)]
            query = ("SELECT [System.Id] FROM WorkItems WHERE " + " AND ".join(clauses)
                     + " ORDER BY [System.ChangedDate] DESC, [System.Id] DESC")
            found = self.ado.call("POST", "wit/wiql", body={"query": query}, params=params)
            chunk = [str(row.get("id")) for row in (found.get("workItems") or [])
                     if row.get("id")][:size]
            rows = self.ado.values("wit/workitems", params={
                "ids": ",".join(chunk), "fields": _HISTORY_FIELDS}) if chunk else []
            by_id = {str(r.get("id")): r for r in rows}
            items = [self._history_item(by_id[n]) for n in chunk if n in by_id]
        except Exception as exc:  # noqa: BLE001 — an unread page is None, never []
            log.warning("could not read the work items of %s (%s) — the caller is being told "
                        "UNREADABLE, not empty", self.project, str(exc)[:200])
            return None
        if chunk and not items:
            # the query named items whose fields could not be read: there is no key to go on from
            log.warning("work items %s were listed and none could be read — the page is "
                        "UNREADABLE", ",".join(chunk[:5]))
            return None
        more = len(chunk) >= size
        tail = items[-1] if items else None
        return WorkItemPage(items=items,
                            cursor=f"{tail.updated_at}|{tail.ref}" if more and tail else "")

    def _history_item(self, row: dict) -> WorkItem:
        fields = row.get("fields") or {}
        type_name = str(fields.get("System.WorkItemType") or self.work_item_type)
        state_name = str(fields.get("System.State") or "")
        closed = self._is_closed(type_name, state_name)
        reason = self._closed_reason(type_name, state_name) if closed else ""
        parent = fields.get("System.Parent")
        return WorkItem(
            ref=str(row.get("id") or fields.get("System.Id") or ""),
            state="closed" if closed else "open",
            type=fields.get("System.WorkItemType") or None,
            # as the tracker writes them — a consumer reads a project's own labels (#934)
            labels=split_tags(fields.get("System.Tags")),
            parent=str(parent) if parent else None,
            column=fields.get("System.BoardColumn") or None,
            opened_at=fields.get("System.CreatedDate") or None,
            closed_at=(fields.get("Microsoft.VSTS.Common.ClosedDate") or None) if closed else None,
            closing_reason=({"not_planned": "wont_do", "completed": "done"}.get(reason)
                            if closed else None),
            release=fields.get("System.IterationPath") or None,
            updated_at=str(fields.get("System.ChangedDate") or ""),
        )

    def _summaries(self, ids: list[str], *, wanted: str,
                   limit: int) -> tuple[list[TicketSummary], str]:
        """The board rows for `ids`, in the QUERY's order, keeping only the wanted lifecycle state
        — and the condition that names the cards older than the last one read (`_older_than`), `""`
        when none of them was.

        Chunked because `GET wit/workitems?ids=…` is capped by the service at 200 ids per call — a
        201st is not truncated, it is a 400 — so a board bigger than that has to arrive in pieces.

        THE FILTER RUNS INSIDE THE WALK AND THE LIMIT COUNTS SURVIVORS. Both halves are the fix to
        the same defect: filtering afterwards let the limit be spent on cards that were then thrown
        away (see `list_tickets`), and stopping early is what keeps the corrected version from
        reading every card up to the ceiling for a caller who asked for three. So a filtered read
        costs one request per 200 cards SCANNED rather than per 200 returned: the price of an
        answer that is not quietly short.
        """
        out: list[TicketSummary] = []
        key = ""
        for start in range(0, len(ids), _BATCH_LIMIT):
            chunk = ids[start:start + _BATCH_LIMIT]
            rows = self.ado.values("wit/workitems", params={
                "ids": ",".join(chunk), "fields": self._list_fields()})
            by_id = {str(r.get("id")): r for r in rows}
            for number in chunk:  # WIQL's order is what the query asked for; the batch's is not
                row = by_id.get(number)
                if row is None:
                    # A work item WIQL named and the batch read did not return. Skipping it
                    # silently would shrink the board by exactly the cards somebody just lost
                    # access to.
                    log.warning("work item %s was listed by the query and not returned by the "
                                "field read — it is missing from the board this caller sees",
                                number)
                    continue
                card = self._summary(row)
                key = _older_than(card.updated_at, number) if card.updated_at else ""
                if wanted != "all" and (card.state == "closed") is not (wanted == "closed"):
                    continue
                out.append(card)
                if 0 < limit <= len(out):
                    return out, key
        return out, key

    def relations_of(self, refs: list[str]) -> dict[str, CardRelations] | None:
        """Parent, children and predecessors of `refs` (`ReadsRelations`, #510): the batch read
        of work items with `$expand=relations`, `_BATCH_LIMIT` ids a request. With several
        repositories, one more such batch read says where the linked items outside `refs` are.

        A link to another organisation (`System.LinkTypes.Remote.*`) is left out: its id would be
        read as a card of this one."""
        try:
            wanted = {self.work_item_id(ref): str(ref) for ref in refs}
            rows = self._batch(list(wanted), {"$expand": "relations"})
            linked: dict[str, dict[str, list[str]]] = {}
            for number, row in rows.items():
                ends: dict[str, list[str]] = {}
                for rel in row.get("relations") or []:
                    end = ref_number(str(rel.get("url") or "").rstrip("/").rsplit("/", 1)[-1])
                    if end is not None:
                        ends.setdefault(str(rel.get("rel") or ""), []).append(str(end))
                linked[number] = ends
            known = dict(rows)
            if self._default_repo:
                unread = dict.fromkeys(
                    end for ends in linked.values() for rel, found in ends.items()
                    if rel in _RELATION_TYPES for end in found if end not in known)
                known.update(self._batch(list(unread), {"fields": "System.Id,System.AreaPath"}))
        except Exception as exc:  # noqa: BLE001 — unread relations are None, never "none"
            log.warning("could not read the relations of the work items of %s (%s) — the caller "
                        "is told they are unknown", self.project, str(exc)[:200])
            return None

        def named(numbers: list[str]) -> list[str]:
            return [self._ref_of(known.get(n) or {"id": n}) for n in numbers]

        out: dict[str, CardRelations] = {}
        for number, ends in linked.items():
            parent, children, predecessors = (named(ends.get(rel, [])) for rel in _RELATION_TYPES)
            out[wanted[number]] = CardRelations(
                parent=parent[0] if parent else "", children=children, depends_on=predecessors)
        return out

    def _batch(self, ids: list[str], params: dict[str, str]) -> dict[str, dict]:
        """`id → row` of the work items `ids`; one the token cannot read is absent, not a failure
        of the whole read (`errorPolicy=omit`)."""
        out: dict[str, dict] = {}
        for start in range(0, len(ids), _BATCH_LIMIT):
            rows = self.ado.values("wit/workitems", params={
                "ids": ",".join(ids[start:start + _BATCH_LIMIT]), "errorPolicy": "omit", **params})
            out.update({str(row.get("id")): row for row in rows if row})
        return out

    def _list_fields(self) -> str:
        """`_LIST_FIELDS`, with the area path when the product has several repositories."""
        return _LIST_FIELDS + (",System.AreaPath" if self._default_repo else "")

    def _ref_of(self, row: dict) -> str:
        """The card's ref as the board files it (`repo_for_area`, `qualify_ref`): bare for a card
        of the default repository and for every card of a product that names none."""
        number = str(row.get("id") or (row.get("fields") or {}).get("System.Id") or "")
        if not self._default_repo or not number:
            return number
        repo = repo_for_area(str((row.get("fields") or {}).get("System.AreaPath") or ""),
                             project=self.project,
                             areas={k.lower(): v for k, v in self._areas.items()})
        return qualify_ref(repo, number, self._default_repo)

    def _summary(self, row: dict) -> TicketSummary:
        from beeverforge.adapters.tracker.parse import depends_on_fields

        fields = row.get("fields") or {}
        formats = row.get("multilineFieldsFormat") or {}
        type_name = str(fields.get("System.WorkItemType") or self.work_item_type)
        state_name = str(fields.get("System.State") or "")
        closed = self._is_closed(type_name, state_name)
        body = description_text(fields.get("System.Description"),
                                str(formats.get("System.Description") or "html"))
        ref = self._ref_of(row)
        parent = fields.get("System.Parent")
        return TicketSummary(
            ref=ref,
            title=str(fields.get("System.Title") or ""),
            body=body,
            state="closed" if closed else "open",
            # THE SAME CATEGORY THE WRITE SIDE USES. `close_ticket(delivered=False)` looks for a
            # `Removed` state; this reads one back. Deriving delivery from `System.Reason` instead
            # would be reading a sentence the vendor composes ("Moved out of state Needs Action"),
            # and deriving it from the state NAME is what this module refuses everywhere.
            state_reason=self._closed_reason(type_name, state_name) if closed else "",
            labels=[t.lower() for t in split_tags(fields.get("System.Tags"))],
            assignees=[who] if (who := _identity(fields.get("System.AssignedTo"))) else [],
            updated_at=str(fields.get("System.ChangedDate") or ""),
            parent=str(parent) if parent else "",
            depends_on=depends_on_fields(body, ref)["depends_on"],
        )

    def _closed_reason(self, type_name: str, state_name: str) -> str:
        """`"not_planned"` for the Removed category, `"completed"` otherwise.

        A process with no Removed state (Basic, for an Issue — verified on the live board) can only
        ever answer `"completed"`, and `close_ticket` already says so in the comment it leaves. The
        two halves have to agree or a card the platform closed as NOT delivered comes back reading
        as delivered work, which is the eleven-duplicates incident with the arrow reversed."""
        wanted = _fold(state_name)
        for name, category in self._states(type_name):
            if _fold(name) == wanted:
                return "not_planned" if category == "removed" else "completed"
        return "completed"

    def ticket_url(self, ref: str) -> str:
        """`https://dev.azure.com/{org}/{project}/_workitems/edit/{id}` — where a human opens it.

        The API's own `_links.html.href` uses the project's GUID; this is the same page addressed by
        the name the person reading the link recognises."""
        try:
            number = self.work_item_id(ref)
        except AzureDevOpsError:
            # the contract allows an empty URL when the provider cannot say, and a caller pasting
            # a broken link into an alert is worse than one printing the bare ref
            log.warning("cannot build an azure devops URL for the ref %r", ref)
            return ""
        org = urllib.parse.quote(self.organization)
        project = urllib.parse.quote(self.project)
        return f"https://dev.azure.com/{org}/{project}/_workitems/edit/{number}"

    def budget(self) -> BudgetAnswer:
        """Azure DevOps meters by TSTU per identity and reports it only in response headers of the
        calls that spent it — there is no endpoint that says what is left before a call is made.
        The declared sentinel, rendered as a state of its own; never a `None` that reads as ok."""
        return NOT_REPORTED

    def person(self, ref: str) -> dict:
        """See `TrackerAdapter.person`. NO CALL IS MADE: on Azure DevOps the ref IS the answer.

        `assignees()` hands out `uniqueName`, the sign-in address — which is an EMAIL, the
        strongest signal a directory match has. Spending an identity API call to rediscover it
        would be a round trip per mention for a fact already in hand.

        THE DISPLAY NAME IS NOT RECOVERABLE FROM THE REF and is left empty rather than guessed at
        from the address: `a.silva@acme.com` is not a name a person recognises, and the caller's
        match treats a single word as a coin toss for precisely this reason.
        """
        who = (ref or "").strip()
        if not who:
            return {}
        return {"id": who, "name": "", "email": who.lower() if "@" in who else ""}

    def assignees(self, ref: str) -> list[str]:
        """Azure DevOps has ONE assignee; the protocol speaks in lists, so this is a list of at most
        one. Callers already treat the first entry as the owner to return a parked ticket to.

        The identity comes back as an object; `uniqueName` (the sign-in address) is the half that
        can be written back."""
        fields = (self._work_item(ref).get("fields") or {})
        who = _identity(fields.get("System.AssignedTo"))
        return [who] if who else []

    def set_assignees(self, ref: str, logins: list[str]) -> None:
        """Replace the assignee. An empty list clears the field, which is how a parked ticket with
        no previous owner is handed back to nobody in particular rather than to the bot."""
        self._patch(ref, [{"op": "add", "path": "/fields/System.AssignedTo",
                           "value": logins[0] if logins else ""}])

    @staticmethod
    def ado_tag(label: str) -> str:
        """The platform's label in the shape THIS provider accepts.

        Azure DevOps refuses any character outside the BMP — the platform's own marker
        `🤖 sdlc-working` is rejected whole, with or without the space (TF401407, seen live on
        every spelling). It keeps the space that Jira rejects, and it treats `;` as the separator
        between tags, so a label containing one would silently become two."""
        kept = "".join(" " if ch == ";" else ch for ch in (label or "") if ord(ch) <= 0xFFFF)
        return " ".join(kept.split()) or "beeverforge"

    def add_label(self, ref: str, label: str) -> None:
        """Add a tag. `add` on `System.Tags` unions with what is there (verified live), so this is
        one call and not a read-merge-write — which would be a lost-update race with whoever is
        editing tags in the browser."""
        self._patch(ref, [{"op": "add", "path": "/fields/System.Tags",
                           "value": self.ado_tag(label)}])

    def remove_label(self, ref: str, label: str) -> None:
        """Remove a tag. There is no remove op for `System.Tags`, so the remaining set is written
        back with `replace`; a tag the item does not carry is a no-op with no write at all."""
        wanted = self.ado_tag(label).lower()
        fields = (self._work_item(ref).get("fields") or {})
        current = split_tags(fields.get("System.Tags"))
        remaining = [t for t in current if t.lower() != wanted]
        if len(remaining) == len(current):
            return
        self._patch(ref, [{"op": "replace", "path": "/fields/System.Tags",
                           "value": "; ".join(remaining)}])

    def intake_state(self) -> str:
        """The state a work item this tracker creates is born in, as the deployment declared it —
        its backlog, `state_map: '{"backlog": …}'` — or `""`: the type's own first state, the one
        Azure DevOps gives an item created without one (#536).

        THE BOARD SAYS WHICH COLUMN THAT IS (`AzureBoardsBoard.intake_column`), and only together
        do they answer the money question: is a card filed now created in the column the poller
        picks up from? On the process the setup guide builds, the type's first state is `To Do`,
        and `To Do` is the pickup column.

        A DECLARED STATE THE TYPE DOES NOT HAVE raises `IntakeUnknown` (#543). The create sends it,
        Azure refuses it (`TF401320`) on every card, and the board — which shows it in no column —
        answered `""`, which the doctor passed as "the door places it in the backlog" (review of
        #547). Read off the type's own states, by name without case, the way `_is_closed` reads
        them; a type that lists none is not judged."""
        declared = self.state_map.get("backlog", "")
        if not declared:
            return ""
        states = [name for name, _category in self._states(self.work_item_type)]
        if states and _fold(declared) not in {_fold(s) for s in states}:
            from beeverforge.adapters.board.base import IntakeUnknown

            them = ", ".join(f"`{s}`" for s in states)
            raise IntakeUnknown(
                f"`state_map` declares the backlog {declared!r}, which is not a state of the "
                f"{self.work_item_type} type ({them}) — Azure DevOps refuses every work item "
                f"created in it",
                remedy=(f"correct the `backlog` entry of `state_map` under the tracker's options "
                        f"to one of {them}, or add {declared!r} to the {self.work_item_type} type "
                        f"in the inherited process"))
        return declared

    def create_ticket(self, *, title: str, body: str, repo: str = "") -> str:
        """Create a work item in the project's intake state and return its ref.

        The description is written AS MARKDOWN (`multilineFieldsFormat`): the bodies this platform
        writes are markdown, and stored as html a person reads `## Objective` as literal text.

        `repo` (#265 §6.2) is said the way this board says a card's repository — its AREA PATH
        (`adapters/board/azure_devops.py::_repo_for_area`, the reader of it): the leaf named after
        the repository, or the area the `areas` option maps to it. The ref stays the id, which is
        unique across the organisation; the repository travels on the item.

        BORN IN THE BACKLOG THE DEPLOYMENT DECLARED (#536). Created with no `System.State`, an item
        gets its type's first state — `To Do` on the Basic process, which is the pickup column —
        and the door's `filed` placed it in `Backlog`, a column that board does not have. The
        placement failed, the card stayed in the queue, and the poller started work nobody had
        queued (ADR-0019 §5). So the state the deployment calls its backlog goes on the create
        itself, and there is no moment, however short, in which the card sits in the queue: a
        move AFTER the create would leave one, and an hour of it whenever the move failed. With
        no backlog declared the item gets its type's first state as before — and the product role
        files nothing where that state is the queue (`board.base.intake`)."""
        area = self._area_for(repo)
        state = self.intake_state()
        created = self.ado.call(
            "POST", f"wit/workitems/${urllib.parse.quote(self.work_item_type)}",
            content_type=JSON_PATCH,
            body=[{"op": "add", "path": "/fields/System.Title", "value": title},
                  *self._description_ops(body),
                  *([{"op": "add", "path": "/fields/System.State", "value": state}]
                    if state else []),
                  *([{"op": "add", "path": "/fields/System.AreaPath", "value": area}]
                    if area else [])])
        number = created.get("id")
        if not number:
            # a create that answered 200 without an id leaves a card nobody can address; the
            # splitter would file another one on the next pass
            raise AzureDevOpsError(
                f"azure devops accepted the work item {title!r} but returned no id: {created!r}")
        return str(number)

    def find_ticket(self, *, title: str) -> str | None:
        """Ref of an OPEN work item with exactly this title, or None (splitter idempotency).

        Two calls on purpose. WIQL answers with ids only and its `=` is case-insensitive, so the
        exact comparison and the open/closed decision both need the fields — and the second is a
        CATEGORY decision, which no WIQL predicate can express without hardcoding the client's
        state names."""
        # WIQL is SQL-shaped: a quote inside a literal is doubled. Unescaped, a title like
        # `an O'Brien "quoted" title` answers 400 ("Expecting closing quote") — verified live — and
        # the splitter's one guard against filing a duplicate would be the thing that failed.
        escaped = (title or "").replace("'", "''")
        # WITHIN THE EPIC'S SUBTREE (#235), or the splitter and the product role reuse another
        # Epic's open card of the same title instead of filing their own. `_below` RAISES when the
        # scope cannot be told, because `None` here already means "nothing of that title": an
        # unreadable scope answered `None` would make the caller file a duplicate.
        scope = ""
        if self._scope_epic:
            below = self._below()
            if not below:
                return None
            scope = f"AND {within_epic(below)} "
        query = ("SELECT [System.Id] FROM WorkItems "
                 "WHERE [System.TeamProject] = @project "
                 f"AND [System.Title] = '{escaped}' {scope}ORDER BY [System.Id] DESC")
        found = self.ado.call("POST", "wit/wiql", body={"query": query})
        ids = [str(row.get("id")) for row in (found.get("workItems") or []) if row.get("id")]
        # EVERY ONE THAT SHARES IT, the service's 200 at a time: an open card past the first 200 of
        # a title that comes back every night is still the one not to file again
        for start in range(0, len(ids), _BATCH_LIMIT):
            rows = self.ado.values("wit/workitems", params={
                "ids": ",".join(ids[start:start + _BATCH_LIMIT]),
                "fields": "System.Id,System.Title,System.State,System.WorkItemType"})
            for row in rows:
                fields = row.get("fields") or {}
                if str(fields.get("System.Title") or "").strip() != (title or "").strip():
                    continue
                if self._is_closed(str(fields.get("System.WorkItemType") or self.work_item_type),
                                   str(fields.get("System.State") or "")):
                    continue
                return str(row.get("id"))
        return None

    def update_body(self, ref: str, body: str) -> None:
        """Replace the description — the one destructive write on this port, and it rewrites what
        somebody else wrote. Stored as markdown for the same reason `create_ticket` does."""
        self._patch(ref, self._description_ops(body))

    def update_body_over(self, ref: str, body: str, *, instead_of: str) -> bool:
        """`update_body`, only while the card says `instead_of`: False, and nothing written, when it
        says something else by now. The revision it was read at goes with the write, and the board
        refuses the two together when the card was changed in between."""
        data = self._work_item(ref)
        fields = data.get("fields") or {}
        formats = data.get("multilineFieldsFormat") or {}
        said = description_text(fields.get("System.Description"),
                                str(formats.get("System.Description") or "html"))
        if said != instead_of:
            return False
        at = [{"op": "test", "path": "/rev", "value": data["rev"]}] if data.get("rev") else []
        try:
            self._patch(ref, [*at, *self._description_ops(body)])
        except AzureDevOpsError as exc:
            if at and exc.status in (409, 412):
                return False
            raise
        return True

    def close_ticket(self, ref: str, reason: str, *, delivered: bool = True) -> None:
        """Close the work item with a final comment.

        CLOSED IS NOT DELIVERED. Azure DevOps says the difference with the `Removed` category, and
        `delivered=False` looks for it. The Basic process has no Removed state for an Issue —
        verified on the live board — so on such a process the card can only land in the Completed
        state, and the comment SAYS the work did not happen. Silence there is precisely how eleven
        cards closed as duplicates came back downstream as delivered work."""
        states = self._states(self.work_item_type)
        target = None
        if not delivered:
            target = next((name for name, cat in states if cat == "removed"), None)
        if target is None:
            target = self._state_for_key("done")
        if target is None:
            raise AzureDevOpsError(
                f"work item type {self.work_item_type!r} declares no state this platform can close "
                f"into (states: {[n for n, _ in states] or 'none readable'}). Map one with the "
                f"project's tracker option `state_map`.")

        note = reason or ""
        if not delivered and not any(cat == "removed" for _n, cat in states):
            # IN THE PROJECT'S LANGUAGE, asked of the catalogue (#160, #203). It was an English
            # sentence composed here, on a Portuguese board too, and the language guard could not
            # see it: the text reached `comment` through this variable. The entry names no vendor
            # and says what this one did — the card shows `target` because nothing on it could
            # record otherwise. `product.voice` imports nothing but the standard library.
            from beeverforge.product.voice import closed_not_delivered_note

            said = closed_not_delivered_note(status=f"**{target}**", language=self.language)
            note = (note + "\n\n" if note else "") + f"_{said}_"
        if note:
            self.comment(ref, note)
        self._patch(ref, [{"op": "add", "path": "/fields/System.State", "value": target}])

    def update_title(self, ref: str, title: str) -> None:
        """`System.Title`, the same patch shape every other field write here uses."""
        self._patch(ref, [{"op": "add", "path": "/fields/System.Title",
                           "value": (title or "").strip()}])

    def reopen_ticket(self, ref: str) -> None:
        """Back to the state this deployment means by `todo`, the mirror of `close_ticket`.

        RAISES BY NAME WHEN NOTHING ANSWERS, exactly as closing does: a process whose states this
        platform cannot map is a configuration a person fixes with `state_map`, and a reopen that
        returned quietly would leave the card closed while the operator was told it was back."""
        target = self._state_for_key("todo")
        if target is None:
            states = self._states(self.work_item_type)
            raise AzureDevOpsError(
                f"work item type {self.work_item_type!r} declares no state this platform can "
                f"reopen into (states: {[n for n, _ in states] or 'none readable'}). Map one with "
                f"the project's tracker option `state_map`.")
        self._patch(ref, [{"op": "add", "path": "/fields/System.State", "value": target}])

    # ---- optional linkage (ADR-0013 D3) ---------------------------------------------------

    def link_child(self, parent_ref: str, child_ref: str) -> None:
        """Azure DevOps's native hierarchy link, written from the CHILD (`Hierarchy-Reverse` is
        "my parent"). Best-effort by contract: a process whose types forbid the pairing — Basic
        allows Issue under Issue, which is not true of every process — still splits correctly
        through the deterministic titles."""
        try:
            parent = self._work_item(parent_ref)
            self._patch(child_ref, [{
                "op": "add", "path": "/relations/-",
                "value": {"rel": "System.LinkTypes.Hierarchy-Reverse", "url": parent["url"]},
            }])
        except Exception as exc:  # noqa: BLE001 — the split works without native linkage
            log.info("could not link %s under %s (%s) — the split still holds through titles",
                     child_ref, parent_ref, exc)

    def children_of(self, parent_ref: str) -> list[str]:
        """Refs of the work items linked under this one."""
        try:
            item = self._work_item(parent_ref, expand="relations")
        except Exception as exc:  # noqa: BLE001 — "unknown" must never read as "no children"
            log.warning("could not list the children of %s (%s) — the splitter will fall back to "
                        "matching by title, which is correct but slower", parent_ref, exc)
            return []
        out: list[str] = []
        for rel in item.get("relations") or []:
            if str(rel.get("rel") or "") != "System.LinkTypes.Hierarchy-Forward":
                continue
            child = ref_number(str(rel.get("url") or "").rstrip("/").rsplit("/", 1)[-1])
            if child is not None:
                out.append(str(child))
        return out

    # ---- identity, the two optional capabilities (ADR-0049 D7) --------------------------
    def identity_of(self, subject_id: str) -> str:
        """`""` — an Azure `uniqueName` is not a platform id.

        NOT A FAILURE AND NOT A GAP: the bridge between a platform id and this vendor's
        namespace is a thing the deployment DECLARES (`Project.people`), and the caller
        reads that map first. A row inventing an answer here would put one person's name
        on another person's question."""
        return ""

    def mention(self, login: str) -> str:
        """The name unchanged — today's answer, now said by the row. Azure Boards notifies on a
        mention stored as its own element carrying the identity; a plain `@name` in a
        comment body notifies nobody, so the honest rendering is the name itself."""
        return (login or "").strip()


# ---- shapes this vendor answers in --------------------------------------------------------

def _areas_of(raw: object) -> dict[str, str]:
    """The `areas` option — `'{"Portal": "dsk-ui"}'`, a JSON map as every map on `options` is —
    or {} when it is absent or not one: the leaf-name convention then names every area."""
    import json

    if isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(str(raw or "") or "{}")
        except ValueError:
            log.warning("the tracker's `areas` option is not a JSON map (%r) — a card filed in "
                        "another repository goes under the area named after it", raw)
            return {}
    return {str(k).strip(): str(v).strip() for k, v in (data or {}).items()
            if str(k).strip() and str(v).strip()} if isinstance(data, dict) else {}


def _older_than(stamp: str, ref: str) -> str:
    """The condition that names the cards after one, newest changed first and ties by id: the key
    a board is walked by, page after page."""
    at = stamp.replace("'", "''")
    return (f"([System.ChangedDate] < '{at}' OR ([System.ChangedDate] = '{at}' "
            f"AND [System.Id] < {int(ref)}))")


def split_tags(raw: object) -> list[str]:
    """`System.Tags` is ONE semicolon-separated string, not a list; an item with no tags has no
    field at all rather than an empty one."""
    return [part.strip() for part in str(raw or "").split(";") if part.strip()]


def for_storage(text: str) -> str:
    """Text as Azure DevOps's sanitiser will leave it alone — the write half of the round trip.

    `quote=False`: the sanitiser leaves `"` and `'` untouched (verified), so escaping them would
    only put `&quot;` inside code fences, where a markdown renderer shows entities literally. It is
    `&`, `<` and `>` that are rewritten, and `&` has to go first — which `html.escape` does — or the
    escape of a body that already contains `&lt;` would not survive its own round trip."""
    return html.escape(str(text or ""), quote=False)


def _identity(value: object) -> str | None:
    """The writable half of an Azure DevOps identity — `uniqueName` is the sign-in address, and it
    is what `System.AssignedTo` accepts back on a write. `displayName` is not."""
    if isinstance(value, dict):
        return str(value.get("uniqueName") or "") or None
    return str(value or "") or None


def _fold(name: str) -> str:
    """A state name reduced to what it says: lowercase, unpadded, single-spaced."""
    return " ".join(str(name or "").lower().split())


class _HtmlToMarkdown(HTMLParser):
    """Azure DevOps's stored HTML back into the markdown `parse_ticket_body` reads.

    Not a general HTML renderer: it recovers the four things a ticket body carries — headings,
    bullets, line breaks and text. Both authoring styles have to survive. Somebody who types
    `## Objective` into the browser editor gets `<div>## Objective</div>`, and somebody who uses the
    toolbar's Heading 2 gets `<h2>Objective</h2>`; both must come out as a markdown heading, because
    the alternative is the platform telling a ticket's author that their ticket has no objective."""

    _HEADINGS = {f"h{n}": n for n in range(1, 7)}
    _BLOCKS = {"div", "p", "br", "tr", "li", "ul", "ol", "table", "blockquote", "pre", "hr",
               "section", "article"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._depth = 0  # how many lists deep the parse is
        self._bullet = False  # a `<li>` has opened and its `- ` is not written yet

    def _newline(self) -> None:
        if self._parts and not self._parts[-1].endswith("\n"):
            self._parts.append("\n")

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ARG002 — attributes carry nothing
        level = self._HEADINGS.get(tag)
        if level:
            self._newline()
            self._parts.append("#" * level + " ")
        elif tag == "li":
            self._newline()
            self._bullet = True  # the `- ` goes before the item's first text, not before its block
        elif tag in self._BLOCKS:
            if tag in ("ul", "ol"):
                self._depth += 1
            self._newline()

    def handle_endtag(self, tag: str) -> None:
        if tag == "li" and self._bullet:
            self._parts.append("- ")  # an item with no text is still an item
            self._bullet = False
        if tag in self._HEADINGS or tag in self._BLOCKS:
            self._newline()
        if tag in ("ul", "ol") and self._depth:
            self._depth -= 1
            if not self._depth:
                # #96: a list ends on a blank line, or lazy continuation reads the next paragraph
                # into its last criterion.
                self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._bullet:
            if not data.strip():
                return
            self._parts.append("- ")
            self._bullet = False
        self._parts.append(data)

    def text(self) -> str:
        # `\xa0` because `&nbsp;` decodes to it, and a heading that starts with one is not a
        # heading any more — the marker survives while the section it names disappears.
        lines = [line.replace("\xa0", " ").rstrip()
                 for line in "".join(self._parts).replace("\r\n", "\n").split("\n")]
        out: list[str] = []
        for line in lines:
            if not line and out and not out[-1]:
                continue  # runs of empty block tags collapse to one blank line
            out.append(line)
        return "\n".join(out).strip()


def description_text(raw: object, stored_format: str = "html") -> str:
    """A work item's description as the markdown the platform's parser expects.

    `multilineFieldsFormat` is the vendor telling us which it stored; anything that is not markdown
    goes through the converter, which is a no-op on plain text.

    Either way the entities come off. The sanitiser escapes what it stores whatever the declared
    format is (`A & B` reads back `A &amp; B`), so a markdown body handed to `parse_ticket_body`
    raw would put `&amp;` and `&lt;` into a criterion, a prompt and a client's screen. The html
    branch already does this — `convert_charrefs` — so this is the two branches agreeing rather
    than a new rule."""
    body = str(raw or "")
    if not body or _fold(stored_format) == "markdown":
        return html.unescape(body)
    parser = _HtmlToMarkdown()
    parser.feed(body)
    parser.close()
    return parser.text()
