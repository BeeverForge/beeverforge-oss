"""#168, proven by breaking it — a job on the worktree box starts from the base the forge holds.

The worktree box cut every new job's branch from the LOCAL base of `repo_path`, and nothing fetched
it first. On a hosted forge, a project registered by path points at somebody's clone, and the
deployment that reported this measured that clone a merge behind the forge's `main` on its first
day: cards were planned, written, validated and reviewed against code no longer on the base.

THREE CLAIMS:

  1. **The start.** A new job is cut from the base read from the forge, told to this call
     alone; nothing else in the person's repository moves; a forge that cannot be asked
     stops the job by name, leaving no half-made branch or worktree behind.
  2. **The diff.** What the job is judged on — the reviewer's input, the suppression scan and its
     two re-reads, the protected-path gate, the "changed nothing" hold, `_pr_diff`/`_pr_diff_paths`
     — is measured from the commit the box started from, not from the stale local branch. A
     reopened pull request is measured from where it left the base (`merge-base`).
  3. **Where there is no forge to be behind**, nothing is fetched: a local forge's URL is the
     repository itself, and a caller that names no forge (the box proof, the first-run rehearsal)
     is not sent to `origin`.

The guard is `tests/test_a_job_branches_from_the_base_the_forge_holds.py`.
"""

TEST = "tests/test_a_job_branches_from_the_base_the_forge_holds.py"

BOX = "beeverforge/adapters/sandbox/worktree.py"
WS = "beeverforge/adapters/sandbox/base.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: a new job is cut from the local base and the forge is never asked", BOX,
     # RE-PINNED 2026-12-19 (#454): `keep` is `_added`'s answer
     "        if not kept and remote_url and not _is_this_repo(remote_url, repo_path):\n",
     "        if False:\n"),

    # RE-PINNED 2026-09-27 (review of #355): the fetch's success is now named `read`, so that a
    # failed reset can be said as a reset; the cut is the same one — the reset never runs
    ("the base is fetched but a new job is not moved onto it", BOX,
     "        if read and from_base:\n",
     "        if False:\n"),

    ("a forge that could not be asked silently leaves the job on the stale base", BOX,
     # RE-PINNED 2026-12-19 (#400): the cleanup is `_forget_the_half_made`, called from here and
     # from the `except` a raising fetch goes through
     "        if rc != 0:\n"
     "            self._forget_the_half_made(repo_path, wp, branch, drop_branch)\n",
     "        if False:\n"
     "            self._forget_the_half_made(repo_path, wp, branch, drop_branch)\n"),

    # RE-PINNED 2026-09-27 (#354, and its review): a failed reset and a forge that has no such
    # base are now each refused by name, between the cleanup and the raise; the cut is the same
    # one — the half-made branch left behind
    ("a refused job leaves its half-made branch behind", BOX,
     # RE-PINNED 2026-12-19 (#400): in `_forget_the_half_made`
     "        if drop_branch:\n"
     "            _run([\"git\", \"-C\", str(repo_path), \"branch\", \"-D\", branch])\n",
     "        if False:\n"
     "            _run([\"git\", \"-C\", str(repo_path), \"branch\", \"-D\", branch])\n"),

    ("a reopened pull request is measured from the forge's current base, not where it left it",
     BOX,
     # RE-PINNED 2026-12-19 (#400): the fetch answers the commit, and writes no `FETCH_HEAD`
     "        rc, out = _run([\"git\", \"-C\", wp, \"merge-base\", base, \"HEAD\"])\n",
     "        rc, out = _run([\"git\", \"-C\", wp, \"rev-parse\", base])\n"),

    ("a caller that names no forge is sent to `origin`", BOX,
     "        if not kept and remote_url and not _is_this_repo(remote_url, repo_path):\n"
     "            base_commit = self._read_the_forges_base(\n"
     "                repo_path=repo_path, wt=wt, base_branch=base_branch, branch=branch,\n"
     "                remote_url=remote_url,",
     "        if not kept and not _is_this_repo(remote_url, repo_path):\n"
     "            base_commit = self._read_the_forges_base(\n"
     "                repo_path=repo_path, wt=wt, base_branch=base_branch, branch=branch,\n"
     "                remote_url=remote_url or \"origin\","),

    ("THE HALF FIX: the start moves and every diff still reads the stale local branch", WS,
     "        return self.base_commit or self.base_branch\n",
     "        return self.base_branch\n"),

    ("the orchestrator's diffs ignore where the box started", MACHINE,
     "    return getattr(ws, \"base_commit\", None) or base\n",
     "    return base\n"),

    # RE-PINNED 2026-12-19: the run's five reads of the job's diff go through one helper, so one
    # row breaks the first read, the re-read after a suppression repair and the re-review's
    ("the run's read of the job's diff — the \"changed nothing\" hold, the suppression re-read and "
     "the re-review — reads the stale base", MACHINE,
     "        rc, diff = self.sandbox.run(\n"
     "            workspace=ws, command=f\"git diff {_measured_from(ws, base)}..HEAD\", "
     "timeout=120)\n",
     "        rc, diff = self.sandbox.run(\n"
     "            workspace=ws, command=f\"git diff {base}..HEAD\", timeout=120)\n"),

    ("`_pr_diff` reads the stale base", MACHINE,
     "        rc, out = self.sandbox.run(\n"
     "            workspace=ws, command=f\"git diff {_measured_from(ws, base)}..HEAD\", "
     "timeout=120\n",
     "        rc, out = self.sandbox.run(\n"
     "            workspace=ws, command=f\"git diff {base}..HEAD\", timeout=120\n"),

    ("`_pr_diff_paths` reads the stale base", MACHINE,
     "            workspace=ws, command=f\"git diff --name-only {_measured_from(ws, base)}..HEAD\",\n",
     "            workspace=ws, command=f\"git diff --name-only {base}..HEAD\",\n"),
]
