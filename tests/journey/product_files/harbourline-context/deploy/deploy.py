#!/usr/bin/env python3
"""Deploys Harbourline to "staging" or "production": two compose projects of this machine. Each
repository is built at one commit, and the record names it: `<state>/<environment>.json` is written
only once every service is up and healthy, and is gone while a deploy is under way or has failed."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ENVIRONMENTS = ("staging", "production")
#: what an environment is built from, and the context repository that says how
BUILT = ("harbourline", "harbourline-web")
CONTEXT = "harbourline-context"


def run(*argv, env=None) -> str:
    done = subprocess.run([str(a) for a in argv], capture_output=True, text=True, env=env)
    if done.returncode:
        sys.exit(f"`{' '.join(map(str, argv[:6]))}` failed: {done.stderr.strip()[-2000:]}")
    return done.stdout.strip()


def compose_project(environment: str, state: Path) -> str:
    """Its own for each state folder, so two products on one machine never share a stack."""
    mark = hashlib.sha256(str(state).encode()).hexdigest()[:8]
    return f"harbourline-{environment}-{mark}"


def files(context: Path) -> list:
    """What composes an environment, out of a checkout of the context repository."""
    return ["-f", context / ".beeverforge" / "preview.compose.yml",
            "-f", context / "deploy" / "environment.compose.yml"]


def main(argv=None) -> None:
    ask = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ask.add_argument("environment", choices=ENVIRONMENTS)
    ask.add_argument("--repos", type=Path, required=True,
                     help="the folder holding the repositories, side by side")
    ask.add_argument("--state", type=Path, required=True)
    ask.add_argument("--commit", action="append", default=[], metavar="REPOSITORY=SHA")
    ask.add_argument("--web-port", type=int, help="where a person opens it; else the daemon picks")
    ask.add_argument("--down", action="store_true", help="take the environment down, its data too")
    given = ask.parse_args(argv)
    state = given.state.resolve()
    project = compose_project(given.environment, state)
    record = state / f"{given.environment}.json"
    source = state / given.environment
    if given.down:
        # this checkout's own files, never one of the folder it is called from
        run("docker", "compose", "-p", project, *files(Path(__file__).resolve().parents[1]),
            "down", "--volumes", "--remove-orphans", "--rmi", "local",
            env={**os.environ, "API_COMMIT": "", "WEB_COMMIT": ""})
        record.unlink(missing_ok=True)
        shutil.rmtree(source, ignore_errors=True)
        return

    wanted = dict(one.partition("=")[::2] for one in given.commit)
    if unknown := set(wanted) - {*BUILT, CONTEXT}:
        sys.exit(f"--commit names {', '.join(sorted(unknown))}, which is not deployed here")
    shutil.rmtree(source, ignore_errors=True)
    commits = {}
    for name in (*BUILT, CONTEXT):
        origin = given.repos.resolve() / name
        sha = run("git", "-C", origin, "rev-parse", "--verify",
                  f"{wanted.get(name) or 'refs/heads/main'}^{{commit}}")
        run("git", "clone", "-q", "--no-local", "--no-checkout", origin, source / name)
        run("git", "-C", source / name, "checkout", "-q", "--detach", sha)
        commits[name] = sha

    context = source / CONTEXT
    compose = ["docker", "compose", "-p", project, *files(context)]
    env = {**os.environ, "API_COMMIT": commits["harbourline"],
           "WEB_COMMIT": commits["harbourline-web"],
           "WEB_PORT": str(given.web_port or "")}
    record.unlink(missing_ok=True)
    run(*compose, "up", "-d", "--build", "--wait", env=env)
    urls = {service: f"http://{run(*compose, 'port', service, port, env=env)}"
            for service, port in (("web", 3000), ("api", 8000))}
    state.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(
        {"environment": given.environment, "compose_project": project, "commits": commits,
         "urls": urls, "deployed_at": datetime.now(UTC).isoformat()}, indent=2) + "\n")
    print(record.read_text(), end="")


if __name__ == "__main__":
    main()
