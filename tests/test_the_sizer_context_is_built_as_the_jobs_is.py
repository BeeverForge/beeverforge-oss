"""#82 — the pre-flight sizer's context is built the way the job builds it: with the project's
resolved profile and with the operator root the job's box opens. Fakes only: no model, no box."""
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

_FIT = '{"verdict": "fit", "reasons": "one change"}'


class _Tracker:
    def __init__(self, ticket):
        self._ticket = ticket

    def get_ticket(self, ref):
        return self._ticket

    def comment(self, ref, body):
        pass


class _Sizer:
    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult
        return AgentRunResult(ok=True, summary=f"```json\n{_FIT}\n```")


def _size(tmp_path: Path, monkeypatch, manifest: str) -> tuple[dict, ctx.AgentContext]:
    """Run `_do_preflight` against a one-commit origin; return the kwargs `build_context` was
    called with and the context it returned (the one the sizer gets)."""
    origin = tmp_path / "origin"
    (origin / namespace.DIR).mkdir(parents=True)
    (origin / namespace.MANIFEST).write_text(manifest)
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
    from beeverforge.adapters.agent import registry as harnesses
    from beeverforge.adapters.forge import registry as forge_registry

    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
    monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: _Sizer())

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


def test_a_baseline_the_profile_waives_never_reaches_the_sizer(tmp_path, monkeypatch):
    seen, built = _size(tmp_path, monkeypatch, "version: 1\nbase_branch: main\nprofile: prototype\n"
                        "preflight:\n  enabled: true\n  code_check: true\n")
    tdd = (ctx.ORG_DEFAULTS_DIR / "tdd.md").read_text()[:100]
    assert seen["profile"] is not None
    assert not any(d.text.startswith(tdd) for d in built.documents)


def test_the_sizer_is_given_the_operator_root_the_deployment_answers(tmp_path, monkeypatch):
    asked: list[str] = []

    def answer(kind):
        asked.append(kind)
        return "/opt/operator-guidelines"

    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setattr(operator_guidelines, "deployment_root", answer)
    seen, _ = _size(tmp_path, monkeypatch, "version: 1\nbase_branch: main\n"
                    "preflight:\n  enabled: true\n  code_check: true\n")
    assert seen["operator_root"] == "/opt/operator-guidelines"
    assert asked == ["container"]


def test_no_profile_and_no_operator_directory_gives_the_context_it_always_gave(
        tmp_path, monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_SANDBOX", raising=False)
    monkeypatch.setattr(operator_guidelines, "deployment_root", lambda kind: None)
    seen, built = _size(tmp_path, monkeypatch, "version: 1\nbase_branch: main\n"
                        "preflight:\n  enabled: true\n  code_check: true\n")
    assert seen.get("profile") is None and seen.get("operator_root") is None
    assert [d.text for d in built.documents] == [
        d.text for d in ctx.build_context(built_manifest(tmp_path), tmp_path, _ticket()).documents]


def built_manifest(tmp_path):
    from beeverforge.loader import load_manifest
    return load_manifest(Project(name="books", repo_path=str(tmp_path / "origin"),
                                 tracker=ProviderRef(kind="github", repo="o/app")))


def _ticket():
    return Ticket(id="#7", title="Add a thing", repo="o/app", objective="x",
                  acceptance_criteria=[AcceptanceCriterion(text="c")])
