"""The rows a deployment's file may still hold and nothing reads (BeeverForge/beeverforge-panel#21).

APART FROM THE RENDERER, `deployment.py`, which spells no variable the core does not read
(`tests/test_the_deployment_asks_the_rows_for_their_variables.py`). These are named only so that
whoever wrote one is told.
"""

from __future__ import annotations

from collections.abc import Mapping

from beeverforge.listeners import PANEL

#: The rows that said whether the core's own page answered, and where the core did, and the value of
#: each that asked for what every deployment has now (BeeverForge/beeverforge-panel#21). Nothing
#: reads them. A row with another value asked for something that is gone, and whoever wrote it is
#: told (`no_longer_read`).
_THE_CORES_PAGE: dict[str, str] = {
    "BEEVERFORGE_PANEL_REPLICAS": "1",
    "BEEVERFORGE_PANEL_PULL": "missing",
    "BEEVERFORGE_CORE_PAGE": "off",
    "BEEVERFORGE_CORE_PORT": "8786",
    "BEEVERFORGE_DEFAULT_FRONT_END": "on",
}


def no_longer_read(rows: Mapping[str, str]) -> str:
    """What a deployment is told whose rows still ask for the core's old page, for no panel, or for
    a port of the core's own — or `""`. NOT A REFUSAL: the stack runs, with the panel. `init` says
    it, which every upgrade through the installer runs, and so does the core when it starts."""
    said = {name: (rows.get(name) or "").strip() for name in _THE_CORES_PAGE}
    asked = [f"`{name}={value}`" for name, value in said.items()
             if value and value.lower() != _THE_CORES_PAGE[name]]
    if not asked:
        return ""
    return (f"{', '.join(asked)}: no longer read, so delete {'it' if len(asked) == 1 else 'them'}. "
            f"The core serves no page and publishes no port of its own on the compose stack, where "
            f"the panel answers on `{PANEL.port_var}`. A stack that runs without the panel says so "
            f"in a compose override: docs/reference/building-a-front-end.md, section 4")
