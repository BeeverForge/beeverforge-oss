"""#511: the card_forecast action writes a date into a project's tracker field, proven by breaking it."""

TEST = "tests/test_the_card_forecast_action.py"

MANIFEST = "beeverforge/contracts/manifest.py"
CATALOG = "beeverforge/actions/catalog.py"
PROJECT = "beeverforge/adapters/tracker/github_project.py"
TRACKER = "beeverforge/adapters/tracker/github.py"
API_DOC = "docs/reference/the-front-end-api.md"
EXAMPLE = "docs/project.yaml.example"
VENDOR_GUARD = "tests/test_a_provider_is_named_by_its_own_row.py"

MUTATIONS = [
    ("the manifest has no forecast_field", MANIFEST,
     "    forecast_field: str | None = None\n", "    _forecast_field: str | None = None\n"),
    ("the action writes even when no field is named", CATALOG,
     "    if not field:\n", "    if False:\n"),
    ("the action says a written date changed nothing", CATALOG,
     "                    issue=str(issue), field=field, date=text, changed=True)\n",
     "                    issue=str(issue), field=field, date=text, changed=False)\n"),
    ("a missing field is not refused with its reason", CATALOG,
     "    if outcome == tracker_base.FORECAST_FIELD_MISSING:\n", "    if False:\n"),
    ("a non-date field is not refused with its reason", CATALOG,
     "    if outcome == tracker_base.FORECAST_FIELD_NOT_DATE:\n", "    if False:\n"),
    ("a second call with the same date writes again", PROJECT,
     "        if self._item_date(item, field) == date:\n",
     "        if False:\n"),
    ("a missing field is created instead of reported", PROJECT,
     "        if meta is None:\n            return FORECAST_FIELD_MISSING\n",
     "        if meta is None:\n"
     "            _run_gh([\"api\", \"graphql\", \"-f\", \"query=mutation createProjectV2Field\"], "
     "self.token)\n"
     "            return FORECAST_FIELD_MISSING\n"),
    ("a non-date field is written as if it were a date", PROJECT,
     '        if str(data_type).upper() != "DATE":\n',
     '        if False:\n'),
    ("the forecast write posts a comment", TRACKER,
     "        return self.board.write_date_field(issue=ref, issue_url=self.ticket_url(ref),\n"
     "                                           field=field, date=date)\n",
     "        self.comment(ref, \"forecast\")\n"
     "        return self.board.write_date_field(issue=ref, issue_url=self.ticket_url(ref),\n"
     "                                           field=field, date=date)\n"),
    ("the unsupported tracker refusal says a vendor's words in generic code", CATALOG,
     '        "tracker cannot write a date field", proj)\n',
     '        "tracker cannot write a date field: a GitHub Projects board with a date "\n'
     '        "field is the one supported today", proj)\n',
     VENDOR_GUARD),
    ("the unsupported tracker refusal ignores the row's sentence", CATALOG,
     '    cannot_write = plugins.sentence(\n'
     '        tracker_row(tracker_kind(proj)), "when_unwritable",\n'
     '        "tracker cannot write a date field", proj)\n',
     '    cannot_write = "tracker cannot write a date field"\n'),
    ("the catalogue reference omits the action", API_DOC,
     "`card_forecast` (`project`, `issue`, `date`)",
     "`forecast_write` (`project`, `issue`, `date`)"),
    ("the manifest reference omits the key", EXAMPLE,
     "# forecast_field: \"Expected finish\"\n", ""),
]
