"""What an action IS — the vocabulary the front ends and the catalog share (C-23).

Three types and nothing else, because every one of them exists to stop a specific thing from
leaking across the seam:

    Actor       who asked, so an action never has to guess and a front end never has to decide
    Outcome     values out — no HTTP status, no mrkdwn, no emoji, no exception
    ActionSpec  a row in a table, so "which actions exist" is data a test can walk

**Outcome, not exceptions.** Both front ends already had a hard rule that they must always reply —
the Slack bot's `act_job` docstring says "NEVER raises (the bot must always reply)" and the panel
turns everything into an `HTTPException` by hand. Two front ends, two hand-written translations of
the same failures, and they disagreed: a job that is not parked is a 409 in the panel and the
sentence "não está parado esperando ação" in Slack, with no shared notion that those are the same
answer. `code` is that shared notion; rendering it stays each front end's job, which is the only
part that is genuinely theirs.

**`ok` is about the platform, not about the answer.** `scan` finding nothing in TO-DO is `ok=True`
with a message saying so — nothing went wrong, the queue is empty. `ok=False` means the platform
could not do the thing it was asked to do. Getting this backwards would make every empty queue
look like an outage in whatever dashboard reads these.
"""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from beeverforge.identity.base import Subject
from beeverforge.policy.vocabulary import (  # noqa: F401 — re-exported
    FLOOR,
    PRODUCT,
    ROLES,
    SCOPES,
)

# ── the codes a front end maps ───────────────────────────────────────────────────────────────────
#
# A CLOSED SET, and `beeverforge/api/app.py` holds a status for every member — asserted by a test,
# because
# a code with no mapping is a 500 wearing an action's name. Adding one here without adding it there
# fails the suite rather than production.

OK = ""
#: the caller asked for something malformed — a missing parameter, a ref no tracker could issue
INVALID = "invalid"
#: the caller is not allowed to do this
DENIED = "denied"
#: the project, ticket or job named does not exist
NOT_FOUND = "not_found"
#: the world is not in a state where this makes sense — a job not parked, one already running
CONFLICT = "conflict"
#: a dependency the platform needs is not answering — the durable engine, the forge
UNAVAILABLE = "unavailable"
#: it was attempted and it did not work
FAILED = "failed"
#: the action is catalogued but its implementation has not been moved into the layer yet
UNIMPLEMENTED = "unimplemented"

CODES = frozenset({OK, INVALID, DENIED, NOT_FOUND, CONFLICT, UNAVAILABLE, FAILED, UNIMPLEMENTED})


# ── why, in a word a program reads (#678, part 3) ────────────────────────────────────────────────
#
# A CODE IS WHAT A FRONT END MAPS; A REASON IS WHAT A PROGRAM BRANCHES ON. They are the same word
# wherever nothing finer was said — a row's own refusal states its code as its reason — and they
# part where one code covers answers a caller must tell apart: `denied` is both "this credential is
# scoped away from that area" and "you are not an admin", and only one of them is fixed by asking
# an admin. Every refusing Outcome carries one in `data["reason"]`, and every row declares in the
# catalogue which it can say (`ActionSpec.refuses`, `actions.reasons`).

