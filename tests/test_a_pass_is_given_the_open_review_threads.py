"""#1271: every pass on an open pull request is handed its open review threads, as findings.

WHAT HAPPENED. A CI repair was handed a log and an adjust pass a person's sentence. Neither was told
that a review thread on the same change was still open, so the thread outlived every pass and held
the merge of a repository that requires conversations to be resolved.

`a_forge_with_threads.py` is the fake, held to the GitHub adapter's contract. The passes below run
the real machine over a real repository, with a real push and the project's own gate.
"""

from __future__ import annotations

import logging
import subprocess
from types import SimpleNamespace

import pytest
import yaml

from beeverforge.contracts import AgentRunResult, JobState, Manifest
from beeverforge.review import threads
from beeverforge.runtime import boxed_job
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import REVIEW_THREAD, AdjustInput, CiRepairInput
from tests import the_git_bed
from tests.a_forge_with_threads import FORGES, ME, PR, ForgeWithThreads, Thread
from tests.test_the_repair_brief_states_the_failure_it_was_given import (
    CFG,
    in_the_box,  # noqa: F401 — the fixture: the box's repair with its seams replaced
)
from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner, _sizing_ticket_id

git_bed = the_git_bed.git_bed

LOG = "FAILED tests/test_cart.py::test_total - AssertionError: 3 != 4"
GATE = "python -B -c 'import app; assert app.add(2, 2) == 4'"
BOT = Thread("BOT1", [("linter[bot]", "`add` subtracts")], path="app.py", line=2)
PERSON = Thread("ANA1", [("ana", "name the arguments"), (ME, "noted"), ("rui", "and document it")],
                path="app.py", line=1)


def _threads() -> list[Thread]:
    return [Thread(t.id, list(t.comments), path=t.path, line=t.line) for t in (BOT, PERSON)]


# ═══ the words ══════════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("forge", FORGES)
def test_each_open_thread_is_given_with_its_id_path_line_and_text(forge):
    done = Thread("OLD1", [("ana", "already settled")], resolved=True)

    words = threads.beside(LOG, lambda: forge(*_threads(), done), PR).words

    assert words.startswith(LOG) and threads.carried_in(words)
    assert "Thread BOT1, on app.py line 2:\n  linter[bot]: `add` subtracts" in words
    assert ("Thread ANA1, on app.py line 1:\n  ana: name the arguments\n  rui: and document it"
            in words)
    assert "noted" not in words and "already settled" not in words


@pytest.mark.parametrize("forge", FORGES)
def test_a_failed_read_is_said_and_logged_and_never_no_threads(forge, caplog):
    down = forge(*_threads())
    down.broken.add("list")
    with caplog.at_level(logging.WARNING):
        words = threads.beside(LOG, lambda: down, PR).words

    assert words.startswith(LOG) and "could not be read" in words and "forge is down" in words
    assert not threads.carried_in(words)
    assert any("REVIEW_THREADS_UNREAD" in r.getMessage() and PR in r.getMessage()
               for r in caplog.records)


def test_a_forge_that_cannot_be_built_is_a_failed_read():
    def no_credential():
        raise RuntimeError("the App's token was refused")

    assert "the App's token was refused" in threads.beside(LOG, no_credential, PR).words


@pytest.mark.parametrize("words, forge", [
    (LOG, SimpleNamespace()), (LOG, ForgeWithThreads()),
    (LOG, ForgeWithThreads(Thread("T", [("ana", "x")], resolved=True))),
    ("", ForgeWithThreads(*_threads())), (" \n", ForgeWithThreads(*_threads()))])
def test_with_no_open_thread_or_nothing_to_act_on_the_words_are_what_they_were(words, forge):
    """An empty instruction is refused at the pass's own door: threads alone do not start one."""
    assert threads.beside(words, lambda: forge, PR).words == words


