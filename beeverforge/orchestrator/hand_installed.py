"""What the box's Python holds that `setup:` did not put there, and taking it out again.

WHY. `setup:` runs once, the builder then works in the same environment, and a package it installs
by hand is still there when the gates run. A test that imports it passes every gate and the change
merges; the project's own pipeline installs only what the committed files declare, and fails there.

So what the environment holds is read when `setup:` ends and again before the gates run. When the
two differ, what was added or changed is taken out (the clean environment is made again whole) and
`setup:` runs once more on the committed tree: what the files declare comes back, and nothing else.
When they do not differ, nothing runs twice.

ONLY IN A PYTHON THAT IS THE JOB'S OWN. On a box that runs no image the first `python3` is the
machine's: other jobs and the person at it install into it while a job runs, and the platform may be
installed in it. Nothing is read or removed there unless the project asks for a clean environment,
which is the job's own on every box.

PYTHON ONLY, and the `python3` first on PATH only, as `clean_environment` is. A distribution
installed from the checkout is the project's own: editing it changes its version, which is not a
package installed by hand. Metadata a build leaves in the tree is no installation at all.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Protocol

from beeverforge.adapters.sandbox.base import Workspace

_SECONDS = 600
_MARK = "holds"  # as `clean_environment.LIST` answers
_INSTALLERS = frozenset({"pip", "setuptools", "wheel"})
#: How many names are said. Every one would end every red gate's output and every repair's input.
_NAMED = 20
_SAID = "Removed before this run, because they were installed by hand"

#: One `mark name version [tree]` a line, the first of a name only: it is the one an import finds.
LIST = """python3 -c "import sys
sys.path = [p for p in sys.path if p]
import importlib.metadata as m, json, os
from urllib.parse import unquote
here = os.path.realpath(os.getcwd()) + os.sep
for d in m.distributions():
    try:
        name, version = d.metadata['Name'], d.version
        at = os.path.realpath(str(d.locate_file(''))) + os.sep
    except Exception:
        continue
    if not name or (at.startswith(here) and not ('site-packages' in at or 'dist-packages' in at)):
        continue
    try:
        url = json.loads(d.read_text('direct_url.json') or '{}').get('url', '')
        own = url.startswith('file://') and (os.path.realpath(unquote(url[7:])) + os.sep
                                             ).startswith(here)
    except Exception:
        own = False
    print('""" + _MARK + """', name, version, 'tree' if own else '')
" """

_PIP = "PIP_BREAK_SYSTEM_PACKAGES=1 PIP_DISABLE_PIP_VERSION_CHECK=1 python3 -m pip"

#: WHERE THE PYTHON HAS NO `pip` (a project on another installer): each name given is removed by its
#: own `RECORD` of its files, metadata last and only when every other file went, so that one half
#: removed is still listed. One with no `RECORD` is left where it is: the older list of installed
#: files is not read the same way by every Python, and a wrong list would remove another's files.
_BY_RECORD = """python3 -c "import sys
sys.path = [p for p in sys.path if p]
import importlib.metadata as m, os, shutil, site
for name in sys.argv[1:]:
    try:
        d = m.distribution(name)
        if not d.read_text('RECORD'):
            continue
        at = os.path.normpath(str(d.locate_file('')))
        roots = tuple(os.path.normpath(r) + os.sep for r in (at, sys.prefix, site.getuserbase()))
        meta, rest = set(), []
        for f in d.files:
            path = os.path.normpath(str(d.locate_file(f)))
            top = str(f).split('/')[0]
            if top.endswith(('.dist-info', '.egg-info')):
                meta.add(os.path.join(at, top))
            elif path.startswith(roots):
                rest.append(path)
        emptied, whole = set(), True
        for path in rest:
            folder, base = os.path.split(path)
            cache = os.path.join(folder, '__pycache__')
            try:
                if os.path.lexists(path):
                    os.remove(path)
                if base.endswith('.py') and os.path.isdir(cache):
                    for c in os.listdir(cache):
                        if c.startswith(base[:-2]):
                            os.remove(os.path.join(cache, c))
            except OSError:
                whole = False
            emptied.update((cache, folder))
        for folder in sorted(emptied, key=len, reverse=True):
            while folder.startswith(at + os.sep):
                try:
                    os.rmdir(folder)
                except OSError:
                    break
                folder = os.path.dirname(folder)
        if whole:
            for folder in meta:
                shutil.rmtree(folder)
    except Exception:
        continue
" """