#: `perform` was asked for a name no row has. Not any row's reason: there is no row to declare it.
UNKNOWN_ACTION = "unknown_action"
#: a required parameter is missing, one the row does not take was passed, or one was passed a
#: value of the wrong type
BAD_PARAMETERS = "bad_parameters"
#: the ticket ref is not one any tracker could issue
BAD_REF = "bad_ref"
#: the credential is scoped away from the area the row belongs to
OUT_OF_SCOPE = "out_of_scope"
#: the row changes the installation, and the credential is scoped to an area (#741) — DENIED like
#: `out_of_scope`, and told apart from it because the remedy differs: a credential of another area
#: will not do, only the deployment's administrator will
NOT_THE_INSTALLATIONS = "not_the_installations"
#: the credential does not hold the role the row declares (ADR-0057 D3); the refusal sentence and
#: `data["role"]` name the role
NOT_ROLE = "not_role"
#: the old word for a missing admin, kept in the vocabulary for callers that still read it
NOT_ADMIN = "not_admin"
#: the project a row names is not one a confined credential may reach (or the row names none while
#: the credential is confined); its code is NOT_FOUND and its sentence is the unregistered one
NO_SUCH_PROJECT = "no_such_project"
#: the row needs the project's code and the project started before it (#992): its product has a
#: context repository and no code repository yet
NO_CODE_YET = "no_code_yet"
#: the durable engine did not answer in time
ENGINE_UNREACHABLE = "engine_unreachable"
#: the row's implementation raised — the answer's `data["reference"]` names its log line (#908)
RAISED = "raised"
#: the row's implementation returned something that is not an Outcome
REPORTED_NOTHING = "reported_nothing"
#: an import found the project's memory already here, and was not told to replace it — CONFLICT,
#: told apart because the remedy is a word the caller adds (`replace`), not a wait
MEMORY_PRESENT = "memory_present"
#: an archive whose manifest or a member does not match its digest, or is not of this project —
#: INVALID, told apart because no retry of the same file will do: it must be exported again
ARCHIVE_MISMATCH = "archive_mismatch"
#: an archive a newer core wrote — CONFLICT, told apart because the remedy is an upgrade
ARCHIVE_NEWER = "archive_newer"
#: `card_forecast` (#511): the field the manifest names does not exist on the board, is not a date
#: field, the card is not on the board, or the tracker cannot write a date field at all.
FORECAST_FIELD_MISSING = "forecast_field_missing"
FORECAST_FIELD_NOT_DATE = "forecast_field_not_date"
FORECAST_CARD_MISSING = "forecast_card_missing"
FORECAST_UNSUPPORTED = "forecast_unsupported"
#: a filing key that already filed a different card — CONFLICT, naming the card the key filed
KEY_REUSED = "key_reused"
#: a filing key another call is using now — CONFLICT, and the caller retries
KEY_IN_FLIGHT = "key_in_flight"
#: the project's filing key store is at its bound — UNAVAILABLE, naming when the oldest expires
KEY_STORE_FULL = "key_store_full"
#: a filing key's proof appears on more than one card — CONFLICT, naming every card it matches
KEY_AMBIGUOUS = "key_ambiguous"

#: What `perform` itself may refuse ANY row with, before or around its runner — in the order it
#: checks them. `actions.reasons` narrows it per row: `bad_ref` only for a row that takes an
#: `issue`, `not_the_installations` only for one that changes the `installation`, `not_admin` only
#: for one that `needs_admin`, `no_code_yet` only for one that `needs_code` and takes a `project`.
AROUND_EVERY_ROW = (BAD_PARAMETERS, BAD_REF, OUT_OF_SCOPE, NOT_THE_INSTALLATIONS, NO_SUCH_PROJECT,
                    NOT_ROLE, NO_CODE_YET, ENGINE_UNREACHABLE, RAISED, REPORTED_NOTHING)

#: A production release requires four eyes and the person approving it is the card's requester.
FOUR_EYES = "four_eyes"
#: A production release requires four eyes and the card has no recorded requester the platform can
#: compare — it was opened by hand, or before the record existed.
REQUESTER_UNKNOWN = "requester_unknown"

#: A production release wants the person to sign in again: their sign-in cannot prove who they are
#: now, and the identity provider asks by redirect. Told apart so a front end can offer it.
SIGN_IN_AGAIN = "sign_in_again"
#: A production release wants the person's own password, sent with the approval.
PASSWORD_NEEDED = "password_needed"

#: Every reason a refusal may carry. Closed, like `CODES`, so a typo is an error at the refusal
#: rather than a word no program was told to expect.
REASONS = (frozenset(CODES - {OK}) | {UNKNOWN_ACTION, *AROUND_EVERY_ROW, MEMORY_PRESENT,
                                       ARCHIVE_MISMATCH, ARCHIVE_NEWER, FORECAST_FIELD_MISSING,
                                       FORECAST_FIELD_NOT_DATE, FORECAST_CARD_MISSING,
                                       FORECAST_UNSUPPORTED,
                                       KEY_REUSED, KEY_IN_FLIGHT, KEY_STORE_FULL, KEY_AMBIGUOUS,
                                       NOT_ADMIN, FOUR_EYES, REQUESTER_UNKNOWN,
                                       SIGN_IN_AGAIN, PASSWORD_NEEDED})


# ── where an action lives, and where a credential may go ─────────────────────────────────────────
#
# TWO AREAS TODAY, and the split is the one the product owner drew: *"if the person wants to write
# the tickets and drop them in TO-DO, fine — but the product role is available ON THE PLATFORM"*.
# A business analyst writing requirements is not an operator of the floor, and the panel's posture
# until now was that holding its credential made you both.


