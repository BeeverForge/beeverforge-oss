"""Every action call leaves one durable, redacted audit record (#43)."""

TEST = "tests/test_an_action_leaves_a_durable_audit_record.py"
ACTIONS = "beeverforge/actions/__init__.py"
AUDIT = "beeverforge/observability/audit.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
BOXED = "beeverforge/runtime/boxed_job.py"
APP = "beeverforge/api/app.py"

MUTATIONS = [
    ("an action leaves no audit record", ACTIONS,
     "            _audit.emit(record)\n",
     "            pass\n"),
    ("the record keeps the raw parameters instead of the redacted view", ACTIONS,
     "                action=key, by=actor, params=_loggable(key, params, outcome),\n",
     "                action=key, by=actor, params=dict(params),\n"),
    ("the record's nested parameters can still be changed", AUDIT,
     '        object.__setattr__(self, "params", _frozen(self.params))\n',
     '        object.__setattr__(self, "params", '
     "MappingProxyType(copy.deepcopy(dict(self.params))))\n"),
    ("the record drops the actor's identity provider", AUDIT,
     '    provider = (str(getattr(by, "identity_provider", "") or "")\n'
     '                or str(getattr(subject, "via", "") if subject is not None else ""))\n',
     '    provider = ""\n'),
    ("a refusal loses its reason in the record", AUDIT,
     '        reason="" if ok else str(reason or ""),\n',
     '        reason="",\n'),
    ("the action drops the transport's correlation id before recording it", ACTIONS,
     "        actor = dataclasses.replace(by, correlation_id=correlation_id)\n",
     '        actor = dataclasses.replace(by, correlation_id="")\n'),
    ("an unsafe correlation header is copied as given", AUDIT,
     '    return text if _CORRELATION_OK.fullmatch(text) else ""\n',
     "    return text\n"),
    ("the panel ignores the request's correlation header", APP,
     '        return sanitize_correlation_id(connection.headers.get(CORRELATION_HEADER) or "")\n',
     '        return ""\n'),
    ("a durable job is not given the action's correlation id", CATALOG,
     "                           shared_board=shared_board(found),  # #749\n"
     '                           correlation_id=getattr(by, "correlation_id", ""))\n',
     "                           shared_board=shared_board(found),  # #749\n"
     '                           correlation_id="")\n'),
    ("a local start does not hand its correlation id to the child run", CATALOG,
     '        [sys.executable, "-m", "beeverforge.cli", "run", found.name, issue, '
     '"--sandbox", sandbox,\n'
     '         "--correlation-id", getattr(by, "correlation_id", "")],\n',
     '        [sys.executable, "-m", "beeverforge.cli", "run", found.name, issue, '
     '"--sandbox", sandbox],\n'),
    ("a job's events are written outside the action's correlation scope", ACTIVITIES,
     '    it (#43)."""\n'
     '    from beeverforge.observability import audit\n\n'
     '    with audit.correlation_scope(getattr(inp, "correlation_id", "")):\n',
     '    it (#43)."""\n'
     '    from beeverforge.observability import audit\n\n'
     '    with audit.correlation_scope(""):\n'),
    ("a later pass writes its events outside the action's correlation scope", ACTIVITIES,
     '    correlation = getattr(box, "correlation_id", "") if box is not None else ""\n'
     "    if correlation:\n"
     "        fn = _with_correlation(correlation, fn)\n",
     '    correlation = getattr(box, "correlation_id", "") if box is not None else ""\n'
     "    if False:\n"
     "        fn = _with_correlation(correlation, fn)\n"),
    ("a remote box is not handed the action's correlation id", ACTIVITIES,
     '    return {"BEEVERFORGE_CORRELATION_ID": safe} if safe else {}\n',
     "    return {}\n"),
    ("a box phase writes its events outside the action's correlation scope", BOXED,
     '        correlation = (getattr(cfg, "correlation_id", "")\n'
     '                       or os.environ.get("BEEVERFORGE_CORRELATION_ID", ""))\n'
     "        with audit.correlation_scope(correlation):\n",
     '        correlation = ""\n'
     "        with audit.correlation_scope(correlation):\n"),
    ("a boxed job's main writes its events outside the action's correlation scope", BOXED,
     '        with audit.correlation_scope(os.environ.get("BEEVERFORGE_CORRELATION_ID", "")):\n',
     '        with audit.correlation_scope(""):\n'),
    ("the workflow does not hand a later pass the action's correlation id", WORKFLOW,
     "                GatherInput(project=params.project, issue=params.issue, "
     "touches=list(v.touches),\n"
     "                            correlation_id=params.correlation_id),",
     "                GatherInput(project=params.project, issue=params.issue, "
     "touches=list(v.touches)),"),
    ("a padded correlation id is accepted instead of ignored", AUDIT,
     '    text = str(raw or "")\n',
     '    text = str(raw or "").strip()\n'),
    ("two calls overwrite one audit row instead of appending", AUDIT,
     '    return f"audit#{record.ts}#{next(_SEQ):016x}#{uuid.uuid4().hex}"\n',
     '    return "audit#one"\n'),
    ("an audit row expires at once instead of living the documented period", AUDIT,
     "    expires_at = int(time.time()) + RETENTION_DAYS * 86400\n",
     "    expires_at = int(time.time())\n"),
    ("audit rows are written under another kind", AUDIT,
     "        project=PARTITION, ticket=ticket, ts=record.ts, kind=KIND, role=record.action,\n",
     '        project=PARTITION, ticket=ticket, ts=record.ts, kind="job", role=record.action,\n'),
    ("the actor filter matches everyone", AUDIT,
     "        if actor and actor not in (record.actor_id, record.actor_display, "
     "record.actor_label):\n",
     "        if actor and False:\n"),
    ("the outcome filter ignores `ok`", AUDIT,
     '        if outcome == "ok":\n'
     "            if not record.ok:\n"
     "                continue\n",
     '        if outcome == "ok":\n'
     "            if False:\n"
     "                continue\n"),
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
    ("a limit below one is accepted", AUDIT,
     "    if value < 1 or value > MAX_LIMIT:\n",
     "    if value > MAX_LIMIT:\n"),
    ("a look by an actor without a correlation id fails instead of starting its watch", CATALOG,
     '                             expects=expects, correlation_id=getattr(by, '
     '"correlation_id", "")),\n',
     "                             expects=expects, correlation_id=by.correlation_id),\n",
     "tests/test_a_card_whose_change_merged_with_no_job_is_finished_by_the_round.py"
     "::test_two_looks_at_once_start_one_watch_whatever_each_read_of_the_engine_said"),
]
