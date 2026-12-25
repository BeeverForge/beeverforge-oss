# Architecture Decision Records

Short, numbered documents that capture a significant technical decision: its
context, the decision itself, and the consequences. One file per decision, and
the file says the decision **as it stands**: when a decision moves, edit the ADR
in place and say where it moved with a dated note that names the pull request
(`**Amended (2026-09-06, #73):** …`, as ADR-0046 does — at the point of the change,
or in the header when the whole decision shifted). Git keeps the history; the reader
should not have to. A NEW ADR supersedes an old one only when the decision is
reversed, not refined. (House style settled 2026-09-07, after two shapes had grown
side by side: an "Amended by" header with the body untouched — ADR-0032, which
predates the rule and keeps that header until ADR-0047's refinement is folded into
its text — and a body edited with no note, which was ADR-0046 until it got one.)

| # | Title | Status |
|---|---|---|
| [0001](0001-foundational-conceptual-model.md) | Foundational conceptual model of the platform | Accepted |
| [0002](0002-task-sizing-and-execution-budget.md) | Task-sizing gate & execution budget | Accepted |
| [0003](0003-autonomous-merge-on-current-base.md) | Autonomous merge on the current base | Accepted |
| [0004](0004-ci-aware-autonomous-repair.md) | CI-aware autonomous repair | Accepted |
| [0005](0005-post-merge-deploy-watch.md) | Post-merge deploy watch | Accepted |
| [0006](0006-review-repair-loop.md) | Bounded review-repair loop (1 attempt) | Accepted |
| [0007](0007-floor-frees-at-merge.md) | The floor frees at merge, not agent-done | Accepted (partly superseded by 0010 and 0065) |
| [0008](0008-on-demand-e2e-ticket.md) | On-demand e2e via a labelled ticket | Accepted |
| [0009](0009-durability-and-resilience-hardening.md) | Durability & resilience hardening (post-audit) | Accepted; shipped |
| [0010](0010-single-line-strict-park-on-impediment.md) | Single-line strict: park on any impediment (revises 0007) | Accepted; shipped (the slot a parked job held, and the automatic skip: superseded by 0065) |
| [0011](0011-suppression-repair-and-reviewer-vetted-pragmas.md) | Suppression-repair in the sandbox + reviewer-vetted coverage pragmas | Accepted; shipped |
| [0012](0012-perfect-resume-after-pause.md) | Perfect resume after a rate-limit pause (token visibility + honoured backoff + session resume) | Accepted; shipped |
| [0013](0013-preflight-sizing-effort-budget-recovery.md) | Pre-flight sizing gate, autonomous split, ticket effort budget, stuck-recovery | Accepted; shipped (P1–4) |
| [0014](0014-single-agent-execution-and-advisory-review.md) | Single-agent execution + advisory review (frontier-default, still agnostic) | Accepted; shipped |
| [0015](0015-tech-lead-diagnosis-and-slack.md) | The tech-lead: impediment diagnosis + Slack (one brain, two triggers) — chat is now an add-on's (ADR-0038) | Accepted; v1 shipped |
| [0016](0016-slack-actions-authorization.md) | Acting from Slack: read for all, write behind an allowlist — chat is now an add-on's (ADR-0038) | Accepted; v3 shipped |
| [0017](0017-knowledge-layer.md) | The Knowledge Layer: a derived, verifiable map the agent may not trust blindly | Accepted; Phase 1+2a shipped; on by default since ADR-0035 |
| [0018](0018-harness-roles.md) | Three harness roles: executor, reviewer, techlead | Accepted; shipped |
| [0019](0019-product-role-and-requirements-repo.md) | The product role: requirements are authored documents, in their own repo | Accepted; core implemented |
| [0020](0020-techlead-on-call.md) | The tech-lead is on call: classify by remedy, resolve what it can | Accepted; shipped |
| [0021](0021-agents-that-follow-through.md) | Agents that follow through: the open loop as the unit of memory | Accepted; shipped |
| [0022](0022-provider-seams.md) | Provider seams: an axis is agnostic when it is BORN with two | Accepted; shipped |
| [0023](0023-derive-dont-cache.md) | The map is derived, not learned: generate it where the checkout is (revises 0017) | Accepted |
| [0024](0024-conversational-memory.md) | Conversational memory: the thread is the unit, the raw log is sacred | Proposed (§1 amended 2026-09-24 by ADR-0051: the raw log is partitioned by product; §4 and §5 amended 2026-09-24 by ADR-0053: retrieval, lexical first, with time as data) |
| [0025](0025-delivery-closes-with-the-client.md) | Delivery closes with the client, not with the board | Accepted (implemented 2026-07-29) |
| [0026](0026-shared-vocabulary-beats-an-invented-word.md) | A word the reader already has beats one you invent | Accepted (implemented 2026-07-29) |
| [0027](0027-the-clients-board-is-not-our-test-bench.md) | The client's board is not our test bench | Accepted (2026-07-29) |
| [0028](0028-a-yes-is-read-a-done-is-not-asserted.md) | A "yes" is read; a "done" is not asserted | Accepted (2026-07-30) |
| [0029](0029-a-click-is-not-interpreted.md) | A click is not interpreted | Accepted (2026-07-30) |
| [0030](0030-what-the-parallel-audit-found.md) | What the parallel audit found, and the inversion it exposed | Accepted (2026-07-30) |
| [0031](0031-observing-is-not-correcting.md) | Observing is not correcting: when the safety net becomes the damage | Accepted (2026-07-30) |
| [0032](0032-the-requirement-cycle-happens-in-the-channel.md) | The requirement cycle happens in the channel; merging is not agreeing | Accepted (2026-07-30) |
| [0033](0033-decision-kernel.md) | The lifecycle decides in pure code; the engine only executes | Proposed (design only — no code changes with this ADR) |
| [0034](0034-extension-model.md) | Providers stay in-process for now, and the door stays open by a test | Accepted; the in-process step is decided (addendum 2026-08-26: entry points on every axis and on the role axis are the extension mechanism; the out-of-process door stays open by the guard, its trigger unchanged) |
| [0035](0035-knowledge-layer-on-by-default.md) | The knowledge layer becomes the behaviour, not an experiment | Accepted (2026-08-02) |
| [0036](0036-cross-repo-ordering.md) | Ordering across repositories: the product declares it, the floor enforces it | Proposed (design only) |
| [0037](0037-the-box.md) | The box: the client's image, an injected toolbox, and a proof before any pickup | Accepted |
| [0038](0038-the-platform-is-complete-channels-are-add-ons.md) | The platform is complete on its own; channels are add-ons | Accepted |
| [0039](0039-the-action-layer.md) | The action layer: what a human can ask the factory to do, written once | Accepted |
| [0040](0040-the-core-runs-on-the-clients-own-machines.md) | The core runs on the client's own machines; a cloud is an add-on | Accepted |
| [0041](0041-facts-are-files-not-a-protocol.md) | The roles read facts as files, not through a tool protocol | Accepted; superseded by 0061 for the conversation roles |
| [0042](0042-the-backfill-has-four-inputs.md) | The backfill has four inputs, and a legacy system is the product | Accepted for the thesis and input 2 (the code's history, shipped); inputs 3 and 4 proposed |
| [0043](0043-the-distribution-is-a-published-image.md) | The distribution is a published image, and one compose file both installs and builds | **Accepted** for the shape (published images on GHCR, one compose file carrying both `image:` and `build:`, the tracked default `main` against a pinned install) (addendum 2026-08-31: the base layer is a FOURTH published image — the v0.1.0 run proved that the release itself pulls it, so "nothing pulls it" was false) (§1, §2 and §3 amended 2026-11-17 by ADR-0059: a fifth image, published outside `release.yml`, pinned by digest) |
| [0044](0044-a-project-declares-what-it-is.md) | A project declares what it is: profiles as a cascade layer | Accepted; shipped (`gates:` consumer added) |
| [0045](0045-a-fingerprint-nothing-reads-is-a-promise.md) | A fingerprint nothing reads is a promise, not a mechanism: the OKF's stance, and the checker that has no reader | Proposed |
| [0046](0046-a-file-nothing-describes-is-the-least-safe-to-change.md) | A file nothing describes is the least safe to change: the knowledge gate, its verdicts, and what a stance does | Accepted |
| [0047](0047-a-requirement-is-agreed-twice-and-never-through-a-pull-request.md) | A requirement is agreed twice, in the conversation, and never through a pull request: the draft, the ticket, and the acceptance on the card | Accepted |
| [0048](0048-the-factory-asks-before-it-spends.md) | The factory asks before it spends, and the question goes to the person who asked: the gather step between sizing and planning | Accepted |
| [0049](0049-the-whole-cycle-on-one-machine.md) | The whole cycle runs on one machine: `local` is a kind, not a mode | Accepted (design; slice 0 shipped) |
| [0050](0050-a-preview-before-the-merge.md) | A preview before the merge, because nothing after it can be taken back | Accepted |
| [0051](0051-one-door-parallel-conversations-one-semaphore-on-work.md) | One door, parallel conversations, one semaphore on work: `receive(Message)`, a serial queue per conversation, and one lock per product where checking and writing are one step | Accepted (2026-09-24); built in #266's slices: the code cites D1–D16 and D18 (`product/door.py`, `product/semaphore.py`, `util/filelock.py`, `adapters/channel/base.py`), D17 is a rule for the work itself; D18 proposed 2026-10-10 (#563): a requirement is broken down once, and every door asks what it already has |
| [0052](0052-the-owners-view.md) | The owner's view: what the product is doing, and the whole map of it — one read model for the panel and the role, minus an exclusion list that starts with spend, a briefing with source and age in every turn, events through the door; every declared source mounted, a system layer derived without a model, the code checked at turn time | Proposed (design only; D16 amended 2026-10-18 by #369: what bounds a turn at N sources) |
| [0053](0053-the-guardians-memory.md) | The guardian's memory: raw, evidence and curated truth — documents read deterministically first behind a replaceable interface, time and supersession as data, a local hybrid index the engine searches and the role reads as files, memory keyed by product, and nothing from a document true until a person confirms it | Proposed (design only) |
| [0054](0054-a-card-is-judged-before-the-yes.md) | A card the product role opens is drafted from the conversation, checked by a floor no rubric can switch off, judged against a rubric the product owns in its context repository with the verdict computed in code, and shown whole before the yes | Accepted (implemented with #383) |
| [0055](0055-a-card-has-one-lifecycle.md) | A card has one lifecycle: one door for every change of its state (`card_transition`), a pure table of which events are allowed and one of what follows each, one ordered record of what happened, one transition at a time per card, changes made outside the platform entering as observed events, and a guard that fails on a card write outside the door | Proposed; being implemented (`beeverforge/lifecycle/`) |
| [0056](0056-a-prompt-has-one-budget-and-names-what-it-leaves-out.md) | A job's prompt has one budget, and every document it leaves out is named in it | Accepted (implemented with #364) |
| [0057](0057-who-may-act-is-one-decision-and-a-production-approval-is-a-person.md) | Who may act is one policy decision: `floor` and `product`, seven roles per project or deployment, and production approved by the signed-in person | Accepted |
| [0058](0058-a-product-owns-its-requirement-template.md) | A product owns its requirement template: `template.yaml` beside its requirements declares the company's header fields and sections, the core's own never change, one the file cannot use is a finding, and the reader, the writer and the role's index share it | Accepted (implemented with #1001) |
| [0059](0059-the-react-panel-replaces-panel-html.md) | The panel is rebuilt in React in a repository of its own, BeeverForge/beeverforge-panel, and replaces `panel.html`: the core holds no front-end source, the panel reaches a deployment as its own image, pinned by digest, in front of the core on the same origin and holding the core's Host and framing protections, its contract is pinned to one commit of the core, Node 24 LTS and npm with a strict dependency policy live in the panel's repository, the old page's guards and mutation plans leave with it, one release of fallback selected by four rows of `.env.compose`, the rig and the simulator removed after the switch (amends ADR-0043 §1, §2 and §3: a fifth image published outside `release.yml`, pinned by digest; ADR-0069 later amended ADR-0038 D1, and the `panel.html` citations in ADR-0039, ADR-0051 and ADR-0052 are left as they are) | Accepted (decided on #547, 2026-11-16, 2026-11-17 and 2026-11-29; being built by the milestone "The new panel" in BeeverForge/beeverforge-panel; the core's compose file starts it by default since BeeverForge/beeverforge-panel#20; D7's way back, for one release, has run out: amended 2026-12-25) |
| [0060](0060-the-po-knows-and-says-what-its-audience-may-hear.md) | The PO knows, and says what its audience may hear: the role remembers everyone who talked to it (a card per person, a memory of the product, an append-only log with an origin, a sealed person and a conversation on every item), what other people's private conversations taught it reaches a turn only as nameless paraphrases in `Held in confidence`, and a deterministic check withholds any reply that reproduces, names or reveals them (amends ADR-0026 §1, ADR-0032 §3, ADR-0051 D5, D9, D14 and ADR-0053 D10) | Accepted (lot 6, slices 3 and 4) |
| [0061](0061-a-role-is-a-session-with-tools.md) | A role is a session with tools: a conversation role is a continuing agent session and the factory's actions are its tools, declared once as one MCP stdio server; a rule that must hold is enforced in the tool; the records stay the truth; a setting per project, off by default; a harness that has not passed the session contract refuses it | Accepted |
| [0062](0062-the-hold-compares-paths.md) | The hold compares paths, not the directory a change is in (amends ADR-0007's overlap hold) | Accepted |
| [0063](0063-the-factory-learns-a-repositorys-hot-paths.md) | The factory learns a repository's hot paths from its history (amends ADR-0007's hold) | Accepted |
| [0064](0064-one-repositorys-changes-merge-one-at-a-time.md) | With more than one lane, a repository's changes merge one at a time: each is put on the current base, validated and merged in its turn, in a line kept by a durable workflow; with the overlap hold and the serial paths, the rules of a project with several lanes (amends ADR-0003, ADR-0007 and ADR-0010) | Accepted |
| [0065](0065-a-card-that-waits-for-a-person-holds-no-place.md) | A card that waits for a person holds no place, and no stop ends in silence: the lane counts the jobs at work, an answered one takes the next place before new cards, a conflict at the merge watch gets a pass, each kind of stop is tried once before a person is called, and a clock ends the wait, never the card (supersedes the slot and the automatic skip of 0010, and the floor held by a person's merge of 0007) | Accepted |
| [0066](0066-the-talk-is-free-the-act-is-deterministic.md) | The talk is free, the act is deterministic: what a role writes reaches the person as it wrote it, every act is a tool's and recorded, and a receipt made from that record stands under the reply | Accepted. The code that obeys it is being built |
| [0067](0067-every-act-is-a-tool-call-in-one-place.md) | Every act is a tool call, and the tools live in one place: one file per act in `beeverforge/roles/tools/`, no list of words decides what somebody meant, and `docs/TOOLS.md` is made from the folder | Accepted. The move to one folder is being built |
| [0068](0068-nothing-is-put-around-the-dialogue.md) | Nothing is put around the dialogue: a role is the harness with instructions, actions and memory, its talk is influenced by its instructions only, and there are no buttons or summaries of the platform in the conversation | Accepted. What still stands around it is being taken out |
| [0069](0069-the-reference-surface-is-the-actions-and-the-reads.md) | The reference surface is the action catalogue and the typed read models; the shipped front end is their reference client, and the distribution still ships a UI (amends ADR-0038 D1) | Accepted |
| [0070](0070-what-a-person-says-rests-sealed.md) | What a person says rests sealed under a key of its conversation, wrapped by a key of the installation: deleting the conversation deletes its key; sealing is the default; what is not protected is said | Accepted |
| [0071](0071-a-delivery-is-reviewed-against-a-versioned-rubric.md) | A delivery is reviewed against a versioned rubric: the reviewer gives levels and code computes the score, a product overrides it in its context repository, and each review records which one it used | Accepted |
