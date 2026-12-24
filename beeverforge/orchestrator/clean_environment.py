"""The environment a project's `setup:` starts from: the image's own, or one that holds no package.

WHY IT MATTERS. The box image carries a Python with packages of its own — the platform is installed
in it, web framework included. A project whose requirements name no version (`fastapi>=0.1`) and
whose `setup:` installs into that Python keeps the copy the image carries, while its pipeline
installs the newest on every run. The two then disagree about a correct file, and a gate red in the
box for that reason makes the builder break good code to pass it.

ASKED FOR, NEVER IMPOSED. `setup_environment: image` is the default and is what every project has
had: a `setup:` may rely on what the image carries, and nothing here can tell that it does. What
the default gets is the list, said by `box prove` where `setup:` installs into the image's Python.
A project that asks for `clean` gets an environment of its own, entered by EVERY command of the
box — the builder's and the review's as well as `setup:` and the gates, because a builder that
tests against other versions than its gates is the same fault one step earlier.

IT IS A PYTHON ENVIRONMENT AND NOTHING ELSE. Of the shipped images only Python keeps packages where
an install meets them: Node's are the project's own `node_modules`, and NuGet's, Go's and Maven's
are caches a version is looked up in by its exact number.

WHERE IT LIVES: in the checkout's own git directory. It is inside no working tree, so no commit can
pick it up; it belongs to one job on every box; and it goes when the checkout goes.
"""

from __future__ import annotations

import re
import shlex
from typing import Protocol

from beeverforge.adapters.sandbox.base import Workspace

IMAGE, CLEAN = "image", "clean"

_MAKE_SECONDS = 300
#: What a fresh environment holds so that it can install anything at all.
_INSTALLERS = frozenset({"pip", "setuptools", "wheel"})
_ANSWER = "beeverforge-env="
#: What a person does when it cannot be made, as `box prove` and the first round say it.
REMEDY = ("`setup_environment: clean` needs a `python3` that can make a virtual environment (on "
          "Debian and Ubuntu images that is the `python3-venv` package): install it in the image, "
          "or take the line out of the manifest to start from the image's own packages")

_MAKE = ('env="$(git rev-parse --absolute-git-dir)/beeverforge-env" && rm -rf "$env" && '
         f'python3 -m venv "$env" && echo "{_ANSWER}$env"')

#: What the environment holds, one `name version` a line, read by the interpreter `setup:` meets.
LIST = ('python3 -c "import importlib.metadata as m\n'
        "for d in m.distributions(): print('holds', d.metadata['Name'], d.version)\"")

#: A `setup:` line that installs into whichever Python is first on PATH. An environment the line
#: makes or names itself (`python -m venv`, `.venv/bin/pip`) is already the project's own.
_BARE_INSTALL = re.compile(
    r"(?:^|[\s;&|(])(?:(?:python[0-9.]*\s+-m\s+)?pip3?|uv\s+pip)\s+install\b")
_ITS_OWN = re.compile(r"\bvenv\b|\bactivate\b")


class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


def asked(manifest: object) -> bool:
    """Whether the project's manifest asks for the clean environment."""
    return getattr(manifest, "setup_environment", IMAGE) == CLEAN


def enter(box: _Box, ws: Workspace) -> tuple[int, str]:
    """Make the empty environment and have every later command of `box` run in it (`prologue`, read
    by the box's `run`). `(0, "")`, or the exit code and words of what stopped it: the box is then
    left as it was, and the caller treats it as a `setup:` that failed."""
    box.prologue = ""  # type: ignore[attr-defined]
    rc, out = box.run(workspace=ws, command=_MAKE, timeout=_MAKE_SECONDS)
    made = [ln.removeprefix(_ANSWER) for ln in out.splitlines() if ln.startswith(_ANSWER)]
    if rc != 0 or not made:
        return rc or 1, out
    where = shlex.quote(made[-1].strip())
    box.prologue = (  # type: ignore[attr-defined]
        f'export VIRTUAL_ENV={where} PATH={where}/bin:"$PATH"; ')
    return 0, ""


def installs_into_the_images_python(setup: list[str]) -> bool:
    """Whether any `setup:` line installs into the Python the image carries."""
    return any(_BARE_INSTALL.search(line) and not _ITS_OWN.search(line) for line in setup)


def packages(rc: int, out: str) -> list[str] | None:
    """What `LIST` answered, as `name version`, the installers left out — or None when the box has
    no Python to ask, which is not "it holds nothing"."""
    if rc != 0:
        return None
    held = {" ".join(ln.split()[1:]) for ln in out.splitlines() if ln.startswith("holds ")}
    return sorted(h for h in held if h.split()[0].lower() not in _INSTALLERS)
