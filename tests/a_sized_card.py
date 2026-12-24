"""A card driven through the real pre-flight, with a real card record on a temporary store.

Used by the tests of the sizer's facts on the card record and of the size and expected turns it
states. Only the harness's model call is faked; the manifest is read from a real checkout, the
record is the shipped SQLite sink, and the card is read back through `record.read`.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from beeverforge import namespace
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, Ticket
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.lifecycle import record
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import PreflightInput
from tests import the_git_bed

_BASE_MANIFEST = """version: 1
base_branch: main
validate:
  test: "true"
preflight:
  enabled: {enabled}
  code_check: true
components:
  api:
    path: api/**
    stack: python
  web:
    path: web/**
    stack: node
"""


class _Tracker:
    """The card the pre-flight reads and writes: its body is kept, its comments recorded."""

    def __init__(self, ticket: Ticket) -> None:
        self._ticket = ticket
        self.comments: list[tuple[str, str]] = []

    def get_ticket(self, ref):
        return self._ticket

    def comment(self, ref, body):
        self.comments.append((ref, body))

    def update_body(self, ref, body):
        self._ticket = self._ticket.model_copy(update={"raw": body})


class _Sizer:
    """The sizer harness: records the prompt it was handed and answers the scripted verdict."""

    def __init__(self, verdict) -> None:
        self.verdict = verdict
        self.prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        said = self.verdict if isinstance(self.verdict, str) else json.dumps(self.verdict)
        return AgentRunResult(ok=True, summary=f"```json\n{said}\n```")


def sized_card(git_bed, tmp_path: Path, monkeypatch, *, verdict,
               title: str = "Add a thing", criteria: int = 1, raw: str = "",
               manifest_extra: str = "", enabled: bool = True):
    """Run `_do_preflight` for card #7 of project `books`; return the result and its record."""
    origin = the_git_bed.a_card_repository(git_bed, tmp_path / "origin")

    def git(*args):
        subprocess.run(["git", *args], cwd=origin, check=True, capture_output=True)

    (origin / namespace.DIR).mkdir()
    (origin / namespace.MANIFEST).write_text(
        _BASE_MANIFEST.format(enabled=str(enabled).lower()) + manifest_extra)
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "sizer facts")
    ticket = Ticket(
        id="#7", title=title, repo="o/app", objective="the thing is added",
        acceptance_criteria=[AcceptanceCriterion(text=f"criterion {n}",
                                                  verified_by=f"new test: test_criterion_{n}.py")
                             for n in range(1, criteria + 1)],
        raw=raw)
    tracker = _Tracker(ticket)
    sizer = _Sizer(verdict)
    from beeverforge.adapters.agent import registry as harnesses

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: Project(
        name="books", repo_path="/work/books", tracker=ProviderRef(kind="github", repo="o/app")))
    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod
    from beeverforge.adapters.forge import registry as forge_registry

    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
    monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: sizer)
    result = acts._do_preflight(PreflightInput(project="books", issue="7"))
    history = record.read(record.keyed_sink(), "books", "7")
    return result, history, sizer, tracker


__all__ = ["sized_card"]