class _Box(Protocol):
    def run(self, *, workspace: Workspace, command: str, timeout: int) -> tuple[int, str]: ...


@dataclass(frozen=True)
class Held:
    name: str
    version: str
    tree: bool  # installed from the checkout


@dataclass
class Record:
    """What one job's workspace held when its `setup:` last ran."""

    path: str
    holds: dict[str, Held]
    #: `setup:` did not finish since: it has to run again whatever the environment holds.
    stale: bool = False
    #: Taken out and not put back by `setup:` (normalised name to name). Said with every red run.
    removed: dict[str, str] = field(default_factory=dict)
    #: The commit `setup:` last ran on, kept only while something is in `removed`.
    head: str = ""


def own_python(box: object) -> bool:
    """Whether the box says its image's Python is this job's alone. One that does not say is not."""
    return getattr(box, "python_is_this_jobs_own", False) is True


def read(box: _Box, ws: Workspace) -> dict[str, Held] | None:
    """What the environment holds, by normalised name; None when there is no Python to ask."""
    rc, out = box.run(workspace=ws, command=LIST, timeout=_SECONDS)
    if rc != 0:
        return None
    held: dict[str, Held] = {}
    for line in (out or "").splitlines():
        words = line.split()
        if len(words) < 3 or words[0] != _MARK:
            continue
        key = re.sub(r"[-_.]+", "-", words[1]).lower()
        if key not in _INSTALLERS:
            held.setdefault(key, Held(words[1], words[2], words[3:] == ["tree"]))
    return held


def _moved(then: Held | None, now: Held | None) -> bool:
    """Added, removed, or (unless it is the project's own) at another version."""
    if then is None or now is None:
        return then is not now
    return not now.tree and then.version != now.version


def differences(then: dict[str, Held], now: dict[str, Held]) -> list[str]:
    return sorted(k for k in then.keys() | now.keys() if _moved(then.get(k), now.get(k)))


def still_out(removed: dict[str, str], now: dict[str, Held] | None) -> dict[str, str]:
    """Those of `removed` that the environment does not hold again."""
    return {k: name for k, name in removed.items() if now is None or k not in now}


def take_out(box: _Box, ws: Workspace, then: dict[str, Held],
             now: dict[str, Held]) -> list[str]:
    """Uninstall what is new or changed since `then`, and put back the versions it had, as far as
    an index still serves them (`setup:` runs next). Returns the names that could not be removed.
    With no `pip` they are removed by their own records, and nothing is put back."""
    drop = [k for k in differences(then, now) if k in now]
    stuck: list[str] = []
    pip = box.run(workspace=ws, command="python3 -m pip --version", timeout=_SECONDS)[0] == 0
    if drop:
        names = " ".join(shlex.quote(now[k].name) for k in drop)
        box.run(workspace=ws, timeout=_SECONDS, command=(
            f"{_PIP} uninstall -y {names}" if pip else f"{_BY_RECORD}{names}"))
        after = read(box, ws)
        after = now if after is None else after     # empty is an answer, not a failure
        stuck = [now[k].name for k in drop
                 if k in after and _moved(then.get(k), after[k])]
        now = after
    for key, was in then.items():
        if pip and not was.tree and was.name not in stuck and _moved(was, now.get(key)):
            box.run(workspace=ws, timeout=_SECONDS, command=(
                f"{_PIP} install --no-deps {shlex.quote(f'{was.name}=={was.version}')}"))
    return stuck


def named(names: list[str] | set[str]) -> str:
    """The first few of `names`, sorted, and how many more there are."""
    ordered = sorted(names)
    more = f" and {len(ordered) - _NAMED} more" if len(ordered) > _NAMED else ""
    return ", ".join(ordered[:_NAMED]) + more


def kept_on(cut: str, printed: str) -> str:
    """`cut`, a part of what a red gate `printed`, still ending in the `said` that it ended in."""
    at = printed.rfind(_SAID)
    return cut if at < 0 or _SAID in cut else f"{cut}\n{printed[at:]}"


def said(names: set[str]) -> str:
    """What a red run says of the packages taken out before it: names only, and what to do."""
    if not names:
        return ""
    return (f"{_SAID} and `setup:` does not install them:\n" + named(names) + "\n"
            "A package the code needs is declared in the project's own files.")
