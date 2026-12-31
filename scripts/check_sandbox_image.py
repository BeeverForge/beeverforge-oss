"""Start each tool of a built sandbox image; compare its version with what the Dockerfiles pin.

    python scripts/check_sandbox_image.py <image> [--toolbox <image> [--toolbox-at <path>]]

The image carries one agent CLI, `claude`. The others (`HARNESS_*` in docker/worker.Dockerfile) reach
a box as a read-only volume, the toolbox: with `--toolbox`, an image built from that file's `toolbox`
stage, each of them is started inside the sandbox image from such a volume, as a box starts it. A
worker image holds the same toolbox at `--toolbox-at /opt/beeverforge-toolbox-src`.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys
import uuid
from collections.abc import Callable

DOCKER = pathlib.Path(__file__).resolve().parent.parent / "docker"
TOOLBOX = "/opt/beeverforge-toolbox"  # where a box mounts it: the toolbox's wrappers name this path
TOOLS = ("uv", "pnpm", "node", "claude", "git", "gh")
Run = Callable[[list[str]], tuple[int, str]]


def pins() -> dict[str, str]:
    """The tools of the image that a Dockerfile pins. `git` and `gh` come from apt, at its newest."""
    base = (DOCKER / "base-python.Dockerfile").read_text()
    node = (DOCKER / "install-node.sh").read_text()
    found = {"uv": re.search(r"^RUN pip install .*\buv==([\d.]+)", base, re.MULTILINE),
             "pnpm": re.search(r"^ .*npm install .*\bpnpm@([\d.]+)", base, re.MULTILINE),
             "claude": re.search(r"^RUN npm install .*claude-code@([\d.]+)", base, re.MULTILINE),
             "node": re.search(r"^NODE_VERSION=v([\d.]+)", node, re.MULTILINE)}
    return {name: match.group(1) for name, match in found.items() if match}


def toolbox_pins() -> dict[str, str]:
    """Every agent CLI the toolbox installs: `ARG HARNESS_CODEX=@openai/codex@1.2.3` is `codex`."""
    worker = (DOCKER / "worker.Dockerfile").read_text()
    return {name.lower(): version for name, version in
            re.findall(r"^ARG HARNESS_(\w+)=(?:\S*@)?([\d.]+)\s*$", worker, re.MULTILINE)}


def check(run: Run, *, toolbox: bool = False) -> list[str]:
    """`run(command)` is `(exit code, output)`. One line per tool that fails to start or differs."""
    wanted = pins()
    tools = [(tool, tool, wanted.get(tool)) for tool in TOOLS]
    if toolbox:
        tools += [(f"the toolbox's {name}", f"{TOOLBOX}/{name}", version)
                  for name, version in toolbox_pins().items()]
    problems = []
    for tool, path, pinned in tools:
        code, output = run([path, "--version"])
        said = output.strip()[-300:]
        if code != 0:
            problems.append(f"{tool} did not start (exit {code}): {said}")
        elif pinned and not re.search(rf"(?<![\d.]){re.escape(pinned)}(?![\d.])", output):
            problems.append(f"{tool} answers {said!r}; pinned {pinned}")
        elif not re.search(r"\d+\.\d+", output):
            problems.append(f"{tool} prints no version: {said!r}")
        else:
            print(f"{tool}: {said}")
    return problems


def _docker(*arguments: str) -> tuple[int, str]:
    try:
        done = subprocess.run(["docker", *arguments], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return done.returncode, done.stdout + done.stderr


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("--toolbox", help="an image of docker/worker.Dockerfile's `toolbox` stage")
    parser.add_argument("--toolbox-at", default="/toolbox", help="where that image holds it")
    args = parser.parse_args(argv)
    volume, mount = f"beeverforge-toolbox-check-{uuid.uuid4().hex[:12]}", []
    try:
        if args.toolbox:
            # an empty volume takes what the image holds at the path it is mounted on
            code, output = _docker("run", "--rm", "-v", f"{volume}:{args.toolbox_at}", "--entrypoint", "true",
                                   args.toolbox)
            if code != 0:
                print(f"the toolbox {args.toolbox} could not be read: {output.strip()}")
                return 1
            mount = ["-v", f"{volume}:{TOOLBOX}:ro"]
        problems = check(lambda command: _docker("run", "--rm", *mount, "--entrypoint", command[0],
                                                 args.image, *command[1:]),
                         toolbox=bool(args.toolbox))
    finally:
        if args.toolbox:
            _docker("volume", "rm", "--force", volume)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
