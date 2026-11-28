"""#739: a deployment retires and runs only its own projects' OpenFactory 0.7 work, and never takes
0.7's panel logins.

Each row takes one check away: which 0.7 schedules are this deployment's, what a neighbour on the
engine keeps, what a decision that could not be made does, that the worker follows the one
decision, that every login that closes the panel is never read under its 0.7 name and is said as
such, and that a login withheld so keeps the panel closed until its new name is set.
"""

TEST = TEMPORAL = "tests/test_an_openfactory_0_7_deployments_temporal_work_is_picked_up.py"
ENVIRONMENT = "tests/test_an_openfactory_environment_is_read_under_its_new_names.py"
DOCTOR = "tests/test_the_doctor_lists_every_former_name_still_in_use.py"

SCHEDULE = "beeverforge/runtime/temporal/schedule.py"
WORKER = "beeverforge/runtime/temporal/worker.py"
FORMER_NAMES = "beeverforge/former_names.py"
IN_USE = "beeverforge/former_in_use.py"
LOCAL = "beeverforge/identity/local.py"

MUTATIONS = [
    # ── which 0.7 schedules are this deployment's ──
    ("a 0.7 schedule for a project this registry does not hold is retired as ours", SCHEDULE,
     "        ours=tuple(sid for sid, owner in owned if owner is not None and owner in known),\n",
     "        ours=tuple(sid for sid, owner in owned if owner is not None),\n", TEMPORAL),

    ("a neighbour on the engine still has the global 0.7 schedules retired", SCHEDULE,
     "        if self.neighbours:\n            return self.ours\n",
     "", TEMPORAL),

    ("a neighbour on the engine still has the former queue polled", SCHEDULE,
     "        return self.listed and not self.neighbours\n",
     "        return self.listed\n", TEMPORAL),

    # ── a decision that could not be made ──
    ("a listing that failed is read as an engine with no 0.7 schedule", SCHEDULE,
     "        _could_not_decide(\"list the engine's schedules\", exc)\n"
     "        return FormerInstall()\n",
     "        _could_not_decide(\"list the engine's schedules\", exc)\n"
     "        return FormerInstall(listed=True)\n", TEMPORAL),

    ("an unreadable registry is read as a registry with no 0.7 work", SCHEDULE,
     "        _could_not_decide(\"read the project registry\", exc)\n"
     "        return FormerInstall()\n",
     "        _could_not_decide(\"read the project registry\", exc)\n"
     "        return FormerInstall(listed=True)\n", TEMPORAL),

    ("an engine lost after the decision raises out of the boot's reconcile", SCHEDULE,
     "    except Exception as exc:  # the boot's other clean-ups still run\n"
     "        _could_not_retire(\", \".join(former.to_retire), exc)\n"
     "        return []\n",
     "    except Exception:  # the boot's other clean-ups still run\n"
     "        raise\n", TEMPORAL),

    # ── what a neighbour is told ──
    ("the warning leaves out the global schedules it left", SCHEDULE,
     '                    ", ".join(sorted(decided.neighbours + decided.globals)))\n',
     '                    ", ".join(sorted(decided.neighbours)))\n', TEMPORAL),

    ("a neighbour on the engine is not said", SCHEDULE,
     "    if decided.neighbours:\n        log.warning(",
     "    if False:\n        log.warning(", TEMPORAL),

    # ── the worker follows the one decision ──
    ("the worker polls the former queue whatever the decision", WORKER,
     "    queues = _queues(former.poll_former)\n",
     "    queues = _queues(True)\n", TEMPORAL),

    ("the boot's reconcile lists the engine again instead of taking the decision", WORKER,
     "        for line in await ensure_all(former=former):\n",
     "        for line in await ensure_all():\n", TEMPORAL),

    ("the reconcile decides again although it was handed the decision", SCHEDULE,
     "    out += await retire_former_schedules(former)\n",
     "    out += await retire_former_schedules()\n", TEMPORAL),

    # ── the logins are never read ──
    ("a login under its 0.7 name is read under its new one", FORMER_NAMES,
     "    withheld = tuple(old for old in NEVER_CARRIED if old in env)\n",
     "    withheld = ()\n", ENVIRONMENT),

    ("the warning does not say the logins were not read", FORMER_NAMES,
     "        parts += _withheld_parts(self.withheld)\n",
     "        pass\n", ENVIRONMENT),

    ("the process forgets which logins it withheld", FORMER_NAMES,
     "    _WITHHELD.update(new.withheld)\n", "", DOCTOR),

    ("the doctor lists no withheld login", IN_USE,
     "            for name in sorted(set(withheld))]\n", "            for name in ()]\n", DOCTOR),

    ("the probe reads no withheld login", IN_USE,
     "    logins = withheld_rows(former_names.withheld())\n",
     "    logins = []\n", DOCTOR),

    ("a withheld login is listed as a rename too", FORMER_NAMES,
     "    return tuple(sorted(_REPORTED - _WITHHELD))\n",
     "    return tuple(sorted(_REPORTED))\n", DOCTOR),

    ("only the panel's and the product's logins are withheld, not the board's", FORMER_NAMES,
     "NEVER_CARRIED = tuple(sorted(FORMER_PREFIX + name[len(PREFIX):] for name in CLOSING_ENVS))\n",
     "NEVER_CARRIED = tuple(sorted(FORMER_PREFIX + name[len(PREFIX):] for name in "
     "CLOSING_ENVS[:4]))\n", ENVIRONMENT),

    # ── a withheld login keeps the panel closed ──
    ("the panel's identity provider never asks which logins were withheld", LOCAL,
     "            self._withheld = _withheld_logins(env)\n", "", ENVIRONMENT),

    ("BLOCKER: a withheld login alone leaves the panel open to everyone", LOCAL,
     '            self._refused.update(dict.fromkeys(self._withheld, "withheld under its 0.7 '
     'name"))\n', "", ENVIRONMENT),

    ("the misconfiguration does not name the withheld logins", LOCAL,
     "                                           _withheld_sentence(self._withheld))))\n",
     '                                           "")))\n', ENVIRONMENT),

    ("a withheld login is said to be the credential store's refusal", LOCAL,
     "        store = sorted(set(self._refused) - set(self._withheld))\n",
     "        store = sorted(self._refused)\n", ENVIRONMENT),

    ("a withheld login closes the panel although its new name is set", LOCAL,
     "    return {old: new for old, new in renamed.items() if new not in held}\n",
     "    return dict(renamed)\n", ENVIRONMENT),
]
