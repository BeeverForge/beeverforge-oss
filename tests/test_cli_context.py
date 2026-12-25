"""Typer 0.27.3 cannot build even the help page for an optional Context."""

from typing import get_type_hints

import typer
from typer.testing import CliRunner

from beeverforge import cli


def test_root_help_uses_a_context_older_typer_versions_can_inject():
    result = CliRunner().invoke(cli.app, ["--help"])
    assert result.exit_code == 0, result.output
    # Newer Typer accepts a union too, so keep the older injection contract covered there.
    assert get_type_hints(cli._main)["ctx"] is typer.Context
