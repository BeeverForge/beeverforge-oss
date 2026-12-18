"""Azure tracker options have a validated action and CLI door, and every option it accepts is one
the tracker, the board or the credential resolution reads (#1219)."""

TEST = "tests/test_azure_tracker_settings_can_be_set_without_editing_the_registry.py"
REGISTRY = "beeverforge/adapters/tracker/registry.py"
CATALOG = "beeverforge/actions/catalog.py"
BOARD = "beeverforge/adapters/board/factory.py"

MUTATIONS = [
    ("the Azure tracker declares no team option", REGISTRY,
     '    "team": "text", "board": "text", "areas": "string_map",',
     '    "board": "text", "areas": "string_map",'),
    ("the Azure row declares an option nothing reads", REGISTRY,
     '    "identity": "identity", "identity_client_id": "text", "token_env": "credential",',
     '    "identity": "identity", "identity_client_id": "text", "token_env": "credential",'
     ' "order": "text",'),
    ("the area map is not validated as a string map", CATALOG,
     '    if shape == "string_map":',
     "    if False:"),
    ("case-insensitive duplicate areas silently overwrite each other", CATALOG,
     "        if len({k.strip().casefold() for k in value}) != len(value):",
     "        if False:"),
    ("an area named twice in a map's text keeps only the last", CATALOG,
     "                value = json.loads(value, object_pairs_hook=_no_repeated_keys)",
     "                value = json.loads(value)"),
    ("a key named twice in an options object keeps only the last", CATALOG,
     "                    return _options_asked(json.loads(text,"
     " object_pairs_hook=_no_repeated_keys))",
     "                    return _options_asked(json.loads(text))"),
    ("an area map merges into the one the project holds", CATALOG,
     "        return json.dumps(clean, ensure_ascii=False)",
     '        return json.dumps({**json.loads(held.get(key) or "{}"), **clean},'
     ' ensure_ascii=False)'),
    ("an inconsistent workload identity is saved", CATALOG,
     "    _, problem = declared_identity(trial.tracker.options)\n    if problem:",
     '    _, problem = declared_identity(trial.tracker.options)\n    if False:'),
    ("the Azure board stops reading the board it is told", BOARD,
     '        board=options.get("board", ""),',
     '        board="",'),
    ("the Azure board is handed none of the column names written", BOARD,
     '        options.get("columns"), project, "columns",',
     '        None, project, "columns",'),
]
