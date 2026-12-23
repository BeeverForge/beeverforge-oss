"""The local forge WITH A PIPELINE, as a hosted one has: a pull request's head is tested when it is
asked about, the base requires that, and a merge names the commit it takes. It is what lets the
factory merge exactly what was reviewed (record 0003, 2026-12-20). The rest is the local forge's."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from beeverforge.adapters.forge.base import TheHeadMoved
from beeverforge.adapters.forge.local import LocalForge

_GATE = {"name": "tests", "blocking": True, "kind": "build"}
_seen: dict[tuple[str, str], bool] = {}


class ForgeWithAPipeline(LocalForge):
    checks_are_typed = True

    def clone_url(self, repo: str, *, token: str | None = None) -> str:
        """The forge's own repository, not the clone the factory works in."""
        where = super().clone_url(repo, token=token)
        if where != self.repo_path:
            return where
        return self._out("remote", "get-url", "origin", cwd=where) or where

    def push_remote(self) -> str:
        return self.clone_url("")

    def merge_gates(self, *, base: str) -> list[dict]:
        return [dict(_GATE)]

    def complete_named(self, *, pr: str, head: str) -> None:
        """The commit that was read, joined to the base by the forge itself, or a refusal."""
        row = self._row(pr)
        if row["state"] == "open" and self._sha(row["head"], self._where(row)) != head:
            raise TheHeadMoved(f"{row['head']} is not at {head[:10]} any more")
        self.merge_pr(pr=pr)

    def mergeable_state(self, *, pr: str) -> str:
        """A change behind its base is joined to it by the forge at the merge, so it is no state
        of its own here: clean, or in conflict."""
        said = super().mergeable_state(pr=pr)
        if said != "behind":
            return said
        row = self._row(pr)
        return "clean" if _joined(self._where(row), row["base"], row["head"]) else "dirty"

    def mergeable_state_at(self, *, pr: str) -> str:
        """The same answer, with the commit it is about."""
        said, row = self.mergeable_state(pr=pr), self._row(pr)
        return f"{said}@{self._sha(row['head'], self._where(row))}" if said == "clean" else said

    def run_expired_again(self, *, pr: str) -> None:
        """Nothing to queue: a change is always tested on the base as it is now."""

    def pr_checks(self, *, pr: str) -> list[dict]:
        row = self._row(pr)
        if row is None or row["state"] != "open":
            return []
        where = self._where(row)
        good = _tested(where, self._sha(row["base"], where), self._sha(row["head"], where))
        return [{**_GATE, "bucket": "pass" if good else "fail",
                 "state": "approved" if good else "rejected"}]

    def pr_ci_status(self, *, pr: str) -> str:
        rows = self.pr_checks(pr=pr)
        return "none" if not rows else "success" if rows[0]["bucket"] == "pass" else "failure"


    # ── the deploy that follows every merge: one run a commit, and what it finds in the product ──

    def deploy_runs(self, *, workflow: str, branch: str, limit: int = 20) -> list[dict]:
        where = self.clone_url("")
        shas = self._out("log", "--first-parent", f"-{limit}", "--format=%H", branch, cwd=where)
        return [{"id": sha[:12], "sha": sha, "url": f"deploy/{sha[:12]}", "at": "",
                 "status": self._deploy(sha)} for sha in shas.split()]

    def deploy_run_status(self, *, sha: str, workflow: str) -> tuple[str, str | None]:
        return self._deploy(sha), f"deploy/{sha[:12]}"

    def _deploy(self, sha: str) -> str:
        """It takes a few seconds, and is green or red after them."""
        began = float(self._out("show", "-s", "--format=%ct", sha, cwd=self.clone_url("")) or 0)
        return ("pending" if time.time() - began < 5 else
                "failure" if self._why_red(sha) else "success")

    def deploy_failure(self, *, run: str) -> dict | None:
        why = self._why_red(run)
        return {"stage": "deploy", "url": f"deploy/{run}", "excerpt": why} if why else None

    def run_again(self, *, run: str) -> None:
        _again().write_text(json.dumps([*_runs_again(), run[:12]]))

    def _why_red(self, sha: str) -> str:
        """A service that did not answer the first time; a page with no address, until a later
        change gives it one; a machine with no room, until somebody frees it."""
        where = self.clone_url("")
        has = set(self._out("ls-tree", "--name-only", sha, cwd=where).split())
        new = has - set(self._out("ls-tree", "--name-only", f"{sha}^1", cwd=where).split())
        if "savings.py" in new and sha[:12] not in _runs_again():
            return "the package registry did not answer (timeout)"
        if "loans.py" in has and "address.py" not in has:
            return "loans.py: the page has no address, nothing serves it"
        if "rates.py" in has and not (_again().parent / "freed").exists():
            return "write failed: no space left on device"
        return ""


def _again() -> Path:
    return Path(os.environ["JOURNEY_HOME"]) / "deploys-again.json"


def _runs_again() -> list[str]:
    return json.loads(_again().read_text()) if _again().exists() else []


def _joined(where, base: str, head: str) -> str:
    """The tree of `head` merged into `base`, or "" when they are in conflict."""
    said = subprocess.run(["git", "-C", str(where), "merge-tree", "--write-tree", base, head],
                          capture_output=True, text=True)
    return "" if said.returncode else said.stdout.split()[0]


def _tested(where, base: str, head: str) -> bool:
    """The product's tests on `head` merged into `base`, as a hosted pipeline builds a change."""
    if (base, head) not in _seen:
        if not (tree := _joined(where, base, head)):
            return False        # in conflict: there is nothing to test
        with tempfile.TemporaryDirectory() as aside:
            files = subprocess.run(["git", "-C", str(where), "archive", tree],
                                   capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", aside], input=files, check=True)
            _seen[base, head] = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
                cwd=aside, capture_output=True).returncode == 0
    return _seen[base, head]


def register() -> None:
    from beeverforge.adapters.forge import local

    local.LocalForge = ForgeWithAPipeline
