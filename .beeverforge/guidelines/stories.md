**Stories: whoever writes or splits a ticket (product role, sizer, planner, developer, reviewer) states the real conditions and keeps it to one small PR.**

ADR-0002 bounds a plan; the lines rule is from a 2026 defect study of a sibling repo.

- One PR is at most about 500 changed lines, tests included (not generated); defects: 4% under 300 lines, 23% above 2,500.
- Split by user-visible behaviour, not layer or file; each part releases alone (`main` ships nightly).
- Each part and split child names in its criteria each of these, or "n/a because ...":
  - upgrade over the previous release's data;
  - failure, retry and cleanup, including a step stopped halfway;
  - real conditions, proven by a test CI runs, named in the criterion; the PR lists platform actions or reads used and how each failure is handled;
  - its release note, `changes/<n>.<type>.md` with the issue it closes, or `changes/<card key>.<type>.md` (such as `changes/BOSS-115.fix.md`) when it closes no numbered issue; never a guessed pull request number.
- The test keeps what the project controls real where the change touches it (git, gates, files, box, `beeverforge/testing/local_flow.py`); it fakes only forge, tracker and model, by contract-tested fakes.
- A criterion never asks for a manual run, a live-lane run or one "recorded in the PR": no developer can do that; our own instances watch live behaviour once released.
- What a part leaves undone goes into the next part's criteria, never a loose follow-up. Follow-ups obey these rules too.
- Developer: name a missing condition in the PR and cover it with tests.
- Reviewer: a missing condition without "n/a because" is not done.
