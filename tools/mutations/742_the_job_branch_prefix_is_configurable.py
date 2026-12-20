"""A deployment chooses its job branches' prefix, and a job keeps what it started under (#742).

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/742_the_job_branch_prefix_is_configurable.py

The maintainer's decision has three parts: the default stays `beeverforge`, a value that is no
prefix is refused by name and never in a traceback, and changing the prefix strands no open pull
request. Each row cuts one place that holds one of them.
"""

TEST = "tests/test_a_job_keeps_the_branch_prefix_it_started_with.py"
T = TEST + "::"
NAMESPACE = "beeverforge/namespace.py"
BRANCH = "beeverforge/runtime/job_branch.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
STARTER = "beeverforge/runtime/temporal/starter.py"
CATALOG = "beeverforge/actions/catalog.py"
BOXED = "beeverforge/runtime/boxed_job.py"

MUTATIONS = [
    ("the setting is ignored",
     "beeverforge/namespace.py",
     "    raw = os.environ.get(JOB_BRANCH_PREFIX_ENV) or \"\"\n",
     "    raw = \"\"\n",
     T + "test_a_job_branch_starts_with_what_the_deployment_asks"),
    ("a value that is no prefix is accepted",
     "beeverforge/namespace.py",
     "    if not _A_JOB_BRANCH_PREFIX.fullmatch(raw):\n",
     "    if False:\n",
     T + "test_a_value_no_branch_can_start_with_is_refused_by_name"),
    ("a bare setting is no longer the product's name",
     "beeverforge/namespace.py",
     "    if not raw.strip():\n"
     "        return BRANCH_PREFIX\n",
     "    if not raw.strip():\n"
     "        return \"task\"\n",
     T + "test_a_job_branch_starts_with_what_the_deployment_asks"),
    ("the name ignores the prefix it is handed",
     "beeverforge/namespace.py",
     "    name = f\"{prefix or BRANCH_PREFIX}/{bare}\"\n",
     "    name = f\"{BRANCH_PREFIX}/{bare}\"\n",
     T + "test_a_job_branch_starts_with_what_the_deployment_asks"),
    ("a value that is no prefix is refused when the package is imported",
     "beeverforge/namespace.py",
     "_A_JOB_BRANCH_PREFIX = re.compile(r\"[a-z][a-z0-9_-]{0,39}\")\n",
     "_A_JOB_BRANCH_PREFIX = re.compile(r\"[a-z][a-z0-9_-]{0,39}\")\n"
     "if os.environ.get(JOB_BRANCH_PREFIX_ENV) and not _A_JOB_BRANCH_PREFIX.fullmatch(\n"
     "        os.environ[JOB_BRANCH_PREFIX_ENV]):\n"
     "    raise ValueError(JOB_BRANCH_PREFIX_ENV)\n",
     T + "test_a_bad_value_ends_no_process_that_is_loading_the_package"),
    ("the doctor does not read the setting",
     "beeverforge/doctor.py",
     "        job_branch_prefix=namespace.job_branch_prefix,\n",
     "",
     T + "test_the_real_doctor_reads_the_setting"),
    ("the doctor calls a value that starts no job green",
     "beeverforge/doctor.py",
     "            \"job_branches\", False, f\"no job starts here: {exc}\",\n",
     "            \"job_branches\", True, f\"no job starts here: {exc}\",\n",
     T + "test_doctor_points_at_a_value_that_starts_no_job"),
    ("the worker says nothing of a value that starts no job",
     "beeverforge/runtime/temporal/worker.py",
     "        log.error(\"BEEVERFORGE_JOB_BRANCH_PREFIX_REFUSED no job starts here: %s\", exc)\n",
     "        pass\n",
     T + "test_a_worker_booted_on_a_bad_value_says_so_in_a_line_and_boots"),
    ("the poller starts jobs on a value that is no prefix",
     "beeverforge/runtime/temporal/activities.py",
     "            prefix = await asyncio.to_thread(job_branch.for_a_new_job, project, issue)\n",
     "            prefix = \"\"\n",
     T + "test_the_poller_starts_nothing_on_it"),
    ("the poller does not stamp the prefix on the job",
     "beeverforge/runtime/temporal/activities.py",
     "                          branch_prefix=prefix,\n",
     "",
     T + "test_the_poller_stamps_the_prefix"),
    ("the command line starts a job on a value that is no prefix",
     "beeverforge/runtime/temporal/starter.py",
     "        prefix = job_branch.for_a_new_job(project, args.issue)\n",
     "        prefix = \"\"\n",
     T + "test_the_command_line_ends_in_a_sentence"),
    ("the command line does not stamp the prefix on the job",
     "beeverforge/runtime/temporal/starter.py",
     "            branch_prefix=prefix,\n",
     "",
     T + "test_the_command_line_stamps_it"),
    ("the scan button starts jobs on a value that is no prefix",
     "beeverforge/actions/catalog.py",
     "        namespace.job_branch_prefix()\n",
     "        pass\n",
     T + "test_the_scan_button_starts_nothing_and_says_why"),
    ("the scan button does not stamp the prefix on the job",
     "beeverforge/actions/catalog.py",
     "                              branch_prefix=prefix,  # #742\n",
     "",
     T + "test_the_button_stamps_it"),
    ("a start by name does not stamp the prefix on the job",
     "beeverforge/actions/catalog.py",
     "                           branch_prefix=await asyncio.to_thread(  # #742\n"
     "                               job_branch.for_a_new_job, found, issue),\n",
     "",
     T + "test_a_start_by_name_and_the_button_stamp_it"),
    ("an attended run works on a branch of the product's name",
     "beeverforge/cli.py",
     "build_runner(view, issue, sandbox=sandbox, image=image, branch_prefix=prefix,\n",
     "build_runner(view, issue, sandbox=sandbox, image=image,\n",
     T + "test_an_attended_run_works_on_it"),
    ("a pull request is not recorded with the branch it is open from",
     "beeverforge/lifecycle/handed_back.py",
     "                facts[BRANCH] = opened_from\n",
     "                pass\n",
     T + "test_a_new_job_of_a_card_goes_on_where_its_open_pull_request_is"),
    ("a new job takes the new prefix whatever its open pull request",
     "beeverforge/runtime/job_branch.py",
     "    chosen = before if before != wanted and _is_open(project, card, before, forge) "
     "else wanted\n",
     "    chosen = wanted\n",
     T + "test_a_new_job_of_a_card_goes_on_where_its_open_pull_request_is"),
    ("the record of the card's branch is not read",
     "beeverforge/runtime/job_branch.py",
     "        for row in reversed(getattr(history, \"rows\", ()) or ()):\n",
     "        for row in ():\n",
     T + "test_a_new_job_of_a_card_goes_on_where_its_open_pull_request_is"),
    ("a pull request that could not be asked about is none",
     "beeverforge/runtime/job_branch.py",
     "    if url is None or (url and not state):\n",
     "    if False:\n",
     T + "test_a_card_whose_pull_request_cannot_be_asked_about_waits_alone"),
    ("a pull request that ended keeps its prefix",
     "beeverforge/runtime/job_branch.py",
     "    if state == \"open\":\n",
     "    if state:\n",
     T + "test_a_new_job_takes_the_new_prefix_once_that_pull_request_ended"),
    ("a card of another repository is asked about in the project's own",
     "beeverforge/runtime/job_branch.py",
     "    return ({\"repo\": repo} if repo and runs_elsewhere(project, repo) else {}), bare\n",
     "    return {}, bare\n",
     T + "test_a_card_of_another_repository_is_asked_about_there"),
    ("the run is not handed the prefix",
     "beeverforge/runtime/temporal/workflow.py",
     "                branch_prefix=params.branch_prefix,  # #742: …and what that branch starts "
     "with\n",
     "",
     T + "test_the_job_hands_its_prefix_to_the_run_the_repair_the_adjust_and_the_re_review"),
    ("the repair is not handed the prefix",
     "beeverforge/runtime/temporal/workflow.py",
     "                        branch_prefix=params.branch_prefix,\n"
     "                    ),\n",
     "                    ),\n",
     T + "test_the_job_hands_its_prefix_to_the_run_the_repair_the_adjust_and_the_re_review"),
    ("the adjust is not handed the prefix",
     "beeverforge/runtime/temporal/workflow.py",
     "                        branch_prefix=params.branch_prefix,\n"
     "                        source=REVIEW_THREAD",
     "                        source=REVIEW_THREAD",
     T + "test_the_job_hands_its_prefix_to_the_run_the_repair_the_adjust_and_the_re_review"),
    ("the re-review is not handed the prefix",
     "beeverforge/runtime/temporal/workflow.py",
     "                                change=params.change, branch_prefix=params.branch_prefix,\n",
     "                                change=params.change,\n",
     T + "test_the_job_hands_its_prefix_to_the_run_the_repair_the_adjust_and_the_re_review"),
    ("the conflict pass is not handed the prefix",
     "beeverforge/runtime/temporal/workflow.py",
     "                    branch_prefix=params.branch_prefix, review=params.review, auto=auto,\n",
     "                    review=params.review, auto=auto,\n",
     T + "test_every_pass_a_job_is_handed_and_every_runner_built_carries_the_prefix"),
    ("the park names the product's branch",
     "beeverforge/runtime/temporal/workflow.py",
     "                park_branch = job_branch(params.issue, change=params.change,\n"
     "                                         prefix=params.branch_prefix)\n",
     "                park_branch = job_branch(params.issue, change=params.change)\n",
     T + "test_a_job_that_parks_hands_its_diagnosis_the_branch_it_works_on"),
    ("a job past its limit names the product's branch",
     "beeverforge/runtime/temporal/workflow.py",
     "    branch = job_branch(params.issue, change=params.change, prefix=params.branch_prefix)\n",
     "    branch = job_branch(params.issue, change=params.change)\n",
     T + "test_a_pass_past_its_limit_parks_on_the_branch_the_job_works_on"),
    ("the worker builds the run's runner with the product's name",
     "beeverforge/runtime/temporal/activities.py",
     "        branch_prefix=inp.branch_prefix,\n"
     "    )\n"
     "    ",
     "    )\n"
     "    ",
     T + "test_the_worker_builds_every_runner_with_the_jobs_prefix"),
    ("the worker builds the repair's runner with the product's name",
     "beeverforge/runtime/temporal/activities.py",
     "            repo_key=repo_key, change=inp.change,\n"
     "            branch_prefix=inp.branch_prefix,\n"
     "        )).repair_ci(",
     "            repo_key=repo_key, change=inp.change,\n"
     "        )).repair_ci(",
     T + "test_the_worker_builds_every_runner_with_the_jobs_prefix"),
    ("the worker builds the re-review's runner with the product's name",
     "beeverforge/runtime/temporal/activities.py",
     "            repo_key=repo_key, change=inp.change,\n"
     "            branch_prefix=inp.branch_prefix,\n"
     "        )).review_pr(",
     "            repo_key=repo_key, change=inp.change,\n"
     "        )).review_pr(",
     T + "test_the_worker_builds_every_runner_with_the_jobs_prefix"),
    ("the worker builds the conflict pass's runner with the product's name",
     "beeverforge/runtime/temporal/activities.py",
     "            repo_key=repo_key, change=inp.change,\n"
     "            branch_prefix=inp.branch_prefix,\n"
     "        ))\n"
     "        return runner.settle_a_conflict(",
     "            repo_key=repo_key, change=inp.change,\n"
     "        ))\n"
     "        return runner.settle_a_conflict(",
     T + "test_the_worker_builds_every_runner_with_the_jobs_prefix"),
    ("an adjust repairs on the product's name",
     "beeverforge/runtime/temporal/activities.py",
     "                           branch_prefix=inp.branch_prefix,\n"
     "                           sandbox=inp.sandbox, attempt=inp.attempt, change=inp.change)",
     "                           sandbox=inp.sandbox, attempt=inp.attempt, change=inp.change)",
     T + "test_the_worker_builds_every_runner_with_the_jobs_prefix"),
    ("a remote run is not told the prefix",
     "beeverforge/runtime/temporal/activities.py",
     "                   **_the_prefix_env(inp.branch_prefix),\n"
     "                   **_the_names_env(inp.names_tests)",
     "                   **_the_names_env(inp.names_tests)",
     T + "test_a_remote_box_works_under_the_jobs_prefix_and_not_its_own_machines"),
    ("a remote re-review is not told the prefix",
     "beeverforge/runtime/temporal/activities.py",
     "                   **_the_prefix_env(inp.branch_prefix),\n"
     "                   **_the_change_env(inp.change), **_the_decided_env(inp.decided_from)},",
     "                   **_the_change_env(inp.change), **_the_decided_env(inp.decided_from)},",
     T + "test_a_remote_box_works_under_the_jobs_prefix_and_not_its_own_machines"),
    ("a remote repair is not told the prefix",
     "beeverforge/runtime/temporal/activities.py",
     "**_the_change_env(inp.change), **_the_prefix_env(inp.branch_prefix)},",
     "**_the_change_env(inp.change)},",
     T + "test_a_remote_box_works_under_the_jobs_prefix_and_not_its_own_machines"),
    ("a remote conflict pass is not told the prefix",
     "beeverforge/runtime/temporal/activities.py",
     "**_the_change_env(inp.change),\n"
     "                   **_the_prefix_env(inp.branch_prefix)},",
     "**_the_change_env(inp.change)},",
     T + "test_a_remote_box_works_under_the_jobs_prefix_and_not_its_own_machines"),
    ("a remote box reads the prefix of its own machine",
     "beeverforge/runtime/boxed_job.py",
     "        branch_prefix=env.get(\"BEEVERFORGE_BRANCH_PREFIX\") or \"\",\n",
     "        branch_prefix=env.get(\"BEEVERFORGE_JOB_BRANCH_PREFIX\") or \"\",\n",
     T + "test_a_remote_box_works_under_the_jobs_prefix_and_not_its_own_machines"),
    ("a remote box does not hand its runner the prefix",
     "beeverforge/runtime/boxed_job.py",
     "    if prefix:\n"
     "        return {\"change\": change, \"branch_prefix\": prefix}\n",
     "",
     T + "test_a_remote_box_works_under_the_jobs_prefix_and_not_its_own_machines"),
    ("the factory drops the prefix it is given",
     "beeverforge/factory.py",
     "        branch_prefix=branch_prefix,  # #742: the prefix this job was started under\n",
     "",
     T + "test_the_factory_hands_the_runner_the_prefix_it_is_given"),
    ("the runner names the branch with the product's name",
     "beeverforge/orchestrator/machine.py",
     "        return namespace.job_branch(ticket.id, change=self.change, "
     "prefix=self.branch_prefix)\n",
     "        return namespace.job_branch(ticket.id, change=self.change)\n",
     T + "test_a_repair_pushes_to_the_branch_the_open_pull_request_follows"),
    ("the panel's card looks under the product's name only",
     "beeverforge/runtime/card_state.py",
     "        url, _ = pull_request_of(project, ref, forge)\n",
     "        url = forge.pr_for_head(f\"beeverforge/{str(ref).lstrip('#')}\")\n",
     T + "test_the_readers_ask_through_that_one_function"),
    ("a card's test evidence looks under the product's name only",
     "beeverforge/runtime/test_evidence.py",
     "        pr = pr or str(pull_request_of(project, ref, forge)[0] or \"\")\n",
     "        pr = pr or str(forge.pr_for_head(f\"beeverforge/{str(ref).lstrip('#')}\") or \"\")\n",
     T + "test_the_readers_ask_through_that_one_function"),
    ("a preview started by hand looks under the product's name only",
     "beeverforge/preview/demand.py",
     "    url, branch = pull_request_of(project, token, forge)\n",
     "    branch = namespace.job_branch(token)\n"
     "    url = forge.pr_for_head(branch)\n",
     T + "test_the_readers_ask_through_that_one_function"),
    ("a requirement's siblings are looked for under the product's name only",
     "beeverforge/preview/siblings.py",
     "            url, branch = pull_request_of(project, f\"{repo}#{number}\", forge, repo=repo)\n",
     "            branch = f\"beeverforge/{number}\"\n"
     "            url = forge.pr_for_head(branch, repo=repo)\n",
     T + "test_the_readers_ask_through_that_one_function"),
    ("a card record whose store cannot be built fails the job that reads it",
     "beeverforge/runtime/job_branch.py",
     "        try:\n"
     "            history = endings.history_of(project, spelled)\n"
     "        except Exception as exc:  # noqa: BLE001 — a record that cannot be read is not "
     "an empty one\n"
     "            log.warning(\"the record of %s %s could not be read (%s): its job takes the "
     "prefix \"\n"
     "                        \"the deployment sets, as a card whose record says none does\",\n"
     "                        getattr(project, \"name\", \"?\"), spelled, str(exc)[:160])\n"
     "            return \"\"\n",
     "        history = endings.history_of(project, spelled)\n",
     T + "test_a_card_whose_record_cannot_be_read_keeps_the_job_alive"),
    ("a record is credited to the card of the product's prefix only",
     "beeverforge/product/design_records.py",
     "        prefixes.add(namespace.job_branch_prefix())  # #742: the deployment's own, "
     "beside ours\n",
     "        pass\n",
     T + "test_a_record_is_credited_to_the_card_whose_branch_added_it"),
    ("a detached start starts a card whose pull request cannot be asked about",
     "beeverforge/actions/catalog.py",
     "    from beeverforge.runtime import job_branch\n\n"
     "    try:\n"
     "        await asyncio.to_thread(job_branch.for_a_new_job, found, issue)\n"
     "    except namespace.BadJobBranchPrefix as exc:\n"
     "        return refused(INVALID, str(exc))\n"
     "    except job_branch.PullRequestUnread as exc:\n"
     "        return refused(UNAVAILABLE, str(exc))\n\n"
     "    # A SHARED BOARD'S CARD IS CLAIMED BY ITS DURABLE JOB (#749). The detached "
     "`beeverforge run`\n",
     "    from beeverforge.runtime import job_branch\n\n"
     "    # A SHARED BOARD'S CARD IS CLAIMED BY ITS DURABLE JOB (#749). The detached "
     "`beeverforge run`\n",
     T + "test_a_detached_start_whose_pull_request_cannot_be_asked_about_is_refused"),
    ("a later telling of the pull request erases the branch its job opened from",
     "beeverforge/runtime/job_branch.py",
     "            if not branch and \"job_state\" not in facts:\n"
     "                continue\n",
     "            if False:\n"
     "                continue\n",
     T + "test_a_telling_of_the_pull_request_does_not_erase_the_branch_its_job_opened_from"),
    ("a pass input built in the package carries no branch prefix",
     "beeverforge/runtime/temporal/workflow.py",
     "                        branch_prefix=params.branch_prefix,\n"
     "                        source=REVIEW_THREAD",
     "                        source=REVIEW_THREAD",
     T + "test_every_pass_a_job_is_handed_and_every_runner_built_carries_the_prefix"),
    ("a job params built in the package carries no branch prefix",
     "beeverforge/runtime/temporal/activities.py",
     "                          branch_prefix=prefix,\n",
     "",
     T + "test_every_pass_a_job_is_handed_and_every_runner_built_carries_the_prefix"),
    ("a runner built in the package carries no branch prefix",
     "beeverforge/cli.py",
     "build_runner(view, issue, sandbox=sandbox, image=image, branch_prefix=prefix,\n",
     "build_runner(view, issue, sandbox=sandbox, image=image,\n",
     T + "test_every_pass_a_job_is_handed_and_every_runner_built_carries_the_prefix"),
    ("a running cards serial paths look under the product's name only",
     "beeverforge/runtime/temporal/activities.py",
     "            pr, _ = await asyncio.wait_for(\n"
     "                asyncio.to_thread(job_branch.pull_request_of, project, ref.lstrip(\"#\"), forge),\n"
     "                timeout=30)\n",
     "            pr = await asyncio.wait_for(\n"
     "                asyncio.to_thread(lambda: forge.pr_for_head(f\"beeverforge/{ref}\")),\n"
     "                timeout=30)\n",
     T + "test_every_other_reader_of_a_cards_pull_request_asks_that_one_function"),
    ("a card waited on as a prerequisite looks under the product's name only",
     "beeverforge/runtime/temporal/activities.py",
     "                url, _ = await asyncio.to_thread(job_branch.pull_request_of, project, spelled,\n"
     "                                                 forge)\n",
     "                url = forge.pr_for_head(f\"beeverforge/{spelled}\")\n",
     T + "test_every_other_reader_of_a_cards_pull_request_asks_that_one_function"),
    ("a recheck looks under the product's name only",
     "beeverforge/actions/catalog.py",
     "        pr, _ = await asyncio.to_thread(pull_request_of, proj, issue, forge)\n",
     "        pr = forge.pr_for_head(f\"beeverforge/{issue}\")\n",
     T + "test_every_other_reader_of_a_cards_pull_request_asks_that_one_function"),
    ("a delivery read through a later deploy looks under the product's name only",
     "beeverforge/actions/catalog.py",
     "        pr, _ = await asyncio.to_thread(pull_request_of, proj, ref, forge)\n",
     "        pr = forge.pr_for_head(f\"beeverforge/{ref}\")\n",
     T + "test_every_other_reader_of_a_cards_pull_request_asks_that_one_function"),
    ("a pass or workflow reads the deployment's setting itself",
     "beeverforge/runtime/temporal/workflow.py",
     "    branch = job_branch(params.issue, change=params.change, prefix=params.branch_prefix)\n",
     "    branch = job_branch(params.issue, change=params.change, prefix=__import__(\"os\")\n"
     "                       .environ.get(\"BEEVERFORGE_JOB_BRANCH_PREFIX\", \"\"))\n",
     T + "test_no_pass_or_workflow_reads_the_job_branch_setting"),
]
