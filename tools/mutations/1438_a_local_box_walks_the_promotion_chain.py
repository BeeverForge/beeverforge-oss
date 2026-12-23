"""#1438, proven by breaking it — a deployment whose box is local walks the promotion chain.

A manifest that declared `environments:` on a `worktree` or `container` box could not release to
production through the panel: `_run_promotion` ran a phase only on a remote box, and refused every
other by name after the merge (#172), while `beeverforge doctor` failed the manifest before the
first card. Now every box that is not remote runs the walk on the worker, and the doctor no longer
refuses the chain.

THREE CLAIMS:

  1. **The doctor passes the chain** on a local box, with or without a deploy watch.
  2. **The walk runs on the worker for every box that is not remote**, on the card's own repository
     (C-18): `staging` parks at the production gate with nothing tagged, an approval tags and
     observes production, a production that does not answer is held.
  3. **The stop is heard** — before the walk, during its waits and before its result is applied;
     those rows are in `452_every_activity_hears_a_stop.py`, beside every other activity's.

The guards are `tests/test_a_local_box_walks_the_promotion_chain.py` and the one beside the vendor's
cloud, `tests/test_the_cloud_is_a_directory_delete.py`.
"""

TEST = "tests/test_a_local_box_walks_the_promotion_chain.py"
CLOUD = "tests/test_the_cloud_is_a_directory_delete.py::" \
        "test_promotion_on_a_local_box_runs_on_the_worker_not_through_a_vendors_task"

DOCTOR = "beeverforge/doctor.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
FACTORY = "beeverforge/factory.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the doctor fails a chain declared on a local box again", DOCTOR,
     "    # WHETHER ANYBODY CAN BE SENT ANYWHERE (#122). A watched deploy",
     "    _local = _traits(p) if envs else None\n"
     "    if _local is not None and not _local.remote:\n"
     '        return Finding("post_merge", False, "a chain a local box cannot walk", "use a remote box")\n'
     "    # WHETHER ANYBODY CAN BE SENT ANYWHERE (#122). A watched deploy"),

    ("a local box's promotion is sent to a remote box's launcher", ACTIVITIES,
     "    if not installed_box_traits(sandbox).remote:\n        return _promote_on_this_worker(",
     "    if False:\n        return _promote_on_this_worker(",
     CLOUD),

    ("a remote box's promotion runs on the worker, outside the box's own clone", ACTIVITIES,
     "    if not installed_box_traits(sandbox).remote:\n        return _promote_on_this_worker(",
     "    if True:\n        return _promote_on_this_worker(",
     TEST + "::test_a_remote_box_still_runs_the_promotion_as_its_own_task"),

    ("every phase on the worker is a release: staging asks for an approval nobody gave", ACTIVITIES,
     '        if phase == "release":\n            result = runner.release_prod(',
     '        if True:\n            result = runner.release_prod('),

    ("no phase on the worker is a release: an approval promotes staging again", ACTIVITIES,
     '        if phase == "release":\n            result = runner.release_prod(',
     '        if False:\n            result = runner.release_prod('),

    ("the runner is built for the project's own repository, not the card's (C-18)", ACTIVITIES,
     "        runner = build_promotion_runner(view, bare_issue, repo_key=repo_key)\n",
     "        runner = build_promotion_runner(view, bare_issue)\n",
     TEST + "::test_the_worker_hands_the_runner_the_key_of_the_cards_own_repository"),

    ("the promotion runner fetches the repository under the project's key (C-18)", FACTORY,
     "    repo_path = resolve_repo_path(project, token=forge_tok or app_tok, cache_key=repo_key)\n",
     "    repo_path = resolve_repo_path(project, token=forge_tok or app_tok)\n",
     TEST + "::test_the_promotion_runner_fetches_the_repository_under_the_key_it_was_given"),

    ("a release with no approver is made by an empty one", ACTIVITIES,
     '                approver=extra_env["BEEVERFORGE_RELEASE_APPROVER"],\n',
     '                approver=extra_env.get("BEEVERFORGE_RELEASE_APPROVER", ""),\n',
     TEST + "::test_a_release_missing_what_the_approval_hands_over_names_it_and_tags_nothing"),

    # ── a failure is a result, as in the box (`boxed_job.main`) ──
    ("a failure on the worker is raised: the workflow fails and nothing is announced", ACTIVITIES,
     "    except Exception as exc:  # noqa: BLE001 — the box program's own contract, see the "
     "docstring\n",
     "    except ZeroDivisionError as exc:  # noqa: BLE001\n",
     TEST + "::test_a_promotion_that_raises_comes_back_failed_with_its_cause_and_no_credential"),

    ("a credential in the failure reaches the card", ACTIVITIES,
     "note=f\"promotion failed: {redact(str(exc) or type(exc).__name__)}\")",
     "note=f\"promotion failed: {str(exc) or type(exc).__name__}\")",
     TEST + "::test_a_promotion_that_raises_comes_back_failed_with_its_cause_and_no_credential"),

    ("a stop is taken for a failure and returned as a result (`BaseException`, not `Exception`)",
     ACTIVITIES,
     "    except Exception as exc:  # noqa: BLE001 — the box program's own contract, see the "
     "docstring\n",
     "    except BaseException as exc:  # noqa: BLE001\n",
     "tests/test_every_activity_hears_a_stop.py::"
     "test_a_job_already_stopped_promotes_nothing_on_a_local_kind"),

    # ── the whole job, through the panel's route (the issue's third criterion) ──
    ("the outcomes the promotion hands back never reach the card: the door is not asked", ACTIVITIES,
     "        else:\n            result = runner.promote(ref)\n",
     "        else:\n            result = runner.promote(ref).model_copy(update={\"handed_back\": []})\n",
     "tests/test_a_job_on_a_local_box_is_released_through_the_panels_route.py"),
]
