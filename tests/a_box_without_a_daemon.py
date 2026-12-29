"""The container box's docker, for a test that needs no daemon: a `docker` first on PATH that runs
the box's commands in the host clone, which is the directory the real box mounts as /workspace.

`docker exec` is the box running a command of the job's, so it runs here with NOTHING of the
worker's environment but what the box passes by `-e`: a credential in the worker's environment is
no more in reach of it than in a real container. `pause`, `unpause`, `stop` and `start` answer 0,
and `inspect` says the box is not running. Every command line is written to the log, in order.

It stands in for where the box runs, never for git: the git a command names is the machine's own.
"""

from __future__ import annotations

import os
import shlex
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

#: The name of the box the stand-in answers for.
BOX_NAME = "beeverforge-test-box"


@contextmanager
def a_docker_that_runs_here(scratch: Path, host_clone: Path) -> Iterator[Path]:
    """Put the stand-in first on PATH while the block runs; answers its log."""
    where, home = scratch / "a-box's docker", scratch / "a-box's home"
    for directory in (where, home):
        directory.mkdir(parents=True, exist_ok=True)
    log, before = where / "said", os.environ["PATH"]
    log.write_text("")
    script = where / "docker"
    script.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$*\" >> {shlex.quote(str(log))}\n"
        'case "$1" in\n'
        "  inspect) echo false; exit 0 ;;\n"
        "  exec) shift ;;\n"
        "  *) exit 0 ;;\n"
        "esac\n"
        "set -- \"$@\" --\n"
        "passed=\n"
        'while :; do case "$1" in\n'
        '  -e) passed="$passed $2"; shift 2 ;;\n'
        "  -w) shift 2 ;;\n"
        f"  {BOX_NAME}) shift; break ;;\n"
        "  *) echo \"unexpected docker exec word: $1\" >&2; exit 125 ;;\n"
        "esac; done\n"
        # what `prepare` writes in the box's home, which is nobody's here
        '[ "$1 $2" = "git config" ] && exit 0\n'
        '[ "$1 $2 $4" = "sh -c --" ] || { echo "not a box command: $*" >&2; exit 125; }\n'
        f"cd {shlex.quote(str(host_clone))} || exit 126\n"
        f"exec env -i PATH={shlex.quote(before)} HOME={shlex.quote(str(home))} "
        "GIT_CONFIG_NOSYSTEM=1 sh -c \"$3\"\n")
    script.chmod(0o755)
    os.environ["PATH"] = f"{where}{os.pathsep}{before}"
    try:
        yield log
    finally:
        os.environ["PATH"] = before
