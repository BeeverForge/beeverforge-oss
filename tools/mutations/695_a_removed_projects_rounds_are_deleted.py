r"""A removed project's scheduled rounds end with it: proven by leaving them, or deleting too much.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/695_a_removed_projects_rounds_are_deleted.py

Three claims (#695). THE REMOVAL deletes the four schedules, and when the engine does not answer it
still removes the project and says what was left and how it ends. A ROUND THAT FIRES FOR NOBODY
deletes them itself and logs one line. NOTHING BUT A REGISTRY THAT WAS READ is evidence that a
project is gone: a missing, blank or unreadable file deletes nothing.
"""

TEST = "tests/test_a_removed_projects_rounds_are_deleted.py"
SCHED = "beeverforge/runtime/temporal/schedule.py"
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
    ("a registry file that is not there deletes every round", SCHED,
     "        if not registry.path.is_file() or not registry.path.stat().st_size:\n",
     "        if registry.path.is_file() and not registry.path.stat().st_size:\n"),
    ("a blank registry file deletes every round", SCHED,
     "        if not registry.path.is_file() or not registry.path.stat().st_size:\n",
     "        if not registry.path.is_file():\n"),
    ("a registry that cannot be read deletes every round", SCHED,
     "\"kept\", project_name, type(exc).__name__)\n        return False\n",
     "\"kept\", project_name, type(exc).__name__)\n"),
    ("a registry that cannot be read is said with no word", SCHED,
     "        log.warning(\"could not read whether project %r is still registered (%s) — its rounds "
     "are \"\n                    \"kept\", project_name, type(exc).__name__)\n", ""),
]
