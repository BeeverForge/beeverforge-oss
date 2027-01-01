# The pipeline stations — what each stage actually does

This is the **semantic** companion to [`autonomous-flow.md`](autonomous-flow.md). That doc
gives the timing, deadlines, and where each step runs; this one explains **what each station
is for, why it exists, and where it can route a ticket** — the same seven stations you see on
the panel's machine card, plus what happens after the PR.

One ticket = one PR = one run through these stations. A human only creates the GitHub issue
and drops it in **TO-DO**; everything below happens on its own (ADR-0001 D-11/D-12).

```
Spec → Prep → Plan → Code → Test → Review → PR → (merge → deploy-watch + knowledge → promotion)
```

At every station the **platform** owns the decision — it runs the commands and reads the exit
codes; it never trusts the agent's claim that it did (ADR-0001 D-11). A station can always
route a ticket sideways: back to the owner (`needs_refinement` / `on_hold`), into a bounded
repair loop, or forward.

---

## The seven stations

### 1. Spec — is this ticket workable?
Checks the ticket has a real **objective + acceptance criteria**. Without them there is
nothing to build against or to verify, so the ticket is sent back as `needs_refinement`
(→ Backlog) instead of guessing. This is the cheapest possible gate: reject an under-specified
ticket before spending a cent on an agent.

BEFORE THE JOB EXISTS — before the card takes its project's lane — every start door asks the
**door before the lane** (ADR-0013 amended, `runtime/ready.py`): a verdict for the card's text and
the commits a run would have is not judged again; else its **contract** is validated
deterministically (every reference a criterion `needs` resolves in the builder's reach, every check
runs, the document has a place — a complete contract that resolves is born ready); else the card is
**rehearsed** — ONE read-only model call carrying the sizing by INVEST, the waits question and a plan
of every criterion, judged with the builder's bar (what is not there yet is work; only material or
a decision no tree holds is missing) — and the platform **verifies the plan**. A verified plan is
recorded; it reaches the builder as its `## Plan` only where the project's door is a `gate` (in
shadow, the default, the run is the run it would have been, and the plan is compared with what
the run changed). A card that is not ready never takes the lane, and is routed
by cause: its content to the product owner (with a proposed wording), a capability the deployment
lacks — or the rehearsal's own failure — to the operators (with the requester told), a true wait to
a decision. The job's own pre-flight only reads the verdict. **The door stands in shadow** until
the project's registry entry says `door: gate`: it judges every card and records what it would
have done, holds nothing for it, and what then happens to the card is counted against the verdict
(ADR-0013, amended twice on 2026-12-11).

Then — where the project opted in with `preflight.gather` under `okf_gate: enforce` — the
**gather** (ADR-0048) reads what the published knowledge says about the files the plan touches,
authors and publishes concepts for what nothing describes, asks the product role, and puts what
neither could establish to the card's requester as a question about a card in the backlog: the
comment on the card and the needs-action conversation, NEVER a park (ADR-0048 amended 2026-12-11);
the card goes back to the backlog awaiting refinement, the job ends `skipped` and the lane is free.

And, on every project, the **question before the work** (ADR-0048 as amended): when the card cites
material the builder cannot open or the rehearsal cannot size it, the product role is asked first,
from the product's record, quoting the passage; what it cannot settle goes to the requester in the
needs-action conversation. Nothing parks a card before a job exists. A job parked for the
requirement asks the same way. One round per question and two questions per requirement, counted in
the ledger.

### 2. Prep — an isolated, real workspace
Clones the repo into a **fresh, isolated sandbox** (an ephemeral container)
and runs the project's `setup` commands. Every ticket gets a clean checkout — no shared state,
no leftovers from a previous run. This is also where the project's own config
(`.beeverforge/project.yaml`) is loaded, so the rest of the run is driven by *that project's* gates,
docs, and components (nothing project-specific lives in the framework).

A `setup` command that fails is asked one question, answered from its output and never by a model:
whose is it (`orchestrator/setup_failure.py`)? A credential that was refused, a network that does not
answer, a tool or the room the box lacks — the job stops there and the operators are told. Anything
else is the repository's own content (a lockfile out of step with its manifest, a build script that
fails), and the builder has **one pass** to repair it, before any of the card's work: its commit is
part of the change, under the same gates, protected paths and review, and the pull request lists it
as a pass of its own. The setup is then run again, and the job goes on. If it still fails, or the
builder changed nothing, the job stops and the operators are told, with the failure and what the
builder said. There is no second pass, and whoever asked for the card is asked nothing. The same pass
precedes the repair of an open pull request whose own change broke the setup.

