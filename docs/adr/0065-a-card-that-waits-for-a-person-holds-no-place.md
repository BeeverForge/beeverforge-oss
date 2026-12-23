# ADR 0065 — A card that waits for a person holds no place, and no stop ends in silence

- **Status:** **Accepted** (#1286, #1285).
- **Date:** 2026-12-19
- **Supersedes:** in [ADR-0010](0010-single-line-strict-park-on-impediment.md), the rule that a
  parked job holds its slot until somebody answers, and the rule that a park nobody answered is
  skipped after `impediment_deadline_days`. In
  [ADR-0007](0007-floor-frees-at-merge.md), the rule that a pull request a person has to merge
  holds the floor until it is merged. The rest of both stands: a card that asks nothing of a person
  keeps its place until its change is merged, and an impediment still parks the job.
- **Relates to:** ADR-0003 (merge on the current base), ADR-0004 (the repair of a red check),
  ADR-0048 and ADR-0054 (what a card waits on is declared), ADR-0055 (a card has one lifecycle),
  ADR-0061 (the tech lead acts on a stop).

## Context

ADR-0010 made the line strict on purpose. Nothing declared what a card depended on, so the only way
to keep a card from starting without the one before it was to let nothing start at all. Its price
was accepted as small: a person answers, the line goes on.

Two things have changed since.

**What a card depends on is now declared and kept.** `depends_on` is written with the card, and
every door refuses a card whose base is not delivered (ADR-0010, amended 2026-12-09). The order the
strict line protected no longer needs the line.

**The price was not small.** A card that waits for a person waits for hours or days: a question, a
pull request to merge, a release to approve. On the deployments that run this, most of the time a
lane was held, nothing was being built in it. One pull request held a lane for fourteen hours with
five cards behind it; a card that could not be built held one for days.

And the same clock that bounded the wait ended it badly. After three days a stop nobody had
answered was skipped: the card went back to the backlog, the documents it had written went with the
job, and nobody was told, neither before nor after. The engine's own ceiling of 21 days ended any
other job the same way.

## Decision

### 1. The lane counts the jobs that work

A job holds a place in its project's lane, and in the deployment's floor, while the factory is at
work on it. It gives the place up when the next step is a person's:

| The job | Its place |
|---|---|
| plans, builds, reviews, repairs, promotes | held |
| waits for its checks, or for a merge the project armed | held |
| waits for a service, the usage limit, or its own next try | held |
| is stopped and asks a person | **given up** |
| has a pull request a person has to merge, once its checks have ended (an hour at most) | **given up** |
| waits for a release to be approved | **given up** |

- **A card that does not depend on the waiting one starts.** One that depends on it waits for it, as
  it did: the waiting card is not delivered.
- **When the person answers, the job asks for a place before it builds anything.** A free place is
  its own at once. With none free it takes the next one, before any new card, the one that has
  waited longest first. The lane is never run over for it.
- **A merge asks for no place.** Nothing is built by it. What follows it, a promotion, does.
- **Nothing else about the waiting card changes:** its job, its box, its branch, its preview and
  its questions stay as they are.
- **A card whose areas overlap a WORKING card's still waits for it** (#1163). It no longer waits for
  one that waits for a person: that is the hold this decision removes.

**The job says whether it holds a place, when it is asked.** It is not written in its history, so a
job that was already waiting on the day this is installed is counted the same way, with no command.
A job that does not answer is counted as holding its place. A place just given is written down for
three minutes, so that two doors at once do not give the same one.

### 2. Two changes of the same lines meet where they always did

Cards now land while another one waits, so a waiting pull request can come to conflict with its
base. Where a card is built, a conflict already got one pass of the builder. It gets one at the
merge watch too: the latest base is merged into the branch, the builder keeps what both sides
intend, the gates run, and the reviewer reads the new head. What that pass leaves is a person's to
settle. The merge after it is a person's, as after any pass.

### 3. Each kind of stop is tried once before a person is called

A service that does not answer, a red check, an unmet criterion and a setup that breaks each had a
try of their own. The other stops now have one: the branch that is in use elsewhere, the environment
of the run, a stop with no known cause, and gates still red after the repairs when the work was
kept. The job waits ten minutes and runs once more, going on from the work that was kept. If it
stops again, the person who is called reads that it was tried, and what each try found.

Not tried, because a second run would say the same: a question, a decision, a rule or a policy, the
card's own content, a command the project declared wrong, a merge the forge refused, and a run that
used the whole of its time.

### 4. A clock ends the wait, never the card

- **How long a stopped card is waited for is the project's:** `stopped_days`, three days when it
  says nothing, from 1 to 18. A stop that asks a question with options, and every stop of a project
  whose tech lead acts (`on`, `session`), wait as they did, for as long as a job may live, and end
  with the same words.
- **The people who can answer are told once before the end, with the date:** whoever asked for the
  card, and the operators. A day before, or at the half of a shorter wait.
- **When nobody answers, the job ends and the card stays with the people.** It keeps its column; it
  never goes back to the backlog by a clock. The card says what happened, and whoever asked is told.
- **What the job wrote is kept:** the branch and the pull request on the forge, the documents on a
  branch of the context repository, the question and its options.
- **The answer still works.** Given after the job ended, it starts a new one that goes on from that
  work with that answer, and it comes before new cards.
- **Only a person sets a card aside.** Whoever skips it is named, as today.
- **The same for the ceiling of 21 days.** A job counts the time it has left and stops to say so
  before the engine ends it. For one that cannot, the hourly round says it, before and after.
- **A release waits past its three days.** The approver is told once that it still waits.

## What it costs

- **A card can be built on a base that misses a change still waiting for its merge.** A dependency
  nobody declared is no longer covered by the line. It shows as a conflict, which costs a pass, or as
  a review finding. The remedy is to declare it.
- **Pull requests can pile up** in a project whose merges are all a person's. Nothing bounds how
  many wait, and each one that conflicts costs a pass of the builder. The floor read, the health
  answer and the tech lead say how many wait, and for how long.
- **An answer may not act at once.** With the lane full, the job goes on when the next place is
  free. The card says so, with the cards ahead of it.
- **More boxes are kept.** A waiting job keeps its checkout, and there can be several.
- **One query for each running job** at every count, at most ten seconds each, eight together.
- **A try costs a run** for each of the stops in 3, at most one per kind and job.
- **A job can end while its card waits,** so an answer may start a new job rather than wake one. The
  new one reads the card again.

## What was rejected

- **A second lane for waiting cards.** A number to set, and full one day like the first.
- **Keeping the place for a few hours first.** It brings back the hold for every stop, to save a
  case that the order of the turns already covers.
- **Letting an answered job go on beyond the lane.** The lane is also what the machine can carry.
- **Ending the job at the stop and starting a new one at the answer.** It would lose the box, the
  preview and the conversation of every card that waits an hour.
- **A longer clock.** It ends the same way, later.

## Implementation

`runtime/lane_places.py` counts the places, gives the turns and keeps the three-minute note.
`JobWorkflow.place` answers for the job; `_gives_its_place_up` and `_takes_its_place` are the two
sides, and the activity `take_a_place` is asked each minute while the lane is full. Every door that
starts a card reads the same count: the poller, the scan, a start by name, and the command line.
`JobWorkflow._one_more_run` and `techlead.one_try` hold 3. `runtime/unanswered.py` says an end and
keeps the work, `runtime/kept.py` gives it to the next job, and `Project.stopped_days` is the
setting. What changes a job's commands is behind a `workflow.patched` marker, asked only where the
new situation exists.
