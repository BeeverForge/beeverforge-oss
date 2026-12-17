"""#1200, proven by breaking it — a check the project names settles NOT VERIFIED for the merge, on
the head commit and nowhere else.

THE CLAIMS:

  1. **The head commit is read, and the check is asked of that commit** (the `headRefOid` read).
  2. **Statuses are read newest first**: the latest report of a context is the one that stands.
  3. **A check nobody reported, or a read that failed, is never a pass** (`absent`, `unreadable`).
  4. **The hold is lifted only when a check is NAMED and the caller says it passed** — neither
     half alone (`check_settles and manifest.merge_verified_by`).
  5. **Only `success` is `settled`** (`_settled_by_the_named_check`).
  6. **The merge loop's named-check arm** exists, and merges only on the word `settled`: of a job
     a person would merge (`not result.auto_merge`), of a pull request checks have reported on
     (`not unverified`), after the description is made current.
  7. **On a result with a plan (proof at the source), the check settles what the plan could not
     verify, and nothing it holds for a person**: a criterion found not met, a `manual-verify`.

Run: `python tools/mutate.py tools/mutations/1200_a_named_check_on_the_head_settles_not_verified.py`
"""

TEST = "tests/test_a_named_check_settles_not_verified_for_the_merge.py"
HEADS = "tests/test_the_head_commits_check_is_read_from_the_forge.py"
LOOP = "tests/test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop.py"
GUARDS = "tests/test_the_named_check_arm_of_the_merge_loop_keeps_its_guards.py"
CONTRACT = "tests/test_every_forge_answers_the_head_commits_check_in_the_same_words.py"
GITHUB = "beeverforge/adapters/forge/github.py"
BASE = "beeverforge/adapters/forge/base.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
FLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    ("the head commit is not read: a fixed commit is asked for the check", GITHUB,
     '        sha = (got.stdout or "").strip() if got is not None and got.returncode == 0 else ""\n',
     '        sha = "0" * 40\n', HEADS),
    ("statuses are read oldest first: a stale report stands over the newest", GITHUB,
     "        for row in statuses:\n            if isinstance(row, dict) and row.get(\"context\")",
     "        for row in reversed(statuses):\n"
     "            if isinstance(row, dict) and row.get(\"context\")", HEADS),
    ("a check nobody reported on the head counts as a pass", GITHUB,
     '                return "success" if row.get("conclusion") == "success" else "failure"\n'
     '        return "absent"\n',
     '                return "success" if row.get("conclusion") == "success" else "failure"\n'
     '        return "success"\n', HEADS),
    ("a head that could not be read counts as a pass", GITHUB,
     '        if not re.fullmatch(r"[0-9a-fA-F]{7,64}", sha):\n            return "unreadable"\n',
     '        if not re.fullmatch(r"[0-9a-fA-F]{7,64}", sha):\n            return "success"\n',
     HEADS),
    ("a failed read of the statuses counts as a pass", GITHUB,
     '        if not isinstance(statuses, list) or not isinstance(runs, dict):\n'
     '            return "unreadable"\n',
     '        if not isinstance(statuses, list) or not isinstance(runs, dict):\n'
     '            return "success"\n', HEADS),
    ("a forge that cannot read a commit's checks counts as a pass", BASE,
     '    if not callable(ask):\n        return "unreadable"\n',
     '    if not callable(ask):\n        return "success"\n', CONTRACT),
    ("a forge whose read raised counts as a pass", BASE,
     '        log.info("%s could not read %r on the head of %s (%s)", type(forge).__name__, check, pr,\n'
     '                 str(exc)[:160])\n        return "unreadable"\n',
     '        log.info("%s could not read %r on the head of %s (%s)", type(forge).__name__, check, pr,\n'
     '                 str(exc)[:160])\n        return "success"\n', CONTRACT),
    ("a passing check settles NOT VERIFIED though the project names none", POLICY,
     "            and not (check_settles and manifest.merge_verified_by)):\n",
     "            and not check_settles):\n"),
    ("a named check settles NOT VERIFIED though the caller never said it passed", POLICY,
     "            and not (check_settles and manifest.merge_verified_by)):\n",
     "            and not manifest.merge_verified_by):\n"),
    ("a passing check settles the plan's hold though the project names none", POLICY,
     "        if the_plan_holds(result) and not (check_settles and manifest.merge_verified_by\n",
     "        if the_plan_holds(result) and not (check_settles\n"),
    ("a named check settles the plan's hold though the caller never said it passed", POLICY,
     "        if the_plan_holds(result) and not (check_settles and manifest.merge_verified_by\n",
     "        if the_plan_holds(result) and not (manifest.merge_verified_by\n"),
    ("a named check settles whatever the plan holds, a person's hold included", POLICY,
     "                                           and not the_plan_holds_for_a_person(result)):\n",
     "                                           and True):\n"),
    ("a criterion found not met is settled by a check", POLICY,
     "    return bool(plan.not_met or plan.by_hand)\n",
     "    return bool(plan.by_hand)\n"),
    ("a declared manual verification is settled by a check", POLICY,
     "    return bool(plan.not_met or plan.by_hand)\n",
     "    return bool(plan.not_met)\n"),
    ("a check that is still pending, failed or absent is said to have settled it", ACTS,
     '    return "settled" if on_the_head == "success" else on_the_head\n',
     '    return "settled"\n', LOOP),
    ("the poll says `settled` whatever the activity answered", ACTS,
     '    return SETTLED_BY_THE_NAMED_CHECK if said == "settled" else state\n',
     '    return SETTLED_BY_THE_NAMED_CHECK\n', LOOP),
    ("the poll asks the named check of a pull request the forge calls blocked too", ACTS,
     '    if inp.result is None or state not in ("clean", "unstable"):\n',
     '    if inp.result is None:\n', LOOP),
    ("the poll never asks the named check", ACTS,
     '    if inp.result is None or state not in ("clean", "unstable"):\n',
     '    if True:\n', LOOP),
    ("a failed ask of the named check fails the poll", ACTS,
     '        activity.logger.warning("could not ask the named check on %s (%s)", inp.pr_url,\n'
     '                                str(exc)[:160])\n        return state\n',
     '        raise\n', LOOP),
    ("the loop hands the poll no result, so nothing is ever settled", FLOW,
     "result=None if result.auto_merge else result),",
     "result=None),", LOOP),
    ("the loop never reads the word `settled`", FLOW,
     "                settled = mstate == SETTLED_BY_THE_NAMED_CHECK\n",
     "                settled = False\n", LOOP),
    ("`settled` is not read as the forge's `clean`: the self-heal never sees it", FLOW,
     '                    mstate = "clean"  # it is the forge\'s `clean` first',
     '                    pass  # it is the forge\'s `clean` first', GUARDS),
    ("the named-check arm takes a job on the machine-merge path", FLOW,
     "                elif settled and not result.auto_merge and not unverified:\n",
     "                elif settled and not unverified:\n", GUARDS),
    ("the named-check arm merges a pull request no check has reported on", FLOW,
     "                elif settled and not result.auto_merge and not unverified:\n",
     "                elif settled and not result.auto_merge:\n", GUARDS),
    ("the named-check arm merges without making the description current", FLOW,
     "                    # before a merge the policy makes, the description says what is true now\n"
     "                    await self._the_description_is_current(params, result, pr_url)\n"
     "                    merged_ok = await workflow.execute_activity(\n"
     "                        force_merge_pr,\n"
     "                        MergeCheckInput(project=params.project, pr_url=pr_url),\n"
     "                        start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)\n"
     "                    if merged_ok and await",
     "                    merged_ok = await workflow.execute_activity(\n"
     "                        force_merge_pr,\n"
     "                        MergeCheckInput(project=params.project, pr_url=pr_url),\n"
     "                        start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)\n"
     "                    if merged_ok and await", GUARDS),
    ("the named-check arm calls a merge landed without reading the pull request back", FLOW,
     '                    if merged_ok and await self._pr_status(params, pr_url) == "merged":\n',
     '                    if merged_ok:\n', GUARDS),
]
