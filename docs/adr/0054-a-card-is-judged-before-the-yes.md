# ADR 0054 — A card the product role opens is drafted, judged against a rubric, and shown whole before the yes

- **Status:** Accepted (implemented with #383)
- **Date:** 2026-09-28
- **Relates to:** ADR-0001 D-8 (the spec-quality gate: a deterministic filter first, then an
  optional model judge. **This record implements that judge where the card is written**, not at
  pickup. The `TODO(next)` at `machine.py` `_spec_gate` stays, because pickup still reads cards a
  person wrote on the board), ADR-0006 (a bounded review → repair loop, one repair, reacting to the
  decision rather than the score, which D4 reuses), ADR-0019 §9 (a ticket the product role authors
  is judged at authoring time, in the conversation, never implemented until now), ADR-0028 (a yes is
  read, so the yes must be to what is written, D5), ADR-0051 D8 (no model under the product's
  semaphore, D6). Issues: #383.

## Context

The card is the only thing the coding agent reads. On v0.4.1 a person reported a layout defect with
a screenshot. The product role read the image, found the earlier card about the same page, restated
the defect precisely and proposed a title. The person said *"pode criar um card novo e siga para a
correção"* and confirmed the title. The card that landed had that sentence as its whole body and its
title cut at 80 characters. Triage then flagged it as having nothing that says when it is done.

Four causes, each in the code:

- The ticket gesture wrote the **current message** as the body (`engine.py`, `described = text`).
  In a real conversation the description comes first and the gesture last.
- The confirmation showed the **title alone**, so the person approved one thing and the board got
  another.
- The title was sliced blind, twice (`[:80]`).
- `ticket_body` wrote no objective and no criteria, so **every card the role opened was refused by
  the pickup gate** until somebody ran `refine`.

The fix direction in #383 (restate, confirm what is written, tell the bound, never file the gesture)
is necessary, but not sufficient on its own. A restatement is still one model's first draft, and
nothing checks it before a person is asked to approve it. The platform's other judged artefacts all
run a bounded judge loop: the code review → repair, and the evaluation battery's judge. The
product's most consequential write had none.

## Decision

**D1. The card is drafted from the conversation, never from the message that asked for it.** The
engine keeps this conversation's transcript and the typed intake on the exchange. It keeps only this
conversation: what memory recalls from other conversations never reaches a card. The role drafts the
card as JSON from the transcript, its own reply and the triggering message: title, objective,
description, done when, out of scope, related cards, and the person's own words as a quote. The
triggering message is kept as the source, never as the body.

**D2. A deterministic floor runs first, and no rubric can switch it off.** It checks:

- a title of at most `TITLE_LIMIT` (80) characters, never cut;
- a description that is not the request to open a card;
- at least one statement that says when the work is done;
- a quote that was really said in the conversation;
- the **pickup gate's own verdict** (`spec_verdict`) on the rendered body.

A draft that fails the floor is redrafted with the floor's problems, and the judge is not spent on
it.

**D3. A judge scores, and the code decides.** The judge sees the rubric, the conversation and the
card, and nothing else: it stands in an empty directory. It returns one level per criterion, the
evidence for each, any critical failure, its findings, and the one question to ask the person when
something the card needs was never said. The average, the per-criterion floor and the verdict are
computed in code. A partial scoring is no scoring: a missing criterion is never read as a default
level. The judge runs on the **reviewer** axis, so a deployment can give it a different engine from
the product role: a judge on its author's model shares its author's blind spots.

**D4. One draft, one redraft, then a question.** The redraft receives the floor's problems or the
judge's findings. If the second attempt also fails, nothing is staged, and the role asks the person
the judge's question (or the draft's own). A third attempt at the same conversation is a loop: what
is missing then is information only the person has.

