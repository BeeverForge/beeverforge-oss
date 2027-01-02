"""What each read of the front-end API answers, as a model (#678, slice a).

The routes in `app.py` answered `-> dict`, so the description FastAPI serves said "an object" for
the floor, the board and the inbox alike, and a screen of one's own had to read another screen's
code to learn what any of them carries. Each read route now declares one of these as its
`response_model`, and the description names its fields.

THE BODIES DID NOT CHANGE, AND TWO RULES KEEP IT SO:

  · EVERY MODEL ALLOWS WHAT IT DOES NOT NAME (`extra="allow"`). A key a route adds tomorrow, or one
    a nested producer carries today and nothing here spells out, reaches the client as it did —
    a model that filtered it would be a body change made by a declaration.
  · A KEY A ROUTE LEAVES OUT STAYS OUT. The routes declare these with
    `response_model_exclude_unset=True` (`app._reads`), so a field with a default is never written
    into a body that did not carry it: `pr` is absent from a board with no board, not `null`.

NO FIELD IS REQUIRED, AND EVERY ONE MAY BE `None`. The rows behind these bodies are read from
journals, stores and the engine, and a row written before a field existed, or by a producer that
leaves it null, is still a row the panel showed before these were declared. A body the model refuses
is a 500 on the panel, and a declaration must not be what breaks a page — so a field names what a
read carries, and never what it must.

A NUMBER IS `int | float`, never `float`: validated as `float`, a `3` is sent as `3.0`.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_serializer, model_validator

#: A count or an amount, sent as the route computed it — see the module's last paragraph.
Number = int | float


class ReadModel(BaseModel):
    """A body one read route answers: its named fields, and whatever else it carries."""

    model_config = ConfigDict(extra="allow")


class ListRead(ReadModel):
    """A bare list when unconfined; `{items, confined_to}` when confined."""

    confined_to: list[str] | None = None

    @property
    def root(self) -> list[Any]:
        """The rows, under the name the old `RootModel` list answered them."""
        return self.items  # type: ignore[attr-defined]

    @model_validator(mode="before")
    @classmethod
    def _list_or_confined(cls, data):
        if isinstance(data, list):
            return {"items": data}
        return data

    @model_serializer(mode="wrap")
    def _answer(self, handler, info):
        data = handler(self)
        if info.mode == "json":
            if data.get("confined_to") is None:
                return data.get("items", [])
            return {"items": data.get("items", []), "confined_to": data["confined_to"]}
        return data

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema, handler):
        """BOTH SHAPES ARE DESCRIBED: a client generated from the description of an object alone
        could not read the bare list an unconfined caller is answered."""
        written = handler(core_schema)
        confined = handler.resolve_ref_schema(written)
        rows = dict(confined["properties"]["items"])
        rows.pop("title", None)
        described = {k: confined.pop(k) for k in ("title", "description") if k in confined}
        names = {"type": "array", "items": {"type": "string"}, "title": "Confined To"}
        whole = {**confined, "required": ["items", "confined_to"],
                 "properties": {**confined["properties"], "confined_to": names}}
        confined.clear()
        confined.update({**described, "anyOf": [rows, whole]})
        return written


class Refusal(ReadModel):
    """What a read answers when it refuses: ONE SENTENCE in `detail` — the shape every refusal of
    this API has (`docs/reference/the-front-end-api.md`, *Refusals*), declared for the statuses a
    read names (`app._read`'s `refusals`) so its description says them beside the body."""

    detail: str | None = None


class PreviewServiceRead(ReadModel):
    """One service exposed by a live preview."""

    name: str | None = None
    url: str | None = None
    from_change: bool | None = None
    health: str | None = None


class PreviewRead(ReadModel):
    """One preview's status and short-lived links, when a deployment exposes previews."""

    unit: str | None = None
    state: str | None = None
    live: bool | None = None
    services: list[PreviewServiceRead] | None = None
    headline: str | None = None
    starting: str | None = None
    started_at: int | None = None
    ended_at: int | None = None
    link: str | None = None
    images: dict[str, str] | None = None
    base_moved: dict[str, str] | None = None
    notes: list[str] | None = None
    missing: list[str] | None = None
    stale: list[str] | None = None
    proposal_url: str | None = None
    log_dir: str | None = None
    expires_at: int | None = None
    commits: dict[str, str] | None = None
    cards: list[str] | None = None
    pr_urls: list[str] | None = None
    started_by: str | None = None
    who: str | None = None
    can_start: bool | None = None
    own_shape: str | None = None
    shape_from: str | None = None
    can_allow_shape: bool | None = None
    why: str | None = None


# ── the floor ───────────────────────────────────────────────────────────────────────────────────

class FloorRead(ReadModel):
    """`/api/floor[/{project}]` — whether the factory is working (`floor.ladder.FloorState`)."""

    scope: str | None = None
    word: str | None = None
    short: str | None = None
    level: str | None = None
    rung: int | None = None
    cause: str | None = None
    clause: str | None = None
    line: str | None = None
    detail: str | None = None
    cmd: str | None = None
    meta: str | None = None
    actions: list[dict[str, Any]] | None = None
    also: list[dict[str, Any]] | None = None
    also_more: int | None = None
    census: dict[str, Any] | None = None
    census_line: str | None = None
    per_project: dict[str, Any] | None = None
    ok: bool | None = None
    #: the projects a confined caller's answer is cut to, sorted; absent for an unconfined caller
    confined_to: list[str] | None = None


# ── the projects ────────────────────────────────────────────────────────────────────────────────

class ProjectRow(ReadModel):
    """One project this deployment runs: the kind of each axis, its board, whether pickup is on,
    the labels it picks up first (`pickup_priority`, empty for board order) and its box's verdict
    (`box_prove.health`), whose `image_in_effect`, `digest_in_effect` (empty when only a tag is
    known) and `image_said` name the image the next job runs. `board` is the tracker's board option
    as the registry holds it, a number or a name."""

    name: str | None = None
    repo_path: str | None = None
    tracker: str | None = None
    forge: str | None = None
    ci: str | None = None
    board: str | int | None = None
    enabled: bool | None = None
    #: `on` or `off`: whether this deployment runs the project's scheduled rounds.
    rounds: str | None = None
    box: dict[str, Any] | None = None
    #: The labels this project picks up first, in order; empty is board order.
    pickup_priority: list[str] | None = None
    #: The labels a card must carry one of to be picked up; empty picks up every card.
    pickup_requires_any: list[str] | None = None


class ProjectsRead(ListRead):
    """`/api/projects` — the projects this deployment runs; `confined_to` when confined."""

    items: list[ProjectRow] = Field(default_factory=list)


class AddressRead(ReadModel):
    """`/api/address` — how the door would read a repository address: the kind every axis would be
    written as (`""` when refused), whether owner/name and a board apply, and the door's refusal."""

    kind: str | None = None
    coordinates: bool | None = None
    refusal: str | None = None


class RequesterRecordRead(ReadModel):
    """`/api/v1/card/{project}/{issue}/requester` — the record the core kept when it opened a card:
    the card's reference, the requester's identity as the core knows it, the conversation the
    request came from and when. `recorded` is `false` for a card the core did not open (opened by
    hand, or before this record existed), and the three fields are `null` then — which is not the
    same as nobody having asked."""

    project: str | None = None
    issue: str | None = None
    card: str | None = None
    recorded: bool | None = None
    requester: str | None = None
    conversation: str | None = None
    at: str | None = None


class CoordinatorMessage(ReadModel):
    """One narrated update from a tech-lead coordinator (pickup, merge, deploy)."""

    project: str | None = None
    id: Number | None = None
    text: str | None = None
    kind: str | None = None


class CoordinatorMessagesRead(ListRead):
    """`/api/coordinator/messages` — the coordinators' recent narrated updates."""

    items: list[CoordinatorMessage] = Field(default_factory=list)


class PromoteRead(ReadModel):
    """`/api/promote/{project}/{issue}` — what the production approval asks: the latest tag, the
    suggested bumps of it, who may approve, the prefix a release tag carries, and the step-up
    window the dialog shows."""

    latest_tag: str | None = None
    suggestions: dict[str, str | None] | None = None
    approvers: list[Any] | None = None
    tag_prefix: str | None = None
    step_up_seconds: int | None = None
    step_up_problem: str | None = None


# ── the jobs ────────────────────────────────────────────────────────────────────────────────────

class JournalJob(ReadModel):
    """One local job, read from its journal (`/api/jobs`, `/api/attention`)."""

    project: str | None = None
    issue: str | None = None
    state: str | None = None
    updated: str | None = None
    events: int | None = None
    pr_url: str | None = None
    cost_usd: Number | None = None
    #: On `/api/attention` only: why the entry could not be checked against its ticket (#651).
    note: str | None = None


class JournalJobs(ListRead):
    """The local jobs, the most recently updated first."""

    items: list[JournalJob] = Field(default_factory=list)


class Option(ReadModel):
    key: str | None = None
    label: str | None = None
    consequence: str | None = None


class GateLook(ReadModel):
    """What was looked at before a production gate. `stage` is the stage a person is asked to look
    at, `""` when the project has none; `url` the address it declares for it, `""` when it declares
    none. `verified` is whether the promotion observed that stage: `false` means that no stage was
    verified before this gate, `null` that the run was recorded before this was said."""

    stage: str | None = None
    url: str | None = None
    verified: bool | None = None


class EngineJob(ReadModel):
    """One job as the durable engine lists it (`runtime.temporal.view.list_jobs`).

    `need` is why the job needs a person, one of the vocabulary's `needs`, and `options` the choices
    offered about it, as `/api/v1/inbox` gives them: `[]` where the ask carries no list (a decision
    has its own in `action.decision`, an approval is a form, a rate limit waits). Both are `None`
    on a job nobody is asked about.

    `unread` is true when the job did not answer, usually because its worker is gone: `state` is
    then `running`, which is all the engine says of it, and whether it waits for a person is not
    known."""

    workflow_id: str | None = None
    run_id: str | None = None
    project: str | None = None
    issue: str | None = None
    title: str | None = None
    status: str | None = None
    state: str | None = None
    action: dict[str, Any] | None = None
    attention: bool | None = None
    wedged: bool | None = None
    unread: bool | None = None
    need: str | None = None
    options: list[Option] | None = None
    #: only of a job at its production gate; `null` otherwise, and when it could not be asked
    look: GateLook | None = None


class EngineJobsRead(ReadModel):
    """`/api/temporal/jobs` — the jobs, live. `jobs` is `None` when nobody could ask the engine,
    `[]` when it answered and nothing is there. A connected answer says where the engine's UI is
    (`ui_base`), and the sentence that stands in for the link when nobody said (`ui_hint`, `""`
    when `ui_base` is known)."""

    connected: bool | None = None
    build: dict[str, Any] | None = None
    jobs: list[EngineJob] | None = None
    address: str | None = None
    ui_base: str | None = None
    ui_hint: str | None = None
    error: str | None = None
    intake: dict[str, Any] | None = None
    #: the projects a confined caller's jobs are cut to, sorted; absent for an unconfined caller
    confined_to: list[str] | None = None


class JobDetailRead(ReadModel):
    """`/api/jobs/{project}/{issue}/detail` — one job's briefing, or `connected: false` and why.

    `failure` is the whole text a job that failed past its retries failed with, held or ended, with
    every credential in it shown as `[credential withheld]`; the note and `why` quote its beginning.
    `null` where the job has none, as one that was cancelled or that the engine ended: its note is
    then all there is. `failure_cut` is `true` when some of the text was dropped. At most 6,000
    characters are kept, the end of a longer text, which then begins with `…`; what docker or git
    said past 4,000 has `…[its start was dropped]` where its start was. Both are absent where
    nothing could be read to say it: the job did not answer (`unread`), the engine did not give what
    a closed job ended on, or the body is an `error`."""

    connected: bool | None = None
    error: str | None = None
    failure: str | None = None
    failure_cut: bool | None = None
    look: GateLook | None = None


# ── the board ───────────────────────────────────────────────────────────────────────────────────

class BoardCard(ReadModel):
    """One card of a board read.

    `requester` is who asked for the card, as the platform names people, and `requester_forge` the
    same person as the tracker names them. Both are read from the card's text: its front matter,
    else the labelled line an older card carries. `null` means the text names nobody, never an
    empty string. `requester_read` is `false` when there was no text to read them from, so who asked
    cannot be told, which is not the same as nobody.

    `requirement` is the number of the requirement the card says it carries out, read by
    `_cited_requirement` from the card's own `## Source` section (or, for a defect, its heading).
    `null` when the card cites none, or when its text cannot be parsed (which is logged and never
    fails the read).

    THESE ARE THE CARD'S OWN TEXT: anybody who can write the card can change them. A rule about who
    may do what holds them no higher than the card's body."""

    ref: str | None = None
    column: str | None = None
    title: str | None = None
    labels: list[str] | None = None
    updated_at: str | None = None
    requester: str | None = None
    requester_forge: str | None = None
    requester_read: bool | None = None
    #: the requirement the card says it carries out (#1179), read from its own text; `null` when
    #: it cites none. No more trustworthy than the body it came from.
    requirement: int | None = None
    #: the areas of the repository the card is expected to touch (#1162), where they came from
    #: (`card`, `sizer`, `text` or `unknown`), and the one sentence that says it, in the project's
    #: language. A card written before the field reads `["unknown"]`.
    areas: list[str] | None = None
    areas_source: str | None = None
    areas_said: str | None = None
    #: The card's place in its epic and what it waits for (#510), as refs alone: `parent` is the
    #: parent card's ref or `None`, `children` its linked children, `depends_on` the cards its
    #: `depends_on` front matter and the tracker's own blocking links name. Empty when the card has
    #: none. `relations_read` is `false` when the tracker could not answer for this card: then
    #: `null` means unknown, and what is listed may not be all. `children_more` is `true` when the
    #: card has children that `children` does not list.
    parent: str | None = None
    children: list[str] | None = None
    depends_on: list[str] | None = None
    children_more: bool | None = None
    relations_read: bool | None = None


class CardComment(ReadModel):
    author: str | None = None
    body: str | None = None
    created_at: str | None = None


class CardDetail(ReadModel):
    """The card a person opened: `readable: false` when it could not be read, and `comments: None`
    when its thread could not be, which is not `[]`."""

    ref: str | None = None
    readable: bool | None = None
    title: str | None = None
    body: str | None = None
    comments: list[CardComment] | None = None
    state: str | None = None
    opened_by_product: str | None = None
    #: `{"url", "merged"}` as the card's record names it; None when no job opened one
    pull_request: dict[str, Any] | None = None


class PullRequestDetail(ReadModel):
    """The pull request a person opened (`app._pr_detail`). `events: None` could not be read."""

    ref: str | None = None
    state: str | None = None
    readable: bool | None = None
    body: str | None = None
    diff: str | None = None
    events: list[dict[str, Any]] | None = None
    refused: str | None = None
    can_merge_here: bool | None = None


class ColumnWindow(ReadModel):
    """What one column of a board read shows and how much there is (T5): `shown` cards in it,
    `total` in all (None when they could not be counted), the window — the last `days` days (None
    for every card), at most `at_most`, from the `offset`-th newest — whether `more` follow, and
    `said`, the sentence a header shows ("19 delivered in the last 14 days, 53 in all")."""

    shown: int | None = None
    total: int | None = None
    days: int | None = None
    at_most: int | None = None
    offset: int | None = None
    more: bool | None = None
    said: str | None = None


class BoardRead(ReadModel):
    """`/api/board/{project}` — `columns`/`cards` are `None` when the board could not be read.

    `column_keys` is the stage of each of `columns`, in the same order: `backlog`, `todo`,
    `in_progress`, `in_review`, `needs_review`, `needs_action`, `done`, or `""` for a column the
    project maps to no stage. `pickup_column` is the column work is picked up from, which a
    misconfigured board may not have. `backlog_column` is the column of a card nobody queued, and
    `None` on a board that has none. All three are `None` wherever `columns` is. `why` is the
    sentence of a board that was read and has no columns (#689), where `columns` is `None`, or of
    one that was read in part, where they are there."""

    project: str | None = None
    columns: list[str] | None = None
    column_keys: list[str] | None = None
    pickup_column: str | None = None
    backlog_column: str | None = None
    cards: list[BoardCard] | None = None
    #: per column key (`done`), what the read shows and how much there is (T5); `done=all` and
    #: `done_offset` page through every delivered card
    windows: dict[str, ColumnWindow] | None = None
    poll_seconds: Number | None = None
    board: bool | None = None
    card: CardDetail | None = None
    pr: PullRequestDetail | None = None
    why: str | None = None


class CardRead(ReadModel):
    """`/api/v1/cards/{project}/{ref}` — one card's detail, as the board's drawer reads it, and no
    part of the board around it: no columns, no other card. `readable: false` when the tracker did
    not answer the card; `comments_count` is how many comments it has, `null` when the thread could
    not be read, and the comments themselves are paged by `CardCommentsRead`."""

    ref: str | None = None
    readable: bool | None = None
    state: str | None = None
    title: str | None = None
    body: str | None = None
    opened_by_product: str | None = None
    started: bool | None = None
    finished: bool | None = None
    removes: bool | None = None
    open: bool | None = None
    words: dict[str, Any] | None = None
    #: `{"url", "merged"}` as the card's record names it; None when no job opened one
    pull_request: dict[str, Any] | None = None
    comments_count: int | None = None


class CardCommentsRead(ReadModel):
    """`/api/v1/cards/{project}/{ref}/comments` — one page of a card's thread. `comments` is `null`
    when the thread could not be read and `[]` when nobody has commented; `total` counts the whole
    thread (also `null` when unreadable); `next_cursor` is the `cursor` of the page after this one,
    `""` at the end."""

    ref: str | None = None
    readable: bool | None = None
    comments: list[CardComment] | None = None
    total: int | None = None
    next_cursor: str | None = None


# ── what needs a person ─────────────────────────────────────────────────────────────────────────

class HowToAnswer(ReadModel):
    method: str | None = None
    url: str | None = None


class InboxItem(ReadModel):
    """One thing a person must answer, and exactly how to POST the answer.

    Of `kind` `unread`, a running job that did not answer, usually because its worker is gone:
    whether it waits for a person is not known, and there is no `answer`."""

    project: str | None = None
    issue: str | None = None
    title: str | None = None
    state: str | None = None
    kind: str | None = None
    note: str | None = None
    pr_url: str | None = None
    review: dict[str, Any] | None = None
    parked_at: Any = None
    wakes_at: Any = None
    retry_at: Any = None
    answer: HowToAnswer | None = None
    decision: dict[str, Any] | None = None
    options: list[Option] | None = None
    accepted: dict[str, Any] | None = None
    #: only of an item at a production gate
    look: GateLook | None = None


class InboxRead(ListRead):
    """`/api/inbox` — what needs a person right now, in one shape for every channel."""

    items: list[InboxItem] = Field(default_factory=list)


class ParkedDecision(ReadModel):
    project: str | None = None
    issue: str | None = None
    title: str | None = None
    state: str | None = None
    decision: dict[str, Any] | None = None


class DecisionsRead(ListRead):
    """`/api/decisions` — every job parked on a person's decision, with its question and options."""

    items: list[ParkedDecision] = Field(default_factory=list)


# ── the budget ──────────────────────────────────────────────────────────────────────────────────

class BudgetRow(ReadModel):
    """One tracker credential's budget (`floor.reading.budgets`). `state` is
    `ok | low | unread | not_reported`; the numbers are there only for a vendor that reports one."""

    state: str | None = None
    kind: str | None = None
    projects: list[str] | None = None
    vendor: str | None = None
    resource: str | None = None
    remaining: Number | None = None
    limit: Number | None = None
    reset_epoch: Number | None = None
    floor: Number | None = None
    reset_at: str | None = None
    error: str | None = None


class BudgetRead(ReadModel):
    """`/api/budget` — one row per credential, and the one row a single sentence renders;
    `confined_to` when the caller is confined."""

    summary: BudgetRow | None = None
    rows: list[BudgetRow] | None = None
    confined_to: list[str] | None = None


# ── the loops and the messages ──────────────────────────────────────────────────────────────────

class WaitingLoop(ReadModel):
    kind: str | None = None
    subject: str | None = None
    about: str | None = None
    owner: str | None = None
    state: str | None = None
    opened: str | None = None
    chased: str | None = None
    context: dict[str, Any] | None = None


class LoopsRead(ReadModel):
    """`/api/loops/{project}` — everything the agents are still waiting on."""

    project: str | None = None
    waiting: list[WaitingLoop] | None = None


class ChannelMessage(ReadModel):
    kind: str | None = None
    text: str | None = None
    ts: str | None = None
    channel: str | None = None
    token: str | None = None
    answer: str | None = None
    by: str | None = None


class PendingQuestion(ReadModel):
    """One question that waits for a person. `action` is the catalogue row its answer is admitted
    as, the same for every option: `ask` when it stages nothing, else the staged proposal's row.
    `issue` is the card that row's decision depends on, to ask `GET /api/v1/may` with, and `""`
    when it depends on none or on several."""

    token: str | None = None
    text: str | None = None
    ts: str | None = None
    action: str | None = None
    issue: str | None = None
    options: list[Option] | None = None
    answer: HowToAnswer | None = None


class StagedSuggestion(ReadModel):
    """The one action the tech-lead proposed; `live: false` with a `reason` when it may be shown
    and not pressed."""

    token: str | None = None
    ts: str | None = None
    action: str | None = None
    issue: str | None = None
    params: dict[str, Any] | None = None
    labels: dict[str, str] | None = None
    live: bool | None = None
    reason: str | None = None
    act: HowToAnswer | None = None


class MessagesRead(ReadModel):
    """`/api/messages/{project}` — what the factory said to a project, and what it waits to hear."""

    project: str | None = None
    messages: list[ChannelMessage] | None = None
    pending: list[PendingQuestion] | None = None
    suggestion: StagedSuggestion | None = None


# ── the product room ────────────────────────────────────────────────────────────────────────────

class ProductProject(ReadModel):
    name: str | None = None


class ProductProjectsRead(ListRead):
    """`/api/product/projects` — the projects that have a product role, by name and nothing else."""

    items: list[ProductProject] = Field(default_factory=list)


class SentFile(ReadModel):
    """One file sent in a conversation. `filed` is the path a person filed it to in the context
    repository, `""` when nobody did (`product.attachments.listed_in`) — a path, not a flag."""

    id: str | None = None
    name: str | None = None
    type: str | None = None
    size: int | None = None
    filed: str | None = None


class AttachmentLimitsRead(ReadModel):
    """`/api/product/{project}/attachments` — what a message may carry, and, for a conversation the
    page names, the files sent in it."""

    accept: list[str] | None = None
    max_bytes: int | None = None
    max_per_message: int | None = None
    files: list[SentFile] | None = None


class ProductDocument(ReadModel):
    path: str | None = None
    title: str | None = None
    type: str | None = None
    audience: str | None = None


class UnreadableDocument(ReadModel):
    path: str | None = None
    type: str | None = None
    audience: str | None = None
    reason: str | None = None


class DocumentsRead(ReadModel):
    """`/api/product/{project}/documents` — `product.documents.ingest.overview`. `checked_at` is
    `None` before the first pass: nothing read yet is not nothing there."""

    project: str | None = None
    product: str | None = None
    checked_at: str | None = None
    read: int | None = None
    documents: list[ProductDocument] | None = None
    listed_all: bool | None = None
    unreadable: list[UnreadableDocument] | None = None
    internal_withheld: int | None = None
    unreadable_internal: list[UnreadableDocument] | None = None
    documents_internal: list[ProductDocument] | None = None


class ProjectGuideline(ReadModel):
    """One document `docs.guidelines` names. `size` is in characters. Not read: `error` says why.
    Too long to send: `size` alone, with `text` and `error` both null."""

    path: str | None = None
    size: int | None = None
    text: str | None = None
    error: str | None = None


class GuidelinesRead(ReadModel):
    """`/api/v1/product/{project}/guidelines` — `product.project_guidelines.read`: the project's own
    guidelines at `revision`, the commit at the head of its base branch (`""` for a project that has
    no code yet)."""

    revision: str | None = None
    guidelines: list[ProjectGuideline] | None = None


class ProductSearchHit(ReadModel):
    """One item a search of the product's published knowledge found. `kind` is `requirement`,
    `decision`, `document` or `card`; `source` is where it is — a document's path or a card's ref;
    `rank` is its place in this product's results, best first (`1` is the best). There is no raw
    score: a score is the index's own and is not comparable across products."""

    kind: str | None = None
    source: str | None = None
    product: str | None = None
    title: str | None = None
    snippet: str | None = None
    locator: str | None = None
    date: str | None = None
    rank: int | None = None


class ProductSearchRead(ReadModel):
    """`/api/product/{project}/search` — one product's published knowledge (its requirements, the
    decisions recorded in its documents, the documents and its board's cards), searched with `q`
    and a `limit`, in the product owner's own ranking. `degraded` says why the semantic stage did
    not run or ran on part of the index — or that the deployment turned the search off and nothing
    was searched — and is `""` when it ran whole; never silence. A blank `q` finds nothing. A line
    of a conversation and a conversation's distillate are never returned."""

    project: str | None = None
    product: str | None = None
    query: str | None = None
    degraded: str | None = None
    searched: int | None = None
    hits: list[ProductSearchHit] | None = None


# ── the metrics ─────────────────────────────────────────────────────────────────────────────────

class MetricsTotals(ReadModel):
    cost_usd: Number | None = None
    #: input plus output, the board's; the cache is in neither
    tokens: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    #: null when no run said, never zero
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    #: `cache_read / (input + cache_read + cache_creation)` over the runs that said all three
    cache_share: Number | None = None
    cache_unmeasured_runs: int | None = None
    #: what the cache saved, in tokens and at the API's list price
    cache_saving: dict[str, Any] | None = None
    #: the input sent and paid for again, in tokens by why; null when no run said
    read_again: dict[str, int] | None = None
    #: the four counts added; null unless every run said what the cache did
    all_tokens: int | None = None
    tasks: int | None = None
    avg_cost_per_task: Number | None = None
    avg_wall_s: Number | None = None
    agent_runs: int | None = None


class MetricsRead(ReadModel):
    """`/api/metrics` — `api.metrics_view.cost_dashboard`: spend by period, model, harness and role,
    the per-task table, and the project's autonomy."""

    projects: list[str] | None = None
    project: str | None = None
    runs: list[dict[str, Any]] | None = None
    knowledge_ab: dict[str, Any] | None = None
    by_day: dict[str, Number] | None = None
    by_model: dict[str, Number] | None = None
    by_harness: dict[str, Number] | None = None
    by_role: dict[str, Number] | None = None
    #: tokens and the cache's share under each day, model, harness and role
    cache_by_day: dict[str, dict[str, Any]] | None = None
    #: the share a day of this project usually has, which a day marked `low` is far below
    cache_usual_share: Number | None = None
    cache_by_model: dict[str, dict[str, Any]] | None = None
    cache_by_harness: dict[str, dict[str, Any]] | None = None
    cache_by_role: dict[str, dict[str, Any]] | None = None
    #: what the cache saved on each project and on the whole deployment (null to a caller confined
    #: to some projects), and what its money is priced at
    cache_saving: dict[str, Any] | None = None
    tasks: list[dict[str, Any]] | None = None
    totals: MetricsTotals | None = None
    autonomy: dict[str, Any] | None = None
    #: the door before the lane, measured: ESCAPED and FALSE HOLDS and their rows
    #: (`metrics_view.readiness_block`)
    readiness: dict[str, Any] | None = None
    #: the projects a confined caller's costs are cut to, sorted; absent for an unconfined caller
    confined_to: list[str] | None = None


# ── the tasks that went badly ───────────────────────────────────────────────────────────────────

class TaskReason(ReadModel):
    reason: str | None = None
    said: str | None = None


class TaskRow(ReadModel):
    """One card that went badly, and why. A number is `null` when nothing recorded it, never zero:
    `repairs` counts repair passes, `interventions` parks, resumptions and adjustments,
    `inconclusive_reviews` reviews that judged nothing, `cost_usd` the priced passes."""

    ref: str | None = None
    title: str | None = None
    state: str | None = None
    pr_url: str | None = None
    repairs: int | None = None
    interventions: int | None = None
    inconclusive_reviews: int | None = None
    cost_usd: Number | None = None
    unpriced_passes: int | None = None
    last_recorded: str | None = None
    why: list[TaskReason] | None = None


class TasksRead(ReadModel):
    """`/api/v1/tasks/{project}` — one page of the tasks that went badly in a window
    (`observability/task_problems.py`). `total` counts the listed tasks, `in_window` every card
    with something recorded in the window, `not_recorded` how many of those lack each number,
    `next_cursor` the next page (`""` at the end), `store` is `none` where no metrics store is
    kept."""

    project: str | None = None
    since: str | None = None
    until: str | None = None
    tasks: list[TaskRow] | None = None
    total: int | None = None
    in_window: int | None = None
    not_recorded: dict[str, int] | None = None
    next_cursor: str | None = None
    store: str | None = None
    said: dict[str, str] | None = None


class TaskCriteria(ReadModel):
    """The criteria one review attempt recorded: `recorded` is false when it recorded none."""

    recorded: bool | None = None
    id: str | None = None
    version: str | None = None
    hash: str | None = None
    source: str | None = None
    #: the level the review gave each criterion; `null` when it did not score every one
    levels: dict[str, int] | None = None
    said: str | None = None


class TaskReview(ReadModel):
    ts: str | None = None
    verdict: str | None = None
    inconclusive: bool | None = None
    findings_count: int | None = None
    findings: list[dict[str, Any]] | None = None
    cost_usd: Number | None = None
    criteria: TaskCriteria | None = None


class TaskRead(TaskRow):
    """`/api/v1/tasks/{project}/{ref}` — one task's records. `acceptance` (the result per
    criterion) is `null`: no record holds it. `journal` is `read`, `absent` or `unreadable`, and
    the reviews and gates come from it; a `*_total` is `null` when its source was not there."""

    project: str | None = None
    store: str | None = None
    journal: str | None = None
    acceptance: list[dict[str, Any]] | None = None
    reviews: list[TaskReview] | None = None
    reviews_total: int | None = None
    gates: list[dict[str, Any]] | None = None
    gates_total: int | None = None
    parks: list[dict[str, Any]] | None = None
    parks_total: int | None = None
    attempts: list[dict[str, Any]] | None = None
    attempts_total: int | None = None
    said: dict[str, str] | None = None


# ── the product's system layer ──────────────────────────────────────────────────────────────────
#
# THE MAP'S OWN SHAPE, DESCRIBED HERE (#1002). Each model below declares the fields of its namesake
# in `beeverforge/knowledge/system/contracts.py` — the map the route reads back through those
# models — and nothing else; the suite walks the two side by side, at every depth, so a field the
# map grows is described here before the suite passes. Declared here rather than imported, so the
# front end's import does not pay for the knowledge package. Every field holds a NAME or a
# citation, never the value of a variable: the map holds none (the contracts' module docstring).

class SystemCite(ReadModel):
    """Where an entry came from: the repository, the path in it, the commit it was read at, and a
    1-based line where the format has a statement to point at (`0` is the file as a whole)."""

    repo: str | None = None
    path: str | None = None
    commit: str | None = None
    line: int | None = None


class SystemNotDerived(ReadModel):
    """One thing the map could not establish, with why. `kind` is one word of a closed
    vocabulary — `source-unreadable`, `unknown-format`, `parse-error`, `not-declared`,
    `not-followed`, `not-read`, `at-run-time`, `too-large`, `ambiguous`, `truncated` — and
    `repo`/`path` say where."""

    kind: str | None = None
    detail: str | None = None
    repo: str | None = None
    path: str | None = None


class SystemSource(ReadModel):
    """One source the product declares: read at `commit` (`files` declaration files), or not read
    and `missing` says why. `left_out` names the directories of weight its checkout did not
    bring."""

    repo: str | None = None
    commit: str | None = None
    files: int | None = None
    left_out: list[str] | None = None
    missing: str | None = None


class SystemComponent(ReadModel):
    """One part of the product that runs, named where it is deployed. `env` holds the NAMES of the
    variables it is given, never a value."""

    name: str | None = None
    kind: str | None = None
    repo: str | None = None
    code: str | None = None
    code_by: str | None = None
    image: str | None = None
    depends_on: list[str] | None = None
    env: list[str] | None = None
    declared_by: list[SystemCite] | None = None


class SystemLink(ReadModel):
    """One declared interface: `from` talks to `to` over `kind`, as `via` declares it by name
    (`env ORDERS_URL`, `channel order.placed`)."""

    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    kind: str | None = None
    via: str | None = None
    sources: list[SystemCite] | None = None


class SystemOperation(ReadModel):
    method: str | None = None
    path: str | None = None
    operation_id: str | None = None
    summary: str | None = None


class SystemHttpApi(ReadModel):
    """An HTTP API, the component it belongs to (`owner_by`: the rule that placed it), its
    operations and the components declared to call it."""

    component: str | None = None
    owner_by: str | None = None
    title: str | None = None
    version: str | None = None
    operations: list[SystemOperation] | None = None
    callers: list[str] | None = None
    source: SystemCite | None = None


class SystemRpc(ReadModel):
    name: str | None = None
    request: str | None = None
    response: str | None = None
    line: int | None = None


class SystemGrpcService(ReadModel):
    component: str | None = None
    owner_by: str | None = None
    package: str | None = None
    service: str | None = None
    rpcs: list[SystemRpc] | None = None
    callers: list[str] | None = None
    source: SystemCite | None = None


class SystemEventEnd(ReadModel):
    component: str | None = None
    owner_by: str | None = None
    message: str | None = None
    source: SystemCite | None = None


class SystemEvent(ReadModel):
    """A channel, and who is declared to send and to receive on it."""

    channel: str | None = None
    protocol: str | None = None
    broker: str | None = None
    producers: list[SystemEventEnd] | None = None
    consumers: list[SystemEventEnd] | None = None


class SystemColumn(ReadModel):
    name: str | None = None
    type: str | None = None


class SystemTable(ReadModel):
    """One table as the migrations leave it: the statement that created it, and every later one
    that changed it."""

    name: str | None = None
    columns: list[SystemColumn] | None = None
    references: list[str] | None = None
    source: SystemCite | None = None
    altered_in: list[SystemCite] | None = None


class SystemDatabase(ReadModel):
    """A database: its schema, the components whose migrations define it (`owners`) and the others
    declared to connect to it (`users`)."""

    name: str | None = None
    engine: str | None = None
    owners: list[str] | None = None
    users: list[str] | None = None
    tool: str | None = None
    tables: list[SystemTable] | None = None
    migrations: list[SystemCite] | None = None
    declared_by: list[SystemCite] | None = None


class SystemQueue(ReadModel):
    name: str | None = None
    kind: str | None = None
    producers: list[str] | None = None
    consumers: list[str] | None = None
    source: SystemCite | None = None


class SystemInfrastructure(ReadModel):
    address: str | None = None
    kind: str | None = None
    name: str | None = None
    engine: str | None = None
    source: SystemCite | None = None


class SystemAdr(ReadModel):
    repo: str | None = None
    number: str | None = None
    title: str | None = None
    status: str | None = None
    date: str | None = None
    component: str | None = None
    source: SystemCite | None = None


class SystemRead(ReadModel):
    """`/api/product/{project}/system` — one product's system layer as its context repository
    publishes it at `.okf/system/`: the sources read, the components, the links between them, the
    HTTP and gRPC interfaces and the events, the databases, the queues, the infrastructure, the
    decision records, and every thing it could not derive — each entry with where it came from.

    `state` is `published` (the map was read whole; an empty list is a kind the product declares
    none of), `not-published` (no map yet) or `unreadable` (a map is there and a file of it cannot
    be read), and `why` says it in a sentence; the map's fields are `None` unless it was read —
    never an empty map in place of one that is not known. `read_from` is where it was read: the
    context repository, the directory, and the commit the read found."""

    project: str | None = None
    product: str | None = None
    state: str | None = None
    why: str | None = None
    read_from: SystemCite | None = None
    version: str | None = None
    derived_key: str | None = None
    generated_at: str | None = None
    scope_limit: str | None = None
    sources: list[SystemSource] | None = None
    components: list[SystemComponent] | None = None
    links: list[SystemLink] | None = None
    http: list[SystemHttpApi] | None = None
    grpc: list[SystemGrpcService] | None = None
    events: list[SystemEvent] | None = None
    databases: list[SystemDatabase] | None = None
    queues: list[SystemQueue] | None = None
    infrastructure: list[SystemInfrastructure] | None = None
    adrs: list[SystemAdr] | None = None
    not_derived: list[SystemNotDerived] | None = None


# ── who is asking, and what may be asked ────────────────────────────────────────────────────────

class WhoamiRead(ReadModel):
    """`/api/whoami`. `scopes: None` is unscoped — not `[]`, which is no area at all.
    `projects: None` is unconfined — not `[]`, which reaches no project.

    The fields after `logout` say how the deployment presents itself, and each is LEFT OUT where
    nobody said it, never null. They decide nothing: what a caller may do is `roles` and
    `/api/v1/may`. `not_offered` lists the features not to draw, keys of the vocabulary's list of
    the same name; `shell_remedy`, there when that list has it, is the sentence to draw in place of
    a command. `deployment_name` is the deployment's name (`display` is the person's), `return_to`
    the absolute http(s) address the panel was opened from. `logout_ends` is what `logout` ends,
    `this_session` or `everywhere`. `theme` (`system`, `light`, `dark`) and `language` (a BCP 47
    tag) are what this person chose where they sign in."""

    id: str | None = None
    display: str | None = None
    known: bool | None = None
    scopes: list[str] | None = None
    roles: list[str] | None = None
    projects: list[str] | None = None
    logout: str | None = None
    not_offered: list[str] | None = None
    shell_remedy: str | None = None
    deployment_name: str | None = None
    return_to: str | None = None
    logout_ends: str | None = None
    theme: str | None = None
    language: str | None = None


class ActionRow(ReadModel):
    """One catalogued action. `still_in` names the old route an action not yet moved into the layer
    still lives behind; `available` is its absence. `refusals` is every reason a refusal of the row
    may carry in `data["reason"]`. `installation` says the row changes the deployment itself, so
    only an unscoped credential runs it."""

    name: str | None = None
    summary: str | None = None
    required: list[str] | None = None
    optional: list[str] | None = None
    needs_admin: bool | None = None
    role: str | None = None
    installation: bool | None = None
    params: dict[str, str] | None = None
    choose_when: str | None = None
    available: bool | None = None
    still_in: str | None = None
    refusals: list[str] | None = None


class ActionsRead(RootModel[list[ActionRow]]):
    """`/api/actions` — the catalogue of what this deployment can be asked to do."""


class AuditRecordRow(ReadModel):
    """One durable audit record of a call to an action (`observability/audit.py`): who asked,
    through which identity provider and transport, the action and its redacted parameters, the
    outcome (`ok`, `code`, `reason`), the correlation id, the deployment, the project and its
    product when there is one, and the time."""

    ts: str | None = None
    actor_id: str | None = None
    actor_display: str | None = None
    actor_label: str | None = None
    identity_provider: str | None = None
    via: str | None = None
    action: str | None = None
    params: dict[str, Any] | None = None
    ok: bool | None = None
    code: str | None = None
    reason: str | None = None
    correlation_id: str | None = None
    deployment: str | None = None
    project: str | None = None
    product: str | None = None


class AuditRead(ListRead):
    """`/api/v1/audit` — audit records by actor, action, project, outcome and period, the same
    filters and bound as `beeverforge audit`; `confined_to` when confined."""

    items: list[AuditRecordRow] = Field(default_factory=list)


# ── the deployment ──────────────────────────────────────────────────────────────────────────────

class ImageRead(ReadModel):
    """The image a process runs from: the digest its deployment names (`BEEVERFORGE_IMAGE_DIGEST`),
    and the stamp the image wrote at build time — the hash of its code and when it was built."""

    digest: str | None = None
    code: str | None = None
    built_at: str | None = None


class EngineAddressRead(ReadModel):
    """The kind of address the engine is reached at (`view.ADDRESS_KINDS`), never the address."""

    address_kind: str | None = None


class AddonRow(ReadModel):
    """One add-on row installed into the deployment: who ships it, and what it provides."""

    distribution: str | None = None
    version: str | None = None
    axis: str | None = None
    kind: str | None = None


class VersionRead(ReadModel):
    """`/api/v1/version` — which version this deployment runs, and what is installed into it.
    `image` is null outside an image; `address_kind` is null on an install with no engine client.
    `reads` lists the typed reads this core serves — an older client ignores it, and a client
    against a core without it keeps its own behaviour. A credential for the product area alone is
    answered `version` and `reads`; the other keys are then left out, never null."""

    version: str | None = None
    image: ImageRead | None = None
    engine: EngineAddressRead | None = None
    addons: list[AddonRow] | None = None
    reads: list[str] | None = None


class MayAction(ReadModel):
    """One catalogued row's decision for this caller on this project or card."""

    allowed: bool | None = None
    reason: str | None = None
    why: str | None = None
    reads: bool | None = None
    per_card: bool | None = None
    per_param: str | None = None
    step_up: bool | None = None


class MayQuestion(ReadModel):
    """What the answer to one waiting question is admitted as, for this caller. `action` is `""`
    when the credential is refused before any question is read."""

    token: str | None = None
    action: str | None = None
    allowed: bool | None = None
    reason: str | None = None
    why: str | None = None


class MayRead(ReadModel):
    """`/api/v1/may` — what this caller may do on a project, or on one card of it. `card` is null
    for the project's answer; `roles` is every role the caller holds there, from every grant
    source; `actions` maps every catalogued row its decision. `question` is there only when one was
    asked about."""

    project: str | None = None
    card: str | None = None
    roles: list[str] | None = None
    actions: dict[str, MayAction] | None = None
    question: MayQuestion | None = None


class NoSuchProjectRead(ReadModel):
    """The 404 of `GET /api/v1/may` for a project this caller may not see."""

    detail: str | None = None
    code: str | None = None


# ── the factory's health, for a monitor (`observability/factory_health.py`) ────────────────────

class HealthCheck(ReadModel):
    """One check: its stable dotted `name`, its `status` (`ok`, `warn`, `fail` or `unknown`), the
    `value` it read, the `threshold` it was judged against, `since` when it is in that status, and
    one plain sentence. `value` and `threshold` are each check's own object — `docs/reference/
    health.md` names every key."""

    name: str | None = None
    status: str | None = None
    value: Any = None
    threshold: Any = None
    since: str | None = None
    said: str | None = None


class HealthScope(ReadModel):
    """The factory, or one project: the worst status of its checks, and the checks."""

    name: str | None = None
    status: str | None = None
    checks: list[HealthCheck] | None = None


class HealthCounts(ReadModel):
    ok: int | None = None
    warn: int | None = None
    fail: int | None = None
    unknown: int | None = None


class HealthRead(ReadModel):
    """`/api/v1/health` — the overall `status` (the worst of every check), the factory's checks and
    the same checks for every registered project, in the shape `shape` names."""

    shape: str | None = None
    status: str | None = None
    at: str | None = None
    counts: HealthCounts | None = None
    factory: HealthScope | None = None
    projects: list[HealthScope] | None = None


# ── the words the server owns ───────────────────────────────────────────────────────────────────

class StationWord(ReadModel):
    """One station of the line. `two_stage_only`: a single-agent project does not have it."""

    key: str | None = None
    label: str | None = None
    what: str | None = None
    two_stage_only: bool | None = None


class StateWord(ReadModel):
    """One state a job is reported in. `station` is `None` for a state that says nothing about
    where on the line the job is; `ended` is the word for a run that finished in it, when it has
    one of its own."""

    key: str | None = None
    station: str | None = None
    now: str | None = None
    past_the_merge: bool | None = None
    ended: str | None = None


class NeedWord(ReadModel):
    key: str | None = None
    label: str | None = None


class BoardStageWord(ReadModel):
    """One stage of a board (`column_keys` of the board read). `person_moves`: a person may open a
    card in, or move one to, a column of this stage."""

    key: str | None = None
    meaning: str | None = None
    person_moves: bool | None = None


class DeployWord(ReadModel):
    key: str | None = None
    word: str | None = None


class GateAnswerWord(ReadModel):
    """One answer a merge gate takes: the action's name, its button, and what to say while it is
    being sent."""

    key: str | None = None
    label: str | None = None
    doing: str | None = None


class KnowledgeArmWord(ReadModel):
    """One arm the cost dashboard compares tickets by (`knowledge` of a task in `/api/v1/metrics`),
    in words, and its `part` in the comparison. `treatment`: the agent had the map. `control`: it
    ran without, and the control of a comparison is the first one of this list that has tickets.
    `baseline`: the tickets with no arm on their record, whose `knowledge` is empty; they are
    compared with nothing."""

    key: str | None = None
    label: str | None = None
    what: str | None = None
    part: str | None = None


class MergeWaitWords(ReadModel):
    auto: str | None = None
    human: str | None = None


class RequirementStatusWord(ReadModel):
    status: str | None = None
    meaning: str | None = None
    allows: str | None = None
    acts: list[str] | None = None


class NotOfferedWord(ReadModel):
    """One feature a deployment may say it does not offer, and what goes away with it."""

    key: str | None = None
    meaning: str | None = None


class VocabularyRead(ReadModel):
    """`/api/v1/vocabulary` — the words the server owns, so no front end keeps a copy. `brand` is
    the name this deployment gives its panel; the rest is the same on every deployment of a
    version, and is committed as `docs/reference/vocabulary.json`. `attention` lists the states
    that need a person, and `stream_ended` the name of the event a stream ends with.
    `requirement_statuses` says, for each status of a requirement in the order a list is read, what
    it means, what it allows in words and the acts it allows by their catalogue names.
    `not_offered` is every feature `/api/v1/whoami` may list under that name."""

    brand: str | None = None
    stations: list[StationWord] | None = None
    states: list[StateWord] | None = None
    needs: list[NeedWord] | None = None
    board_stages: list[BoardStageWord] | None = None
    deploys: list[DeployWord] | None = None
    gate_answers: list[GateAnswerWord] | None = None
    knowledge_arms: list[KnowledgeArmWord] | None = None
    attention: list[str] | None = None
    merge_wait: MergeWaitWords | None = None
    stream_ended: str | None = None
    requirement_statuses: list[RequirementStatusWord] | None = None
    not_offered: list[NotOfferedWord] | None = None
