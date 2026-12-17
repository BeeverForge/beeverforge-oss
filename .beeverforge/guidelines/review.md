**Review: a finding is fixed in the pull request under review, not filed as a new issue.**

- Every finding within the scope of the pull request's issue is fixed on the same branch, with
  its test, before merge. The reviewer holds the pull request as not done until it is.
- Reviewer: mark each finding in scope or out of scope, with the reason, so the author knows
  which to fix here. Check the change against the conditions in `stories.md` as well as the diff.
- A follow-up issue is allowed only for a finding outside the issue's scope, or a defect already
  in code the pull request did not touch. The pull request says which of the two, with the
  reason, and links the issue; the issue follows the story rules like any other.
- "Too big for this pull request", "nice to have" and "later" are not reasons: a finding inside
  the scope is fixed here. If the fix would push the pull request far past 500 changed lines,
  say so and split the story by behaviour (`stories.md`), carrying the finding into the next
  part's acceptance criteria.
- A finding that arrives after merge is fixed by the same author as their next change, before
  new work, not filed as a standalone issue unless it is out of scope as above.
- A factory pass that pushes (the first, a gate, review or CI repair, an `adjust`) rewrites the
  pull request's `## Change notes` from the file it leaves in `.beeverforge/out/pr-notes.md`, so the
  platform actions and how each failure is handled are kept there, current. The agent's account
  below it is the first pass's, superseded by the notes. A fix made after review is also recorded
  in its commit message (the finding and what it answers).
