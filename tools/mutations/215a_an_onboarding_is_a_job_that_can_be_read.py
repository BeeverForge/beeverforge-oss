"""#215 — an onboarding leaves a record of where it is, read while it runs and after it is gone.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/215a_an_onboarding_is_a_job_that_can_be_read.py

Rows 1-7 are the record while the run goes on. Rows 8-15 are how it ends, its process's death
included. Rows 16-20 are the records kept.
"""

TEST = "tests/test_an_onboarding_is_a_job_that_can_be_read.py"

JOB = "beeverforge/onboarding/job.py"
ONBOARD = "beeverforge/onboarding/onboard.py"

STEPS = TEST + "::test_a_repository_s_steps_are_read_while_it_is_onboarded"
PREVIEW = TEST + "::test_a_preview_in_course_is_the_step_that_is_running"
CONTEXT = TEST + "::test_the_context_is_part_of_what_is_waited_for"
ENDED = TEST + "::test_a_run_that_ended_says_each_repository_and_its_last_word"
GIVEN_UP = TEST + "::test_a_run_the_worker_gave_up_is_stopped_with_what_had_ended"
RAISED = TEST + "::test_a_run_that_raised_is_not_left_running"
KILLED = TEST + "::test_a_run_whose_process_was_killed_is_read_as_stopped"
PRUNED = TEST + "::test_the_oldest_records_are_removed_and_a_run_in_course_never_is"

MUTATIONS = [
    ("a stage that starts is not written", ONBOARD,
     "            record.doing(text)\n", "            pass\n", STEPS),
    ("a step is not told to the record", ONBOARD,
     "            record.at(repo, text)\n", "            pass\n", STEPS),
    ("the steps before the one in course still wait", JOB,
     "            one.update(state=over[\"state\"], said=over[\"said\"])\n", "            pass\n",
     STEPS),
    ("a preview in course is said waiting", ONBOARD,
     "            record.at(repo, PREVIEW, ran=steps)\n", "", PREVIEW),
    ("a proof that failed is done while the preview is proposed", ONBOARD,
     "            record.at(repo, PREVIEW, ran=steps)\n",
     "            record.at(repo, PREVIEW)\n", PREVIEW),
    ("the context in course is said waiting", ONBOARD,
     "        record.context(state=job.RUNNING)\n", "", CONTEXT),
    ("the context's end is not written", ONBOARD,
     "        record.context(repo=made.docs_repo, state=job.DONE if made.ok else job.FAILED, "
     "pr=made.pr)\n", "", CONTEXT),

    ("a repository's end is not written", ONBOARD,
     "        record.ended(repo, ok=outcome.ok, steps=steps, pr=documents[-1][\"pr\"])\n", "",
     ENDED),
    ("a run with a repository that failed is said done", ONBOARD,
     "record.end(job.DONE if document[\"ok\"] else job.FAILED, document[\"detail\"])",
     "record.end(job.DONE, document[\"detail\"])", ENDED),
    ("a run the worker gave up is said failed", ONBOARD,
     "        record.end(job.STOPPED, detail)\n", "", GIVEN_UP),
    ("a run that raised is left running", JOB,
     "            if not self.said[\"ended\"]:\n                self.end(",
     "            if False:\n                self.end(", RAISED),
    ("a process that is gone is still running", JOB,
     "    if said.get(\"state\") == RUNNING and not _alive(path):\n", "    if False:\n", KILLED),
    ("what was running when the run ended is still running", JOB,
     "        _over(self.said, state)\n", "        self.said[\"state\"] = state\n", RAISED),
    ("what was running when its process died is still running", JOB,
     "        _over(said, STOPPED)\n", "        said[\"state\"] = STOPPED\n", KILLED),
    ("an onboarding that did not start has no end", ONBOARD,
     "        record.end(job.FAILED, f\"it did not start: {detail}\")\n", "        pass\n",
     TEST + "::test_an_onboarding_the_worker_refused_has_a_record_too"),

    ("every record is kept", JOB,
     "            _forget_the_oldest(self.path.parent)\n", "", PRUNED),
    ("a run in course is removed", JOB,
     "        if _alive(path):\n            continue\n", "", PRUNED),
    ("an old record that cannot be removed stops the onboarding", JOB,
     "        except OSError as exc:\n            log.warning(\"the old onboarding record",
     "        except ZeroDivisionError as exc:\n            log.warning(\"the old onboarding record",
     TEST + "::test_an_old_record_that_cannot_be_removed_never_stops_the_onboarding"),
    ("a record that cannot be written stops the onboarding", JOB,
     "        except OSError as exc:\n            if not self._lost:\n",
     "        except ZeroDivisionError as exc:\n            if not self._lost:\n",
     TEST + "::test_a_record_that_cannot_be_written_never_stops_the_onboarding"),
    ("a run with no lock leaves a record that says it stopped", JOB,
     "            self._kept = False\n", "",
     TEST + "::test_a_run_with_no_lock_leaves_no_record_rather_than_a_false_one"),
]
