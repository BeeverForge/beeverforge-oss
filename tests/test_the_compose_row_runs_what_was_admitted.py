# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from beeverforge.adapters.preview import compose
from beeverforge.adapters.preview.compose import ComposeRuntime, Ran

_REAL_HOST = compose._host


class Daemon:
    """A docker daemon and compose plugin, as far as the row can tell. Records every call with the
    environment it was given; answers `ps` from a script of states per service (one entry per
    poll, the last repeating); runs git for real."""

    def __init__(self, *, states=None, up=None, exec_=None, containers=None, shared=True):
        self.calls: list[tuple[list[str], dict | None]] = []
        self.states = states or {
            "web": [("running", "", 0)], "api": [("running", "healthy", 0)],
            "migrate": [("exited", "", 0)], "db": [("running", "healthy", 0)]}
        self.polls = 0
        self.up = up or Ran(0, "", " Container api  Started\n")
        self.exec_ = exec_ or (lambda svc, argv: Ran(0, "", ""))
        self.containers = containers or []
        self.shared = shared

    # which compose subcommand an argv is
    @staticmethod
    def sub(argv):
        return next((a for a in argv[2:] if a in ("up", "ps", "logs", "exec", "down", "version",
                                                   "config")), "")

    def argvs(self, what: str = "") -> list[list[str]]:
        return [a for a, _ in self.calls if what in " ".join(a)]

    def state(self, svc):
        seq = self.states.get(svc) or [("running", "", 0)]
        return seq[min(self.polls, len(seq) - 1)]

    def __call__(self, argv, *, env=None, timeout=120, input=None):
        argv = list(argv)
        self.calls.append((argv, dict(env) if env is not None else None))
        if argv[0] == "git":
            return _REAL_HOST(argv, env=env, timeout=timeout, input=input)
        if argv[:2] == ["docker", "compose"]:
            sub = self.sub(argv)
            cp = argv[argv.index("-p") + 1] if "-p" in argv else ""
            if sub == "up":
                one_shots = [s for s, seq in self.states.items()
                             if seq[-1][0] == "exited" and seq[-1][2] == 0]
                if "--wait" in argv and one_shots:
                    # measured: `up --wait` exits 1 the moment a one-shot exits 0
                    return Ran(1, "", f'service "{one_shots[0]}" didn\'t complete successfully: '
                                      f"exit 0")
                return self.up
            if sub == "ps":
                rows = [json.dumps({"Service": s, "State": self.state(s)[0],
                                    "Health": self.state(s)[1], "ExitCode": self.state(s)[2],
                                    "Name": f"{cp}-{s}-1"}) for s in self.states]
                self.polls += 1
                return Ran(0, "\n".join(rows), "")
            if sub == "logs":
                return Ran(0, f"{argv[-1]}-1  | the last line {argv[-1]} said\n", "")
            if sub == "exec":
                at = argv.index("-T")
                return self.exec_(argv[at + 1], argv[at + 2:])
            if sub == "down":
                return Ran(0, "", f" Container {cp}-api-1  Removed\n Volume {cp}_pgdata  Removed\n")
            if sub == "version":
                return Ran(0, "2.32.4", "")
            return Ran(0, "", "")
        if argv[:3] == ["docker", "image", "inspect"]:
            return Ran(0, '["postgres@sha256:feedface"]', "")
        if argv[:3] == ["docker", "ps", "-a"]:
            want = [f.split("=", 1)[1] for f in argv if f.startswith("label=com.docker.compose.")]
            rows = [c for c in self.containers if not want or c["cp"] == want[0].split("=")[-1]]
            return Ran(0, "\n".join("\t".join(c[k] for k in compose._PS_FIELDS) for c in rows), "")
        if argv[:2] == ["docker", "ps"]:   # without -a: the running ones only
            rows = [c for c in self.containers if c["state"] == "running"]
            return Ran(0, "\n".join("\t".join(c[k] for k in compose._PS_FIELDS) for c in rows), "")
        if argv[:2] == ["docker", "version"]:
            return Ran(0, "29.1.3", "")
        if argv[:2] == ["docker", "inspect"]:
            return Ran(0, "true\n", "")
        if argv[:2] == ["docker", "run"] and "cat" in argv:
            if not self.shared:
                return Ran(1, "", "cat: can't open '/w/x': No such file or directory")
            root = argv[argv.index("-v") + 1].split(":", 1)[0]
            return Ran(0, Path(root, argv[-1].removeprefix("/w/")).read_text(), "")
        return Ran(0, "", "")


@pytest.fixture
def root(tmp_path, monkeypatch):
    """The work root: `BEEVERFORGE_WORK_DIR`, so the plan's work directory is one this runtime
    made — and a log root of the test's own."""
    real = Path(os.path.realpath(tmp_path))
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(real))
    monkeypatch.setenv("BEEVERFORGE_PREVIEW_DOCKER_CONFIG", str(real / "docker-config"))
    return real


def _runtime(**kw) -> ComposeRuntime:
    kw.setdefault("panel_container", "beeverforge-panel")
    kw.setdefault("reach", "network")
    kw.setdefault("settle_seconds", 0)
    kw.setdefault("poll_seconds", 0)
    kw.setdefault("start_timeout", 60)
    clock = {"t": 0.0}

    def tick(seconds):
        clock["t"] += max(seconds, 1.0)

    return ComposeRuntime(clock=lambda: clock["t"], sleep=tick, **kw)
