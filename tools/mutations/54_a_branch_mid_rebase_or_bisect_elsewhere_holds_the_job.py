"""#54, proven by breaking it — a card's branch mid-rebase or mid-bisect in another worktree holds
the job, naming the path and the remedy.

Run:  .venv/bin/python tools/mutate.py tools/mutations/54_<this file>

THE CLAIMS, each held by a row:
  1. **A rebase of the card's branch is read from `rebase-merge/` and `rebase-apply/`.**
  2. **A bisect started on the card's branch is read from `BISECT_START`.**
  3. **The hold is asked of every worktree, the repository's own included.**
  4. **The sentence names the path and the remedy of the operation.**
"""

TEST = "tests/test_a_branch_mid_rebase_or_bisect_elsewhere_holds_the_job.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"

MUTATIONS = [
    ("M1 THE DEFECT ITSELF: the hold is never asked, git's own sentence reaches the person", BOX,
     "        if midway is not None:\n            raise midway\n",
     "        if False:\n            raise midway\n"),
    ("M2 a rebase is not read from rebase-merge", BOX,
     '    for state in ("rebase-merge", "rebase-apply"):',
     '    for state in ("rebase-apply",):'),
    ("M2b a rebase is not read from rebase-apply (`git rebase --apply`)", BOX,
     '    for state in ("rebase-merge", "rebase-apply"):',
     '    for state in ("rebase-merge",):'),

    ("M3 a bisect is not read from BISECT_START", BOX,
     '    if _read_line(git_dir / "BISECT_START") == branch:',
     '    if False:'),
    ("M4 any rebase holds the job, whatever branch it names", BOX,
     '        if _read_line(git_dir / state / "head-name") == f"refs/heads/{branch}":',
     '        if _read_line(git_dir / state / "head-name") is not None:'),
    ("M5 the remedy of a rebase names no path", BOX,
     '    git = f"git -C {shlex.quote(path)}"\n    if operation == "rebase":',
     '    git = "git"\n    if operation == "rebase":'),
    ("M6 a bisect is told the rebase remedy", BOX,
     '    if operation == "rebase":\n        what, remedy',
     '    if operation:\n        what, remedy'),
]
