# ADR 0003 — Autonomous merge on the current base

- **Status:** Accepted; amended 2026-12-19 (#1303), and by ADR-0064 for more than one lane (#1324)
- **Date:** 2026-07-16
- **Relates to:** ADR-0001 [D-5] (generic worker), [D-12] (merge posture / bounded repair),
  ADR-0002 (execution budget)

## Context

The pipeline opens a PR and, under `merge_policy: auto`, merges it once its gates pass. But
between the moment a ticket's branch is cut and the moment it merges, the base (`main`) can
move — a human lands a change, or a hotspot like `app/main.py` (the composition root every
ticket wires into) shifts. Two failure modes surfaced:

1. **A merge that can't complete used to crash the run** (an unhandled error from
   `gh pr merge`), leaving no result — which reads as an infra fault and burns re-runs.
2. **`gh pr merge --auto` arms auto-merge but does not update a behind branch.** With
   protection that requires up-to-date branches, an armed-but-behind PR sits until the
   durable wait times out (days) — it never self-heals.

More fundamentally: a PR that merges *textually* against a moved base can still be **wrong**
against the new code (a semantic conflict the text merge doesn't see). "Gates passed when
the branch was cut" is not the same as "gates pass on what will actually land."

## Decision

### 1. Merge on the CURRENT base — proactive rebase (merge-queue-lite)

Because the framework is **serial** (one ticket at a time — ADR-0001 [D-5]), it can act as a
lightweight merge queue without ordering machinery. (With more than one lane it is not serial, and
the steps below run in the repository's turn: ADR-0064.) Right before merging, `_auto_merge`:

- **rebases the branch onto the latest base** (`sandbox.rebase_onto_base`, host creds, like
  `publish_branch`; since 2026-12 the fetch and the replay run in a repository the host makes for
  that one call, which reads nothing a job wrote in its own git directory, and the box then moves
  the job's workspace to the replayed commit with no credential, `host_fetch.py`):
  - `up_to_date` (base didn't move) → merge straight through;
  - `rebased` (base advanced) → **re-run every gate** on the rebased result, re-push, then
    merge — so nothing lands that wasn't validated against what it actually merges into;
  - `conflict` (textual) → `ON_HOLD` for a human (agent-assisted conflict resolution is a
    deferred, opt-in follow-up).
- **names the commit it checked** (added 2026-12-19, #1303). An armed merge takes what the branch
  holds when its checks end, so a commit pushed after the gates and the review would go in unread.
  The local forge merges that commit or is refused. GitHub's armed auto-merge cannot be held to a
  commit — `expectedHeadOid` is checked when it is enabled, and a push by somebody with write
  access keeps the arming on — so on GitHub the job does not arm: the merge watch lands the
  checked head at once when the forge reads it clean, and a refusal holds when the branch has
  moved (a passing forge error is polled again within the deadline). Azure DevOps can only
  complete a named commit at once and cannot arm a pinned merge either, so the job does not arm
  auto-complete there: the watch waits until the policies pass and completes the checked commit
  pinned.
- **never crashes:** a rebase conflict, a failed post-rebase validation, or a forge that
  rejects the merge all resolve to a held job with a clear reason (engineering #1 — always
  emit a result).

This makes "recover from drift" the **normal path**, not an error path: it fires whenever
the base moved during a run, and re-validation is the safety net.

### 2. Branch-protection standard for driven repos

A repo the platform drives sets, on its default branch (documented in `operations.md`):

- **require a pull request before merging** (no direct pushes) — the bot always goes through
  a PR; **0 required approvals** (a required human review would break autonomy — the
  pipeline's automated review + gates are the quality bar, [D-12]);
- **require linear history** (squash/rebase merges — clean history);
- **no force-pushes, no deletions**;
- **admins not enforced** (an operator can still intervene by hand);
- **no required GitHub status checks.** The pipeline's own gates — run by the platform, not
  trusted from the agent — plus the post-rebase re-validation are the authority ([D-12],
  "policies authorize actions"). Requiring GitHub CI on top would duplicate the gates and
  couple the merge to check-context names; the up-to-date guarantee comes from §1's rebase,
  not from GitHub's `strict` setting.

## Consequences

- **Every merge lands on the current base, validated.** Semantic conflicts are caught by
  re-validation before the merge, not discovered in `main` afterwards.
- **Drift self-heals** without a human when the rebase is clean; only genuine textual
  conflicts (or a re-validation failure) stop for a person — and never as a crash.
- **Autonomy is preserved** by requiring a PR with zero approvals rather than a human review.
- **The rebase is cheap when idle**: `up_to_date` short-circuits (an ancestor check), so a
  ticket whose base didn't move pays only one `git fetch`.
- **Follow-up:** agent-assisted resolution of a *textual* conflict (rebase → hand the
  conflicted hunks to the executor → re-validate + re-review before merge), opt-in per
  project; and, if the base re-moves between rebase and the forge merge, a bounded re-try.

## Amended 2026-12-19 (#1303) — a conflict gets one builder pass, and what it writes is read again

§1 sent every textual conflict to a person, and left the agent's help with one to a later, opt-in
change. On a line that runs one card at a time that stopped every card behind a conflict a model
resolves in under a minute. Under `merge_policy: auto` the help is now part of the merge step, with
no setting to turn it on: a project that wants a person at every merge has `merge_policy: human`.

- **A conflict gets one builder pass.** The base is merged into the branch in the job's box with the
  conflicts marked, and the builder resolves them. The platform, not the builder, reads what is left
  (no file unmerged, no marker line), commits the merge and re-runs every gate. The pass has a role
  of its own (`org_defaults/roles/integrator.md`) and is handed the conflicts with both sides and,
  for each commit of the base in those files, its title and the objective of the card it came from.
- **A conflict only in derived files gets no pass at all.** A project may name the files a command
  writes and the command (`derived_files`). Each is taken as the base has it, the commands run in the
  box with the card merged in, and the result goes through every gate and the same scans. No model
  wrote it, so the verdict stands and no review is asked. A command that fails or writes nothing,
  a change to a file the manifest does not name, or a red gate, leaves the conflict to the builder
  pass.
- **A rebase whose gates fail gets one repair pass**, inside the build's own `repair_max_attempts`.
  It gets none when a gate could not run, or when the base fails the same tests.
- **Code written after the verdict is not admitted by it.** What either pass wrote is measured from
  the base the branch now stands on and goes through what every other pass's change does: the scans
  for suppressions and loosened checks, the protected paths, the risk, the knowledge gate, and a new
  review. The old verdict is dropped before the new one is asked for. The job merges only if the
  same policy that admits a first attempt admits this one; a review that could not run holds it.
- **A workflow file is never resolved by a pass.** What the base changed under `.github/workflows/`
  goes into the merge as git merged it, what a pass did there is put back, and a conflict in one of
  those files goes to a person.
- **The merge watch gives the same pass** when the forge reports an open pull request in conflict,
  at most twice a watch (a base that moves again is another pass). An automatic merge that was armed
  is withdrawn before anything is pushed under it, and asked for again when the new reading admits
  it. The watch merges by itself only a head that pass came back having read. Where a person
  merges (`merge_policy: human`, or a change held for one) the pass brings the pull request back
  to mergeable and the person still merges. A job that was already parked on the
  question when its worker was upgraded stays parked on it.
- **What the passes do not settle builds the card again, once**, from the base as it is now, before a
  person is called. The pre-flight reads the card first, since the base may have made it impossible
  as written. The new build goes under the same pull request, an armed merge is withdrawn before it
  starts, and what the branch held is kept on a branch of its own. It does not happen where a second
  build would not help or may not be spent: git itself failed, the base fails the same tests, the
  budget is used, a person committed to the branch (a branch that cannot be read counts as one), or
  the conflict is in a workflow file.
- **Each conflict is recorded**: the files, the cards it met, what was tried and what ended it, the
  gates, its cost and its time (`contracts.ConflictRecord`). The card's journal carries the line, and
  the project's panel and `beeverforge autonomy` count them by what ended them.

What is then still unresolved holds for a person, with the branch as it was. The person is asked one
question, in the project's language, that names both cards and the files, and whose two answers need
no git: *try again* or *skip*. A clean rebase is unchanged. The pass spends what the job has left:
at its effort budget or cost ceiling no pass is made, and the hold says so.
