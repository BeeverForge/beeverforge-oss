"""Azure tracker options have a validated action and CLI door."""

TEST = "tests/test_azure_tracker_settings_can_be_set_without_editing_the_registry.py"
REGISTRY = "beeverforge/adapters/tracker/registry.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("the Azure tracker declares no team option", REGISTRY,
     '    "team": "text", "board": "text", "areas": "string_map",',
     '    "board": "text", "areas": "string_map",'),
    ("the area map is not validated as a string map", CATALOG,
     '    if shape == "string_map":',
     "    if False:"),
    ("case-insensitive duplicate areas silently overwrite each other", CATALOG,
     "        if len({k.strip().casefold() for k in value}) != len(value):",
     "        if False:"),
    ("an inconsistent workload identity is saved", CATALOG,
     "    _, problem = declared_identity(trial.tracker.options)\n    if problem:",
     '    _, problem = declared_identity(trial.tracker.options)\n    if False:'),
]
