"""A deployment can require four eyes on production: the card's requester may not approve it.

THE CHECKS: the policy is off by default; when on, the signed-in approver is compared with the
requester the core recorded (never the card's text, never a display name), the requester is
refused by name with a code, reason and audit line, another approver may approve, a card with no
comparable record is refused saying so, and a setting that cannot be read refuses by name.
"""

TEST = "tests/test_four_eyes_on_production_compares_the_requester_record.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("approve_prod never checks the card's requester", CATALOG,
     "    refused_four_eyes = _four_eyes_refused(found, issue, by)\n"
     "    if refused_four_eyes is not None:\n"
     "        return refused_four_eyes\n",
     "    refused_four_eyes = None\n"
     "    if refused_four_eyes is not None:\n"
     "        return refused_four_eyes\n"),
    ("promote never checks the card's requester", CATALOG,
     "    refused_four_eyes = _four_eyes_refused(p, issue, by)\n"
     "    if refused_four_eyes is not None:\n"
     "        return refused_four_eyes\n",
     "    refused_four_eyes = None\n"
     "    if refused_four_eyes is not None:\n"
     "        return refused_four_eyes\n"),
    ("the comparison against the signed-in identity is removed", CATALOG,
     "    if record.requester == subject.id:\n",
     "    if False:\n"),
    ("the four-eyes refusal logs no warning line", CATALOG,
     "        log.warning(\"BEEVERFORGE_FOUR_EYES_REFUSED project=%s card=%s requester=%s "
     "approver=%s\",\n",
     "        log.debug(\"BEEVERFORGE_FOUR_EYES_REFUSED project=%s card=%s requester=%s "
     "approver=%s\",\n"),
    ("a card with no comparable requester is not refused saying so", CATALOG,
     "    if record is None or not record.requester:\n",
     "    if False:\n"),
    ("a record naming nobody is not refused as unknown", CATALOG,
     "    if record is None or not record.requester:\n",
     "    if record is None:\n"),
    ("an unreadable requester record is not refused as unavailable", CATALOG,
     "        return refused(\n"
     "            UNAVAILABLE,\n"
     "            f\"four eyes are required on production, and the requester record of #{ref} "
     "could not \"\n",
     "        return refused(\n"
     "            DENIED,\n"
     "            f\"four eyes are required on production, and the requester record of #{ref} "
     "could not \"\n"),
    ("an approval by nobody signed in is not refused while four eyes is on", CATALOG,
     "    if subject is None or not getattr(subject, \"known\", False):\n",
     "    if False:\n"),
    ("the four-eyes check reads the card's text instead of the record", CATALOG,
     "        record = requester_record.read(project, ref)\n",
     "        from beeverforge.adapters.tracker.parse import requester_fields\n"
     "        from beeverforge.adapters.tracker.registry import build_tracker\n\n"
     "        _raw = getattr(build_tracker(project).get_ticket(ref), \"raw\", \"\") or \"\"\n"
     "        _parsed = requester_fields(_raw)\n"
     "        record = (requester_record.Record(card=ref, requester=_parsed.get(\"requester\") "
     "or \"\",\n"
     "                                          conversation=\"\", at=\"\")\n"
     "                  if _parsed.get(\"requester\") else None)\n"),
    ("four eyes is on even when the deployment leaves the setting unset", CATALOG,
     "    if not raw or raw in (\"0\", \"false\", \"no\", \"off\"):\n"
     "        return False\n",
     "    if raw in (\"0\", \"false\", \"no\", \"off\"):\n"
     "        return False\n"),
    ("a setting that cannot be read is silently read as off", CATALOG,
     "    log.error(\"%s_UNREADABLE production approval refused — %s\", FOUR_EYES_ENV, why)\n"
     "    return why\n",
     "    return False\n"),
]