**D5. The confirmation shows the whole card, and the yes writes that card.** The staged entry keeps
the rendered card, and the yes files it as it was shown. It is never re-rendered at confirmation,
when a template changed in between would write a body nobody read. The lines above it (who asked,
where, the card's kind that `correct_card` reads) stay the code's.

**D6. No model runs under the semaphore.** Drafting and judging happen before staging, and the
write at the yes is the same checked write as before.

**D7. The bar is the product's, and it lives in the context repository.** The template and the rubric
ship in `org_defaults/cards/`. A product replaces either by committing `cards/template.md` or
`cards/rubric.yaml` to `product.docs_repo`. A card is product guidance: a product of several source
repositories has one context repository, and that is where the role already reads and writes
requirements. A code repository's `.beeverforge/` stays technical (profiles, gates).

*Amended 2026-09-30 (#429): the shipped layouts were Portuguese only, and an English conversation
got a Portuguese card — the drafter writes in the layout's language. A layout now ships per
language (`template.md` in the default language, English; `template.pt-BR.md` beside it), chosen
by the conversation's language; a product may commit `cards/template.<language>.md` too, and its
own layout still wins over a shipped one. The drafter is told the language by name and the floor
refuses a card clearly written in another. The section a correction rewrites is an identity read
under every name it has (`module._ALSO_CALLED`), so a card in either language can be corrected.*

- A template is measured before it is used: rendered with a sample card, it must keep every field,
  pass the pickup gate, and keep the section a correction rewrites.
- A file that cannot be used is refused by name in the log, and the shipped one is used.

*Amended 2026-12-25 (#1336): neither file is read any more. The shipped layouts and
`org_defaults/cards/` are gone (#1529): a session writes a card in named parts, one shape for every
product, and a `cards/template.md` or `cards/rubric.yaml` in a context repository is read by
nothing.*

**D8. Every verdict is a log line that recomputes it.** `BEEVERFORGE_CARD_JUDGED` carries the rubric
id, version and source, the attempt, the scores and the verdict. A floor refusal carries its
problems. The judge's calls are metered as `product_card_judge`, and the draft's as
`product_card_draft`.

## Consequences

- A card the role opens now passes the pickup gate by construction, and triage no longer flags it.
- A card request costs two to four model calls instead of none: one or two drafts, one or two
  judgements. The person waits through them after the receipt.
- An unjudged card (no judging harness, or an answer that could not be read) is still shown, with a
  line saying it was not reviewed. The person is then the only reader, and is told so. This is the
  cheap direction: the floor still ran, and nothing is written without the yes.
- Card bodies are pt-BR, as `ticket_body` has always been. The day the writers follow the project's
  language, the shipped template becomes one per language.

## Not decided here

- ~~**The defect path** (`[[DEFEITO]]`) still stages the person's message as its restatement.~~
  *Decided 2026-09-29 (#392, in #390): measured live, a report read as a broken promise reached the
  board as the person's own words, titled "…nao estao responsivos se minimiz". A defect now runs the
  same loop: drafted from the conversation, the same floor and rubric, the whole card before the
  yes, the held question. Its layout is `defect-template.md` (its description under "What is happening" —
  "O que está acontecendo" in pt-BR — the section a correction rewrites), and the promise it breaks stays the code's.
  The same day the rule became ONE DOOR FOR EVERY CARD: the cards a requirement is broken into
  (`_file_one`) are checked by the floor and the judge against the requirement, redrafted once,
  and not filed when still blocked — no person is in that loop to ask. A guard fails on any
  `create_ticket` in the product module outside the three checked writers.*
- **Calibration against people.** The log lines are the record. Measuring agreement between the
  judge's verdicts and what people later corrected or closed is the next step. A golden set and a
  runner of their own belong with the evaluation battery (ADR-0051), not with the runtime.
- **Ensemble judging and weighted criteria.** Both wait until verdict data shows they would change a
  decision.

## Amendment, 2026-11-30 — a break-down's card over the title bound (#476)

A requirement's break-down lost a card whose generated title was over `TITLE_LIMIT`: the
decomposition prompt never stated the bound, so a front spent its only redraft on its length, and a
front with no draft within the bound was refused as "did not pass the automatic review", named by a
blind `[:80]` cut of the very title that was too long. The decomposition is now told the bound, read
from `cards.TITLE_LIMIT`. When the last draft's floor still says the title is too long, `vet_issue`'s
refusal carries that cause (a `Problem` of kind `title_too_long`, its text unchanged), and the
break-down's report names the front by that draft's whole title, with its length and the limit, and
says to ask for the break-down again. The bound stays a floor check, never a cut, and no third draft
is added: the held front's sentence names both fronts whole too.

## Amended 2026-12-09 — D2: the floor also asks whether the card can start (card readiness, S1)

**D2.** The floor of a requirement's card also refuses a card with a criterion that mentions another
card without declaring it (`depends_on`; withdrawn by the amendment of 2026-12-10), one that cites
material the builder cannot open (a table or
section "of" a document, an attachment, "as written in" — with no quote on the card and no path in the
code repository), one whose deliverable is a business document or a decision (not code), and one with
a criterion no check of the project can execute, unless it is marked for a person to verify
(`manual-verify`) **and** the product owner accepted that. All of it is deterministic and pure
(`product/readiness.py`), and where the project's gates or the board are not known the check that
needs them says nothing.

**The same function runs when the card is about to start** (`_do_preflight`, before the sizer). There
it blocks only these deterministic problems — never a judge-only finding, which warns and does not
hold a queue — and a card that cannot start is returned `SKIPPED` with one plain sentence on the
card, so the floor is free and the next card starts.

**The card carries it.** `IssueDraft` gains `deliverable: code | document | decision` (default
`code`), `proves_with` (one entry per acceptance criterion: `gate:<name>`, `new test: <path>` or
`manual-verify`) and `depends_on`; all default to empty, so a draft written before them still parses
and its body is the one it always was. They are written to the card's front matter, which the
pre-flight reads back. The rubric gains a criterion, "each criterion names the check that proves it"
(`names_its_check`, rubric version 1.1.0).

**`manual-verify` is accepted once per card, by a person, before the card may start.**
`readiness.accept_manual_verify` writes the accepting person into the card's front matter; nothing
else starts the card. Who asks the person, and in which conversation, is the chat surface's and is
not part of this slice.

**D1/D3 (who writes the card) are not changed here.** The proposed wording — "the author is the
product role (a person's request or defect) or the tech-lead (a requirement's cards); the judge is
never the author's axis" — belongs to the slice that moves the author.

## Amended 2026-12-09 — dependencies are data, and the split is corrected on the cards (S2)

A card's `depends_on` is written from `builds_on` once the base card is filed, the pickup reads the
cards a legacy card's criteria name (withdrawn by the amendment of 2026-12-10: a mention is not a
wait), and `correct_split` lets the split of a requirement's cards (the
criteria each carries, how each is verified, what each waits for) be corrected on the cards with the
requirement untouched, refusing to drop a criterion that no other card of the requirement carries.

## Amended 2026-12-09 — D1/D3: who writes a requirement's cards (the Tech Lead; flow v2 lot 3, S3)

**D1/D3.** The author is the product role (a person's own request or defect, in a conversation) or
the tech-lead (the cards of a confirmed requirement's breakdown). The judge is never the author's
axis: it stays on the reviewer's, so the judge is not the author whichever of the two writes. The
floor of D2 and the judge of D3 are the same for both.

**What changed in the code.** `ProductModule.file_issues` drafts a requirement's cards with the
tech-lead's harness (`build_asker(role="techlead")`, or the `techlead_agent` a module is handed) and
its own instructions, `org_defaults/roles/techlead_cards.md`; the product role's `product.md` loses
the breakdown. The redraft of a card the floor refuses is the author's too. A card's Objective stays
in the language of the people who asked for the work; its criteria are technical. A person's own
card (`file_ticket`, `file_defect`) is unchanged: it stays with the product role.

**Rollback.** `cards.author: techlead | product` per project, default `techlead`. With `product`
the breakdown is the product role's, with the instructions it always had
(`role.PRODUCT_BREAKDOWN_AS_IT_WAS`).

**The floor knows what the project can prove.** `_vetter` hands `cards.vet_issue` the project's
blocking gates and the board, so readiness check (c) and the undeclared-reference check apply when
the card is written, not only when it starts (the undeclared-reference check is withdrawn by the
amendment of 2026-12-10). Gates that were not read are unknown, never "none".

**A deliverable that is not code is not a card.** A front whose `deliverable` is `document` or
`decision` is not created on the board: the product role is handed it as a requirement draft, which
the person confirms and `propose` records with the requirements.

**`manual-verify` is asked once per card.** A card written with a criterion a person verifies makes
the requester answer, in the conversation, "this will be verified by a person; start anyway?". Their
yes is written into the card (`readiness.accept_manual_verify`, through the tracker's edit); the card
never starts without it.

*Amended 2026-12-12 (review of #1085).* Every breakdown asks, not only the first yes. A breakdown a
conversation started, and an acceptance's second act, put the question to the requester that
conversation names, there, when the breakdown ends (`confirm.asked_after_a_breakdown`). A breakdown
no conversation started (the catalogue's row, from the panel or the command line), or one whose
requester is not known, can ask nobody: its reply names each such card and says it stays held until
the acceptance is written on the card. The question is the requester's alone for a no as for a yes:
an admin's no does not drop it.

**Documents.** At the first yes, the attachments the draft cites are filed into the product's
documents (`from-chat/`, internal by default) by the function the catalogue's row uses, without
asking an admin, and the person is told the path. The breakdown is handed the text, so a card
carries the part it needs, quoted. A product that starts before its code files them at that yes
too (amended 2026-12-12); the breakdown that runs later, when the code arrives, is not handed
their text, and they are among the product's documents by then.

**Not built here.** The first yes still opens the cards in the same request. Moving the breakdown to
a queue (the acceptance staged when the cards exist) needs the workflow to open cards of a
`proposed` requirement and to stage the second yes from the worker; the author changed without
changing when.

## Amended 2026-12-10 — what a card waits for is a decision, never a mention (#1025)

**This corrects two earlier amendments of this ADR.** D2 (S1) made the floor and the start check
refuse a card whose criterion names a card it does not declare (`undeclared_reference`), and S2
made the pickup hold a card that declares nothing on the cards its criteria name. Both INFERRED a
structured fact — card A needs card B delivered first — from free text, and used the guess as a
hard gate: a criterion that said "the decision tables are NOT delivered by this card; they belong
to #146" held the card behind #146; a title that named "the #30 inbox" showed the card waiting for
#30; a card was returned at its start for "a criterion names #65 without waiting on it"; and nobody
could say no, because nothing had been decided. A mention means many things — belongs to, see
also, unlike, supersedes, a feature's nickname, another tracker's number — in any language, so the
defect was not a wrong pattern: a guess was treated as a decision.

**One source of truth.** What a card waits for is its `depends_on`. No door — the pickup, the scan,
a start by name, the ask to queue or reorder, readiness at writing and at start, the board's
`waits_for` — holds, returns, blocks or reorders a card because a text names another card. The
`undeclared_reference` kind is gone from readiness, and the readers of `runtime/waits.py` read the
decision only.

**Three states, on the card, in every tracker.** No `depends_on` key is "not decided";
`depends_on: []` (or `none`) is "decided: nothing", a lasting answer no read or poll undoes; a ref or
a list is "decided: these". Beside it the fence says who decided (`depends_on_decided_by`:
`tech-lead`, `product-owner` or the person), when (`depends_on_decided_at`) and the sentence it
relied on (`depends_on_because`). Every tracker reads it back through `parse_ticket_body`.

**Somebody accountable decides, once, and it is written down.** The cards the Tech Lead writes are
decided when written: the breakdown files every card decided (the writer is told to decide for every
card a card's text names, and `[]` is an answer), and a split's children carry the parent's waits
and the split's order as the Tech Lead's decision. A card nobody decided for whose text names cards
OPEN on its board is decided when it reaches the queue: the sizing call the pre-flight already makes
is asked, per named open card, "must that card be delivered before this one can be done and
proven?", with the sentence it relies on (`sizer.md`, `waits` in the verdict). The answer is written
on the card through its door (`edited`) with one comment that says what was decided, quotes the
sentence and says how to change it. A card that now waits for a card not delivered stays in its
queue unstarted (`SKIPPED`, `waits`) and the pickup holds it on its decision. A named card that is
closed, unknown to the board, of another repository or the card it was split from needs no
decision. When the judgement cannot run the card is neither started nor returned: it stays queued
(`undecided`), it is said once, and after three tries — at once where nothing sizes the card — a
person is asked through the question loop (trigger `waits`); where the loop reaches nobody the card
goes back to the Backlog awaiting refinement with the product owner, with the question (the start
check's refusal, routed by its cause: the amendment of 2026-12-10 below).

**A person can always overrule, and it sticks.** `product_correct_split` with `depends_on` alone is
taken on any open card the factory has not taken up, the card a person typed on the board included,
with the person's `reason`; the product owner role proposes it with `[[ESPERA: <card>; <cards, or
nenhum>; <why>]]`, staged for a yes, and the Tech Lead's dependencies file names the same door. No
role sends a person to the factory's owner for a wait.

**Every wait says its cause.** The pickup's comment, the judge's comment, the board's `waits_cause`
(beside `waits_for`, which keeps its list shape), the refused reorder and both roles' files say who
decided it, when, from which sentence, and how a person changes it. A wait on a card delivered,
closed without delivery or not found is reported and never holds, as before.

## Amended 2026-12-13 — a decided wait that names no card is nobody's decision yet

**What happened.** A breakdown filed cards whose decision read `["#72", "card 3 — the list"]`. The
second entry names no card: every reader dropped it, only the log said so, and the card could start
before the one it needs. The floor had sent the card back for something else, and its writer wrote it
again with the card and the requirement in front of it and nothing more: asked for the cards it waits
for, it was shown neither the other cards of the breakdown nor their numbers, and had no way to name
one not filed yet.

**The writer sees what it must name.** Every rewrite of a breakdown's card shows its cards: position,
title, number once filed, and the ones an earlier round filed. The second draft answers `builds_on`
as the first does, and it is resolved the same way: a later card is filed first, a circle is filed in
its own order.

**One reading of an entry** (`contracts/refs.py::card_named`): a reference, or a reference and then
its explanation. A number that may be a position, a range, two cards, a requirement or a sentence is
never read as a card.

**An entry that names no card is asked about, never guessed and never dropped.** The writer is asked
once, for the waits alone when the text already passed. What is left does NOT refuse the card: a
refusal drops reviewed work from the board and runs the breakdown again, over a fact the board answers
better once every card has its number, and nobody but the writer could mend it. The card is filed
undecided, the words kept under `depends_on_unread`. At its start — and at the start of a card filed
before this, whoever of the platform is written as having decided — the Tech Lead says which cards the
words mean, in the same sizing call, from a bounded list that includes delivered ones. A person's own
words are put to that person. A card is not started on the part that could be read.

## Amended 2026-12-10 — the start check remembers how the card last ended

**The strongest evidence that a card will stop is that it stopped before, for a stated reason, and
nothing on it changed since.** The start check judged a card by its text alone. Every start door —
the pickup, the manual scan, a start by name, the ask to queue — now asks the card's own record
FIRST (`runtime/endings.py`), before what it waits for and before the lane and the floor count it:
when its latest endings without delivery (a run that found it needs refinement, a start check that
would not start it, a skip, a stop) were not lifted, its digest is the same, and no person has
commented on it since, it is NOT started. It is put back in the backlog through its door with ONE
comment per (card, digest) that quotes the earlier reason and its date and says what lets it run; it
never takes the lane. A card awaiting refinement is refused with the refinement sentence: it is the
product owner's, and it starts once it is corrected or a person says on it what the next run should
do.

- A product admin may start it as it is (`force=yes`, `--force` on the command line), recorded in
  the log (`BEEVERFORGE_UNCHANGED_FORCED`) and said in the answer.
- A history that cannot be read — a deployment that keeps no record, a store that does not answer,
  a thread that cannot be read — is said in the log by name, once (`BEEVERFORGE_ENDING_UNREAD`), and
  the card is judged as it always was: no silent hold, and no silent start of a known repeat.
- The digest covers the card's title, objective, context, scope, criteria and how each is verified,
  its deliverable, what it waits for (the decision, in its three states) and every other line of its
  text; whitespace does not count.
- **"Unchanged" counts the requirement the card executes** (decided at the merge with the change
  below). The commit of the product's documents a card pins is one of its own lines (its Source
  section), so a card aligned or repointed to a revised requirement reads differently. Beside the
  digest, an ending records the requirement's text AS THE NEXT RUN WOULD BE HANDED IT — at the commit
  the card pins when the context repository holds it, else at its head
  (`product_material.requirement_digest`) — and a card whose requirement reads differently starts
  again. For a card that pins a commit this moves only when its pin does; for one that pins none it
  follows the head. A move of the context repository's head that changes neither is NOT a change:
  the run of a card that pins a commit is lent that commit and reads nothing new, and counting every
  commit of a busy repository would start every held card again after every unrelated one — the
  incident this amendment ends. A document filed there for a held card is told to the card (a
  correction that cites it, or a person's comment). A requirement that cannot be read just now is
  never a change.

## Amended 2026-12-10 — the builder has the product's material, writes a document as a document, and says what it lacks (#1019, #1021)

**What happened.** Cards whose work is a design document, an analysis or a mapping, written in the
code repository's `docs/`, ended "the agent finished its pass and changed nothing", again and again.
The material they relied on (the requirement they execute, the documents it cites, earlier
decisions) lived in the product's context repository, which the builder never saw; the builder's role
knew only code; and the run's end could not say what was missing.

**D2, readiness: what lives in the product's documents is within the builder's reach.** The start
check, the Tech Lead's view of the queue and the floor of a written card ask the product's context
repository too (`readiness(..., product_reach=...)`, built by `runtime/product_material.reach_for`,
`reaches` or `reach_in`): a path that is a file there, a requirement whose numbered file is there,
or a named document one of whose files carries its name is no longer `uncited_material`. A citation
neither repository holds is still refused, and its sentence now says "name the file of the code
repository or of the product's documents that holds it". A context repository that cannot be read
is said in the log, and the card is judged without it, as before.

**The reach is asked of the tree the run would be lent** (`reach_for(project, card)`): the context
repository's head as the run starts — the one resolution the lending makes (`_tree_to_lend`). The
commit the card's Source section pins fixes the REQUIREMENT, read at that commit when the
repository holds it (`_requirement_commit`), and not the library: a document filed after the card
was written is within reach, and it is lent. Asked of one tree while the run was lent another, the
start check called a document within reach that the builder did not find: a run discovered what the
check should have said. This is the question a check before the lane asks: the builder's reach,
without a run.

**The builder is lent the product's documents, read only.** Every builder run (`run`, `repair_ci`) of
a project that names a context repository gets it exported (`git archive`, no `.git`) at its head as
the run starts (the requirement's text is read at the commit the card's Source section pins), outside
the code repository's tree, sealed against writes, bounded (`FILE_MAX_BYTES`, `TOTAL_MAX_BYTES`, `FILES_MAX`, what is left out named), and
removed when the run ends. A container box mounts it `:ro` at `/opt/beeverforge-product`; the
worktree box reads it where it is. The brief names the path and carries the requirement's text
inline, inside its data fence (its path alone past `REQUIREMENT_INLINE_MAX`). A repository that
cannot be read, a pin it does not hold, or a box that cannot lend is said in the log, the journal
and the brief.

**#1021 is unchanged for a business document or a decision** (`deliverable: document | decision` is
still not the builder's, and is recorded with the requirements). **A document IN the code
repository is the builder's, delivered as a document**: a card that declares a document, names a
prose file under the project's documentation folders (`docs/` and the manifest's own `docs:`
folders), or asks for an ADR is told apart (`readiness.document_in_the_repository`), the brief says
so, and the builder's role has a section for it: write it where the card says, check every criterion
by reading the document, write each gap the card allows as an explicit open point (what is missing,
where it was looked for), never invent, never stop for it. TDD applies to code, not to prose; the
gates still run. A document written with its open points is a delivery.

**What is missing is said.** Beside the decision block the builder has a missing-material block
(what it needed, where it looked, what would unblock it). A run that ends with it and changed nothing
ends before any gate or repair pass, with `RunResult.refinement_finding` (the builder's words, word
for word, bounded, credentials withheld) on the result, in the hold's note and on the card. That
finding replaces the generic "name the file or behaviour that should change"; a run that changed
nothing and gave no block says the builder gave no reason and quotes its last words as that — the
finding and the agent's account never both speak, and the generic remedy is gone from both.

## Amended 2026-12-10 — an end without delivery is routed by its cause, with the builder's finding

The two amendments above were built side by side and met at the run's end. As one design:

**The cause is decided in one place** (`contracts/refinement.py::classify`), from facts and never
from a note's prose: the card's content (material nobody filed, a spec, a size, a criterion nobody
can prove), a capability the deployment lacks (its box cannot be lent the product's documents), a
broken environment (the context repository could not be read), or a builder that gave no reason.
Each has one owner (`owner_of`): the product owner for the first and the last, the people who run
the deployment for the other two. Every needs-refinement end declares it
(`RunResult.refinement_cause`); one that declares none is the card's content, as it was.

**A run that was not lent the product's documents never blames the card.** Whatever its builder
said it lacked, nobody can tell whether the card lacks it. The pass that changed nothing parks
`on_hold` as an impediment about the RUN, its cause declared (`environment`), with the builder's
finding and the declared cause in the park's payload (`refinement_finding`, `refinement_cause`);
a resume runs it again with the documents. Sent to the product owner, it asked a person to rewrite
a card that was never the problem, and no start door would have run it until the card changed.

**One function routes by cause** (`runtime/endings.py::route`) — for a run's end
(`end_for_refinement`), for the start check's own refusal, and for the operator command that ends a
former build's parks. The product owner's: the card goes back to the backlog awaiting refinement
through its door, its record keeps the reason sentence AND the builder's finding part by part, word
for word (never cut to the reason's length), with the cause and who found it; and the product owner
is asked — `ask_first(park=False, group="gate", once=True)` — a question BUILT FROM THOSE PARTS in
the reader's language: what the builder needed, each place it looked, what would unblock it. With
no finding the question quotes what was found, whole; when the builder gave no reason it says so
and asks whether what the card asks for is already true. The operators': nothing is recorded on the
card as a refinement and the product owner is not asked — at the workflow
(`refinement.goes_to_the_product_owner`), at the card's door (a refusal handed back with such a
cause is a park) and in `route` itself, which says it in the log
(`BEEVERFORGE_NOT_THE_PRODUCT_OWNERS`).

**The start check's refusal is the card's too.** A card the pre-flight will not start — material
the builder cannot open, a criterion no check can prove, a deliverable that is not the builder's, a
wait nobody could be asked about — goes back to the BACKLOG AWAITING REFINEMENT WITH THE PRODUCT
OWNER (`_return_unready` → `route`, found by the start check), with the one sentence in the door's
one comment and in the question. It went to Needs Action, the column of the parked jobs, with no
job behind it and nobody asked. A question the pre-flight already put that reached nobody is not put
a second time. (The question the Tech Lead asks before starting — material, an unclear card —
still parks the card on its answer; folding that loop into this route belongs with the check that
runs before the lane.)

**The harness may open what it is lent.** The lent folder lies outside the harness's working
directory in both boxes. Measured with the adapter's own argv (Claude Code 2.1.345): Read, Glob and
Grep of a sealed folder beside the working directory answer with no permission denial, for the
planner's tools and the builder's, because the read tools are named whole in `--allowedTools`. The
folder is not passed with `--add-dir`: that also makes it a place the harness loads skills from,
and the product's documents are data.

**And the run finds out whether the box can, before any pass is told the folder is there.** The
lender exported the documents and the box answered a path; neither knows whether the agent's own
user can open what is at that path — a daemon that does not share the worker's filesystem mounts an
empty directory there, and a box that runs as another user may not read files sealed for the
lender's owner and group. Once the box is up, one file of what was lent (the requirement, else the
first) is read from inside it (`JobRunner._the_box_opens_the_product`). When it cannot be, the run
goes on without the documents and says so in the brief, the journal and the log
(`BEEVERFORGE_PRODUCT_MATERIAL_UNREAD`), and a pass that then delivers nothing is the
deployment's to repair, never the card's. The requirement the platform already read stays in the
brief either way: it travels in the prompt, not in the folder.

## Amended 2026-12-11 — the card is a checkable contract, and a card the factory writes is born ready

**Inspection by opinion is the last control, not the first** (ready-before-the-lane): an LLM asked
"is this card ready?" is uncalibrated and fails silently both ways. The order of controls is: the
builder has the product's material; THE CARD IS A CONTRACT; rehearse before committing (ADR-0013
amended); measure it like a classifier; stop the line when one escapes.

- **The contract is data on the card.** Each acceptance criterion carries what it relies on
  (`needs:` in the fence, one list per criterion) as resolvable references — `code:<path>`,
  `context:<path>[@<commit>]`, `requirement[:<section>]`, `card:#N` (a wait), `attachment:<name>`,
  `body:<passage>` — and how it is proven (`proves_with`); the card declares where its document is
  written when it writes one (`deliverable_path:`).
- **ONE deterministic function validates it** (`product/contract.py::validate`), at writing — the
  floor of every card the Tech Lead's breakdown and the product role file (`cards.floor`) — and at
  every start door. Every reference must resolve in what the builder will have (the code tree, the
  product's documents at the commit a run is lent and at the commit the writer cites, the
  requirement's text, the card's own body — never a comment thread); every check must be one the
  project can execute; the document must have a place; another card's delivery must be decided as a
  wait. Each missing item says what is needed, where it was looked for, who can supply it, and its
  cause: the card's content, a capability the deployment lacks, or a wait.
- **Born ready.** A breakdown card whose reference does not resolve is not filed: the writer is told
  exactly which, and redrafts (bounded); a card that still cannot be made valid is not filed, and the
  breakdown says which front and why. A card whose contract is complete and resolves starts with no
  rehearsal (verdict `contract`).
- **Material a person pasted in a thread is filed as a document and cited** — never left there: when
  what a card lacks is material its requester or a product admin pasted on it, the door files it in
  the product's documents (`from-chat/`) and cites it on the card through its door
  (`ready.file_what_was_pasted`); the card changed, and its next door checks it again.
- **A verdict is recorded** (`card_readiness` rows) with the card's digest and the commits it was
  validated against; a changed digest or moved commits invalidate it, and a start check's refusal
  fixed elsewhere — a gate added, a document filed — lifts by itself when they move (`endings.judge`).

## Amended 2026-12-11 (second) — measured: the contract refuses a card only for what it declares

Replayed on one real project's history, the door refused three quarters of the delivered cards
(ADR-0013, amended a second time the same day, has the numbers). The contract's share of it:

- **A card not born under the contract is "not born ready", never refused for the contract's
  letter.** At a start door only what the card DECLARES as data and the trees contradict is missing
  (`contract.validate`): a file a criterion `needs` that no tree holds, material in a comment, the
  requirement it executes when the run would not be handed it, a gate it names that the project
  lacks, a test or a document at a place no run may write, a person's verification nobody
  accepted, another card's delivery nobody decided. Everything else makes the contract incomplete,
  and the card is rehearsed.
- **A pattern read off a card's prose is a suspicion** (`readiness.Problem.inferred`,
  `Contract.suspected`). A screen word in a criterion that names no check, where no gate's command
  says "browser"; a phrase that reads like a pointer to material; a title that reads like a
  business document: a WRITER is told, and fixes it in a sentence. At a start door none refuses a
  card — 14 delivered cards had been refused for the first two, every one proven by unit tests,
  four of them server criteria that happened to contain a screen word. The Tech Lead's view of the
  queue reads them the same way (`techlead/sight.py`).
- **The unit of existence is the file.** A reference that names a file resolves where the builder
  can open it — the code repository or the product's documents — whatever scheme it was written
  with; the scheme says where to look first. A commit a card PINS is its own claim, held to that
  commit. A section of the requirement and a passage of the card are locators: a writer is told
  when one does not match (`locators=True`); at a door a locator is never a missing input.
- **A check is executable when what it needs NOW exists** (`contract.executable`): a gate, in the
  manifest; a test the card adds, a place a run may write — its folder is the card's work; a
  reading (`read: <path>`, `read: the change`), the file the card writes or changes or that is
  there, read against the criterion by the review; a person's verification, that person's
  acceptance. What follows a file's name in a check — a test's id, a note in brackets — says where
  in the file, and is not held against it.
- **The document a card writes needs a place a run may write**, inside the repository and not
  under a folder no run may push to; it creates its folder as it creates the document.

## Amended 2026-12-11 — a criterion is verified in its own kind (#447, #1021)

Two cards on an auto-merge project stopped at "waiting for your review and merge" with every gate
green: a design document the review had read against all ten criteria, and a machine-readable
configuration whose seventh criterion could only be read. #447 holds a change where nothing
EXECUTED what the card asked for — the right rule for a check, and the wrong one for a reading:
nothing executes a document, and reading it against the criterion is its proof.

Each criterion now has a kind of proof (`readiness.reading_criteria`, on the result as
`RunResult.reading_criteria`): its declared `verified_by` (#1024) is a CHECK — a gate, a test, a
command — or a READING — manual verification, a document read or reviewed against it; with nothing
declared, a criterion of a document card (`document_in_the_repository`) whose change touched only
prose documents under the documentation folders (`merge_policy.prose_only`: `.md`, `.rst`, `.txt`,
`.adoc`, never a configuration file) is about the document's content, a reading, and anything else
is about behaviour, a check. A check is verified only when a gate executed it, as before; a reading
when the independent review read it and found it met. `should_auto_merge` treats the change as
verified when every criterion is verified in its own kind (`merge_policy.verified_in_its_kind`):
none unjudged, none unmapped, a review that judged something, did not reject it and could be read.
Every other hold of the function stands. A configuration with its validation is no prose: its
undeclared criteria are checks, and one only read still sends it to a person unless the card
declares it a reading. The requester still accepts the CONTENT afterwards: the delivery's
announcement names the delivered document and where it is read (`loops.with_its_documents`,
`followup.documents_line`): the files the merged change added or changed, each linked to the file at
the merged commit (amended 2026-12-13: it named every path the card names, linked to the pull
request, and said a design record was live).

A JOB ALREADY WAITING AT ITS MERGE GATE IS DECIDED AGAIN WHEN IT IS READ AGAIN. The merge was decided
once, when the pull request opened, and a re-review a person asked for (`review`) only replaced the
verdict: seen live, a job held by #447 before this amendment was read again, went back to "waiting
for your merge", and nothing anywhere said what the reading found. Now the re-review hands back what
the change is (`document`, `prose_only`, `reading_criteria`) and, handed what the first decision read
(`RunResult.decision_inputs`: the gates, the suppressions, the risk, the protected paths and the
floor, an unread diff, the census, the knowledge stance, the look), asks the SAME `should_auto_merge`
with the project's manifest and profile on its new verdict. A merge it allows goes through the gate's
own merge arm, as a person's would; a failed gate, a rejected review, an unread diff, or any other
hold still holds. Every re-review ends in one of two outcomes said on the card
(`say_the_re_review`): the new verdict and whether the policy now merges it, or the reason nothing
was read again — a refusal included — which also stays in the gate's note until the next answer.
The workflow's arm is behind a marker of each pass (`RE_REVIEW_DECIDES-<n>`), so a job whose
re-review ran before it replays that pass as it was and takes the new arm on its next one.

**Amended 2026-12-31:** a merge that waits for a person on what the platform computed itself is also
decided again WITHOUT ANYBODY ASKING, when what it was decided with changes: the project's
declaration (its manifest and the profile it resolves to) or the platform's version
(`merge_policy.decided_with`, said by every look of the wait and by every result a merge was decided
on). Seen live: jobs held because a named test was "there, and no gate that passed runs it",
computed from a declared `test_inventory` that did not list it, went on waiting after the list was
corrected and after a version that read it correctly was installed, and each needed a person to ask
for a re-review. The review that stands is kept and no model is called
(`JobRunner._the_merge_is_decided_again`): `setup:` and the project's list of its tests run again,
what the head is is read again, and the same `should_auto_merge` is asked. A merge it allows goes
through the gate's own merge arm, of the commit that review read and no other, and is said on the
card; one it still holds says nothing. Once for each thing it is decided with. It lifts nothing that
is the project's rule for its people (`holds.THE_PEOPLES`), no review that rejects or could not be
read, nothing after a pass or a correction (ADR-0003), and no merge a person took up at its gate.
Behind `workflow.patched`, keyed by the time it is decided again
(`a-held-merge-is-decided-again-<n>`), and asked only on a look that says `decided_with`, which no
earlier history carries.

## Amended 2026-12-12 — the review and the merge decision are about the current head

Seen live: a pull request of documents and the tests tying them to a configuration waited at its
merge gate; the requester asked for one more pass, which pushed and went green, and the job went
back to waiting for a person — its own pull request saying "Review out of date … nothing re-ran the
reviewer" — and held the project's only lane for fourteen hours. The decision the gate stood on
belonged to a head that no longer existed.

A pass that changes the head while a person holds the merge — an adjust (the requester's, an
operator's, or the pass on the review's comments) or a repair of a red check — is followed by ONE
path, `JobWorkflow._a_new_head_is_read`: the new head is read (`review_pr`), the verdict replaces the
out-of-date one and is said on the card, and the same `should_auto_merge` decides, merging through
the gate's own arm or holding. What it is asked with: everything it reads of a head is read of THE
NEW HEAD (`JobRunner._what_the_head_is`: the components and the undeclared paths, the protected
paths and the floor, the suppressions, whether the paths could be read, and K8's document,
prose-only and readings) — a hold an older head had does not hold the new one, and one the new head
adds does; what no head can say (the census, the knowledge stance, the look) is the first
decision's; and the gates are the pass's own when it ran them on the new head (#448), the old
head's otherwise, the forge's checks then being the live ones the merge waits for. The reviewer
itself is handed those results only when they ran on the very commit it reads
(`RunResult.validated_head`, #818); for any other it is handed none, and the gate and the pull
request say so beside the score. A pass that
pushed nothing reads nothing; a job the machine merges by itself is no person's gate and is not
read; a read that breaks is said on the card as the reason nothing was read. Behind
`workflow.patched`, keyed by the read (`A_NEW_HEAD_IS_READ-<n>`). A branch brought up to date with
its base is not a new change and is not read again.

**Amended 2026-12-18 (ADR-0003, the amendment of that day):** the new head is still read and said, and
its answer no longer merges anything. After a pass the merge is a person's, also on a card the platform
was merging, which is now read too.

## Amended 2026-12-12 — a criterion's kind is decided before the card runs

Seen live, on the same stop: the card delivered three prose documents AND the tests tying each table
row to a configuration file. The gate said "1 of 3 criteria … checked only by reading … 2 passed, 1
unknown". K8 counted an undeclared criterion as a reading only on a prose-only change, so the one
reading of a change that also carried tests could never count — a person was needed by
construction, and most document cards look like this — and the reviewer was told that reading is
not execution, so it answered the reading `unknown`.

Each criterion now has its kind BEFORE the card runs (`contracts.criteria.kind_of`): a READING (what a
document the card delivers says; the review reads it) or a CHECK (something executes it). Declared:
its writer names it in `proves_with` — `gate:<name>` or `new test: <path>` is a check, `reading` (new
in the writers' instructions, `role._ISSUES_SCHEMA` and `techlead_cards.md`) or `manual-verify` a
reading, any other word a check. Decided, for a criterion nobody declared: a CHECK on a card that
delivers code, and on a document card (`document_in_the_repository`) for anything about behaviour
(`contracts.criteria._ABOUT_BEHAVIOUR`, English and Brazilian Portuguese: a test, a run, an execution, a
return or a response, a build, an endpoint or an API, a command or a script, a pipeline, a
validation, a load or a parse, a configuration, a schema); a READING otherwise. The start check
decides it where it already reads the card — the pre-flight, after the card may start and before it
is sized — and writes it on the card (`criterion_kinds.written_on_the_card`): `proves_with` in the
card's fence, each declared entry kept, through the door as an `edited` transition marked as the
platform's own annotation, which settles nothing it blocked (`action_sessions.moved_on`). A card
that cannot be written runs as it is, said in the log by name.

`reading_criteria` then reads the card's kinds: the declared readings, every other criterion a
check. The prose-only inference K8 shipped with is the fallback only for a card that carries no kind
at all (one started before this). The reviewer is shown each criterion with its kind
(`[reading]`/`[check]`, `criteria_for_the_reviewer`) and told (`EVIDENCE_RULE`) to read a reading
against the delivered document and mark it passed or failed with where it read it — never
`unknown` because nothing executed it; a check is passed only on a gate that executed it, as
before. `verified_in_its_kind` is unchanged: it reads the readings it is handed.

The kind of a criterion is the CORE's (`contracts/criteria.py`: `READING`, `CHECK`, `kind_of`,
`proof_is_reading`, the behaviour recogniser), because the review's port shows it and the port is
Core (ADR-0033): it may not read the product layer. The CARD's kinds — which need to know whether
the card is a document card, a product decision — are decided by the caller: every review goes
through `JobRunner._review`, which hands them to the port in `ReviewInput.kinds`
(`readiness.kinds_of`). Handed none, the port shows each criterion as it declares itself, a check
otherwise. The start check writes its decision under the Tech Lead's name, in the project's language.

A card that delivers documents INTO THE PRODUCT'S CONTEXT REPOSITORY (ADR-0055, `delivers:
documents|both`) is a document card for its kinds too (`readiness.is_a_document_card`): on one that
delivers only documents every criterion nobody declared is a reading — a check would make it a card
that also changes code — and on one that delivers both, its content is read and its behaviour
checked. The start check writes them on it as on any document card, and the review of its documents
(`JobRunner._review_the_documents`) is shown every undeclared criterion as a reading.


## Amended 2026-12-12 — every criterion's proof is fixed before the card starts, and verified at its end

THE START CHECK DID NOT ASK FOR A PROOF. It refused a criterion only when it named a gate the project
lacked, or looked like a screen with no browser gate; one that named nothing passed in silence, so
"ready" never meant "provable". At the end a reviewing model decided whether each criterion "was
executed", and its `unknown` held the merge for a business person — seven of fourteen cards that
reached their merge in three days, with two readings of one unchanged pull request answering 3 of 5
and 5 of 5.

**The proof is one of five, an oracle and a moment** (`contracts/criteria.py`): `test` (the project's
tests, run by a declared gate, with a test the change adds or changes — before the merge, the gates
decide); `gate:<name>` (a declared gate — before, that gate decides); `reading` (the delivered
document read against it — before, the review answers met or not met by the criterion's number);
`after-merge[:what]` (ONLY what the watch observes: the watched run on a commit containing the merge
goes green, the change is deployed — after, the watch decides); `manual-verify` (the requester by
hand, accepted before the start). A writer's words are read by their FORM (`parse`): a check
described in words is a check, and anything outside the set is said, never guessed.

**At the source.** The roles' writers name each proof; their write floor refuses a criterion that
names none with the five choices (`readiness.NO_PROOF_NAMED`). A hand-written card is not refused at
writing.

**At the start** (`readiness.readiness`, in the pre-flight where the kinds were written). A criterion
nobody named is decided deterministically (`criteria.decide`): a person's judgement is UNDECIDED; a
criterion naming its test is a `test`; what only the watch sees is `after-merge`, but what a run
DOES or LEAVES — an image built, a file published, a digest recorded — is a `test` that fails without
it, because a run can go green and have published nothing; on a card that delivers a document (also
known by its own words: "a written assessment", "a document in the repository's docs") what the
document holds is a `reading`; behaviour is a `test`. The proof must be achievable now: a `test`
needs a gate that runs tests, a `reading` a review the project runs,
`after-merge` a watched pipeline. A criterion nothing can prove is NOT READY — the card's content,
to the product owner (`NO_PROOF`); a project that cannot run a proof is the OPERATORS'
(`PROJECT_GAP`): told once, the card said once, nobody asked. A manifest that declares no gate at all
stays a warning (`NO_GATES_KNOWN`): nothing merges by itself there anyway. The proofs are written on
EVERY card that starts, through its door, with one comment that says each and HOW THE CARD WILL END
(`readiness.how_it_ends`): "merges by itself when the project's tests pass and its change adds or
changes a test; criterion 3 is confirmed after the merge by the deploy run; nobody is asked" — or
"will wait for <requester> to verify criterion 2 by hand". The builder's brief lists each proof.

**At the end, the plan is verified, not judged** (`review/plan.py::verify`, read by
`merge_policy.should_auto_merge` and by `review/evidence.py::settle`, so the verdict a person reads
says the same). The plan is what the card carries — never derived again from words at the end; a
card that carries none is read as it always was. `unknown` about execution holds nothing. What
holds: a criterion found not met (a finding); a proof that did not happen (no test for a `test`, a
gate that did not run) — a `test` with no test earns ONE repair pass with exactly that sentence, then
the operators are told; a reading the review did not answer — read once more, never passed; a
declared `manual-verify`; a criterion no proof was fixed for. And, as before: a project whose policy
is human, a rejected review, the risk rules. `after-merge` holds nothing at the merge: the card says
what is still to be seen (`after_merge.delivered_when_deployed`), and is delivered when the watch
confirms. The pull request says how each criterion was proven (`machine._plan_lines`).

**Measured.** A hold at the merge the start check could have known — a criterion no proof was fixed
for, a gate the project does not run, a card from before proofs held for "nothing executed it" — is
an ESCAPE (`runtime/escapes.py`): said by name (`BEEVERFORGE_READINESS_ESCAPED`), counted once per
card, criterion and reason, read on the floor (`start_check.escaped`).

**Not in this change.** The test proof is per card (every gate passed and the change adds or changes
a test), not one test per criterion named by the builder; the watch confirms a run's success and the
deploy's health, never the artefacts a run published. Both are later items. (The first was built on
2026-12-13: the amendment below.)

**Merged with the door before the lane (2026-12-13), three rules settled.**
- *A declared document has one meaning.* A card that declares `deliverable: document` is the
  builder's: it writes the document into the repository's docs or the product's documents, and each
  criterion about what it holds is proven by `reading` it. Only a `decision` belongs with the
  requirements and not with the builder (`readiness.NOT_FOR_THE_BUILDER`). The writers' instructions
  say the same.
- *What a card declares stops a start; what was read off its prose is a suspicion.* A proof the card
  NAMES and the project cannot run (a `test` no gate runs, an `after-merge` with no watched pipeline,
  a reading with no review), a gate it names and the project lacks — these stop the start, in shadow
  too. A declared reading is read by the review — of the document the card delivers, of the file it
  names (`read: <path>`), or of the change itself — and needs nothing else. A proof the start check DECIDED from a
  criterion's words, a criterion read as a person's judgement, a check in free words — these are
  suspicions (`Problem.inferred`, `readiness.stops_the_start`): the card is rehearsed, never refused
  for them, and a hold at its merge they lead to is counted as an escape.
- *What is not known is not judged.* With the manifest out of reach, nothing is judged on proofs: the
  card comes out "not checked" (`sight.judge`'s `judged`), never ready and never without a proof.
The proofs are written where the kinds are written — on every card that starts, born ready or
rehearsed, whatever the door's mode — and the card is read again after them. A project gap is a
capability the deployment lacks and goes through the door's routing: the operators are told, the
requester told plainly, and the card goes back to the backlog where it holds no queue.

## Amended 2026-12-13 — what can be refused is refused before the yes, and a record's place is told

**The check a write runs is asked before the question.** This decision judged a card's WORDS before
the yes; what the platform would not DO with it was still found out after. A person read a whole
card, confirmed it, and was told it was not opened. `ProductModule.refused_before(entry)` asks, when
an act is staged, the refusals its own write makes — the same functions, never a second copy: a card
that is an accepted requirement's work, a board where a new card is born in the queue, a card closed
already or not on the board, a circle of waits, criteria already there, an instruction to a card its
door would not edit. Queueing and ordering read the board the same way (`product/queueing.py`). What
is refused is said, and nothing is staged. The write asks again, where the board may have moved; only
a DECISION is said early, so a board that could not be read refuses nothing before the yes. Every
act a yes performs is either asked there or named, with why not, in
`tests/test_what_can_be_refused_is_refused_before_the_yes.py`. The start check is not asked before
the yes of a queueing: it is the Tech Lead's, and may ask a model for minutes.

**The record of a decision is not the requirement's work.** A requirement's cards are filed by its
breakdown alone (ADR-0051 D18), and a requested card that names an accepted requirement is refused
for it. A design record about one of its decisions builds nothing of it, and none of its cards
writes it: such a card (`delivery.records_a_decision`) is opened, in whichever repository the project
keeps its records. One that also changes code, proves a criterion by running something, or only
mentions a record is still held.

**Whoever writes a card is told where this project's design records live**
(`design_records.home`): the records folder of the context repository when it is there — the one
thing a delivery, a run's brief and Documents decide by, so also while a move is half done — else the
folder the code repository's manifest declares; and nothing is claimed when neither can be read. The
drafter of a requested card, the product owner role's answers and the Tech Lead's breakdown carry
it, and the floor sends back a draft that writes a record elsewhere, with the right place, before a
person reads it.

## Amended 2026-12-13 — every review reads the product documents the card cites

The run that builds a card is lent the product's documents; its review was told of them and handed
none of their text. It wrote that it could not check a detail taken from a cited note, and passed the
criterion about that note. Every review that goes through `JobRunner._review` — the run's, a
repair's, one read again, one of documents alone — is handed the text of the requirement the card
executes, as the card pins it, of the documents it lists (`relevant_docs`) and of the ones its
criteria say they need, read by the platform (`product_material.cited_documents`) at the commit the
run that built the change was lent. A pass a person asked for reads them as they are now.

A CRITERION WHOSE PROOF NEEDS A DOCUMENT THE REVIEW COULD NOT READ IS NOT PASSED
(`review/documents.py`). The platform decides it, not the model: a criterion that says what it needs
is held only for that; a reading, for any cited document that could not be read; any other proof only
when its own words name the document. It is left `unknown`, which holds the merge for a person.

## Amended 2026-12-13 — each criterion proven by a test names its test

One test of one criterion proved twelve: at the end a `test` proof was read per card. Now the builder's
hand-over — the last fenced json block of its final message carrying `proven_by`
(`contracts/handover.py`) — names, for each criterion whose proof is `test`, the test that proves it:
a file from the repository's root, or `file::test`. It is a CLAIM, and the end checks it, never trusts
it:

- **it exists**: git is asked, at the head of the change, for the file and for the test's name in it
  — in the change or already in the tree, so a criterion an existing test covers needs no new one. A
  name outside the repository, a folder, or a file that is no test proves nothing;
- **a gate that passed runs it**: by the runner the gate's command names and the kind of file it runs
  (`criteria.gates_that_run`), and by the project's own test inventory when it declares one that
  lists files of that kind. A gate whose command hides its runner may run any: what cannot be told
  is never said to be "not run".

A criterion with no named test, one that is not there, or one no gate runs is ONE repair pass, told
criterion by criterion; a pass that only names what was there runs no gate and no review again, because
its head is the one they read. Still missing after it, the plan holds and the operators are told: it
is never a question to a person. When the box could not be asked, the proof is "could not be read",
which spends no pass and proves nothing. The test the card itself names (`new test: <path>`) counts
where the builder names none.

**A head read again looks for the same names** (`RunResult.named_tests`, among the decision's inputs),
so a test dropped by a later pass no longer proves anything, and a pass that moves one names it again.

**A job begun before this keeps the per-card rule.** Its builder was never asked: the workflow says
which it is where its first run starts (`each-criterion-names-its-test`), and a result that carries
no names is read as it was.

What this does not claim: that the named test FAILS when the criterion does not hold. The reviewer
still reads the test against its criterion, and a test that does not test it is a finding.

### A proof asked for in words is the proof

Seen live the same day: a person asked for one value of a project's manifest and two documents, and said
the criteria were "proven by reading". The card drafted from a conversation had no place for a proof,
so the words were lost WHEN IT WAS WRITTEN; the start check then read a line of YAML as behaviour and
fixed `test`; the builder wrote a test of a comment's wording; and the review found "only these three
files change" broken by that fourth file. Three rules:

- **What a person asked for in words is never replaced.** The draft of a conversation's card carries
  `proves_with` for what the person said, and only that (`product/cards.py`); it is shown on the
  criterion they confirm (`(proof: reading)`) and filed in the fence
  (`authoring.with_the_proofs_it_asks_for`). A card written by hand is heard the same way:
  `criteria.proof_in_words` reads a criterion's own words, `criteria.proof_for_the_card` a sentence
  said of all of them. Only the fence, which names the proof, comes before them. A correction of the
  criteria keeps each proof beside its own criterion (`authoring.proofs_follow_their_criteria`).
- **A change of configuration or documents only is read.** Where what the card says it changes is
  that and nothing else (`readiness.changes_only_text`: it names such a file, names no file of code,
  and either limits its files or speaks of nothing but files), a criterion that says what a file
  holds is a `reading`. Behaviour ("the pipeline passes with it") is still a `test`, and a card that
  changes code is decided as before.
- **No check contradicts a limit on the files.** A criterion that limits which files change is a
  `reading` of the change. On a card that has one and lists no test, a `test` proof with no test named
  is proven by its gates alone (`plan.no_room_for_one`): no repair pass is sent to add a file the card
  does not allow, and the builder is told so. A test it does name is still looked for.
  The plan a rehearsal hands it creates no test file there either (`rehearsal.verify`).

**Amended 2026-12-31 — a test a later pass renamed.** The hand-over names a test at the head it was
made on. A later pass may rename that test to the name the card asks for and name nothing in its own
hand-over: the name handed over before is then not at the head, and the criterion was held as having
no test while the test its card names was there. Where a test the builder named is not at the head
and the card itself names ONE test for that criterion (`new test: <file>::<test>`, also written
`<file>#<test>`) that is at the head, the card's test stands for the missing name and is checked the
same way: it exists, and a gate that passed runs it. A card that names only a file stands for no
missing name, because a file would prove every criterion that names it. With neither at the head the
criterion is held as before, and both names are said.

## Amended 2026-12-13 (second) — "after the merge" can look inside the run

A criterion proven by `after-merge` was met by the watched run going green, and a green run that
published nothing confirmed a criterion about a published digest. The watch now lists what the run
published, where the forge can say (`adapters/forge/base.py::RunContentsForge`: GitHub's and Azure
DevOps' artefacts, and the names of the files in one), bounded in artefacts, size and time
(`runtime/run_contents.py`). A criterion seen after the merge that names an artefact — its proof's
own words first, `after-merge: refunds.json`, else the criterion's — has three answers, never two:

- **there** (an artefact or a file in one carries the name): confirmed, and the card says which run;
- **not there**: the card is not delivered, says exactly what is missing and what the run did
  publish, and the operators are told in place of "the deploy is green";
- **could not tell** (the forge could not be asked, an artefact too large to open, a listing cut
  short): said as that on the card, with the reason to the operators. Nothing is assumed.

A criterion that claims the run left an artefact or a digest and names none is met only by a run that
published something. A card held for this is held where a failed deploy holds it, and a later green run
that contains the merge delivers it only when that run has what is named.

**Which path a card takes is decided at its start and said on it.** A criterion nobody declared
whose whole claim is that a run publishes the files it names is `after-merge: <file>`
(`THE_ARTEFACT`) on a project that watches a pipeline and whose forge can list its runs. One that
claims more — what the file holds, how often an image is built, a stage skipped — is still a `test`
that fails without it, because finding a file proves only that it is there; and so is every one of them
on a project whose forge cannot list a run. A card that DECLARES `after-merge: <file>` there is a
project gap, found before it starts.

**What this does not see.** Package and image versions: neither forge says which run published one, so
a criterion about a registry keeps its check in the pipeline.

## Amended 2026-12-20 — a card is judged at writing on the code too

The question "can the builder deliver every criterion with what it will have?" is one judgement,
fed with exactly what the builder will get: the code checkout at the head of its base, the
product's documents at the commit a run is lent, the requirement's text, the gates, the files by
name. One function builds that reach (`runtime/builders_reach.py::the_builders_reach`), and the
start door and every writer use it. Until now a writer judged without the code, so a criterion that
named a file that exists nowhere was written, waited on the board and was held at the door.

- **The writers read it once per list** (`builders_reach.Writing`): the classic breakdown, a
  session's `write_cards` and its proposal, a plain card and the Tech Lead's repair card. The
  checkout is the worker's served one, never a clone per card, and the read is bounded
  (`WRITING_SECONDS`): past it, or when the cache cannot be reached or the product has no code yet,
  the code is not judged and nothing is refused, said once in the log
  (`BEEVERFORGE_WRITING_CODE_UNREAD`, `BEEVERFORGE_WRITING_REACH_SLOW`).
- **A card is refused at writing only for what is CERTAINLY nowhere**, by name, and the writer mends
  it or asks the person. A path is looked up as written and as the repository itself reads it (the
  role writes `src/<name>/…`), in the repository the card is for. Only what a card is given to
  read is judged (a document, a table of data: `.md`, `.csv`, `.pdf`, …), and only when certainly
  nowhere; code, project and configuration files of any stack and every folder are left to the start
  door, because the card may be the one that creates them (the rehearsals' two boards: 420 distinct
  cards, none refused). The same for any code of a card that waits for another: a wrong refusal
  loses a person's card, a miss is caught at the door, which has the board as it is then.
