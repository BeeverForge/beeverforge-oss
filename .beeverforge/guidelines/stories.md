**Stories: whoever writes or splits a ticket (product role, sizer, planner, developer, reviewer) states the real conditions and keeps it to one small PR.**

ADR-0002 bounds a plan; the lines rule is from a 2026 defect study of a sibling codebase; more in CONTRIBUTING.md.

- One PR is about 500 changed lines or fewer, tests included (generated excluded); defects rose with size: 4% under 300 lines, 23% above 2,500.
- Split by user-visible behaviour, not by layer or file. Each part releases alone: `main` ships nightly.
- Every part, each split child too, names in its criteria each of these, or "n/a because ...":
  - upgrade over the previous release's data;
  - failure, retry and cleanup paths, including a step stopped halfway;
  - real conditions, proven by a test CI runs, named in the criterion; the PR lists platform actions or reads used and how each failure is handled;
  - its `changes/<n>.<type>.md` release note.
- That test keeps what the project controls real (git, gates, files, box, `local_flow.py`); it fakes only forge, tracker and model, with contract-tested fakes.
- A criterion never asks for a manual run, a live-lane run or one "recorded in the PR": no developer can do that. Our own instances watch live behaviour once released.
- What a part leaves undone goes into the next part's criteria, never a loose follow-up.
- Developer: say in the PR which condition is missing and cover it with tests.
- Reviewer: a condition missing without "n/a because" means not done.
