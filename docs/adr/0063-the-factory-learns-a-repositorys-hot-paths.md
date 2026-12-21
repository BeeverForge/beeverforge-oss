# ADR 0063 — The factory learns a repository's hot paths from its history

- **Status:** **Accepted** (#1304, part c). It amends
  [ADR-0007](0007-floor-frees-at-merge.md)'s hold and builds on
  [ADR-0062](0062-the-hold-compares-paths.md) and the history reading of #1304 part b.
- **Date:** 2026-12-20
- **Relates to:** ADR-0007 (the lane and the overlap hold), ADR-0062 (the hold compares paths),
  ADR-0017 (the knowledge layer and its refresh), ADR-0023 (derive, do not cache), and the
  derived files of #1303.

## Context

The hold of ADR-0062 compares the paths a card is predicted to touch, and a prediction misses
files: a version stamp changed by every change, a generated schema, a lock file, a component most
changes pass through. Measured on 21 repositories (#1304), those files exist in some repositories
and not in others, and one of them can be the whole difference between holding most neighbouring
changes and holding few. The factory already reads the same repository's history for the operator
reading of part (b): the last kept changes of the base branch, excluding dependency and translation
bots, empty changes and changes of more than 40 files, with a hot path a file changed in at least
10% of them. Those numbers are deployment settings with the script's defaults
(`BEEVERFORGE_LANE_HISTORY_CHANGES` 150, `BEEVERFORGE_LANE_HOT_SHARE` 0.10, and the look-back,
maximum-files and minimum-changes settings beside them).

## Decision

**With the knowledge refresh, the factory records a repository's hot paths, and the hold takes a
card to touch the hot paths of the directories it predicts.**

1. **What is recorded and when.** The knowledge refresh (after a merge and on its six-hourly
   schedule) records the paths changed in at least `hot_share` of the last `changes` kept changes
   of the base branch. It is deterministic, calls no model, works for any language and needs
   nothing declared in the manifest. It uses the history reading's own settings and git read
   (`observability/lane_history.py::settings`, `kept_changes`, `hot_paths_in`), so the operator
   reading and the hold cannot disagree about what is hot. The record is one small file per
   project in the shared state directory (`state/hot_paths/<project>.json`).
2. **None is never a refusal.** A repository with fewer kept changes than `min_changes` has none;
   a history that cannot be read gives none and says so in the log and the record. Neither fails
   the refresh, and the hold of ADR-0062 stands alone with no hot paths.
3. **What a card is taken to touch.** For a card compared by predicted paths, each predicted path
   contributes its directory (the root for a file at the repository's root), and a predicted
   directory contributes what is under it: the hot paths of those directories are added to the
   card's predicted paths. A hot path in a nested directory is not of a file at the root. A card
   with a person's `areas:` or a declared `areas:` map is compared by its areas as before.
4. **A derived file holds no card at the start.** A path the project declared in `derived_files`
   (#1303) is removed from a card's predicted paths, from a running card's changed paths, and from
   the hot paths a card is taken to touch, hot or not; a card whose every predicted path was
   derived compares with nothing. A conflict in a derived file is still settled at the merge by
   its command.
5. **The board shows them.** The scan reads the record only when the hold is on (a lane above one
   and `hold_overlap` not false) and the comparison is by paths. The lane reading in the board's
   answer carries each hot path and how many cards waited behind it
   (`lanes.reading(... )["hot_paths"]`), and the panel's board draws each path and the cards that
   waited behind it, for a lane above one and with at least one hot path.
6. **One lane is unchanged.** With one lane, or `hold_overlap: false`, the refresh records no hot
   paths and the scan and board read none of it: nothing new is read or computed.

## Consequences

- **A prediction's blind spot in a directory is covered without a declared map.** Two cards that
  predict different files in the directory of a hot path meet on that hot path; two cards in
  directories with no shared hot path compare files as ADR-0062 decided.
- **The knowledge refresh costs one git log of the base branch** when a project has a lane above
  one; a one-lane project pays nothing.
- **The settings are the history reading's, not a second set.** A deployment that changes them
  changes both the operator reading and the hold; whether they should be per project rather than
  per deployment is left to the maintainer.
- **A derived file no longer makes every card in its directory wait**, because it is removed before
  the comparison and from the hot-path expansion.
