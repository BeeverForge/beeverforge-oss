"""A harness that fails in the pre-flight is a deployment failure, not an unparseable verdict (#247).

When the sizer's harness cannot run the configured model it fails the same way on every card. The
pre-flight now degrades with `harness failed: <first line>`, never `unparseable verdict`, and files
one factory impediment naming the role, the worker-side binary and the error; the next sizing that
produces a verdict closes it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from beeverforge import namespace
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, Ticket
from beeverforge.contracts.project import FactoryBoard, Project, ProviderRef
from beeverforge.ops import impediment
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import PreflightInput


class _Tracker:
    """A tracker enough for the card and the factory board's impediment."""

    def __init__(self) -> None:
        self.tickets = {}
        self.comments: list[tuple[str, str]] = []
        self.created: list[tuple[str, str]] = []
        self.closed: list[tuple[str, str]] = []
        self._next = 900

    def get_ticket(self, ref):
        num = str(ref).lstrip("#")
        return Ticket(id=f"#{num}", title="t", repo="o/app", objective="x",
                      acceptance_criteria=[AcceptanceCriterion(text="c")],
                      state="open", raw="")

    def comment(self, ref, body):
        self.comments.append((str(ref), body))

    def find_ticket(self, *, title):
        return self.tickets.get(title)

    def create_ticket(self, *, title, body):
        self._next += 1
        ref = f"#{self._next}"
        self.tickets[title] = ref
        self.created.append((title, body))
        return ref

    def close_ticket(self, ref, reason, *, delivered=True):
        self.closed.append((str(ref), reason))
        for title, value in list(self.tickets.items()):
            if value == ref:
                del self.tickets[title]

    def add_label(self, ref, label):
        pass

    def set_assignees(self, ref, logins):
        pass


class _FailingSizer:
    def __init__(self, result: AgentRunResult) -> None:
        self.result = result

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        return self.result

    def size(self, *, sandbox, workspace, context):
        return self.result


def _origin(tmp_path: Path) -> Path:
    origin = tmp_path / "origin"
    origin.mkdir()
    for args in (["init", "-b", "main"], ["config", "user.email", "t@t"],
                 ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=origin, check=True, capture_output=True)
    (origin / namespace.DIR).mkdir()
    (origin / namespace.MANIFEST).write_text(
        "version: 1\nbase_branch: main\npreflight:\n  enabled: true\n  code_check: false\n")
    (origin / "app.py").write_text("x = 1\n")
    for args in (["add", "-A"], ["commit", "-m", "init"]):
        subprocess.run(["git", *args], cwd=origin, check=True, capture_output=True)
    return origin


def _setup(tmp_path, monkeypatch, *, sizer):
    import beeverforge.adapters.agent.registry as harnesses
    import beeverforge.adapters.forge.registry as forge_registry
    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod

    origin = _origin(tmp_path)
    tracker = _Tracker()
    project = Project(
        name="books", repo_path="/work/books", door="gate",
        tracker=ProviderRef(kind="github", repo="o/app"),
        forge=ProviderRef(kind="github", repo="o/app"),
        factory_board=FactoryBoard(
            tracker=ProviderRef(kind="github", repo="AcmeCorp/beeverforge"),
            supervisor=""))
    monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
    monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: sizer)
    monkeypatch.setattr("beeverforge.ops.impediment._tracker_for", lambda *a, **k: tracker)
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/local/bin/{name}")
    impediment._LAST.clear()
    impediment._FILED.clear()
    return tracker


def _failure():
    return AgentRunResult(
        ok=False,
        summary=("API Error: 400 Claude Code 2.1.219 does not support this model; version "
                 "2.1.280 or newer is required.\nsecond line of the harness's own crash"))


def test_a_harness_failure_degrades_as_harness_failed_not_unparseable(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, sizer=_FailingSizer(_failure()))

    result = acts._do_preflight(PreflightInput(project="books", issue="37"))

    assert result.degraded is not None
    assert result.degraded.startswith("harness failed: API Error: 400 Claude Code 2.1.219")
    assert "unparseable" not in result.degraded
    assert "second line" not in result.degraded


def test_the_harness_failure_files_one_impediment_for_many_cards_and_closes_on_success(
        tmp_path, monkeypatch):
    tracker = _setup(tmp_path, monkeypatch, sizer=_FailingSizer(_failure()))

    for issue in ("37", "38", "39"):
        result = acts._do_preflight(PreflightInput(project="books", issue=issue))
        assert result.degraded.startswith("harness failed:")

    assert len(tracker.created) == 1, "one deployment failure filed three cards"
    title, body = tracker.created[0]
    assert "pre-flight harness" in title
    assert "role sizer" in body and "/usr/local/bin/claude" in body
    assert "API Error: 400 Claude Code 2.1.219" in body

    # THE NEXT SUCCESSFUL SIZING CLOSES IT BY OBSERVATION.
    import beeverforge.adapters.agent.registry as harnesses

    good = AgentRunResult(ok=True, summary='```json\n{"verdict": "fit", "plan": [], '
                                           '"missing": []}\n```')
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: _FailingSizer(good))
    closed: list[tuple] = []
    real_resolved = impediment.resolved

    def spy(project, cause, evidence="", **kw):
        closed.append((project.name, cause, evidence))
        return real_resolved(project, cause, evidence=evidence, **kw)

    monkeypatch.setattr(impediment, "resolved", spy)

    result = acts._do_preflight(PreflightInput(project="books", issue="40"))

    assert result.degraded is None
    assert closed and closed[0][1] == impediment.HARNESS_CANNOT_RUN
    assert "sizer" in closed[0][2]
