# ADR 0047 — A requirement is agreed twice, in the conversation, and never through a pull request

- **Status:** **Accepted** (2026-09-06) — the product owner's decision
- **Date:** 2026-09-06
- **Amends:** ADR-0032 §1, §2 and §4.
- **Related:** ADR-0019 (the product role and the requirements repo), ADR-0026 (what the client
  reads), ADR-0029 (the click), ADR-0044/#33 (the two roles; hole 9).

## Context

ADR-0032 moved the requirement cycle into the channel and kept a pull request as the *writing*
mechanism: the role writes the requirement on a `req/*` branch, opens the review request, merges it
herself, and the file lands on the base as `proposed`. It said, correctly, that merging is not
agreeing — and then paid for the mechanism three times over: a sweep to rescue orphaned `req/*`
branches (§4), a role that *"cannot read her own requirement"* while the branch is open, and a merge
that fails on a protected branch and has to be explained. The product owner asked for the pull
request to leave the product owner's surface (issue #33, 2026-09-02): a person who runs a business
does not review diffs, and a review request nobody reads is ceremony.

On 2026-09-06 he named the half that was still undecided — what the second act is *about*:

> *"Two yeses, of course: the draft of a requirement is one thing, the official ticket after it has
> been written and become an issue is another. The requester has to confirm both, and once it is
> confirmed, the acceptance has to appear in the comments, in the requester's name."*

That is the whole decision. The two objects are different; the same person confirms each; and the
promise has to be visible where the work is picked up, not only in a field of a markdown file.

The map had already retired the same shape: D-2 of the knowledge port made the orphan
`beeverforge-knowledge` branch unnecessary by writing where the reader reads. A requirement written
on a branch, to be merged by the writer, is that branch again.

## Decision

### 1. The first yes writes the document — directly

The role drafts the requirement in the conversation; the **requester** says yes; the file is
committed to the context repository's base branch as `proposed`, and the link goes to the team and
the log — never to the client (ADR-0032 §3, unchanged). No branch, no review request, nothing to
rescue. If the base is protected and the write is refused, the role says so, in the same words
ADR-0032 kept for a merge that failed: the requirement exists and she cannot read it yet.

A yes to the draft creates **no promise**. It records what was asked, in business language, where
the role and the tech-lead read from.

### 2. The second yes is on the ticket, and only it accepts

From a proposed requirement the official ticket is opened on the board (the `file_ticket` gesture,
referencing the requirement). The **requester** confirms *that* — the thing that will be worked —
in the conversation. Only this confirmation moves the requirement `proposed` → `accepted`, with
**who** and **when** in the same commit (ADR-0032 §2, unchanged: an agreement nobody can attribute is
not an agreement, and accepting twice does not rewrite who agreed).

Two confirmations because they are two different questions. *"Is this what you asked for?"* is
answered on the text. *"Do you commit the product to it?"* is answered on the ticket, when the
person can see what will be built. A distracted yes to a draft cannot become a promise.

### 3. The acceptance is visible where the work lives

When the ticket is accepted, the platform posts a comment on it **in the requester's name**: who
accepted, when, and from which conversation — the attribution the ledger already records, written
where whoever picks up the card will read it, the way a review posted "via the user" already names
the person behind the bot. The card carries its own promise; nobody has to open the context
repository to know one exists.

### 4. The subject of both acts is the requester

The person who asked confirms the draft and confirms the ticket. Authorisation stays where #33 put
it: the allowlist decides who may act at all, the conversation decides where the yes may be given.
An admin who did not ask may still accept on the requester's behalf only if the deployment's
configuration says so; the default is the requester.

## Consequences

**Good.** The cycle — propose, write, open, agree — happens in the conversation, in the client's
own language, with two explicit acts by a known person, and no forge surface anywhere in it. The
role can always read what she wrote. The `req/*` branches, the self-merge and the orphan rescue go
away with the mechanism that needed them. The promise is on the card.

