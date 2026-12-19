"""#1206, proven by breaking it — a required review check's repair is CI, waits for its verdict, and
is never recommended for skip.

SIX CLAIMS:

  1. **B1: the review of the head a repair pushed is waited for**, bounded, and a head that moves
     restarts the wait.
  2. **B2: a verdict with no findings is re-run once, not repaired**: the declared workflow, or —
     with none — the workflow run its status links to, re-run whole, and only a run of the pull
     request's own repository. A row that can only re-run failed builds re-runs nothing in its
     name, and an empty answer is nothing re-run.
  3. **A person's `resume` starts the wait over** (review of #1334, finding 3).
  4. **B3: the tech lead never recommends `skip` for a declared check with findings** — on the
     coordinator's take, and on the diagnosis of the park a spent CI budget makes, which the
     workflow hands the declared checks (review of #1334, finding 1).
  5. **B4: the park note of a spent budget shows the first lines of the findings.**
  6. **The status's words decide "no verdict"**, and its findings are not read.

The guard is `tests/test_a_review_checks_repair_is_ci_and_waits_for_its_verdict.py`.
"""

TEST = "tests/test_a_review_checks_repair_is_ci_and_waits_for_its_verdict.py"

CHECKS = "beeverforge/contracts/checks.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
DIAGNOSIS = "beeverforge/techlead/diagnosis.py"
GITHUB = "beeverforge/adapters/forge/github.py"
BASE = "beeverforge/adapters/forge/base.py"
PARK = "beeverforge/runtime/ci_park.py"

MUTATIONS = [
    # 1. B1
    ("the watch waits on a stale review for ever", WORKFLOW,
     "                        waited = workflow.now() - waiting_since < _FINDINGS_WAIT\n",
     "                        waited = True\n"),
    ("a head that moves does not restart the wait", WORKFLOW,
     "                        if waiting_since is None or asked.head != waiting_head:\n",
     "                        if waiting_since is None:\n"),

    # 2. B2
    ("an inconclusive review is re-run at every look", WORKFLOW,
     "                        if rerun_at is None:\n"
     "                            rerun_said = await self._run_the_review_again(",
     "                        if True:\n"
     "                            rerun_said = await self._run_the_review_again("),
    ("without a declared workflow the fallback is `rerun_failed` again", GITHUB,
     "            return self._rerun_the_run_behind(pr, name)\n",
     "            return self.rerun_failed(pr=pr)\n"),
    ("the linked run is re-run for its failed jobs only", GITHUB,
     'got = self._gh(["run", "rerun", rid, "--repo", repo])',
     'got = self._gh(["run", "rerun", rid, "--failed", "--repo", repo])'),
    ("a run of another repository is re-run", GITHUB,
     "        if not named or named.group(1).lower() != repo.lower():\n"
     "            return Reran()\n",
     "        if not named:\n"
     "            return Reran()\n"),
    ("a row with no `rerun_check` re-runs its failed builds in the review's name", BASE,
     "    if not callable(ask):\n"
     "        return None\n"
     "    try:\n"
     "        names = ask(pr=pr, name=name)\n",
     "    if not callable(ask):\n"
     "        return rerun_failed_of(forge, pr)\n"
     "    try:\n"
     "        names = ask(pr=pr, name=name)\n"),
    ("an empty re-run is read as a re-run", ACTIVITIES,
     "        if not reran:  # `Reran` is a list",
     "        if reran is None:  # `Reran` is a list"),

    # 3. finding 3
    ("a person's resume keeps the spent wait and re-run", WORKFLOW,
     '                waiting_head, waiting_since, rerun_at, rerun_said = "", None, None, ""\n'
     "                continue  # 'resume' → read the checks again (the person settled it)\n",
     "                continue  # 'resume' → read the checks again (the person settled it)\n"),

    # 4. B3
    ("a repair decision names no declared check", CHECKS,
     "            declared=[c.name for c in fixable if c.declared])\n",
     "            )\n"),
    ("the spent-budget park carries no declared check", WORKFLOW,
     "                        declared_checks=list(asked.declared) if asked is not None else [],\n",
     "                        declared_checks=[],\n"),
    ("the diagnosis of a park is handed no declared check", WORKFLOW,
     "                                          declared_checks=list(parked.declared_checks)),\n",
     "                                          declared_checks=[]),\n"),
    ("the impediment diagnosis drops the declared checks", ACTIVITIES,
     "                            declared_checks=list(inp.declared_checks))\n",
     "                            declared_checks=[])\n"),
    ("the diagnosis is not told where the findings are", DIAGNOSIS,
     '         if declared_checks else "") + "Produce your HandOff json."\n',
     '         if False else "") + "Produce your HandOff json."\n'),
    ("the diagnosis keeps a suggested `skip`", DIAGNOSIS,
     "        return never_skip_findings(parse_handoff(_final_text(res), issue=num), "
     "declared_checks)\n",
     "        return parse_handoff(_final_text(res), issue=num)\n"),
    ("the coordinator's `skip` stands for a declared check", ACTIVITIES,
     '    if advice.recommend.strip().lower() != "skip":\n'
     "        return advice\n",
     "    if True:\n"
     "        return advice\n"),

    # 5. B4
    ("the park note shows a review's findings as a log excerpt", PARK,
     "    if review:\n",
     "    if False:\n"),

    # 6. the status's words
    ("an inconclusive status is read for findings", CHECKS,
     "            if c.inconclusive:\n"
     "                # A VERDICT WITH NO FINDINGS",
     "            if False:\n"
     "                # A VERDICT WITH NO FINDINGS"),
]
