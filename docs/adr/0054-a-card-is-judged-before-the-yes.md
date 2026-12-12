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
card without declaring it (`depends_on`), one that cites material the builder cannot open (a table or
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
cards a legacy card's criteria name, and `correct_split` lets the split of a requirement's cards (the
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
the card is written, not only when it starts. Gates that were not read are unknown, never "none".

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
