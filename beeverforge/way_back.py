"""The way back to the core's own page: four rows of `.env.compose`, together, for one release.

From BeeverForge/beeverforge-panel#20 the compose stack serves the panel's own image on PANEL_PORT,
with the core behind it and the core's page off. For one release a deployment can go back to the
core's page, `panel.html`, with four rows (ADR-0059 D7):

    BEEVERFORGE_PANEL_REPLICAS=0     the panel's image is not started
    BEEVERFORGE_PANEL_PULL=never     nor pulled (zero replicas alone still pulls it)
    BEEVERFORGE_CORE_PAGE=on         the core serves its page
    BEEVERFORGE_CORE_PORT=8787       on the port a person types, PANEL_PORT

PART OF IT IS WORSE THAN EITHER END. With the first row alone nothing answers on PANEL_PORT, and
`docker compose up -d` exits 0; with the last alone two services want one port. Compose cannot
compare two values, so the rows are judged here, and the three places a file passes through ask the
same function: `beeverforge init`, before it rewrites the file (every upgrade through the installer
runs it), `beeverforge preflight`, and the core itself when it starts, which is what a person who
only runs `docker compose up -d` meets.

NO PAGE AT ALL IS ALLOWED, SAID WHOLE. A deployment with screens of its own turned the core's page
off (#561) and now has the panel to turn off too: the same rows with `BEEVERFORGE_CORE_PAGE=off`
WRITTEN. Left out, that row is taken for the one somebody forgot.

BeeverForge/beeverforge-panel#21 deletes this module with the page it goes back to. It reads the
listeners' table and nothing else, so every one of those callers can import it.
"""

from __future__ import annotations

from collections.abc import Mapping

from beeverforge.listeners import CORE, LISTENERS, PANEL, Listener

REPLICAS = "BEEVERFORGE_PANEL_REPLICAS"
PULL = "BEEVERFORGE_PANEL_PULL"
PAGE = "BEEVERFORGE_CORE_PAGE"
PORT = CORE.port_var
#: How a deployment with screens of its own turned the page off before the switch (#561).
FRONT_END = "BEEVERFORGE_DEFAULT_FRONT_END"

#: How the core reads `on` and `off` (`frontend.py::default_front_end_on`, fed by PAGE).
#: Written here because this is read where the API is not installed; a test holds the two equal.
ON, OFF = frozenset({"on", "true", "yes", "1"}), frozenset({"off", "false", "no", "0"})


def _said(rows: Mapping[str, str], name: str) -> str:
    return (rows.get(name) or "").strip()


def _port(rows: Mapping[str, str], listener: Listener) -> str:
    return _said(rows, listener.port_var) or str(listener.default_port)


def _whole(rows: Mapping[str, str]) -> dict[str, str]:
    """The four rows as this deployment has to write them: the last is ITS panel's port."""
    return {REPLICAS: "0", PULL: "never", PAGE: "on", PORT: _port(rows, PANEL)}


def _asks(rows: Mapping[str, str]) -> dict[str, bool]:
    """Which of the four rows ask for the way back, by what each resolves to and not by whether it
    is written: `BEEVERFORGE_PANEL_REPLICAS=1` was how the panel was turned on before the switch,
    and a core's port moved to any port but the panel's is a port moved."""
    return {REPLICAS: _said(rows, REPLICAS) == "0",
            PULL: _said(rows, PULL).lower() == "never",
            PAGE: _said(rows, PAGE).lower() in ON,
            PORT: _port(rows, CORE) == _port(rows, PANEL)}


def core_port_to_write(rows: Mapping[str, str]) -> str:
    """The port the core needs in a file whose panel sits on the one it takes by default, or `""`.

    NOBODY ASKED TO GO BACK THERE. The panel was moved to 8786 before that number was the core's,
    and such a file has to keep running (#1500), so `init` writes this row for it. Off the ports the
    file gives to something else; whether the machine has it free is `preflight`'s question."""
    asked = [name for name, one in _asks(rows).items() if one]
    if asked != [PORT] or _said(rows, PORT):
        return ""
    held = {_port(rows, listener) for listener in LISTENERS}
    return next(str(port) for port in range(CORE.default_port - 1, 0, -1) if str(port) not in held)


def serves(rows: Mapping[str, str]) -> str:
    """What answers on PANEL_PORT for a file `refusal` accepts, in the words of a report."""
    asks = _asks(rows)
    if all(asks.values()):
        return "the core's own page, by the way back"
    if asks[REPLICAS]:
        return "the core alone, with no page"
    return "the panel, in front of the core"


def a_page_comes_back(rows: Mapping[str, str]) -> str:
    """What a file that had turned the page off is told, or `""`. NOT A REFUSAL: the stack runs, and
    a deployment that serves no page is not harmed by one, but nobody there asked for it."""
    if _said(rows, FRONT_END).lower() not in OFF or _asks(rows)[REPLICAS]:
        return ""
    none = ", ".join(f"`{name}={value}`" for name, value in {**_whole(rows), PAGE: "off"}.items())
    return (f"`{FRONT_END}=off` turns off the core's page alone, and the panel is an image of its "
            f"own that this stack starts. To serve no page, write {none}")


def refusal(rows: Mapping[str, str]) -> str:
    """Why these rows of `.env.compose` cannot be run, naming the row to change, or `""`."""
    page = _said(rows, PAGE).lower()
    if page and page not in ON | OFF:
        return (f"`{PAGE}={_said(rows, PAGE)}` is neither `on` nor `off`: it says whether the core "
                f"serves its own page")
    asks = _asks(rows)
    if not any(asks.values()) or all(asks.values()):
        return ""
    others = [name for name in asks if name != PAGE]
    if page in OFF and all(asks[name] for name in others):
        return ""

    whole = _whole(rows)
    if core_port_to_write(rows):
        return (f"`{PANEL.port_var}={whole[PORT]}` is the port the core answers on while `{PORT}` "
                f"is not set, and the panel and the core cannot publish the same one: set `{PORT}` "
                f"to a free port")
    # A DEPLOYMENT WITH SCREENS OF ITS OWN IS TOLD `off`, whether it says so by this row or by
    # the one it had before the switch: told to write `on`, it would complete the four rows and get
    # the old page (reviews of #1504).
    goal, finish = "the way back to the core's own page", "to go back"
    if not page:
        finish += f" (with `{PAGE}=off`, to serve no page)"
    if page in OFF or not page and _said(rows, FRONT_END).lower() in OFF:
        whole[PAGE], asks[PAGE] = "off", page in OFF
        goal, finish = "a stack that serves no page", "to serve none"
    has = ", ".join(f"`{name}={_said(rows, name)}`" for name in asks if asks[name])
    lacks = ", ".join(f"`{name}={whole[name]}`" for name in asks if not asks[name])
    return (f"the file asks for part of {goal}: it has {has} and not {lacks}. The four rows go "
            f"together: write what is missing {finish}, or delete "
            f"{', '.join(f'`{name}`' for name in asks if asks[name])} to run the panel")


def refusal_in_the_core(environ: Mapping[str, str]) -> str:
    """`refusal`, asked of what the compose file hands the core's container.

    THERE `BEEVERFORGE_DEFAULT_FRONT_END` IS COMPOSE'S AND NOT THE FILE'S: `environment:` writes it
    from PAGE, `off` where PAGE is missing, over whatever the file says. Read as a person's answer
    it told everybody who had forgotten PAGE to serve no page (reviews of #1504)."""
    return refusal({name: value for name, value in environ.items() if name != FRONT_END})
