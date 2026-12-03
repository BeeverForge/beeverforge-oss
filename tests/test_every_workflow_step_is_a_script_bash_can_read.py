"""Every `bash` or `sh` step of every workflow is a script bash can read (#889).

A step bash cannot parse fails only when it runs, and a step that runs only when something else
already failed runs rarely: the nightly release's steps that write a failure in the tracking issue
broke on their first failure, because the default of a `${…:-…}` held an apostrophe, which bash
reads as the start of a quoted string inside double quotes. `bash -n` reads a script without
running it. The `${{ … }}` expressions are GitHub's, filled in before bash sees the script, so
each one is replaced here by a plain word.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
EXPRESSION = re.compile(r"\$\{\{.*?\}\}", re.DOTALL)


def _shell(*levels: dict) -> str:
    for level in levels:
        shell = ((level.get("defaults") or {}).get("run") or {}).get("shell")
        if shell:
            return str(shell)
    return "bash"           # what GitHub runs a step in on Linux when nothing names a shell


def _steps():
    for path in WORKFLOWS:
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job_name, job in (workflow.get("jobs") or {}).items():
            for number, step in enumerate(job.get("steps") or []):
                if "run" not in step:
                    continue
                shell = str(step.get("shell") or _shell(job, workflow))
                if shell.split()[0] not in ("bash", "sh"):
                    continue
                name = step.get("name") or step.get("id") or f"step {number}"
                yield pytest.param(step["run"], id=f"{path.name}:{job_name}:{name}")


def _unreadable(script: str) -> str:
    done = subprocess.run(["bash", "-n"], input=EXPRESSION.sub("x", script),
                          capture_output=True, text=True)
    return done.stderr.strip() if done.returncode else ""


pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not installed")


def test_a_default_with_an_apostrophe_is_what_bash_cannot_read():
    """The case of #889, so that the check below is known to see it."""
    assert "unexpected EOF" in _unreadable('echo "${STOPPED:-The run\'s log says where.}"\n')
    assert _unreadable('echo "${STOPPED:-The log of the run says where.}"\n') == ""
    assert _unreadable('echo "${{ needs.plan.outputs.stopped }}"\n') == ""


def test_there_are_steps_to_read():
    assert len(list(_steps())) >= 50


@pytest.mark.parametrize("script", list(_steps()))
def test_every_step_is_a_script_bash_can_read(script):
    assert _unreadable(script) == ""
