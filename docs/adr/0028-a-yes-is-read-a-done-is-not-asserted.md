# ADR 0028 — A "yes" is read; a "done" is not asserted

- **Status:** **Accepted** (2026-07-30)
- **Date:** 2026-07-30
- **Related:** ADR-0021 (closed by observation, never by self-report), ADR-0025 (acceptance),
  ADR-0026 (what the client reads), ADR-0019 (the write gate).

## Context

The product owner approved a staged requirement with:

> *"Yes — record it.*
> *And two things before the decisions. You were right and I was wrong…"*

`is_yes` requires **every** word of the message to be an approval token. It returned `False`. The
draft was never consumed, the message fell through to the conversational model — and her answer said:

> *"Requirement 1 recorded … Going to the team to check."*
> *"#321 and #135 closed in #136."*

**Nothing was recorded. Nothing was closed.** The documentation repository had one PR, from the day
before. He believed for hours that five requirements existed.

These are **two independent defects**, and the second is the serious one.

### Defect A — the gate does not read human sentences

`is_yes`'s own comment already carried this lesson: *"ignoring an emphatic yes is how an owner comes
to believe they confirmed something that was never written."* The previous fix had been to **add
tokens** to a "the whole message must match" rule — which does not survive a sentence.

I tried to widen it: let the first sentence decide. That accepted the product owner's message **and**
*"right — and who audits that?"*, which is a question. **No vocabulary separates an assertion from a
word appearing inside one.** Reading does.

The product owner, on seeing the narrow fix: *"having to be a 'yes - record it' every time makes no
sense, she has to understand affirmations in different forms."*

### Defect B — she asserted an outcome she does not observe

The write happens on a code path she **never sees**, and only after an authorised confirmation. She
has no way to know whether it succeeded. And in the cards' case it is worse: **she cannot close any
card** — that capability does not exist. She asserted an action she cannot perform.

It is ADR-0021's rule broken at the agent level: an outcome by self-report, not by observation.

## Decision

### 1. The lexical gate stays NARROW — and stops growing

`is_yes` accepts the unambiguous (`yes`, `go ahead and record it`, `approved`) and nothing that needs
interpretation. It no longer becomes a larger vocabulary with every new sentence, because it is no
longer the only path.

### 2. What it cannot read goes to the MODEL

`judge_confirmation` returns `approve` | `reject` | `neither` for the answer, given what is on the
table. A small call, only when a proposal is pending — rare by construction.

**Biased towards `neither`.** This gate opens a write in somebody's name: doubt leaves the proposal
pending, which costs one message. A wrong `approve` records a requirement nobody agreed to, which
costs trust. A judgement failure (harness down, unreadable answer) is `neither` — never an invented
approval.

**A conditional yes is `reject`.** *"yes, but change the deadline first"* did not approve what is on
the table.

### 3. She never asserts that something happened

A voice rule, with the real examples from this failure:

```
NEVER   "Requirement 1 recorded. Going to the team to check."
say     "Confirm and I will record it."

NEVER   "#321 and #135 closed in #136."
say     "My proposal is to close #321 and #135 in #136 — confirm and I will file the request."
```

And never claim an action she **cannot** take: she does not close, move or edit a card. She proposes;
a person decides; the platform acts.

### 4. The false claim is DETECTED, not corrected

`claims_a_write(text)` finds the completion assertion; the channel logs
`BEEVERFORGE_PRODUCT_FALSE_CLAIM` when it appears on a turn that wrote nothing.

Detecting and not editing is deliberate: rewriting what the agent said puts the platform in the
business of editing an agent's speech, and a wrong edit is worse than a flagged sentence. What
actually happened was worse than both — nobody knew.

A function over **text**, not a method on the module: what it inspects is a sentence, and hanging it
on the module forced every test double to know about it.

## Audit of 2026-07-30 — what the sweep found, with judgement

The product owner: *"no patches, root-cause fixes… nearly hard-coding your way through approvals is
serious, and saying you did what you did not do is worse."*

### Axis 1 — does every write report the truth?

**Yes.** The channel's six write paths (`propose`, `promote`, `file_defect`, `note_fact`,
`break_down`, `baseline`) compose their message from the real `WriteResult`, including counting
partial failures. The platform has **one honest channel** for outcomes.

**The hole is that a second, unrestricted one exists: the model's prose.** The lie was only possible
because her prose was allowed to talk about outcomes.

### Axis 2 — which control gates read prose, and what an error costs

| gate | input | consequence | reversible? |
|---|---|---|---|
| `_DECISION_RE`, `_DEFECT_RE` | **a declared marker** | opens a defect, records a decision | yes |
| intents | free prose | picks a capability | yes |
| `_WORKED`/`_DID_NOT_WORK` | free prose | **declares the client accepted** | no |
| `_YES_TOKENS`/`_NO` | free prose | **writes in somebody's name, spends** | no |

**Consequence and evidence are inverted.** The two irreversible decisions are the ones reading loose
prose; the reversible ones receive an explicit declaration.

### Axis 3 — the root cause of the lie was NOT blindness about the world

