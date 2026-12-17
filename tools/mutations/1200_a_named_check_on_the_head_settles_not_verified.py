"""#1200, proven by breaking it — a check the project names settles NOT VERIFIED for the merge, on
the head commit and nowhere else.

THE CLAIMS:

  1. **The head commit is read, and the check is asked of that commit** (the `headRefOid` read).
  2. **Statuses are read newest first**: the latest report of a context is the one that stands.
  3. **A check nobody reported, or a read that failed, is never a pass** (`absent`, `unreadable`).
  4. **The hold is lifted only when a check is NAMED and the caller says it passed** — neither
     half alone (`check_settles and manifest.merge_verified_by`).
  5. **Only `success` is `settled`** (`_settled_by_the_named_check`).
  6. **The merge loop's named-check arm** exists, and asks the activity before it merges.
  7. **On a result with a plan (proof at the source), the check settles what the plan could not
     verify, and nothing it holds for a person**: a criterion found not met, a `manual-verify`.

Run: `python tools/mutate.py tools/mutations/1200_a_named_check_on_the_head_settles_not_verified.py`
"""

TEST = "tests/test_a_named_check_settles_not_verified_for_the_merge.py"
HEADS = "tests/test_the_head_commits_check_is_read_from_the_forge.py"
LOOP = "tests/test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop.py"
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
    ("the merge loop never asks whether a named check settles the merge", FLOW,
     '                elif (mstate in ("clean", "unstable") and not result.auto_merge\n'
     '                      and not unverified\n'
     '                      and workflow.patched("a-named-check-settles-not-verified")',
     '                elif (False and mstate in ("clean", "unstable") and not result.auto_merge\n'
     '                      and not unverified\n'
     '                      and workflow.patched("a-named-check-settles-not-verified")', LOOP),
    ("the merge loop merges on a clean state without asking the named check", FLOW,
     "                      and await self._the_named_check_settles(params, result, pr_url)):\n",
     "                      and True):\n", LOOP),
]
