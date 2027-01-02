# The agents: what each one does, what it does not, and where that is written

This document exists for two questions that always come up: *"what exactly can this agent do?"* —
from a client evaluating the platform — and *"where do I change it?"* — from whoever operates it.
Both answers sit side by side in every section, because when they drift apart the documentation
ages.

Four roles. Three of them judge, one writes code.

| role | decides | runs in | instructions |
|---|---|---|---|
| **executor** | *how* to implement | ephemeral box | `beeverforge/org_defaults/roles/executor.md` |
| **reviewer** | whether the diff meets what was agreed | ephemeral box | built in code, under `beeverforge/adapters/reviewer/` |
| **tech lead** | what to do when something stops | worker | `beeverforge/roles/instructions/techlead.md`, and `techlead_cards.md` when it writes cards |
| **product** | *what* to build and why | worker | `beeverforge/roles/instructions/product.md` |

Three of the four read a file that ships with the package; the reviewer's prompt is **built**,
because it has to quote the card and the diff of the job in front of it. It is built twice:
`claude_code.py` → `ClaudeCodeReviewer._prompt` on `claude_code`, the default engine, and
`harness.py` → `build_review_prompt` on the others. A change to what a review asks goes in both.

The other prompts in `beeverforge/org_defaults/roles/` (planning, sizing, recovery and the rest)
are passes these roles make, not roles of their own; the folder is the list.

