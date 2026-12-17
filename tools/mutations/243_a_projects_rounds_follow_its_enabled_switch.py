"""#243: a project's rounds are made at once when its pickup is switched on, and since 2026-12-13
they follow `rounds` alone: turning pickup off keeps them, and a boot retires only those of a
project whose rounds are off.

Each cut is a way the rounds drift from their switch: enabling waits for a deploy again, the pickup
is read again somewhere, or the boot stops converging the registry's way.
"""

TEST = "tests/test_a_project_s_rounds_follow_its_enabled_switch.py"
CATALOG = "beeverforge/actions/catalog.py"
SCHED = "beeverforge/runtime/temporal/schedule.py"
RUN = "tests/test_a_project_s_rounds_run_whatever_its_pickup_says.py"

MUTATIONS = [
    ("enabling a project schedules nothing until the worker restarts", CATALOG,
     "    try:\n        await schedule.schedule_project_rounds(found.name)\n",
     "    try:\n        pass\n"),

    # RE-PINNED 2026-12-13: disabling used to delete the rounds; now it keeps them, and this puts
    # the deletion back
    ("turning a project's pickup off deletes its rounds again", CATALOG,
     "    if not enabled:\n        # THE ROUNDS ARE ANOTHER SWITCH",
     "    if not enabled:\n        from beeverforge.runtime.temporal import schedule as _s\n"
     "        await _s.retire_project_rounds(found.name)\n"
     "        # THE ROUNDS ARE ANOTHER SWITCH"),

    ("an engine that cannot be reached raises and undoes the switch's answer", CATALOG,
     "    except Exception as exc:  # the registry write stands; the boot",
     "    except KeyError as exc:  # the registry write stands; the boot"),

    ("the watch is left out of a project's rounds", SCHED,
     "    prefixes = [WATCH_SCHEDULE_PREFIX, OKF_SCHEDULE_PREFIX, CARD_QUESTION_SCHEDULE_PREFIX]",
     "    prefixes = [OKF_SCHEDULE_PREFIX, CARD_QUESTION_SCHEDULE_PREFIX]"),

    ("a round already gone is an error rather than the state wanted", SCHED,
     "            if exc.status != RPCStatusCode.NOT_FOUND:\n"
     "                raise\n            continue\n",
     "            raise\n", RUN),

    ("a round that already exists is left as it was instead of updated", SCHED,
     "            made.append(f\"created {sid}\")\n"
     "        except ScheduleAlreadyRunningError:\n"
     "            handle = client.get_schedule_handle(sid)\n"
     "            await handle.update(lambda _, sch=schedule: ScheduleUpdate(schedule=sch))\n"
     "            made.append(f\"updated {sid}\")\n"
     "    return made\n\n\n"
     "async def retire_project_rounds",
     "            made.append(f\"created {sid}\")\n"
     "        except ScheduleAlreadyRunningError:\n"
     "            pass\n"
     "    return made\n\n\n"
     "async def retire_project_rounds"),

    ("the boot stops retiring the rounds of a project whose rounds are off", SCHED,
     "    out += await retire_disabled_rounds()\n",
     "", RUN),

    ("the boot retires the rounds of a project whose pickup is off", SCHED,
     "ProjectRegistry().list() if p.rounds == \"off\"]",
     "ProjectRegistry().list() if not p.enabled]"),

    ("a project whose pickup is off is given no rounds at its switch", SCHED,
     "    project = ProjectRegistry().get(project_name)\n    if project.rounds == \"off\":\n",
     "    project = ProjectRegistry().get(project_name)\n    if not project.enabled:\n", RUN),

    ("a boot gives no watch to a project whose pickup is off", SCHED,
     "        if project.rounds == \"off\":\n            continue\n"
     "        sid = f\"{WATCH_SCHEDULE_PREFIX}",
     "        if not project.enabled:\n            continue\n"
     "        sid = f\"{WATCH_SCHEDULE_PREFIX}", RUN),

    ("a boot gives no knowledge refresh to a project whose pickup is off", SCHED,
     "        if project.rounds == \"off\":\n            continue\n"
     "        sid = f\"{OKF_SCHEDULE_PREFIX}",
     "        if not project.enabled:\n            continue\n"
     "        sid = f\"{OKF_SCHEDULE_PREFIX}", RUN),

    ("a boot gives no card-question sweep to a project whose pickup is off", SCHED,
     "        if project.rounds == \"off\":\n            continue\n"
     "        sid = f\"{CARD_QUESTION_SCHEDULE_PREFIX}",
     "        if not project.enabled:\n            continue\n"
     "        sid = f\"{CARD_QUESTION_SCHEDULE_PREFIX}", RUN),

    ("the card promises no answer where the pickup is off", "beeverforge/techlead/comments.py",
     "    return str(getattr(project, \"rounds\", \"on\") or \"on\") == \"on\"\n",
     "    return bool(getattr(project, \"enabled\", True))\n", RUN),

    ("a floor whose pickup is off by choice is reported as a broken pickup",
     "beeverforge/techlead/watch.py",
     "    if (state.pickup_on and state.running == 0",
     "    if (state.running == 0", RUN),

    ("the watch round stops reading the project's pickup switch",
     "beeverforge/runtime/temporal/activities.py",
     "                       pickup_on=bool(getattr(project, \"enabled\", True)))",
     "                       )", RUN),

    ("registering a project whose pickup is off leaves its rounds out", "beeverforge/api/app.py",
     "        if ProjectRegistry().get(body.name).rounds == \"off\":",
     "        if not ProjectRegistry().get(body.name).enabled:", RUN),

    ("the floor expects no watch of a project whose pickup is off",
     "beeverforge/runtime/temporal/view.py",
     "            if getattr(p, \"rounds\", \"on\") == \"off\":",
     "            if not p.enabled:", "tests/test_the_panel_says_whether_work_is_picked_up.py"),
]