# ── who asked ────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Actor:
    """The human (or bot) on whose behalf an action runs.

    EVERY ACTION TAKES ONE, including the read-only ones. Not because they all check it today —
    most do not — but because the parameter is the seam C-26 fills, and a parameter added later to
    forty call sites is a migration, while a parameter carried from the start is a rename. It is
    also already useful: `perform` writes one audit line per action naming this, which is the first
    time this platform can answer *who approved that production release*.

    `admin` IS DECIDED BY THE TRANSPORT TODAY, and that is a stated limitation rather than a
    design. Slack knows its answer (`project.admins`), the panel's answer is "did they hold the
    panel token", and the CLI's is "they have a shell on the host, which outranks every action
    here". C-26 (#55) moves the decision behind this field into a policy the Core owns; until then
    the field is where the three front ends' three different answers meet, which is already one
    place fewer than before.
    """

    #: Stable id in whatever namespace the transport owns: a Slack user id (`U04…`), a panel
    #: principal, `cli`. Not required to be globally unique across transports — `via` disambiguates.
    id: str
    #: What to write in a note a human reads. Falls back to `id` when the transport has no name.
    display: str = ""
    #: Which front end carried the request: `panel`, `slack`, `cli`, `test`.
    via: str = ""
    #: Whether this actor may run an action marked `needs_admin`. See the caveat above.
    admin: bool = False
    #: WHICH AREAS OF THE PLATFORM this credential may act in at all, or `None` for one that is
    #: not scoped. `None` and `frozenset()` are different answers and the distinction is the whole
    #: point: `None` means nobody restricted this caller (the CLI, a Slack admin, the panel's own
    #: token — every actor that existed before scopes did, which is why the default cannot be
    #: `frozenset()` without denying all of them); `frozenset()` means somebody scoped it to
    #: nothing. The same `None` vs `[]` rule this codebase pays for everywhere else.
    #:
    #: WHY THIS IS NOT `admin`. A business analyst who writes requirements needs `needs_admin` to
    #: be TRUE for `product_accept` — accepting is the most consequential act on that surface — and
    #: needs `merge` to be refused outright. Those are two different questions: *how much authority
    #: within an area*, and *which areas at all*. Folding them into one flag is how handing a BA a
    #: credential to write a requirement also handed them the button that lands a pull request.
    scopes: frozenset[str] | None = None
    #: THE CONVERSATION THIS ACTOR IS IN, when the transport keys one per person (#33). On Slack
    #: a thread comes free and the rows take it as `thread`; on the web nothing did, so every
    #: person who typed into the panel's box wrote into ONE conversation keyed by the project's
    #: name, and the product role read A and B as one person. The panel fills this from the
    #: subject it resolved — `person:<id>` for somebody known, `visitor:<cookie>` for a browser
    #: nobody has identified yet — and a product row uses it when the caller passed no thread.
    #: Empty means the transport keys nothing, which is every actor that predates this.
    conversation: str = ""
    #: WHAT AN ANONYMOUS CALLER SAYS IT IS — a script's or a bot's own name for itself, sent on a
    #: shared token. A DISPLAY HINT AND NOTHING ELSE: it is not `id`, not `display`, and `str()`
    #: leaves it out, because those are what a row records as who acted, vouched or decided. Only
    #: `perform`'s audit line prints it, as `label=`, beside the credential that was really used.
    #: Empty for a named person, whose name is the provider's and not theirs to change.
    label: str = ""
    #: THE PERSON THE IDENTITY AXIS NAMED, when one was — the panel fills it for a known
    #: subject and nothing else does (the CLI, Slack, a shared token and `SYSTEM` carry none).
    #: A production approval is by this person; `id` and `display` stay what they were. Not
    #: compared, so two actors are the same actor whatever their credentials.
    subject: Subject | None = field(default=None, compare=False)
    #: The credential that person presented, for the one question that needs it: a provider's
    #: step-up reads the id_token's own `auth_time` from it. NEVER PRINTED: not in `repr`, not in
    #: `str`, not in an audit line.
    credential: str = field(default="", compare=False, repr=False)
    #: WHICH IDENTITY PROVIDER named the caller (`local`, `oidc`, `anonymous`), apart from the
    #: transport `via` above. The panel fills it from the Subject; a transport that resolves no
    #: provider leaves it empty. Carried for the durable audit record (#43), never compared.
    identity_provider: str = field(default="", compare=False)
    #: THE CORRELATION ID THIS TRANSPORT PASSED: the panel takes it from `X-Correlation-Id`, the
    #: CLI generates one, and `perform` puts it in the audit record and in the events of a job the
    #: action starts (#43). Empty means the layer generates one; never compared.
    correlation_id: str = field(default="", compare=False)
    #: The roles the policy granted this actor (ADR-0057 D3), resolved by `perform` from the
    #: credential's own row and the project's grants. Empty on a legacy actor: `has_role` falls
    #: back to its `admin` and `scopes` fields for those callers only.
    roles: frozenset[str] = field(default_factory=frozenset, compare=False)
    #: WHICH PROJECTS THIS CREDENTIAL IS CONFINED TO, or `None` for one that names none. A
    #: deployment confines a subject with `project:<name>` groups; several such groups are their
    #: union, and a set (even empty) is a confinement. None and the empty set differ exactly as
    #: `scopes` does.
    projects: frozenset[str] | None = None

    def may_enter(self, scope: str) -> bool:
        """Whether this actor may act in `scope`. Unscoped actors may enter anywhere."""
        return self.scopes is None or scope in self.scopes

    def may_touch(self, project: str) -> bool:
        """Whether this actor's confinement reaches `project`. Unconfined actors reach every one."""
        return self.projects is None or str(project or "") in self.projects

    def has_role(self, role: str) -> bool:
        """Whether this actor holds `role`, directly or by implication (ADR-0057 D3)."""
        from beeverforge.policy.vocabulary import satisfies
        if self.roles:
            return any(satisfies(held, role) for held in self.roles)
        if self.admin:
            return True
        if role in ("viewer", "requester") and (self.id or self.scopes is not None):
            if role == "requester" and self.scopes is not None and PRODUCT not in self.scopes:
                return False
            return True
        return False

    def __str__(self) -> str:
        who = self.display or self.id or "anonymous"
        return f"{who} (via {self.via})" if self.via else who