When the project has a **context repository** (the product's requirements and documents), it is
lent to the builder **read only, beside the code**: exported at its head as the run starts — a
document filed after the card was written is there — outside the code repository's tree so nothing
of it is committed, mounted `:ro` in a container box, and removed when the run ends. The card's pin
fixes the REQUIREMENT, not the library: the brief carries the requirement's text at the commit the
card pins, which is the authority, and says when the file in the lent tree has moved on from it (a
requirement too long to inline is lent at the pin beside the tree, under `.beeverforge-at-the-pin/`).
The start check asks the same tree. What each run was lent — the commit and when — is kept for the
product owner role's view of the card (`lent.json` in the product's state). A context repository that cannot be read is said in the log and
in the brief (`runtime/product_material.py`).
What people said to the product owner role is never lent: the conversation folders of that
repository (`conversations/`, `.distilled/`) are left out of the export and of what the start check
counts as material, because they are held in confidence.

### 3. Plan — a short, testable plan (read-only, off by default)
This station runs only where the project sets `planner_stage: true`. By default one agent
investigates, plans and implements at station 4, and the card's size was already judged at the
door, before the job (station 1).

The **planner** (a coding agent restricted to `Read`/`Grep`/`Glob` — it *cannot* edit or run
anything) investigates the codebase and writes a concise, test-first plan: the approach, the
files to touch, and the steps as *behaviour → test → code*.

It can also send a card back (ADR-0002): if the work bundles unrelated concerns, it emits
`SPLIT NEEDED` instead of a plan and the ticket goes back for refinement — *before* the expensive
executor runs.

### 4. Code — implement the plan (TDD)
The **executor** (a coding agent that *can* edit and run commands, but has **no git/GitHub
credentials** on purpose) implements the ticket test-first, following the planner's plan where there
is one. It writes tests and code; it does
**not** commit, push, or open PRs — the platform owns all of that. Bounded by a turn cap
(runaway breaker, not a task-size limit).

A card whose deliverable is a **document in the repository** (an ADR, an analysis, a mapping under
`docs/`) is written as a document: each criterion is checked by reading it, and each gap the card
allows is written as an explicit open point; a document with its open points is a delivery. When the
material a card needs is in neither repository, the executor says so in a **missing-material
block** (what it needed, where it looked, what would unblock it): the run ends *needs refinement*
with that finding, word for word, on the card — never the generic "changed nothing" — and it does
not park: the job ends, the lane frees, the card goes back to the backlog **awaiting refinement
with the product owner**, its record keeps the finding part by part, and the product owner's
question to the requester is built from those parts. A pass that changed nothing and gave no block
says "the builder gave no reason". When the product's documents **could not be read this run**, a
pass that delivered nothing is not the card's: the job parks as an impediment about the run, for
the people who run the deployment, with the builder's finding beside it.

### 5. Test — the project's own gates, run by the platform
The **platform** runs the project's declared validation commands and reads their exit codes:
typically **lint · security · type · tests · migrations** (whatever the manifest maps). These
are *mechanical* — they prove the change **runs and passes**. A failing gate triggers the
**bounded repair loop** (ADR-0001 D-12): the executor gets a few attempts (`repair_max_attempts`,
5 by default) to fix it from the real failure output; still failing after that → `on_hold` for a
human, carrying the logs. After an attempt that finishes and changes nothing on the branch,
the gates run once more; still failing, no further attempt is made and the card is held with what
the executor said. Where the red gate runs `pytest`, each attempt is checked first on the tests it
can have changed; every gate then runs in full, and only that run passes the station.

### 6. Review — does it actually solve the ticket, correctly? (ADR-0001 D-5)
The gates prove *"it runs"*; the **review** is the *semantic* judgement: **an independent
reviewer** — a **separate** agent that is handed the ticket, the diff, the gate results, the
project's decision records and guidelines, the documents the card cites and the rubric, **never the
executor's conversation**. That context independence is the whole point: it
judges the code on its own merits, not the author's narrative, and its job is to find
**evidence the solution is wrong or incomplete**.

It checks what the gates cannot:
- **Are the acceptance criteria actually met?** — each one marked passed/failed/unknown, with
  concrete **evidence** (a test name, a `file:line`).
- **Correct and complete**, or does it pass the tests without solving the problem?
- **In scope?** — no opportunistic refactors, no "while I'm here".
- **Gaming the gates?** — e.g. a mock that asserts nothing, a test that can't fail.

