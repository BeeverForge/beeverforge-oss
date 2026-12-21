"""Who asked for a card is kept in a record of its own and read back through the API.

THE CHECKS: the store writes the identity, conversation and time the core knew when it opened a
card; each opening path records it; reading returns that record and never the card's editable text;
a card with no record answers that it has none rather than guessing.
"""

TEST = "tests/test_who_asked_for_a_card_is_kept_beyond_the_card.py"
MODULE = "beeverforge/product/module.py"
CATALOG = "beeverforge/actions/catalog.py"
RECORD = "beeverforge/requester_record.py"
APP = "beeverforge/api/app.py"

MUTATIONS = [
    ("the requested card opens without a requester record", MODULE,
     "        ref, url = opened.ref, opened.url\n"
     "        from beeverforge import requester_record\n\n"
     "        requester_record.record_opened(getattr(self, \"project\", None), ref,\n"
     "                                       requester=requester or reported_by,\n"
     "                                       conversation=conversation)\n",
     "        ref, url = opened.ref, opened.url\n"),
    ("the defect opens without a requester record", MODULE,
     "        ref = filed.ref\n"
     "        from beeverforge import requester_record\n\n"
     "        requester_record.record_opened(getattr(self, \"project\", None), ref,\n"
     "                                       requester=requester or reported_by,\n"
     "                                       conversation=conversation)\n",
     "        ref = filed.ref\n"),
    ("a breakdown card opens without a requester record", MODULE,
     "        who = (requester_identity(getattr(requirement, \"asked_by\", \"\") or \"\")\n"
     "               or filing.requester or filing.by)\n"
     "        requester_record.record_opened(getattr(self, \"project\", None), ref, "
     "requester=who,\n"
     "                                       conversation=filing.conversation)\n",
     "        _ = filing.by\n"),
    ("a breakdown card takes the staged requester before the requirement's own", MODULE,
     "        who = (requester_identity(getattr(requirement, \"asked_by\", \"\") or \"\")\n"
     "               or filing.requester or filing.by)\n",
     "        who = (filing.requester\n"
     "               or requester_identity(getattr(requirement, \"asked_by\", \"\") or \"\")\n"
     "               or filing.by)\n"),
    ("card_create opens without a requester record", CATALOG,
     "    from beeverforge import requester_record\n\n"
     "    requester_record.record_opened(proj, ref, requester=by.id,\n"
     "                                   conversation=getattr(by, \"conversation\", \"\"))\n",
     "    pass\n"),
    ("the requester identity is not kept when the record is written", RECORD,
     "    return requester_identity(str(who or \"\"))\n",
     "    return \"\"\n"),
    ("the record is built but never written to the store", RECORD,
     "            replace_atomically(path, _written(entries))\n",
     "            pass\n"),
    ("a store path that is not a regular file is read as an empty store", RECORD,
     "    try:\n"
     "        raw = json.loads(path.read_text(encoding=\"utf-8\"))\n"
     "    except FileNotFoundError:\n",
     "    if not path.is_file():\n"
     "        return {}\n"
     "    try:\n"
     "        raw = json.loads(path.read_text(encoding=\"utf-8\"))\n"
     "    except FileNotFoundError:\n"),
    ("reading a record always answers none", RECORD,
     "    return _load(store_path(project)).get(ref)\n",
     "    return None\n"),
    ("the read takes the requester from the card's text instead of the record", CATALOG,
     "        record = requester_record.read(proj, ref)\n",
     "        from beeverforge.adapters.tracker.parse import requester_fields\n"
     "        from beeverforge.adapters.tracker.registry import build_tracker\n\n"
     "        _raw = getattr(build_tracker(proj).get_ticket(ref), \"raw\", \"\") or \"\"\n"
     "        _fields = requester_fields(_raw)\n"
     "        record = (requester_record.Record(card=ref, requester=_fields.get(\"requester\") "
     "or \"\",\n"
     "                                          conversation=\"\", at=\"\")\n"
     "                  if _fields.get(\"requester\") else None)\n"),
    ("a card with no record is not told it has none", CATALOG,
     "    if record is None:\n",
     "    if False:\n"),
    ("a card filed with no project crashes instead of being left unrecorded", RECORD,
     "    if project is None:\n"
     "        log.error(\"BEEVERFORGE_REQUESTER_RECORD_UNWRITTEN project=? card=%s — no project "
     "to keep \"\n"
     "                  \"the record beside\", ref)\n"
     "        return False\n",
     "",
     "tests/test_filed_work_is_reachable.py"),
    ("the requester record read is demanded of the role's files instead of withheld by name",
     "beeverforge/product/model.py",
     "        paths=(\"/api/v1/card/{project}/{issue}/requester:*\",)),\n",
     "        ),\n",
     "tests/test_the_read_model.py"),
    ("the requester read refuses an unknown project in the action's roster sentence", APP,
     "    _project_or_404(project)\n"
     "    outcome = await actions.perform(\"card_requester\", by=_actor(request), "
     "project=project,\n",
     "    outcome = await actions.perform(\"card_requester\", by=_actor(request), "
     "project=project,\n",
     "tests/test_a_project_nobody_registered_is_never_a_500.py"),
]
