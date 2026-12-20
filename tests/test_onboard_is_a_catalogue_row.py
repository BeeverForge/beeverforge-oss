"""`onboard` is a catalogue row, and `beeverforge onboard` is a mapping over it (#237, ADR-0039).

The first-time setup was a CLI verb only: a screen of one's own could not ask for it, and nothing
but a shell where the factory runs could say how far it got. The row onboards a project's
repositories — read, manifest, proof, map and pull request per repository, the preview's proposal
with `with_preview`, then the context repository. The shell's own `onboard` runs it in its process
and answers every repository's steps; every other caller — the panel's route, `beeverforge act` —
starts it on the worker and answers at once with the handle of the run, or of the one already
running. Either way each step is journaled, where the panel's events route reads it.

What is real: the registry, the row, `perform`'s authorization and audit, both transports, the
journal, and `product_init` as the context step asks for it. Stood in: each repository's onboarding
(`onboard_source_repo`, a forge that remembers what it opened), the context box and the durable
engine. Nothing here waits on real time: the worker's half is driven synchronously through the
activity's own body.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import dataclasses
import inspect
import json
import logging
import threading
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.onboarding import onboard as ob

STEPS = ["read", "manifest", "proof", "map", "pull_request"]


def _registry(tmp_path, monkeypatch, *, docs_repo: str = "acme/demo-context") -> None:
    reg = tmp_path / "registry.yaml"
    entry = {"name": "demo", "repo_path": "https://github.com/acme/demo.git",
             "forge": {"kind": "github", "repo": "acme/demo"},
             "tracker": {"kind": "github", "repo": "acme/demo"}}
    if docs_repo:
        entry["product"] = {"docs_repo": docs_repo}
    reg.write_text(json.dumps({"projects": {"demo": entry}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))


@pytest.fixture
def demo(tmp_path, monkeypatch):
    """A registered project `demo` whose repositories onboard in no time, against a forge that
    remembers every pull request it opened: asked again, it finds the open one, as `propose` does.
    `world.asked` is every repository onboarded, `world.broken` the ones whose clone fails."""
    _registry(tmp_path, monkeypatch)
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    world = SimpleNamespace(opened={}, asked=[], broken=set(), context_pr="", contexts=[])

    def source(project, repo, *, sandbox="container", stream=None, context_expected=None,
               abandoned=None, declared=()):
        world.asked.append((repo, sandbox))
        if stream is not None:
            stream("start", f"{repo}: cloning")
            stream("line", "4 passed")
        if repo in world.broken:
            return ob.RepoOutcome(repo=repo, detail=f"could not clone {repo}: access denied")
        existed = repo in world.opened
        world.opened.setdefault(repo, f"https://github.com/{repo}/pull/{len(world.opened) + 1}")
        return ob.RepoOutcome(repo=repo, ok=True, pr=world.opened[repo], existed=existed,
                              proof="proven", modules=3, questions=["which port does it serve?"],
                              detail="" if not existed else "already open")

    def context(project, *, sources, stream=None, records_folder=False, abandoned=None,
                passes=None):
        world.contexts.append(list(sources))
        existed = bool(world.context_pr)
        world.context_pr = world.context_pr or "https://github.com/acme/demo-context/pull/9"
        return ob.ContextOutcome(docs_repo=project.product.docs_repo, ok=True,
                                 pr=world.context_pr, backfill="deterministic",
                                 changed=not existed,
                                 detail="the context was already proposed" if existed
                                 else f"proposed — {world.context_pr}")

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    monkeypatch.setattr(ob, "onboard_product_context", context)
    return world


class _Engine:
    """The durable engine as the row meets it: a workflow started under an id, refused with the
    engine's own error while one under that id is open. No `execute_workflow`: a row that waited
    for the onboarding would fail here."""

    def __init__(self) -> None:
        self.started: list[dict] = []
        self.open: set[str] = set()

    async def start_workflow(self, name, arg, *, id, task_queue, **options):
        from temporalio.exceptions import WorkflowAlreadyStartedError

        if id in self.open:
            raise WorkflowAlreadyStartedError(id, name)
        self.open.add(id)
        self.started.append({"name": name, "arg": arg, "id": id, "task_queue": task_queue,
                             **options})
        return SimpleNamespace(id=id)


@pytest.fixture
def engine(monkeypatch):
    made = _Engine()

    async def _connected():
        return made, None

    monkeypatch.setattr(catalog, "_connected", _connected)
    return made


def _shell() -> actions.Actor:
    return actions.Actor(id="ops", display="ops", via="cli", admin=True)


def _panel() -> actions.Actor:
    return actions.Actor(id="ana", display="Ana", via="panel", admin=True)


def _in_the_shell():
    """What `beeverforge onboard` sets around the row: the run happens in its process."""
    return ob.in_this_shell(lambda _kind, _text: None)


def _journal() -> list[dict]:
    from beeverforge.paths import events_file
    from beeverforge.registry import ProjectRegistry

    path = events_file(ProjectRegistry().get("demo"), ob.ONBOARDING)
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] \
        if path.exists() else []


# ── the row ─────────────────────────────────────────────────────────────────────────────────────

def test_onboard_is_a_row_of_the_floor_for_one_project():
    found = actions.CATALOG["onboard"]

    assert found.scope == actions.FLOOR and found.needs_admin
    assert found.required == ("project",)
    assert set(found.optional) == {"sources", "with_preview", "sandbox", "skip_context",
                                   "estimate", "resume"}
    assert not found.pending
    assert asyncio.iscoroutinefunction(found.run)


async def test_in_the_shell_it_answers_every_repository_s_steps(demo):
    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", sources="acme/web")

    assert out.ok, out.message
    assert [r["repo"] for r in out.data["repos"]] == ["acme/demo", "acme/web"]
    for repo in out.data["repos"]:
        assert [s["step"] for s in repo["steps"]] == STEPS, repo
        assert {s["state"] for s in repo["steps"]} == {actions.STEP_DONE}, repo["steps"]
        assert repo["pr"] and repo["questions"] == ["which port does it serve?"]
    assert out.data["context"]["pr"] == demo.context_pr
    assert demo.contexts == [["acme/demo", "acme/web"]], "the context was not told its sources"
    assert out.data["changed"] is True and out.data["ok"] is True
    assert out.data["handle"] is None and out.data["state"] == ob.ONBOARDED


async def test_each_repository_s_progress_is_journaled_as_events(demo):
    with _in_the_shell():
        await actions.perform("onboard", by=_shell(), project="demo", sources="acme/web")

    steps = [(e["data"]["repo"], e["data"]["step"], e["data"]["state"]) for e in _journal()
             if e["data"].get("step")]
    for repo in ("acme/demo", "acme/web"):
        assert [s for r, s, _ in steps if r == repo] == STEPS, steps
    assert ("acme/demo-context", "context", actions.STEP_DONE) in steps, steps
    assert {e["ticket_id"] for e in _journal()} == {ob.ONBOARDING}


def test_the_journal_is_served_where_the_row_says_it_is(demo, monkeypatch):
    """The row's answer, both documents and the journal's own id name one address: the events
    route of the project, under `onboard`. Asked of the route itself, not of the file behind it."""
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    with _in_the_shell():
        out = asyncio.run(actions.perform("onboard", by=_shell(), project="demo",
                                          skip_context=True))
    assert out.ok, out.message
    # the address as the two documents write it, not composed from the module's own constant
    r = TestClient(app).get("/api/jobs/demo/onboard/events")

    assert r.status_code == 200, r.text
    served = [(e["data"].get("repo"), e["data"].get("step")) for e in r.json()
              if e["data"].get("step")]
    assert served == [("acme/demo", s) for s in STEPS], r.json()


async def test_running_it_twice_changes_nothing_the_second_time_and_says_so(demo):
    with _in_the_shell():
        first = await actions.perform("onboard", by=_shell(), project="demo", sources="acme/web")
        opened = dict(demo.opened)
        second = await actions.perform("onboard", by=_shell(), project="demo", sources="acme/web")

    assert first.data["changed"] is True
    assert second.ok and second.data["changed"] is False, second.data
    assert "nothing changed" in second.message, second.message
    assert demo.opened == opened, "the second run opened a pull request"
    for repo in second.data["repos"]:
        pull = next(s for s in repo["steps"] if s["step"] == "pull_request")
        assert pull["state"] == actions.STEP_ALREADY, pull
        assert repo["pr"] == opened[repo["repo"]]
    assert second.data["context"]["changed"] is False


async def test_a_run_whose_only_change_is_the_context_says_it_changed(demo):
    """Every repository's pull request was already open; the context is proposed for the first
    time. That is a change of this run, read off the context box's own `changed`."""
    demo.opened.update({"acme/demo": "https://github.com/acme/demo/pull/1"})

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo")

    assert [r["changed"] for r in out.data["repos"]] == [False]
    assert out.data["context"]["changed"] is True and out.data["changed"] is True, out.data
    assert "nothing changed" not in out.message, out.message


