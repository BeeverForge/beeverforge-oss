**Stories: whoever writes or splits a ticket (product role, sizer, planner, developer, reviewer) states the real conditions and keeps it to one small PR.**

ADR-0002 bounds a plan by files and steps; the lines rule below is this project's convention, taken from a defect analysis of a sibling codebase (2026). The release note is in CONTRIBUTING.md.

- One PR is about 500 changed lines or fewer, tests included (generated files excluded). In that analysis defects rose with size: 4% under 300 lines, 23% above 2,500.
- Split by user-visible behaviour, not by layer or by file. Each part is releasable on its own, since `main` ships nightly.
- Every part, including each child of a split, carries its own criteria naming each of these, or "n/a because ...":
  - upgrade over existing data from the previous release;
  - failure, retry and cleanup paths, including a step stopped halfway;
  - behaviour on a real install, and the platform actions or reads it relies on;
  - its `changes/<n>.<type>.md` release note.
- What a part leaves undone goes into the next part's criteria, never a loose follow-up. Follow-ups obey these rules too.
- Developer: if a condition is missing, say so in the PR and cover it with tests.
- Reviewer: a missing condition without its "n/a because" means not done.
