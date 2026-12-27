"""The integration contract each release publishes: one JSON file generated from the code.

An integrator that drives the engine through its actions and reads — a service, a control plane, a
script — could only find out that it relies on something a release lacks when it ran against that
release. A rename, a dropped parameter or a read model that stopped being published broke it in
production. This module writes the file such an integrator checks itself against:

    python -m beeverforge.api.contract

writes `docs/reference/integration-contract.json` again. It lists, from the places the code
already declares them:

  · every action of the catalogue, with its required and optional parameters and its refusal
    reasons (`beeverforge/actions/catalog.py`);
  · the read models published through the sink (`observability/panel_models.py`,
    `work_history.py`, `board_publication.py`, `delivery.py`) and the health checks the engine
    publishes (`observability/factory_health.py`);
  · the credential and environment names the code reads (`environ.names_read`, derived from the
    code by AST, never a hand-written list);
  · the rules a message must meet to start a turn (`product/addressing.py`);
  · the GET API paths, from the OpenAPI description the app serves (`api/openapi.py`).

The file carries its schema and its release version so a consumer can tell the two apart. It is
generated, never edited by hand: a test fails when the committed file is not what the code
generates, and the release workflow runs `--check` before it assembles the assets or publishes.
The failure message names the command that writes it again.

`--check [path]` compares a file against what the code generates and exits 1 when it differs.
`--has-action NAME [--param NAME] [--file path]` answers whether a release's contract has an
action, and whether that action takes a parameter, with exit 0 when it does, 1 when it does not
and 2 when the contract cannot be read. Without `--file` the release is the installed one.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from beeverforge import __version__

#: What the file says it is, so a later shape can be told apart from this one.
SCHEMA = "beeverforge.integration-contract/1"

#: Where the contract is committed, from the repository's root — beside `openapi.json`.
COMMITTED = Path("docs") / "reference" / "integration-contract.json"

#: What writes it again — said by `--check`, the release workflow and the stale-file test.
COMMAND = "python -m beeverforge.api.contract"

#: The modules whose `MODEL` / `MODELS` names the read models published through the sink. Each
#: name is read from the module that publishes it; a module added there without a row here fails
#: the guard in `tests/test_the_integration_contract_is_published.py`.
_PUBLISHED_MODEL_MODULES = (
    ("beeverforge.observability.panel_models", "MODELS"),
    ("beeverforge.observability.work_history", "MODEL"),
    ("beeverforge.observability.board_publication", "MODEL"),
    ("beeverforge.observability.delivery", "MODELS"),
    ("beeverforge.observability.requirements_publication", "MODEL"),
)


def actions_section() -> dict[str, dict[str, object]]:
    """Every catalogued action, sorted by name, with its parameters and refusal reasons."""
    from beeverforge import actions

    listed: dict[str, dict[str, object]] = {}
    for name, spec in sorted(actions.CATALOG.items()):
        listed[name] = {
            "required": list(spec.required),
            "optional": list(spec.optional),
            "refusals": list(actions.reasons(name)),
            "needs_admin": spec.needs_admin,
            "installation": spec.installation,
        }
    return listed


def published_models() -> list[str]:
    """The read models the engine publishes through the sink, from the modules that name them."""
    names: list[str] = []
    for module_name, attribute in _PUBLISHED_MODEL_MODULES:
        module = __import__(module_name, fromlist=[attribute])
        value = getattr(module, attribute)
        names.extend([value] if isinstance(value, str) else list(value))
    return sorted(names)


def health_checks() -> dict[str, list[str]]:
    """The health checks the engine publishes, from the registry that holds them."""
    from beeverforge.observability import factory_health

    return {
        "factory": list(factory_health.FACTORY_CHECKS),
        "project": list(factory_health.PROJECT_CHECKS),
    }


def credential_and_environment_names() -> tuple[list[str], list[str]]:
    """The names the code reads, split into credentials and the rest — names, never values."""
    from beeverforge import environ

    read = environ.names_read()
    credentials = sorted(name for name in read if environ.holds_a_credential(name))
    environment = sorted(name for name in read if not environ.holds_a_credential(name))
    return credentials, environment


def addressing_rules() -> dict[str, object]:
    """The rules a message must meet to start a turn, from the module that decides them."""
    from beeverforge.product import addressing

    return {
        "rules": {reason: addressing.RULE_MEANS[reason] for reason in addressing.REASONS},
    }


def get_paths() -> list[str]:
    """Every GET path of the API, from the description the app generates."""
    from beeverforge.api.openapi import document

    return sorted(path for path, ops in document()["paths"].items() if "get" in ops)


def document() -> dict[str, object]:
    """The integration contract as the committed file holds it."""
    credentials, environment = credential_and_environment_names()
    return {
        "schema": SCHEMA,
        "release": __version__,
        "actions": actions_section(),
        "read_models": published_models(),
        "checks": health_checks(),
        "credentials": credentials,
        "environment": environment,
        "addressing": addressing_rules(),
        "get_paths": get_paths(),
    }


def render() -> str:
    """`document()` as JSON text — deterministic key order, one entry on each line, a newline.

    Indented, as `openapi.json` is: a program reads the file, and a person and the semantic review
    read its changes. On one line of 57 KB a new version was a change of 115 KB, which GitHub's API
    leaves out, so nobody could say what the pull request changed in it."""
    return json.dumps(document(), indent=2, ensure_ascii=False) + "\n"


#: How an answer names the contract when no `--file` was given.
INSTALLED = "the installed release"


def _answer(path: Path | None, action: str, param: str | None) -> int:
    """Answer whether a release's contract has `action`, and whether it takes `param`. Without a
    `path` the release is the installed one, and its contract is generated from its own code: the
    committed file is in a checkout, not in an installation."""
    try:
        loaded = document() if path is None else json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 — unread is exit 2, never "no"
        print(f"could not read {path or INSTALLED}: {exc}", file=sys.stderr)
        return 2
    path = path or INSTALLED
    actions = loaded.get("actions") if isinstance(loaded, dict) else None
    if not isinstance(actions, dict):
        print(f"{path} is not an integration contract", file=sys.stderr)
        return 2
    row = actions.get(action)
    if not isinstance(row, dict):
        print(f"{action} is not an action in {path}")
        return 1
    if param is None:
        print(f"{action} is an action in {path}")
        return 0
    required = list(row.get("required") or [])
    optional = list(row.get("optional") or [])
    if param not in (*required, *optional):
        print(f"{action} takes no parameter {param} in {path}")
        return 1
    kind = "required" if param in required else "optional"
    print(f"{action} takes {param} ({kind}) in {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Write the contract, check one against the code, or answer what one release has."""
    parser = argparse.ArgumentParser(
        prog="python -m beeverforge.api.contract",
        description="Write or check BeeverForge's integration contract.",
    )
    parser.add_argument("path", nargs="?", help="a contract file to write or check")
    parser.add_argument("--check", action="store_true",
                        help="check a file against what the code generates; exit 1 when it differs")
    parser.add_argument("--has-action", metavar="NAME",
                        help="answer whether a release's contract has this action")
    parser.add_argument("--param", metavar="NAME",
                        help="with --has-action, answer whether the action takes this parameter")
    parser.add_argument("--file", metavar="PATH",
                        help="with --has-action, the release's contract "
                             "(default: the installed release's)")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if args.has_action is not None:
        given = args.file or args.path
        return _answer(Path(given) if given else None, args.has_action, args.param)
    if args.param is not None:
        parser.error("--param needs --has-action")

    if args.check:
        target = Path(args.path) if args.path else COMMITTED
        try:
            expected = render()
        except Exception as exc:  # noqa: BLE001 — any failure here is the contract not generated
            print(f"could not generate the integration contract: {type(exc).__name__}: {exc}",
                  file=sys.stderr)
            print(f"\nWrite it again with:\n\n    {COMMAND}\n", file=sys.stderr)
            return 1
        try:
            committed = target.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            print(f"could not read {target}: {exc}\n\nWrite it again with:\n\n    {COMMAND}\n",
                  file=sys.stderr)
            return 1
        if committed != expected:
            print(f"{target} is not what the code generates. Write it again with:\n\n"
                  f"    {COMMAND}\n", file=sys.stderr)
            return 1
        print(f"{target} is what the code generates")
        return 0

    target = Path(args.path) if args.path else COMMITTED
    try:
        rendered = render()
        target.write_text(rendered, encoding="utf-8")
    except OSError as exc:
        print(f"could not write {target}: {exc}\n\n{COMMAND}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 — any failure here is the contract not generated
        print(f"could not generate the integration contract: {type(exc).__name__}: {exc}\n\n"
              f"{COMMAND}", file=sys.stderr)
        return 1
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
