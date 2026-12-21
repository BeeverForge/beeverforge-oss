"""A merge is of the commit that was checked (#1303, ADR-0003) — proven by breaking it.

THE CLAIMS. The job's own merge names its commit where the forge can hold it, and on a forge that
cannot arm a pinned merge (GitHub) it hands the watch the checked head to land itself (rows 1-4).
A commit named to the `merge` action reaches the forge under the seal of the answer (rows 5-9). Each
forge merges that commit or refuses, and a malformed commit is refused before the seal is spent;
every row that answers the gate declares the reason that refusal carries (rows 10-18). The
self-heal lands the commit its clean read was made on (rows 19-20). And two readings the same work
corrected: the logs of each failed job on Azure DevOps (rows 21-22), and a diff whose empty lines
lost their space (row 23).
"""

TEST = "tests/test_a_merge_is_of_the_commit_that_was_checked.py"
LOG = "tests/test_a_repair_log_excerpt_carries_the_error.py"
LOOSENED = "tests/test_a_change_that_loosens_the_projects_checks_goes_to_a_person.py"
LAYER = "tests/test_the_action_layer.py"

MACHINE = "beeverforge/orchestrator/machine.py"
GITHUB = "beeverforge/adapters/forge/github.py"
LOCAL = "beeverforge/adapters/forge/local.py"
AZURE = "beeverforge/adapters/forge/azure_devops.py"
CATALOG = "beeverforge/actions/catalog.py"
VIEW = "beeverforge/runtime/temporal/view.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACT = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the job's merge names no commit", MACHINE,
     "            if can_arm or merge_in_hand:\n                self.forge.merge_pr(pr=pr, head=head)\n",
     "            if can_arm or merge_in_hand:\n                self.forge.merge_pr(pr=pr)\n"),

    ("the job's merge silently merges unpinned when the commit cannot be read", MACHINE,
     "        if (can_arm or merges_at_once) and not head:\n",
     "        if False and not head:\n"),

    ("a forge that cannot arm a pinned merge does not hand the watch its checked head", MACHINE,
     "        if merges_at_once and self.merge_watch:\n"
     "            # NO MERGE WAS CALLED AND NOTHING WAS ARMED: this forge cannot hold an armed merge to\n"
     "            # a named commit, so the watch lands the checked one when the forge reads it clean.\n"
     "            result.merge_head = head\n",
     "        if merges_at_once and self.merge_watch:\n"
     "            # NO MERGE WAS CALLED AND NOTHING WAS ARMED: this forge cannot hold an armed merge to\n"
     "            # a named commit, so the watch lands the checked one when the forge reads it clean.\n"
     "            result.merge_head = \"\"\n"),

    ("a runner with no durable watch leaves the checked commit unmerged", MACHINE,
     "        merge_in_hand = merges_at_once and not self.merge_watch\n",
     "        merge_in_hand = False\n"),

    ("the attended driver keeps the durable watch it does not have", "beeverforge/cli.py",
     "    runner = build_runner(view, issue, sandbox=sandbox, image=image, branch_prefix=prefix,\n"
     "                          review=review, stop=stop, merge_watch=False)",
     "    runner = build_runner(view, issue, sandbox=sandbox, image=image, branch_prefix=prefix,\n"
     "                          review=review, stop=stop)"),

    ("the commit is not sent with the answer", VIEW,
     "    checked = [head] if head else []\n", "    checked = []\n"),

    ("the commit is sent outside the seal", VIEW,
     "handle.id, answer, instruction, by, *checked)\n", "handle.id, answer, instruction, by)\n"),

    ("the job does not ask that the commit be sealed", WORKFLOW,
     "                    sealed = await self._gate_sealed(\n"
     "                        \"human_merge_gate\",\n"
     "                        [gate.get(\"answer\") or \"\", gate.get(\"instruction\") or \"\",\n"
     "                         gate.get(\"by\") or \"\", *([gate[\"head\"]] if gate.get(\"head\") else [])],\n",
     "                    sealed = await self._gate_sealed(\n"
     "                        \"human_merge_gate\",\n"
     "                        [gate.get(\"answer\") or \"\", gate.get(\"instruction\") or \"\",\n"
     "                         gate.get(\"by\") or \"\"],\n"),

    ("the activity drops the commit", ACT,
     "            merge_pr_at(forge, pr=inp.pr_url, head=inp.head)\n"
     "            return \"\"",
     "            merge_pr_at(forge, pr=inp.pr_url)\n"
     "            return \"\""),

    ("GitHub arms a merge it cannot pin to a named commit", GITHUB,
     "        target = self._repo_or_self(repo)\n"
     "        if not head:\n"
     "            p = self._gh([\"pr\", \"merge\", pr, \"--repo\", target, \"--squash\", \"--auto\"])\n",
     "        target = self._repo_or_self(repo)\n"
     "        if True:\n"
     "            p = self._gh([\"pr\", \"merge\", pr, \"--repo\", target, \"--squash\", \"--auto\"])\n"),

    ("GitHub is not told the commit", GITHUB,
     "        pinned = [\"--match-head-commit\", head]\n", "        pinned = []\n"),

    ("a push GitHub does not show yet is a refusal", GITHUB,
     "        for wait in (*self.push_shows_seconds, None):\n",
     "        for wait in (None,):\n"),

    ("a merge GitHub refuses for another reason is asked again", GITHUB,
     "            if wait is None or self.pr_head_sha(pr=pr) == head:\n",
     "            if wait is None:\n"),

    ("GitHub's mergeability read drops the head it was read on", GITHUB,
     "        if state in (\"clean\", \"unstable\") and re.fullmatch(r\"[0-9a-fA-F]{7,64}\", head):\n",
     "        if False and re.fullmatch(r\"[0-9a-fA-F]{7,64}\", head):\n"),

    ("the local forge takes a short name for the commit", LOCAL,
     "        if checked and self._sha(head, where) != checked:",
     "        if checked and not self._sha(head, where).startswith(checked):"),

    ("the local forge rebases and merges a copy of a checked commit when the base moved", LOCAL,
     "        if (checked and self._sha(head, where) and self._sha(base, where)\n"
     "                and self._git(\"merge-base\", \"--is-ancestor\", base, head, cwd=where).returncode):\n"
     "            say =",
     "        if (False and self._sha(head, where) and self._sha(base, where)\n"
     "                and self._git(\"merge-base\", \"--is-ancestor\", base, head, cwd=where).returncode):\n"
     "            say ="),

    ("a malformed commit reaches the seal", CATALOG,
     "    if head and not re.fullmatch(r\"(?:[0-9a-f]{40}|[0-9a-f]{64})\", head):\n",
     "    if False and not re.fullmatch(r\"(?:[0-9a-f]{40}|[0-9a-f]{64})\", head):\n"),

    ("a name that is not a full 40- or 64-character commit is taken as one", CATALOG,
     "    if head and not re.fullmatch(r\"(?:[0-9a-f]{40}|[0-9a-f]{64})\", head):\n",
     "    if head and not re.fullmatch(r\"[0-9a-f]{40,64}\", head):\n"),

    ("the merge row does not declare the refusal its gate can answer", CATALOG,
     "            run=_merge,\n"
     "            refuses=(INVALID, DENIED, NOT_FOUND, CONFLICT, UNAVAILABLE, FAILED),\n",
     "            run=_merge,\n"
     "            refuses=(DENIED, NOT_FOUND, CONFLICT, UNAVAILABLE, FAILED),\n", LAYER),

    ("Azure DevOps arms the merge of a named commit", AZURE,
     "        if head:\n            client.call(\"PATCH\", path, body={\n",
     "        if False:\n            client.call(\"PATCH\", path, body={\n"),

    ("Azure DevOps arms auto-complete for the job's own merge instead of the watch", AZURE,
     "    pins_its_merge_at_once = True\n",
     "    pins_its_merge_at_once = False\n"),

    ("the job's whole log is read beside its failed step's", AZURE,
     "        chosen.extend(tasks or failed_in)\n",
     "        chosen.extend(failed_in)\n", LOG),

    ("one job's failed step hides another job's failure with no failed step", AZURE,
     "    picked = {id(r) for r in chosen}\n"
     "    return [r for r in failed_records if id(r) in picked]\n",
     "    only_tasks = [r for r in failed_records\n"
     "                  if str(r.get(\"type\") or \"\").lower() == \"task\"]\n"
     "    return only_tasks or failed_records\n", LOG),

    ("the self-heal merges unpinned instead of the head its clean read was made on", WORKFLOW,
     "                    self_heal_head = (result.merge_head or state_head\n"
     "                                      if workflow.patched(_A_MERGE_NAMES_THE_COMMIT) else \"\")\n",
     "                    self_heal_head = \"\"\n"),

    ("an old history's self-heal pins the head a pass pushed instead of merging as it did",
     WORKFLOW,
     "                    self_heal_head = (result.merge_head or state_head\n"
     "                                      if workflow.patched(_A_MERGE_NAMES_THE_COMMIT) else \"\")\n",
     "                    self_heal_head = result.merge_head or state_head\n"),

    ("the mergeability read drops the head the self-heal pins to", ACT,
     "    if not inp.with_head:\n        return forge.mergeable_state(pr=inp.pr_url)\n",
     "    if True:\n        return forge.mergeable_state(pr=inp.pr_url)\n"),

    ("an empty line of a diff raises again", "beeverforge/policy/loosened.py",
     "if raw and raw[0] in \"+- \" else", "if raw[:1] in \"+- \" else", LOOSENED),

    ("a refused pinned self-heal is re-polled instead of holding", WORKFLOW,
     "                    if not merged_ok and self_heal_head:\n"
     "                        held = await self._a_merge_the_forge_cannot_pin_holds(params, result,\n"
     "                                                                               pr_url)\n"
     "                        if held is not None:\n"
     "                            return held\n"
     "                        if await self._pr_status(params, pr_url) != \"open\":\n",
     "                    if False and self_heal_head:\n"
     "                        if await self._pr_status(params, pr_url) != \"open\":\n"),

    ("a pinned self-heal refused because the pull request merged meanwhile holds instead of "
     "ending merged", WORKFLOW,
     "                    if not merged_ok and self_heal_head:\n"
     "                        held = await self._a_merge_the_forge_cannot_pin_holds(params, result,\n"
     "                                                                               pr_url)\n"
     "                        if held is not None:\n"
     "                            return held\n"
     "                        if await self._pr_status(params, pr_url) != \"open\":\n"
     "                            continue  # it landed or ended meanwhile: top of the loop says so\n",
     "                    if not merged_ok and self_heal_head:\n"
     "                        held = await self._a_merge_the_forge_cannot_pin_holds(params, result,\n"
     "                                                                               pr_url)\n"
     "                        if held is not None:\n"
     "                            return held\n"
     "                        if False and await self._pr_status(params, pr_url) != \"open\":\n"
     "                            continue  # it landed or ended meanwhile: top of the loop says so\n"),

    ("a forge that cannot arm a pinned merge still says one was armed", MACHINE,
     "        if merges_at_once and self.merge_watch:\n"
     "            # NO MERGE WAS CALLED AND NOTHING WAS ARMED: this forge cannot hold an armed merge to\n",
     "        if False:\n"
     "            # NO MERGE WAS CALLED AND NOTHING WAS ARMED: this forge cannot hold an armed merge to\n"),

    ("a GitHub pull request with no checks is withheld from its checked merge", WORKFLOW,
     "                      and (not unverified or (workflow.patched(_A_MERGE_NAMES_THE_COMMIT)\n"
     "                                              and bool(result.merge_head)))):\n",
     "                      and not unverified):\n"),

    ("a forge that cannot pin a merge is not told so and the watch re-polls", ACT,
     "    return \"\" if can_pin_a_merge(forge) else cannot(forge, \"pinned_merge\")\n",
     "    return \"\"\n"),

    ("the self-heal opens under nothing-ran from a pass head in a history before the marker",
     WORKFLOW,
     "                      and (not unverified or (workflow.patched(_A_MERGE_NAMES_THE_COMMIT)\n"
     "                                              and bool(result.merge_head)))):\n",
     "                      and (not unverified or bool(result.merge_head))):\n"),

    # RETIRED 2026-12-21: the refusal branch is reached only when `self_heal_head` is set, and
    # that is already empty before the marker (row "an old history's self-heal pins the head a
    # pass pushed instead of merging as it did"); the redundant `patched` check is removed.

    ("a forge whose merge_pr predates the keyword is not refused before the gate is answered",
     CATALOG,
     "        if forge is not None and not merge_pr_names_the_commit(forge):\n",
     "        if False:\n"),

    ("a forge is said to pin a merge when it offers only one of its three acts",
     "beeverforge/adapters/forge/base.py",
     "    return can(forge, \"pinned_merge\")\n",
     "    return asked(forge, \"force_merge_pinned\") is not None\n"),

    ("a forge whose merge_pr predates the keyword is called with head anyway", "beeverforge/adapters/forge/base.py",
     "    return declared is not None and declared.kind in (\n"
     "        inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)\n",
     "    return True\n"),

    ("a shipped forge's merge_pr stops taking head and the every-row guard catches it", GITHUB,
     '    def merge_pr(self, *, pr: str, repo: str = "", head: str = "") -> None:\n',
     '    def merge_pr(self, *, pr: str, repo: str = "") -> None:\n'),

    ("the self-heal keeps the old head after the factory moved it", WORKFLOW,
     "                    if self._the_factory_moved_the_head and state_head:\n"
     "                        result.merge_head = state_head\n"
     "                        self._the_factory_moved_the_head = False\n",
     "                    if False and state_head:\n"
     "                        result.merge_head = state_head\n"
     "                        self._the_factory_moved_the_head = False\n"),

    ("a person's adjust push does not replace the checked commit", WORKFLOW,
     "        if passed.code_changed is True:\n"
     "            pushed = _the_head_a_pass_pushed(passed)\n"
     "            if pushed:\n"
     "                result.merge_head = pushed\n"
     "                self._the_factory_moved_the_head = False\n"
     "            else:\n"
     "                self._the_factory_moved_the_head = True\n"
     "            self._it_moves_soon()\n",
     "        if passed.code_changed is True:\n"
     "            self._the_factory_moved_the_head = True\n"
     "            self._it_moves_soon()\n"),

    ("a CI repair's pushed head does not replace the checked commit", WORKFLOW,
     "                if rep.code_changed:\n"
     "                    pushed = _the_head_a_pass_pushed(rep)\n"
     "                    if pushed:\n"
     "                        result.merge_head = pushed\n"
     "                        self._the_factory_moved_the_head = False\n"
     "                    else:\n"
     "                        self._the_factory_moved_the_head = True\n",
     "                if rep.code_changed:\n"
     "                    self._the_factory_moved_the_head = True\n"),

    ("the update-branch activity does not return the head it left", ACT,
     "        for wait in (0, *getattr(forge, \"push_shows_seconds\", ())):\n"
     "            if wait:\n"
     "                time.sleep(wait)\n"
     "            left = head_sha_of(forge, inp.pr_url)\n"
     "            if left and (left != before or not before):\n"
     "                return left\n"
     "        return \"updated\"\n",
     "        return \"updated\"\n"),

    ("the core probes a forge for the pinned merge's mergeability instead of declaring it", ACT,
     "    ask = asked(forge, \"mergeable_state_at\")\n",
     "    ask = getattr(forge, \"mergeable_state_at\", None)\n",
     "tests/test_a_forge_says_what_the_factory_cannot_do_there.py"),

    ("the core reads a merge behaviour no description table names",
     "beeverforge/orchestrator/machine.py",
     "        merges_at_once = getattr(self.forge, \"pins_its_merge_at_once\", False)\n",
     "        merges_at_once = getattr(self.forge, \"pins_its_merge\", False)\n",
     "tests/test_a_forge_says_what_the_factory_cannot_do_there.py"),

    ("the local forge has a pinned merge it does not declare", LOCAL,
     "        \"deploy_history\", \"create_repository\", \"pinned_merge\",\n",
     "        \"deploy_history\", \"create_repository\",\n",
     "tests/test_a_forge_says_what_the_factory_cannot_do_there.py"),

    ("Azure DevOps has a pinned merge it does not declare", AZURE,
     "        \"test_run\", \"pinned_merge\", \"change_requests\", "
     "\"create_repository\", \"branch_protection\",\n",
     "        \"test_run\", \"change_requests\", \"create_repository\", \"branch_protection\",\n",
     "tests/test_a_forge_says_what_the_factory_cannot_do_there.py"),

    ("the update-branch head is not pinned by the self-heal", WORKFLOW,
     "                        moved = (updated if isinstance(updated, str) and updated != \"updated\"\n"
     "                                 else \"\")\n"
     "                        if moved:\n"
     "                            result.merge_head = moved\n"
     "                            self._the_factory_moved_the_head = False\n",
     "                        moved = \"\"\n"
     "                        if moved:\n"
     "                            result.merge_head = moved\n"
     "                            self._the_factory_moved_the_head = False\n"),

    ("a passing refusal on a pinned self-heal holds as if the branch moved", WORKFLOW,
     "                        if now_head and now_head != self_heal_head:\n",
     "                        if self_heal_head:\n"),

    ("a moved branch on a pinned self-heal is re-polled instead of holding", WORKFLOW,
     "                        if now_head and now_head != self_heal_head:\n",
     "                        if now_head == self_heal_head:\n"),

    ("the refused pinned hold drops the live result's branch and fields", WORKFLOW,
     "                            held = result.model_copy(update={\"state\": JobState.ON_HOLD,\n"
     "                                                             \"note\": note})\n",
     "                            held = RunResult(ticket_id=result.ticket_id,\n"
     "                                             state=JobState.ON_HOLD, pr_url=result.pr_url,\n"
     "                                             note=note)\n"),

    ("the refused pinned hold does not mark itself for the resume", WORKFLOW,
     "                            held.merge_refused = True\n",
     "                            held.merge_refused = False\n"),

    ("the refused pinned hold drops the live result the resume re-enters with", WORKFLOW,
     "                            self._refused_merge = result\n"
     "                            return held",
     "                            self._refused_merge = None\n"
     "                            return held"),

    ("an asynchronous pinned merge is read only once by the attended driver", MACHINE,
     "            for wait in _MERGE_LANDING_WAITS:\n"
     "                if wait:\n"
     "                    time.sleep(wait)\n"
     "                if self.forge.pr_merged(pr=pr):\n"
     "                    merged = True\n"
     "                    break\n",
     "            for wait in (0,):\n"
     "                if wait:\n"
     "                    time.sleep(wait)\n"
     "                if self.forge.pr_merged(pr=pr):\n"
     "                    merged = True\n"
     "                    break\n"),

    ("a pinned merge still completing ends ON_HOLD instead of PR_OPEN", MACHINE,
     "                result.state = JobState.PR_OPEN\n"
     "                result.auto_merge = True\n"
     "                self._set_state(ticket, JobState.PR_OPEN, needs_person=False)\n"
     "                return None\n",
     "                result.state = JobState.ON_HOLD\n"
     "                result.auto_merge = True\n"
     "                self._set_state(ticket, JobState.ON_HOLD, needs_person=False)\n"
     "                return None\n"),

    ("the pinned self-heal's merge is recorded as an operator's explicit instruction", AZURE,
     "                bypass=\"merged by the delivery platform's merge watch: every required check \"\n"
     "                       \"passed on this commit\"),\n",
     "                bypass=\"merged by the delivery platform on an operator's explicit instruction\"),\n"),

    ("a real repair pass records no head on its pass account", MACHINE,
     "                kind=\"adjust\" if human else \"CI repair\", words=_pass_words(rep),\n"
     "                head=self._head(ws))]\n",
     "                kind=\"adjust\" if human else \"CI repair\", words=_pass_words(rep),\n"
     "                head=\"\")]\n"),

    ("a merge asks the gate for a head and override it was never given", CATALOG,
     "    gate, bad = await _answer_gate(project=project, issue=issue, by=by, answer=\"merge\",\n"
     "                                   **({\"head\": head} if head else {}),\n"
     "                                   **({\"override\": True} if over else {}))\n",
     "    gate, bad = await _answer_gate(project=project, issue=issue, by=by, answer=\"merge\",\n"
     "                                   head=head, override=over)\n",
     "tests/test_a_persons_comment_starts_its_own_answer.py"),
]
