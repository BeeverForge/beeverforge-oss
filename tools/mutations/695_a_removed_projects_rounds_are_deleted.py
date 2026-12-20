r"""A removed project's scheduled rounds end with it: proven by leaving them, or deleting too much.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/695_a_removed_projects_rounds_are_deleted.py

Three claims (#695). THE REMOVAL deletes the four schedules, and when the engine does not answer it
still removes the project and says what was left and how it ends, and so does an install without
the engine's library. A ROUND THAT FIRES FOR NOBODY deletes them itself and logs one line. NOTHING
BUT A REGISTRY THAT SAYS SO is evidence that a project is gone: a missing, blank or unreadable file
deletes nothing.
"""

TEST = "tests/test_a_removed_projects_rounds_are_deleted.py"
NO_LIBRARY = "tests/test_no_front_end_pays_for_the_engines_client_by_accident.py"
SCHED = "beeverforge/runtime/temporal/schedule.py"
REGISTRY = "beeverforge/registry.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    # ── the removal ───────────────────────────────────────────────────────────────────────────
    ("the removal leaves the rounds", CATALOG,
     "        await schedule.retire_removed_rounds(project)\n",
     "        pass\n"),
    ("a name nobody registered has its schedules deleted", CATALOG,
     "        ProjectRegistry().remove(project)\n    except KeyError:\n",
     "        ProjectRegistry().remove(project)\n    except KeyError:\n"
     "        from beeverforge.runtime.temporal import schedule\n\n"
     "        await schedule.retire_removed_rounds(project)\n"),
    ("an engine that fails takes the removal's answer with it", CATALOG,
     "    except Exception as exc:  # the removal stands; a round",
     "    except KeyError as exc:  # the removal stands; a round"),
    ("what was left on the engine is not said", CATALOG,
     "        why = str(exc).split(\". \")[0]\n",
     "        return done(f\"removed {project!r}\", project=project)\n"
     "        why = str(exc).split(\". \")[0]\n"),
    ("the product sweep is left behind", SCHED,
     "asyncio.wait_for(retire_project_rounds(project_name, product=True), bound)",
     "asyncio.wait_for(retire_project_rounds(project_name, product=False), bound)"),
    ("a silent engine holds the removal", SCHED,
     "        return await asyncio.wait_for(retire_project_rounds(project_name, product=True), "
     "bound)\n",
     "        return await retire_project_rounds(project_name, product=True)\n"),
    ("a silent engine is said with no words", SCHED,
     "raise TimeoutError(str(exc) or f\"it did not answer within {bound:g}s\") from exc",
     "raise TimeoutError(str(exc)) from exc"),

    ("an install without the engine's library removes nothing", CATALOG,
     "    from beeverforge.registry import ProjectRegistry\n\n"
     "    try:\n        ProjectRegistry().remove(project)\n",
     "    from beeverforge.registry import ProjectRegistry\n"
     "    from beeverforge.runtime.temporal import schedule\n\n"
     "    try:\n        ProjectRegistry().remove(project)\n", NO_LIBRARY),
    ("what such an install could not do is not said", CATALOG,
     "                    f\"deleted: they delete themselves the next time they run. \"\n"
     "                    f\"{why_the_engine_cannot_be_read(exc)}\", project=project)\n",
     "                    f\"deleted: they delete themselves the next time they run. \",\n"
     "                    project=project)\n", NO_LIBRARY),

    # ── the round that fires for nobody ───────────────────────────────────────────────────────
    ("the tech lead's watch does not end itself", ACTIVITIES,
     "    reads on the hour that matters.\"\"\"\n"
     "    if await _of_a_project_not_held(project_name):\n",
     "    reads on the hour that matters.\"\"\"\n    if False:\n"),
    ("the card questions do not end themselves", ACTIVITIES,
     "the questions the factory asked on cards.\"\"\"\n"
     "    if await _of_a_project_not_held(project_name):\n",
     "the questions the factory asked on cards.\"\"\"\n    if False:\n"),
    ("the product sweep does not end itself", ACTIVITIES,
     "invisible on the day it matters.\n    \"\"\"\n"
     "    if await _of_a_project_not_held(project_name):\n",
     "invisible on the day it matters.\n    \"\"\"\n    if False:\n"),
    ("the knowledge refresh does not end itself", ACTIVITIES,
     "    if await _of_a_project_not_held(inp.project):\n",
     "    if False:\n"),
    ("the knowledge round goes on without its project", WORKFLOW,
     "        if after or refreshed == \"no-project\":\n",
     "        if after:\n"),
    ("the orphan is deleted without a word", SCHED,
     "    if retired:\n        log.warning(\"BEEVERFORGE_ORPHAN_SCHEDULE project",
     "    if False:\n        log.warning(\"BEEVERFORGE_ORPHAN_SCHEDULE project"),
    ("an orphan the engine keeps fails the round", SCHED,
     "    except Exception as exc:  # the engine keeps them, so",
     "    except KeyError as exc:  # the engine keeps them, so"),

    # ── what is no evidence ───────────────────────────────────────────────────────────────────
    ("a registry file that does not say deletes every round", SCHED,
     "        if ProjectRegistry().holds(project_name) is not False:\n",
     "        if ProjectRegistry().holds(project_name):\n"),
    ("a file with no list of projects says that a project is gone", REGISTRY,
     "        return name in listed if isinstance(listed, dict) else None\n",
     "        return name in (listed or {})\n"),
    ("only a file with no text is taken for blank", REGISTRY,
     "        return name in listed if isinstance(listed, dict) else None\n",
     "        if not self.path.exists() or not self.path.stat().st_size:\n"
     "            return None\n        return name in (listed or {})\n"),
    ("a registry that cannot be read deletes every round", SCHED,
     "\"kept\", project_name, type(exc).__name__)\n        return False\n",
     "\"kept\", project_name, type(exc).__name__)\n"),
    ("a registry that cannot be read is said with no word", SCHED,
     "        log.warning(\"could not read whether project %r is still registered (%s) — its "
     "rounds are \"\n                    \"kept\", project_name, type(exc).__name__)\n", ""),
]