#: For the paths that genuinely have no subject yet — a scheduled poll, an internal call. Kept as a
#: named constant rather than `Actor("")` at each site so a grep for it finds every place the
#: platform acts on nobody's behalf, which is exactly the list C-26 will want.
SYSTEM = Actor(id="system", display="the factory", via="internal", admin=True,
               identity_provider="internal",
               roles=frozenset(ROLES))


# ── what comes back ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Outcome:
    """Values out. No status code, no markup, no vendor.

    `message` is ONE human sentence in plain text. It may be shown to a client, so it says what
    happened and — when something is wrong — what to do about it, in the register the rest of this
    platform uses. It must not contain mrkdwn, HTML, or a provider's link syntax: the front end
    that knows the surface decorates it, and a message pre-decorated for Slack renders as literal
    asterisks in the panel (which is how the first version of the impediment alert shipped).
    """

    ok: bool
    message: str
    #: Values for a machine — what a panel renders as a table, what a script greps. Free-form per
    #: action and documented on its spec.
    data: Mapping[str, object] = field(default_factory=dict)
    #: One of CODES. Empty when `ok`.
    code: str = OK


def done(message: str, **data: object) -> Outcome:
    """It worked. `data` carries whatever the caller may want to render."""
    return Outcome(ok=True, message=message, data=data, code=OK)


def no_project_sentence(project: str) -> str:
    """The one sentence an unregistered project is answered with — and every project outside a
    confinement, with nothing of the registry in it: the same status, body and sentence whether
    the name is registered elsewhere or exists nowhere."""
    return f"no project named {project!r} in this deployment"


def refused(code: str, message: str, *, reason: str = "", **data: object) -> Outcome:
    """It did not work, and this is why — in a word a front end can map and a sentence a human can
    read. Both are required: the word alone gives an operator nothing, and the sentence alone makes
    every front end parse prose to decide a status.

    `reason` lands in `data["reason"]`, and is `code` when nothing finer is said — so a refusal
    never lacks one. It must be one of `REASONS`, and one the row declares (`ActionSpec.refuses`).
    """
    if code not in CODES or code == OK:
        raise ValueError(f"unknown outcome code {code!r} — one of {sorted(CODES - {OK})}")
    why = reason or code
    if why not in REASONS:
        raise ValueError(f"unknown refusal reason {why!r} — one of {sorted(REASONS)}")
    return Outcome(ok=False, message=message, data={**data, "reason": why}, code=code)


def failure_reference() -> str:
    """A short reference for one failure, put in BOTH its log line and its answer (`data.reference`,
    #908), so the person who reports "it said it could not" hands an operator the line to read.
    Eight hex digits: a reference to quote, not an identifier to guess — the line it names carries
    nothing the answer did not already say to the same person."""
    return secrets.token_hex(4)


