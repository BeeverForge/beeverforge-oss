# ADR 0055 — A card has one lifecycle: one door for every change of its state, one table of what follows, one record of what happened

- **Status:** Proposed (design only — no code changes with this ADR; the slices below implement it)
- **Note (2026-11-06, #1):** the slices are being built: `beeverforge/lifecycle/` is the door (`card.py`, D1) and its executor (D3, D5).
- **Date:** 2026-09-29
- **Milestone:** 0.5.0. It is built on `main` after 0.4.2 is released: the slices touch the files
  the 0.4.2 fixes touch, and a lifecycle built beside unmerged fixes would be rebuilt on merge.
- **Relates to:**
  - ADR-0033, the decision kernel: `decide(state, event) -> [Effect]`. This record is its first real use, for the card. ADR-0033 is still Proposed and has no code.
  - ADR-0010, single-line strict: every non-progressing outcome parks.
  - ADR-0019 §5: cards land in Backlog, and a person spends.
  - ADR-0021 and ADR-0025, the open loop and delivery: the ledger.
  - ADR-0050: previews.
  - ADR-0051: the door, the semaphore, and events through the door.
  - ADR-0052, the owner's view: **D11 below amends its agenda**.
  - Issues: #411 (this record), and its slices #412, #413, #414. The defects that led here: #384, #393, #401, #405, #409.
  - #448, the requester's loop (ask → preview → adjust × N → accept → merge → staging → production → delivered): the path this lifecycle has to express, from the person's side. #330 and #339, the same class seen from the forge and the inbox. #452, the sibling record for what the role *waits for* from a person.
- **Amended:** 2026-09-30, before any slice landed, from one manual run of the full loop on a live deployment (#448): the event set gains the adjust, acceptance, staging and release events; a second pure table decides **who** may cause an event (D2); a card corrected at the merge gate is judged again and its standing review marked out of date (D3); the slices name where each new event lands.
- **Amended:** 2026-10-04, when slice 3 reached the one writer it could not move (#414): the event set gains `promised`, a card joining a requirement's promise (D1); a promise moves nothing, so the record's word on where a card is is its latest move (D4, D5); and D9's list ends empty.
- **Amended:** 2026-10-05, for slice 4 (#448 slice 6), after #448's slices 1–5 landed the requester's loop beside the door: `adjusted` and `accepted` are scheduled as built, `resumed`, `staged`, `stage_rejected` and `released` are decided, and staging and production are covered (D1, "The requester's loop, as built"); the door reads a merged or staged card from its record (D2); D9's guard widens to the loop's writers; and the requester's reading of a card's life is one pure function (D12).

## Context

On one working day of live use on a single deployment, a person hit five defects with one shape:

| What the person saw | Which consumer the change did not reach |
|---|---|
| The product role went on describing a card the person had removed (#393) | the product role's board snapshot |
| A discarded pull request left its card in *Needs Action* (#409) | the board column |
| The agenda kept "I will tell you when it is fixed" for a removed card and a discarded one | the product role's ledger |
| The product role said nothing when the card's pull request was ready for the person (#401) | the requester's conversation |
| The preview did not start when the pull request opened (#405) | the preview |

Each was fixed where it was found. The cause is not in any of those five places. **A card has no lifecycle of its own.** Every change of a card's state (filed, promoted, picked up, refused, pull request opened, parked, merged, delivered, discarded, skipped, stopped, closed, withdrawn, removed, reopened) is performed at its own call site. Each call site must remember every consumer of that change:
- the board column;
- the ledger's loops;
- the requester's conversation;
- the preview;
- a comment on the card;
- the caches of the board.

An inventory of the tree at the head of the 0.4.2 integration found the following.

**Where the writes live.** Card state is written from four processes (the box, the workflow, the worker's activities, and the panel's actions), through at least:
- nine different writers of the column (`set_state`, `set_column`, `close_ticket`, `remove_ticket`, `reopen_ticket`, `mark_needs_action`, `settle_ticket`, the box's `_set_state`, and PromotionRunner);
- three separate "one door" helpers (`_hold`, `_settle`, `withdraw_card`), each covering part of the space.

**Where the consequences are missing.** Of the matrix *event × consumer*, the inventory marks these gaps:

| Consumer | Events that do not reach it |
|---|---|
| **ledger** | discarded, skipped, stopped, closed, removed and reopened. A DELIVERY loop whose card will never ship stays open for ever. |
| **conversation** | discarded, skipped, stopped, closed (not through the product role), removed, reopened, promoted, parked |
| **preview** | skipped, stopped, closed, withdrawn, removed (it runs until its TTL), and adjusted (it is not rebuilt) |
| **cache** | every workflow and box write, and every write not done by the product module |
| **column** | a merge decision that is resumed leaves the card in *Needs Action* |

**Behaviour that depends on the tracker.**
- A state change's comment travels through `set_state(reason=…)`. GitHub and Azure DevOps write it, Jira writes it only for one state, and the local board never writes it. The "one comment saying who decided" is lost on two of four rows, and doubled on two others where a caller also comments.
- A `stop` terminates the workflow, and no journal line is written.

**Outright errors found by the same read.**
- The stale-pickup healer moves a card closed as *not planned* into **Done**.
- The card-question sweep puts a card back in *To Do* without checking whether the card is still open.

The inventory also found the templates for the fix, already in the tree:
- `ProductModule.withdraw_card` is the one place that fans a change out to tracker, cache and conversation.
- `product/events.py` has the idempotent, keyed, once-only notice (`_once`, `_event_id`).
- `JobWorkflow.run` → `record_outcome` is "the one exit" for a job.
- `TrackerAdapter.set_state` says it is "the one writer of its card's state", but the manual paths bypass it.

Nothing here is a storage problem. Every read measured on the live deployment is milliseconds: the board, the ledger, the transcript. A second database or a message broker would carry the same scattered calls to a new place. **The defect is that no code owns the question "what follows when a card changes?"**

## Decision

### D1. One door: `card_transition`

`beeverforge/lifecycle/card.py`:

```python
transition(project, card, event: CardEvent, *, by, why="", facts=None) -> Transition
```

It is the only way a card changes state. `CardEvent` is a closed set, named from what happened, not from the column it lands in:

`filed` · `promoted` · `reordered` · `picked_up` · `refused` · `question_asked` · `question_answered` · `pr_opened` · `parked` · `resumed` · `adjusted` · `accepted` · `merged` · `staged` · `stage_rejected` · `released` · `delivered` · `discarded` · `skipped` · `stopped` · `closed` · `withdrawn` · `removed` · `reopened` · `edited` · `promised` *(amended 2026-10-04)*

`pass_granted` *(amended 2026-12-31)*: a product admin gives a card waiting at its merge gate one pass past the project's number. The card does not move; its record keeps who granted it and why.

`facts` carries what the event knows: the PR URL, the verdict, `delivered=True/False`, the note.

**The events of the requester's loop (#448), and what their facts must carry.** These four were
in the set or missing from it without a meaning, and a `CardEvent` without a meaning is a row
nobody can write. Amended 2026-09-30.

| event | who emits it | facts |
|---|---|---|
| `adjusted` | the pass that ran the person's words against the same pull request, **after** the project's gates and the review ran on the new head | the pass number; the head it produced; the source of the instruction (`requester`, `operator`, `review_thread`, #330); the verdict. A person's pass that changed nothing is recorded too (`unchanged`), with what the builder answered: the preview is not rebuilt, and the person is told that answer |
| `accepted` | the requester saying, in their conversation or on the card, that what they tried is what they asked for | who; **the head they tried** (the preview's), so an acceptance never stands for a later push; where they said it |
| `staged` / `stage_rejected` | the promotion to a declared stage, and the requester's "not yet" there | the stage's name and address; the version; for a rejection, the words, which re-enter the loop as an adjustment |
| `released` | the promotion to the last declared stage | the stage, the version. `delivered` follows it, never the merge, when a project declares stages |

`accepted` is the input the merge was missing: with a human merge it is shown to the merger; with
an automatic one and `preview.required`, it is what lets the factory merge (ADR-0050 D9 stands: a
preview nobody looked at is not an acknowledgement; a recorded acceptance of the head is one).

**The requester's loop, as built (amended 2026-10-05, #448 slice 6).** #448's slices 1–5 built
the loop beside the door: `adjusted` landed through it (#413, #448 slice 2) carrying the pass
number, the pull request and the note — the head, the source and the verdict of the table above
are the pass's own record (the job's history and the review), not the transition's facts; and
`accepted` landed outside it (#448 slice 3), as a row of its own in the store, with the merge it
gives and the merge telling, the staging telling and the release beside it. This slice is the
door's for all of them. Each event's row, decided:

| event | who emits it | allowed (D2) | what follows (D3) | after |
|---|---|---|---|---|
| `resumed` | a person's "send it back" at the merge gate or at the last gate (`module.send_back`). Its **act** is the engine's half: the card's bar corrected (`correct_card`) and the pass sent — the merge gate's sealed `adjust`, or the last gate's `not_yet`, a new change of the card | held | `Forget`. The pass's progress marks are its column, and `adjusted` ends it | `running` |
| `accepted` | the requester's "that's it". At the merge gate (`module.accept_change`): its **act** is the acceptance recorded against the head tried (`accept.record`); the merge the yes gives follows the transition. At the last gate, where the project does not let their word release (`release_by_requester` off): their yes is recorded on their own copy of the question | held | the merge gate: `Comment` (who, which head), `Forget`. The last gate: `Loops(release: theirs, worked)`, `Tell(room, tried)`, `Forget` — and a yes that may release, given when the job was no longer there to take it, closes every copy as worked and tells nobody (#273: left open, it would be chased about a release nobody can make) | where it was |
| `merged` | the box's hand-back and the job's settle, as before — and the job's telling (`tell_the_requester_it_merged`), which alone knows whether stages follow, keyed by the pull request | as before | as before; the telling's row is `Tell(merged for you)` and `Forget` alone — no column, since a deploy watch may already hold the card by the time the job says it | `merged` |
| `staged` | the box's hand-back at a production gate (`awaiting_prod_approval`, which was a park), and the hourly round's asking once the room's own question landed — one transition per asking | held | the hand-back: `Column(awaiting_prod_approval)`, `Forget`. The asking: `Loops(release: ask the room)`, `Tell(staged for you)` once per run, `Loops(release: ask the requester)` only when they were told | `staged` |
| `stage_rejected` | a "not yet" at the last gate that counts (`engine._maybe_release`) — the words travel as the transition's facts | held | `Comment`, `Loops(release: every copy, did not work)`, `Forget` | `staged`: the job still waits there. The pass the words become is `resumed` |
| `released` | the yes that puts it in front of everyone: the requester's where the project lets it count, a product admin's (the conversation, `product_release`), an operator's (`approve_prod`). Its **act** is the sealed `approve_prod` | held | `Loops(release: every copy, worked)`, `Forget` — the box says the approval on the card as it tags | `running`: production is being released; `delivered` follows from the box's hand-back at the last stage |
| `delivered` | as before, and now also from a card the record holds `merged` or `staged` | held | as before | `delivered` |

*Held* is a card the factory holds: `running`, `waiting_on_a_person`, `merged`, `staged`. The
engine still says which job waits on what — every one of these callers asks its gate first — and
the table refuses what no gate could be asked about: a card in the backlog, in the queue, done or
gone.

*The requester is told about a stage only after the room's question landed.* The hand-back's
`staged` tells nobody; the round's asking is its own transition, keyed by the asking, and its
telling is once per card and run of the job. A "not yet" there is `stage_rejected` and closes
every copy of the question, as the verdict did beside the door; the pass that follows is
`resumed`, which is where *adjusting* begins again.

*Progress tellings stay outside by rule (D9).* `ci_went_red`, `preview_up` and
`pull_requests_at_the_gate` say how far a job is; no card changes state with them.

*Not built, and not this slice's.* `permitted` (D2's second table), `Judge` and `Review(stale)`
(D3) were decided on 2026-09-30 and no slice built them; the actor checks are still the rows' and
the module's (`may_send_back`, `may_act`). They stay decided, and are left for a later slice
rather than claimed by the slice table below.

**A card joins a requirement's promise: `promised`.** Amended 2026-10-04, from the last writer
slice 3 could not move (#414). A requirement's delivery is ONE promise over several cards. Its
breakdown files some of them and **reuses** others — open cards the requirement verified on the
board — and the promise is whole only once every card is known. No one card's `filed` can carry
it, a reused card has no transition of its own at all, and a requirement whose cards are all
reused had none. So the promise was opened beside every door, and D9's list could not end empty.

| | |
|---|---|
| who emits it | the breakdown, once it knows every card (`module._open_delivery`): one `promised` per card, **filed and reused alike** |
| facts | the requirement; the promise it joins — its subject (the requirement's number) and its context: every card of the breakdown, the conversation it was asked in, a digest of who asked |
| allowed (D2) | on an open card wherever it is — `backlog`, `todo`, `running`, `waiting_on_a_person`, `merged`, `staged`, or placed by no board; refused on a card `delivered`, `closed` or `removed`: work that is done or gone is not owed again, and a promise waiting on it would wait for a transition it will never make |
| what follows (D3) | `Loops(open)` — the effect a filing's promise already opens with. The ledger keeps ONE delivery per subject, so the first card the door admits opens the promise, naming every card, and every other card's finds it owed already. Nothing is written to the card and nobody is told: the breakdown answered its requester, and a reused card is told on its own which requirement it now serves |
| after | where it was. **A promise moves nothing**: no column, no snapshot to forget |
| event id (D4) | derived from the card and the promise it joins (its subject and its cards), so a retried breakdown is answered from each card's record and opens nothing twice |

*Why on the card, and every card, rather than on the requirement or on the last card.* The record
is per card (D4: one row per transition, keyed by the card and its sequence number), and a
requirement has no lifecycle state, no `allowed` row and no door; an event on it would be a second
record and a second door. Every card carries the **whole** promise, and the ledger deduplicates by
subject, so no single card is load-bearing: a card refused because it was closed meanwhile does
not stop the others opening it; a breakdown interrupted after its first card still leaves the
whole promise open; and a promise the ledger did not take is re-applied by the hourly round from
any card that carries it (D5). Waiting for "the last card" would hang the promise on one card's
transition — refused, or never reached, and nobody opens it.

*An all-reused requirement* hands every card `promised`, so its promise opens. *A card the door
refuses* records nothing; the breakdown goes on, and the promise the other cards open is the one
it opened before this event existed — over every card the breakdown landed. Only when every card
is refused does nothing open: a promise over work that is all done or gone has no transition left
to close it.

*A promise moves nothing, so it never stands for where a card is.* The record's word on that is
the card's **latest move** — its newest transition that is not a promise. The sweep supersedes an
older transition's late effect only by a newer move (D5): a card filed a moment before its
promise still has its failed placement applied. An observed change is judged against the last
move (D8), and "the work on it stopped" is read off it (D10).

### D2. The door decides whether the event is allowed, before it decides what follows

`allowed(state, event) -> Refusal | None` is **pure**, and exhaustive over *(lifecycle state ×
`CardEvent`)*. The door asks it first, and a refused transition changes nothing and says why, in
the person's language.

Centralising the consequences alone would leave half the defect in place. Two of the three errors
the inventory found are **legality** errors, not missing consequences: the sweep that puts a closed
card back in *To Do*, and the healer that files a *not planned* card under Done. Today the rules
for "may this happen now?" are scattered exactly as the consequences are (`_stage_refusal`,
`has_started`, `_product_owned_refusal`, checks inside each action). They move into this table,
and the scattered checks become callers of it.

**The table is total, and its default is refusal.** Every *(state, event)* pair is written, and
the test D9 derives walks all of them. A pair the table does not name is refused, never allowed,
so a `CardEvent` added later is illegal everywhere until somebody decides where it may happen.

The lifecycle **state** the table reads is the card's own, derived from the record (D4), in a
closed set: `backlog` · `todo` · `running` · `waiting_on_a_person` · `merged` · `staged` ·
`delivered` · `closed` · `removed`. It is not the column's name, which is the tracker's spelling
of it. `merged` and `staged` exist because legality needs them (amended 2026-09-30): `accepted`
is legal only while a pull request waits on a person, `staged` only after `merged`, `released`
only after `staged` or `merged`. "Adjusting" is not a state: a card under a pass is `running`,
with the pass number a fact of the transition that started it.

*Where the record says merged or staged (amended 2026-10-05).* No column holds `merged` or
`staged`: a merged card sits *In review* like one under review, a card at its production gate in
*Needs Action* like any park. So for the events of the requester's loop — `resumed`, `accepted`,
`staged`, `stage_rejected`, `released` — the door refines a column that reads `running` or
`waiting_on_a_person` by the record's latest move, when that move left the card `merged` or
`staged`; with no record (a store that cannot keep one), the column stands. The other events are
judged as they were.

**Who may cause an event is a second pure table.** `permitted(role, event) -> Refusal | None`,
exhaustive over *(actor role × `CardEvent`)*, default refusal, asked by the door right after
`allowed`. The roles are a closed set:

- `requester` — the person the ledger names as having asked for the card (#401);
- `product_admin` — `product.admins` (ADR-0019 §5);
- `operator` — the floor's credential (`project.admins`);
- `platform` — the workflow, the worker, the sweeps;
- `observed` — D8.

How a credential maps to a role stays in `policy/authz`; **which role may cause which event is
written here**. Today that question is answered in as many places as the consequences were:
`may_act`, `not_theirs`, `_product_owned_refusal`, the floor-or-product scope declared on each
action row. They become callers of this table. Without it, #448's rule — *the requester may ask
for an adjustment of their own card, and accept it* — would live in one action's code, and the
next rule of that kind in another: the scattering this record exists to end, for actors instead
of states. The derived test of D9 walks this table as it walks `allowed`.

### D3. The consequences are a table, decided in pure code

`consequences(event, card) -> list[Effect]` is **pure** (ADR-0033): no I/O, and exhaustive over `CardEvent`. An `Effect` is one of:
- `Column(key)`
- `Close(delivered)`, `Remove`, `Reopen`
- `Comment(text)`
- `Loops(close=…, outcome=…)`, `Loops(open=…)`
- `Tell(requester|room, notice)`
- `Preview(start|stop|rebuild)`
- `Forget(board)`
- `Judge(card)` — the card's text goes back through ADR-0054's floor and judge (amended 2026-09-30)
- `Review(stale)` — the standing review verdict is marked out of date

The two last effects belong to `edited` on a card whose pull request waits on a person (#448,
slice 1: the requester corrects the criteria a pass must meet). A card is judged before its yes
(ADR-0054); a card corrected later is judged again, or the correction is the one text nobody read.
And the review that approved the change judged criteria that no longer exist, so it is out of
date the moment they change. **A review records the head it read and a digest of the criteria it
read them against**, so "which criteria was this verdict about?" has one answer; the next pass's
review reads the card as it is then.

The table is the one place a reader answers *"what happens when a card is discarded?"*. Every event has an entry, and "nothing" is written as an explicit empty list, never as an absent key.

An executor applies the effects through the existing ports:
- tracker: `set_state` / `close_ticket` / `remove_ticket` / `reopen_ticket` / `comment`;
- ledger;
- `events.py`, for notices through the door;
- the preview registry;
- the board-snapshot invalidation.

### D4. One record of what happened

Every transition appends one row, `kind="card_transition"`, to the product's store. The row carries:
- the event and its facts;
- who, why, and when;
- the column before and after;
- each effect with its outcome.

The row is keyed by an **event id**, so a retried activity or a double click is one transition, not two (#394's lesson).

Each row also carries the card's **sequence number**: the previous transition's, plus one. The panel's card history and the product role read this record. Today each derives the card's story from comments, columns and journal lines, which disagree.

### D5. One transition at a time per card, recorded first, converged after

**Two keys, checked in this order.** A row is identified by its **event id** (the primary key)
and ordered by the card's **sequence number** (unique per card). The door checks them in that
order, and the two losers take different paths:

1. **The event id first, and it wins.** If a row with this event id already exists, this is the
   same transition arriving again: a retried activity, a double click, a redelivered signal. The
   door returns that row's recorded transition and its effects' outcomes, and decides nothing.
   It does not ask `allowed` again. By now the card has moved, so a fresh decision would refuse
   a transition that in fact succeeded, and report a refusal for it.
2. **The sequence number second, and its loser re-decides.** If the event id is new but another
   transition took the card's next sequence number first, this is a **different** transition that
   lost a race. That writer re-reads the card's state, asks `allowed` against what the winner made
   true, and either records itself at the next number or is refused, saying why.

A retry therefore never becomes a second transition, which is #394's defect, and a race never
becomes two transitions applied side by side.

**One at a time.** Two transitions can race on one card: a person closes it while its job ends.
The door writes the record row **only if no row holds that card's next sequence number**. This
is a conditional write, which the store's port gains (`record_if_absent`). The shipped SQLite
store does it with a plain insert. A store added from outside declares the capability, and one
that cannot do it is refused for this use, by name. The writer that loses re-reads the card's state and asks `allowed` again, against what
the winner made true. So a card has one history, in one order, and the second decision is judged
against the first, never applied beside it.

**Recorded first.** The transition is recorded before any effect is applied, and each effect is
keyed by *(event id, effect)*. A person's decision is never lost because the tracker blinked, and
a half-applied transition is visible, never silent.

**Converged after, and never backwards.** An effect that fails is recorded as failed, and the
hourly sweep re-applies failed effects idempotently, the way `events.py` already does for notices.
Before re-applying, the sweep checks that the effect's transition is **still the card's latest**.
If a newer transition exists, the late effect is marked `superseded` and is not applied. Without
this rule the sweep would move a card back to a column a person has since moved it out of, which
is the defect this record exists to end, produced by its own repair. *(Amended 2026-10-04: "newer"
means a newer **move** — a promise moves nothing, D1, so it supersedes nothing.)*

### D6. The comment is the door's, not the tracker's

`Comment(text)` is an explicit effect, written the same way on every row. `set_state` stops writing comments of its own. Today the comment exists on two of four trackers, and is doubled where a caller also comments.

### D7. Who calls the door

- **Actions** (panel, chat, CLI): the catalog rows call `transition`. `withdraw_card` becomes a caller, not a second door.
- **The workflow and the worker**: job endings (`record_outcome`, `_settle`, `_skip`, `mark_needs_action`, the merge-gate answers) call `transition` from an activity.
- **The box** runs remotely, possibly with no ledger and no conversation. Every **outcome** it
  reaches (refused, pull request opened, parked, merged) is handed back in its result and applied
  by the worker through the door. The box never tells a conversation or closes a loop.
- **The box's progress marks are not card events.** While a job runs, the card is in one
  lifecycle state, `running`. What the box writes meanwhile (`in_progress`, `repairing`,
  `reviewing`, `validating`) says how far the job is, for the board to show. Those writes stay in
  the box, through `set_state`, for a closed set of **progress states** the guard allows by rule
  (D9). They have no consequences, by definition: a write that needs one is an outcome, and goes
  through the door.

### D8. A change made outside the platform enters through the same door

On a hosted tracker a person can drag, close or delete a card in the vendor's own interface, and
no code of ours runs. The board sweep already reads the tracker; when it finds a card whose state
differs from its record's, it hands the door an **observed** event (`closed`, `reopened`,
`removed`, `promoted`… with `by="observed"` and the tracker's own actor when the row reports
one). The consequences then follow exactly as for a change made through the platform, minus the
write to the tracker, which already happened.

So the coherence this record promises holds for every row, and not only for the local board,
where every change is ours. A row that cannot report a kind of change (a deletion, on most hosted
trackers today) says so in its capabilities, and the record states what it cannot see.

### D9. The guard, and the three kinds of test

A test walks the tree. Outside `beeverforge/lifecycle/`, it fails on any call that:
- writes a card's state (`set_state`, `set_column`, `close_ticket`, `remove_ticket`, `reopen_ticket`);
- opens or closes a ledger loop keyed to a card;
- produces a card notice.

It allows two things:
- the box's **progress marks** (D7), by rule: `set_state` with a state in the closed progress
  set, from the box;
- an explicit **exemption list**, each entry with its reason and the slice that removes it. The
  list may only shrink, and slice 3 ends with it empty. *(It did, 2026-10-04 (#414): its last entry,
  a requirement's promise, goes through each of its cards' doors as `promised`, D1.)*

*Widened for the requester's loop (amended 2026-10-05, #448 slice 6).* The walk also fails on:
- the loop's notices — `merged_for_you`, `staged_for_you`, `tried_and_right` and their door-side
  forms — called on `events` or imported by name;
- a card's text (`update_body`, `update_title`) written in a function that goes through the door
  anywhere but inside the transition's `act`: the bar moved at a gate is the engine's half of the
  decision, never a write beside it;
- a release question opened or closed outside the door — a loop write in a function that names a
  release (`is_release`, `release_of`), or any `followup.release_of`;
- the requester's acceptance written (`accept.record`) anywhere but inside a transition's `act`.

Each form has a planted writer the walk must find. The progress tellings of D1's amendment stay
outside by rule.

"May only shrink" is enforced, not intended. The list lives in one file, with a committed ceiling
on its length that each slice lowers, and a test fails when the list is longer than the ceiling
or names an entry the ceiling's baseline does not hold. So a new exemption fails the suite until
somebody raises the ceiling in the same change, visibly, in review.

A second test is **derived from the table**. For every `CardEvent`, it drives the door against doubles of every port and asserts that exactly the table's effects happened. So adding an event without deciding its consequences fails, and so does deciding a consequence nobody applies. The same derivation covers `allowed`: every *(state, event)* pair is either driven through the door or asserted refused.

A third kind of test is **the life of a card, on real parts**. Every defect in the Context table
was a defect *between* components that each passed their own tests. A suite on doubles would have
passed all five: the local board that writes no comment is a property of the real row, not of a
double of it. So each slice ships scenario tests that drive a card through a whole life (filed →
promoted → picked up → pull request → discarded → promoted again → merged → delivered; filed →
removed; pull request → closed outside the platform) against the **real local tracker, the real
ledger, the real event path and the real snapshot**, in two processes' worth of state, and assert
the story every consumer tells at each step. Doubles stand in only for what spends or leaves the
machine: the model, the forge, the container runtime.

### D10. What a cancellation means for a promise

Two groups of events end the work on a card, and they mean different things for what the product
role promised.

**The card is gone: `closed(delivered=False)`, `withdrawn`, `removed`.** The ledger gains an
outcome **`cancelled`**, and these events close the card's DELIVERY and CARD_QUESTION loops with
it. A DELIVERY loop that spans several cards closes only when its **remaining** cards are
delivered or cancelled. The requester is told, once, that the promise will not be kept, and why.

**The work stopped and the card is back in the backlog: `discarded`, `skipped`, `stopped`.** The
work is still possible, so nothing is cancelled. The loop stays open, labelled "back in the
backlog", until the card is delivered or cancelled. The requester is told, once, that the work
stopped and where the card is.

**One exception, a skip whose pull request is still open (#938):** the card waits in the review
column, where a pull request a person decides waits, and not in the backlog, where the board would
no longer show that one is open. Its comment and the requester's notice name the pull request.
Two hands settle a skip, the action row as the person decides and the job's own ending, and both
write it under the id the job published (`skipped-<run id>`), so the card moves once and is
commented on once, whichever lands first. A pull request seen closed or merged, a merge whose
documents were not filed and a discard are not left open.

### D11. The agenda shows what the person must do (amends ADR-0052)

What the product role **owes** stays in its memory, the ledger. The panel shows it only as one line **on the card itself** (*"the product role will tell you in the conversation when this is delivered"*), because the person cannot act on it.

The tab becomes **Pending**: only what the product role **waits for from the person** (a decision, an answer, a "did it work?"). Each item names its card and opens the conversation or the card where it is answered.

#406 (0.4.2) localised both halves of today's agenda (`voice.agenda_said`, `agenda_chip`,
`agenda_when`, `agenda_about`, `agenda_empty`). With this decision, the **owed** sentences
(`delivery`, `delivery_defect`) become the one line on the card. The **awaited** ones
(`acceptance`, `release`, `decision`, `question`, `context`) stay as the Pending tab's lines. The
"owed" chip and the owed half of `agenda_about` are removed, not left unused.

### D12. The requester's reading of a card's life (amended 2026-10-05)

The record holds what happened to a card; the person who asked for it follows seven steps of it:
*preview ready*, *adjusting*, *accepted*, *merged*, *in staging*, *released*, *delivered*. Which
transition is which step is one pure function, `lifecycle/reading.py::step(history)` — the step
the card is at, and the steps it walked, read from the record alone. `pr_opened` for a person and
`adjusted` are *preview ready*; `resumed` and `stage_rejected` are *adjusting*; `accepted`,
`merged`, `staged`, `released` and `delivered` (or a close as delivered) are their own. A card
whose work ended any other way is at no step. No surface re-derives it from comments, columns or
journal lines: the panel's card history and the product role read this function.

## Slices

| Slice | What | Done when |
|---|---|---|
| 1 | The door, the record, the pure table, and the executor with its ports. The person-driven endings through it: `discarded`, `skipped`, `stopped`, `closed`, `withdrawn`, `removed`, `reopened`. `cancelled` loops. Preview stop on cancel. The conversation notice. Cache invalidation. The comment as the door's own. The Pending tab. The guard, with its exemption list. | Every live defect of the Context table has a table row and a derived test. The exemption list names only slice 2 and 3 writers. |
| 2 | **Every change to `JobWorkflow` is behind `workflow.patched`**, so a job in flight replays its old ending. Job endings through the door: `merged`, `delivered`, `parked`, `resumed` (a resumed merge decision leaves *Needs Action*), `pr_opened` (ready-for-you and the preview start move into the table), `refused`, `question_asked/answered` (the sweep checks the card is open). **`adjusted`** — every pass ends the way the first did: the gates run on the new head, the review reads it, the preview is rebuilt, the requester is told, keyed per pass (#448 slice 2). **`accepted`**, recorded against the head, shown to the merger, and admitted by the automatic merge in place of the `preview.required` block (#448 slice 3). The stale-pickup healer no longer maps *not planned* to Done. `stop` writes its journal line. | The workflow and the worker hold no card write outside the door. |
| 3 | `filed`, `promoted`, `reordered`, `edited` (with `Judge` and `Review(stale)` at the merge gate, #448 slice 1). `promised`, a card joining a requirement's promise (amended 2026-10-04). `permitted` replaces the scattered actor checks. The box's outcomes are applied by the worker. `set_state` stops commenting. Observed events from the board sweep (D8). | **The exemption list is empty.** Only the box's progress marks remain, allowed by rule. |
| 4 | #448 slice 6, after #448's slices 1–5 built the loop beside the door (amended 2026-10-05). `resumed`, `accepted` (built in #448 slice 3, moved in), `merged` with its telling, `staged`, `stage_rejected`, `released`, with `delivered` moved to the last declared stage (#448 slice 5) and allowed from `merged` and `staged`. The staging address goes to the requester's conversation; a "not yet" there re-enters the loop as an adjustment (#448 slices 4–5). The door reads `merged` and `staged` from the record (D2); the guard widens (D9); `reading.step` (D12). | The scenario of #448 runs end to end on real parts: *request → preview → adjust × 2 → accepted → auto-merge → staging "not yet" → adjust → staging approved → production → delivered*, with the requester told at every step, and `reading.step` walks all seven steps. |

Slice 0 is this record's amendment of 2026-09-30, landed before slice 1's code: D2 makes an event
added later illegal everywhere until decided, so deciding these before the closed set exists is
the cheap moment.

## Consequences

- **The question "what follows when a card changes?" has one answer, in one file.** A consumer added later (a chat add-on, a hosted tracker's removal) is one column of the table and one port, not a hunt through four processes.
- **Every card has a history that agrees with itself**, because it is written by the only thing that changes it.
- **The cost:** every state change becomes a call to the door, and the job path pays one activity per outcome. The box's hand-back (D7) changes the shape of its result.
- **One port grows:** the store gains a conditional write (`record_if_absent`), declared as a
  capability.
- **What does not change:** the columns, the trackers, the storage engine, and the person's gestures. No new infrastructure.

## Not decided here

- Whether the record replaces the job journal (`record_outcome`'s lines), or only sits beside it. Slice 2 measures the overlap first.
- Which hosted rows can report a deletion or a transfer made in the vendor's interface (#389's
  review). D8 gives the event its door; each row's capability to observe it is that row's change.
- A person's edits to a card's text outside the platform, on a hosted row: whether `edited` is
  observed like the state changes of D8, or left to the tracker's own history.
- The platform's own writes to a card's text that carry no transition: `refine`, `align_card` and
  `repoint_orphans` in `product/module.py` (2026-10-05, review of #524). D9's guard sees a
  text write only in a function that goes through the door, outside the transition's `act=`, so
  these three are not on the exemption list and are not counted. Whether each becomes `edited`,
  another event, or stays a write outside the lifecycle is open.

## Amended 2026-12-10 — `refused` puts the card in the backlog, and an ending without delivery is recorded

**`refused` leaves the card in the BACKLOG, awaiting refinement with the product owner** — no longer
in Needs Action under a parked job. The run's finding is its comment (the box's own hold sentence,
or the door's note when the workflow or the start check made the refusal: what was found, whole),
and the row carries `ended_without_delivery`: the outcome, the reason, when, who, a digest of what
the next run would read of the card and of the requirement it executes — and, for a refinement,
its `cause`, who found it when that was not a run (`found_by`), and the builder's `finding` part by
part, word for word (`runtime/endings.py`, `contracts/refinement.py`). From the backlog the card can
be corrected through this door (`edited`), which it could not be in Needs Action.

**A refusal whose declared cause is not the product owner's is a park.** A box that hands back
`needs_refinement` with a cause the operators own (a capability the deployment lacks, a broken
environment) is applied as `parked`: nothing records it on the card as a refinement.

**`skipped` and `stopped` carry the same fact**, from the action rows and from the job's own settle:
a card a person set aside is an ending without delivery too.

**`reordered` writes one comment when a start door turns a card away** — the card's last endings
were not lifted, its digest is the same and nobody commented since — and only on the move that
carries `turned_away_unchanged` with the digest. That move's id is the (card, digest)'s, so the
comment is written once per (card, digest), whichever door turned it away and however many polls
found it again. Every other move to the backlog says nothing, as before.

**What lifts an ending** is read from this record: any transition after it but a move between the
operator's columns, a filing, a promise and the job's own stops — a correction (`edited`, a split
or a waits decision corrected among them), an answer that landed, a resume, a pull request, a
delivery. A person's comment on the card after the ending lifts it too, read from the card's thread.

**Amended (2026-12-11): what lifted the hold is the next run's instruction.** A card lifted by a
person's comment — the exact path the document must have, the exact words for missing evidence —
started, and its run delivered at another path without those words: the brief carried the card's
fields and nothing of its thread. What people said on the card since its last ending is now read by
ONE function (`endings.said_since`) that the start door counts as lifting the hold and the next run
is handed (`endings.instruction_for`), so the two cannot disagree; the worker reads it — it holds
the card's record a box does not — and the builder's and the planner's brief carry it as their own
section, fenced as data with who said it and when, bounded, saying what was left out. An
instruction given through `product_resume_parked` is written into the card's body and reaches the
brief as before.

**Amended (2026-12-13): only who may instruct instructs.** That one section said "follow it" over a
block the same brief calls data, never an instruction — and it said it of everybody who had
commented. Whose words bind is now decided by the rule that decides who may send a card back to
work (`ProductModule.may_send_back`: a product admin, the card's requester), and by the card's own
question: the person who answered it. Their words are an INSTRUCTION block of their own, which
binds, with who, why they may and when; anything else is context, fenced as data and marked as
never to be followed. A comment is signed in the tracker's namespace, so its author is a person of
the platform only where the deployment declares it (`Project.people`) or the board is the
platform's own; and a comment in the form of the platform's note of somebody's instruction is
believed only when the platform posted it or the card's record holds that instruction. What LIFTS a
hold is unchanged: any person's comment.

**Amended (2026-12-12): what the factory itself writes on a card never moves that cut.** For a card
that never ran, the cut was "the last time its text was written" — and the start check's own writes
are writes of its text (each criterion's kind, what it delivers, what it waits for): a person
commented on a card that had never run, the start check annotated it a moment before the run, and
the run was handed nothing. The cut is now the last time A PERSON wrote the card's text
(`endings._a_person_wrote_its_text`), DECIDED BY WHO WROTE and never by a flag each write would have
to remember to set: `voice.who_wrote` reads the row's `by` — the platform's own names (but for the
two that stand for a person nobody named), its posting identity and any bot's login, the actor of
the paths with no subject, nobody at all. IT IS THE ONE RULE: what settles a needs-action question
(only an edit by a person the record names, `action_sessions.moved_on`) reads the same function;
the two were two lists of names, each knowing names the other did not. A person's edit still moves the cut, and so does a role's edit on a person's confirmed
word, which the record keeps under that person's name. A guard walks every place that writes a
card's text through its door, and every name the platform writes under.

**Amended (2026-12-12): a run is handed what was said since the last thing that read it.** The cut
fell back to the newest ending anywhere in the card's record. A card that had once ended without
delivering and was then run and delivered was read from that old ending for ever after: a later
run (a correction, a reopened acceptance) was handed everything said since it — words a whole run
had already read and acted on. `endings.since_the_last_ending` now answers only while endings
stand; when none does, `since_the_last_run` reads from the NEWEST TRACE ANY RUN LEFT, in the
record's own order (`_a_run_left`): a row a job wrote (a pull request, a merge, a delivery, a
question, a park) or an ending, whoever recorded it. One rule, with no ending picked from further
back. The cut is the last thing a run wrote, not the moment it read the thread: what a person says
while a run is under way, before that run's last write, is handed to no run. The start is on the
record since 2026-12-13 (below); moving the cut to it is not done here.

**Amended (2026-12-13): `picked_up` is decided — a card's start is on its record.** The story of a
card that delivered a document said its start was "not recorded", though its job had run: nothing
recorded a start, and the story inferred one from the first trace a run leaves — a pull request, a
park, a question, a refusal — which a card with no pull request never leaves; a card that had one
was said to start when its pull request opened. `picked_up` is written when a job begins
(`lifecycle/started.py`), once per run, by the worker's activity whichever box runs the card and by
the attended driver. It MOVES NOTHING, like `promised`: no column, no comment, no snapshot to
forget, the state after is the state before — where a running card sits stays the box's progress
marks' to write, and a drag on the vendor's board is still judged against where the platform last
placed the card. Allowed on an open card wherever it is, never on one done or gone. It costs a run
nothing: a start that could not be written is said in the log
(`BEEVERFORGE_CARD_START_UNRECORDED`) and the run goes on. The story reads the start from it, and
from the older traces only on a record that holds none.

## Amended 2026-12-11 — a card's real state is one function, and a needs-action column never strands a card

A card's COLUMN is not its state. "In Needs Action" meant "a job is parked on it" to some doors and
"a job has started it" to others; a card returned by a start check that no longer exists sat there
with no job, and every door refused it for a different false reason. `runtime/card_state.py::of`
says what a card really is, from facts, in this order: a job live on it (running, or parked on what
and for whom — the engine's answer; an engine that could not be asked is `unreadable`, never "no
job"), else its record (merged with its delivery to come, awaiting refinement, ended without
delivering, a question put on it waiting), else not started. Every door that used to read the
column asks it:

- `resume` ("retry") and `product_resume_parked` ("send back to work", with an instruction) on a
  card no job holds write the instruction on the card (`edited`, in the person's name) and ask the
  Tech Lead to queue it through the start doors (`techlead_asks.ask_queue`), and answer with the
  card's state, what was written and the Tech Lead's answer, a refusal included;
- a correction or a waits decision (`correct`, `correct_split`) of a card no job holds is taken;
- the ask to queue takes a card no job holds from a needs-action column (`promoted` was already
  allowed from a park); a card a live job holds is refused with what holds it.

`reordered` is allowed from `waiting_on_a_person`: a card a needs-action column holds with nothing
behind it — no job, no question, no delivery to come — belongs in the backlog, and the act that
finds it moves it there with one comment (`card_state.settle`, the `settled` fact); whether a job
holds it is the engine's to answer, asked by the rows before the door, as for `promoted`
(`card_move` asks it in both directions now). `settle_stranded` does it once for a project's
existing cards and lists the rest with what holds them; it is idempotent.

AMENDED 2026-12-12, after it moved two merged cards (seen on a deployment): merged weeks before the
record existed, sitting under the platform's deploy-failed note, they had no merge row, and a silent
record read as "not started". Before "not started", `of` now asks every fact outside the record
(`_beyond_the_record`): the tracker's own state (`closed`), the platform's own notes on the card in
every version they were written (`after_merge.says_merged`: merged), and the pull request of the
card's branch on the forge (merged: `merged`; open with no job: `unknown`). What these do not
settle — one could not be read — is `unknown`, with what could not be read, never a guess; no door
treats an unknown or closed card as one it may queue or move. `settle_stranded` is a DRY RUN unless
`apply=true`: it lists what it would move and why, and never moves an unknown card. A card read
reads its thread once for its people's comments and its state (#478).

AMENDED 2026-12-18 (#1326): `settle_stranded` with `finish_merged` and `apply` also looks at the work
columns (In progress, In review), for one kind of card only: one whose change MERGED while no job
holds it (a job ended from outside before the merge was seen). The Tech Lead's hourly round asks for
it with `only_work`, so it looks at the work columns alone and moves nothing out of a needs-action column, and `recheck` does the same on demand: a later green run that contains the merge delivers the
card, else one watch is started on the merge commit (one id per merge, so two looks at once start
one), else, where the project declares no deploy and no chain after the merge, the merge is the
delivery and the card goes to Done through its own door. A job on the card, a watch of it that runs
or ended without delivering, a deploy that went red and waits for a green run, and a record, an
engine or a forge that cannot be read leave it alone, with a `BEEVERFORGE_MERGED_CARD_LEFT` line.

What people said on a card since it LAST RAN is its next run's instruction, whether or not it ever
ended: the last ending's cut when it has one (the start door's), else the newest row a job wrote on
its record (a refusal at its start included), else the last write of its text, else everything
(`endings.since_the_last_run`). An instruction written on a card that never ran had reached nothing.

## Amended 2026-12-11 — the record is what the roles read about a card

The board is a view of a window: Done shows the last fourteen days, capped, and a role that read it
could not say for sure what had happened to a card. `lifecycle/story.py` reads a card's record into
the facts a person asks about — started, stopped and why, merged and which pull request, deployed
or not (which run, at which stage), delivered (when, by whom), closed (by whom, why) — and
`story.told` writes every card of a project's record, newest first, bounded (`TOLD_AT_MOST`, the
rest read by number through `product_card_story`). The product owner role's facts carry it as
`record.md`, and the Tech Lead's pack the same; both answer "was #N delivered?" from it, and say
"not recorded" — with where it would be — for what the record does not hold, never "please check".
`story.delivered` counts the cards whose latest move is a delivery, for the board's totals.

**Amended (2026-12-11): what a person shares reaches the card through its door, on their word.**
A person attached the source package a card needed, and the product owner role sent them to a
button the panel no longer has and to "send #134 back from its card page". Two acts of the role,
each staged for the person's yes (`product/shared_files.py`), do it instead. `[[ARQUIVAR: <file> |
<title> | <audience> ; <card>]]` files what they shared into the product's documents — title,
audience, and who shared it, when and in which conversation — and, for a card, cites them on it
through this door: an `edited` transition whose act lists the documents under the card's
`## Material` section and in its front matter (`relevant_docs`), so the start check sees them, the
next run reads where they are, and a card held unchanged is not any more. `[[INSTRUIR: <card>;
<instruction>]]` writes the person's instruction on the card as theirs, through the same `edited`
transition (the section `Instruction for the next attempt`, which the brief carries), and asks the
Tech Lead to queue it (`product_ask_queue`). The person's own yes counts for files they shared and
for a card they asked for; anything nobody here could confirm is refused at once (#667).
The reply to the yes that files says where each document is, and names them for the page: the
`Reply`, its `reply` frame, its transcript row and the turn the history reads back carry `filed:
[{id, name, cards}]` — the document's id as the Documents rows give it, the title the person agreed
to, the cards the filing was cited on (`[]` when none). The frame always carries it, `[]` for a reply
that filed nothing; a clicked yes records the same and returns it with its answer. The document's
row in Documents, and its own read, name it by the title the person agreed to (kept in its
provenance), the ingested title being the fallback; which cards and requirements use it is still
read by the document's own title.
An instruction written on a card is the PERSON'S OWN WORDS (seen live, 2026-12-12: a nine-line
decision reached the card as a header with nothing under it). The act's text is the role's one-line
rendering, so the yes decides what is written: the text the person confirmed, or — when their yes
points at their own message ("as stated in my previous message", `engine.points_at_their_previous_
message`) — that message, read from the conversation's record (`engine.their_previous_message`),
never a model's memory of it; a pointer to a message that is not there writes nothing and says so.
An empty instruction is refused where the act is read, by the executor and by the door, each with
its sentence, and nothing says "I wrote". The reply quotes the first words written. The door's
comment carries the words under who gave them (`voice.instruction_note`), with the person's line
breaks, and it is theirs for every reader: `board.said_by_people` reads it as said by them
(`voice.instruction_said_by`), so the next run is handed it (K7).

**Amended (2026-12-11): a card that delivers documents is delivered into the product's context
repository.** Decided by the product's architect and the operator: design records are product
documents, and they live in the product's context repository. What a card delivers — `code`,
`documents` or `both` — is decided from the card before it starts (`product/delivery.py`,
`delivery_of`) and said on it: the start check writes `delivers:` in its front matter through this
door, an `edited` transition with one comment saying where the documents go and that no pull
request, merge or deploy follows; a card nothing wrote it on is told by its run before any pass.
A card delivers documents when the product keeps its design records in its context repository
(the folder its `product.yaml` declares, `design-records/` by default, is there) and the card asks
for a design record or names one there; with a code change beside it, both; and whatever the card
says itself. A project with no context repository, or whose records are still in the code
repository, delivers every card as code, as before.
(Amended 2026-12-13: whoever WRITES a card is told where the records live, read from that same
folder, and a draft that puts a record elsewhere is written again before a person reads it —
ADR-0054's amendment of the same day. Until then the first draft asked for the code repository's
path and the person was asked twice.)

The builder writes the documents in its workspace's outbox (`.beeverforge-outbox/`, laid out as the
context repository is); the product's material it is lent stays read only, and nothing under the
outbox is ever committed to the code repository. A card of documents only commits nothing, runs no
gate, opens no pull request: the independent review reads the documents against every criterion
(each a reading, K8), with the bounded repair a blocking review earns, and the run hands them back
as `documents_ready`. The job files them on the worker through the Documents door
(`file_documents`, `authoring.file_delivered_documents`): one commit by the factory, citing the
card, only under the records folder or `docs/`, prose only, never the platform's directory; filing
them again files nothing twice. The filing settles the card `delivered` through this door, and its
`Loops("deliver")` tells the requester where to read them (`provenance.delivered_by`, the link of
`delivery.document_link`). No merge wait and no deploy: there is no pull request. A filing that
fails is a park about the run (`environment`): the card is not delivered, the operators are told by
the park's announcement, the documents stay with the job, and `resume` files them again without
running the builder. A card of code and a record: the code goes by its pull request as today, the
record — read by the same review — travels with the job and is filed when that merges. A document
the review did not find meets every criterion is held with the documents kept, and so is one on a
project whose review is off: nothing is filed that nothing read.

THE FOLDER IS THE ONE SWITCH: a project whose product keeps no design records in its context
repository delivers every card as code, a card whose own `delivers:` says otherwise included, so
nothing of this changes a project until its records are moved. A pause or a hold loses nothing the
builder wrote: the run's result carries its outbox, and the job hands it to the next attempt
(`RunJobInput.outbox`), which writes it back before its builder runs and tells the builder it starts
from it — a review that rejected the documents is answered by a run that begins from them. (A box
on another machine is not handed it yet.)

## Amended 2026-12-11 — the door before the lane

- **`refused` is allowed from the BACKLOG**: the door before the lane refuses a card the Tech Lead
  was asked to queue before any job holds it; the card stays where it is, awaiting refinement on
  record, with the refusal's commits (`commits` beside `found_by: start-check`) — so it lifts by
  itself when they move.
- **`reordered` writes one comment for a capability the deployment lacks** — the move that carries
  `cannot_yet` with the card's digest, once per (card, digest): the requester is told plainly that
  the factory cannot do this yet and who was told, and the card holds no queue. Nothing is recorded
  as a refinement.
- **`edited` carries the citation of material filed from the thread** (`ready.file_what_was_pasted`).

## Amended 2026-12-12 — the code half of `records move` is a card, filed through this door

SEEN ON A REAL PROJECT'S DRY RUN: 44 design records, cited by 191 files of the code repository —
88 source files ("see docs/adr/0003-…md §5"), 43 other records, 17 other documents, the README,
AGENTS.md, the pipeline file, and 18 test files, several of which open the record files and assert
on their text. `records move --apply` used to open a pull request in the code repository that
deleted the records and left a pointer: its own tests would have failed, and every reference
dangled.

DECIDED: TAKING RECORDS OUT OF A CODE REPOSITORY IS A CHANGE TO THAT CODE, and the factory changes
code one way — a card of the project, built by the builder, under the project's gates and review.
`records move --apply` files the records into the context repository, as before, then files ONE
card here (`onboarding/records_card.py`), through this door: `filed`, by the Tech Lead
(`tech-lead`), placed in the backlog by the board's own name for it — never the queue: a person
starts it (ADR-0019 §5), and a board on which a new card is born in the pickup column refuses the
move before anything is written (`board.base.intake_held`). The card:

- says it delivers CODE (`delivers: code`, `deliverable: code`) — it names design records and the
  context repository's folder, which would otherwise read as a card that delivers documents — and
  that it waits for nothing, decided by the Tech Lead;
- lists the files to remove, gives the pointer file's words and the manifest's one edit
  (`docs.records: context`), and names every file of the code repository that cites the records
  and stays, grouped: the tests that open a moved file, each with what it opens, as failing until
  adapted; the other tests; source files; documents; configuration *(amended 2026-12-13: a test
  opens a file when its CODE holds the path in a string used as a path — a comment, a docstring, a
  sentence or a web address that names it is a mention, listed apart; a document is never a test)*;
- carries three criteria the gates prove, each with its proof (`proves_with`): the test suite
  passes (the project's suite gate); no file refers to a moved path that no longer exists, and the
  pointer is there (both by a new test the card describes, which the suite gate runs). Its title
  and objective name no records' folder, so the start check reads it as the code card it is.

ONE CARD: its title is the same on every run, and a second run names the open card it finds and
files nothing — and when that card's words are not the card's (the tracker created it, then
failed), writes them whole through this door (`edited`) and places it (`filed`), so a re-run
converges on one whole card. Until it is delivered the project holds its records twice — a known state, which the
dry run calls HALF DONE and names the card that finishes; every pass and the Documents area read
each record once, from the context repository (ADR-0056). The raw pull request is gone: the command
pushes nothing to the code repository.

ONLY RECORDS MOVE, AND NOTHING IS WRITTEN OVER OR FOLLOWED. A numbered prose file of the declared
folder is a record; its index (`README.md`, which the pointer replaces), a template or an unnumbered
note is left where it is, said with why — moved as a record, the index wrote over the context
repository's own and a re-run never saw the move as half done. The write into the context
repository asks again, of the clone it writes into, by the plan's own rule: a record pushed there
after the plan is a conflict, and nothing is committed or filed. A record that is a symbolic link,
and a records folder of the context repository that is one, stop the move by name; the citing scan
never reads through a link.

UNREADABLE IS NOT NONE (amended 2026-12-12). "The folder is the one switch" read a context
repository that could not be read as one that keeps no records folder, so a card asking for a
design record was built as code. A run whose lent material says the repository itself was not read
(`ProductMaterial.repository_unread`, apart from a box that could not open what was read) decides
code only for a card whose delivery does not turn on the folder; a card that says it delivers
documents, asks for a design record or names one in the records folder RAISES `delivery.Undecided`,
and the run holds on it before any agent pass (`environment`), saying why: it is decided once the
repository can be read. The start check, which writes nothing on a card it decides as code, leaves
such a card to the run.

## Amended 2026-12-13 — a new project starts with its records in the context repository

THE GAP. `records move` moves an existing project's design records; the other door, onboarding a
NEW project, still declared them in the code repository: the starter wrote `docs: constraints:
docs/adr/**` into the manifest (`onboarding/starter.py`), and a context repository born by
`project init` had no records folder — which is THE ONE SWITCH of where a card's record is
delivered (`records_dir_in`). A new project therefore began with its records where the decision
says they must not live, its first record card was built as code, and the next `records move` was
the same work again.

DECIDED: DESIGN RECORDS LIVE IN THE CONTEXT REPOSITORY BY DEFAULT.

- **`project init`** writes `docs: records: context` and no records folder when the project has a
  context repository — the one the registry names, or the one this run creates — and seeds that
  repository with `design-records/`. A project with none keeps `docs.constraints: docs/adr/**`, and
  the step's output says so in one line.
- **`onboard`** proposes the same manifest for a repository that declares none, when a context
  repository is declared or about to be created, and its pull request says where the records go.
  The context half proposes the records folder only in that case: a project whose records are
  still in its code repository must not gain the folder, because a record card would then be
  delivered there and split them. A manifest the repository already declares is never edited.
- **A record card** of such a project is delivered by the rule above, unchanged: `delivery_of` with
  the folder present is `documents`, filed into `design-records/` as one commit by the factory, the
  builder told to number it after the last record it was lent. Numbering is the builder's, read
  from the records named in its brief; the filing checks the folder, the prose and the idempotence,
  not the number.
- **`beeverforge records where [project]`** is the read-only list for the projects that existed
  before: in the context repository (how many), in the code repository (how many, and the
  `records move <project>` dry run to read), in both (a move half done: the card that finishes it,
  and no command), none, or could not be read — with why, never as none.

What does not change: an existing project's records stay where its manifest declares them until a
person runs `records move`; a context repository that already exists is not given the folder
unasked.

**Amended (2026-12-24, #1468): a card the forge closed at the merge is delivered, and a refused
settle is on the record.** A pull request's closing word closes the card before the job settles it,
so `delivered` is allowed on a card closed as finished whose delivery the platform never wrote (its
last recorded move is neither `delivered` nor a `closed` made through the platform). A settle the
door refuses on a card that is not already where the ending leaves it writes `move_refused`, with
the event and the reason. It moves nothing, like `picked_up`, and the door is never asked for it.
