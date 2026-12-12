"""A night GitHub drops a run of is released all the same, and a night nothing started is
written down (#906), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/906_a_night_github_drops_a_run_of_is_released_all_the_same.py

On 2026-12-03 GitHub started neither of the two runs a night had, and the night released nothing,
in silence. Now one cron line asks for nine runs a night, off the start of the hour; `due` lets
through the first to start after 02:00 in Lisbon, counting the runs that went past it; and the run
that takes a night names the night before when nothing went past then. The claims, each broken:

  the night      every run releases; none does; the night starts at midnight, or in UTC
  the runs       a run that stopped at `due` is counted, a run going past now is not, this run
                 counts itself, one attempt only is read, the runs are listed from no time or
                 from tonight only, this run is placed by when it asks (review of #907)
  the gap        a missed night is never named, or every night is
  the schedule   the start of the hour again; two chances a night again
  the workflow   the run's id is not given, the gap is not written, or to another issue; the plan
                 step `due` looks for is renamed
  the docs       RELEASING.md no longer says it
"""

TEST = "tests/test_main_is_released_every_night.py"
SCRIPT = "scripts/nightly_release.py"
WORKFLOW = ".github/workflows/nightly-release.yml"
RELEASING = "docs/RELEASING.md"

MUTATIONS = [
    # ── the night ───────────────────────────────────────────────────────────────────────────
    ("THE DEFECT, ONE WAY: every run of a night releases", SCRIPT,
     "    return not any(night <= when for when in taken)\n",
     "    return True\n"),

    ("THE DEFECT, THE OTHER WAY: no run releases, and the night is lost", SCRIPT,
     "    return not any(night <= when for when in taken)\n",
     "    return False\n"),

    ("the night starts at midnight in Lisbon, not at 02:00", SCRIPT,
     "    day = local.date() if local.hour >= HOUR else local.date() - dt.timedelta(days=1)\n",
     "    day = local.date()\n"),

    ("the night is counted in UTC, not in Lisbon", SCRIPT,
     "    local = now.astimezone(ZONE)\n",
     "    local = now.astimezone(dt.UTC)\n"),

    # ── the runs ────────────────────────────────────────────────────────────────────────────
    ("a run that stopped at `due` took its night", SCRIPT,
     '    return step.get("status") == "completed"'
     ' and step.get("conclusion") not in (None, "skipped")\n',
     '    return step.get("status") == "completed"'
     ' and step.get("conclusion") not in (None,)\n'),

    ("a run going past `due` right now is not counted", SCRIPT,
     '    if step.get("status") == "in_progress":\n        return True\n',
     '    if step.get("status") == "in_progress":\n        return False\n'),

    ("this run counts itself, and never releases", SCRIPT,
     '            if other["id"] == this_run or other.get("event") == "pull_request_target":\n'
     '                continue\n',
     '            if other.get("event") == "pull_request_target":\n                continue\n'),

    ("only the last attempt of a run is read", SCRIPT,
     '                                            f"?filter=all&per_page=100"]))\n',
     '                                            f"?per_page=100"]))\n'),

    ("the runs are listed from no time", SCRIPT,
     '                                 f"?per_page=100&created=%3E%3D{since_utc}&page={page}"]))\n',
     '                                 f"?per_page=100&page={page}"]))\n'),

    ("the night before is not read: every night is named as missed", SCRIPT,
     "            since = night_of(night_of(created) - dt.timedelta(seconds=1))\n",
     "            since = night_of(created)\n"),

    ("this run is placed by when it asks, not by when it was created", SCRIPT,
     "            created = created_at(args.run, repo=repo)\n",
     "            created = dt.datetime.now(dt.UTC)\n"),

    # ── the gap ─────────────────────────────────────────────────────────────────────────────
    ("a night nothing started is never named", SCRIPT,
     "    return before.astimezone(ZONE).date()\n",
     "    return None\n"),

    ("every night is named as missed", SCRIPT,
     "    if any(before <= when < tonight for when in taken):\n        return None\n",
     "    if False:\n        return None\n"),

    ("a run that does not take its night names one missed", SCRIPT,
     '    if not due(schedule, now, taken):\n        return "due=false\\nmissed=\\n"\n',
     '    if not due(schedule, now, taken):\n        return "due=false\\nmissed=2027-01-14\\n"\n'),

    # ── the schedule ────────────────────────────────────────────────────────────────────────
    ("the runs are asked for at the start of the hour again", SCRIPT,
     'CRONS: tuple[str, ...] = ("17 1-9 * * *",)\n',
     'CRONS: tuple[str, ...] = ("0 1-9 * * *",)\n',
     TEST + "::test_no_run_is_asked_for_at_the_start_of_an_hour"),

    ("a night has two chances again", SCRIPT,
     'CRONS: tuple[str, ...] = ("17 1-9 * * *",)\n',
     'CRONS: tuple[str, ...] = ("17 1-2 * * *",)\n',
     TEST + "::test_a_night_has_chances_after_two_in_lisbon_summer_and_winter"),

    ("the workflow asks for runs the script does not know", WORKFLOW,
     '    - cron: "17 1-9 * * *"\n',
     '    - cron: "17 1-3 * * *"\n'),

    # ── the workflow ────────────────────────────────────────────────────────────────────────
    ("`due` is not given this run's id", WORKFLOW,
     ' --run "$GITHUB_RUN_ID" | tee -a "$GITHUB_OUTPUT"\n',
     ' | tee -a "$GITHUB_OUTPUT"\n'),

    ("a missed night is not written down", WORKFLOW,
     "        if: steps.due.outputs.missed != ''\n",
     "        if: false\n"),

    ("a missed night is written in an issue nobody watches", WORKFLOW,
     "          MISSED: ${{ steps.due.outputs.missed }}\n"
     "          TITLE: The nightly release did not start\n",
     "          MISSED: ${{ steps.due.outputs.missed }}\n"
     "          TITLE: A missed night\n"),

    ("the plan step `due` looks for is renamed", WORKFLOW,
     "        name: is there a release, and which\n",
     "        name: what to release\n"),

    # ── the docs ────────────────────────────────────────────────────────────────────────────
    ("RELEASING.md no longer says a dropped run does not lose the night", RELEASING,
     "however late, and every later run of that night stops there: it counts the runs of the"
     " workflow\nthat went past it, not the clock's hour. A run GitHub dropped does not lose the"
     " night. The run\n",
     "however late, and every later run of that night stops there: it counts the runs of the"
     " workflow\nthat went past it, not the clock's hour. The run\n"),
]
