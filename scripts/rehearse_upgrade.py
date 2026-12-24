#!/usr/bin/env python3
"""What the upgrade rehearsal writes into an installation, and what it reads back (#879).

`scripts/rehearse-upgrade.sh` runs the rehearsal `docs/RELEASING.md` asks for before every tag
(rule 2). This file is its two judgements, kept apart from Docker so they can be tested:

  mark      an installation's `.env.compose`, as the previous release's CLI wrote it, is given
            what a real one holds and a fresh one does not: a value in every credential, every
            published port moved off its default, and a row somebody added by hand
  compare   after the new version's `init --force` and the installer's pin step: every row of
            the marked file is still there with its value, the pin names the new version and
            nothing else moved but a default the platform renamed (`RENAMED`), and Compose
            publishes the ports the file names

WHY IT MARKS BEFORE IT COMPARES. A fresh `.env.compose` is mostly empty rows and defaults, and an
upgrade that emptied every credential (#363) compares equal on it: empty before, empty after. The
rehearsal can only see a value being lost if there was a value.

Standard library only, like `scripts/release_notes.py`: it runs on a runner before anything is
installed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

#: The row the installer's pin step rewrites, and the only one an upgrade may change.
PIN = "BEEVERFORGE_VERSION"

#: The ports `docker-compose.yml` publishes, each moved off its default: an upgrade that wrote a
#: default back would publish the stack somewhere the operator did not choose.
MOVED_PORTS: dict[str, str] = {
    "PANEL_PORT": "18787",
    "BEEVERFORGE_CORE_PORT": "18786",
    "TEMPORAL_UI_PORT": "18080",
    "TEMPORAL_PORT": "17233",
}

#: A row no release ever wrote, so only "keep what you do not know" keeps it.
HAND_ROW = ("REHEARSAL_ROW_ADDED_BY_HAND", "kept-by-the-upgrade")

#: Values a release once WROTE into a row and the platform has since renamed, by row: the old
#: value to the new one. `init --force` rewrites exactly these (`deployment._FORMER_DEFAULTS`), so
#: this one change is the upgrade doing its job, and any other change to such a row, or this one
#: to anything else, is still a value lost. Written here because this file reads no package (it
#: runs before anything is installed); `tests/test_main_is_released_every_night.py` holds it equal
#: to what `init` does.
#:
#: The core's container was `beeverforge-panel` while the core was the compose service `panel`;
#: that name went to the new panel (BeeverForge/beeverforge-panel#9), and the worker would join a
#: container that no longer exists to every preview's network.
RENAMED: dict[str, dict[str, str]] = {
    "BEEVERFORGE_PANEL_CONTAINER": {"beeverforge-panel": "beeverforge-core"},
}


def renamed(key: str, was: str, now: str) -> bool:
    """Whether `was` → `now` in `key` is a rename the platform made, and nothing else."""
    return RENAMED.get(key, {}).get(was) == now

#: A key that holds a credential, by its name. Every such row gets a value, whether the previous
#: release wrote the row or not.
_CREDENTIAL = re.compile(r"(TOKEN|TOKENS|SECRET|PASSWORD|API_KEY|_PAT|KEY_CONTENT)$")

#: The credentials marked even when the previous release's file has no row for them: the ones
#: #363 emptied, and the two an installation cannot run without.
ALWAYS_MARKED = (
    "BEEVERFORGE_FORGE_TOKEN",
    "BEEVERFORGE_TRACKER_TOKEN",
    "BEEVERFORGE_BOT_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "BEEVERFORGE_PANEL_TOKEN",
)

_ROW = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def unquoted(value: str) -> str:
    """A value without ONE surrounding pair of quotes, which is how Compose reads it: `"x"` and
    `x` are the same value, and an upgrade that changes only the quotes has lost nothing."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def rows(text: str) -> dict[str, str]:
    """The file's `KEY=value` rows, unquoted. A key written twice keeps its LAST value, as
    Compose and the installer's own `tail -n 1` read it."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        row = _ROW.match(line.strip())
        if row:
            found[row.group(1)] = unquoted(row.group(2))
    return found


def marker(key: str) -> str:
    return f"rehearsal-{key.lower().replace('_', '-')}"


def marks(text: str) -> dict[str, str]:
    """What `mark` sets in this file: key to value."""
    wanted: dict[str, str] = {}
    for key in list(rows(text)) + list(ALWAYS_MARKED):
        if key != PIN and _CREDENTIAL.search(key):
            wanted[key] = marker(key)
    wanted.update(MOVED_PORTS)
    wanted[HAND_ROW[0]] = HAND_ROW[1]
    return wanted


def marked(text: str) -> str:
    """The file with every mark set: a row that exists is rewritten where it stands, and a row
    that does not is added at the end. Comments and every other row are left as they were."""
    wanted = marks(text)
    out: list[str] = []
    for line in text.splitlines():
        row = _ROW.match(line.strip())
        if row and row.group(1) in wanted:
            out.append(f"{row.group(1)}={wanted.pop(row.group(1))}")
        else:
            out.append(line)
    out.extend(f"{key}={value}" for key, value in wanted.items())
    return "\n".join(out) + "\n"


def published(config: dict) -> set[str]:
    """The host ports `docker compose config --format json` says the stack publishes."""
    ports: set[str] = set()
    for service in (config.get("services") or {}).values():
        for port in service.get("ports") or []:
            if isinstance(port, dict) and port.get("published") is not None:
                ports.add(str(port["published"]))
    return ports


def problems(before: str, after: str, version: str, config: dict | None = None) -> list[str]:
    """Everything the upgrade lost or moved that it should not have. Empty means it passed.

    `version` is the tag the installation is upgraded to, with its `v`, as the installer pins it."""
    was, now = rows(before), rows(after)
    found: list[str] = []
    for key, value in was.items():
        if key == PIN:
            continue
        if key not in now:
            found.append(f"`{key}` was in the file before the upgrade and is gone")
        elif now[key] != value and not renamed(key, value, now[key]):
            shown = "empty" if now[key] == "" else f"`{now[key]}`"
            found.append(f"`{key}` was `{value}` and is now {shown}")
    if now.get(PIN) != version:
        found.append(
            f"the pin `{PIN}` should be `{version}` and is "
            f"{'missing' if PIN not in now else '`' + now[PIN] + '`'}"
        )
    if was.get(PIN) == version:
        found.append(
            f"the file was already pinned to `{version}` before the upgrade, so the pin moving "
            f"was not rehearsed: rehearse from the previous release"
        )
    if config is not None:
        serving = published(config)
        for key, port in MOVED_PORTS.items():
            if port not in serving:
                found.append(
                    f"`{key}` is `{port}` in the file, and Compose does not publish that port "
                    f"(it publishes {', '.join(sorted(serving)) or 'none'})"
                )
    return found


def report(before: str, after: str, version: str, config: dict | None, found: list[str]) -> str:
    """The result as the release's tracking issue carries it."""
    was, now = rows(before), rows(after)
    kept = sum(1 for key in was if key != PIN and now.get(key) == was[key])
    moved = sorted(key for key in was if key in now and now[key] != was[key]
                   and renamed(key, was[key], now[key]))
    added = sorted(key for key in now if key not in was)
    lines = [
        f"**Upgrade rehearsal: {'passed' if not found else 'FAILED'}**",
        "",
        f"- from `{was.get(PIN, 'no pin')}` to `{version}`",
        f"- rows kept with their value: {kept} of {len([k for k in was if k != PIN])}",
        f"- the pin `{PIN}`: `{now.get(PIN, 'missing')}`",
    ]
    if moved:
        lines.append("- rows whose old default was renamed: " + ", ".join(
            f"`{key}` (`{was[key]}` → `{now[key]}`)" for key in moved))
    if config is not None:
        lines.append(f"- ports Compose publishes: {', '.join(sorted(published(config))) or 'none'}")
    if added:
        lines.append(f"- rows the new version added: {', '.join(f'`{key}`' for key in added)}")
    lines.extend(f"- **{problem}**" for problem in found)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    marking = commands.add_parser("mark", help="set the marks in an .env.compose, in place")
    marking.add_argument("file", type=Path)
    comparing = commands.add_parser("compare", help="what the upgrade lost; exit 1 if anything")
    comparing.add_argument("before", type=Path)
    comparing.add_argument("after", type=Path)
    comparing.add_argument("--to", required=True, help="the tag upgraded to, such as v0.3.0")
    comparing.add_argument("--config", type=Path, help="`docker compose config --format json`")
    args = parser.parse_args(argv)

    if args.command == "mark":
        text = args.file.read_text(encoding="utf-8")
        args.file.write_text(marked(text), encoding="utf-8")
        for key in marks(text):
            print(f"marked {key}", file=sys.stderr)
        return 0

    before = args.before.read_text(encoding="utf-8")
    after = args.after.read_text(encoding="utf-8")
    config = json.loads(args.config.read_text(encoding="utf-8")) if args.config else None
    found = problems(before, after, args.to, config)
    print(report(before, after, args.to, config, found), end="")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
