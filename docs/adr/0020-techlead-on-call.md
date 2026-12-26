# ADR 0020 — The tech-lead is on call: classify by remedy, resolve what it can, speak while doing it

- **Status:** **Accepted; shipped.** Supersedes no ADR — it changes what "impediment"
  means in ADR-0010 and extends ADR-0015 from diagnosis to remediation.
- **Date:** 2026-07-27
- **Relates to:** ADR-0010 (park on any impediment — narrowed here), ADR-0015 (the tech-lead's
  diagnosis — extended), ADR-0012 (the rate-limit pause and resume — the proven precedent this
  generalises), ADR-0013 D4 (the effort budget — the shape a retry budget takes), ADR-0019 §6
  (requirement-caused parks belong to the product role).

## Context

On 2026-07-26 job #478 stopped because GitHub throttled the App installation. Throttling is the most
trivially self-healing failure a system can have: the window resets, and the same call succeeds. The
factory instead treated it as an impediment, parked the ticket, held the single-line floor for
**eighteen hours**, ran nothing else, and told nobody — the one Slack message for a park was a side
effect of a diagnosis that could not run, so the channel stayed silent.

Every part of that is a symptom of one thing: **the tech-lead reports, it does not resolve.**

It has four capabilities — size, advise, diagnose, chat — and all four are invoked by something
else. It never watches, never retries, never fixes. When a job stops it writes a good paragraph and
leaves. That is not a tech lead; it is a status report with a vocabulary.

And this is not a polish item. What the platform sells is that work continues without a developer
standing over it. A factory that stops all night on a rate limit does not fail to be clever — it
fails to be trustworthy, which is the only thing anybody is buying.

## Decision

**Classify every failure by WHAT RESOLVES IT, resolve the classes the factory owns, and say so while
doing it. A human is asked only for what a human can actually change.**

### 1. The taxonomy is the remedy, not the symptom

Today's classification is symptom-shaped and mostly implicit: `rate_limit` pauses and auto-resumes,
`auth` rotates a token, and everything else becomes an impediment for a person. The classes that
matter are the ones that differ in what fixes them:

| class | example | who resolves it |
|---|---|---|
| `transient` | API throttling, a network blip, a busy runner | **the factory** — wait the window, retry |
| `credential` | one token revoked or exhausted | **the factory** — rotate; escalate only if the whole pool is bad |
| `environment` | a missing permission, a broken image, a wedged dependency | a human, named, with the specific thing to change |
| `requirement` | the ticket is ambiguous or contradicts itself | the **product** role (ADR-0019 §6) |
| `code` | the change is genuinely wrong | a human engineer, with the diagnosis |
| `unknown` | it cannot tell | a human, told plainly that it cannot tell |

**`unknown` never degrades toward retry.** Retrying a failure nobody understands is how a token pool
gets burned on something structurally broken, and how a loop looks like progress. The bias is
always toward escalation, exactly as `observed` never degrades to `accepted` and `learned` never to
`confirmed`.

### 2. A cheap retry and an expensive retry are different decisions

This is the distinction that keeps autonomy from becoming spend.

- **Waiting costs nothing.** A throttled API call retried after its window consumes no agent, no
  tokens, no money. The bound here can be generous.
- **Re-running an agent costs a full pass.** A flaky gate, a failed execution, a timed-out run — each
  retry is real money, and three "helpful" retries on a ticket that was never going to pass is how a
  factory quietly triples its bill.

So the budget is per class, not global, and an expensive retry is always the smaller number. A
remedy that has not worked twice is not a remedy; it is a loop with a good story.

### 3. It watches the floor

Being invoked is not being on call. A schedule — the same shape as the product role's sweep — looks
for what no single diagnosis can see:

- a park nobody has answered for hours, holding the floor
- the floor idle while TO-DO is not empty
- the same failure recurring across different tickets, which is a systemic cause wearing three
  ticket numbers
- a job running far beyond its peers

The split with the product role is clean and worth stating: **she watches the BOARD, he watches the
FLOOR.** She cares whether the right things are queued; he cares whether the machine is moving.

### 4. It speaks while it works

