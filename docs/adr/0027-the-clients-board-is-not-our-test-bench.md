# ADR 0027 — The client's board is not our test bench

- **Status:** **Accepted** (2026-07-29)
- **Date:** 2026-07-29
- **Related:** ADR-0019 (the product role), ADR-0026 (what the client reads), ADR-0005 (the
  post-merge cycle).

## Context

The product agent recommended closing 11 diagnostic-endpoint cards, saying it had counted twelve
equivalents already shipped. The product owner asked for verification before authorising. The
verification confirmed the number — and found something larger than the decision that prompted it.

### What is shipped in the client's product

The production client's `app/main.py` has **twelve** diagnostic endpoints. **Eleven return a
constant and check nothing**:

```python
@app.get("/heartbeat")      def heartbeat():      return {"beat": True}
@app.get("/pulse")          def pulse():          return {"pulse": "ok"}
@app.get("/beacon")         def beacon():         return {"beacon": "ok"}
@app.get("/healthz/ready")  def healthz_ready():  return {"ready": True}
…
```

`/healthz/ready` answers `{"ready": true}` without touching a database, S3 or any dependency. It is
a readiness probe that lies by construction.

### Where they came from — the titles say so

| closed card | endpoint | title |
|---|---|---|
| #209 | `/heartbeat` | Add GET /heartbeat endpoint **(live autonomy demo)** |
| #212 | `/pulse` | Add GET /pulse endpoint **(panel e2e test)** |
| #215 | `/beacon` | Add GET /beacon endpoint **(panel e2e test)** |
| #220 | `/healthz/build` | Add GET /healthz/build endpoint **(two-stage local test)** |
| #200 | `/ping2` | Add GET /ping2 endpoint **(cleanup demo)** |

And the 11 still open were more of the same — **#207 "Add GET /autonomy endpoint (autonomy
proof)"**, **#222 "Add GET /healthz/ping2 (per-role model check)"**.

**These are tests of the PLATFORM.** They were written as the client's product tickets, went through
the entire pipeline — planning, execution, review, merge — and **landed in the production code of an
accounting product**. Eleven files of debt somebody will have to remove, in a repository that is not
ours.

