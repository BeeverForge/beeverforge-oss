"""Run with tools/mutate.py from the parent of 3fa4c123 and Typer 0.27.3."""

TEST = "tests/test_cli_context.py"
MUTATIONS = [
    (
        "An optional context prevents Typer 0.27.3 from constructing the command tree",
        "beeverforge/cli.py",
        "def _main(ctx: typer.Context) -> None:",
        "def _main(ctx: typer.Context | None = None) -> None:",
    ),
]
