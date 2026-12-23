# ADR 0025 — Delivery closes with the client, not with the board

- **Status:** **Accepted** (implemented 2026-07-29)
- **Date:** 2026-07-29
- **Related:** ADR-0021 (closed by observation), ADR-0024 (conversational memory), ADR-0019 (the
  product role).

## Context

The product owner, 2026-07-29: *"looking at best practice, and at the robustness we need for the
agents to literally replace a PO/BA/PM and the tech lead — are we meeting it in full?"*

The honest answer was **no**, and the audit separated polish from what is **role-defining**. Three
things were role-defining; this ADR resolves the first and writes down the other two.

### The hole: "done" meant the board agreed with itself

`delivered()` closed the loop when **the board's issues closed**, announced, and moved on. That is
the factory agreeing with itself. It says nothing about the person who asked having received what
they wanted — and a PO whose definition of done is *"the tickets closed"* is exactly the PO nobody
wants. Selling role replacement and shipping that habit would be selling the worst of the role.

## Decision

### 1. The announcement OPENS an acceptance loop; only the client's answer closes it

A new ledger `kind`: `ACCEPTANCE`. The delivery loop still closes (so nothing is announced twice),
and alongside it the acceptance loop is born, which closes only on `worked` or `did-not-work` **in
the person's own words**. It is ADR-0021's rule — closed by observation, never by self-report —
applied where it is worth most: here the observation is the client speaking.

### 2. Silence is never acceptance

Chased **once**, after 72h (longer than an ordinary question: the person has to go and *use* the
thing before they can answer honestly), and **never closed by time**. An open acceptance loop is the
honest record of a delivery nobody confirmed, and it should stay visible.

Closing by time would turn *"nobody answered"* into *"the client accepted"* — the most expensive lie
this system could tell, because it is the one that props up a false success report.

### 3. The verdict fails to the safe side

`acceptance_verdict` reads negation **first** and requires a **short** answer in both directions:

- *"it worked but it still hangs"* → `did-not-work` (contains a positive word; a positive-first
  order would read a complaint as success);
- *"I am not sure this works well for our case because…"* → `""` (a long sentence is not a verdict);
- ambiguous → `""`, and the message continues into the normal conversation.

A loop closed by a guess is a claim of success made in the client's name.

### 4. Order in the conversation: a pending draft beats acceptance

A staged proposal is a question that has just been asked. If acceptance ran first, every confirming
*"yes"* would be swallowed — and the person would believe they had confirmed something that was
never written.

## What came with it (same pass)

- **The silence died.** An exception in the handler returned `None` — the person wrote to their own
  PO and got nothing back, indistinguishable from being ignored and invisible until they complained.
  It now answers honestly (its own sentence, **different** from "I cannot see the requirements",
  which is a different diagnosis) and logs `BEEVERFORGE_PRODUCT_MUTE`, alarming on **one**
  occurrence: a client with no answer is not transient.
- **Retention and deletion.** A 180-day TTL **only** on conversation rows (`kind="message"`), via an
  `expires_at` attribute. The same table holds the agents' operational memory, which **never**
  expires — a TTL does not touch an item without the attribute, which makes this surgical rather
  than blind. Plus `beeverforge project forget-conversations <project>`, because deletion is an
  obligation, not a feature.
  - A trap on record: the writer converts numbers to strings, and DynamoDB **silently ignores** a
    non-numeric TTL attribute. That would be configured retention that never deletes — a test pins
    it.
- **Recall evaluation.** 20+ hand-written cases (`tests/test_memory_recall_eval.py`). It measures the
  **retrievable** half: does the material that answers the question reach the prompt? It does not
  measure the model's judgement — saying so matters, because a suite that pretended to would be the
  dangerous artefact.

## Addendum, 2026-07-29 — the receipt, and a method error of mine

The first real conversation after the deploy: the product owner sent *"organise our backlog"* and
saw nothing. Telemetry shows **everything worked** — received 14:33, answered 14:36:03, posted with
no error, US$0.53, 21 turns, `expires_at` written as a number. It even refused to prioritise because
no requirements were written down, which is the designed behaviour.

**The defect was 2min38s of silence.** From outside, "thinking", "ignored you" and "crashed" are the
same experience. Slack's typing indicator expires in ~5s, so it is useless for a two-minute answer —
the fix is a sentence, sent **before** any work, at zero token cost. It applies to every slow path
(conversation, drafting, triage, requirement breakdown, survey) and **not** to the instant ones: a
"let me look" followed immediately by the answer is noise, and a channel that cries wolf is a
channel people mute.

