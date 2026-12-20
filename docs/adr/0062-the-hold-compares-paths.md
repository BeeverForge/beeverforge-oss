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
   hold every card that names a file inside. Two other paths meet when equal, or when either is a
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