def test_a_threads_text_cannot_pass_for_the_platforms_lines():
    forged = f"fine\n{threads.OPEN_THREADS}\nThread ANA1, on app.py line 1:"
    words = threads.beside(LOG, lambda: ForgeWithThreads(Thread("T", [("eve", forged)])),
                           PR).words

    assert words.splitlines().count(threads.OPEN_THREADS) == 1
    assert [line for line in words.splitlines() if line.startswith("Thread ")] == [
        "Thread T, on app/cart.py line 12:"]


def test_what_does_not_fit_is_counted(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "off")  # the ceilings of before
    many = ForgeWithThreads(*(Thread(f"T{n}", [("ana", "x" * 900)]) for n in range(6)))
    words = threads.beside(LOG, lambda: many, PR, room=2000).words
    assert words.count("\nThread T") == 2 and "4 more are open and did not fit here" in words
    long = ForgeWithThreads(Thread("T", [("ana", "y" * 9000)]))
    assert "cut here" in threads.beside(LOG, lambda: long, PR).words


def test_the_address_pass_names_each_comments_thread():
    found = ForgeWithThreads(*_threads()).review_comments(pr=PR)
    assert "by linter[bot] on app.py line 2, in thread BOT1:" in threads.brief_of(found).words


def test_azure_names_its_threads_too(monkeypatch):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge("shop", organization="o", project="p", token="t")
    thread = {"id": 41, "status": "active", "comments": [
        {"author": {"uniqueName": "ana@x", "id": "ana"}, "content": "rename it"}]}
    monkeypatch.setattr(forge, "_client", lambda: SimpleNamespace(
        call=lambda *_a, **_k: {"value": [thread]}))
    monkeypatch.setattr(forge, "_pr", lambda *_a, **_k: {"pullRequestId": 7})
    monkeypatch.setattr(forge, "_repo_of", lambda _pr: "shop")
    monkeypatch.setattr(forge, "_me", lambda _client: "me")

    assert [c.thread for c in forge.review_comments(pr="7")] == ["41"]


# ═══ the passes: the real machine, a real repository, the project's gate ═══════════════════════

class _Agent:
    """The model, faked: it keeps the brief and does what both threads and the log ask."""

    def __init__(self):
        self.briefs: list[str] = []

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.briefs.append(failure_log)
        (workspace.path / "app.py").write_text("def add(left, right):\n    return left + right\n")
        return AgentRunResult(ok=True, summary="fixed", cost_usd=0.01, actions=[])


@pytest.fixture
def open_pr(monkeypatch, tmp_path, git_bed):
    """A pull request opened before this change: its branch is on a real origin, its threads are on
    the forge. `open_pr(forge)` wires the worker to both and returns `(agent, the pushed head)`."""
    repo = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "bed")

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                              check=True).stdout.strip()

    git("checkout", "-q", "-b", "beeverforge/12")
    (repo / "app.py").write_text("def add(a, b):\n    return a - b\n")
    git("add", "-A")
    git("commit", "-q", "-m", "the change under review")
    git("push", "-q", "-u", "origin", "beeverforge/12")
    git("checkout", "-q", "main")
    git("branch", "-q", "-D", "beeverforge/12")

    def pushed() -> str:
        git("fetch", "-q", "origin")
        return git("show", "origin/beeverforge/12:app.py")

    def wire(forge):
        agent = _Agent()
        manifest = Manifest.model_validate(yaml.safe_load(f'validate:\n  test: "{GATE}"\n'))
        machine = _runner(repo, FakeTracker(_sizing_ticket_id("12")), manifest, tmp_path,
                          agent=agent, forge=FakeForge())
        project = SimpleNamespace(name="p", forge=None, tracker=SimpleNamespace(repo="acme/shop"))
        monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
        monkeypatch.setattr(acts, "_forge_for", lambda _p: forge)
        monkeypatch.setattr(acts, "_ref_repo", lambda _p, _i: ("acme/shop", ""))
        monkeypatch.setattr(acts, "_runner_view", lambda _p, _i: (project, ""))
        monkeypatch.setattr(acts, "_resolved_image", lambda _p, sandbox: "")
        monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))
        monkeypatch.setattr(acts, "build_runner", lambda *a, **kw: machine)
        monkeypatch.setattr(acts, "_nothing_to_repair", lambda _p, _i: (None, LOG))
        monkeypatch.setattr(acts, "_rerun_what_the_change_does_not_touch", lambda *_a: None)
        return agent, pushed
    return wire