# ── a row of several steps (#741) ────────────────────────────────────────────────────────────────
#
# SOME ROWS ARE SEVERAL ACTS WITH THE NETWORK BETWEEN THEM. `project_init` registers a project,
# creates its board and writes its manifest; `product_init` creates a context repository and
# proposes a declaration in it. One sentence about the last thing that broke says nothing about
# the half that worked, and a retry that redoes that half makes a second board or a second
# repository. So such a row says, in `data["steps"]`, what each step came to — in order, each a
# `step(...)` — and every step asks first whether its result is already there, so running the row
# again does only what is missing.

#: this run did it
STEP_DONE = "done"
#: it was there before this run, and nothing was done
STEP_ALREADY = "already"
#: it is not this project's to do here — a tracker that brings its own board
STEP_SKIPPED = "skipped"
#: it was tried and did not happen, and `said` is why. The row is then not `ok`, and running it
#: again starts from what is still missing
STEP_FAILED = "failed"

STEP_STATES = frozenset({STEP_DONE, STEP_ALREADY, STEP_SKIPPED, STEP_FAILED})


def step(name: str, state: str, said: str, **data: object) -> dict[str, object]:
    """One step of a several-step row, as `data["steps"]` carries it: `{"step", "state", "said"}`
    and whatever the step adds. A state outside `STEP_STATES` is refused here, for the reason
    `refused` refuses a code outside `CODES`."""
    if state not in STEP_STATES:
        raise ValueError(f"unknown step state {state!r} — one of {sorted(STEP_STATES)}")
    return {"step": name, "state": state, "said": said, **data}


# ── the table ────────────────────────────────────────────────────────────────────────────────────

#: The signature every action has. Keyword-only, always async, always returns an Outcome.
Runner = Callable[..., Awaitable[Outcome]]