**Costs and risks, declared.**
- **A direct write to the base of a client's context repository.** Mitigated by what the
  repository is — created by the platform for exactly this, holding what the platform writes — and
  by what lands: text an authorised person approved, as `proposed`, which promises nothing.
- **Two yeses are more friction than one.** Deliberately: the second is the one that costs money,
  and it is asked when the person can see the ticket.
- **A comment on the tracker in the platform's name.** The tracker shows the bot as the author; the
  attribution is in the text, as it is for reviews. A tracker that cannot comment is told, and the
  acceptance still stands in the requirement — the comment is the visible copy, not the record.

## What is NOT decided here

- The pack-gap threshold (issue #33, decision 2): the number of real tickets that stumble on a fact
  nobody gathered above which a planner is justified — still the product owner's, written before
  the measurement.
- ~~Whether a ticket opened by hand on the board, not from a requirement, can be accepted the same
  way. Today it has no requirement to move; the comment alone would be a promise without a text.~~
  **Decided on #150 (2026-09-16): no.** A card written on the board is technical work, and whoever
  works the board may correct it until pickup. A card the product role opened, from a requirement, a
  request or a defect, is changed only by the product owner through the product role, and the board
  refuses to edit, close or reopen it. To change a requirement card, the product owner changes the
  requirement and the card is realigned to it. A new yes on an edited card would accept a text that
  no requirement holds.

## Amended (2026-12-09, #1012) — recording is the requester's, accepting is an admin's

Conversations ended with nothing recorded: a client who is not on `product.admins` was shown the
buttons and every yes was refused (§4, "the allowlist decides who may act at all"), and nobody was
told when a proposal expired or was set aside. The owner asked for the role to record as the
conversation goes. What changes, and only this:

- **§1, the first yes.** The requester's own yes on the draft they were shown writes the requirement
  as `proposed` whether or not an allowlist names them. The write promises nothing (§1: "a yes to
  the draft creates no promise"), so it needs no allowlist; the executor passes
  `propose(on_own_behalf=True)` and only after `not_theirs` said the proposal is theirs. A guest is
  nobody and cannot. No card is opened and no second yes is staged for a person who cannot give it:
  the reply says it is recorded as `REQ-NNNN`, `proposed`, waiting for the admins to accept.
- **§4, the second yes.** Unchanged for a requester who is an admin (the requester accepts; another
  admin only under `accept_on_behalf`). Added: when the requester cannot accept, an admin may accept
  the requirement. Otherwise it would wait for a yes nobody could give. Acceptance stays an admin's
  act (`accept` still asks `may_act`), and the breakdown that opens the cards runs at that yes.
- **A proposal that lapsed is never lost silently, and never takes over a message.** One that
  expired (two hours) or was set aside by another act is kept for its requester. If their next
  message is a plain assent, or "record it" / "registrar", it is shown again with its own question.
  Any other message is answered as it always was, followed by ONE line saying the proposal lapsed
  and how to bring it back; the line is never repeated. Process memory only; a restart forgets the
  offer, never a recorded requirement.
- **A plain yes** in more of the ways people say it (`that's it`, `exactly`, `ok, pode registar`,
  `yes, record it`) is read by the word list, without a model call.

## Amended 2026-12-09 — §2: who opens the official cards (S3)

The official cards of a confirmed requirement are written by the tech-lead (ADR-0054, as amended),
and a card is never opened for a deliverable that belongs with the requirements. They are opened
at the first yes and the second yes is asked when they exist, as before; a card written with a
criterion a person verifies is first put to the requester, once, before it can start.

## Amended 2026-12-09 — §1: the whole text is one step away, and the message is short

§1 asks the requester to confirm the draft they were shown, and until now "shown" meant the whole
frame in the confirmation message: the title and every criterion. A run of the real model on a
hosted factory measured what that costs. A person wrote Portuguese on a project that records in
English, and the proposal was the English title and nine long criteria after a short Portuguese
lead: about 830 words, in a language the person had not written in. Nobody reads that, and a yes
given to a wall of text is the distracted yes the second confirmation (§2) exists to catch.

The rule that stays: **nothing is recorded that the person could not read, and the yes records
exactly the staged text.** What changes is where the whole text is read:

- **The message is short.** The role's lead, then a compact frame in the PERSON'S language: the
  title, two to four bullets saying what the requirement would mean (`summary`, written by the
  drafter in the language being spoken, at most about 45 words; the first two criteria when a draft
  has none), one line saying the full text has N criteria and, when it differs from the person's
  language, which language it is written in, how to read it all, and "Reply *yes* to record it".
  What the proposal relies on or reverses is told before the question, in the person's language
  and in ONE line: a sentence of its own under a warning for what it contradicts or repeats (a
  header per kind, from the drafter's `gist`), one line naming the requirements it builds on or
  narrows. The record's long explanation of each is in the structured reply and in the whole
  frame: "show it" tells a conflict in full, as it always was.
- **The whole text is one step away.** While a requirement draft is staged, "show it", "show me",
  "mostra", "mostrar tudo", "ver tudo" or "full text" (`language/assent.py::SHOW_IT`, a word list
  like the assent words, no model call) answers with the whole frame as it always was: every
  criterion and the open questions. The proposal stays staged, under the same token.
- **The structured reply always carries it whole.** `Reply.proposal` (and the chat API's `proposal`
  data) holds the title, every criterion, the open questions, the record's language and the
  summary, so a page may show the proposal collapsed and the person may open it.
- **The document stays whole.** What is recorded is the full requirement, as complete as it needs
  to be; only the chat message is short. The document is reachable before the yes, in words and in
  the structured reply, and the yes records exactly that document.
- **The yes is unchanged.** It records the staged draft (`staging.remember`, `confirm`), not the
  summary and not what was displayed. `summary` is never recorded and is not in the proposal's
  token: it explains, and the criteria are what is agreed.

The readers of a staged proposal that have room (`product pending`, `act product_pending`, the
panel's pending rows) still show every criterion, numbered (#305). ADR-0054 D5 is not amended:
a card is still shown whole before its yes.

## Amended 2026-12-09 — §4: the gate gates, and an answered question is no longer open

A real-model run showed two things that could not both be true. A requirement proposed with four
open questions opened a needs-action conversation ("REQ-0001 cannot be accepted until this is
settled"), and an admin then accepted it with all four still open. And when the person answered two
of them, the decision was recorded and the document still listed all four.

- **An answered question leaves the open ones.** A decision taken in the requirement's own gate
  conversation (a staged decision the person confirmed, or the answer for the Tech Lead,
  `tl_answer`) moves the questions it answers from `## Open questions` to `## Answered questions`,
  each with a pointer to the decision register, in the same commit as the register row. WHICH
  questions is said by the model call that composes the answer, by INDEX into the numbered open
  questions, never by comparing words; an index that names nothing settles nothing, and a model
  that cannot be asked records the decision and leaves the questions open, in the log
  (`BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED`). The questions the conversation keeps are the ones
  still open: when none is left the session is settled with the closing line ("All questions on
  REQ-0001 are settled; it can be accepted."); while some are, the PO says the next one, alone, in
  the person's language, with a count of the rest.
- **The gate gates.** While a requirement has open questions in an unsettled gate conversation,
  `accept` refuses with a typed refusal (`questions_open`, HTTP 409), in the person's language,
  naming the count and pointing at the conversation (`data.thread`): "REQ-0001 still has 2 open
  questions; settle them in Needs action first." The chat's second yes meets the same refusal.
- **An admin may force it.** `product_accept` takes `force`. The acceptance goes through, the
  decision register says it was accepted with N questions still open, and the conversation is
  settled as "accepted with questions open". The questions are not pretended answered.
- **The page knows before the click.** `product_requirement` carries `can_accept`, `why_not` (the
  refusal's own sentence; `why` is the requirement's own promise) and `gate_thread`, and `answered_questions` beside `questions`.
- **What does not change.** A requirement with open questions and no gate conversation (its
  conversation could not be opened, or was settled) is not held: the questions stay in the
  document, and the gate is the conversation.

## Amended 2026-12-13 — an answer closes its question wherever it is given, and no agreement is offered that would be refused

On a sandbox project a person answered the three open questions of a requirement in its own
conversation. The answers were recorded as a decision and the questions stayed open; the agreement
was then staged for their yes, and the yes was refused for the same three questions. Only the same
answers, typed again in the needs-action conversation, closed them.

- **What is open is the document's.** A decision on a requirement that still has open questions is
  asked which of them it answers, whichever conversation it is taken in and whichever door records
  it: a confirmed decision, the `product_record_decision` row, an answer written on a card
  (`action_sessions.settles_of`). The needs-action conversation, when there is one, follows: it
  lists what is left, or is settled. This replaces "a decision taken in the requirement's own gate
  conversation" above.
- **What would refuse the yes is asked before the question.** `ProductModule.acceptance_refused` is
  the rule `accept` applies (the questions open, and §4's requester), asked by the conversation
  before it stages an agreement: when the person says the requirement is agreed, and right after the
  first yes, which used to stage the second over the questions it had just written. The person reads
  each question still open, and answers them right there (`voice.questions_before_agreeing`).

## Amended (2026-12-20) — acceptance is a record the core keeps, and the file shows it

Acceptance was a line of the requirement's Markdown file (`- **Status:** accepted`), so whether the
factory defended a requirement depended on every writer of that text never opening a line that
looked like the document's own. The core now keeps the record, and the corpus reads the
requirement's status from it:

- **The record.** One row of kind `requirement_accepted` in the deployment's metrics store, keyed by
  the product: the requirement, the revision of its file that was accepted (the SHA-256 of its
  text), who accepted it and when. The store is append-only, so the acceptance survives a later
  drop or supersession; the newest row for a requirement is its status.
- **Both halves together.** Accepting writes the record and the file's status line in one act. If
  the file cannot be written, no record is written (or the sentence says the file was written and
  the record was not). A drop and a supersession record their status the same way, so a promise
  taken back or replaced is read from the record too.
- **The file is never trusted on its own.** A file whose status line disagrees with the record is
  reported (`status-disagrees-with-record`), and the record decides. A file that says `accepted`
  with no record reads as `proposed` and is reported; editing a status line by hand in Git cannot
  make a promise, take one back, or replace one.
- **The upgrade.** The first corpus read of a product whose store has no migration marker carries
  every existing accepted file — and every superseded file stamped `(was accepted)` — into a
  record, using the file's `Asked by` and `Date` and the revision of its text. A file that cannot
  be read or has no readable status keeps no record and stays reported as before. The marker
  closes the migration, once per product.
- **A change that goes out for review** (the base refused the direct commit) is kept as a row that
  waits for the file: it takes effect on the first corpus read that finds the proposed file in the
  base, unchanged, and is dropped from consideration if a newer record was written meanwhile.
- **A deployment with no metrics store that can be read back** (the null sink, or the in-memory
  one) keeps reading the file's status line as
  it always did: an installation that upgrades behaves as today until a store is configured.
- **What a front end reads.** The requirement carries `accepted_by`, `accepted_on` and
  `accepted_revision` from the record; the existing requirement reads do not yet forward them.
  Prose edits to a requirement in Git stay ordinary history; accepting, dropping or superseding it
  goes through the product role or its actions.

ADR-0032 §2's rule is unchanged: accepting twice does not rewrite who agreed, and an agreement
nobody can attribute is not one.