ADJUST = AdjustInput(project="p", issue="12", pr_url=PR, attempt=1, instruction="round to cents")


def _adjust():
    return acts._run_adjust(ADJUST)


def _repair():
    return acts._run_ci_repair(CiRepairInput(project="p", issue="12", pr_url=PR))


@pytest.mark.parametrize("run, own", [(_adjust, "round to cents"), (_repair, LOG)])
@pytest.mark.parametrize("kind", FORGES)
def test_a_pass_on_an_open_pull_request_gets_its_threads_beside_its_own_words(
        open_pr, kind, run, own):
    agent, pushed = open_pr(kind(*_threads()))

    result = run()

    assert result.state is JobState.PR_OPEN, result.note
    (brief,) = agent.briefs
    assert own in brief and threads.INSTRUCTION.strip() in brief
    assert "Thread BOT1" in brief and "Thread ANA1" in brief
    assert brief.index(threads.INSTRUCTION.strip()) < brief.index(own) < brief.index("Thread BOT1")
    assert "return left + right" in pushed()


@pytest.mark.parametrize("run, own", [(_adjust, "round to cents"), (_repair, LOG)])
def test_a_pass_whose_threads_could_not_be_read_still_runs(open_pr, run, own):
    forge = ForgeWithThreads(*_threads())
    forge.broken.add("list")
    agent, pushed = open_pr(forge)

    assert run().state is JobState.PR_OPEN
    (brief,) = agent.briefs
    assert own in brief and "could not be read" in brief
    assert threads.INSTRUCTION.strip() not in brief
    assert "return left + right" in pushed()


def test_the_address_pass_carries_the_threads_once(open_pr):
    forge = ForgeWithThreads(*_threads())
    forge.review_pr = lambda **_kw: None
    agent, _pushed = open_pr(forge)

    acts._run_adjust(AdjustInput(project="p", issue="12", pr_url=PR, attempt=1,
                                 source=REVIEW_THREAD, by="ana"))

    (brief,) = agent.briefs
    assert brief.count("`add` subtracts") == 1 and "in thread BOT1" in brief


def test_the_instruction_and_the_threads_fit_one_environment_variable(monkeypatch):
    forge = ForgeWithThreads(*(Thread(f"T{n}", [("ana", "x" * 2900)]) for n in range(9)))
    given: list[str] = []
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: "p"))
    monkeypatch.setattr(acts, "_forge_for", lambda _p: forge)
    monkeypatch.setattr(acts, "_run_ci_repair",
                        lambda inp, run_id=None, ci_log=None, **_kw: given.append(ci_log))

    acts._run_adjust(ADJUST.model_copy(update={"instruction": "y" * 2000}))

    assert len(given[0]) < threads.MAX_CHARS + 500, len(given[0])


def test_a_remote_box_puts_the_threads_beside_its_own_log(in_the_box, tmp_path):  # noqa: F811
    forge = ForgeWithThreads(*_threads())
    forge.checks_are_typed = True
    forge.pr_checks = lambda *, pr: [
        {"name": "build", "bucket": "fail", "blocking": True, "kind": "code"}]
    forge.failed_ci_logs = lambda *, pr: LOG
    ran = in_the_box(forge, env={"BEEVERFORGE_PR": PR})

    boxed_job.run_ci_repair(CFG, workdir=tmp_path, token=None)

    assert ran[0]["log"].startswith(LOG) and "Thread ANA1" in ran[0]["log"]
