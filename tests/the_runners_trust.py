"""The runner's `safe.directory` trust in the checkout the suite runs from (#958), shared by the
conftest that writes it and the tests that measure it."""

from __future__ import annotations

from pathlib import Path

#: The checkout the suite runs from — the one directory the runner marks safe for git.
CHECKOUT_ROOT = Path(__file__).resolve().parents[1]


def the_runners_trust_in_the_checkout(root: Path) -> str:
    """The `safe.directory` entry for `root` ALONE, as git-config text (#958).

    The suite points `GIT_CONFIG_GLOBAL` at a file of its own and hides `~/.gitconfig`, so the
    `safe.directory` a box sets for `/workspace` is gone and git refuses a checkout owned by
    another uid ("dubious ownership"). The runner's trust is kept for the checkout and nothing
    else — never `*`, so the tests that check a repository owned by someone else is refused still
    measure that."""
    value = str(root).replace("\\", "\\\\").replace('"', '\\"')
    return f'[safe]\n\tdirectory = "{value}"\n'
