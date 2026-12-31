"""Start each tool of a built sandbox image; compare its version with what the Dockerfiles pin.

    python scripts/check_sandbox_image.py <image>
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys
from collections.abc import Callable

DOCKER = pathlib.Path(__file__).resolve().parent.parent / "docker"
COMMANDS = {"uv": ["uv", "--version"], "pnpm": ["pnpm", "--version"], "node": ["node", "--version"],
            "claude": ["claude", "--version"], "git": ["git", "--version"],
            "gh": ["gh", "--version"]}


def pins() -> dict[str, str]:
    base = (DOCKER / "base-python.Dockerfile").read_text()
    node = (DOCKER / "install-node.sh").read_text()
    found = {"uv": re.search(r"\buv==([\d.]+)", base), "pnpm": re.search(r"pnpm@([\d.]+)", base),
             "claude": re.search(r"claude-code@([\d.]+)", base),
             "node": re.search(r"^NODE_VERSION=v([\d.]+)", node, re.MULTILINE)}
    return {name: match.group(1) for name, match in found.items() if match}


def check(run: Callable[[str], tuple[int, str]]) -> list[str]:
    """`run(tool)` is `(exit code, output)`. One line per tool that fails to start or differs."""
    wanted, problems = pins(), []
    for tool in COMMANDS:
        code, output = run(tool)
        if code != 0:
            problems.append(f"{tool} did not start (exit {code})")
        elif tool in wanted and not re.search(rf"(?<![\d.]){re.escape(wanted[tool])}(?![\d.])",
                                              output):
            problems.append(f"{tool} answers {output.strip()!r}; pinned {wanted[tool]}")
        elif not re.search(r"\d+\.\d+", output):
            problems.append(f"{tool} prints no version: {output.strip()!r}")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    image = argv[0]

    def run(tool: str) -> tuple[int, str]:
        try:
            command = COMMANDS[tool]
            done = subprocess.run(["docker", "run", "--rm", "--entrypoint", command[0], image,
                                   *command[1:]], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as error:
            return 1, str(error)
        return done.returncode, done.stdout + done.stderr

    problems = check(run)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
