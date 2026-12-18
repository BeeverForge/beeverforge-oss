"""#114: the poller can be held, and the hold says what it does NOT do.

The reverses are the dangerous half here. A pause that reports "drained" interrupts the very work
it was pulled to protect; a warning printed when nothing is running trains the reader to ignore
it; and an unreadable schedule flattened to ON is the same lie `view.intake` refuses one layer
down.
"""

TEST = "tests/test_the_poller_has_a_lever.py"
CLI = "beeverforge/cli.py"
CATALOG = "beeverforge/actions/catalog.py"
SCHED = "beeverforge/runtime/temporal/schedule.py"
ROWS = "tests/test_the_installation_is_changed_through_its_rows.py"
VIEW = "beeverforge/runtime/temporal/view.py"
HEALTH = "tests/test_the_factory_health_answers_a_monitor.py"

MUTATIONS = [
    # RE-PINNED 2026-12-17: the lever writes the moment it was pulled at the end of the note
    # (`stamped`), and hands back the words without it (`read_note`). The three claims are
    # unchanged.
    ("pausing what is already paused acts anyway, and overwrites the note explaining the hold",
     SCHED,
     '    if was_on == on:\n        return {"changed": False, "was_on": was_on,\n'
     '                "note": read_note(desc.schedule.state.note)[0]}\n',
     ""),

    ("the no-op reports the new note instead of the one that explains the hold", SCHED,
     '                "note": read_note(desc.schedule.state.note)[0]}',
     '                "note": note}'),

    ("pause and resume are swapped", SCHED,
     "    if on:\n        await handle.unpause(note=left)\n    else:\n        await handle.pause(note=left)",
     "    if on:\n        await handle.pause(note=left)\n    else:\n        await handle.unpause(note=left)"),

    # ── since when (2026-12-17): the engine keeps no time for a pause, so the pause writes it ────
    ("a pause leaves no record of when it was made", SCHED,
     "    left = stamped(note, datetime.now(UTC))\n", "    left = note\n"),

    ("the caller is handed the note with the time in it", SCHED,
     '    return {"changed": True, "was_on": was_on, "note": note}\n',
     '    return {"changed": True, "was_on": was_on, "note": left}\n'),

    ("the no-op answers the first pause's note with its time in it", SCHED,
     '                "note": read_note(desc.schedule.state.note)[0]}',
     '                "note": str(desc.schedule.state.note or "")}', HEALTH),

    ("a reader is handed the time as part of a person's words", VIEW,
     '        return {"known": True, "on": not state.paused, "note": words, **cadence}\n',
     '        return {"known": True, "on": not state.paused, "note": str(state.note or ""),\n'
     '                **cadence}\n', HEALTH),

    ("a pause stops saying that a running job is still running", CLI,
     '        typer.echo("  the pause holds NEW pickups only — these are already running. Wait for "\n'
     '                   "them before rolling the deployment.")',
     "        pass"),

    ("…and the reverse: the warning is printed when nothing is running", CLI,
     # RE-PINNED 2026-12-18: the line counts jobs, breakdowns and turns (`counted`)
     '    if not counted:\n        typer.echo("in flight: nothing")\n        return\n',
     '    if not counted:\n        typer.echo("in flight: nothing")\n'),

    # RE-PINNED 2026-10-20 (#741): the pause's filter moved into the `_poller_hold` row, and the
    # CLI's `_in_flight` now re-filters a list the row already filtered — so cutting the CLI alone
    # survives. The cut that matters is the row's own, read by a front end as `data.in_flight`,
    # and the new module is where a finished job beside a running one is asserted dropped.
    ("a closed job is counted as in flight (the row's answer a front end reads)", CATALOG,
     '    running = None if jobs is None else [j for j in jobs if j.get("status") == "running"]\n',
     "    running = None if jobs is None else list(jobs)\n",
     ROWS),

    ("a schedule that could not be read is reported as ON", CLI,
     '    if not intake.get("known"):\n'
     '        typer.echo("poller: UNKNOWN — the schedule could not be read (is the engine reachable?)")\n'
     "        return\n",
     ""),

    ("an unexplained hold stops saying what it cannot be told apart from", CLI,
     '                  "\\n  note: (none — nothing records why, so the next reader cannot tell this "\n'
     '                  "from an outage)"))',
     '                  ""))'),

    # RE-PINNED (#741): the hold moved into the `poller_pause`/`poller_resume` rows, and the
    # refusal by name with it — the command maps onto the row. Re-raised here, the failure reaches
    # `perform`'s catch-all, which names the row and not the poller nor where to look.
    # RE-PINNED 2026-10-20: the line before the refusal logs at INFO now, so the shell says the
    # failure once; the claim is unchanged.
    ("an unreachable engine raises instead of refusing by name", CATALOG,
     '        log.info("could not %s the poller for %s: %s", verb, by, exc)\n',
     "        raise\n"),

    ("the note stops naming who pulled the lever", CLI,
     # RE-PINNED (#741): the shell's login is read through `_shell_user` now.
     '    reason = note or f"paused by {_shell_user()} via `beeverforge poller pause`"',
     '    reason = note or ""'),
]