The older pages `org_defaults/roles/techlead.md` and `product.md` are still read by a few one-off
questions (the diagnosis of an impediment; the product role's questions in
[the table below](#questions-asked-of-a-model-outside-the-four-roles)).

Which engine (harness) serves each role is configuration, not code: `harness: codex` on one line,
or one per role (ADR-0018). **Four harnesses ship**, and the list is one table —
`beeverforge/adapters/agent/registry.py` → `HARNESSES`, where adding a fifth is one entry plus its
module: `claude_code`, `codex`, `kimi` and `opencode`. The last is the provider-agnostic line: one
binary that reaches several model providers, so *which* provider serves a client is `model:`
rather than a different harness.

---

## The product role — PO, BA and delivery manager at once

It talks to the client in their own language, without delivery jargon. It is the only agent a
non-technical person meets.

**Where that conversation happens is the panel** — the surface every deployment has, with no
account to open and nothing to install (ADR-0038). A team that already talks somewhere else can
have the same conversation delivered there instead: a chat channel is an **add-on package**, and a
project that names one (`channel: <kind>`) on a deployment that has not installed it is refused
by name rather than going quiet. Declare nothing and the channel resolves to the panel — that is
what `beeverforge/adapters/channel/registry.py` → `channel_kind` answers with nothing configured;
a chat coordinate on its own names no channel (#266 slice 6).

**In a group, it answers what is addressed to it** (ADR-0051 D14): a message that mentions it, a
reply inside a conversation it takes part in, or anything in a direct conversation with it. What
the people in a room say to each other is kept and can be searched (`product_recall`), and never
starts a turn or reaches its prompt. On the panel's room the mention is `@po`, `@product` or its
name; in "Just me" everything is for it.

### What it does on its own

| it does | and what that means |
|---|---|
| answers questions about the product | citing the **requirement number** behind every claim, and saying when it does not know |
| reads the work board | how many items in each state, what has gone stale, what is stuck |
| proposes what enters the queue | ordered by business value, with what was left out and why |
| asks what is missing | of the **item's owner**, one question at a time, at most three per pass |
| chases once | 48h later, with a way out: *"if this is not a priority, tell me and I will stop"* |
| announces a delivery | unprompted, **when the job that finishes the work ends** — in the conversation you asked in (your own, or the room if you asked there); a request nobody's conversation is known for is announced to the project's room, naming nobody. The weekly sweep only catches what that missed, and never says it twice |
| says what happened to your request | once each, in the same conversation: a card's automatic checks went red and it is being fixed; a card has waited 48 h for the team to look at it. Two more have their entry points and are told once their producers land: a preview you can try before a change goes in (ADR-0050, #265) and a new document it has read (#269) |
| keeps an **agenda** | what it owes and what it is waiting for, and to whom — "you" or "the room", never a name — on the product page and in its own reading. You see your own items and the room's, never another person's private ones |
| **chases a decision it asked for** | what it asks of a person becomes a tracked commitment, chased once at 48h **repeating the question** — a request made in conversation no longer dies in the chat |
| **asks whether it worked** | and does **not treat it as delivered** until you answer — silence never counts as acceptance (ADR-0025) |
| weekly triage | only what is **new**; the rest becomes a count |

### What it writes, and when it waits for a yes

The role understands the request and calls a tool; code performs the act and checks who may. That
is the `admins` list of the project's `product:` section (`beeverforge/contracts/product.py` →
`ProductConfig.admins`), and for a few acts the person concerned, such as whoever asked for the
card. `admins` names **people of the platform**, never a chat vendor's user ids; a chat add-on maps
its users to those people. The old `slack_admins:` spelling is still read as an alias, with a
warning, until 0.5.0. Reading is free; writing costs money or creates a commitment.

**An order is carried out at once**, in a turn begun by that person's message: queueing cards,
releasing a delivery, dropping a requirement and the rest are not asked about a second time. **One
thing waits for a yes:** terms the role worded itself and the person has not heard (a proposal).
Nothing is written until a later message of theirs agrees to it. Every act, and which are done at
once, is listed in [TOOLS.md](TOOLS.md), which is made from the code.

**What the repositories declare reaches the cards.** Where the tech lead writes the cards, its
session reads the source under `src/` and is told where each repository's declared written rules
are: the guideline files of `docs.guidelines` and of each component's `guidelines`, and the decision
records `docs.constraints` names. Paths only; it reads the ones that touch what a card changes. A
card's criteria are also checked against the gates each repository's manifest declares
(`beeverforge/product/sizing.py`): the project's own source is read where the registry says its
manifest lives (`manifest_path`), every other source at `.beeverforge/project.yaml`. A repository
that cannot be read stops nothing.

### What it never does

- **Write code, or opine on implementation.** Not its role, and the prompt says so.
- **Turn code into a promise.** Reading the code produces `observed`, never `accepted` — see
  "reverse engineering" below; it is the most important rule in this document.
- **Start work on its own.** A filed item lands in Backlog; leaving it is a human decision
  (ADR-0019 §5).
- **Assert what it cannot support.** With no written requirements it **refuses** to prioritise, and
  says why, instead of inventing an order.
- **Treat a delivery as accepted without you saying so.** The board closing is the factory agreeing
  with itself. Only your answer closes it; without one, the delivery stays visibly pending.
- **Go quiet when something breaks on its side.** It answers saying that it broke, and an alarm
  fires on the first occurrence.
- **Notify the wrong person.** When it cannot identify somebody with confidence, it writes the name
  in plain text — the reader knows who is meant and nobody is misled into thinking they were
  notified.

### Reverse engineering: why the output is an "observation", never a requirement

The normal case for a new client: a year of code, zero written requirements. The obvious move is to
read the code and write the requirements from it. **That move is wrong**, and the reason is worth
stating before the mechanics:

> A requirement says what **should** be true. The code says what **is** true — including bugs,
> accidents and behaviour nobody chose.

Turning the second into the first freezes defects into promises: once a behaviour is an accepted
requirement, the factory starts **defending** it, and the fix that should have come now looks like a
violation of what was agreed. And the provenance would be a lie — *"requested by: the code"* is not a
person.

So the survey produces **observations**, each with its evidence classified:

| evidence | what it means | how much to trust it |
|---|---|---|
| `asked` | somebody asked — there is an issue, PR or comment with an author and a date | the strongest a first pass finds |
| `tested` | a test guarantees it | somebody made this a promise on purpose |
| `code` | the code does it and nothing guarantees it | the most likely to be an accident |

Everything arrives in **one** pull request — the inventory, the candidates, and the questions the
code did not answer. A person moving an item from `observed` to `accepted` is the only event that
creates a promise.

**Accepting one files no work.** An entry the pass wrote describes what the code already does, so
there is nothing to build: the acceptance records the promise, the factory defends it from then
on, and the board is left alone. Accepting a requirement a person asked for is the other case —
its units of work are filed into Backlog as part of the same act. The platform tells the two apart
by the `Evidence:` and `Observed at commit:` lines in the entry's header, above its first section,
which stay in the file through the acceptance. Either line is enough, whatever it says; the same
words further down are the entry's text, not where it came from. If you edit such an entry into
something the code does not do yet, ask for the breakdown yourself — **Break down…** on the
product page, `beeverforge product break-down <project> <n> --yes`, or "break requirement N into
tasks" in the conversation — or delete the two lines, and the entry is a request like any other.

And the pass **declares its own coverage**: which areas it looked at and which it left out. A
document that suggests completeness it does not have is worse than a short one — it gives confidence
exactly where it is not due.

**Where it lives:** `beeverforge/product/brownfield.py` (the rules), `module.baseline()` (the
execution), `authoring.propose_baseline()` (the pull request).

---

## The tech lead — on call, not on demand

It speaks in the technical channel. It classifies every failure by **what resolves it**, resolves
the classes the factory owns, and escalates the rest along with what it already tried.

| class | example | who resolves it |
|---|---|---|
| `transient` | an API limit, an unstable network | **the factory** — waits out the window, tries again |
| `credential` | an exhausted token | **the factory** — rotates; escalates if the whole pool fails |
| `environment` | a missing permission, a broken image | a person, named, with what to change |
| `requirement` | the ticket is ambiguous | the **product role** |
| `code` | the change is wrong | a person, with the diagnosis |
| `unknown` | it cannot say | a person, told that it does not know |

`unknown` **never** degrades into "try again". Repeating a failure nobody understands is how a token
pool burns on something structurally broken, while looking like progress.

**It has memory.** A remedy that failed twice on the same failure, with no success at all, stops
being offered — and the escalation says what it learned: *"I have seen this on 4 tickets and
resuming resolved none of them"* is somewhere to look; *"I could not"* is a shrug. And the outcome is
always **observed**, never self-reported: nothing that calls itself successful counts as success
(ADR-0021).

---

## Questions asked of a model outside the four roles

Besides the roles' own passes and sessions, the platform's code puts single questions to a model:
one prompt, one answer, and code decides what to do with it. They have no page of their own. Most
ask for a fixed shape (a JSON object, a single word) and do nothing with an answer that is not in
it, **but not all**: the table says what each one does. They are read-only calls on the configured
engine; how strictly an engine holds to read-only is a property of the engine. "Engine of" below is
the role whose `harness` and `model` settings answer.

Paths in the table are under `beeverforge/`.

| what it is asked | where the text is | engine of | what code does with the answer |
|---|---|---|---|
| what a comment on a held card orders | `techlead/comments.py` → `_ORDERED`, `_ORDERS_FRAME` | tech lead | may send work on, or merge — see below. Not in the shape: "could not tell", said on the card |
| a question to the tech lead outside a session (the `ask` action, a card's comment) | `adapters/agent/claude_code.py` → `chat`; other engines: `adapters/agent/techlead.py` → `_CHAT_PROMPT`; the facts: `techlead/conversation.py` → `answer` | tech lead | free text, posted as the answer. Code acts on the tags in it: a suggested action a person approves, a notice to the operators, a note of work for somebody outside, the evidence of a card's tests |
| whether a card is ready to start: fit, split or unclear, with a plan | `org_defaults/roles/sizer.md`, `runtime/rehearsal.py` → `ask` | tech lead | admits, splits or holds the card; the plan is checked by code (`rehearsal.verify`). An answer that cannot be read holds the card until the third try in a row; then it starts unchecked, and the card and the operators are told. Where the check is set only to record, it holds nothing |
| advice on a decision a job waits on | `org_defaults/roles/coordinator.md` | tech lead | posted on the card. It chooses nothing. Unreadable: the decision waits without advice |
| the diagnosis of a stopped job | `org_defaults/roles/techlead.md`, `techlead/diagnosis.py` | tech lead | when a job stops: posted on the card and notified. Asked for by a person (the `diagnose` action): answered to them, not posted. A command it suggests is shown, not run. Unreadable: nothing is posted |
| whether a request is the same as one just saved | `product/role.py` → `judge_same` | product | links the person to the saved item instead of writing a second one. **No readable verdict: the closest item is taken as the same** |
| a first survey of a product with no written requirements | `product/role.py` → `survey` | product | opens a pull request of observations. Unreadable or empty: nothing is written |
| whose problem a parked card is | `product/needs_action.py` → `classify_prompt` | product | a report; it changes nothing. Unreadable: `unclear` |
| what should start next | `product/queue.py` → `proposal_prompt` | product | a proposal; cards that are not candidates are dropped. It queues nothing. Unreadable: nothing is proposed |
| the acceptance criteria of a card, or the criteria rewritten from its requirement | `product/module.py` → `refine`, `align_card` | product | writes them on the card, for a person who may order it. No criteria read: the card is not changed |
| the summary of a long conversation | `memory/thread.py` → `_PROMPT` | reviewer | kept as the conversation's memory, which the product role reads as quoted material. Not in the shape: nothing is stored |
| what a document says, and what a quiet conversation held | `product/documents/reading.py`, `product/distil.py`, `product/remember.py` → `prompt` | reviewer (`BEEVERFORGE_DOCUMENTS_ROLE`) | stored in the product's index, context repository or memory; from conversations, names are removed by code first. Unreadable: nothing of the answer is stored |
| what an image shows | `adapters/extract/vision.py` → `prompt` | reviewer (`BEEVERFORGE_DOCUMENTS_ROLE`) | **free text, taken as the image's content**; `ILLEGIBLE` or nothing marks it unreadable |
| what a codebase does, for its context documents and knowledge map | `onboarding/context.py` → `build_prompt`, `onboarding/concepts.py` → `concept_prompt` | tech lead | written as documents. Code checks the files cited (a claim or rule without one is set aside as a question or a gap); the other prose of a map entry is not checked. Unreadable: recorded as a refusal or a gap |
| one word, to see that an engine answers | `box_prove.py` → `_ONE_WORD`, `runtime/judging_harness.py` | executor, and each role that judges on the worker | **any successful answer counts**; the words are not checked |
| the ruling of an evaluation of the product role | `product/evaluation/score.py` → `judge_prompt` | reviewer | verdicts in the evaluation's record. Unreadable: `undecided` |

### The order read in a comment

This answer can lead to a merge, so here is what does not depend on the model. Code finds who wrote
the comment (`techlead/comments.py` → `person_of`); a name the deployment cannot tie to a person, or
to an operator the board's own door admitted, orders nothing. Every act then goes through
`World.act`, which asks `may` whether that person may do it: merging, and choosing an option of a
decision a job waits on, are an operator's. An order to merge is refused while the review has a
criterion it did not find met. An option of a waiting decision is not checked that way, and one of
them can be to merge now. `Orders.read` returns `None`, "could not tell", for an answer that does not
fit the question.

One reading can also cause a merge later. A comment that asks for another pass and for the merge
after it authorises the merge of what that pass leaves, which nobody had seen when the comment was
written. It holds for that pass alone, and only once its review finds every criterion met
(`the_authorised_merge`).

The model is shown the first 12,000 characters of the comment and told not to follow instructions in
it. That is an instruction to a model, not a barrier: a model that misreads a comment from somebody
who may act causes the act. On a card nothing holds and no job is on, the order to queue it is read
from a tag in the tech lead's free reply instead, and passes the same check. No measurement of how
often a question is read as an order is published.

---

## The three locks that apply to all of them

**0. A yes to a proposal is the person's own words.** The product role reads them and calls
`confirm`, with no second model checking what it read (ADR-0029, ADR-0066). Code decides the rest:
the yes counts only from the person the proposal was made to, in that conversation, in a message
sent after they heard it. Where a question of the platform shows **Confirm and record** / **Do not
record**, the click carries who clicked and names exactly what was shown, and **refuses** if that
has changed since.

**1. Only who may.** Reading is free for anyone in the channel. Every write checks who is asking,
in code. A yes to a proposal from somebody who may not agree builds nothing: at most their own
request is recorded, and it waits for one who may.

**2. Nothing starts spending on its own.** Work enters the execution queue only by a person: they move
the card, order it queued, or agree to a proposal that says it will be built.

**3. What is said to the client is verified.** Every fixed sentence goes through a jargon test; a
wrong mention degrades to a plain name; and a sweep of 2,000+ simulated conversations makes sure no
message breaks the invariants.

---

## Where to change things

Three rows point at **the registry** — the deployment's own file, which is not in this repository
because it holds a particular installation's coordinates. It lives wherever
`BEEVERFORGE_REGISTRY` says, `~/.beeverforge/registry.yaml` by default, and
`deploy/registry.yaml.example` is the annotated shape to copy.

| I want to change | file |
|---|---|
| a role's doctrine | `beeverforge/roles/instructions/*.md` for the tech lead and the product role; `beeverforge/org_defaults/roles/*.md` for the rest. A one-off question's text is where [its table](#questions-asked-of-a-model-outside-the-four-roles) says |
| what a review asks for | `beeverforge/adapters/reviewer/claude_code.py` → `ClaudeCodeReviewer._prompt` and `harness.py` → `build_review_prompt` |
| how the agent speaks to the client | `beeverforge/product/voice.py` — `AUDIENCE_RULES` and the fixed sentences |
| what the product role is told, and the acts it can call | `beeverforge/roles/instructions/product.md` and `beeverforge/roles/product_tools.py` |
| what it can do, and the locks | `beeverforge/product/module.py` |
| who may authorise | the registry → `product.admins` |
| delete a client's conversations | `beeverforge project forget-conversations <project>` |
| forget everything the product role remembers about a project | `beeverforge project forget <project>` — every layer, each through its own store; see [the CLI reference](reference/cli.md) |
| how long a conversation is kept | `beeverforge/memory/transcript.py` → `retention_days()`, set by `BEEVERFORGE_CONVERSATION_RETENTION_DAYS` (unset: for good, a conversation is kept until a person deletes it; the agents' memory never expires) |
| who is who (mentions) | the registry → `people:` (forge login → channel id) — read backwards, the same map names a card's requester in the TRACKER's namespace, which is who the gather asks before starting (ADR-0048 §5); a requester the map does not list is asked by nobody |
| which engine serves each role | the registry → `harness:` |

**A boundary worth stating to the client:** their board carries their product. Work that exists only
to test the factory runs against a test-bench project of ours, and a card labelled `factory-test` is
**refused** on a board that has not declared it accepts one (ADR-0027) — refused at the door, with
the reason written on the card itself.

The decisions behind all of this are in the ADRs: **0018** (roles), **0019** (the product role and
the requirements repo), **0020** (the tech lead on call), **0021** (operational memory), **0022**
(provider agnosticism), **0024** (conversational memory), **0025** (acceptance), **0026** (shared
vocabulary), **0027** (the client's board is not a test bench), **0038** (the panel is the
reference surface and a channel is an add-on).
