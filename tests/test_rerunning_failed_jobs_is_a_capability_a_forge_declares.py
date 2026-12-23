# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
from types import SimpleNamespace

from beeverforge.adapters.forge.github import GitHubForge


def _github(monkeypatch, all_checks, required, *, rerun_exit=0, rerun_stderr=""):
    """A real `GitHubForge` whose `gh` answers from these rows and records every argv
    (the shape of `test_a_failing_check_is_read_for_what_it_is.py::_github`)."""
    f = GitHubForge("acme/x")
    calls: list[list[str]] = []

    def gh(args, timeout=120):
        calls.append(list(args))
        out = SimpleNamespace(returncode=0, stdout="", stderr="")
        if args[:2] == ["pr", "checks"]:
            if "--required" in args:
                out.stdout = json.dumps([{"name": n, "bucket": "fail"} for n in required])
            else:
                out.stdout = json.dumps(all_checks)
        elif args[:2] == ["run", "rerun"]:
            out.returncode, out.stderr = rerun_exit, rerun_stderr
        elif args[:2] == ["run", "view"]:
            # Every run's failing log reads, as on a real red run; the rows below that need an
            # unreadable or empty log override this one call.
            out.stdout = f"FAIL in run {args[2]}\n"
        return out

    monkeypatch.setattr(f, "_gh", gh)
    f.calls = calls
    return f


def _row(name, bucket, *, workflow="ci", link=""):
    return {"name": name, "bucket": bucket, "state": bucket.upper(), "workflow": workflow,
            "link": link}
