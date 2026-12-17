# ADR 0039 — The action layer: what a human can ask the factory to do, written once

- **Status:** **Accepted**
- **Note (2026-11-06, #1):** this record says `sdlc …` for the command and `sdlc/`, `.sdlc/` for the package and the repository folder, as they were named when it was written. The command is `beeverforge` (`beeverforge box prove`, `beeverforge approver add`, `beeverforge act`, `beeverforge actions`), the package `beeverforge/`, the folder `.beeverforge/`.
- **Date:** 2026-08-03
- **Implements:** C-23 (#51)
- **Relates to:** ADR-0010 (single-line strict / park on impediment), ADR-0022 (provider seams),
  ADR-0026 (two surfaces, same floor), ADR-0038 (the platform is complete; channels are add-ons),
  C-24 (#52), C-25 (#54), C-26 (#55), C-32 (#68).
- **Completed by:** [ADR-0057](./0057-who-may-act-is-one-decision-and-a-production-approval-is-a-person.md) (Proposed): §2's decision moves into the core's policy — `perform` asks `policy.may`, and `Actor.admin` stops being the transport's answer (D1).

## Context

The Slack bot never calls the HTTP API — zero `httpx`, `requests` or `aiohttp` anywhere in
`sdlc/runtime/slack/`. Both front ends were therefore written independently against the same
domain, and by August 2026 they had drifted in ways nobody chose:

| action | panel | Slack |
|---|---|---|
| `resume` | passes `choice` — the key of the option the parked job **offered** | hard-codes `""` |
| `skip` | ✓ | ✓ |
| `ack` (close a review finding) | — | ✓ |
| `enable`, `scan` | ✓ | — |
| `approve_prod` | two implementations, one durable and one in-process | — |
| the ticket ref | validated and normalised | passed through as typed |

The `resume` row is the one that matters most. A job parks with a `DecisionRequest` — a question
with two to four options — and posts it to the channel. The channel could then only resume it
**blindly**, because the parameter carrying the answer existed on the other front end.

The `#`-stripping row is the one that had a silent failure mode: `skip #250` and `skip 250` built
different Temporal workflow ids, and only one of them existed.

None of this is a bug anybody wrote. It is what happens when a capability has no home. It is also
the manifesto's empty SDK box: there was no layer for a third front end to be written against, so a
third front end would have made it three.

## Decision

**One table of actions.** `sdlc/actions/` holds every capability a human can ask for. Each row
takes values plus `by: Actor` and returns an `Outcome`. The front ends become mappings.

### 1. Values in, values out — never an exception, never a transport

```python
Outcome(ok: bool, message: str, data: Mapping, code: str)
```

`code` is a closed set: `invalid`, `denied`, `not_found`, `conflict`, `unavailable`, `failed`,
`unimplemented`. Each front end maps it to its own surface — an HTTP status, an emoji, a shell exit
code — and a test asserts every code has a row in **every** rendering table, because both lookups
are total and a missing row therefore reports a refusal as something else, silently.

`message` is one plain-text human sentence. No mrkdwn, no HTML, no provider link syntax: a message
pre-decorated for one surface renders as literal asterisks on the others.

**`ok` describes the platform, not the answer.** `scan` finding nothing in TO-DO is `ok=True` —
nothing went wrong, the queue is empty. Getting this backwards would make an idle factory look like
an outage in whatever reads these.

**`perform` never raises.** Both front ends already had a must-always-reply rule and both
implemented it by wrapping every call themselves. Doing it once means an action author cannot
forget, and means the real message survives: `first_message` walks `__cause__`/`__context__`,
because an error crossing a Temporal activity boundary otherwise arrives as the fixed string
`"Activity task failed"` (#66).

> **Amended (2026-10-23, #741): a row of several steps says what each came to.** Some rows are
> several acts with the network between them: `project_init` registers a project, creates its
> board, seeds its context repository and scaffolds its manifest, and `product_init` creates a
> context repository and proposes a declaration in it. One `message` about the last thing that
> broke says nothing about the half that worked. So such a row also returns `data.steps`, in
> order: each step is `{step, state, said}`, and `state` is `done`, `already`, `skipped` or
> `failed` (`actions.base.step`). The row is `ok` when no step failed and `failed` otherwise, and
> its `message` names every step. Every step asks first whether its result is already there, so
> the retry is the same call made again, and it does only what is missing. A registered project
> is never written over, a board or a repository is never made twice, and a review already open
> is the one the call updates.

### 2. Every action takes who asked — and this layer does not yet decide

`Actor(id, display, via, admin)`. `admin` is answered **by the transport**: Slack knows
`project.admins`, the panel's answer is "did they hold the panel token", the CLI's is "they have a
shell on the host, which outranks every gate here". The layer *enforces* `needs_admin` and writes
one audit line per call — the first time this platform can answer *who approved that*.

This is deliberately half a design. **C-26 (#55) is where the decision itself moves into a policy
the Core owns.** Carrying it as a parameter now makes that a rename rather than a migration across
three front ends, which is the entire reason C-26 is scheduled after C-23 rather than before.

> **Completed by [ADR-0057](./0057-who-may-act-is-one-decision-and-a-production-approval-is-a-person.md) D1 (Proposed):** the transport hands over a `Subject` only,
> and `perform` asks `policy.may` for the row's declared role.

### 3. Two universal transports, so reachability is structural

```
POST /api/act/{name}     the panel, and anything holding its token
sdlc act <name> …        a shell where the factory runs
```

Both dispatch the whole catalog by name. A new action is reachable from both **the moment it is
catalogued**, rather than the moment somebody remembers to write a route and a verb for it — and
"the moment somebody remembers" is precisely the discipline that failed and produced this card.

The named paths (`/api/temporal/act`, `/api/projects/{n}/enabled`, the Slack verbs) keep their URLs
and their response shapes, because ADR-0010 publishes some of them and `panel.html` reads them.
They are mappings, and a test asserts each reaches the row it claims.

### 4. A surface may offer less than the catalog — that is policy, not a gap

An operator's Slack channel exposes `resume`, `skip`, `ack` and nothing else. A production release
genuinely *can* be driven from Slack — from the **product** channel, by the client, through
`product/release.py`'s own gate (ADR-0026) — and none of that is reachable from the tech-lead path.
The allow-list is a constant in the Slack package and its value is pinned by a test.

### 5. The messages are English

The tech-lead's channel speaks pt-BR today and these sentences read colder there. Accepted, on
ADR-0026's rule: the **client's** channel owes a voice, the **operator's** owes an answer. Terse and
technical is allowed there; silence never is. Writing every sentence twice, or building an i18n
layer, would be exactly the voice work that rule says to cut. A front end that wants warmth
decorates; it must not have to translate to be correct.

### 6. A not-yet-moved action is a row that refuses, not an absent row

Six of the ten are catalogued with a placeholder that returns `unimplemented` and **names where the
capability still works**. An action left out until somebody moves the code is invisible: no test can
assert it is missing and the migration has no measurable end. A row that refuses appears in the
panel's catalogue, in `sdlc actions`, and in a test — and its refusal is a sentence somebody can act
on, which is the same bar every other wait in this platform is held to (ADR-0038 D2).

## The guards, and why they are shaped this way

`tests/test_the_action_layer.py`. The acceptance criterion in #51 is a *reachability* guard, not a
behaviour test, because the card knew the failure mode in advance: this repository's signature
defect is a layer built, tested and reached by nothing — seventeen instances. A behaviour test on
`perform()` would have passed on day one with both front ends carrying on unchanged.

| guard | shape |
|---|---|
| **reachability** | every catalogued action, driven through the real FastAPI router **and** the real Typer app, parametrised over the whole catalog |
| **non-duplication** | no front-end module *uses* (attribute access or import — not its own definitions) a capability a moved action owns |
| **coverage of that table** | every moved action must be named as the owner of at least one marker, so the negative guard cannot silently stop covering the migration |
| **mapping** | each named legacy route reaches the row it claims |
| **bookkeeping** | every code has an HTTP status and a Slack mark; every declared parameter is one the runner accepts; the not-moved list matches what the catalog reports |

The second is a negative guard, so it has a positive twin by construction — the first. That pairing
is not decoration: ADR-0037 D4 shipped with `image=` missing from all four launch sites while a
guard forbidding the *wrong value* passed thirteen times, because absence has no pattern to scan
for.

> **Amended (2026-10-23, #741): the other direction, for the installation.** The reachability
> guard proves every row is reached from both transports; nothing proved that a front end reaches
> the installation only through rows. For the command line it is proven now:
> `tests/test_the_installation_is_changed_through_its_rows.py` reads every command off the Typer
> app, walks each into the package as it walks a row's runner, and fails on a command that reaches
> a writer of the registry, the people store or the poller's schedule without going through
> `perform`, naming the rows that write it. The walk is a static reading, and it sees the shapes
> it reads: a function of the package a command names, through any form of absolute import, as a
> module's attribute, or as a method of an instance it can type; a registry or a store it can type
> (built, bound to a name in the function or at its module's top, returned by a function,
> annotated, or handed in by a caller), or a
> writer by a name nothing else in the package defines; and a row's runner called off the
> catalogue. It does not see a name looked up by a string, a function held in a module's table, a
> registry it cannot type written by a name something else defines too, an inherited method, a
> relative import, or what a module runs when it is imported; the test's `_reaches` lists both. Its positive twin holds every installation row to be
> handed to `perform`, by name, from some command. Its first run found `onboard`, which created a
> context repository and recorded it from the command line's own code; it maps onto `product_init`
> now. `GET /api/v1/actions` marks those rows `installation: true`.

## Consequences

- **`sdlc/api/temporal_view.py` moved to `sdlc/runtime/temporal/view.py`.** The filename was the
  lie: the Slack bot and `product/release.py` had both been importing "the panel's module". A guard
  that must carve out *a front-end file that is not really a front-end file* is a guard the next
  person deletes.
- **The panel gained `ack`; Slack gained ref validation and the shared parked-job check.** Both are
  fixes that fell out of having one implementation, not features anybody asked for.
- **#68 (a human-gated merge must be a question in the panel) is unblocked.** Its `merge` and
  `adjust` become rows here, which is the card's own stated requirement — *"build `merge` there or
  it exists twice and drifts, which is exactly how the two front ends came to disagree already."*
- **C-24 and C-25 get a target.** The conversational tech-lead leaving the Slack package means
  `ask` and `diagnose` stop being placeholders; the panel becoming a `ChannelAdapter` means the
  question side gets the same treatment the action side just got.
- **What this does not do:** it does not authenticate anybody (C-26), it does not move the
  tech-lead's brain (C-24), and four of the ten actions are still implemented in `api/app.py`. All
  three are visible in the catalog rather than in somebody's head.

## Amended 2026-12-09 (lot 3, slice S5(c), #1027)

The tech-lead performs, through the action layer and the asker's own credential, what the asker
names in words, and says what it did ("I did X: result"). It is `perform`, so a person cannot type
past what their credential cannot press, and a refusal (`DENIED`) names the people who can do what
was refused, by the scope of the row. For a row of the floor that is the project's admins. A row
of the product (`reorder`) is decided twice, by the door and by the product's own list
(`product.admins`): when the door refuses it, the reply names the people on both lists, or the
product's approvers when nobody is on both, and never a project admin the row would refuse; when
the row itself refuses, the product's own sentence stands, which names its approvers.

- At once, because the person typed the verb and the card: `resume`, `skip`, `requeue` (the card's
  move to the queue), `reorder`, `recheck` (a fresh watch of a merged card's deploy; the new row).
- Confirmed once, in one sentence, through the existing staged proposal (`run_staged`): `merge`,
  `discard`, `stop`. What spends or cannot be undone is asked before.
- Never: approving a production release. It is not in the floor grammar and a sentence cannot add it.
- A sentence that is negated or names several different verbs ("Do not resume, skip, merge or
  discard #56", issue #966) never maps to a verb. A deterministic guard in the floor matcher answers
  with one fixed question and nothing is done. A question, a long message and an `adjust` sentence
  are not doubts and go on to the tech-lead, unless the matcher itself would perform two orders in
  it ("<a paragraph of context>. resume #56. skip #57"): that gets the fixed question too.

## Amended 2026-12-09 (#1032)

- Four rows for the product area's view of the board: `product_board_columns` (the read: six
  columns, the backlog's readiness verdict, the queue with each card's place and what it waits for
  — `waits_for`, the card's decision, and since #1025 `waits_cause` beside it: who decided it, when,
  from which sentence and how to change it —, the needs-action conversation of a stopped card, the
  project's lane), `product_ask_queue`,
  `product_ask_reorder` and `product_requests`. All four are in the product scope and none needs an
  admin: whoever may use the product area may ASK.
- The asks are the one place where the actor that performs differs from the actor that asked, on
  purpose: the person asks, and the Tech Lead performs through `perform` with its own actor, so the
  scope and admin checks of `card_move` are applied to the Tech Lead and a person without the power
  to queue cannot gain it by asking. The request names the person in the ledger.
- The Documents area (#1034) has five more: `product_documents` and `product_document` (reads),
  `product_document_upload` (anybody in the product area adds a file sent in their conversation,
  through the one filing function and with the record of who added it), `product_document_audience`
  and `product_document_delete` (an admin's, decided by the module: who may read a document is where
  it sits, so changing it MOVES the file and its id does not change; a delete answers first what
  uses the document and is performed by the second call, with `yes`, which repeats it).
- A needs-action conversation (#1033) adds no row: `product_sessions` lists them, `product_thread`
  and `product_say` read and write them like any shared conversation, and a conversation that is
  not the caller's is "not found" (ADR-0048).

## Amended 2026-12-11 (one queue order, #1032)

- The queue `product_board_columns` lists, the Tech Lead's `queue.md`, the product owner role's
  board and the asks `product_ask_queue` and `product_ask_reorder` read ONE order: the order the
  cards will start in, the pickup's own (`pickup_order.start_order` over the pickup column as the
  pickup reads it, through `techlead/sight.py::queue`). The read had taken its refs from the
  tracker's listing, most recently updated first, which inverted a queue a person had just
  confirmed: the board said "Next to start" on the card that would start last, and an ask to put a
  card "before" another wrote the inverted order back onto the board.
- `position` is the card's number in that order, 1 for the card that starts next, numbered by one
  function (`pickup_order.places`). A queued card that waits for a card still open (in the column,
  or open anywhere on the board) has `position: null` and says what it waits for in `held_by`
  (`["#134", "#145"]`); `waits_for` stays the card's decision, as before. "Before" and "after" in
  `product_ask_reorder` mean that order, and its answer's `position` is read back from the board
  after the move.
- A NUMBER MEANS "STARTS IN THAT PLACE". A queued card the pickup holds back because it carries
  none of the project's `pickup_requires_any` has `position: null` too, `needs_label` (the labels
  it needs one of) and `held_back`, the pickup's own sentence for it ("carries none of
  pickup_requires_any (…) — it stays in the pickup column until a person labels it"); the Tech
  Lead's queue, the product owner role's board and the asks say the same, and the sentence after a
  confirmed queue names it after the cards that start. It stays in the order, as it stays in the
  column, so a card that waits for it waits with it.
- ONLY A CARD REFERENCE IS A WAIT (`waits.waits_of`). A value in a card's `depends_on` that is not
  one (a sentence written into the list, seen live as `"#Sibling card for REQ-0001: …"`) holds
  nothing — the pickup finds no card by it — so it is in neither `waits_for` nor `held_by`, the card
  keeps its number, and the value is logged once by name (`BEEVERFORGE_WAITS_NOT_A_CARD`, the card
  and the value cut short) for whoever wrote it to correct the card.
- *(Amended 2026-12-13.)* THE PRODUCT OWNER ROLE HAS ONE ACT THAT QUEUES AND ONE THAT ORDERS.
  `[[FILA: 33; primeiro]]` (or `antes de`, `depois de`, or none for the end) puts the cards a person
  named in the queue, each through `product_ask_queue` with its start check and then
  `product_ask_reorder`; `[[ORDEM: …]]` orders cards, each among the cards of its own column. An
  order that puts a backlog card ahead of a queued one queues that card first, and its question
  says so, and that it spends, before the yes; `ProductModule.reorder` refuses it by name where
  nobody was told. The reply says the order as the board holds it, read back, with every card that
  is not where it was asked and why. A place a board refuses is an answer to the person, never the
  impediment "the product agent cannot write"; a placement that raised still is. A card that was
  queued or moved, with the board unreadable right after, is said to be queued or moved without its
  number — never "so I changed nothing", which the two asks answered of a write already done. "Put
  this card in the queue, first" had been staged as a backlog order of one backlog card and four queued ones: the
  board refused four places, the card was never queued, the reply said "recorded" and the operators
  got a problem card, twice in one afternoon.
- *(Amended 2026-12-14.)* THE CARDS A PERSON NAMES OR DESCRIBES ARE THE ACT, AND A PROPOSAL ADDS TO
  THE QUEUE. `[[FILA: todos; esperas entregues; no fim]]` (with `REQ-0007` and `exceto 12, 14`)
  carries a selection said in words; the platform resolves it on the board to exact cards, listed
  before the yes with the ones left out and why (`queueing.select`). No place said is the end, and a
  card already queued then keeps its place. THE END IS WRITTEN: a board that keeps a card's rank when
  it changes column drops it above the others, so it is placed after the last card
  (`queueing._the_end`), and "already there" is judged on the board's column as well as on the order
  the cards start in. Several places in a reply, and what cards wait for beside them, are one
  proposal; one yes queues at most `role.BATCH_LIMIT` cards and asks for the rest next. THE QUEUE
  PROPOSAL (`propose_queue`) HOLDS ONLY CARDS NOT QUEUED YET, up to `queue.PROPOSED_AT_ONCE`, and
  `promote` places them after the last card the queue held, where it used to put them first.
  `sight.queue` has no
  length: past `QUEUE_CAP` the cards are read out of the board read. A question about the queue
  stages nothing: the role's board file says what is authorised, what is ready and not approved, and
  what could not be checked, from the check the board page shows (`sight.checked`).
  A REFUSAL IS NEVER SAID AS A FAILURE: which of the two an answer is comes from its outcome
  (`techlead_asks.DECIDED`, `WriteResult.refusal`), never from the words of its reason, and both asks
  take `language`, the conversation's: what the door recorded is said again in it (`ready.said_in`).
- A reorder ask moves ONE card: it is placed right before or after the other card in the board's
  own column (`place_after` once), and no other card is written — the ask had written its whole
  computed list, which moved cards it was not about. "Already there" is judged on the same order.
- `product.queue.readiness(...).todo` says WHICH cards are queued, sorted by ref, and never their
  order; the product owner role's queue proposal is told the queued cards in the order they start,
  and proposes none of them.

## Amended 2026-12-11 (a board read says what it shows)

- `product_board_columns` answers `windows`: per stage key, `{shown, total, days, offset, more,
  at_most, said}` — what the column shows, how many there are in all, the window, and the sentence
  a header shows (`days` is null for the open columns: no window in time). It takes `show_all`
  (every delivered card) and `done_offset`. The floor's board read (`/api/board/{project}`)
  answers `windows.done` — "19 delivered in the last 14 days, 53 in all", the total from the
  cards' record — and takes `done=all` and `done_offset`.
- DONE IS ONE READ FOR BOTH (amended 2026-12-12; seen on a deployment: the product read said "0
  in all" over fifty delivered cards). A delivered card is closed and off the board's columns, so
  the product read's own Done column never held one. Both reads take Done — its cards, its window,
  its `days` and `at_most`, its pages — from `floor/delivered.done_of`, and the product read's
  `windows.done` IS the floor's. A list that could not be read gives NO window for Done, on
  either read, never a zero.
- `product_card_story` (product scope, no admin): what happened to one card, from its lifecycle
  record, for all time — `story: {filed, queued, started, stopped[], pull_request, merged,
  deploys[], delivered, closed, reopened, last, where}`, each fact `{at, by, said, link}` or null
  for "not recorded". Beside it, what a reader draws without owning a word or an order: `rows:
  [{at, kind, label, by, said, link}]` oldest first in the record's own order (a fact with no time
  keeps the place of the row it was read from), `kind` the stable key (`story.KINDS`), `label` the
  core's words in the reader's language (`story.LABELS`, the words `record.md` uses), "" for no
  `by`/`said`/`link`; `where`, where the card is now in words; `missing`, the words for what is not
  recorded.

## Amended 2026-12-11 (whatever the roles cite can be opened)

- `product_documents` is ONE list and takes `q` (by number — "ADR-0037", "37" — or by words). Each
  row carries `kind` (`design_record` | `document`), `number` and `delivered_by: {ref, title} |
  null`, and `read_only`. A design record is a document of the context repository's records folder
  (`records_folder`, T7) with the card its provenance names; a project whose records have not moved
  has its records read from where its manifest declares them (`docs.constraints`, in the code
  repository), read only, in the same list, with the card whose job added each
  (`product/design_records.py`, the one place the code repository is read: its listing is kept
  `FRESH_FOR_SECONDS` per project and place, a repository it could not reach included, so a board
  read every few seconds costs one attempt a window, said as a gap). `product_document` opens
  either by its id.
- `product_board_columns` cards carry `delivers_document: {id, name, delivered} | null`: the
  document a card's job filed (provenance), or `delivered: false` for a card whose front matter
  says it delivers documents.
- What the product owner role names in its own answer — `#N`, `REQ-NNNN`, `ADR-NNNN` it holds —
  leaves with its link to the panel's page (`product/links.py::page`: `/p/<project>/card/<n>`,
  `/p/<project>/product/requirements/<n>`, `/p/<project>/product/documents?d=<id>`). THE LINKS
  ARE WRITTEN WHERE THE PANEL IS SERVED, never into the answer: the panel's reply frame and its
  history read (`api/product_chat.py`, `links.served`) carry them, while the answer is stored in
  the transcript, fed back to the model as history and read by the platform's own parsers of the
  role's sentence as the plain words it was — a first cut wrote them into the answer, and the
  stored turn, the model's history and the queue's own sentence parser read markdown. Another
  channel gets the plain words. A person's own words are drawn as written; an act's marker
  (`[[…]]`), code, an address and a link already written are left alone.
  `delivery.document_link` names the same Documents page.

## Amended 2026-12-12 (what Documents says of an unmoved project's records)

- `product_documents` reads an unmoved project's records with the glob resolved as every reader of
  `docs.constraints` resolves it (`records.declared`, ADR-0056): `docs/adr/**` names the files
  under the folder. A glob that names no record is one of the row's `gaps`, in the project's
  language — never an empty list that reads as "no design records".
- A record held in both places while `records move` is half done is one row, the context
  repository's; the code repository's copy of the same file name is not listed beside it.