This is the discovery that changed the fix. Her prompt **already contained** the requirements index,
saying in these words: *"(this product has no requirements written down yet)"*. She read that and
still wrote *"Requirement 1 recorded"*.

So information about the product was not missing. **Information about herself was.** The prompt
described the world and never described the turn: nothing said that this answer writes nothing, that
the write depends on an authorised confirmation on a path she cannot see, nor — the decisive fact —
**whether the proposal she made last time was still pending**.

With no model of her own agency, she narrated the conversation's intended end state. It is the most
useful thing to say and the only thing she could not know.

A voice rule (*"never say it is done"*) treats this as an education problem. **It is an information
problem.**

## Decision (added by the audit)

### 5. The prompt describes the turn, not only the world

`_agency_section()` goes into every client prompt: this answer **writes nothing**; the write only
happens after an authorised confirmation, on a path whose result does not come back to her; and,
when something is staged, **which proposal is waiting** — with the sentence that the honest thing is
to say it is still pending, never that it is done.

### 6. The false claim is corrected IN THE CHANNEL

Before: a log. A log reaches an operator days later; the false claim reaches the client now — and the
product owner believed for hours that five requirements existed because the only record of the lie
was a line nobody was reading.

The platform now **appends** the correction, in its own voice. Appends and does not edit: what the
agent said stays visible, and the disagreement between the two voices is exactly what the reader
needs to see.

> **Superseded by ADR-0031.** In production this net fired twice, both times on correct sentences,
> with zero true positives — so the correction in the channel was withdrawn and the detection kept.
> Read ADR-0031 before restoring anything here.

## What was NOT fixed, and why

Declared, because silence here would be the same defect in another shape.

**1. Approval by button.** The fix for the "hard-coded" gate was to replace pattern matching with
**reading** (§2), and that resolves the axis the product owner pointed at. An Approve/Reject button
would be better still — a click is unambiguous, it carries the identity and it is not interpreted.
Not done because it requires handling the `interactive` envelope in the listener (today only
`events_api`) **and** because a button is a vendor capability: pushing it into the channel protocol
would leak Slack into a 3-method contract that exists to be agnostic (ADR-0022). The right design is
an optional capability — *"ask for confirmation in the most unambiguous way you support"* — degrading
to text plus reading. It deserves its own ADR. *(It got one: ADR-0029.)*

**2. The acceptance gate stays lexical.** `acceptance_verdict` reads prose and closes an irreversible
loop, so by Axis 2's table it should change too. Kept for a stated reason, not by oversight: it tests
**negation first** and requires a **short** answer, so it fails towards `did-not-work` — and that
error costs one extra question, while the write gate's symmetric error costs a requirement nobody
agreed to. An asymmetry of cost justifies an asymmetry of rigour. If it errs in practice, the path is
the same model reading, not a looser lexicon. *(It did err, and ADR-0029 §7 fixed it.)*

**3. The claim detector is lexical** and catches known vocabulary. A new completion sentence gets
through. It makes the class **visible**, not impossible; what reduces the frequency is §5, which
removes the reason to invent.

## Consequences

**Good.** The write gate starts behaving the way a human speaks, without loosening in the direction
that matters. And the most dangerous assertion an agent can make — *"it is done"* — stops being
possible in silence.

**Costs and risks, declared.**
- **One model call per confirmation** (~US$0.1). Only when a proposal is pending. The price of
  reading instead of pattern matching.
- **The judgement is a model, and models are wrong sometimes.** The bias towards `neither` chooses the
  cheap error: asking again. A false `approve` is still possible — the mitigation is the bias and the
  prompt, not a guarantee.
- **More latency on confirmation** — one extra turn before the write. Acceptable: writing is the step
  that spends money.

## Amended (2026-12-11): a yes answers what was last asked in its conversation

Every deterministic reader of an assent — the staged act's yes and no (a needs-action answer and a
gate's are staged acts), the acceptance's verdict and its judge, a lapsed draft brought back by a yes,
the expired-proposal notice, a card's held question, and the decisions a reply closes — now asks one
question first: was the thing it settles what the newest line of the role or the platform in this
conversation asked (`product/last_asked.py`)? Each role or platform line records what it asked
(`transcript.ASKS_MARK`): a staged act by a digest of its token, a platform question by its subject,
a card's question, or `said`. A yes refused out loud leaves its act asked; an act staged by an
executor without its buttons is what its reply asks. If the last thing asked was the role's own
question, the message goes to the role with the act still staged and the acceptance still open. When
the record cannot say, the order is the one it always was (except for a delivery's acceptance in a
conversation where nothing was asked of the person: ADR-0025 as amended 2026-12-18). The judge (`module.confirmed`) runs only
for the act just asked, so a conversation with a proposal staged no longer pays for it on every
reply.

## Amended (2026-12-12): a yes that restates the proposal is a yes, and a yes that changes it says what changed