async def test_a_first_proof_of_a_repository_that_declares_everything_is_a_change(
        demo, monkeypatch):
    """A repository that already declares its manifest has nothing to propose, and its first
    onboarding still changes something: the proof this run recorded is what makes it runnable.
    It is not told that everything was already as an onboarding leaves it. Run again, the proof
    on record says the same, and that run changed nothing."""
    proofs = iter([True, False])
    monkeypatch.setattr(ob, "onboard_source_repo", lambda project, repo, **_kw: SimpleNamespace(
        repo=repo, ok=True, pr="", existed=False, proof="proven", modules=1, questions=[],
        manifest_already_there=True, proof_changed=next(proofs),
        detail=f"{repo} already declares everything — nothing to propose (proof: proven)"))

    with _in_the_shell():
        first = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)
        second = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)

    (repo,) = first.data["repos"]
    assert repo["changed"] is True and first.data["changed"] is True, first.data
    assert "nothing changed" not in first.message, first.message
    proof = next(s for s in repo["steps"] if s["step"] == "proof")
    assert proof["state"] == actions.STEP_DONE and proof["recorded"] == "changed", proof
    assert second.data["changed"] is False and "nothing changed" in second.message, second.data
    again = next(s for s in second.data["repos"][0]["steps"] if s["step"] == "proof")
    assert again["state"] == actions.STEP_DONE and again["recorded"] == "same", again


async def test_two_runs_are_told_apart_in_the_journal(demo):
    """The journal of a project holds every onboarding it had, under one id. Each run stamps its
    events with a `run` of its own, and the answer names it, so a reader takes one run's steps."""
    with _in_the_shell():
        first = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)
        second = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)

    assert first.data["run"] and second.data["run"] and first.data["run"] != second.data["run"]
    runs = [e["data"].get("run") for e in _journal()]
    assert set(runs) == {first.data["run"], second.data["run"]}, runs
    for out in (first, second):
        mine = [e for e in _journal() if e["data"]["run"] == out.data["run"]]
        assert [e["data"]["step"] for e in mine if e["data"].get("step")] == STEPS, mine
        assert mine[0]["kind"] == "state" and mine[-1]["message"] == out.message, mine


async def test_a_manifest_proposed_and_not_merged_is_said_proposed_on_the_second_run(demo):
    """`already` is a manifest ON THE DEFAULT BRANCH. One this onboarding proposed and nobody has
    merged yet is not there: the second run says it is proposed, in the pull request it names."""
    with _in_the_shell():
        await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)
        second = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)

    (repo,) = second.data["repos"]
    manifest = next(s for s in repo["steps"] if s["step"] == "manifest")
    assert manifest["state"] not in (actions.STEP_DONE, actions.STEP_ALREADY), manifest
    assert manifest["state"] == actions.STEP_SKIPPED and manifest["proposed"] == repo["pr"]
    assert "proposed" in manifest["said"] and "not merged" in manifest["said"], manifest
    assert second.data["changed"] is False


async def test_a_manifest_on_the_default_branch_is_said_already(demo, monkeypatch):
    monkeypatch.setattr(ob, "onboard_source_repo", lambda project, repo, **_kw: ob.RepoOutcome(
        repo=repo, ok=True, proof="proven", modules=1, manifest_already_there=True,
        detail=f"{repo} already declares everything — nothing to propose (proof: proven)"))

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)

    (repo,) = out.data["repos"]
    manifest = next(s for s in repo["steps"] if s["step"] == "manifest")
    assert manifest["state"] == actions.STEP_ALREADY, manifest


async def test_with_preview_each_repository_proposes_its_preview_once(demo, monkeypatch):
    from beeverforge.onboarding import preview_propose

    proposed: dict[str, str] = {}

    def propose_preview(project, *, repo):
        existed = repo in proposed
        proposed.setdefault(repo, f"https://github.com/{repo}/pull/77")
        return preview_propose.Outcome(ok=True, url=proposed[repo], existed=existed)

    monkeypatch.setattr(preview_propose, "propose_preview", propose_preview)
    monkeypatch.setattr(ob, "onboard_source_repo", lambda project, repo, **_kw: ob.RepoOutcome(
        repo=repo, ok=True, proof="proven", modules=1, manifest_already_there=True,
        detail=f"{repo} already declares everything — nothing to propose (proof: proven)"))

    with _in_the_shell():
        first = await actions.perform("onboard", by=_shell(), project="demo", with_preview=True,
                                      skip_context=True)
        second = await actions.perform("onboard", by=_shell(), project="demo", with_preview=True,
                                       skip_context=True)

    def preview(out):
        (repo,) = out.data["repos"]
        return next(s for s in repo["steps"] if s["step"] == "preview")

    assert preview(first)["state"] == actions.STEP_DONE and first.data["changed"] is True
    assert preview(second)["state"] == actions.STEP_ALREADY and second.data["changed"] is False
    assert first.data["context"] is None, "skip_context ran the context"