It emits a structured **`ReviewResult`** — `decision` (approved / approved_with_findings /
rejected), a **score** (0–100), the per-criterion **acceptance** list, **findings**
(severity + file:line), and a human-readable **summary** — which is posted to the PR. By default
(`review_mode: advisory`) it is a comment; with `blocking` it is a **real review** (approve /
request-changes); `off` runs no review. You read the *report*, not the raw diff, and dig
in only when a flag is raised.

The reviewer also grades the change against a **rubric** (ADR-0071), a level from 0 to 4 per
criterion, and the platform computes the score from the levels. The score gates nothing. A product
may keep its own rubric as `review/rubric.yaml` in its context repository
([configuration](configuration.md#the-delivery-reviewers-rubric)), and each review says which one it
used.

**What it gates (ADR-0001 D-12):**
- `rejected` → with `review_mode: blocking`, **not** auto-merged; handed to a human. Under
  `advisory` the verdict alone holds nothing; a criterion found not met still holds (below), and a
  review that reads a waiting or corrected change again and rejects it never lets it in.
- A criterion read as not met earns a builder pass and a new review, in either mode
  (`review_repair_max_attempts`, default 1); under `blocking` a rejection with findings does too.
- The diff **adds a gate-suppression** (detected deterministically from the diff) and it survives
  the repair pass (`suppression_repair_max_attempts`, default 1)? `# noqa`, `type: ignore` and
  `nosec` → **a person's merge**, whatever the verdict. A coverage pragma (`pragma: no cover`) may
  still merge by itself, once a review has read the change; with no review, it is a person's.
- **The plan, verified** — every criterion's proof was fixed before the card started
  (`test`, `gate:<name>`, `reading`, `after-merge`, `manual-verify`; ADR-0054, amended
  2026-12-12), and the end checks it, never a model's opinion of whether something "was
  executed": a `test` is proven when every gate passed and the test the builder NAMED for that
  criterion exists at the head of the change — in the change or already in the tree — and a gate
  that passed runs tests of that kind (a job begun before names were asked for is read per card:
  its change adds or changes a test); a `gate:<name>` when that gate passed; a `reading` when the review answers it met,
  by the criterion's number; an `after-merge` criterion holds nothing at the merge — the card says
  what is still to be seen and the watch confirms it. The reviewer's `unknown` about execution
  holds nothing. What holds: a criterion found not met, a proof that did not happen (a `test`
  with no test named for it, or one that is not there, gets ONE repair pass, then the operators are
  told), a reading the review did not
  answer (read once more, never passed), a declared `manual-verify`, a criterion no proof was
  fixed for (an escape of the start check, counted). The pull request says how each criterion
  was proven.
- **Not verified**, on a card from before proofs — a criterion that no gate executed (the reviewer
  must cite the gate as `gate:<name>`, and the platform checks the citation against the gates that
  ran)? → **not** auto-merged, whatever the review mode, and announced as "Review could not verify
  it", never as approved (#447).
- `approved` **+** the plan verified **+** green gates **+** policy allows → cleared for
  auto-merge.

**A criterion that asks for a written answer** ("say which root causes you found") is answered in
the implementing agent's final message, which the reviewer is never shown. Every reviewer is told
so: such a criterion is `unknown`, like anything no gate executed (#447), never `failed` because the
diff lacks the answer — so the card reads NOT VERIFIED, and the person at the merge reads the answer
in the pull request, under `## What the agent says it did` (#627).

### 7. PR — open the pull request
Opens the PR as the bot (idempotent — a re-run reuses the same PR, never a duplicate). The
reviewer's verdict is posted on it. From here the merge posture decides: **auto-merge** (when
policy = auto and it's safe) or **hand to humans** (request reviewers + comment the ticket).

The body ends, before its `Cost:` line, with **`## What the agent says it did`**: the executor's
whole final message, quoted and labelled as its claim — no gate checked it and the reviewer was
not shown it — bounded at 2,000 characters as written in the body, with a line saying when it
was cut (both lengths counted in the quote as the reader sees it, so a `#N` counts as `card N`).
Its code, fences, HTML, emphasis and headings show literally, as it wrote them; its `-`, `+` and
numbered lists render, and so does a markdown link to an address, `[text](https://…)`, which goes
where the agent wrote: its address is kept as written. A bare link shows as code, verbatim, and
is not a link; a reference definition, `[1]: https://…`, shows as text with its address as code.
An indented code block shows the escapes. Each `@name` it shows is put in a code span so nobody
is notified, and each `#N` it shows reads `card N`. A credential in its words — a forge or vendor
token by its prefix, the value of an `Authorization` header, a URL's userinfo (a username too,
since a token can ride there, but not the `git` of an SSH remote), or a secret the process holding the job has — is shown as
`[credential withheld]`, in the quote and in each pass line, and the claim above the quote says
so. Each later pass that
pushes (a recovery, a gate, suppression or review repair, an adjust, a CI repair) adds one line
beneath it: its kind, the commit it pushed, and its own words cut at 200 characters; the latest
ten are listed and the rest counted. On a forge that limits a description's length (Azure Repos),
the objective gives way first, with a line saying that the card has all of it, and then the oldest
of those lines, so the checks, the cost, the review and the newest pass remain.

---

## After the PR

- **Merge — on the current base (ADR-0003).** Before merging, the branch is rebased onto the
  latest base; if the base moved, **every gate re-runs** on the rebased result and the branch
  is re-pushed, then squash-merged. A real textual conflict or a failed re-validation gets one
  builder pass that keeps both sides, here and on a pull request that waits (ADR-0065), and what it
  wrote is validated and reviewed again; what that does not settle → `on_hold` for a human. It
  **never crashes**.
- **CI-aware merge (ADR-0004).** When required GitHub checks gate the merge, a durable loop
  watches CI: green → merge; **red → a bounded autonomous repair** (re-invoke the executor on
  the branch with the failing CI logs) → re-push → re-check. Only a genuinely unfixable CI (or
  the deadline) holds for a human. React and fix, don't just block. On GitHub, the failed jobs
  are re-run in two cases, and the pull request is told which checks and why. The first is the
  first repair, when the failing log names no file the pull request changes: the re-run takes
  the place of the agent. The second is right after a repair pass that changed nothing. Both
  stay within the same two repair attempts. A forge that cannot re-run jobs repairs as before.
- **Deploy-watch (ADR-0005).** The moment a job merges it **completes** — the floor frees for
  the next ticket immediately. An **abandoned durable child** then watches the project's own
  deploy (its `deploy` workflow on the merge commit) and **notifies** the outcome
  (deployed / failed / timeout). Watching only informs; it never gates the floor.
- **Knowledge Pipeline (ADR-0017).** Also on merge, and only when the project sets
  `knowledge_map: true` and has a context repository declared (`product.docs_repo` — otherwise a
  no-op): the module map is regenerated from the base branch's new state and published as one
  commit into the context repository's `.okf/repos/<source>/`. It writes nothing when no source
  changed, so it converges instead of re-triggering itself; it is single-attempt and its result is
  swallowed, so a merged ticket can never be held or failed by a navigation aid. The map never
  touches the project's own repo at all — publishing there would fire the project's deploy and
  put every open PR behind, which is exactly what the context repository sidesteps.
- **Promotion (ADR-0001 D-12).** Only if the manifest declares environments: after the *real*
  merge, an ephemeral task observes the staging deploy, then parks at **`awaiting_prod_approval`**
  — the **one mandatory human gate** — until an authenticated approver signs off. Prod is never
  automatic.

---

## Where a ticket can go sideways

| Outcome | Meaning | Set by |
|---|---|---|
| `needs_refinement` | Under-specified spec, or the planner says `SPLIT NEEDED` (only with `planner_stage: true`) | Spec, Plan (ADR-0002) |
| `on_hold` | Gates unfixable after the repair loop, a merge conflict one builder pass did not settle, or the merge/approval deadline elapsed | Test, Merge, Wait-for-merge |
| `paused` → resumes | The agent hit a usage/rate limit — the workflow sleeps durably and retries | Code (any agent stage) |
| forced human review | The diff silences a lint, type or security check, or policy = human, or a high-risk component was touched | Review, PR |

None of these crash the run — a station either advances the ticket, fixes it autonomously, or
hands it back to a human with the reason (the standing rule: **react and fix; escalate only
when genuinely stuck**).

---

## See also
- [`autonomous-flow.md`](autonomous-flow.md) — the same flow with every timing, deadline, and timeout.
- [`architecture.md`](architecture.md) — how the panel, the durable engine and the boxes fit
  together; the one cloud realisation worked through ships with the `beeverforge-aws` add-on package.
- ADRs [0002](adr/0002-task-sizing-and-execution-budget.md) (sizing gate), [0003](adr/0003-autonomous-merge-on-current-base.md) (merge on current base), [0004](adr/0004-ci-aware-autonomous-repair.md) (CI repair), [0005](adr/0005-post-merge-deploy-watch.md) (deploy-watch), [0017](adr/0017-knowledge-layer.md) (the knowledge map).
