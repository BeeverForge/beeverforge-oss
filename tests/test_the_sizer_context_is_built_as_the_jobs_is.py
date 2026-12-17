"""#82 — the pre-flight sizer's context is built the way the job builds it: with the project's
resolved profile, read from the synced checkout whether or not the sizer may explore it, and with
the operator root the SIZER'S OWN box opens (the job asks its own box the same question). Asserted
on the prompt the sizer is handed, as the issue asks. Fakes only: no model, no container."""
from __future__ import annotations

import subprocess
from pathlib import Path

from beeverforge import namespace
from beeverforge.contracts import AcceptanceCriterion, Ticket
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.orchestrator import context as ctx
from beeverforge.orchestrator import operator_guidelines
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import PreflightInput
from tests.a_rehearsed_plan import planned

# …WITH THE PLAN OF ITS ONE CRITERION, which the one pre-flight call now carries
# (ready-before-the-lane): without it the platform would not verify the card
_FIT = planned('{"verdict": "fit", "reasons": "one change"}', 1)


class _Tracker:
    def __init__(self, ticket):
        self._ticket = ticket

    def get_ticket(self, ref):
        return self._ticket

    def comment(self, ref, body):
        pass


class _Sizer:
    prompts: list[str] = []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult
        _Sizer.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=f"```json\n{_FIT}\n```")


def _size(tmp_path: Path, monkeypatch, manifest: str,
          files: dict[str, str] | None = None) -> tuple[dict, ctx.AgentContext]:
    """Run `_do_preflight` against a one-commit origin; return the kwargs `build_context` was
    called with and the context it returned. The prompt the sizer was handed is `_Sizer.prompts`."""
    _Sizer.prompts = []
    origin = tmp_path / "origin"
    (origin / namespace.DIR).mkdir(parents=True)
    (origin / namespace.MANIFEST).write_text(manifest)
    for name, text in (files or {}).items():
        (origin / name).parent.mkdir(parents=True, exist_ok=True)
        (origin / name).write_text(text)
    for args in (["init", "-b", "main"], ["add", "-A"],
                 ["-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "-m", "m"]):
        subprocess.run(["git", *args], cwd=origin, check=True, capture_output=True)

    ticket = Ticket(id="#7", title="Add a thing", repo="o/app", objective="x",
                    acceptance_criteria=[AcceptanceCriterion(text="c")])
    monkeypatch.setattr(acts, "_tracker_for", lambda project: _Tracker(ticket))
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: Project(
        name="books", repo_path="/work/books", tracker=ProviderRef(kind="github", repo="o/app")))
    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod
    from beeverforge.adapters.forge import registry as forge_registry

    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
    monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
    # THE REAL CLAUDE CODE SIZER, ONLY ITS CALL FAKED: its native `size` renders `ticket_brief`,
    # the documents included, so the prompt recorded is the one a deployment's sizer is handed.
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

    def invoke(self, sandbox, workspace, prompt, phase, **kw):
        return _Sizer().ask(sandbox=sandbox, workspace=workspace, prompt=prompt, phase=phase)

    monkeypatch.setattr(ClaudeCodeAdapter, "_invoke", invoke)

    seen: dict = {}
    real = ctx.build_context

    def spy(*args, **kwargs):
        seen.update(kwargs)
        seen["built"] = real(*args, **kwargs)
        return seen["built"]

    monkeypatch.setattr(ctx, "build_context", spy)
    result = acts._do_preflight(PreflightInput(project="books", issue="7"))
    assert result.verdict == "fit" and result.degraded is None, result
    return seen, seen["built"]


_SIZED = "version: 1\nbase_branch: main\npreflight:\n  enabled: true\n  code_check: {check}\n"
_TDD = (ctx.ORG_DEFAULTS_DIR / "tdd.md").read_text()[:200]


def test_a_baseline_the_profile_waives_never_reaches_the_sizers_prompt(tmp_path, monkeypatch):
    """`prototype` waives `tdd.md`: absent from the PROMPT the sizer is handed."""
    _size(tmp_path / "a", monkeypatch, _SIZED.format(check="true") + "profile: prototype\n")
    assert _Sizer.prompts and _TDD not in _Sizer.prompts[-1]


def test_without_the_profile_the_baseline_is_in_the_sizers_prompt(tmp_path, monkeypatch):
    """The check above means something: the same baseline IS there when no profile waives it."""
    _size(tmp_path, monkeypatch, _SIZED.format(check="true"))
    assert _TDD in _Sizer.prompts[-1]


def test_a_text_only_size_resolves_a_profile_the_project_keeps_in_its_repository(
        tmp_path, monkeypatch):
    """With `code_check: false` the sizer explores no checkout, but its context is still read from
    the synced one: a profile kept in `.beeverforge/profiles/` resolves, as it does for the job,
    rather than degrading the pre-flight (its review). The registry's `repo_path` is no checkout."""
    own = ("name: house\nsummary: ours\nguidelines:\n  waive:\n    - tdd.md\n")
    seen, _ = _size(tmp_path, monkeypatch, _SIZED.format(check="false") + "profile: house\n",
                    files={f"{namespace.DIR}/profiles/house.yaml": own})
    assert seen["profile"] is not None
    assert _TDD not in _Sizer.prompts[-1]
    assert "No code checkout was provided" in _Sizer.prompts[-1]


def test_the_operator_root_is_where_the_sizers_own_box_opens_it(tmp_path, monkeypatch):
    """The sizer runs in a host worktree on the worker (`judging_worktree`), not in the job's
    box: the root is that box's answer, so a document the budget leaves out is named at a path
    the sizer can open (ADR-0056) — the host directory, never a container's mount."""
    operator = tmp_path / "operator"
    operator.mkdir()
    (operator / "house.md").write_text("# The house rule\n")
    monkeypatch.setenv(operator_guidelines.ENV_VAR, str(operator))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    seen, _ = _size(tmp_path, monkeypatch, _SIZED.format(check="true"))
    assert seen["operator_root"] == str(operator)


def test_no_profile_and_no_operator_directory_gives_the_context_it_always_gave(
        tmp_path, monkeypatch):
    monkeypatch.delenv(operator_guidelines.ENV_VAR, raising=False)
    seen, built = _size(tmp_path, monkeypatch, _SIZED.format(check="true"))
    assert seen.get("profile") is None and seen.get("operator_root") is None
    assert [d.text for d in built.documents] == [
        d.text for d in ctx.build_context(built_manifest(tmp_path), tmp_path / "origin",
                                          _ticket()).documents]


def built_manifest(tmp_path):
    from beeverforge.loader import load_manifest
    return load_manifest(Project(name="books", repo_path=str(tmp_path / "origin"),
                                 tracker=ProviderRef(kind="github", repo="o/app")))


def _ticket():
    return Ticket(id="#7", title="Add a thing", repo="o/app", objective="x",
                  acceptance_criteria=[AcceptanceCriterion(text="c")])