async def test_a_repository_whose_manifest_is_not_merged_has_its_preview_waiting(demo):
    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", with_preview=True,
                                    skip_context=True)

    (repo,) = out.data["repos"]
    step = next(s for s in repo["steps"] if s["step"] == "preview")
    assert step["state"] == actions.STEP_SKIPPED and "once the manifest merges" in step["said"]


async def test_a_repository_that_fails_is_said_by_its_step_and_the_others_still_run(demo):
    demo.broken = {"acme/web"}

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", sources="acme/web")

    assert out.ok, "the row ran: a repository that failed is an answer, not a refusal"
    assert out.data["ok"] is False
    web = next(r for r in out.data["repos"] if r["repo"] == "acme/web")
    read = next(s for s in web["steps"] if s["step"] == "read")
    assert read["state"] == actions.STEP_FAILED and "access denied" in read["said"]
    assert [r for r, _ in demo.asked] == ["acme/demo", "acme/web"]
    assert "acme/web" in out.message, out.message


async def test_a_run_where_every_repository_failed_is_not_said_already_onboarded(demo):
    """The headline is the run's `detail` and the journal's last line, the first thing the panel
    reads. A run that changed nothing because every repository failed is not one that found
    everything already there."""
    demo.broken = {"acme/demo"}

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)

    assert out.data["ok"] is False and out.data["changed"] is False, out.data
    assert "did not finish" in out.message, out.message
    assert "already as an onboarding leaves them" not in out.message, out.message
    assert "nothing else changed" in out.message, out.message
    assert _journal()[-1]["message"] == out.message, _journal()[-1]


async def test_a_provider_that_refuses_one_repository_is_its_failed_step(demo, monkeypatch):
    """A forge that answered no is that repository's failed step, in the sentence that names the
    remedy — the others still run, and nothing raises."""
    asked = []

    def source(project, repo, **_kw):
        asked.append(repo)
        if repo == "acme/web":
            raise RuntimeError("gh api failed: HTTP 401: Bad credentials")
        return ob.RepoOutcome(repo=repo, ok=True, pr=f"https://github.com/{repo}/pull/1",
                              proof="proven", modules=1)

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", sources="acme/web",
                                    skip_context=True)

    assert out.ok and out.data["ok"] is False and asked == ["acme/demo", "acme/web"]
    web = next(r for r in out.data["repos"] if r["repo"] == "acme/web")
    failed = [s for s in web["steps"] if s["state"] == actions.STEP_FAILED]
    assert len(failed) == 1, web["steps"]
    assert "gh auth login" in failed[0]["said"] and "Bad credentials" in failed[0]["said"]
    assert "gh auth login" in web["detail"]
    assert ("acme/web", actions.STEP_FAILED) in [
        (e["data"].get("repo"), e["data"].get("state")) for e in _journal()]


def test_a_defect_in_one_repository_is_journaled_as_an_error_and_raised(demo, monkeypatch):
    """Anything that is not a provider keeps its traceback — but the panel reading the journal is
    told the onboarding stopped, rather than watching it go quiet."""
    def source(project, repo, **_kw):
        raise TypeError("'NoneType' object is not subscriptable")

    from beeverforge.registry import ProjectRegistry

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    with pytest.raises(TypeError):
        ob.onboard_the_product(ProjectRegistry().get("demo"), repos=["acme/demo", "acme/web"],
                               skip_context=True, create_context=lambda _name: None)

    errors = [e for e in _journal() if e["kind"] == "error"]
    assert len(errors) == 1, _journal()
    assert "acme/demo" in errors[0]["message"] and "TypeError" in errors[0]["message"]


async def test_a_provider_s_refusal_is_said_at_the_read_and_nothing_is_said_cloned(
        demo, monkeypatch):
    """Which step the provider struck is not known, so the refusal is said at the first one and
    the rest as not reached: a repository that was never cloned is never said cloned."""
    def source(project, repo, **_kw):
        raise RuntimeError("gh api failed: HTTP 401: Bad credentials")

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)

    steps = out.data["repos"][0]["steps"]
    assert (steps[0]["step"], steps[0]["state"]) == ("read", actions.STEP_FAILED), steps
    assert {s["state"] for s in steps[1:]} == {actions.STEP_SKIPPED}, steps
    assert not any("cloned" in s["said"] for s in steps), steps


#: A remote as a failed clone or `gh` call quotes it, with the token git was handed.
_A_REMOTE_WITH_ITS_TOKEN = "https://x-access-token:ghs_NOT_FOR_THE_JOURNAL@github.com/acme/web.git"


async def test_a_credential_in_a_provider_s_refusal_reaches_neither_the_answer_nor_the_journal(
        demo, monkeypatch):
    """The sentence that names the remedy quotes the provider's own words, and those reach the
    answer and the journal the panel serves."""
    def source(project, repo, **_kw):
        raise RuntimeError(f"gh api failed: HTTP 401: Bad credentials ({_A_REMOTE_WITH_ITS_TOKEN})")

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", skip_context=True)

    assert "gh auth login" in out.data["repos"][0]["detail"], out.data
    assert "github.com/acme/web.git" in json.dumps(out.data), "the provider's words were dropped"
    assert "ghs_NOT_FOR_THE_JOURNAL" not in json.dumps(out.data) + json.dumps(_journal())


def test_a_credential_in_a_defect_s_words_never_reaches_the_journal(demo, monkeypatch):
    from beeverforge.registry import ProjectRegistry

    def source(project, repo, **_kw):
        raise TypeError(f"could not read {_A_REMOTE_WITH_ITS_TOKEN}")

    monkeypatch.setattr(ob, "onboard_source_repo", source)
    with pytest.raises(TypeError):
        ob.onboard_the_product(ProjectRegistry().get("demo"), repos=["acme/demo"],
                               skip_context=True, create_context=lambda _name: None)

    (error,) = [e for e in _journal() if e["kind"] == "error"]
    assert "github.com/acme/web.git" in error["message"], error
    assert "ghs_NOT_FOR_THE_JOURNAL" not in json.dumps(_journal())


def _a_provider_refuses(*_args, **_kwargs):
    """A forge that answered no, in its own words — a token refused, at any step that asks it."""
    raise RuntimeError("gh api failed: HTTP 401: Bad credentials")


def _declares_everything(project, repo, **_kw):
    """A repository whose manifest is on its default branch, so its preview is proposed now."""
    return ob.RepoOutcome(repo=repo, ok=True, proof="proven", modules=1,
                          manifest_already_there=True,
                          detail=f"{repo} already declares everything — nothing to propose")


