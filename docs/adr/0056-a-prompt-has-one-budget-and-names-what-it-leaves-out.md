# ADR 0056 — A job's prompt has one budget, and every document it leaves out is named in it

- **Status:** Accepted (implemented with #364)
- **Date:** 2026-10-18
- **Milestone:** 0.7.0
- **Relates to:**
  - ADR-0001 D-2 (the cascade: framework, operator, project), D-9 (ADRs "always loaded, all of
    them"; **amended by this record**), D-10 (the derived index, read on demand).
  - ADR-0013 D4: the effort budget, with turns as the currency. The cost argued below is paid per
    turn.
  - ADR-0017: "a query tool … possible later if the size budget becomes the binding constraint".
  - #326 and #360: the prompt travels off argv, and `PromptTooLarge` is the one refusal of an
    undeliverable prompt. #359: a summed cap per role, closed as superseded. #370: the profile the
    size is measured under. #418: the floor a pass's prompt stands on.

## Context

Nothing decided how large a job's prompt may be. `build_context` cut each document at
`_MAX_DOC_CHARS` (8,000 characters) and `ticket_brief` inlined every constraint and every guideline
that resulted. The configuration guide said "full text, every prompt" over a rule that had already
cut 35 records.

**Measured on this repository at d29b94a**, with `docs/adr/**` as `docs.constraints`, `docs/**` as
`docs.architecture`, `CONTRIBUTING.md` and `docs/engineering-lessons.md` as `docs.guidelines`, and
six operator documents of about 7.6 KB:

| | documents | bytes inlined |
|---|---|---|
| `docs/adr/` on disk | 56 (55 records and the README) | 713,278 |
| constraints after `_MAX_DOC_CHARS` (35 of them cut) | 56 | 398,127 |
| guidelines (framework, operator, project) | 10 | 67,651 |
| the reference index (`doc_index`) | — | 9,852 |
| **the brief a blank card is handed** | | **477,369** |

What that costs:

- **Per pass.** The sizer, the planner, the executor and every repair each carry it.
- **Per turn inside a pass.** A harness re-sends its context on every turn (as cached reads), so a
  477 KB constitution, about 119,000 tokens at about 4 bytes a token, is read again on every one of
  up to `effort_budget_turns` turns. ADR-0013 made turns the currency because a subscription's
  cost-USD is notional. The constitution is paid in that currency every turn.
- **In attention.** Before the model reads a single file of the change, it is handed the
  equivalent of a long book of standing rules. A rule a model reads once among 56 others is a rule
  it weighs less than one it reads among ten.

Three things were found while reading the real code, and the issue did not say them:

1. **The reviewer paid nothing when this record was written.** `ReviewInput.constraints` was filled
   by no caller, so no decision record reached the reviewer, and there was nothing to bound. D-9
   says a document is a constraint when it is "also checked by the reviewer"; that is now so, and
   the reviewer's records are bounded as below ("The reviewer").
2. **The plan and the failure log reach the prompt outside `build_context`.** The planner's plan
   is set on the context after it is built and rendered by each harness. A repair's failure log is
   handed to `ticket_brief` at render time. So the only place that sees every part of the prompt
   is `ticket_brief`, and the bound is applied there.
3. **`beeverforge explain` said "inlined in full"** for every constraint, the 35 cut ones included.

## Decision

**A job's prompt is bounded, and the bound is over the whole declared section, not over one role
at a time.**

Default: 160,000 bytes (BEEVERFORGE_PROMPT_BUDGET)

### What is counted

The UTF-8 bytes of everything the brief carries apart from the role prompt:

- the card;
- every document tier: the framework baseline, a profile's `extend:`, the operator's guidelines,
  `docs.constraints`, `docs.guidelines` and `components.<name>.guidelines`;
- the reference index (`doc_index`) and the knowledge map;
- the planner's plan (`context.plan`), a repair's failure log, `another_pass` and a person's
  `decision`;
- the notice described below.

`budgeted_bytes(context, failures=…)` in `adapters/agent/base.py` is that number:
`len(ticket_brief(...).encode()) + len(context.plan.encode())`.

The role prompt is **not** counted. It is the platform's own, fixed for each role, and
`beeverforge explain` prints it. A bound that a role prompt could exhaust would leave a project's
documents out because of the platform's own words.

**Bytes, not characters**, and not argv bytes. Bytes are the unit `inlined_document_bytes` already
reports, and they are what a model's context is paid in. A cut that counted characters survived
review in #359. This is a budget, not a delivery limit: `stage_prompt`'s `PromptTooLarge` (#360)
stays the only refusal of a prompt that cannot reach the box.

### Who sets it

The **operator**, from the worker's environment. `BEEVERFORGE_PROMPT_BUDGET` takes a positive
number of bytes, or `off` for no bound. When it is unset, the default above applies. Any other
value is refused by name: `beeverforge doctor` fails its `documents` line, and a job holds before
any pass, the way a profile that does not resolve holds it.

The budget is **not a manifest key**. The manifest lives in the repository the agent edits. A cost
setting there would let a change to that repository decide what every later pass costs, which is
the boundary the manifest already holds for harness, model and box
(`test_a_deployment_setting_is_not_a_manifest_field`).

### Why 160,000 bytes

- About 40,000 tokens at about 4 bytes a token. That is about 20% of a 200,000-token window, the
  smallest default window among the harnesses the worker image pins (`docker/worker.Dockerfile`:
  claude-code 2.1.219, codex 0.146.0, kimi-code 0.31.1, opencode 1.18.13). **The window sizes are
  not verified from those bundles here.** They are each vendor's documented defaults, and a model
  chosen per deployment can have a larger one.
- About a third of the 477,369 bytes measured above. The rest of the window is left for what the
  pass does: the files it reads, the tool output and the conversation.
- Above every corpus the test suite and the shipped examples carry. Only a project with dozens of
  long records reaches it.

What each budget keeps on the corpus measured above (the same probe, after this change):

| budget | records inlined (of 57) | guidelines inlined (of 10) | named as left out | named as cut | `budgeted_bytes` |
|---|---|---|---|---|---|
| 96,000 | 7 (`README.md`, 0056 down to 0052, 0047) | 4 | 56 | 8 | 94,571 |
| **160,000** | **15 (`README.md`, 0056 down to 0043)** | **4** | **48** | **16** | **159,668** |
| 256,000 | 29 (`README.md`, 0056 down to 0030, and 0016) | 4 | 34 | 24 | 254,026 |
| `off` | 57 | 10 | 0 | 38 | 491,725 |

Measured on this branch with this record in `docs/adr/`, so there are 57 records against the 56
above. The four guidelines kept under every budget are the framework's two, which are pinned,
and the project's own two, which are filled first. The six operator documents are filled after
the records, so all six are left out and named. Two quirks of the measurement: `docs/adr/README.md`
sorts after the numbered records, so it counts as the newest. ADR-0016 is kept at 256,000 bytes
because the fill tries a smaller record after a larger one does not fit.

### How the budget is filled

The fixed parts are counted first: the card, the index, the knowledge map, the plan, the failure
log, `another_pass`, `decision`, any text that is not a document (the sizer's INVEST sentence),
and the notice. Then the documents are added in this priority, high weight first:

1. the project's own guidelines (`docs.guidelines`, `components.<name>.guidelines`), the last
   declared first;
2. `docs.constraints`, in **reverse** of the glob's sorted order. For numbered records that is
   newest first. A later record amends or supersedes an earlier one: #359 kept ADR-0007 ("partly
   superseded by ADR-0010") and dropped ADR-0010;
3. the operator's guidelines, the last first;
4. a profile's `extend:` guidelines;
5. the framework baseline, which is **never left out** (see below).

Documents are added one at a time. A document that does not fit is left out, and a smaller one
after it is still tried. A document that lands exactly on the budget is kept. The documents kept
are **rendered in their original order**, not the order they were added in: framework, profile,
operator, project. So the project still has the last word.

### What the agent cannot open is never left out

A left-out document is named so the agent can open it. A document the agent cannot open would be
left out in silence, which criterion 5 of #364 forbids. So two kinds of document are **pinned**:
they are counted first and always inlined.

- **The framework baseline** (`org_defaults/*.md`, 6,108 bytes). It lives in the installed
  package, not in any checkout or mount. It is ADR-0001 D-2's floor.
- **An operator tier the box does not mount.** The box answers `guidelines_path` (the worktree box
  with the host path, a container box with its mount, or nothing).

This is how #364's "project, then operator, then framework" is read: as a priority among the
documents the agent can open. When the pinned and fixed parts alone pass the budget, every
droppable document is left out and named, the pass still runs, and the job's log and
`beeverforge doctor` say so.

### The notice

The notice goes inside `## Declared by this project — AUTHORITATIVE`, after the guidelines and
before the reference index, under `### Declared and not inlined here — open each before you change
what it governs`. It names the budget and the variable, then gives one line per document:

- a document **left out**: the path it can be opened at and its size;
- a document **cut** at `_MAX_DOC_CHARS`: "inlined up to 8,000 of N characters; the rest is at
  <path>". This line is written even when the budget is `off`.

A project document is named by its checkout-relative path. An operator document is named
`<operator root>/<file>`, where the root is the box's answer. A path is never named by its first
line. The job logs **one** line for each context build that leaves anything out (the count and the
budget), never one line per document: #359 logged 44 lines per build, twice per job.

`beeverforge explain` says the same thing about each document (left out, or inlined up to N of M
characters), from the same fit. `beeverforge doctor` and `box prove` give the budget and how many
documents a blank card's brief keeps, cuts and names. All three ask where the operator directory
opens of a box built the way the job builds it, with that directory mounted
(`operator_guidelines.box_knobs`). Otherwise they would pin the operator tier and report the
project's own guidelines left out, where the job leaves the operator's out.

### What it does not reach

- **`handed_to_a_live_session`** carries no documents. A resumed session already holds its brief.
- **The reviewer** is handed the project's decision records, read from the base the job started
  from, each cut at the same `_MAX_DOC_CHARS`; a cut one ends in a mark that gives both lengths and
  the path (#1298). They are held to the same budget over the reviewer's
  WHOLE prompt: the card, the diff and the validations are counted first, in both reviewer prompt
  builders, and the records fill what is left, newest first, every record left out named by its
  path and its size (`adapters/reviewer/fit.py`, `orchestrator/context.review_constraints`).

## How this relates to ADR-0001 D-9

D-9 said: "ADRs (`constraints`): always loaded, all of them … We never rely on a ticket to link the
right ADR." Its **purpose** still holds. Every record is either inlined or named by path in every
prompt, so the platform links all of them, and no ticket has to link the right one. Its
**letter** ("loaded") no longer holds, so D-9 is amended in place to say what is true.

## Rejected alternatives

- **Keep everything inlined and state the cost.** The issue's own argument was that this is "the
  price of the constitution". At 477 KB, re-read on every turn of every pass, that price grows with
  every record the project writes. No one has decided it, and nothing tells the operator it is
  rising. `off` keeps this behaviour for an operator who decides to pay it.
- **Index more, inline less**, by moving `docs.constraints` into the reference index. The issue
  argued that "a budget is a quality knob wearing a cost mask": a rule left out is a rule the agent
  does not follow. That is answered by naming every left-out document in the prompt, with the path
  it can be opened at. Moving long records to `docs.architecture` is still the advice the
  configuration guide gives a project whose corpus does not fit. This record does not migrate any
  project.
- **A cap per role** (#359). It was tied to the argv limit, which #326 removed. It dropped 44 of 54
  records, and it kept ADR-0007 while dropping ADR-0010, which amends it. A cap per role also makes
  the operator tier compete with the project for room it should not have to share in that way: with
  six operator documents, #359 left out the project's own guidelines.
- **A manifest key**, including one that may only lower the budget. The manifest is in the
  repository the agent edits (see "Who sets it"). A key that may only lower the budget is safe
  from that, but it is a second place to set one number, and no project has asked for it.
- **Fill in declared order.** That would keep the framework and the operator tier and leave out the
  project's own rules first, which is the inversion #359 measured.

## Consequences

- A project whose documents pass 160,000 bytes hands its agents fewer of them inline, and every one
  left out is named in the prompt. `BEEVERFORGE_PROMPT_BUDGET=off` restores the previous
  behaviour.
- `AgentContext` carries its documents as `documents: list[InlinedDocument]` and its budget as
  `prompt_budget`. `constraints` and `guidelines` stay, for text that is not a document. They are
  always rendered and never left out.
- `beeverforge explain`, `doctor` and `box prove` say what the budget keeps, from the same fit.

## Amended 2026-12-10 — the brief carries the product's documents and the requirement

A builder's brief gains two parts, both fixed (counted first, never left out by the budget):

- **The product's documents** (`AgentContext.product`, rendered by `base.product_section` as DATA):
  where the product's context repository is lent read only in the box, at which commit, and the
  text of the requirement the card executes, inside the brief's fence. The requirement is bounded
  by its own cut (`product_material.REQUIREMENT_INLINE_MAX`, 12,000 characters): a longer one is
  named by its path instead. *(Superseded by "Amended 2027-01-02" below: a longer one is quoted
  whole while the brief stays within the budget.)* When the repository could not be read the part
  says so in one sentence.
- **A document card's pointer** (`AgentContext.document`, `base.document_section`): one paragraph
  naming why the card's deliverable is a document and the section of the builder's role to follow.

The fence marker is drawn against the requirement's text and the lent notes too.

## Amended 2026-12-11 — the pin fixes the requirement, not the library

A source package was filed in the product's documents after a card's run had started, and the role
could not say whether the run had it — with the lending at the commit the card pins, no later run
would have had it either. The tree a run is lent is now the context repository's HEAD as the run
starts (`product_material._tree_to_lend`), and the start check asks the same tree. The requirement
the card executes is still read at the commit the card pins (`_requirement_commit`): that text is the
authority the brief carries inline, and the brief says when the file in the lent tree has moved on
from it (`ProductInReach.requirement_moved`); a pinned text too long to inline is lent beside the
tree (`.beeverforge-at-the-pin/<path>`) and named. What a start door compares stays the requirement
at the pin (`requirement_digest`). Each run records what it was lent — the commit and when
(`product_material.record_lent`, bounded to `LENT_KEPT` cards per product) — and the product owner
role's view of the card says it (`model.lent_line`), so it can answer that a run started before a
document was filed does not have it and the next one will.

## Amended 2026-12-11 — a product's design records are read where they live

Decided by the product's architect and the operator: design records are product documents, and a
product keeps them in its context repository (T7), in the folder its `product.yaml` declares
(`records_dir`, `design-records/` by default). A project whose records live there no longer has
them as declared documents of every pass, filled newest first under the budget — on one deployment
"the prompt budget of 160,000 bytes leaves 14 of 45 declared documents out of this pass", on every
run. Each run is lent them with the product's material (`product_material.lent_records`), and:

- the records the card, the requirement it executes or the documents it cites name (`ADR-0037`,
  "design record 37", the file name or the path — `product/records.py::cites`) are inlined WHOLE and
  FIRST, under a heading of their own, never cut at 8,000 characters and never left out by the
  budget (`InlinedDocument.cited`, kept like a pinned document; `_fill_order` never tries them);
- every other record is NAMED by title and path where the box opens it, in the AUTHORITATIVE
  section (`AgentContext.records_index`), and the records past the reading bound are counted
  there — none is left out of a pass unnamed;
- the review is handed the same (`review_constraints(records=…)`): the cited whole and always
  kept, the others named in one last entry the budget never removes;
- a record still in the code repository under a file name the context repository holds was moved
  there, and is read once, from there.

A project with no context repository, or whose records are still where its manifest declares them,
is read exactly as before. A manifest that says its records are in the context repository
(`docs.records: context`) on a pass that was not lent them says so in the log, never silently.

## Amended 2026-12-12 — one resolver of the records' glob, and nothing found is said

SEEN ON A DEPLOYMENT: a project whose manifest says `docs: { constraints: docs/adr/** }` over 41
design records in its code repository had every pass read them, and the Documents area list none —
every row a document, no gap, nothing in the log; a search for `ADR-0037` found nothing. Python 3.12
reads a pattern that ends in `**` as "the folders under here": `Path.glob("docs/adr/**")` yields
`docs/adr` and no file. The builder's reader (`_md_files`) had met that trap once and normalised
it; Documents (`product/design_records.py`), the conformance check and, through `_md_files`, the
move's plan each read the glob on their own, and only the builder's reading was right.

THE GLOB HAS ONE RESOLVER, `product/records.py::declared`: every reader of `docs.constraints` —
the builder's and the review's records, Documents, `records move` and the conformance check — reads
the files it names there. A glob ending in `**`, or naming a folder (`docs/adr`, `docs/adr/`),
names every file under it; files only, each reader keeping what it reads (the builder `.md`,
Documents prose that is not the folder's index).

NOTHING FOUND IS SAID. A manifest that declares records where none is found is a GAP of the
Documents list, in the project's language ("the manifest declares the design records at
`docs/decisions/**`, and no record was found there"), and the log line
`BEEVERFORGE_DESIGN_RECORDS_NONE project=… glob=…` — never an empty list that reads as "this
project keeps no design records". The conformance check warns on it as it warns on a glob that
matches nothing.

A RECORD HELD IN BOTH PLACES IS LISTED ONCE. While `records move` is half done — the records filed
into the context repository and the card that takes them out of the code repository not yet
delivered — a record is in both. Every pass already read it once, from the context repository (a
code record of a name the lent folder holds is `REPLACED`); Documents now does the same: a code
repository's record whose file name the context repository's records folder holds is not listed
beside it, and the role's links point at the context repository's copy.

EVERY PASS THAT LENDS THE PRODUCT READS THE RECORDS. Only `run()` read them: a repair pass
(`repair_ci`) was lent the product's documents and briefed with none of its design records, its
re-review the same, and a review read again on demand (`review_pr`) was never lent the product at
all. The records are now read where the box opens what was lent (`_the_box_opens_the_product`), for
the card the pass is about — the run, a repair and its re-review, a review read again — always
replacing what a previous pass of the same runner was lent. The passes that build a context
outside the job's box (the start check's sizer, the onboarding proof, `beeverforge explain`) read
the code repository's records only, as before — until the amendment below.

**Amended (2026-12-13): EVERY PASS THAT BUILDS A CONTEXT READS THE RECORDS FROM WHERE THEY LIVE,
the ones outside the job's box included.** Once a product's records had moved, the rehearsal of a
card was judged by a reader that did not see them, minutes before a run that did, and only a log
line said so. The rehearsal is handed `product_material.lent_records`, as the run is; the onboarding's
first round lends its box the product as a job does, hands its agent and its reviewer the records,
and gives back what it was lent; `beeverforge explain`, `doctor` and `box prove` — which build the
context of a blank card — read them with `product_material.records_at_rest`, every one named and
none cited. A record left behind in the code repository while a move is half done is in none of
them, nor in the measures. `explain` finds the product of a registered project's checkout; of any
other checkout it says where the records are, never that jobs run without them. A guard walks the
package and fails for a caller of `build_context`, `review_constraints`, `records_for`,
`blank_card_fit`, `prompt_floor_bytes` or `inlined_document_bytes` that does not say where the
records are.

## Amended 2026-12-19 — the sizer reads the project's guidelines on every harness

This record says each pass carries the declared documents, "the sizer, the planner, the executor
and every repair". For the sizer that was true of one harness. Claude Code sizes with the brief
(`ticket_brief`); every other harness sizes with the ticket's own text (`techlead._ticket_text`),
which carried the size rule and no document, so a project's rule about how a card is split was not
read by the sizer that split it.

That text now carries the project's own guidelines (`docs.guidelines`, then each component's) under
this record's rules: the same budget, measured on the whole text; the same fill order; the same
notice for what is left out or cut; the same line in the job's log. The decision records, the
operator tier and the framework baseline stay out of it: they are about how the work is built. A
project that declares no guideline keeps the text it had, byte for byte.

- **No file twice.** The rehearsal hands the sizer each file once, on every harness: one named
  under two keys, or the size rule's document listed among the guidelines too. A size rule longer
  than its own cut keeps the guideline, which is then the only whole copy; a decision record that
  is the same file as the rule stays under Constraints, as it did before, unless a kept guideline
  copy of that path already replaced it.
- **A guideline nobody could read is named in the prompt**, with why (missing, refused, not UTF-8,
  or not openable by the worker), in the sizer's text and in the brief. A document that raised out
  of `build_context` — not UTF-8, or one the worker may not open in any tier — now costs itself, not
  the card.

## Amended 2027-01-01 — what people say on a card shares the budget, in an order

A comment had a small ceiling of its own in every prompt that carries one, whatever room the budget
left. It is now handed whole while the prompt stays within the budget, and is cut, with the mark it
always had, when the budget is reached. It is never cut shorter than it was before.

Which comments a brief carries is decided as before, by the bound of each section and not by the
budget: 8,000 characters of instructions and 4,000 of remarks (`SAID_SINCE_MAX_CHARS`,
`SAID_CONTEXT_MAX_CHARS`), the newest first, each counted at its old ceiling at most. Past that
bound the oldest are left out, and the brief says how many, however much room the budget has.

In a brief, and in the sizer's text, the room goes in this order:

1. what nothing may leave out: the card, the plan, the pinned and the cited documents, and the
   comments the brief carries, each up to its old ceiling;
2. the instructions on the card (its requester, a product admin, whoever answered its question),
   the newest first;
3. the documents that can be left out, in the fill order above, so a long instruction can leave a
   guideline or a record named and not inlined;
4. the remarks of people who may not instruct the card, with what is left. They displace no
   document.

The Tech Lead's prompts and the product role's page carry none of these documents: a comment there
takes what the rest of the prompt leaves. For the page, the rest is measured where the message is
put together: the role's instructions, what the session remembers and what was said before, in
bytes. A budget that cannot be measured keeps the old ceilings, and the log says so. So does `off`:
the documents it lets in are the operator's own, and a comment is as long as whoever writes it likes.

**A comment never makes a prompt undeliverable.** The budget is not a delivery limit, and one
argument of a command line carries less than the default budget: about 127,000 bytes, quoted. Where
the prompt travels that way (a harness that reads no staged prompt, a box that stages none or whose
staging failed), what is cut first is the comments past their old ceilings, by as much as the
argument needs, in every pass that carries them. It is measured on the whole prompt as it travels,
the role prompt, the plan and the quoting included (`base.hand_over`). The documents a long
instruction left out stay out while it is cut, named like any other left out: one that came back
would take the room the instruction gives up, against the order above. Only a prompt that is too
large both so and with its comments at those ceilings is refused. A harness adapter gets this by
composing its prompt with `util.room.elastic`, handing it over with `hand_over` and declaring
`hands_over = True`; one that declares nothing is handed the comments at their old ceilings, as
before (`base.as_it_can_deliver`, and `ticket_brief` with no `most`). The product
role's message to its session never travels that way: a harness that holds a session reads it on
standard input (`claude_code.converse`), so the budget is its only bound.

## Amended 2027-01-02 — the review comments of a pull request share it too

A pass over an open pull request is handed the review comments whole while there is room, once the
rest of its prompt is counted: the card, the documents, the role prompt, and the log or the request
they stand beside. The documents give way only to the 12,000 characters of comments they always
gave way to.

The pull request is told which comments a pass carries before the pass runs, so what is told must
hold on any harness and in any box. The room is therefore never more than one argument of a command
line carries, which is also what one environment variable of a remote box holds, and no harness cuts
those words again (`base.Handed`). With `off`, or when the rest cannot be measured, the old ceilings
stand.

## Amended 2027-01-02 — a long requirement is quoted whole while the brief is within the budget

`REQUIREMENT_INLINE_MAX` (12,000 characters) was a ceiling nobody measured, below the one budget.
A longer requirement is now kept by the material (`requirement_long`) and decided in `ticket_brief`,
where the plan and the failure log are known (`base.with_the_requirement_that_fits`): it is quoted
whole when the brief, with the documents nothing may leave out and the instructions on the card,
whole, stays within the budget. It comes after those instructions and before the documents that can
be left out, which give way to it: the agent can open the requirement at its path, and cannot open
the end of an instruction that was cut. Above the budget, and on a prompt that must travel as one
argument of a command line that does not carry it (`hand_over`), the brief names the file as before.
With no budget, 12,000 stands.

## Amended 2027-01-02 — what was said in a conversation shares it too

A session was handed the conversation it opens on up to 24,000 characters, what was said while it
was away up to 8,000, and what the person said in their other conversations up to 4,000, whatever
room the budget left. Each now takes what the rest of the prompt leaves.

This changes how the room of the page a person writes from is measured (the amendment of
2027-01-01 measured it after all that was said before). The room now goes in this order:

1. the role's instructions, what the session remembers, what is open and the person's message;
2. what was said here and what the person said in their other conversations, each up to its old
   ceiling;
3. the page, with what is then left: it keeps the room it had;
4. what was said elsewhere past its old ceiling, up to half of what the budget leaves beside the
   role's instructions, and less where the page needs the room;
5. the record of this conversation, or what was said meanwhile, with all that is left.

What does not fit is left out from the oldest, and a line says so. With the budget `off`, or when
it cannot be measured, the old ceilings stand, as they do for the comments.
