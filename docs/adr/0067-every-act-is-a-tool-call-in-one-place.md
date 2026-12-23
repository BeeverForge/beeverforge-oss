# ADR 0067 — Every act is a tool call, and the tools live in one place

- **Status:** **Accepted.** The move to one folder is being built.
- **Date:** 2026-12-20
- **Relates to:** ADR-0061 (a role is a session with tools), ADR-0066 (the talk is free, the act is
  deterministic).

## Context

Some acts were decided by code that compared a person's sentence with a list of phrases: written another
way, the same request was not understood. And a role's tools grow with its work: spread over the code,
whoever has to change one has to look for it.

## Decision

1. **A role acts only by calling a tool.** This holds for the product owner, the tech lead and any other.
   No other code decides, from what somebody wrote, that there is something to do.
2. **All the tools live in one folder, `beeverforge/roles/tools/`, one file per act.** Everything about the
   act is in that file: what it does, who may, whether it is done at once or shown first, the code and the
   receipt.
3. **No list of words decides what a person or a model meant.** Code reads only what has a fixed format,
   such as a test report or the number of a card.
4. **To add or change an act,** one changes that file and one line of the role's instructions. Nowhere
   else.
5. **`docs/TOOLS.md` is made from that folder** and shows what each role can do. A test fails when a tool
   lives outside it, or when the page is out of date.

## Consequences

- It holds for the session form of the roles (ADR-0061). The classic form keeps its own code until it is
  deleted, and nothing of this is built into it.
- The harness understands a sentence, however it is written; the code answers for what was done.
