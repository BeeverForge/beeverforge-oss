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
  8. **A poll carries the job's result only to settle it** (review of 2026-12-17): only for a
     result NOT VERIFIED alone holds (`a_check_may_settle`), of a job a person merges, on the one
     ask made after the first said the named check passed on the head, and never again once the
     answer was `held`.
  9. **Only the forge's `clean` is settled, never `unstable`**: a check the branch does not require
     may still be pending.
 10. **The merge is pinned to the head the check passed on**: the head is read once, the check is
     asked of that commit, the SHA rides on `settled@<sha>` to `force_merge_pr`, and GitHub is told
     `--match-head-commit`; a forge that cannot pin, or a word with no SHA, merges nothing.

Run: `python tools/mutate.py tools/mutations/1200_a_named_check_on_the_head_settles_not_verified.py`
"""

TEST = "tests/test_a_named_check_settles_not_verified_for_the_merge.py"
HEADS = "tests/test_the_head_commits_check_is_read_from_the_forge.py"
LOOP = "tests/test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop.py"
GUARDS = "tests/test_the_named_check_arm_of_the_merge_loop_keeps_its_guards.py"
#: the loop tests the cuts of the watch and the activity are run against, one by one: the whole
#: loop file is 40-odd engine runs, and each cut needs only the ones that can see it
SIZE_NONE = LOOP + "::test_a_project_that_names_no_check_adds_nothing_to_the_history_of_a_poll"
SIZE_NAMED = LOOP + "::test_a_project_that_names_a_check_carries_the_result_only_to_settle_it"
SIZE_HELD = LOOP + "::test_a_result_held_by_what_no_check_settles_is_asked_with_once"
NEVER_CARRIED = LOOP + "::test_a_result_no_check_may_settle_is_never_carried"
MERGES = LOOP + "::test_pending_then_success_on_the_head_merges_a_not_verified_change"
PINNED = LOOP + "::test_the_merge_is_pinned_to_the_head_the_named_check_passed_on"
UNSTABLE = (LOOP + "::test_an_unstable_pull_request_with_a_check_not_required_still_pending_does_"
            "not_merge")
ACTIVITY = LOOP + "::test_a_poll_the_watch_says_cannot_settle_is_the_forges_word"
FIRST_ASK = LOOP + "::test_the_first_ask_says_passed_only_under_auto_for_a_named_check_on_the_head"
ONLY_A_PASS = LOOP + "::test_only_a_pass_on_the_head_is_settled"
FAILED_ASK = LOOP + "::test_a_failed_ask_of_the_named_check_leaves_the_forges_own_word"
READ_HEAD = LOOP + "::test_the_check_is_asked_of_the_head_that_was_read"
NO_HEAD = LOOP + "::test_a_head_that_could_not_be_read_settles_nothing"
UNPINNABLE = LOOP + "::test_a_merge_with_no_head_on_a_forge_that_cannot_pin_it_is_refused"
MAY = "tests/test_a_named_check_settles_not_verified_for_the_merge.py"
CONTRACT = "tests/test_every_forge_answers_the_head_commits_check_in_the_same_words.py"
GITHUB = "beeverforge/adapters/forge/github.py"
BASE = "beeverforge/adapters/forge/base.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
FLOW = "beeverforge/runtime/temporal/workflow.py"
IO = "beeverforge/runtime/temporal/io.py"

MUTATIONS = [
    # ── the GitHub row: the head, its statuses and check runs, the pinned merge ──────────────────
    # re-pinned 2026-12-17: the head read moved into `pr_head_sha`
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
    ("GitHub's head read keeps whatever it was answered", GITHUB,
     '        return sha if re.fullmatch(r"[0-9a-fA-F]{7,64}", sha) else ""\n',
     '        return sha\n', HEADS),
    ("a check asked of a given head is asked of the head the pull request has now", GITHUB,
     "        sha = head or self.pr_head_sha(pr=pr)\n",
     "        sha = self.pr_head_sha(pr=pr)\n", HEADS),
    ("GitHub is not told the head the merge must still be at", GITHUB,
     '                      "--match-head-commit", head])\n',
     '                      ])\n', HEADS),
    ("a pinned merge GitHub refused is taken as merged", GITHUB,
     "        if p.returncode != 0:\n"
     "            raise self._failure(p, f\"gh pr merge --admin --match-head-commit failed: \"",
     "        if False:\n"
     "            raise self._failure(p, f\"gh pr merge --admin --match-head-commit failed: \"",
     HEADS),

    # ── the core's doors: `head_check_of`, `head_sha_of`, `force_merge_at` ───────────────────────
    ("a forge that cannot read a commit's checks counts as a pass", BASE,
     '    if ask is None:\n        return "unreadable"\n',
     '    if ask is None:\n        return "success"\n', CONTRACT),
    ("a forge whose read raised counts as a pass", BASE,
     '        log.info("%s could not read %r on the head of %s (%s)", type(forge).__name__, check, pr,\n'
     '                 str(exc)[:160])\n        return "unreadable"\n',
     '        log.info("%s could not read %r on the head of %s (%s)", type(forge).__name__, check, pr,\n'
     '                 str(exc)[:160])\n        return "success"\n', CONTRACT),
    ("the core asks the check of the head the forge has now, not the one it was given", BASE,
     "        said = ask(pr=pr, check=check, head=head) if head else ask(pr=pr, check=check)\n",
     "        said = ask(pr=pr, check=check)\n", HEADS),
    ("a forge that cannot read its head is given a head", BASE,
     '    ask = asked(forge, "pr_head_sha")\n    if ask is None:\n        return ""\n',
     '    ask = asked(forge, "pr_head_sha")\n    if ask is None:\n        return "0" * 40\n', HEADS),
    ("a forge whose head read raised is given a head", BASE,
     '        log.info("%s could not read the head of %s (%s)", type(forge).__name__, pr,\n'
     '                 str(exc)[:160])\n        return ""\n',
     '        log.info("%s could not read the head of %s (%s)", type(forge).__name__, pr,\n'
     '                 str(exc)[:160])\n        return "0" * 40\n', HEADS),
    ("the core keeps any word a forge says is its head", BASE,
     '    return sha if isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{7,64}", sha) else ""\n',
     '    return sha\n', HEADS),
    ("a merge with no head to pin it to is made", BASE,
     "    if not head:\n        raise RuntimeError(",
     "    if False:\n        raise RuntimeError(", HEADS),
    ("a forge that cannot pin a merge is merged unpinned", BASE,
     "    if pinned is None:\n        raise RuntimeError(",
     "    if pinned is None:\n        return forge.force_merge(pr=pr)\n"
     "        raise RuntimeError(", HEADS),

    # ── the policy ───────────────────────────────────────────────────────────────────────────────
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
    ("the watch may hand a check a plan that holds for a person", POLICY,
     "        return the_plan_holds(result) and not the_plan_holds_for_a_person(result)\n",
     "        return the_plan_holds(result)\n", MAY),
    ("the watch may hand a check a plan that holds nothing", POLICY,
     "        return the_plan_holds(result) and not the_plan_holds_for_a_person(result)\n",
     "        return not the_plan_holds_for_a_person(result)\n", MAY),
    ("the watch reads a result with a plan as one from before proofs", POLICY,
     "    if result.proofs:\n        return the_plan_holds(result) and not",
     "    if False:\n        return the_plan_holds(result) and not", MAY),
    ("the watch may hand a check a change the review verified", POLICY,
     "    return (result.review is not None and _not_verified(result.review)\n"
     "            and not verified_in_its_kind(result))\n",
     "    return (result.review is not None and _not_verified(result.review))\n", MAY),
    ("the watch may hand a check a result with no review", POLICY,
     "    return (result.review is not None and _not_verified(result.review)\n",
     "    return (True\n", MAY),

    # ── the activity: two asks, `clean` only, the head it read ───────────────────────────────────
    ("a check that is still pending, failed or absent is said to have settled it", ACTS,
     '    return f"{SETTLED_BY_THE_NAMED_CHECK}@{head}" if on_the_head == "success" else on_the_head\n',
     '    return f"{SETTLED_BY_THE_NAMED_CHECK}@{head}"\n', ONLY_A_PASS),
    ("a head that could not be read is asked of the head the forge has now", ACTS,
     '    if not head:\n        return "unreadable"\n    on_the_head',
     '    if False:\n        return "unreadable"\n    on_the_head', NO_HEAD),
    ("the check is asked of the head the forge has now, not the one the merge is pinned to", ACTS,
     "    on_the_head = head_check_of(forge, pr_url, named, head=head)\n",
     "    on_the_head = head_check_of(forge, pr_url, named)\n", READ_HEAD),
    ("the poll asks the named check of a job the watch says no check may settle", ACTS,
     '    if not inp.may_settle or state != "clean":\n',
     '    if state != "clean":\n', ACTIVITY),
    ("the poll settles a pull request the forge calls unstable", ACTS,
     '    if not inp.may_settle or state != "clean":\n',
     '    if not inp.may_settle or state not in ("clean", "unstable"):\n', UNSTABLE),
    ("the poll never asks the named check", ACTS,
     '    if not inp.may_settle or state != "clean":\n',
     '    if True:\n', MERGES),
    ("the first ask is skipped: the poll asks the policy of a result it was not handed", ACTS,
     "        if inp.result is None:\n            passed = await",
     "        if False:\n            passed = await", MERGES),
    ("the first ask says the check passed whatever it found", ACTS,
     "            return THE_NAMED_CHECK_PASSED if passed else state\n",
     "            return THE_NAMED_CHECK_PASSED\n", SIZE_NONE),
    ("a failed ask of the named check fails the poll", ACTS,
     '        activity.logger.warning("could not ask the named check on %s (%s)", inp.pr_url,\n'
     '                                str(exc)[:160])\n        return state\n',
     '        raise\n', FAILED_ASK),
    ("the poll never says `held`, so the watch keeps handing it the result", ACTS,
     "    return HELD_WHATEVER_A_CHECK_SAYS if said == \"held\" else state\n",
     "    return state\n", SIZE_HELD),
    ("the poll says the check passed though it is still pending", ACTS,
     '    return head_check_of(_forge_for(project), pr_url, manifest.merge_verified_by) == "success"\n',
     '    return True\n', FIRST_ASK),
    ("the first ask says passed under `merge_policy: human`", ACTS,
     '    if not manifest.merge_verified_by or manifest.merge_policy != "auto":\n'
     '        return False\n',
     '    if not manifest.merge_verified_by:\n        return False\n', FIRST_ASK),
    ("an unreadable manifest is read as naming a check that passed", ACTS,
     '                                project_name, pr_url, str(exc)[:160])\n'
     '        return False\n    if not manifest.merge_verified_by',
     '                                project_name, pr_url, str(exc)[:160])\n'
     '        return True\n    if not manifest.merge_verified_by', FIRST_ASK),
    ("a merge handed a head is made unpinned", ACTS,
     "            if inp.head:\n",
     "            if False:\n", UNPINNABLE),

    # ── the watch: the result rides on one ask, the head rides to the merge ─────────────────────
    ("the watch hands the poll a job the machine merges itself", FLOW,
     "        may = (not result.auto_merge and not self._no_check_settles\n",
     "        may = (not self._no_check_settles\n", NEVER_CARRIED),
    ("the watch keeps asking with a result the poll said was held", FLOW,
     "        may = (not result.auto_merge and not self._no_check_settles\n",
     "        may = (not result.auto_merge\n", SIZE_HELD),
    ("the watch hands the poll a result no check may settle", FLOW,
     "               and a_check_may_settle(result))\n",
     "               and True)\n", NEVER_CARRIED),
    ("the watch never asks again with the result, so nothing is settled", FLOW,
     "        if said == THE_NAMED_CHECK_PASSED:\n            said = await",
     "        if False:\n            said = await", MERGES),
    ("the second ask is handed no result either", FLOW,
     "                MergeCheckInput(project=params.project, pr_url=pr_url, may_settle=True,\n"
     "                                result=result),\n",
     "                MergeCheckInput(project=params.project, pr_url=pr_url, may_settle=True),\n",
     MERGES),
    ("the watch forgets that the result is held", FLOW,
     "        if said == HELD_WHATEVER_A_CHECK_SAYS:\n            self._no_check_settles = True\n",
     "        if said == HELD_WHATEVER_A_CHECK_SAYS:\n            pass\n", SIZE_HELD),
    ("the loop never reads the word `settled`", FLOW,
     "                settled_head = settled_at(mstate)\n",
     "                settled_head = \"\"\n", MERGES),
    ("a settled word with no head is a merge", FLOW,
     "                settled = bool(settled_head)\n",
     "                settled = mstate.startswith(\"settled\")\n", GUARDS),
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
     "                    await self._the_description_is_current(params, result, pr_url)\n",
     "                    # before a merge the policy makes, the description says what is true now\n",
     GUARDS),
    ("the named-check arm merges without the head the check passed on", FLOW,
     "                        MergeCheckInput(project=params.project, pr_url=pr_url,\n"
     "                                        head=settled_head),\n",
     "                        MergeCheckInput(project=params.project, pr_url=pr_url),\n", PINNED),
    ("the named-check arm calls a merge landed without reading the pull request back", FLOW,
     '                    if merged_ok and await self._pr_status(params, pr_url) == "merged":\n',
     '                    if merged_ok:\n', GUARDS),

    # ── the word itself ──────────────────────────────────────────────────────────────────────────
    ("a word that is not `settled` is read for a head", IO,
     '    if said != SETTLED_BY_THE_NAMED_CHECK:\n        return ""\n',
     '    if False:\n        return ""\n', GUARDS),
    ("any word after `settled@` is a head to pin to", IO,
     '    return sha if re.fullmatch(r"[0-9a-fA-F]{7,64}", sha) else ""\n',
     '    return sha\n', GUARDS),
]
