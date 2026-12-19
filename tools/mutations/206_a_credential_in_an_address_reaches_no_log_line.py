"""An address is logged without its credential, proven by putting the credential back.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/206_a_credential_in_an_address_reaches_no_log_line.py

Three places print an address a person typed: the audit line of an action, whether it ran or was
refused; the registry's warning about a context in another organisation; an onboarding's journal.
And one names a directory with it: the key a repository's checkout and its box's proof are kept by.
"""

TEST = "tests/test_a_credential_in_an_address_reaches_no_log_line.py"
ACTIONS = "beeverforge/actions/__init__.py"
EVIDENCE = "beeverforge/runtime/failure_evidence.py"
KEY = "beeverforge/runtime/card_repo.py"

MUTATIONS = [
    # ── where it is printed ───────────────────────────────────────────────────────────────────
    ("the audit line prints what it was given", ACTIONS,
     "    return {name: as_typed(value) for name, value in out.items()}\n", "    return out\n"),
    ("the registry's warning prints the address whole", "beeverforge/registry.py",
     "project.name, label, as_typed(repo), owner,", "project.name, label, repo, owner,"),
    ("an onboarding's journal says its sources as typed", "beeverforge/onboarding/onboard.py",
     "message=str(as_typed(message)),", "message=message,"),
    ("…and carries them beside its words", "beeverforge/onboarding/onboard.py",
     "data=as_typed({\"run\": self.mark, **data})", "data={\"run\": self.mark, **data}"),

    # ── the directory it names ────────────────────────────────────────────────────────────────
    ("a checkout is named with the credential", KEY,
     "{_without_userinfo(repo).replace('/', '--')}", "{repo.replace('/', '--')}"),
    ("what follows the first `@` of a password stays in the name", KEY,
     "    user, at, host = authority.rpartition(\"@\")\n",
     "    user, at, host = authority.partition(\"@\")\n"),
    ("an SSH address loses its `git@`, and the checkout it has", KEY,
     "    return repo if not at or user == \"git\" else ", "    return repo if not at else "),

    # ── what is withheld, and what is not ─────────────────────────────────────────────────────
    ("the credential goes without a word, and `git@` with it", EVIDENCE,
     "    return scrubbed(str(value), userinfo=WITHHELD_CREDENTIAL + \"@\")\n",
     "    return scrubbed(str(value))\n"),
    ("the marker never reaches the scrub", EVIDENCE,
     "        return scrub_credentials(text, userinfo=userinfo)\n",
     "        return scrub_credentials(text)\n"),
    ("a list is printed as given", EVIDENCE,
     "        return [as_typed(v) for v in value]\n", "        return value\n"),
    ("an object's values are printed as given", EVIDENCE,
     "{as_typed(k): as_typed(v) for k, v in value.items()}",
     "{as_typed(k): v for k, v in value.items()}"),
    ("an object's keys are printed as given", EVIDENCE,
     "{as_typed(k): as_typed(v) for k, v in value.items()}",
     "{k: as_typed(v) for k, v in value.items()}"),
    ("a number is printed as text", EVIDENCE,
     "    if value is None or isinstance(value, (bool, int, float)):\n",
     "    if value is None:\n"),
    ("a scrub that cannot run lets the address through", EVIDENCE,
     "        return \"[withheld]\"\n", "        return text\n"),
]