"Isso é throttling do GitHub — tento de novo às 03h40" is the difference between a factory that
looks broken and one that is visibly handling something. A channel that goes quiet during an
incident teaches people to go and check the panel, which is the habit this whole layer exists to
remove.

And the inverse: when it gives up, it escalates with what it TRIED. "I retried twice after the
window and the limit is still exhausted; the App installation looks capped" is actionable.
"Impediment: box failed" is not.

### 5. What it may never do

- Resurrect work a human skipped. A person who pressed Skip has decided.
- Retry anything classified `unknown`, `code`, or `requirement`.
- Exceed its budget, silently or otherwise — an exhausted budget is itself an escalation.
- Touch production. Releases stay human-authenticated (ADR-0001 D-12), and nothing here changes it.

### 6. What "impediment" now means (narrowing ADR-0010)

ADR-0010 said: park on any impediment. That was right against the failure it was written for — jobs
completing while quietly abandoning a ticket. But "any non-progressing outcome parks" turned out to
include a class the factory can resolve alone, and parking those is not strictness, it is idleness
with paperwork.

The rule becomes: **park on any impediment the factory cannot resolve itself, and resolve the rest —
visibly, bounded, and never in silence.** Single-line strict is preserved: the floor is still held
by exactly one ticket, and a ticket still never completes without either progressing or parking.

## Consequences

**Good.** The most common stoppages — throttling, a bad credential, a transient runner failure —
stop consuming a human and stop consuming a night. The channel shows work being handled rather than
work having stopped, which is the thing a buyer is actually paying for. And the escalations that do
arrive are worth reading, because they are the ones nothing automatic could fix.

**Costs and open risks.**
- **Classification will be wrong.** Wrong toward retry wastes money and delays a real escalation;
  wrong toward escalation wastes a person's attention. The bias is deliberate and asymmetric, and
  the cheap-first ordering means the common misclassification costs a wait rather than a bill.
- **A retry loop is a spend loop.** Budgets are per class and every attempt is recorded; an
  exhausted budget escalates rather than resetting. This is the risk to instrument first.
- **New workflow commands need `patched()`.** Retries live in the durable workflow, which already
  carries jobs in flight — this codebase has been bitten by that before.
- **Recurrence detection needs memory across tickets**, which is a new read of the journal. Same
  shape as the product sweep's, and the same failure mode if it silently fails: it stops noticing
  patterns while appearing to work.
- **A confident wrong remedy is worse than no remedy.** "I fixed it" followed by the same failure is
  how an operator learns to ignore the channel. Every action says what it did and what it will do
  next if that fails.

## Amended 2026-12-09 (lot 3, slice S5(b), #1026, #1027)

- The tech-lead sees the whole factory, not one stopped card. Its facts carry the TO-DO queue with
  each card's start verdict (`product/readiness.py`, read through a seam that answers "nothing is
  known to stop" where that check is absent), what each queued card waits for, what each stop holds
  behind it, and the product's record (requirements, decisions, the domain's facts, documents)
  mounted like the knowledge bundle. It looks in that record before it says it does not know; a
  file it could not read is a named gap, never an absence.
- It speaks first, in the round, about two more situations, once each and not again until they
  worsen: a stop that holds three or more queued cards (`held-queue`), and a queued card that will
  stop when it starts (`will-stop`).
- "The strongest action it takes is to press the button a human would have pressed" stands, with
  one more door: when a person asks in the chat, in words, for an action on a card, it performs it
  through the action layer (ADR-0039) with that person's own credential (see ADR-0039).

## Amended 2026-12-09 (#1032)

- The product owner SEES the board and has no power to put a card in To do; the Tech Lead says what
  is ready. A person asks it to queue a backlog card or to move a queued card before or after
  another one (`product_ask_queue`, `product_ask_reorder`), and it answers in place, in the project's
  language, with ITS authority (an admin of the floor named `techlead`) and never the asker's: the
  moves go through the same door the panel's buttons use (`card_move`) and the board's own ranking.