async def test_a_provider_that_refuses_the_context_is_its_failed_step(demo, monkeypatch):
    """The context step asks the forge too — for its token, its clone, the review it opens. A
    provider that answers no there is the context's failed step, in the sentence that names the
    remedy: the repositories keep their answers, the journal ends, and nothing raises."""
    monkeypatch.setattr(ob, "onboard_product_context", _a_provider_refuses)

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo")

    assert out.ok and out.data["ok"] is False, out.message
    assert out.data["repos"][0]["pr"], "the repositories already onboarded lost their answers"
    context = out.data["context"]
    assert context["ok"] is False and context["docs_repo"] == "acme/demo-context", context
    assert "gh auth login" in context["detail"] and "Bad credentials" in context["detail"]
    assert ("acme/demo-context", "context", actions.STEP_FAILED) in [
        (e["data"].get("repo"), e["data"].get("step"), e["data"].get("state")) for e in _journal()]
    assert _journal()[-1]["message"] == out.message, _journal()[-1]


async def test_a_provider_that_refuses_a_preview_is_its_failed_step(demo, monkeypatch):
    """The preview's proposal asks the forge as well. Refused there, it is that repository's
    failed preview, with the remedy, and the next repository is still onboarded."""
    from beeverforge.onboarding import preview_propose

    monkeypatch.setattr(preview_propose, "propose_preview", _a_provider_refuses)
    monkeypatch.setattr(ob, "onboard_source_repo", _declares_everything)

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", sources="acme/web",
                                    with_preview=True, skip_context=True)

    assert out.ok, out.message
    assert [r["repo"] for r in out.data["repos"]] == ["acme/demo", "acme/web"], out.data
    for repo in out.data["repos"]:
        preview = next(s for s in repo["steps"] if s["step"] == "preview")
        assert preview["state"] == actions.STEP_FAILED, preview
        assert "gh auth login" in preview["said"] and "Bad credentials" in preview["said"]


@pytest.mark.parametrize("how", ["refused", "not opened"])
async def test_a_run_whose_preview_did_not_open_is_not_said_already_onboarded(
        demo, monkeypatch, how):
    """A preview that did not open is a step of this run that did not finish, though its
    repository is onboarded: the headline names that repository, and does not say that every
    repository was already as an onboarding leaves it."""
    from beeverforge.onboarding import preview_propose

    def not_opened(project, *, repo):
        return preview_propose.Outcome(repo=repo, detail=f"could not ask `{repo}` whether a "
                                                         f"preview is already proposed")

    monkeypatch.setattr(preview_propose, "propose_preview",
                        _a_provider_refuses if how == "refused" else not_opened)
    monkeypatch.setattr(ob, "onboard_source_repo", _declares_everything)

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo", with_preview=True,
                                    skip_context=True)

    assert out.ok and out.data["changed"] is False, out.data
    assert "acme/demo did not finish" in out.message, out.message
    assert "already as an onboarding leaves them" not in out.message, out.message
    assert _journal()[-1]["message"] == out.message, _journal()[-1]


@pytest.mark.parametrize("where", ["context", "preview"])
def test_a_defect_on_the_worker_after_the_repositories_ends_the_journal_with_an_error(
        demo, monkeypatch, where):
    """Wherever a defect strikes — in a repository, its preview or the context — the run keeps
    its traceback and the journal's last line says it stopped: a run that went quiet reads as one
    still going. What ran before it is journaled too."""
    from beeverforge.onboarding import preview_propose
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    def defect(*_args, **_kwargs):
        raise TypeError("'NoneType' object is not subscriptable")

    monkeypatch.setattr(ob, "onboard_source_repo", _declares_everything)
    if where == "context":
        monkeypatch.setattr(ob, "onboard_product_context", defect)
    else:
        monkeypatch.setattr(preview_propose, "propose_preview", defect)

    with pytest.raises(TypeError):
        acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"], asked_by="ana",
                                      via="panel", with_preview=where == "preview",
                                      skip_context=where != "context"))

    last = _journal()[-1]
    assert last["kind"] == "error" and "TypeError" in last["message"], _journal()
    assert "the onboarding stopped" in last["message"], last
    assert ("acme/demo", "pull_request") in [
        (e["data"].get("repo"), e["data"].get("step")) for e in _journal()], _journal()


async def test_a_context_repository_nobody_declared_is_created_through_product_init(
        demo, tmp_path, monkeypatch):
    """The installation is changed by `product_init`'s row, asked by whoever asked for this one —
    a credential that may not change the installation is refused it there, not here."""
    _registry(tmp_path, monkeypatch, docs_repo="")
    seen: list[tuple[actions.Actor, dict]] = []

    async def recorder(by=None, **params):
        seen.append((by, params))
        return actions.done("recorded", steps=[{"step": "context", "state": "failed",
                                                 "said": "the forge refused to create it"}])

    monkeypatch.setattr(catalog, "CATALOG", {**catalog.CATALOG, "product_init": dataclasses.replace(
        catalog.CATALOG["product_init"], run=recorder)})

    with _in_the_shell():
        out = await actions.perform("onboard", by=_shell(), project="demo")

    assert [(by.id, params) for by, params in seen] == [
        ("ops", {"project": "demo", "create_context": True})]
    assert out.data["context"]["ok"] is False
    assert out.data["context"]["detail"] == "the forge refused to create it"
    assert demo.contexts == [], "the context box ran on a repository that was never made"


@pytest.mark.parametrize("in_the_shell", [True, False], ids=["shell", "worker"])
async def test_an_unknown_project_answers_a_reason_never_a_traceback(demo, engine, in_the_shell):
    with _in_the_shell() if in_the_shell else contextlib.nullcontext():
        out = await actions.perform("onboard", by=_panel(), project="nope")

    assert not out.ok and out.code == actions.NOT_FOUND
    assert out.data["reason"] == actions.NOT_FOUND
    assert "nope" in out.message and "demo" in out.message, out.message
    assert engine.started == [] and demo.asked == []


@pytest.mark.parametrize("in_the_shell", [True, False], ids=["shell", "worker"])
@pytest.mark.parametrize("source", ["../../etc", "not a repository"])
async def test_a_source_that_is_not_one_of_the_project_s_answers_a_reason(demo, engine,
                                                                         in_the_shell, source):
    with _in_the_shell() if in_the_shell else contextlib.nullcontext():
        out = await actions.perform("onboard", by=_panel(), project="demo",
                                    sources=f"acme/web,{source}")

    assert not out.ok and out.code == actions.INVALID
    assert out.data["reason"] == actions.INVALID and out.data["unreadable"] == [source]
    assert "Nothing was done" in out.message, out.message
    assert engine.started == [] and demo.asked == []


