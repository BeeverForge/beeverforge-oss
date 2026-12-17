"""A machine's description nobody can check against the code is described afresh, once.

THE CHECK: the one rule that chooses what a round authors and removes (`identity.settle`) owes an
unverifiable machine draft written before the module was recorded like a broken one, removes one
spanning modules each described afresh, and the renewal authors what it owes.
"""

TEST = "tests/test_a_description_nobody_can_check_is_described_afresh.py"
IDENTITY = "beeverforge/knowledge/identity.py"
RENEW = "beeverforge/onboarding/renew.py"

MUTATIONS = [
    ("a description nobody can check is owed nothing", IDENTITY,
     "    return verdicts.get(concept._file) in _BROKEN or unchecked(concept, verdicts)\n",
     "    return verdicts.get(concept._file) in _BROKEN\n"),
    ("a description the platform's pass wrote is owed again, every round", IDENTITY,
     "            and not (concept.module or \"\").strip())\n",
     "            and True)\n"),
    ("a person's description nobody can check is owed a pass and replaced", IDENTITY,
     "    return (verdicts.get(concept._file) == _UNVERIFIABLE and replaceable(concept)\n",
     "    return (verdicts.get(concept._file) == _UNVERIFIABLE\n"),
    ("one spanning modules goes only when it no longer matches the code", IDENTITY,
     "    # spans is described afresh\n    return (_owed(concept, verdicts) and bool(spans)\n",
     "    # spans is described afresh\n"
     "    return (verdicts.get(concept._file) in _BROKEN and bool(spans)\n"),
    ("a round with nothing broken authors nothing", RENEW,
     "    if not broken and not plan.remove and not plan.author:\n",
     "    if not broken and not plan.remove:\n"),
    ("the gap of a kept description says it no longer matches the code", RENEW,
     "    if kept.unverifiable:\n        return (\"cannot be checked",
     "    if False:\n        return (\"cannot be checked"),
]