#: WHAT TO PUT IN EACH PARAMETER, keyed by its name — the vocabulary of the action layer (#172).
#:
#: SHARED RATHER THAN PER ROW, because `project` is required by 38 of the 40 rows and `issue` by
#: 12. Forty copies of "the project this concerns" is thirty-nine chances to drift, and the one
#: that drifts is the one somebody reads. A row that means something DIFFERENT by a shared word
#: says so on itself, in `ActionSpec.params`, and that override is the signal to a reader that this
#: row is unusual.
#:
#: THE AUDIENCE IS SOMEBODY WHO MUST FILL THE VALUE IN, which is why these say what goes in rather
#: than what the word denotes. Since #170 that audience includes a model composing a proposal for a
#: button a human presses: `adjust` required an `instruction` and nothing anywhere said what an
#: instruction should contain, so the only guidance was the English of the word.
PARAMS: dict[str, str] = {
    # the two nearly every row takes
    "project": "the project's name in this deployment's registry, e.g. `podbeam`",
    "issue": "the ticket's number on the client's board, digits only, e.g. `87`",
    # confirmation and shape
    "yes": "`true` to actually do it — without it the action reports what it WOULD do",
    "number": "the ticket's number on the client's board, digits only",
    "card": "the card's number on the board, digits only",
    "after": "the number of the queued card to put it right after - empty to put it first",
    "id": "the document's id, as the product's documents list gives it",
    "audience": "who may read the document: `internal` (the product's own people) or `client`",
    "numbers": "the ticket numbers, comma-separated, e.g. `87,88,91`",
    "limit": "how many rows to return at most; the default is this deployment's",
    "force": "`true` to proceed past a check that would otherwise stop it — say why in `reason`",
    "dry_run": "`true` to show the change and write nothing — the answer's `data.diff` names each "
               "path's old and new value, and the registry is not touched",
    # words a human will read afterwards
    "reason": "one sentence a person will read later, saying WHY — it is stored and shown",
    "comment": "a sentence posted on the pull request as this platform's own voice",
    "instruction": "WHAT TO CHANGE, in one or two concrete sentences the coding pass will work "
                   "from: name the file or behaviour and the change wanted, not the symptom. It "
                   "is shown on the button a person presses, so it must be readable by them too",
    "message": "what you want to say, in your own words",
    "question": "the question, in one sentence",
    "query": "what to look for — a few words, a card number, a name",
    "answer": "the answer, in your own words",
    "answers": "answers to the questions asked, one per line as `field: value`",
    "choice": "which of the options the parked job offered — its exact label",
    "enabled": "`true` to let this project pick work up, `false` to hold it",
    # the release gate
    "version": "the version being released, exactly as it is tagged",
    "approver": "DEPRECATED break-glass: who is approving, by name, for a caller who is not signed "
                "in as a person — a signed-in approver supplies nothing",
    "password": "DEPRECATED break-glass: the approver store's password for that name",
    "proof": "the signed-in approver's own password again, when this deployment asks for a "
             "step-up and signs people in locally",
    "promote": "`true` to carry the change on through the promotion chain after it lands",
    "sandbox": "`true` to run the job without letting it write anywhere real",
    "durable": "`true` to run on the durable engine rather than in this process",
    # the role's memory of a person (flow v2 lot 6)
    "entry": "the id of one entry of your card, as the memory list gives it",
    "forget_all": "`true` to have everything on your card forgotten, with the yes of the person",
    # the product role
    "token": "the token identifying the proposal being answered — copy it from the proposal",
    "thread": "the conversation this turn belongs to, if continuing one",
    # the time spent in the conversation with the product role (#1017)
    "period": "`day` (the default) or `week`: UTC days, or ISO weeks starting on Monday",
    "since": "the first day, e.g. `2026-12-14`, or a moment; empty is from the start",
    "until": "the last day, e.g. `2026-12-14`, which is included, or a moment, which is not; "
             "empty is up to now",
    "person": "only this person's rows, by their id; a product admin reads anybody's, anybody else "
              "reads their own whatever they ask",
    "format": "`json` (the default), or `csv`, which adds the same rows as a CSV text in `csv`",
    "before": "the cursor of an earlier page of a conversation — the `earlier` value the page "
              "after it handed back; empty for the newest page",
    "context": "what the person is looking at: `{page, project, card}` as the panel's page says "
               "it — checked against who they are before the role reads it",
    "message_id": "this message's own id, so a retry of it is the same message and its answer "
                  "can be matched to it — letters, digits, `-` and `_`",
    "wait": "`false` to hand the message over and return at once, the answer arriving where the "
            "conversation is shown; the default waits for it",
    "mentioned": "`false` when the message was said in the room to the people there and does "
                 "not name the product role — it is kept, and starts no turn; the default is "
                 "that calling this row names the role",
    "in_favour_of": "the number of the card that STAYS — the one this duplicates",
    "language": "the language to answer in (`en`, `pt-PT`, …); the project's when not given",
    "requirement": "the requirement's id in its register, e.g. `REQ-014`",
    "decision": "the decision, stated as what will now be true",
    "term": "the word or phrase being defined, as the business says it",
    "body": "what it means, in the business's own words",
    "restated": "the broken promise, restated as what should happen and what happens instead",
    "text": ("what the card should say instead — it replaces what was asked, or what is "
             "happening, on a card the product role opened"),
    "title": "what it is called, in the person's own words — short",
    "head": ("the head the card's preview was built from, as the card showed it — the version the "
             "person tried; empty takes the one the preview shows now"),
    "override": ("`yes` to merge a pull request whose last gates failed, as it is — a person's to "
                 "say, never the Tech Lead's; the answer and the job's history record which gates "
                 "it was over"),
    "criteria": ("what must be true for the card to be done, one statement per line — it replaces "
                 "the card's acceptance criteria; empty leaves them as they are"),
    "depends_on": ("the cards this card waits for, separated by commas (`#12, #15`) — it replaces "
                   "what it waited for; `none` makes it wait for nothing, empty or left out is "
                   "unchanged"),
    "verified_by": ("how each criterion is verified, one `criterion => how` per line, the "
                    "criterion as the card writes it — it replaces how they were verified"),
    "session": "which of your conversations — its id, as the page lists it; empty is your first",
    "attachments": "the ids of the files sent with the message, as the upload answered them",
    "attachment": "the id of one file sent in the conversation, as the upload answered it",
    "room": "yes for the project's room, no for one of your own conversations",
    "column": "the column's name as it is written on the board, e.g. `TO-DO`",
    "violates": "the id of the requirement this breaks, if one is known",
    "severity": "how bad it is: `low`, `medium` or `high`",
    # reading a repository
    "target": "the repository to read, as a URL or an `owner/name`",
    "ask": "a specific question to answer about the repository, if you have one",
    "write": "`true` to write the result into the repository rather than only report it",
    "accept": "which proposed fields to keep, comma-separated — the rest are dropped",
    "out": "where to write the file, if not the default place",
    "pr": "`true` to open a pull request with the change instead of committing directly",
    # a preview of the product (ADR-0050)
    "unit": "what the preview is of: a card's number, e.g. `34`, or a requirement as `req0012`",
    # the installation itself (#741)
    "note": "why, and for whom — recorded on the poller's schedule and read back by whoever "
            "looks next, so a held queue can be told from an outage",
    "docs_repo": "the repository that holds the product's requirements, spelled the way this "
                 "project's forge names one of its repositories",
    # a project's memory, carried between deployments (`product/memory_archive.py`)
    "archive": "the archive `project_memory_export` wrote: any path from the shell, and from "
               "anywhere else its name in the deployment's import folder",
    "replace": "`true` to forget what the project's memory already holds here and write the "
               "archive's in its place — without it an import refuses while anything is there",
}


