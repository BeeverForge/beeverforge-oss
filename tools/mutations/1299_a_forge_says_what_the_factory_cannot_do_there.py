"""#1299, proven by breaking it: an adapter declares what its forge can do, the core reads it."""

TEST = "tests/test_a_forge_says_what_the_factory_cannot_do_there.py"

TABLE = "beeverforge/contracts/forge_capabilities.py"
BASE = "beeverforge/adapters/forge/base.py"
CHECKS = "beeverforge/contracts/checks.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"

MUTATIONS = [
    ("the core calls a method nobody declared", TABLE,
     "    if names is not None and _OF_METHOD[method] not in names:\n", "    if False:\n"),
    ("an add-on that declares nothing can do nothing", TABLE,
     "    if names is not None and _OF_METHOD[method] not in names:\n",
     "    if names is None or _OF_METHOD[method] not in names:\n"),
    ("half of a capability is one", TABLE,
     "    return all(asked(forge, m) is not None", "    return any(asked(forge, m) is not None"),
    ("the sentence leaves out what happens instead", TABLE,
     '(f": {entry.instead}" if instead else "")', '""'),
    ("GitHub declares less than it has", "beeverforge/adapters/forge/github.py",
     '"merge_gates", "named_check", ', '"merge_gates", '),
    ("Azure declares what it does not have", "beeverforge/adapters/forge/azure_devops.py",
     '"merge_gates", ', '"merge_gates", "named_check", '),
    ("the local forge declares nothing", "beeverforge/adapters/forge/local.py",
     "    capabilities = frozenset({\n", "    _capabilities = frozenset({\n"),
    ("a reader goes back to asking the object", BASE,
     'ask = asked(forge, "rerun_failed")\n', 'ask = getattr(forge, "rerun_failed", None)\n'),
    ("a red review check says only that there is no log", CHECKS,
     '                c.cause = cannot(forge, "check_findings", instead=False)\n',
     "                pass\n"),
    ("the pull request does not say that nobody reads the named check", POLICY,
     "    return f\" ({cannot(forge, 'named_check')})\"\n", '    return ""\n'),
    ("it is said of a forge that reads the named check", POLICY,
     ' or can(forge, "named_check")):\n', "):\n"),
    ("a status that is not a review is called a review check", TABLE,
     '        "read what a failing check reported",\n',
     '        "read the findings of a review check",\n'),
    ("the core asks for a method the table does not know",
     "beeverforge/product/model.py",
     'asked(forge, "pr_refusal")', 'asked(forge, "pr_refuse")'),
]
