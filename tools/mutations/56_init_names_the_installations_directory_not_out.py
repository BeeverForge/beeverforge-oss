"""#56, proven by breaking it — `init`'s lines name the installation's directory, never `/out`.

Each row reads `N failed` against the guard below and fails without the change.
"""

TEST = "tests/test_init_names_the_installations_directory_not_the_containers_out.py"

CLI = "beeverforge/cli.py"
INSTALLER = "install.sh"
INSTALLER_TEST = "tests/test_the_installer_builds_the_commands_it_says_it_does.py"

_HOST = ('    host = (os.environ.get("BEEVERFORGE_HOST_DIR") or "").strip()\n'
         "    if host:\n")

MUTATIONS = [
    ("the success line names the destination as written", CLI,
     'typer.echo(f"✓ wrote {_shown(dest)} (0600)")',
     'typer.echo(f"✓ wrote {dest} (0600)")'),

    ("the refusal to overwrite names the container path", CLI,
     'typer.echo(f"✗ {_shown(where)} already exists',
     'typer.echo(f"✗ {where} already exists'),

    ("the unreadable-file refusal names the container path", CLI,
     'typer.echo(f"✗ could not read {_shown(dest)} to keep',
     'typer.echo(f"✗ could not read {dest} to keep'),

    ("the unbindable work directory refusal names the container path", CLI,
     'typer.echo(f"✗ {_shown(dest)} sets BEEVERFORGE_WORK_DIR',
     'typer.echo(f"✗ {dest} sets BEEVERFORGE_WORK_DIR'),

    ("the uncreatable work directory refusal names the container path", CLI,
     "BEEVERFORGE_WORK_DIR in {_shown(dest)} at a directory",
     "BEEVERFORGE_WORK_DIR in {dest} at a directory"),

    ("the host directory variable is ignored", CLI,
     _HOST, "    if False:\n"),

    ("without the variable the container path is named", CLI,
     '    return f"./{relative} in the directory you mounted"\n',
     "    return str(path)\n"),

    ("the file is not written to the --out path", CLI,
     '    dest.write_text(text, encoding="utf-8")\n',
     '    dest.parent.joinpath("elsewhere").write_text(text, encoding="utf-8")\n'
     "    dest = dest.parent / \"elsewhere\"\n"),

    ("the installer stops passing the host directory", INSTALLER,
     '    set -- -e "BEEVERFORGE_HOST_DIR=$(cd "$DIR" && pwd)" "$@"\n',
     "",
     INSTALLER_TEST),

    # the closing line (the issue's comment of 2026-10-18)
    ("the closing line names the file from the container's working directory again", CLI,
     '        return f"`docker compose --env-file {_named_as_passed(out)}{profile} up -d{build}`"\n'
     '    host = (os.environ.get("BEEVERFORGE_HOST_DIR") or "").strip()\n',
     '        return f"`docker compose --env-file {_named_as_passed(out)}{profile} up -d{build}`"\n'
     '    return f"`docker compose --env-file {_named_as_passed(out)}{profile} up -d{build}`"\n'
     '    host = (os.environ.get("BEEVERFORGE_HOST_DIR") or "").strip()\n'),

    ("the closing line never names the host directory it was given", CLI,
     '    where = (host.rstrip("/") or "/") if host else "the directory you mounted"',
     '    where = "the directory you mounted"'),
]
