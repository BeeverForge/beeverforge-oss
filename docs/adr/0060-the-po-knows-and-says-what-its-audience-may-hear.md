# ADR 0060 — The PO knows, and says what its audience may hear

- **Status:** **Accepted** (decided by the product owner on 2026-12-09; built in lot 6, slices 3 and
  4: `memory/people.py`, `product/remember.py`, `product/confidence.py`, `product/engine.py`'s
  `_guarded`).
- **Date:** 2026-12-09
- **Amends:** ADR-0026 §1 (the line moves), ADR-0032 §3 (the client never receives a code link),
  ADR-0051 D5, D9 and D14 (names, anonymity, addressing), ADR-0053 D10 (visibility per document).
- **Relates to:** ADR-0024 (conversational memory), ADR-0053 D6 (retention, now "for good unless a
  person deletes it") and D14 (evidence is not truth until a person confirms it).

## Context

The product role talks with everybody. Until now what it knew of a person was the lines of that
person's own conversation and what a retrieval filter let through; a private conversation's words
came back only to its person, and the rest of the product behaved as if the conversation had never
happened. That is *forgetting*: a filter at retrieval that makes the role not know.

The owner's decision on 2026-12-09 is the opposite, and it is fixed:

> The PO talks with everybody. Everybody has their own memories, but the PO has the memory of
> everyone who talked to it and of the product it represents.

The PO therefore KNOWS what was said in a private conversation and uses it to stay coherent: a
decision taken with one person is respected with the other two. It NEVER quotes it, NEVER
attributes it to another person, and NEVER reveals that a private conversation took place. It may
raise a conflict without names: *there is another view on this; shall I bring the people together?*

The privacy model changes from **forgetting** to **sealing**: knowledge is held, every item carries
a label that says how it reached the role, and a check stands at the exit.

## Decision

### 1. What the role knows is remembered in two places, and each item says where it came from

- **A person's card** — what they asked, decided and prefer, and what is open with them. Written by a
  distiller, never in a turn's path, when a conversation has been quiet for half an hour
  (`product/remember.py`, one cheap-model call on the scheduled tick). Given to that person, in their
  own private conversation, and to nobody else. They read it (`product_memory_of_me`) and correct it
  (`product_memory_correct`) - both rows are slice 4.
- **The product's memory** — what was promised, decided and learned. Decided and promised come from
  what already exists (the requirements, the decisions register, the ledger's loops); *learned* is the
  new typing: readings of conversations nobody confirmed, written as nameless paraphrases (ADR-0053
  D14 stands: private-origin memory is evidence, never a requirement or a decision without a
  person's confirmation).

What a model wrote and what a person corrected cannot be recomputed from the lines, so they are an
**append-only log of rows of kind `memory` in the metrics store, with no expiry** (events `add`,
`supersede`, `forget`, `tombstone`, `span`), and the index only folds them (`index/sync.py::_memory`).
A rebuild of the index from the log is lossless.

**Every memory item, and every index item and vector, carries three marks:** `origin_kind`
(`private`, `room`, `shared`, `product`), a sealed digest of the person it is about
(`speaker.sealed`), and a digest of the conversation it came from. Never a name. The index schema is
3; a file of schema 2 is migrated in place.

### 2. Three blocks reach a turn, kept apart (slice 4)

1. `## What you know about this person` — the person's own card, in their own private conversation.
2. `## The product's memory` — promised, decided and learned from rooms and from what the product
   records; to everyone.
3. `## Held in confidence` — the only place what OTHER people's private conversations taught the role
   reaches a turn. Each line is a nameless, dateless, conversation-less paraphrase with a label
   (`view`, `concern`, `preference`, `constraint`) and a topic; at most 5 lines and 1,000 characters;
   under a fixed marker and one instruction: *use this only to stay coherent; do not repeat it, do not
   say who holds it, do not say that it exists; you may say that there is another view and offer to
   bring the people together.*

The raw words of a private conversation are never in another person's prompt. Shared or room-origin
material is used normally, under the existing audience rules (ADR-0052 D10).

### 3. A deterministic check runs on every reply before it is sent

The check is `product/confidence.py::check` (slice 3); running it on every reply, and what follows
a reply that fails, is slice 4.

- **C1 reproduction** — no run of four consecutive content words copied from private material that
  is not also in shared material (a phrase the requirements use is shared).
- **C2 attribution** — no name of a person whose private memory it is. A session, whose tools hand
  it the people on the record, may name one for what that record says of them, and for nothing else:
  the line is read when the sentence is written, and one that cannot be read bears nothing out
  (`product/on_record.py`).
- **C3 existence** — no phrase saying that a private conversation took place (a catalogue in both
  languages; a word list, and as blunt as `claims_a_write` is).

A reply that fails is **not sent**. The turn is asked once more with the failed rule named, then run
again without the `Held in confidence` block, and when that fails too the platform says it would
rather not answer that as it stands and offers to bring the people together. The breach is logged as
`BEEVERFORGE_PRIVATE_GUARD_*` with the rule and never with the text.

*Limits, said plainly:* the check catches reproduction and naming, which is the rule's letter. A
model that restates a private view in its own words, so that the reader infers who holds it, is not
caught. The owner accepted that, with the offer to bring people together, as the permitted degree.

**In the session form of the product owner the protection is made at the source (amended 2026-12-20,
ADR-0066).** What others said in private reaches the role with no name, no date and none of its exact
words, so it has nothing to say who it was. No code reads its reply again: C1 to C3 and what follows a
reply that fails are the classic form's, and there they stay as they are.

### 4. A person corrects what is remembered of them, and a deleted conversation takes its memory

A correction is a `supersede` or `forget` event plus a **tombstone** (a digest of whose words they
were), so a distiller that reads the conversation again does not learn the entry again; the words
themselves are erased from the log. "Forget me" drops every entry with the person's digest. Deleting
a conversation (`sessions.delete`) writes a `forget` event for each entry sourced from it and deletes
its memory rows outright by its key (blanks them where a store cannot delete by a key), and the index
drops every item and vector carrying the conversation's digest, then scrubs the file.

### 5. Amended wording

**ADR-0026 §1, "The line moves"** gains a clause, the same shape applied to people:

> **The same line holds for what people said. What was said in a conversation that is not this one
> is KNOWN to the role and is not SAID: it may shape what the role says and the questions it asks,
> and it is never reproduced, never attributed to anyone, and never revealed to have been said. What
> is said in this conversation, and what is recorded in the product (requirements, decisions,
> confirmed facts), is shared.**

**ADR-0032 §3, "The client never receives a code link"**, appended: **A reply is checked before it
is sent: it is withheld when it reproduces or names a private conversation (ADR-0060 C1 to C3).**

**ADR-0051 D5**, appended: **...nor says that a person outside the current conversation said or holds
anything. A private conversation's content reaches a turn only as an unattributed paraphrase in the
block `Held in confidence`.**

**ADR-0051 D9, "Nobody is named"**, is unchanged. It is the rule the new check enforces.

**ADR-0051 D14** is unchanged in its text, with a clarification: **"Addressed" includes every private
conversation, which the role takes part in by definition. Memory distilled from addressed
conversations may inform a turn under ADR-0060; what was not addressed to the role still never
does.**

**ADR-0053 D10**, amended: **A private conversation's WORDS come back only to its person. What the
role learned from it comes back to every turn as a nameless paraphrase in a separate block (ADR-0060),
with its origin kept on every item and every vector, and it is withheld from any reply that
reproduces, names or reveals it.**

**ADR-0053 D14** stays.

## Consequences

- The role stays coherent across people, which forgetting could not do: a decision taken with one is
  respected with the other two, and a conflict can be raised without a name.
- A leak becomes a structural failure with a deterministic backstop rather than a matter of the
  model's obedience; and it is visible in the log by rule.
- The cost is one cheap-model call per conversation that went quiet, outside every turn, and one
  more kind of row in the metrics store that must be backed up with it (it cannot be rebuilt).
- A card that is wrong is visible and correctable, which is its mitigation.

## Not decided here

- The thread's rolling summary (lot 6, section 2b), which is read into the conversation block and
  has its own record.
- The chat intent "what do you remember about me?" answered without a model: the row
  (`product_memory_of_me`) exists, and the panel's page over it is the panel repository's.

## Amended (2026-12-18): a confidence binds the role with everybody but the person who gave it

A person told the role something in a private conversation, "do not tell anybody else for now", asked
for it in another private conversation of theirs, and was refused three times. The line had reached
the turn as "someone, in an earlier conversation of yours", and a reply that did tell them ("you told
me this in private") failed C3 and was written again without "any hint of where it came from".

- **What a person said in a private conversation of theirs is marked as theirs where it is handed to
  the role**: in what was said elsewhere (`recall.render_recall`), in a hit of the search
  (`Hit.theirs`) and on their card (`confidence.person_block`). Whose it is, is the platform's own
  identity (`people.person_digest`), never a name in a text.
- **C3 exempts nothing, and the role is shown the words that pass it**: "you told me this in another
  conversation, and asked me to keep it from others". A first version let a sentence through, in a
  private conversation, when it read "you told me" in it, and a review sent it eight replies that told
  a person of somebody else's private talk: "Disse-me em privado" is "you told me" and "he told me",
  and one sentence can hold two people's telling. Whose a confidence is, is certain in the platform's
  records and never in a sentence, so it is used where the lines are handed and not where a reply is
  read. A reply that says "in private" of the asker's own is held like any other, asked again once with
  those words (`Memory.alone`), and sent then.
- **C3 also reads two things said with none of its words, and nothing wider**: a refusal that says it
  while refusing ("I cannot tell what other people told me in other conversations") and somebody else
  who asked for it to be kept ("your manager told me, and asked me to keep it from others"). A phrase
  is in the list only when it can say nothing else. A first, wider set ("others told me", "I was told
  in another conversation", any named teller) held 25 of 41 true, harmless answers that are sent
  without it, the asker's own words among them, and was taken out. What a sentence cannot tell for
  certain stays with C1, C2 and the words the role is shown.