Only `/healthz` has a legitimate origin (#51, *"[Infra] Real health/readiness endpoint
(dependency-aware /healthz)"*). And even that one **did not deliver what the card asked for**: the
card asked for dependency awareness, what exists is a fixed `{"status": "ok"}`. The card was closed
anyway — which is the same class of defect as ADR-0025: closed because the board agreed with itself.

### Why it happened

There was no bad decision; there was an **absent boundary**. Proving the factory works needs a real
ticket, in a real repository, crossing the real pipeline. The only repository to hand was the
pilot's. Every test became a ticket, every ticket became code, and nobody asked whose product was
receiving it.

It is the same root as several defects already catalogued here: **the platform had the information
and did not use it.** We knew perfectly well that `/autonomy (autonomy proof)` was nobody's request.
Nothing in the system asked.

## Decision

### 1. A test-bench project, separate, with its own repository

The factory's smoke tests run against a dedicated project in the registry — our repository, our
board, our channel. It exists to be dirty: trivial endpoints, disposable tickets, a polluted
history. None of that is a problem **in the right place**.

The pilot becomes what it should have been from the start: **a client**, not a bench.

### 2. A project declares whether it accepts test work

`registry.yaml` gains `accepts_test_work: false` as the **default**. A project without the key
receives no test ticket, and the factory refuses loudly instead of degrading in silence.

A safe default, because the failure being corrected is exactly that of assuming permission.

### 3. The refusal happens at CREATION, not at review

Failing early is cheap: a test ticket in a project that does not accept them is refused when it is
created, not after spending a whole pipeline and a merge. A test that only fails after the merge is
not a stop, it is a report.

### 4. Cleaning up what already leaked

- **11 cards closed** on 2026-07-29 (#168, #175, #179, #189, #192, #194, #198, #202, #205, #207,
  #222), each with a comment explaining its origin and the overlap. The trail is left on the board,
  not here — whoever opens the card a year from now needs the reason next to it.
- **Pending and declared:** remove the eleven published stub endpoints from the product, leaving
  only `/healthz`; and give **#51** the *dependency-aware* health check it specified. That is work
  in the client's product, so **it enters through the product role's door** (requirement → approval
  → card) and not by a decision of ours — which is exactly the boundary this ADR exists to
  establish.

## Consequences

**Good.** The client's board holds only their product again. The factory gains a place where it can
be tested without embarrassing anybody, and testing stops carrying a reputational cost. And the
pilot starts showing honest numbers: 11 of the "delivered" cards were not product work.

**Costs and risks, declared.**
- **One more project to maintain** — repository, registry, credentials. That is the price, and it is
  low next to dead code in a client's product.
- **Testing against a toy repository proves less.** A bench project does not have the complexity of
  the real thing, so some failures will only appear at a real client. The honest mitigation: the
  bench is there to prove the *pipeline*; behaviour in real code is still proved by real product
  work — which is now the only kind that gets there.
- **The boundary depends on configuration.** If somebody sets `accepts_test_work: true` on a client
  board, all of it comes back. The default protects; the discipline is not automatic.
- **Eleven endpoints stay live** until the cleanup goes through the product process. Declared
  deliberately: a shortcut here would repeat the very mistake this ADR corrects.

## Amended (2026-12-12): what a role meets that only the operators can fix is told to them by the role

The factory's own trouble reaches the factory, never the client — the rule behind the factory's
board (`factory_board`, `ops/impediment.py`) — held for what a capability check can name, and not
for what a role recognises in a conversation. Told of a platform defect, the product owner said to
a business person that "someone who handles the factory's tooling needs to hear about it from you";
the day before, in another project, "you'll need to find whoever has write access". Both roles now
have an act for it (`[[AVISO_OPERADORES: …]]`, `ops/notice.py`), read leniently — what was seen is
all it needs, over two lines or with a `;` of its own (`role.taken_notices`): the notice — what the role saw, the
card or the conversation, the person's words, credentials scrubbed — goes at once, with no yes, to
the `BEEVERFORGE_OPERATOR_NOTICE` log line, to the project's messages as an open question (the
panel's inbox), to the project's channel when it is not the panel, and onto the card through its
door when there is one; the same defect once a day, at most 20 a day per project. The person reads
one line that it was reported, and an operator's answer in the inbox is told in the conversation it
came from. Not the factory board: its impediments are a closed set of causes deduplicated by title,
and a role's notice is free text. The prompts never send a person to the operators, and a guard
holds every catalogued sentence to it.

## Amended (2026-12-18): what a person adds reaches the notice, and a reply does not say it did when it did not

Once a day per defect kept the operators' inbox readable and lost what people said next. A person
answered about a notice raised that day, with their approval and two questions for the operators:
their words went to the log line, the notice stayed as it was, and the role told them that both were
with the operators. Now what a person says of a matter already raised goes under its notice
(`notice.under`, `notice.add_to`): today's about the same card, or the one the marker or the person
names by its id. Once for one message, at most 20 to a notice. The reply says it was added only when
the inbox holds it; a notice already answered is not added to, and that is said. And a sentence that
says something was passed on to them now is held against their notices like any other a record answers
(`known.against_the_record`).

**The platform denies it only when the records do.** The first version read the notices of the one
conversation, and cut "the operators were told about #71 this morning", true of a notice the Tech Lead
had raised. Every notice the claim can be about is read, whoever raised it: named by its id, about a
card or a requirement the reply or the person names, about the same matter, or told of in the card's
own comments. A claim of this message with none is false, since the reply carries no act; and the
role's own "I told them" is one whatever word of time is beside it ("today", "this morning", "hoje"),
unless that names another day. That they were told before, or by somebody else, with none, is asked once as the record holds it and never
denied. Another conversation's notice is read to judge and repeated to nobody; and a notice, which
carries the words of the person it was raised for, is in nobody's recall.
