# ADR 0066 — The talk is free, the act is deterministic

- **Status:** **Accepted.** The code that obeys it is being built: what stands today between a role's
  words and the person is taken out first.
- **Date:** 2026-12-20
- **Relates to:** ADR-0061 (a role is a session with tools), whose third decision this carries to its
  end; ADR-0060 (what its audience may hear).

## Context

A model is probabilistic. Code put around it to watch what it writes does not change that: each check
refused ordinary messages too, each refusal asked for another check, and the conversation got worse as
the code grew. What must never go wrong is not a sentence. It is an act.

## Decision

1. **It holds for every role that is a model:** the product owner, the tech lead, and any that comes.
2. **What the role writes reaches the person as it wrote it.** No code reads it again, refuses it, cuts
   it or sends it back.
3. **Everything that is an act goes through a tool:** code, the same every time, and recorded. A yes
   performs exactly what was shown.
4. **At the end of each reply a hook shows the receipt of what really happened**, made from that record.
   With no act there is no receipt.
5. **Somebody who does not like the form of an answer** is remembered as that person's preference or, when
   many say the same, one line of the instructions changes. Never the code.

## Consequences

- A role may still write a sentence that is not true. The person sees under it what was done and what was
  not, and answers it in their next message, as in any conversation.
- A better conversation comes from the model and its harness as they are updated, from the instructions,
  and from memory.
