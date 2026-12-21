# ADR 0064 — With more than one lane, a repository's changes merge one at a time

- **Status:** **Accepted** (#646, #1323, #1324).
- **Date:** 2026-12-19
- **Amends:** ADR-0003 (merge on the current base), ADR-0007 (the floor frees at merge), ADR-0010
  (a park holds the lane).
- **Relates to:** ADR-0036 (a product of several projects), ADR-0048 (a product's queue).

## Context

A project may run more than one card at a time (`lane`). The records above were written for one:
ADR-0003 calls the framework serial and merges with no ordering machinery. With two lanes that is
no longer true. Two jobs could each rebase onto the same base, run their gates and merge. The second
then landed on a base no gate had run on, which is what ADR-0003 exists to prevent.

## Decision

These are the rules of a project with more than one lane. A lane of one behaves as it always did:
its run rebases, validates and merges by itself.

1. **Cards that touch the same areas do not run together** (#1163, ADR-0007 amended 2026-12-18).
2. **A serial path is never touched by two running cards** (`serial_paths` in the manifest, #1323):
   a migration chain, a composition root, translation files. A card that would touch one waits for
   the card that does, whatever their areas say.
3. **A repository's changes merge one at a time** (#1324). The run ends with its pull request open.
   The job then waits for its repository's turn. In its turn it puts the branch on the current base,
   runs every gate if the base moved, and merges. The next job starts from what that merge left.

**The line is a durable workflow**, `beeverforge-merge-turn-<repository>`, first come, first served.
It starts when a job asks and is over when nobody waits, so there is no lock record to clean up.

- **The turn lasts until the merge lands**, through the checks the forge still runs and the repair of
  a red one. The job leaves the line at the merge, and before it waits for a person or a usage
  limit. An automatic merge it left armed is withdrawn first.
- **A job that stopped says nothing.** The line looks every ten minutes at whether the run that has
  the turn still runs, and goes on when it does not. When that cannot be read, the turn is kept.
- **A worker that goes away does not end the turn.** The job makes its pass again, and that pass has
  the branch reviewed first: the one that never came back may have pushed what nobody read.
- **A merge that hangs does not hold the others for ever.** After two hours, when others wait, the
  job is asked to withdraw its merge and take a place at the end of the line. If the forge refuses
  the withdrawal the merge may still land, so the job keeps the turn.
- **A merge from outside the line** (a person's, or a job begun by an older version) is not held. The
  job with the turn reads the base again after its gates, and if it moved, rebases and validates
  again: three times at most, then it holds and says so.
- **A job that cannot take its place does not merge.** It asks for about six minutes, then parks with
  one sentence that names the cause and what to do. A resume asks again and does not build again.
  A re-ask that fails while the job is in the line gives its place back before it parks, so others
  go on merging.

## Consequences

- A change of a project with two lanes or more is merged in a box of its own, after the run's box is
  gone: the project's setup runs once more for each merge. That is the price of validating on the
  base the change lands on, and a lane of one does not pay it.
- A red check repaired in the turn makes the others wait for the repair. The base they would land on
  is the repaired one.
- A person's merge through the gate takes no place in the line: it is an answer, and the job in the
  line validates again.
- A window remains, as with one lane: between the last look at the base and the forge's merge, and
  while an armed merge waits for its checks, somebody outside the line can merge. A repository whose
  protection asks for an up-to-date branch closes it.
- Jobs in flight at an upgrade merge in their run, as they began. The marker that makes a job wait
  for its turn is written only by a job that starts after it.
- Out of scope: the order across repositories (ADR-0036).
