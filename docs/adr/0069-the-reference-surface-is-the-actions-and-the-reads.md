# ADR 0069 — The reference surface is the action catalogue and the typed read models

- **Status:** Accepted (2026-12-24, #272)
- **Date:** 2026-12-24
- **Amends:** [ADR-0038](./0038-the-platform-is-complete-channels-are-add-ons.md) D1.
- **Relates to:** [ADR-0039](./0039-the-action-layer.md) (the action layer),
  [ADR-0059](./0059-the-react-panel-replaces-panel-html.md) (the React panel, in a repository of its
  own, reads the public contract only), #22 (the default front end is a module on the API contract).

## Context

ADR-0038 D1 names the panel as the reference surface: whatever a human can do, they can do there,
and a capability that exists only in a channel is a capability the platform does not have.

Two records since made the panel one client among possible others. ADR-0039 writes each thing a
human can ask of the factory once, in the action catalogue, for every transport. ADR-0059 moves the
panel to a repository of its own, on the public contract alone: the catalogue, the typed reads under
`/api/v1/` and the streams. It leaves D1 standing (D9), so HTML can leave the core's tree without
this record. What D1 still says wrongly is where the platform is whole.

## Decision

### D1 — The reference surface is the contract; the front end is its reference client

**The platform is whole at the action catalogue and the typed read models.** Whatever a human can do
is a catalogued action, and whatever they need to see to do it is a typed read of the API
([the front-end API](../reference/the-front-end-api.md), [`openapi.json`](../reference/openapi.json)).
A capability that exists only in one front end, or only in a channel, is a capability the platform
does not have.

**The front end the project ships is the reference client of that contract.** It uses nothing
another front end could not (ADR-0059). What it cannot do through the contract is a gap in the
contract, closed in the core.

### D2 — The distribution still ships a UI

A stranger who installs the distribution with its compose file gets a UI, and answers every question
the platform asks them in it. ADR-0038 D1's testability claim holds through that client: the product
is exercised end to end with no vendor's chat app.

The distribution is the compose file, not the core image: from the switch of ADR-0059 the compose
file starts the panel as an image of its own. The core's wheel and images still carry the former
page, which that compose file turns off, until BeeverForge/beeverforge-panel#21 deletes it (ADR-0059
D1 and D7). From then on a core run without the compose file serves the API and no page.

## What this does NOT mean

- **Not an optional UI.** A distribution with no UI would not meet D2.
- **Nothing else of ADR-0038 moves.** D2 (a wait is a question) and D3 (channels are transports)
  stand.
- **Not a claim that the contract is already complete.** It is the rule a gap is measured against.

## Consequences

**Good.** A front end of one's own is a first-class client, and a missing read or action is a defect
of the core rather than a choice of one screen.

**Costs.** "Can a stranger answer this in a UI?" is now a question about two things, the contract
and the client shipped with it, and the second lives in another repository.
