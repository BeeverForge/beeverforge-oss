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

CLASSIFY = "beeverforge/techlead/classify.py"
PARK = "tests/test_git_s_own_sentence_about_a_held_branch_is_read_as_the_tree.py"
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
     '    git = f"git -C {shlex.quote(path)}"\n    where = ',
     '    git = "git"\n    where = '),
    ("M6 a bisect is told the rebase remedy", BOX,
     '    if operation == "rebase":\n        what = "being rebased"',
     '    if True:\n        what = "being rebased"'),
    ("M8 the sentence gives no step that frees the branch once the operation ends", BOX,
     "    freeing = _the_freeing_step(then)",
     "    freeing = \"\""),

    ("M9 the repository's own checkout is never read for a rebase", BOX,
     "    if tree.main:\n        return _common_dir(repo_path)",
     "    if tree.main:\n        return None"),

    ("M10 the repository's own checkout is named as another working tree", BOX,
     '    where = f"in your repository at {path}" if main else',
     '    where = f"in another working tree, at {path}" if main else'),

    ("M11 the park reads a branch mid-rebase as an edit in the way", CLASSIFY,
     '    r"is (?:checked out|being rebased|being bisected) in (?:another working tree|your repository)",',
     '    r"is (?:checked out) in (?:another working tree|your repository)",',
     PARK),
]