- To queue, the Tech Lead runs the start check (`product/readiness.py`, with the project's gates, as
  its seam does for the queue). A ready card is queued and its number in the queue is said; a card
  that is not ready is refused with the plain reason. A card the check could not judge is neither:
  when the check did not run, or ran without the project's gates because the manifest could not be
  read (`sight.judge` leaves it out of `judged`), the card is refused as not checked and never
  queued, and the board read shows it as not checked, never as ready (amended 2026-12-12, review
  of #1059). What only a person can settle (a criterion no
  check proves, material the builder cannot open, a manual verification nobody accepted) goes first
  through the ask-first flow of ADR-0048, and becomes a needs-action conversation.
- A reorder is refused, with the reason, when the card would go before one it waits for or after
  one that waits for it; otherwise it is applied to the To do column.
- Every request and its answer is kept in the ledger (`TL_REQUEST`, bounded, closed in the breath it
  is answered) and listed newest first (`product_requests`). An ask counts as in flight only while
  it is recent.
- The `will-stop` finding is also a conversation: a queued card failing the start check on
  something only a person can settle opens a `soon` needs-action session (ADR-0048), once per card
  and situation, and the session is settled when the card starts or the block clears.

## Amended 2026-12-11 — a person's comment on a card is answered on the card

People were told "say it on the card — a job that resumes reads its comments", wrote their decision
there, and nobody answered. The Tech Lead's hourly round now answers every comment a person writes
on a card (`techlead/comments.py`), once, on the card, in the comment's language: a comment that
lifts a hold — the card's last run ended without delivering, and a person spoke after it, the rule
the start door counts by — has the card asked for the queue through the start doors, and the reply
says the answer; any other comment is answered by the Tech Lead's own read of the factory, told to
say what it understood, what it changed or that it changed nothing and why, and what happens next;
a comment on a card whose job waits on a person stays that park's answer. The platform's own
comments are never answered, and the Tech Lead's replies carry a marker so they are never answered
either and the card read shows them as the Tech Lead's (`role: "techlead"`). One reply per comment,
by the comment's id (its author, time and words), kept in the ledger (`TL_COMMENT`); a round reads
the threads of the cards updated in the last three days and answers at most `MAX_PER_ROUND`, and
logs what it left (`BEEVERFORGE_TL_COMMENTS_LEFT`). The card read says whether this happens at all
(`comments_answered`, `comments.answered_here`): true when the project's rounds are on — the
hourly watch that answers runs, whether or not its pickup is (amended 2026-12-13) — and false
otherwise, so a page promises "the Tech Lead will answer here" only where a reply will come, and
never against an older core, which serves no such field.

## Amended 2026-12-26 — a closed card gets no answer, and a first look answers nothing old (#1682)

A deployment moved from a release that answered no comment to one that does. Its first look read
seven days of comments and wrote 157 of its own on 63 closed cards in twelve minutes, and turning
the project's rounds off did not stop the answers already waiting.

- **A comment on a closed card is passed over.** It gets no note, no answer and no act, and the
  ledger keeps it as `closed`. The card is read when the comment is found, before the answer is
  worked out, and again just before anything is posted.
- **The first look a deployment takes at a project starts at that moment**, kept in the project's
  journal directory (`comments-from`). Nothing written before it is answered, after a restart either.
  A deployment whose ledger already holds answered comments has looked before, and still finds what
  came while its worker was stopped.
- **Turning a project's rounds off ends its answers that wait for their turn**, with nothing posted.
  An answer already worked out is still posted, because what it says was done.
- The card read says `comments_answered: false` for a closed card.

## Amended 2026-12-12 — the reply on a card held at a gate says what holds it and who releases it

"A comment on a card whose job waits on a person stays that park's answer" was one fixed sentence:
"Its job is stopped and waits on a person: the job reads your comment when it is answered, and
nothing else changed". A person who called a card stuck and pasted its pull request's description
was told that, which named neither the gate nor a door, and told somebody the job had asked nothing
that the job would read them. The reply now reads the gate from the job's state as the engine gives
it — `view.job_detail`: what it waits on (`action`), the note it left, the review's reading — and
says, in the comment's language, what holds the card in one sentence from that reason, who releases
it with the exact words they can say to the Tech Lead (`merge #N`, `adjust #N: …`, `discard #N`,
`resume #N`, `skip #N`, or the card's production approval), and whether it frees itself (a merge
the policy makes once the checks pass, a usage limit that resets) or waits for that answer
(`comments.held_reply`). A gate that cannot be read still says what the job waits on and the words.
