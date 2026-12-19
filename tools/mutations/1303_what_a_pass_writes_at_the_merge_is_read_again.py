"""A conflict at the merge gets one builder pass, and what a pass writes there is read again before
it merges (#1303, ADR-0003 amended) — proven by breaking it.

THE CLAIMS. The platform, not the pass, says the conflict is resolved (rows 1-4). Code written after
the verdict goes through every guard and a new review, measured from the base it stands on, and the
old verdict admits none of it (rows 5-13). No pass changes a workflow file, and the merge keeps the
ones the base changed (rows 14-16). The merge names the commit that was checked (rows 17-21).
"""

CONFLICT = "tests/test_a_conflict_gets_a_builder_pass_before_anybody_is_called.py"
AGAIN = "tests/test_what_a_pass_writes_at_the_merge_is_read_before_it_merges.py"
HEAD = "tests/test_a_merge_is_of_the_commit_that_was_checked.py"
TEST = AGAIN

MACHINE = "beeverforge/orchestrator/machine.py"
MERGE = "beeverforge/orchestrator/merge_conflict.py"
GITHUB = "beeverforge/adapters/forge/github.py"
LOCAL = "beeverforge/adapters/forge/local.py"
HOST = "beeverforge/adapters/sandbox/host_base.py"
BROUGHT = "tests/test_the_host_brings_the_base_in_for_a_conflict.py"

MUTATIONS = [
    ("a file still unmerged is taken as resolved", MERGE,
     "    elif still:\n", "    elif False:\n", CONFLICT),

    ("a marker the pass staged is merged", MERGE,
     "    elif marked:\n", "    elif False:\n", CONFLICT),

    ("a merge the pass gave up is taken for one", MACHINE,
     "        if not merge_conflict.merged(self.sandbox, ws, tip, started):\n",
     "        if False:\n", CONFLICT),

    ("a conflict that held leaves its half merge behind", MACHINE,
     "            if put_back and not merge_conflict.put_back(self.sandbox, ws, tip):\n",
     "            if False:\n", CONFLICT),

    ("what a pass wrote merges on the old verdict", MACHINE,
     "        read = len(result.agent_passes)  #", "        read = 10**6  #"),

    ("the old verdict stands while the change cannot be read", MACHINE,
     "        result.review, held, unread = None, None, \"\"\n",
     "        held, unread = None, \"\"\n"),

    ("a review that could not run lets the merge through", MACHINE,
     "        if not unread and not gone and should_auto_merge(\n",
     "        if not gone and should_auto_merge(\n"),

    ("the tests the card added may go", MACHINE,
     "        if not unread and not gone and should_auto_merge(\n",
     "        if not unread and should_auto_merge(\n"),

    ("suppressions and loosened checks are read from the old diff", MACHINE,
     "            _what_the_diff_holds(result, diff)\n            try:\n                held =",
     "            try:\n                held ="),

    ("the protected paths are the ones the first attempt touched", MACHINE,
     "        self._record_risk(result)\n        gone = ", "        gone = "),

    ("after a conflict the base's change is read as the card's", MACHINE,
     "        ws.base_commit = started.base_sha  #", "        pass  #"),

    ("after a repaired rebase the base's change is read as the card's", MACHINE,
     "                ws.base_commit = onto.under  #", "                pass  #"),

    ("the base is measured from its tip, not from where the branch stands", HOST,
     "        under = said(\"git merge-base\", run([*here, \"merge-base\", tip, commit], env=env))\n",
     "        under = tip\n", BROUGHT),

    ("the base is fetched in the job's own repository", HOST,
     "*_ONE_PACK, \"-C\", str(own), \"fetch\"", "*_ONE_PACK, \"-C\", str(git_dir), \"fetch\"",
     BROUGHT),

    ("the base's objects stay with the host", HOST,
     "env={**env, \"GIT_OBJECT_DIRECTORY\": str(git_dir / \"objects\")}", "env=env",
     BROUGHT),

    ("a red the new base has too is repaired", MACHINE,
     "                False)) and compared.settled:\n", "                False)) and False:\n",
     CONFLICT),

    ("a workflow in conflict is handed to the builder", MACHINE,
     "            if mine:\n", "            if False:\n"),

    ("the merge takes the workflows back to the card's own", MACHINE,
     "            strip_workflows = merge_conflict.workflows_as_merged(merging.workflows)"
     " + \" && \"\n",
     "            strip_workflows = \"git reset -q -- .github/workflows; \" \\\n"
     "                \"git checkout -q -- .github/workflows; \"\n"),

    ("a workflow change a pass staged is committed", MACHINE,
     "                \"git reset -q -- .github/workflows 2>/dev/null; \"\n", ""),

    ("the job's merge names no commit", MACHINE,
     "            self.forge.merge_pr(pr=pr, **({\"head\": head} if head else {}))\n",
     "            self.forge.merge_pr(pr=pr)\n"),

    ("a commit is named to a forge that cannot arm it", MACHINE,
     "self._head(ws) if getattr(self.forge, \"arms_a_named_head\", False) else \"\"\n",
     "self._head(ws)\n"),

    ("the local forge takes a short name for the commit", LOCAL,
     "        if checked and self._sha(head, where) != checked:",
     "        if checked and not self._sha(head, where).startswith(checked):", HEAD),

    ("a push GitHub does not show yet is a refusal", GITHUB,
     "        for wait in (*(self._THE_PUSH_SHOWS if head else ()), None):\n",
     "        for wait in (None,):\n", HEAD),

    ("a merge GitHub refuses for another reason is asked again", GITHUB,
     "            if wait is None or self.pr_head_sha(pr=pr) == head:\n",
     "            if wait is None:\n", HEAD),
]
