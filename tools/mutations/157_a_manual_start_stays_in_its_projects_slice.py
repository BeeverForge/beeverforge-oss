"""A start by key cannot run a card outside its project."""

TEST = "tests/test_a_manual_start_stays_in_its_projects_slice.py"
SCOPE = "beeverforge/runtime/start_scope.py"
BOARD = "beeverforge/adapters/board/azure_devops.py"
CATALOG = "beeverforge/actions/catalog.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    ("the action starts without asking the scope", CATALOG,
     "    if why := await asyncio.to_thread(start_scope_refusal, found, issue):",
     '    if why := "":'),
    ("the CLI runs without asking the scope", CLI,
     "    if why := start_scope_refusal(project, issue):",
     '    if why := "":'),
    ("the board's answer is ignored", SCOPE,
     "        if callable(getattr(board, \"start_holds\", None)):\n"
     "            inside = cast(StartScoped, board).start_holds(ref)\n"
     "        elif callable(getattr(board, \"holds\", None)):\n"
     "            inside = cast(Scoped, board).holds(ref)\n"
     "        else:\n"
     "            inside = True",
     "        inside = True"),
    ("the Azure start falls back to the Epic-only scope", SCOPE,
     '        if callable(getattr(board, "start_holds", None)):',
     "        if False:"),
    ("a card belonging to another repository is started here", SCOPE,
     '        home = runs_elsewhere(project, getattr(ticket, "belongs_to", None))',
     '        home = ""'),
    ("a failed read authorizes a start", SCOPE,
     "        return card_start_unreadable(ref=ref, project=project.name,\n"
     '                                     language=getattr(project, "language", None))',
     '        return ""'),
    ("a refused tracker credential is allowed to build the board", SCOPE,
     '        if why := axis_refusal(project, "tracker"):',
     '        if why := "":',
     "tests/test_a_refused_credential_opens_no_door.py"),
    ("an unreadable Azure team area is treated as permission", BOARD,
     "        if not area:\n"
     "            # The regular queue deliberately degrades to a project-wide read on failure.",
     "        if False:\n"
     "            # The regular queue deliberately degrades to a project-wide read on failure."),
    ("a guessed Azure default team authorizes the start", BOARD,
     "        if self._team_uncertain:\n",
     "        if False:\n"),
]