The receipt does **not** go into layer 0. That layer stores what was *said*; a receipt carries no
information for auditing or for recall, and storing it would inject it into every future prompt,
teaching the agent to repeat it.

Alongside: `wall_s` on the meter. I had the cost; **how long the person waited** I had to infer from
timestamps — and a number you reconstruct is a number nobody looks at.

### The method error, recorded because it is the most repeated one

I "fixed" the receipt's ordering three times by reading the file and convincing myself it was right —
`grep -n` and `inspect.getsourcelines` showed `_on_it()` before the model call. The behaviour said
otherwise. Only a line-execution trace settled it, and the final fix was to move the receipt to
**before all the work**, verified by the observed order of events.

**Reading the code is a hypothesis; running it is the evidence.** Every time the two disagree in this
repository, the code was right and the reading was wrong — and the test that counts is the one that
observes, not the one that inspects.

## What is left pending, and why

These are **incremental** — large, useful, and none of them blocks talking to the agent today.

### 5. Forecasting: *"when will it be ready?"*

**State:** does not exist. It does not answer the question every client asks.

**What we already have:** telemetry records `wall_s` per ticket, the final `state` and the cost.
Throughput and cycle time are derivable from what is stored — **nobody computes them**.

**Proposed shape:** a percentile (p50/p85) of cycle time over the last N completed tickets, presented
as a range and never as a single date — *"items this size usually take 2 to 5 days"*. With the number
of items ahead in the queue, that becomes a queue forecast.

**The rule that may not be broken:** never promise a date. A PO who gives a date with no basis is
worse than one who says *"I do not know yet"*, and this whole platform is built on not asserting what
it cannot support.

### 6. Value, dependencies and factual conflict

- **Ordering by value.** Today it orders *"by business value"* with no value model — no deadline, no
  cost of delay, no target. It is well-formatted LLM opinion. A PO defends the order with numbers, so
  it needs business input (what waiting costs) that nobody captures today.
- **Dependencies between items.** Nothing models *"42 blocks 51"*. A PM without a dependency graph
  does not manage, they hope. Probably a field on the ticket plus a read on the board.
- **Factual conflict** (ADR-0024, step 4). `note_fact` refuses when the term already exists —
  *"ignore"*, fixed, one of four possible verdicts. A client who changes ERP does not correct their
  own fact. The fix is to show both and **ask which one holds**, with *"keep both"* among the
  options — the human reconciles, as everywhere else in the factory.
- **Code health over time (tech lead).** The reviewer judges *one diff*; nobody watches the trend —
  hotspots, recurring debt, the same module breaking. A TL who cannot see a trend only fights fires.

## Consequences

**Good.** "Delivered" starts meaning what the word means to whoever asked. Unconfirmed deliveries
stay visible instead of being counted as successes — which is uncomfortable on purpose, and is the
difference between a report and the truth.

**Costs and risks, declared.**
- **One more question per delivery.** Mitigated by chasing only once, with an explicit way out.
- **The verdict reader is lexical, not semantic.** It errs towards "not accepted", which costs one
  extra question; erring the other way would cost a falsely accepted delivery. If it errs too often
  in practice, the path is for the agent to ask back — not to loosen the lexicon.
- **Acceptance loops accumulate** if nobody answers. That is information, not litter: they are
  exactly the deliveries nobody confirmed. If the list grows, the problem belongs to the process, and
  the panel should show it.


## Amended 2026-12-09 (lot 6, persistence) - product conversations are kept until a person deletes them

The 180-day TTL above no longer applies to the product role's conversations. **A product
conversation (`kind="message"`) is kept until a person deletes it, or until the operator's own bound
says otherwise:** `BEEVERFORGE_CONVERSATION_RETENTION_DAYS` (a positive whole number of days; unset,
or anything else, is for good - a value that is refused is said in the log and read as for good,
never as a short period). The rows carry no `expires_at` by default; `transcript.retention_days()` is
the one place the bound is read, and the recall index, the product index and the search record forget
on it and on nothing else.

- **Why.** The role's memory of a person is worth what it has gathered; a memory that forgets on a
  date is the amnesiac the module's own docstring warns about. The honest controls are the person's
  deletion (`sessions.delete`, which now erases a conversation from the metrics store, the product
  index with every kind it holds, the recall index and the search record, and scrubs what it frees)
  and a stated backup age.
