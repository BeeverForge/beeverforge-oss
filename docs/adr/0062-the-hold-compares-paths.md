# ADR 0062 — The hold compares paths, not the directory a change is in

- **Status:** **Accepted** (#1304, part a). It amends
  [ADR-0007](0007-floor-frees-at-merge.md)'s hold of 2026-12-18 (#1163).
- **Date:** 2026-12-20
- **Relates to:** ADR-0007 (the floor frees at merge; the lane; the overlap hold), ADR-0013
  (pre-flight sizing names the paths a change touches), ADR-0023 (derive, do not cache), and the
  serial paths of #1323.

## Context

With a lane above one, a card used to wait while a running card touched one of its areas (#1163).
A project declares an `areas:` map to group paths; with no map, an area is a top-level directory
and a root file belongs to `root`. Measured over 21 repositories of different kinds, that default
would hold 51% to 100% of neighbouring card-sized changes in every one of them: in a repository of
services they all sit under `src/`, so it does not separate one service from another. A file is the
grain that works — in 18 of 21 repositories, when two consecutive changes share a file, at least
four in five also touch the same lines — and most repositories hold few pairs by file.

The pre-flight sizer already names the files or directories it expects a change to touch
(`touches`), and #1162 reads the paths a card's text names. Two facts of the release that shipped
the hold have to be met by any decision here. A card whose contract is complete is admitted with no
sizer call (`ready.CONTRACT`), so it has no sizer paths, only those its contract and text name.
And a readiness verdict is recorded for the card's digest, the code head and the context commit;
both commits move at every merge, so a held card is rehearsed again at the next door unless what
it is predicted to touch is kept for its digest alone.

## Decision

**With a lane above one and `hold_overlap` on, the hold compares predicted paths.** No project
writes or maintains a map for its lanes; a declared `areas:` map stays a person's way to group
paths.

1. **What a card is predicted to touch.** A person's `areas:` in the card's front matter first,
   and the card is compared by those areas. Else the paths the sizer recorded for the card's
   digest — kept with its recorded verdict and still used after a move of the code or context
   commits, because only the digest is compared — then, when it has none, the paths its objective,
   acceptance criteria and contract name. A card admitted by its contract has the paths its
   contract (`code:` and bare path references, its `deliverable_path`) and its text name.
   *(Amended 2027-01-01)* When those name no path and a place is free, a model is asked beside the
   scan for that card's paths alone: nothing else of its answer is used, and the card's own start
   still asks no model.
2. **Keeping them for the digest.** The sizer's paths are the recorded verdict's `touches` for the
   card's digest, once the digest matches the card as it reads now. They outlive a move of the
   commits, so a held card does not need a rehearsal to say what it will touch. A changed digest
   does not use another text's paths.
3. **A declared map widens a path to its area.** When the manifest declares `areas:`, each
   predicted path is mapped through `area_of` as #1162 reads it, and two cards in the same area
   wait. A card with `areas:` in its front matter is compared by those names; against a path
   with no map, the path is widened to its top-level area.
4. **What a running card is compared by.** A running card is compared by the files its branch has
   changed — the forge's list of its pull request files, the read the serial paths already make,
   taken once for both — and by what it predicted. A card with `areas:` in its front matter is
   compared by those, and its branch is read only when the serial paths need it.
5. **Directories meet directories, never files beneath them.** A path ending in `/` is a directory:
   it meets another directory that names the same directory or one under the other, and never a
   file beneath it. A prediction that is unsure and names `tests/` or `migrations/versions/` does not
   hold every card that names a file inside. Two directories do not meet when both are `changes/`,
   or both `tests/`: each card writes files of its own there (amended 2026-12-31). Two other paths meet when equal, or when either is a
   glob and some path falls under both.
6. **No prediction overlaps everything.** A card with no predicted path, no person's areas and no
   branch changes is `unknown`, and overlaps every card both ways, as #1163 decided.
7. **An unreadable forge or record is unknown, with the reason said.** A forge lookup or file list
   that fails (including a `pr_for_head` that answers `None`), a card that cannot be read, or a
   record of predicted verdicts that cannot be read, makes the prediction unknown: the card waits
   rather than starts on a guess. The cause is in the card's record and the log, and the board's
   one sentence (English and Portuguese) names it.
8. **One lane is unchanged, case by case.** With one lane, or `hold_overlap: false`, the hold
   returns the queue as it came before reading the manifest's map a second time, any recorded
   verdict, any prediction, or any pull request: nothing new is read or computed.

## Consequences

- **The default is the file grain, without a map.** Two cards that change different files in the
  same directory run side by side; two that name the same file, or two predictions that name the
  same directory, wait. A declared `areas:` map still groups paths into coarser areas for a person
  who wants that.
- **The hold costs one forge read per running card when a branch may be compared**, the same read
  the serial paths made, and one read of the recorded readiness verdicts. A one-lane project pays
  none of it.
- **What a prediction misses is still missed.** The hold holds on a guess of paths, not on a
  diff: part (b) measures the prediction against what cards change, part (c) learns hot paths, and
  #1303 repairs a collision the hold did not see.
- **Directories are coarse only when a prediction names one.** A directory named by an unsure
  prediction meets other directories, not the files beneath them; comparing one with every file
  beneath it would make the file rule as coarse as the top-level default.

## Measurement of the hold (part b)

**The hold is measured from the card's own record, per project, and the history it reads adds what
more lanes would give.** The decision of part (b)'s first half:

1. **Each wait is a lifecycle record.** Every wait for a lane writes one `held_behind` row when
   the scan first leaves the card waiting and one `hold_lifted` row when the card starts or leaves
   the queue, never one per scan. Its cause is `overlap` — a path or area overlap, a serial path's,
   an unknown or unread one — or `lane_full` (every lane is busy), with the card it waited behind
   and, for an overlap, the paths that held it. A conflict at a rebase keeps its record from #1303.
   A project whose recording turns off (one lane, or `hold_overlap: false`) lifts any wait already
   recorded on its first pass, and a wait recorded only by the panel's scan button is lifted by
   the next pass that no longer leaves the card waiting. A panel scan lifts the wait of each card
   it starts and leaves open a recorded overlap wait of every card it does not start that is still
   admitted, because it does not cut the lane, and the recorded wait for a full lane of every card
   it did not start; the next poller pass records the new cause of a wait whose card lost the last
   free place; two passes recording at once serialize their read and write of the recorded waits
   under one lock per project.
2. **The card's record keeps its prediction and its change.** A card's prediction is recorded
   where the hold computes it (at its start and with its outcomes), and the paths its run changed
   (`changed_paths`, `changed_count`) travel on the outcome rows. A project with one lane, or
   `hold_overlap: false`, reads and computes neither.
3. **One function answers both surfaces.** `observability/lane_measure.py::measure` reads only
   those records and answers: what share of cards whose record holds a prediction had a usable one
   (paths or areas, never unknown or unread), how often a card changed a path nobody predicted
   (predicted paths against the run's `changed_paths`, with an area under the declared map
   covering its paths), and what share of the time cards waited for a lane was the lane free for an
   overlap — the overlap waits with a free lane over every wait of both causes (`overlap` and
   `lane_full`), not over the span of the records, because a quiet night would shrink a span share
   to nothing. No wait gives no share and the panel says no card waited; `--days` narrows the rows, and a
   wait that began before the window counts from its start.
   The panel and `beeverforge autonomy` draw its `lane_measure` block, in the project's language.
4. **Too few cards says so.** Fewer cards than the configured minimum is a sentence and no
   percentage. The minimum is a deployment setting beside the others the maintainer set on #1304
   (the history reading's `BEEVERFORGE_LANE_HISTORY_*` and `BEEVERFORGE_LANE_HOT_SHARE` settings):
   `BEEVERFORGE_LANE_MEASURE_MIN_CARDS`, 8 by default, the smallest sample of the issue's
   prediction table, which is why the reading keeps 8 and does not take a project's number.
5. **The records go with the project.** They are `card_transition` rows and the lane's state file,
   both deleted by `project forget`.

## Consequences added by the measurement

- An operator sees from the factory's own record whether the prediction, the hold and the lane it
  frees are worth building hot paths on (part (c)) and repairing collisions for (#1303, part (d)).
- A wait is two rows over any length of waiting, not one per scan, and a card whose wait did not
  change writes nothing; a card that leaves the queue before starting still has its wait lifted.
- The idle share is read of the time cards waited for a lane, both causes counted, so a long quiet
  period between waits does not dilute it.