async def test_a_project_that_names_no_repository_has_nothing_to_onboard(demo, engine, tmp_path,
                                                                         monkeypatch):
    reg = tmp_path / "bare.yaml"
    reg.write_text(json.dumps({"projects": {"demo": {
        "name": "demo", "repo_path": "https://github.com/acme/demo.git"}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(reg))

    out = await actions.perform("onboard", by=_panel(), project="demo")

    assert not out.ok and out.code == actions.INVALID and out.data["reason"] == actions.INVALID
    assert "nothing to onboard" in out.message, out.message
    assert engine.started == [] and demo.asked == []


# ── the worker's half: answers at once, one run per project ─────────────────────────────────────

async def test_away_from_the_shell_it_starts_the_run_on_the_worker_and_answers_its_handle(
        demo, engine):
    from beeverforge.runtime.temporal import TASK_QUEUE

    out = await actions.perform("onboard", by=_panel(), project="demo", sources="acme/web",
                                with_preview=True)

    assert out.ok, out.message
    (started,) = engine.started
    assert started["name"] == "OnboardWorkflow" and started["task_queue"] == TASK_QUEUE
    assert started["id"] == ob.workflow_id("demo") == out.data["handle"]
    assert started["execution_timeout"] == ob.ONBOARD_FLIGHT
    arg = started["arg"]
    assert (arg.project, arg.sources, arg.with_preview) == ("demo", ["acme/demo", "acme/web"],
                                                            True)
    assert (arg.asked_by, arg.via) == ("ana", "panel")
    assert out.data["state"] == ob.RUNNING and out.data["repos"] is None
    assert out.data["repositories"] == ["acme/demo", "acme/web"]
    assert demo.asked == [], "the request onboarded the repositories itself"


async def test_a_second_ask_while_a_run_is_going_answers_the_same_handle(demo, engine):
    first = await actions.perform("onboard", by=_panel(), project="demo")
    second = await actions.perform("onboard", by=_panel(), project="demo")

    assert first.data["handle"] == second.data["handle"]
    assert (first.data["joined"], second.data["joined"]) == (False, True)
    assert "already running" in second.message, second.message
    assert len(engine.started) == 1


async def test_a_joined_ask_names_no_repositories_of_its_own(demo, engine):
    """The run it joined walks the repositories IT was started with: this ask's list is not what
    is being onboarded, so it is not answered as if it were."""
    await actions.perform("onboard", by=_panel(), project="demo")
    joined = await actions.perform("onboard", by=_panel(), project="demo", sources="acme/web")

    assert joined.ok and joined.data["joined"] is True
    assert joined.data["repositories"] is None, joined.data
    assert "the repositories it was started with" in joined.message, joined.message


@pytest.mark.parametrize("kind", ["fargate", "worktree", "nonsuch"])
async def test_away_from_the_shell_a_box_the_worker_cannot_prove_in_is_refused(demo, engine,
                                                                              monkeypatch, kind):
    """Each repository is proven in the box on the worker: a remote box has none to build there,
    `worktree` bounds nothing on a worker that is not its operator's (ADR-0049 D9), and an unknown
    box is no box — refused before anything starts, as `box_prove` refuses them."""
    monkeypatch.delenv("BEEVERFORGE_OWN_WORK", raising=False)

    out = await actions.perform("onboard", by=_panel(), project="demo", sandbox=kind)

    assert not out.ok and out.code == actions.INVALID and kind in out.message, out.message
    assert "Nothing was started." in out.message and out.data["sandbox"] == kind
    assert engine.started == [] and demo.asked == []


async def test_an_unknown_box_is_refused_in_two_whole_sentences(demo, engine):
    out = await actions.perform("onboard", by=_panel(), project="demo", sandbox="nonsuch")

    assert not out.ok and out.message.endswith(". Nothing was started."), out.message


async def test_on_a_worktree_deployment_an_ask_naming_no_box_is_refused(demo, engine, monkeypatch):
    """The box an ask does not name is the deployment's (`BEEVERFORGE_SANDBOX`), as `box_prove`
    reads it — not `container`, which would be asked about while another box proves."""
    monkeypatch.delenv("BEEVERFORGE_OWN_WORK", raising=False)
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")

    out = await actions.perform("onboard", by=_panel(), project="demo")

    assert not out.ok and out.code == actions.INVALID, out.message
    assert "Nothing was started." in out.message and out.data["sandbox"] == "worktree"
    assert engine.started == [] and demo.asked == []


async def test_on_a_container_deployment_an_ask_naming_no_box_is_stamped_container(
        demo, engine, monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_SANDBOX", raising=False)

    out = await actions.perform("onboard", by=_panel(), project="demo")

    assert out.ok, out.message
    assert engine.started[0]["arg"].sandbox == "container"


def test_the_worker_refuses_to_prove_in_an_unbounded_box(demo, monkeypatch):
    """The box stamped on the run is asked about again on the worker, which is the one that knows
    whether it is its operator's own machine. Where it is not, a box that bounds nothing onboards
    nothing, and the journal says why."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    monkeypatch.delenv("BEEVERFORGE_OWN_WORK", raising=False)
    monkeypatch.delenv("BEEVERFORGE_SANDBOX", raising=False)

    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"],
                                         sandbox="worktree", asked_by="ana", via="panel"))

    assert said["ok"] is False and said["changed"] is False and demo.asked == [], said
    assert "'worktree' box" in said["detail"] and "Nothing was onboarded." in said["detail"]
    last = _journal()[-1]
    assert last["kind"] == "error" and last["job_id"] == ob.workflow_id("demo"), last
    assert "Nothing was onboarded." in last["message"], last
    assert said["run"] and last["data"]["run"] == said["run"], (said, last)


def test_the_worker_onboards_in_an_unbounded_box_its_operator_declared_their_own(
        demo, monkeypatch):
    """The declaration stands in for the boundary (ADR-0049 D9), on the worker as at every door."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")
    monkeypatch.delenv("BEEVERFORGE_SANDBOX", raising=False)

    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"],
                                         sandbox="worktree", asked_by="ana", via="panel"))

    assert said["ok"] is True and demo.asked == [("acme/demo", "worktree")], said


def test_the_worker_onboards_in_the_box_asked_for_not_in_its_own_default(demo, monkeypatch):
    """The box asked for is the box every repository is proven in (#587): a worker whose default is
    another one neither proves in its own nor refuses the run because of it."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    monkeypatch.delenv("BEEVERFORGE_OWN_WORK", raising=False)
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")

    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"],
                                         sandbox="container", asked_by="ana", via="panel"))

    assert said["ok"] is True and demo.asked == [("acme/demo", "container")], said


# ── an onboarding the worker gave up on stops (#586) ────────────────────────────────────────────

def _abandoned_while(monkeypatch, name: str, *, at: str = ""):
    """The event `_turning` sets, set from inside `ob.<name>` (for the repository `at`, when it is
    named): the ceiling passes while that step runs, and no test waits on a clock."""
    gone, real = threading.Event(), getattr(ob, name)

    def ceiling_passes(*args, **kwargs):
        out = real(*args, **kwargs)
        if not at or at in args:
            gone.set()
        return out

    monkeypatch.setattr(ob, name, ceiling_passes)
    return gone


def _onboard_until(gone, repos, **options) -> dict:
    from beeverforge.registry import ProjectRegistry

    return ob.onboard_the_product(ProjectRegistry().get("demo"), repos=repos,
                                  create_context=lambda _name: None, abandoned=gone, **options)


def test_an_onboarding_abandoned_between_two_repositories_never_starts_the_second(
        demo, monkeypatch):
    gone = _abandoned_while(monkeypatch, "onboard_source_repo", at="acme/api")

    said = _onboard_until(gone, ["acme/api", "acme/web"])

    assert [r for r, _ in demo.asked] == ["acme/api"], "a repository was started after the ceiling"
    assert demo.contexts == [], "the context was onboarded after the ceiling"
    assert said["ok"] is False and [r["repo"] for r in said["repos"]] == ["acme/api"], said
    assert said["changed"] is True, "the pull request that did open is not said"
    last = _journal()[-1]
    assert last["kind"] == "error" and last["data"]["run"] == said["run"], last
    assert "abandoned before onboarding acme/web" in last["message"], last
    assert "its limit of 6 hours passed or it was cancelled" in last["message"], last
    assert "1 of 2 repositories had ended" in last["message"], last


def test_an_onboarding_abandoned_in_its_last_repository_never_starts_the_context(
        demo, monkeypatch):
    gone = _abandoned_while(monkeypatch, "onboard_source_repo")

    said = _onboard_until(gone, ["acme/api"])

    assert demo.contexts == [] and said["context"] is None, said
    assert "abandoned before the context repository" in _journal()[-1]["message"]


def test_an_abandoned_onboarding_opens_no_preview(demo, monkeypatch):
    gone = _abandoned_while(monkeypatch, "onboard_source_repo")
    opened: list[str] = []

    _onboard_until(gone, ["acme/api"], with_preview=True,
                   open_preview=lambda _project, repo: opened.append(repo))

    assert opened == []
    assert "abandoned before proposing the preview of acme/api" in _journal()[-1]["message"]


def test_the_agent_pass_in_flight_ends_with_the_onboarding(tmp_path):
    """An agent's own wall is hours. The pass here returns only once its box's stop is requested
    (the bound is a failsafe), and only the abandonment can request it."""
    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.knowledge import rounds

    gone, box = threading.Event(), SimpleNamespace(stop=None)
    ended: list[bool] = []

    def harness(_prompt: str) -> str:
        gone.set()
        ended.append(box.stop is not None and box.stop._event.wait(timeout=30))
        return "killed"

    ask = rounds.bounded(harness, box, Workspace(path=tmp_path, branch="main",
                                                 base_branch="main"))
    with ob._passes_end_with(gone):
        with pytest.raises(rounds.PassOutOfTime):
            ask("describe it")
        assert not rounds.current().room_for_a_pass(), "another pass would be begun"

    assert ended == [True]


@pytest.mark.parametrize("on_the_worker", [True, False])
def test_the_context_is_onboarded_where_its_passes_can_be_ended(demo, monkeypatch, on_the_worker):
    """On the worker the backfill runs inside the round the abandonment gives up; in a shell, which
    nobody gives up on, outside one, as before."""
    from beeverforge.knowledge import rounds

    inside: list[bool] = []
    real = ob.onboard_product_context
    monkeypatch.setattr(ob, "onboard_product_context", lambda *a, **kw: (
        inside.append(rounds.current() is not None), real(*a, **kw))[1])

    said = _onboard_until(threading.Event() if on_the_worker else None, ["acme/api"])

    assert said["ok"] is True and inside == [on_the_worker], (said, inside)


async def test_the_worker_hands_the_run_the_event_its_cancellation_sets(monkeypatch):
    """The wiring: `_do_onboard(inp)` alone, and every test above stays green."""
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    seen: list[threading.Event] = []
    inside = threading.Event()

    def onboarding(_inp, abandoned=None):
        seen.append(abandoned)
        inside.set()
        abandoned.wait(timeout=30)   # returns when the event is set; the bound is a failsafe
        return {}

    monkeypatch.setattr(acts.activity, "heartbeat", lambda *_a: None)
    monkeypatch.setattr(acts, "_TURN_PULSE", 0)
    monkeypatch.setattr(acts, "_do_onboard", onboarding)

    task = asyncio.ensure_future(acts.onboard_product(OnboardInput(project="demo")))
    while not inside.is_set():
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(seen) == 1 and isinstance(seen[0], threading.Event) and seen[0].is_set()


def test_the_worker_s_body_hands_the_event_to_the_onboarding(demo, monkeypatch):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    gone = threading.Event()
    gone.set()

    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"], asked_by="ana",
                                         via="panel"), gone)

    assert demo.asked == [] and said["ok"] is False and "abandoned" in said["detail"], said


def test_one_run_per_project_and_never_two_projects_on_one():
    assert ob.workflow_id("demo") == ob.workflow_id("demo")
    assert ob.workflow_id("demo") != ob.workflow_id("demo2")


async def test_with_no_engine_it_is_refused_as_unavailable(demo, monkeypatch):
    from beeverforge.actions.base import refused

    async def _connected():
        return None, refused(actions.UNAVAILABLE, "the durable engine is not answering")

    monkeypatch.setattr(catalog, "_connected", _connected)
    out = await actions.perform("onboard", by=_panel(), project="demo")

    assert not out.ok and out.code == actions.UNAVAILABLE and demo.asked == []


async def test_a_start_the_engine_refuses_for_another_reason_is_said_with_a_reference(
        demo, monkeypatch, caplog):
    class _Broken:
        async def start_workflow(self, *_a, **_k):
            raise RuntimeError("namespace not found")

    async def _connected():
        return _Broken(), None

    monkeypatch.setattr(catalog, "_connected", _connected)
    out = await actions.perform("onboard", by=_panel(), project="demo")

    assert not out.ok and out.code == actions.FAILED
    assert out.data["reference"] and out.data["reference"] in caplog.text


def test_the_worker_onboards_and_journals_it_driven_synchronously(demo):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo", "acme/web"],
                                         asked_by="ana", via="panel"))

    assert said["project"] == "demo" and said["changed"] is True, said
    assert [r for r, _ in demo.asked] == ["acme/demo", "acme/web"]
    assert {e["job_id"] for e in _journal()} == {ob.workflow_id("demo")}


def test_the_worker_asks_product_init_as_whoever_asked(demo, tmp_path, monkeypatch):
    _registry(tmp_path, monkeypatch, docs_repo="")
    seen: list[actions.Actor] = []

    async def recorder(by=None, **params):
        seen.append(by)
        return actions.done("recorded", steps=[])

    monkeypatch.setattr(catalog, "CATALOG", {**catalog.CATALOG, "product_init": dataclasses.replace(
        catalog.CATALOG["product_init"], run=recorder)})
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"], asked_by="ana",
                                  via="panel"))

    (by,) = seen
    assert (by.id, by.via, by.scopes) == ("ana", "panel", None)

    # A SCOPED ASKER IS REFUSED THERE, by `product_init`'s own rule: the installation is the
    # administrator's, and the worker does not widen who asked
    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"], asked_by="bia",
                                         via="panel", scopes=[actions.FLOOR]))

    assert len(seen) == 1, "a floor-scoped asker changed the installation on the worker"
    assert said["context"]["ok"] is False
    assert "changes this installation" in said["context"]["detail"], said["context"]


def test_the_worker_proposes_a_preview_only_as_the_person_who_asked(demo, monkeypatch):
    """The worker runs an onboarding somebody asked for, and the preview's proposal is opened in
    that person's name, through the row's own opener — never by the worker on its own account."""
    from beeverforge.onboarding import preview_propose
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    asked: list[str] = []
    monkeypatch.setattr(preview_propose, "propose_preview", lambda project, *, repo: asked.append(
        repo) or preview_propose.Outcome(ok=True, url=f"https://github.com/{repo}/pull/77"))
    monkeypatch.setattr(ob, "onboard_source_repo", lambda project, repo, **_kw: ob.RepoOutcome(
        repo=repo, ok=True, proof="proven", modules=1, manifest_already_there=True))

    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"], asked_by="ana",
                                         via="panel", with_preview=True, skip_context=True))
    (repo,) = said["repos"]
    assert asked == ["acme/demo"]
    assert next(s for s in repo["steps"] if s["step"] == "preview")["state"] == actions.STEP_DONE

    asked.clear()
    said = acts._do_onboard(OnboardInput(project="demo", sources=["acme/demo"], with_preview=True,
                                         skip_context=True))
    (repo,) = said["repos"]
    preview = next(s for s in repo["steps"] if s["step"] == "preview")
    assert asked == [], "the worker opened a proposal nobody asked for"
    assert preview["state"] == actions.STEP_SKIPPED and "nobody" in preview["said"], preview


def test_the_worker_says_an_unknown_project_and_raises_nothing(demo):
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    said = acts._do_onboard(OnboardInput(project="nope", sources=["acme/nope"]))

    assert said["ok"] is False and "nope" in said["detail"] and demo.asked == []


def test_the_workflow_runs_its_one_activity_bounded_and_heartbeating():
    from beeverforge.runtime.temporal import workflow as wf

    tree = ast.parse(inspect.getsource(wf.OnboardWorkflow))
    (call,) = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
               and getattr(n.func, "attr", "") == "execute_activity"]
    given = {k.arg: ast.unparse(k.value) for k in call.keywords}

    assert ast.unparse(call.args[0]) == "onboard_product"
    assert given == {"start_to_close_timeout": "ONBOARD_CEILING",
                     "heartbeat_timeout": "ONBOARD_HEARTBEAT", "retry_policy": "_ONCE"}
    assert ob.ONBOARD_HEARTBEAT < ob.ONBOARD_CEILING < ob.ONBOARD_FLIGHT


async def test_the_worker_s_run_heartbeats_while_it_goes(monkeypatch):
    """Driven by the beats, not by a clock: the run ends only once three beats have been heard,
    so an activity that ran it without heartbeating never lets it end (bounded, and then red)."""
    import threading

    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.io import OnboardInput

    beats: list[str] = []
    heard = threading.Event()

    def beat(*details):
        beats.append(details[0] if details else "")
        if len(beats) >= 3:
            heard.set()

    def onboarding(inp, _abandoned=None):
        heard.wait(timeout=5)
        return {"project": inp.project}

    monkeypatch.setattr(acts.activity, "heartbeat", beat)
    monkeypatch.setattr(acts, "_TURN_PULSE", 0)
    monkeypatch.setattr(acts, "_do_onboard", onboarding)

    said = await acts.onboard_product(OnboardInput(project="demo"))

    assert said == {"project": "demo"}
    assert len(beats) >= 3 and all("demo" in b for b in beats), beats


class _Worker:
    """`temporalio.worker.Worker`, recorded: what each was built with. Runs nothing."""

    built: list[dict] = []

    def __init__(self, _client, **kwargs):
        _Worker.built.append(kwargs)

    async def run(self):
        return None


def test_the_worker_serves_the_onboarding(monkeypatch):
    """`worker.main()` booted with the engine faked: every worker it builds serves the workflow,
    and the activity the workflow runs."""
    from beeverforge.runtime.temporal import worker
    from beeverforge.runtime.temporal.activities import onboard_product
    from beeverforge.runtime.temporal.workflow import OnboardWorkflow

    async def _client():
        return "the client"

    async def _nothing(*_a, **_k):
        return []

    _Worker.built = []
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setattr(worker, "Worker", _Worker)
    monkeypatch.setattr(worker, "load_dotenv", lambda *_a, **_k: False)
    monkeypatch.setattr(worker, "connect_at_birth", _client)
    monkeypatch.setattr(worker, "start_channel_listeners", lambda _projects: [])
    monkeypatch.setattr("beeverforge.registry.seed_registry", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.runtime.toolbox.populate", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.observability.health.listen", _nothing)
    monkeypatch.setattr("beeverforge.namespace.announce_build", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.runtime.temporal.schedule.ensure_all", _nothing)

    asyncio.run(asyncio.wait_for(worker.main(), timeout=10))

    assert _Worker.built, "the worker built no worker"
    for built in _Worker.built:
        assert OnboardWorkflow in built["workflows"], built["task_queue"]
        assert onboard_product in built["activities"], built["task_queue"]


# ── both transports, with the catalogue's authorization ────────────────────────────────────────

def test_through_the_panel_s_route_it_answers_the_handle(demo, engine, monkeypatch, caplog):
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    caplog.set_level(logging.INFO, logger="beeverforge.actions")
    r = TestClient(app).post("/api/act/onboard", json={"params": {
        "project": "demo", "sources": ["acme/web"], "with_preview": True}})

    assert r.status_code == 200, r.text
    assert r.json()["data"]["handle"] == ob.workflow_id("demo")
    assert engine.started[0]["arg"].sources == ["acme/demo", "acme/web"]
    assert "action=onboard" in caplog.text, "the audit line was not written"


def test_through_the_panel_s_route_an_unknown_project_is_a_404_with_its_reason(demo, engine,
                                                                               monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app

    r = TestClient(app).post("/api/act/onboard", json={"params": {"project": "nope"}})

    assert r.status_code == 404, r.text
    assert r.json()["data"]["reason"] == actions.NOT_FOUND and "Traceback" not in r.text
    assert engine.started == []


def test_through_the_panel_s_route_a_credential_without_the_floor_is_refused(demo, engine,
                                                                            monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app
    from beeverforge.identity.local import (
        PEOPLE_ENV,
        PRODUCT_PEOPLE_ENV,
        PRODUCT_SHARED_ENV,
        SHARED_ENV,
    )

    monkeypatch.setenv(PEOPLE_ENV, "op-secret:rob:Rob")
    monkeypatch.setenv(PRODUCT_PEOPLE_ENV, "ba-secret:bia:Bia Rocha")
    monkeypatch.delenv(SHARED_ENV, raising=False)
    monkeypatch.delenv(PRODUCT_SHARED_ENV, raising=False)

    r = TestClient(app).post("/api/act/onboard", json={"params": {"project": "demo"}},
                             headers={"authorization": "Bearer ba-secret"})

    assert r.status_code == 403, r.text
    assert engine.started == [] and demo.asked == []


async def test_the_layer_refuses_a_credential_without_the_floor_by_its_reason(demo, engine):
    ba = actions.Actor(id="bia", display="Bia", via="panel", admin=True,
                       scopes=frozenset({actions.PRODUCT}))

    out = await actions.perform("onboard", by=ba, project="demo")

    assert not out.ok and out.code == actions.DENIED and out.data["reason"] == "out_of_scope"
    assert engine.started == [] and demo.asked == []


def test_through_the_shell_s_act_it_answers_the_handle(demo, engine, caplog):
    from beeverforge.cli import app as cli

    caplog.set_level(logging.INFO, logger="beeverforge.actions")
    result = CliRunner().invoke(cli, ["act", "onboard", "-p", "demo", "--param",
                                      "sources=acme/web", "--json"])

    assert result.exit_code == 0, result.output
    body = json.loads(result.output)
    assert body["data"]["handle"] == ob.workflow_id("demo") and body["data"]["repos"] is None
    assert len(engine.started) == 1 and demo.asked == []
    assert "action=onboard" in caplog.text, "the audit line was not written"


def test_through_the_shell_s_act_a_caller_without_the_floor_is_refused(demo, engine, monkeypatch,
                                                                       caplog):
    """The shell's actor is unscoped today (ADR-0039 §2); this is the day it is not — a shell whose
    identity holds only the product's area. `act` hands the refusal on, it does not decide it."""
    from beeverforge.cli import app as cli

    real = actions.Actor
    monkeypatch.setattr(actions, "Actor", lambda **kw: real(**kw, scopes=frozenset({
        actions.PRODUCT})))
    caplog.set_level(logging.INFO, logger="beeverforge.actions")

    result = CliRunner().invoke(cli, ["act", "onboard", "-p", "demo", "--json"])

    assert result.exit_code == 1, result.output
    body = json.loads(result.output)
    assert body["code"] == actions.DENIED and body["data"]["reason"] == "out_of_scope"
    assert engine.started == [] and demo.asked == []
    assert "DENIED_SCOPE onboard" in caplog.text, "the refusal was not audited"


# ── the verb is a mapping over the row ──────────────────────────────────────────────────────────

def test_the_onboard_verb_goes_through_the_row(demo, monkeypatch):
    from beeverforge.cli import app as cli

    seen: list[tuple[str, dict]] = []
    real = actions.perform

    async def spy(name, *, by, **params):
        seen.append((name, dict(params)))
        return await real(name, by=by, **params)

    monkeypatch.setattr(actions, "perform", spy)
    result = CliRunner().invoke(cli, ["onboard", "demo", "--source", "acme/web", "--yes"])

    assert result.exit_code == 0, result.output
    assert [name for name, _ in seen] == ["onboard"]
    assert seen[0][1]["project"] == "demo" and seen[0][1]["sources"] == ["acme/web"]
    assert "\n── acme/demo\n" in result.output and "\n── acme/web\n" in result.output
    assert "acme/demo: cloning" in result.output, "the progress no longer reaches the terminal"
    assert "── the product, repository by repository" in result.output
    assert "https://github.com/acme/web/pull/2" in result.output
    assert "── YOUR STEP: review and merge the pull request(s) above" in result.output


@pytest.mark.parametrize("flags,box", [([], "worktree"), (["--sandbox", "container"],
                                                          "container")])
def test_the_verb_proves_in_the_deployment_s_box_unless_one_is_named(demo, monkeypatch, flags,
                                                                     box):
    """`onboard` named `container` when nobody named a box, which did nothing while every proof ran
    in the deployment's own (#587): handed through, it would prove a box nobody runs."""
    from beeverforge.cli import app as cli

    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    result = CliRunner().invoke(cli, ["onboard", "demo", "--yes", *flags])

    assert result.exit_code == 0, result.output
    assert demo.asked == [("acme/demo", box)]


def test_the_verb_says_a_failed_repository_and_exits_1(demo):
    from beeverforge.cli import app as cli

    demo.broken = {"acme/demo"}
    result = CliRunner().invoke(cli, ["onboard", "demo", "--yes", "--skip-context"])

    assert result.exit_code == 1, result.output
    assert "✗ acme/demo" in result.output and "access denied" in result.output


def test_the_verb_refuses_a_malformed_source_and_exits_2(demo):
    """A source no forge can name is the person's to fix, a usage answer like every other — exit
    2, the row's reason printed, and nothing onboarded."""
    from beeverforge.cli import app as cli

    result = CliRunner().invoke(cli, ["onboard", "demo", "--source", "../../etc", "--yes"])

    assert result.exit_code == 2, result.output
    assert "'../../etc'" in result.output and "Nothing was done" in result.output
    assert demo.asked == []


@pytest.mark.parametrize("where", ["repository", "preview", "context"])
def test_the_verb_names_a_provider_s_refusal_and_its_remedy_wherever_it_strikes(
        demo, monkeypatch, where):
    """Before the row, `@speaks_plainly` turned a provider's refusal anywhere in the verb into the
    sentence that names its cause and remedy. The row runs inside `perform`, which catches what
    raises, so the decorator never sees one: each step says it itself, and the verb prints it,
    with no traceback, and goes on to the summary."""
    from beeverforge.cli import app as cli
    from beeverforge.onboarding import preview_propose

    args = ["onboard", "demo", "--yes"]
    if where == "repository":
        monkeypatch.setattr(ob, "onboard_source_repo", _a_provider_refuses)
        args.append("--skip-context")
    elif where == "preview":
        monkeypatch.setattr(ob, "onboard_source_repo", _declares_everything)
        monkeypatch.setattr(preview_propose, "propose_preview", _a_provider_refuses)
        args += ["--with-preview", "--skip-context"]
    else:
        monkeypatch.setattr(ob, "onboard_product_context", _a_provider_refuses)

    result = CliRunner().invoke(cli, args)

    assert "gh auth login" in result.output and "Bad credentials" in result.output, result.output
    assert "Traceback" not in result.output and "reference=" not in result.output, result.output
    assert "── the product, repository by repository" in result.output, result.output
    if where != "preview":  # a preview that did not open fails no repository, as before the row
        assert result.exit_code == 1, result.output
