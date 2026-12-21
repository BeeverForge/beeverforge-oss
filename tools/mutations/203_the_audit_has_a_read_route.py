"""The audit has a read route with the CLI's filters and bound, and the floor gate (#203)."""

TEST = "tests/test_the_audit_has_a_read_route.py"
APP = "beeverforge/api/app.py"
AUDIT = "beeverforge/observability/audit.py"

MUTATIONS = [
    ("the read route answers no records", APP,
     "    return [record.as_dict() for record in found]\n",
     "    return []\n"),
    ("the read route ignores the filters it is given", APP,
     "        found = audit.records(actor=actor, action=action, project=project, "
     "outcome=outcome,\n"
     "                              since=since, until=until, limit=limit)\n",
     "        found = audit.records()\n"),
    ("a malformed filter is not refused by the route", APP,
     "    except audit.FilterError as exc:\n"
     "        raise HTTPException(status_code=400, detail=str(exc)) from None\n",
     "    except audit.FilterError as exc:\n"
     "        return []\n"),
    ("a product-scoped caller is admitted to the floor read", APP,
     "    if scopes is not None and wanted is not None and wanted not in scopes:\n",
     "    if False:\n"),
    ("the audit route declares another route's model", APP,
     '@_read("/api/audit", read_models.AuditRead, refusals={\n',
     '@_read("/api/audit", read_models.ActionsRead, refusals={\n'),
    ("the versioned audit route is registered as a write", APP,
     '        app.get(API_V1 + path.removeprefix("/api"), **_reads(model), **extra)(handler)\n',
     '        app.post(API_V1 + path.removeprefix("/api"), **_reads(model), **extra)(handler)\n'),
    ("a limit above the bound is accepted", AUDIT,
     "    if value < 1 or value > MAX_LIMIT:\n",
     "    if value < 1:\n"),
    ("the project filter matches everyone", AUDIT,
     "        if project and record.project != project:\n"
     "            continue\n",
     "        if False:\n"
     "            continue\n"),
    ("the since bound keeps an older record", AUDIT,
     "            if at is None or (start is not None and at < start) or "
     "(end is not None and at > end):\n",
     "            if at is None or (start is not None and False) or "
     "(end is not None and at > end):\n"),
    ("the until bound keeps a later record", AUDIT,
     "            if at is None or (start is not None and at < start) or "
     "(end is not None and at > end):\n",
     "            if at is None or (start is not None and at < start) or "
     "(end is not None and False):\n"),
    ("a non-integer limit reaches FastAPI's 422 instead of the route's 400 sentence", APP,
     '    if request.url.path in ("/api/audit", "/api/v1/audit"):\n',
     '    if False:\n'),
    ("an unknown outcome is accepted as a filter", AUDIT,
     '    if text not in allowed:\n'
     '        raise FilterError(f"unknown outcome {text!r} — use `ok`, `refused`, or a '
     'refusal code or "\n'
     '                          f"reason.")\n',
     "    if text not in allowed:\n"
     "        return text\n"),
]