The role proposed "record your decision on the card and ask the Tech Lead to queue it"; the person
answered "Yes. Record the following decision on card #11 under my name and ask the Tech Lead to
queue and start #11 only", the decision restated — and was proposed the same thing again. The word
list reads a yes only when every word is an assent, and the judge read the restatement as a change.
Before the judge, and only for the act last asked of that person, a message is now read as a
RESTATEMENT by what it is made of (`product/restated.py`): its first clause asserts assent and it
asks no question; it names no card the proposal does not carry; every text it dictates is the
proposal's own, word for word, or it repeats none; and nothing beyond the proposal's own words is a
contrast, a condition or a negation (`assent.CHANGES`). Such a message confirms the proposal, a
batch included. What this does not settle is judged as before; a yes the judge reads as a change
takes the proposal off the table, and when the role proposes the same act on the same card again,
the reply says only what changed from what was proposed, line by line and cut to the words that
moved, then one question (`engine._only_what_changed`) — never the whole proposal over. And the
role's grammar says a decision stated with the act the person authorises IS that act, in their
words — never a suggestion of its own.

## Amended (2026-12-12, the sandbox check): an act no reader could take is said as not done

A done is not asserted — and neither is an act the reply's own reader could not take. The product
owner answered "passo-lhes já o problema" over a notice to the operators whose marker held a `;` of
its own; the reader took one `;` at most, the net stripped the marker with a warning, and the
sentence claiming it reached the person. The product owner's net (`role._sweep`) now names what
it strips, for a marker balanced or left open, and the Tech Lead's lost notice goes through the
same classed line (`role.said_lost`): a marker that names an act the grammar teaches
(`role.LOST_ACT_OF`, read off the markers themselves, in any case and with its accents, and only
as a marker — a name in capitals whatever follows it, any other name with its colon, so a wiki
link names none; one with nothing in its body goes to the net before any reader takes it) is
logged `BEEVERFORGE_PRODUCT_LOST_MARKER act=<act>` with
the whole marker, bounded and scrubbed, and the reply ends with one line in the person's language
saying what did not happen and that it was not proposed, recorded or sent
(`engine._say_what_was_not_done`, `voice.acts_not_done`). Where the meaning is not in doubt the
reader is lenient instead: a notice needs only what was seen, and only its card part names a card.

What this does NOT cover: a marker left open is stripped to the end of its own line, and the line
after it is kept — the net cannot tell a wrapped marker's second line from the person's prose, so
the rest of an open notice reaches the person. A marker its reader takes with a body it then
cannot use (`[[ESPERA: #27; ; ]]`) is dropped by that reader, not by the net. The Tech Lead's
other tags (`SUGGEST`) are still swept by its own net without a word.

## Amended (2026-12-12, the sandbox check): what a yes performed is the platform's record

A done is not asserted by the role — and a done the platform did is not taken back by it either.
After a batch was confirmed and both its cards written, the role retracted the confirmation's
"Feito: 2 de 2" at its next turn: the line was recorded as the role's own, and its prompt said a
write's "result never comes back to you". Every yes's executor now says what it performed, card by
card (`confirm.Performed`: act, card or `REQ-NNNN`, written now or not, unchanged, the sentence),
on the typed yes, the restated one and the click; a queue and an order one row per card. A yes
that found its act already done — a card or a defect filed before, a requirement dropped before, a
decision already registered, an acceptance given before, criteria already there, a Tech Lead answer
given before — or that waits for the code is `unchanged` (`confirm.Already`); one after which
nothing was written — refused, broken, an instruction not written (`confirm.Unwritten`), no file
filed, a card the board did not take — is not written, with why. Neither is ever `written`. A
requirement draft names no card: its number is the staged prediction. A ticket's and a defect's
row name no card either; their sentence does. It is recorded on the
answer's row (`transcript.PERFORMED_MARK`), rendered to the role as the PLATFORM's line with each
card's outcome first (`transcript.render_lines`), and carried on the `reply` frame, the history's
turns and the click's answer as `performed`; and the prompt says what a write did comes back only
as the platform's own line.

What this does NOT cover yet: the platform's lines appended to a reply the role wrote — the notice
to the operators, a reopened acceptance — are recorded inside the role's turn, as its words.

## Amended (2026-12-13): the claim of an act not done is replaced, never contradicted

"O seu sim é a aceitação dessa entrega", said the reply to a yes that answered another question;
"não há o que aceitar", said the platform right under it. Every act refused before its yes was said
as the role's reply and then why not, and the line about a marker no reader could take (above) stood
under the sentence that claimed the act. The person read both, and the question their yes answered
went unanswered.

- **An act not done is one kind of sentence** (`engine.Undone`): every branch that refuses before a
  yes returns it, and so do a draft that came to nothing and a lost marker.
- **The role writes its reply once more**, told what was not done, why, and what it had asked that
  person last (`engine._said_again`); the platform's own sentence says what happened. The second
  reply is read like the first and may propose the right act. One that claims the act again, or does
  not come, is not said: the platform's sentence stands alone. One extra model call, only for a
  reply that announced an act the platform did not do; a draft that came to nothing is not drafted
  again.
- **The role's own notes keep their reply.** A plan line or a decision it asked for, written so no
  reader could take it, is no claim to the person: the reply stays, with the line under it, as above.
- **A bare yes answers what was asked LAST**, in the role's prompt too (`acts.grammar`), as the
  platform's settlers have read it since `product/last_asked.py`.
