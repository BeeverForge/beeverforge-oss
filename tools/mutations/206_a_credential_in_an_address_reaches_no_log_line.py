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
GATE = "beeverforge/box_prove.py"

MUTATIONS = [
    # ── where it is printed ───────────────────────────────────────────────────────────────────
    ("the audit line prints what it was given", ACTIONS,
     "    return {name: as_typed(value) for name, value in out.items()}\n", "    return out\n"),
    ("the registry's warning prints the address whole", "beeverforge/registry.py",
     "                shown = str(as_typed(repo))\n", "                shown = repo\n"),
    ("…or the organisation it read from it", "beeverforge/registry.py",
     "label, shown, shown.split(\"/\", 1)[0],", "label, shown, owner,"),
    ("why a box holds a card back names the address as typed", GATE,
     "    said = _without_userinfo(repo)\n", "    said = repo\n"),
    ("the poller says it could not decide, with the address as typed",
     "beeverforge/runtime/temporal/activities.py",
     "            which = _without_userinfo(repo) or ", "            which = repo or "),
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
    ("a proof filed under the old name still counts", GATE,
     "        return _without_userinfo(repo) == repo\n", "        return True\n"),
    ("…and so does none filed under a new one", GATE,
     "        return _without_userinfo(repo) == repo\n", "        return \"@\" in repo\n"),
    ("an SSH address loses its `git@`, and the checkout it has", KEY,
     "    if not at or user == \"git\" or ", "    if not at or "),
    ("an address with no scheme keeps its credential in the name", KEY,
     "    if not there:\n        scheme, rest = \"\", repo\n", ""),
    ("…and an SSH user with no secret is taken for a credential", KEY,
     "(not there and (\":\" not in user or not slash))", "False"),
    ("…and a path that holds an `@` is taken for an address", KEY,
     " or not slash))", "))"),

    # ── what is withheld, and what is not ─────────────────────────────────────────────────────
    ("the credential goes without a word, and `git@` with it", EVIDENCE,
     "scrubbed(str(value), userinfo=withheld))\n", "scrubbed(str(value)))\n"),
    ("an address with no scheme is printed whole", EVIDENCE,
     "    return _NO_SCHEME.sub(withheld, scrubbed(",
     "    return (lambda _w, t: t)(withheld, scrubbed("),
    ("…and so is a user alone, written without one", EVIDENCE,
     "=,]+:[^\\s/]+@(?=", "=,]+:?[^\\s/]*@(?="),
    ("…and a password with an `@` in it is printed", EVIDENCE,
     "=,]+:[^\\s/]+@(?=", "=,]+:[^\\s/@]+@(?="),
    ("…and the word before the address is taken with it", EVIDENCE,
     "[^\\s/@:'\\\"(\\[=,]+:", "[^\\s/@:]+:"),
    ("…and an image's digest is taken for one", EVIDENCE,
     "@(?=[^\\s/@:]+(?::\\d+)?/)\")", "@(?=[^\\s/@]+)\")"),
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
