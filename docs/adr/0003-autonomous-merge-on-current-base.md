# ADR 0003 — Autonomous merge on the current base

- **Status:** Accepted; amended 2026-12-19 (#1303) and 2026-12-28 (a change asked for at the merge), and by ADR-0064 for more than one lane (#1324)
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

## Amendment, 2026-12-18 — after a pass, the merge is a person's (#1303)

*Still the rule of a project that takes the branch. Where a project takes the commit that was read, the
last amendment below replaces it for the factory's own corrections.*

**What went wrong.** §1 says nothing lands that was not validated against what it merges into. It
says nothing about what was READ. An armed merge takes whatever its branch holds when its checks
pass, and agents wrote to pull requests after their last review: the pass that resolves a conflict
with the base and the repair of a rebase that validated red (on the walk that opens the pull
request), and, on a pull request already armed, the repair of a red check, a person's adjust, the
pass that mends a workspace, and the pause that keeps what a pass the usage limit stopped had
written. Repairs were merged that way with no review after them. Closing these one road at a time
failed more than once: each fix closed the road it was shown and left or opened another.

**The rule.** After any pass that pushed to a card's branch, or may have, the platform never arms,
completes or merges that card again. The merge is a person's, and the person is told once, and once
more for each order of theirs a later pass takes back. A card no pass touched makes exactly the calls it always made, to the forge, the box and the model.

It is deliberately wider than "read the new head and decide again", which was built first and
withdrawn. A reading made after a pass looks at less than the first decision did (it does not count
the project's tests, and does not look for the named tests in what the project collects), so a card
the first decision held for a person could merge by itself after any pass.

**Where it holds.**

1. *In the job* (`JobWorkflow._a_pass_may_push`, `_the_pass_is_back`). The job goes under the rule
   BEFORE a repair or an adjust begins, because a pass that dies may have pushed and never says so.
   Only a measured "nothing changed" takes it out again; a pass that was stopped half way, that
   could not say, or that the engine ran a second time, leaves it. The state is never cleared. While
   it stands the watch's self-merge does not run, the project's named check settles nothing, and the
   policy's answer on a later reading merges nothing. A person's order works as it always did, their
   Merge at the gate and the yes of whoever asked for the card on the head they tried alike; a later
   pass takes it away again.
2. *On the walk that opens the pull request* (`_auto_merge`). It arms last, and only when it made no
   pass after its review. A walk that made one publishes it, unarmed, and says so on its result; so
   does a walk that finds the pull request already open (a resume, a restarted worker, a job started
   again), which cannot know what was pushed to it since its review.
3. *At the push* (`JobRunner._publish`, the one function of a job that pushes a card's branch). On a
   walk that was handed an open pull request and holds a commit that pull request does not, the
   forge is asked first whether a merge is armed (`forge.base.withdraw_before_a_push`). The
   platform's own arming is withdrawn and the pull request read back; only one that reads unarmed
   and open is pushed to. A forge that does not answer, a withdrawal that is not confirmed, an
   arming somebody else set (neither withdrawn nor pushed into; the card names them) and a checkout
   the pass left off its branch push nothing, and the card holds with the pull request as it was.
   "Armed" is what the forge says then, never what the job remembers.
4. *At the session tech lead's own push* (`hand_in`). The job that holds the card is told before the
   push and stops first, as it does for a pass of its own
   (`JobWorkflow._the_leads_hand_is_on_it`); what came of it is read from the forge, and the new
   head is read by the reviewer. The push is refused on any armed merge, the platform's own
   included, on one the forge does not say about, and under a job that does not answer. It
   withdraws nothing. With no job alive, the next one finds the pull request open and reads it.
5. *At the session tech lead's own merge*, which is no person's answer
   (`JobWorkflow._the_lead_asks_to_merge`): only the commit an independent review read, with nothing
   pushed since, and only when the project's merge policy, the same function the factory asks,
   leaves nothing of it to a person. What a reading after a pass does not measure again (the count
   of the project's tests, the knowledge stance where it gates) holds it. The forge is asked for
   that commit, and nothing is armed.

`tests/test_every_push_and_every_merge_of_a_cards_change_is_in_the_census.py` reads the package and
lists every push and every arming, merge and withdrawal with what holds it. A site the code has and
the census does not fails by name.

**What a person meets.**

- A card that merges by itself and needed a pass after its review waits for a person. They are told
  once: on the card, by the operators' notice, and whoever asked for the card hears it is theirs.
- The new head is still read where review is on, so that the verdict in front of them is of what is
  there; the comment says what that reading did not look at. Until a reading comes back, the earlier
  verdict stays marked out of date.
- WHAT IS GIVEN IS GIVEN TO WHAT IS THERE. A Merge the forge had taken and not landed, and any answer
  of the gate that reaches the job while a pass is running, were given to the head that pass may have
  replaced: neither stands, and that is said each time, whatever the card was told before
  (`JobWorkflow._what_was_given_before`). A pass that changed nothing takes nothing back, and a pass
  that died is answered for when the job resumes.
- Somebody sent to a pull request this job holds no reading of (it was resumed with it open) can have
  it read again; only where nothing was reviewed and no pass was made is a re-review refused.
- A change somebody asked for that could not be pushed is said to them, and is not one of the passes
  their project allows.
- Tests a pass at the merge lost are named on the card. They are counted on one base, on clean
  trees, by name: a count across two bases hid a deleted test behind one the base had added, and no
  inventory that parses the files runs on a tree with conflict markers.

**Replay.** Every new step is behind a marker keyed by the pass (or by the re-review asked for), so a
job in flight replays what it did before as it ran, and is under the rule from its next one.

**Not closed, said as open.**

- A repair that the pass's own guards hold is already on the pull request when it is held. It is
  unarmed; the person reads a hold about a commit that is published.
- A push by somebody outside the platform is not a pass, and an armed merge takes it, as before.
- A pull request a job finds already open carries none of the project's own checks with it, so the
  policy leaves its merge to a person, whoever asks: the session tech lead's included.
- A pass on a pull request somebody else armed is paid for before the push is refused.
- Whoever asked for the card hears once in their own conversation that it is theirs to try
  (ADR-0055). A Merge of theirs that a later repair takes back is said on the card and in the
  operators' line, and not there.
- Reading the new head well enough to let the platform merge it again is left for later.

## Amendment, 2026-12-20 — with automatic merge, exactly what was read goes in, and nobody is called (#1303)

1. When the checks pass, exactly the version the review read goes in.
2. If the factory corrects the change after the review, a new automatic review reads the correction. If it
   approves it, it goes in with nobody.
3. It is not an option: it comes with the automatic merge.
4. Still a person's: high risk, protected files, tests loosened, a criterion that is only confirmed by
   hand, and code that somebody from outside pushes after the review.
5. A project that requires no checks to go in does not allow this guarantee. It stays as it was, and
   `doctor` says what is missing.

## Amendment, 2026-12-28 — a change asked for at the merge is read again whole, and that review decides

Decided by the product owner on 2026-12-28. It narrows the list "What makes the merge a person's for
good" of the amendment of 2026-12-19, below, in one entry: a change they asked for.

**What was decided.** When somebody asks, in words, for a change at the merge of a card, the factory makes
it. What it leaves is read again whole by a new automatic review, from the commit the change was first read
at, exactly as after a correction of the factory's own. If that review approves it and the project merges by
itself, that commit goes in with nobody. It is the same whether a person asked or the Tech Lead's session
did.

**Why.** With `merge_policy: auto` the project's owner has said that a change the review approves goes in
by itself. A change that somebody asked one more thing of then waited for a person's merge whatever the
new review said, and the review that was made of it was the light one, which decides nothing. A change
whose checks had passed stood at its merge for days, with the cards behind it, for a click that added
nothing to what a review can read. A pass the Tech Lead's session asked for was counted as a person's,
so the factory's own correction did the same.

**The review that decides is the whole one.** Nothing of the first build of this rule, withdrawn on
2026-12-18, comes back: the reading that decides sets the project up, runs its gates, counts its tests and
reads the files, the risk and the protected paths off the commit it names. It is told what was asked for,
so what was asked is read as part of the card.

**Still a person's**, each said on the card with its reason:

- everything the new review leaves to a person after a correction (the amendment of 2026-12-19): high
  risk, a protected file, a test or a check loosened, a criterion somebody verifies by hand, a review that
  does not approve it, what it could not look at;
- a change that was asked for and not made: the pass changed nothing, pushed nothing, or cannot say. They
  still wait for it, so no review of a later correction decides for them. The next change they ask for,
  once made, is read whole and decides again;
- a change made from the comments left on the pull request: the answer that takes its words from the
  forge, and a change asked for in words whose pass was also handed comments that somebody left open on the
  pull request. Those comments are whoever's wrote them, a bot's included, and the review that would decide
  is not told them, so it cannot say whether they were answered or were where an edit came from. It stays
  as it was: read for a person, and theirs to merge;
- a Merge they gave, a review they asked for, an order or an answer they took back;
- a push by somebody else, and a pull request the job found already open.

**A job already at its merge keeps the rule it began under.** A change asked for before this rule was told
to its people as theirs to merge, and stays theirs to that job's end, whatever is asked of it later.

**Not changed.** After a person answers at the gate, the Tech Lead's own passes stop: what is done next is
what that person asked for. A project that merges what the branch holds (no required build, a merge queue)
leaves the merge after any pass to a person, as before.

## Amendment, 2026-12-19 — a change the factory corrected is read again, and that review decides (#1303)

**What was decided.** When the factory itself corrects a change that had been reviewed (it repairs a
red build, mends a conflict with the base, settles a criterion that was not met), a new automatic review
reads exactly the commit the correction left. If it approves it and the project merges by itself, that
commit goes in with no person. Anything pushed afterwards does not go in on it.

**Why this is not the first build of it, which was withdrawn.** That one let a reading decide that had
carried the gates and the test count of the commit before it. Here the reading decides only on what it
measured itself, on the commit it names (`orchestrator/read_again.py`): the project is set up and its
gates run again, its tests are counted on clean trees, the tests its criteria name are looked for and
must be collected, and the files, the risk, the protected paths, the suppressions and the loosened
checks are read off that commit. A test compares the inputs of the merge decision with the table of
where this reading gets each, and fails on one that is carried over.

**A correction does not buy its own approval.** What the passes took from a test or a check, what they
touched of the protected files and what they silenced is read off their own difference
(`policy/a_pass.py`), from the commit the change was first read at, so a second pass does not clear
what the first one took. What the base did meanwhile is not counted as theirs. Any of it leaves the merge
to a person, whatever the review says.

**What is left to a person**, each by name on the card and at the gate (`review/left.py`): what a
correction did itself, above; high risk, a protected file, a check loosened, a suppression that silences
an error; a criterion they verify by hand, not met or not proven; a look they owe; a review that does not
approve it, on an advisory project too; and whatever the new review could not look at: a difference git
could not show, tests that could not be counted, a project that could not be set up, a document the card
also delivers, a commit it could not name.

**What makes the merge a person's for good:** anything they did at the gate (a change they asked for, a
Merge they gave), a push by somebody else, a pull request the job found already open, and a pass that
began before this rule.

*Narrowed on 2026-12-28, above: a change they asked for, once the factory has made it, is read again whole
and that review decides.*

**One exception, 2026-12-20: a correction a restart cut.** When a restart cuts a correction the factory
was making, and the job finds that pull request already open when it goes on, the correction is read again
whole, from the commit first read, like any other correction. If that review approves it, it goes in with
nobody, but only when nobody but the factory touched the branch: the factory answers only for what it did
itself. A push by somebody else, the base merged in by a person, or a commit it cannot tell is its own
keeps the merge a person's.

**Who is told.** Nobody, before the new review has read. Then one comment says who decides and why; the
operators' line and whoever asked for the card hear it only when it is theirs.

**The Tech Lead's passes.** What a review found not met goes back to the builder by the platform's rule and
not by the reviewer's word on who settles it (`review/settles.py`), twice at most, inside the passes the
project allows.

**Once more before anybody is called.** A review that judged nothing, a new review that broke, a
difference and a list of protected files that could not be read are read once more. A new review the usage
limit stopped waits for the limit, with the gate open meanwhile.

**Not closed, said as open.**

- A pass the usage limit stopped, or one that cannot say whether it pushed, is told to a person; the next
  correction's review may still decide.
- A line changed in a test that was there is a person's even when the change is right.
- The platform's own update of a branch that fell behind is a new head nobody read, and a person's.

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
