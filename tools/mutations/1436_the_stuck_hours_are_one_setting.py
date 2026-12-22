"""#1436: how long a job may run at no gate before it is called stuck is one setting.

The first cuts break the setting itself: it is not read, it is read as the wrong thing, or a value
nobody can read becomes a limit. The rest break the agreement, which is what the issue is for: the
Stop offer or the rounds go back to a number of their own, or one of them reads it once at import.
The last cut puts a third reader on the default, which only the structural guard can see.
"""

TEST = "tests/test_the_stuck_hours_are_one_setting.py"
WATCH = "beeverforge/techlead/watch.py"
VIEW = "beeverforge/runtime/temporal/view.py"

MUTATIONS = [
    # -- the setting ------------------------------------------------------------------------------
    ("the setting is never read, so a deployment cannot say its own", WATCH,
     '    raw = (os.environ.get(STUCK_AFTER_ENV) or "").strip()\n    if not raw:\n'
     '        return float(LONG_RUNNING_HOURS)\n',
     '    raw = ""\n    if not raw:\n        return float(LONG_RUNNING_HOURS)\n'),

    ("the value is not trimmed, so a setting with a space is refused", WATCH,
     '    raw = (os.environ.get(STUCK_AFTER_ENV) or "").strip()\n    if not raw:\n'
     '        return float(LONG_RUNNING_HOURS)\n',
     '    raw = os.environ.get(STUCK_AFTER_ENV) or ""\n    if not raw:\n'
     '        return float(LONG_RUNNING_HOURS)\n'),

    ("the hours are cut to whole ones, so a stage cannot ask for seconds", WATCH,
     "    return hours\n", "    return float(int(hours))\n"),

    ("zero is a value, and every job is stuck as it starts", WATCH,
     "    if not (math.isfinite(hours) and hours > 0):",
     "    if not (math.isfinite(hours) and hours >= 0):"),

    ("a negative number is a value", WATCH,
     "    if not (math.isfinite(hours) and hours > 0):",
     "    if not math.isfinite(hours):"),

    ("infinity is a value, so no job is ever offered Stop", WATCH,
     "    if not (math.isfinite(hours) and hours > 0):",
     "    if not (hours > 0):"),

    ("text the setting cannot read is read as zero and not refused", WATCH,
     "    except ValueError:\n        hours = 0.0\n",
     "    except ValueError:\n        return 0.0\n"),

    ("the default moves to eight hours and nothing says so", WATCH,
     "LONG_RUNNING_HOURS = 10\n", "LONG_RUNNING_HOURS = 8\n"),

    ("a value nobody can read is refused in silence", WATCH,
     "            log.warning(", "            (lambda *a: None)("),

    ("the refusal does not say which setting it refused", WATCH,
     '            log.warning("%s=%r is not a number of hours above zero — %s hours are used",\n'
     "                        STUCK_AFTER_ENV, raw[:40], LONG_RUNNING_HOURS)",
     '            log.warning("%r is not a number of hours above zero — %s hours are used",\n'
     "                        raw[:40], LONG_RUNNING_HOURS)"),

    ("the refusal is said on every read of the job list", WATCH,
     "            _STUCK_AFTER_SAID.add(raw)\n", ""),

    # -- the agreement ----------------------------------------------------------------------------
    ("the Stop offer goes back to a number of its own", VIEW,
     "        return long_running_hours()\n", "        return 10.0\n"),

    ("the Stop offer reads the setting once, as it read the constant at import", VIEW,
     "        return long_running_hours()\n",
     '        return _wedged_after.__dict__.setdefault("at_first_read", long_running_hours())\n'),

    ("the rounds go back to the default for an armed auto-merge", WATCH,
     '        if job.hours < (long_running_hours() if job.gate == "ci" else GATE_WAIT_HOURS):',
     '        if job.hours < (LONG_RUNNING_HOURS if job.gate == "ci" else GATE_WAIT_HOURS):'),

    ("the rounds read the setting for a gate a person holds as well", WATCH,
     '        if job.hours < (long_running_hours() if job.gate == "ci" else GATE_WAIT_HOURS):',
     "        if job.hours < long_running_hours():"),

    # -- a third reader, which only the structural guard sees ------------------------------------
    ("a third reader takes the default and ignores the setting", VIEW,
     "def _hours_since(when: str | None) -> float:",
     "def _slack() -> float:\n"
     "    from beeverforge.techlead.watch import LONG_RUNNING_HOURS\n\n"
     "    return float(LONG_RUNNING_HOURS)\n\n\n"
     "def _hours_since(when: str | None) -> float:"),
]