@dataclass(frozen=True)
class ActionSpec:
    """One row of the catalog: a name, what it needs, and the one implementation.

    `required`/`optional` are declared rather than read off the function signature by
    introspection. Introspection would be shorter and would also mean `perform` cannot tell a
    parameter it forgot to pass from one the action does not want — and the whole reason the
    parameters are checked centrally is that the two front ends validated different things.
    """

    name: str
    #: One line, present tense, for `beeverforge act --list` and `GET /api/actions`. This is the
    #: text an operator reads when deciding what to run, so it says what happens, not what it is
    #: called.
    summary: str
    run: Runner
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    #: Whether `Actor.admin` is required. Default True: an action exists to CHANGE something, and
    #: the read-only ones say so explicitly. A default of False would mean a new action is
    #: unguarded unless somebody remembers, which is the wrong way round for this class of mistake.
    needs_admin: bool = True
    #: WHICH AREA of the platform this row belongs to — see `Actor.scopes`. Defaults to the floor
    #: (jobs, the board, merges, the engine), so a row added without thinking about scope lands in
    #: the area a scoped credential CANNOT reach. Same direction as `needs_admin`'s default: the
    #: forgetful case is the closed one.
    scope: str = FLOOR
    #: THE LEAST ROLE THAT MAY RUN THIS ROW (ADR-0057 D3). Declared on every row; empty means
    #: nobody wrote one, and the guard in `test_the_roles_are_those_of_the_decision_record.py`
    #: fails the suite until it is declared.
    role: str = ""
    #: WHETHER THIS ROW NEEDS THE PROJECT'S CODE (#992). A product may start before its code — a
    #: context repository and no code repository (`contracts.project.before_its_code`) — and on
    #: such a project `perform` refuses a row that needs one, by name and before it runs, rather
    #: than letting it fail three layers down in a sentence about a clone. Default True, the
    #: direction of `needs_admin`'s and `scope`'s: a row added without thinking about it waits for
    #: the code, and the rows that work without it — the product owner's conversation, its
    #: requirements, its context — say so on themselves.
    needs_code: bool = True
    #: WHETHER THE ROW ANSWERS ABOUT NO PROJECT'S DATA (#263): what the deployment accepts, or a
    #: dry run over what the caller itself sent. A credential confined to projects may run such a
    #: row without naming one; every other row that names no project is closed to it.
    no_project_data: bool = False
    #: WHETHER THIS ROW CHANGES THE INSTALLATION ITSELF (#741) — the registry's projects, the
    #: people the deployment names, the poller's schedule — rather than work inside it. Such a row
    #: is THE ADMINISTRATOR'S, and `perform` refuses it to any credential scoped to an area: a
    #: board token is the floor's operator and a product token the requirement-writer's, and
    #: neither may name a product, pause pickup or invite somebody, whichever area the row is in.
    #:
    #: DECLARED ON THE ROW AND ASKED ONCE, IN `perform`. `people_invite` carried this check in its
    #: own body (#562), and one copy per installation row is how the row added next comes to
    #: forget it — the reason `needs_admin` and `scope` are declarations rather than lines each
    #: runner remembers. Default False: work on the floor or the product is the ordinary case, and
    #: the rows that change the installation say so.
    installation: bool = False
    #: WHETHER THE PROJECT THIS ROW NAMES IS ONE IT REGISTERS (BeeverForge/beeverforge-panel#332).
    #: Nobody can ask what they may do on a project that does not exist yet, so `GET /api/v1/may`
    #: answers such a row without one (`answers_without_a_project`). Default False: every other row
    #: that names a project acts on a registered one. Held to what the runners write by
    #: `tests/test_the_installation_is_changed_through_its_rows.py`, in both directions.
    registers_project: bool = False
    #: WHETHER THIS ROW'S ANSWER DEPENDS ON ONE CARD (#1172, #1174). A card the caller asked
    #: for, a vouched operator, or the project's release setting can change the answer; the
    #: read answers for the role alone until asked with `card`.
    per_card: bool = False
    #: THE PARAMETER A ROW'S NEED DEPENDS ON, when it is not a card (#1174): the conversation a
    #: file is in decides whether its need is the requester's or the product owner's.
    per_param: str = ""
    #: THE PARAMETER THAT NARROWS A CALL TO THE CALLER'S OWN UNSENT DRAFT, on a `per_param` row:
    #: said, the call needs what making the draft needed, in the project's room too.
    draft_param: str = ""
    #: WHETHER THIS ROW IS ALLOWED ONLY AFTER THE IDENTITY PROVIDER STEPS THE PERSON UP (#42,
    #: #1174): a production approval is the one act that needs a fresh proof of who asked.
    step_up: bool = False
    #: WHEN A PROPOSER SHOULD PICK THIS ROW over its neighbours — the judgment, not the definition
    #: (#172). `summary` says what the row does; this says when it is the right answer, which is a
    #: different question and the one that actually decides. It lived in a private map inside
    #: `techlead/conversation.py`, where it could disagree with the row it described — and did:
    #: `adjust` had no entry at all, so the verb that most needed the guidance had the least.
    #: Empty is honest for the rows nobody may propose; `proposable` is a much smaller set than
    #: the catalogue and only it is offered as a choice.
    choose_when: str = ""
    #: WHAT THIS ROW means by a parameter, when the shared `PARAMS` word is wrong for it. An
    #: override rather than a copy: a row that agrees says nothing, so the diff of this field is a
    #: list of the rows that are unusual.
    params: Mapping[str, str] = MappingProxyType({})
    #: WHAT THIS ROW'S OWN CODE PATHS REFUSE WITH — the reasons its runner can put in
    #: `data["reason"]`. Written on the row rather than discovered, because it is a promise to
    #: whoever reads `/api/actions`; `tests/test_the_action_layer.py` reads the runner's source and
    #: fails when the two disagree in either direction. What `perform` adds around every row is
    #: not repeated here: `actions.reasons` is the whole list.
    refuses: tuple[str, ...] = ()
    #: THE ROWS WHOSE OUTCOME THIS ONE HANDS BACK AS ITS OWN, reason included — `ask` performs the
    #: row a sentence names. Their reasons are this row's too.
    relays: tuple[str, ...] = ()

    def prose_for(self, param: str) -> str:
        """What to put in `param`, or `""` when nobody has said (#172).

        THREE ANSWERS COLLAPSED TO TWO ON PURPOSE, unlike the reads elsewhere in the platform: a
        parameter nobody wrote prose for and a parameter that needs no explanation are the same
        thing to the person filling it in. What must NOT happen is inventing a sentence from the
        name, which is what every front end would do on its own."""
        return self.params.get(param) or PARAMS.get(param, "")

    @property
    def described(self) -> dict[str, str]:
        """Every parameter this row takes, each with what to put in it — the shape a front end
        renders and `/api/actions` serves. Includes the ones with no prose, as empty strings: a
        parameter missing from this mapping would read as one the action does not take."""
        return {p: self.prose_for(p) for p in self.parameters}

    @property
    def pending(self) -> str:
        """Where the implementation still lives, or `""` when it has been moved into the layer.

        Not a boolean: an operator who hits `unimplemented` needs to know which old route still
        works, and a test needs to see the migration shrink."""
        return getattr(self.run, "moved_from", "")

    @property
    def parameters(self) -> tuple[str, ...]:
        return self.required + self.optional

    @property
    def answers_without_a_project(self) -> bool:
        """Whether who may run this row can be said with no project named: it names none, or the
        one it names is the one it registers, where only the deployment-wide grants can speak."""
        return "project" not in self.parameters or self.registers_project


def not_moved_yet(name: str, *, still_in: str) -> Runner:
    """A placeholder implementation that REFUSES, naming where the working path is.

    WHY A REFUSING RUNNER RATHER THAN AN ABSENT ROW. The catalog is what the guards walk, what the
    panel lists and what `beeverforge act --list` prints. An action left out of it until somebody
    moves the code is invisible: no test can assert it is missing, and the migration has no
    measurable end. A row that refuses is visible in all three places and its refusal is a sentence
    somebody can act on, which is the same standard every other wait in this platform is held to.
    """

    async def run(**_params: object) -> Outcome:
        return refused(
            UNIMPLEMENTED,
            f"'{name}' is catalogued but its implementation has not moved into the action layer "
            f"yet — it still lives in {still_in}, which is where it works today (C-23).",
        )

    run.moved_from = still_in  # type: ignore[attr-defined]
    return run