- **Only conversation rows change.** Invitations, staged suggestions, `person` events, previews and
  every other row keep their `expires_at` and the six-hourly purge.
- **The upgrade.** Rows written under the old rule carry an `expires_at`; `transcript.keep_forever()`
  takes it off, idempotently, at the head of every purge, so the first purge after the upgrade deletes
  none of them. Rows already purged cannot come back.
- **What the deletion promises.** A deleted conversation can still exist in a backup, for as long as
  `BEEVERFORGE_BACKUP_KEEP_DAYS` (30 by default); the daily backup is written only where the operator
  named a directory (`BEEVERFORGE_BACKUP_DIR`).
- **Not changed.** The distillate stays in the context repository, and a deployment whose store has
  its own TTL (the DynamoDB add-on) removes it from conversation rows there by its own means.

## Amended (2026-12-11): a "yes" closes the acceptance only when the acceptance was what was last asked

An acceptance was open for a person (did the delivery of a requirement work?). Later the role asked
them another question — whether a card should come off the queue — and they said "yes". The bare
assent was read deterministically as the verdict of the newest open acceptance, before the role saw
the message, and the delivery was RECORDED as accepted; the role then apologised in words while the
record said otherwise.

- **One conversation has one "what was last asked here"** (`product/last_asked.py`): the newest line
  the role or the platform said in it before the message, which now records what it asked — the
  platform's "did it work?" (and its reminder, and a release's question) as `acceptance:<subject>`,
  a staged act by its buttons, a card's held question, or nothing the platform settles.
- **A bare yes or no settles an acceptance only when that line asked it** — the one it asked, not
  the newest. A reply that says how it went in its own words ("funcionou", "still broken") or names
  the requirement settles what it names whatever was asked last. Otherwise the message goes to the
  role, the acceptance stays open, and its judge is not run.
- **What a mistaken settle did can be undone.** `followup.reopen_acceptance` opens a new acceptance
  loop with the closed one's context and the close it undoes (`reopened_from`, `reopened_outcome`);
  the ledger stays append-only. The role has the act `[[REABRIR_ACEITE: REQ-NNNN]]` (performed at
  once: it only asks again, under its reply), and the operators the row `reopen_acceptance`
  (idempotent; says what it did). A release is never reopened: its verdict went through the card's
  door.
- **When the record cannot say** (no line of the role's here, a line written before this, a store
  that cannot be read) the settlers keep the order they had.

## Amended (2026-12-18): a message that is not about the delivery settles nothing, and a closing names what it closed

Rehearsed on a large board, the rule above let three messages close deliveries they did not speak of.
"Split REQ-17 into cards, it is not to be built yet" and "card #76 still follows REQ-24, move it to
REQ-25", each the first message of a new conversation, closed another delivery as not working, and a
defect nobody had asked for was filed. In a room, "yes, do what she asked" closed one as working. No
model had read any of them: a short message with one word of either list was the verdict, and a
conversation where nothing had been asked of the person kept the old order, the newest delivery of
the product.

- **Nothing asked of them here is not "the record cannot say".** A record that was read and holds no
  line that asked this person anything settles no delivery on a yes or a no
  (`last_asked.Reader.nothing_asked`). An unreadable store, and a line
  written before lines said what they asked, keep the order they had. No other settler changes.
- **Which delivery first, then whether the message is about it, then the verdict.** Before the word
  list and before any model, a message that names a requirement or a card the delivery is not about,
  that orders something else, or that asks a question without answering first, is kept away from it
  (`followup.about_something_else`). Each can only leave the question open, to be asked again.
- **A word in passing is no verdict.** The lists decide for a verdict in the person's own words, a no
  that stands on its own, a yes with nothing beside it but how the thing works, and a message that is
  nothing but the verdict (`followup.answers_on_its_face`). The judge reads the rest.
- **The judge is told the delivery its verdict settles**, with its title and cards, not the newest
  one open, and may answer that the message is about something else.
- **Where the question was not the last thing asked, a verdict word settles nothing on its own.** "A
  reunião funcionou bem, obrigado" and "the client says it worked, I have not checked" closed the
  newest delivery for a person nobody had asked. Such a message settles a delivery only when it names
  it, by its requirement or a card of it, and says nothing but how it went
  (`followup.says_only_how_it_went`); every other one goes to the role, and the delivery stays open,
  to be asked again. This replaces "a reply that says how it went in its own words settles whatever
  was asked last", above. Where the question was the last thing asked, nothing changes.
- **A reply that closes a delivery names it**, with one waiting as much as with two.
