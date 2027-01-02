"""What the pull request is told a pass carries is in the prompt the agent reads, on every harness.

THE DEFECT. The comments of a pass were measured alone against the whole prompt budget, and nobody
counted the rest: three harnesses then cut their middle at 12,000 characters, the project's
documents were pushed out of the prompt, and a remote box would have been handed more than one
environment variable holds. The note on the pull request and the list of threads to answer had been
written by then.

Held on the FINAL prompt each adapter hands its box, through the real activity and the real machine.
"""
# ruff: noqa: F811 — `open_pr`, `git_bed` and `in_the_box` are fixtures, imported by name
from __future__ import annotations

import json
import re
import shlex
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent import base
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.agent.codex import CodexAdapter
from beeverforge.adapters.agent.kimi import KimiAdapter
from beeverforge.adapters.agent.opencode import OpenCodeAdapter
from beeverforge.adapters.forge.base import ReviewComment
from beeverforge.contracts import AgentRunResult, JobState, RunResult
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.review import threads
from beeverforge.runtime import boxed_job, start_scope
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import REVIEW_THREAD, AdjustInput, CiRepairInput
from beeverforge.util.room import size
from tests import a_product_with_its_context as the_product
from tests import test_a_pass_is_given_the_open_review_threads as bed
from tests.a_forge_with_threads import PR, ForgeWithThreads, Thread
from tests.test_a_long_comment_never_makes_a_prompt_undeliverable import _Box, _Staging
from tests.test_a_pass_is_given_the_open_review_threads import (  # noqa: F401
    git_bed,
    in_the_box,
    open_pr,
)

HARNESSES = {"claude": ClaudeCodeAdapter, "codex": CodexAdapter, "kimi": KimiAdapter,
             "opencode": OpenCodeAdapter}
BUDGET = 160_000
WORDS = {"plain": "fix it ", "quotes": "it's 'so' ", "chinese": "请修复这个购物车的总额计算"}


class _Agent:
    """A real adapter in front of a box that keeps what it is handed."""

    def __init__(self, adapter, box):
        self.adapter, self.box = adapter, box

    def repair(self, *, sandbox, workspace, context, failure_log, instruction=""):
        self.adapter.repair(sandbox=self.box, workspace=workspace, context=context,
                            failure_log=failure_log, instruction=instruction)
        (workspace.path / "app.py").write_text("def add(a, b):\n    return a + b\n")
        return AgentRunResult(ok=True, summary="fixed", cost_usd=0.01, actions=[])

    def prompt(self) -> str:
        """The one prompt the harness was handed: staged, or the argument of its command."""
        if getattr(self.box, "staged", None) and not isinstance(self.adapter, KimiAdapter):
            return self.box.staged[0]
        return max((a for c in self.box.commands for a in shlex.split(c)), key=len)


@pytest.fixture
def a_pass(open_pr, monkeypatch, tmp_path):
    """`a_pass(harness, box, forge, run)` runs one pass whose card's objective is 30,000 bytes, and
    answers the final prompt and what the pull request was told."""
    def go(harness, box, forge, run, *, objective=30_000, documents=0):
        said: list[str] = []
        forge.review_pr = lambda *, pr, event, body: said.append(body)
        agent = _Agent(HARNESSES[harness](), box)
        real, seen = bed._runner, {}

        def runner(repo, tracker, manifest, *a, **kw):
            seen["repo"], seen["tracker"] = repo, tracker
            named = [f"docs/rule{n}.md" for n in range(documents)]
            (repo / ".beeverforge").mkdir(exist_ok=True)
            (repo / "docs").mkdir(exist_ok=True)
            for n, one in enumerate(named):
                (repo / one).write_text(f"RULE {n} " + "r" * 7_900)
            (repo / ".beeverforge/project.yaml").write_text(json.dumps(
                {"validate": {"test": bed.GATE}, "docs": {"guidelines": named}}))
            manifest.docs.guidelines = named
            for git in ("add -A", "commit -q -m rules", "push -q origin main",
                        "checkout -q beeverforge/12", "merge -q main", "push -q origin HEAD",
                        "checkout -q main", "branch -q -D beeverforge/12") * bool(documents):
                subprocess.run(["git", *git.split()], cwd=repo, check=True, capture_output=True)
            return real(repo, tracker, manifest, *a, **kw)

        monkeypatch.setattr(bed, "_Agent", lambda: agent)
        monkeypatch.setattr(bed, "_runner", runner)
        open_pr(forge)
        ticket = seen["tracker"].get_ticket("12").model_copy(
            update={"objective": ("one word " * objective)[:objective]})
        seen["tracker"].get_ticket = lambda _ref: ticket
        monkeypatch.setattr(start_scope, "tracker_of", lambda _p: seen["tracker"])
        project = Project(name="p", repo_path=str(seen["repo"]),
                          tracker=ProviderRef(kind="github", repo="acme/shop"))
        monkeypatch.setattr(acts, "ProjectRegistry",
                            lambda: SimpleNamespace(get=lambda _n: project))
        result = run()
        assert result.state is JobState.PR_OPEN, result.note
        return agent.prompt(), "\n".join(said)
    return go


def _address():
    return acts._run_adjust(AdjustInput(project="p", issue="12", pr_url=PR, attempt=1,
                                        source=REVIEW_THREAD, by="ana"))


def _adjust():
    return acts._run_adjust(bed.ADJUST.model_copy(update={"instruction": "round it. " * 1_190}))


def _repair():
    return acts._run_ci_repair(CiRepairInput(project="p", issue="12", pr_url=PR))


def _threads(n: int, chars: int, words: str = "plain") -> ForgeWithThreads:
    """`n` open threads `T<n>.`, each one comment of `chars` characters with its own first and last
    word."""
    return ForgeWithThreads(*(
        Thread(f"T{i}.", [(f"rui{i}.", f"begin{i}. {(WORDS[words] * chars)[:chars]} end{i}.")])
        for i in range(n)))


@pytest.mark.parametrize("run", [_address, _adjust, _repair])
@pytest.mark.parametrize("harness", sorted(HARNESSES))
def test_comments_that_fit_reach_the_agent_whole(a_pass, monkeypatch, harness, run):
    log = "E   assert 1 == 2\n" * 1_100     # the log the forge hands on by default: 20,000
    monkeypatch.setattr(bed, "LOG", log)

    prompt, said = a_pass(harness, _Box(), _threads(5, 6_000), run)

    for i in range(5):
        assert f"begin{i}. " in prompt and f" end{i}." in prompt, f"{i} was cut"
    assert "the rest of this comment is on" not in prompt and threads.ANSWER_EACH.strip() in prompt
    if run is _address:
        assert "carries 5" in said and "not carried" not in said
        assert "this was cut here" not in prompt


@pytest.mark.parametrize("words, box", [("plain", _Staging), ("quotes", _Box), ("chinese", _Box)])
@pytest.mark.parametrize("harness", sorted(HARNESSES))
def test_what_is_listed_is_what_arrives_and_the_rest_is_counted(a_pass, harness, box, words):
    prompt, said = a_pass(harness, box(), _threads(60, 7_000, words), _address)

    listed = re.findall(r"^- rui(\d+)\. ", said, re.M)
    arrived = re.findall(r"\bbegin(\d+)\. ", prompt)
    assert listed == arrived and 3 <= len(listed) < 60
    assert f"{60 - len(listed)} more were not carried" in said and "this was cut here" not in prompt
    assert size(prompt) <= BUDGET
    assert size(prompt) > 90_000 or words == "quotes", "the room there is, is used"


def test_the_threads_left_out_are_not_given():
    carried = threads.brief_of(_threads(60, 7_000).review_comments(pr=PR))
    assert [t.id for t in carried.given] == [c.thread for c in carried.carried]
    assert carried.left_out == 60 - len(carried.given) > 0


@pytest.mark.parametrize("harness, run", [
    *((h, _address) for h in sorted(HARNESSES)), ("claude", _adjust), ("claude", _repair)])
def test_the_comments_take_what_the_documents_leave(a_pass, harness, run):
    """Nine guidelines fit beside the card: a flood of comments leaves none of them out."""
    prompt, said = a_pass(harness, _Staging(), _threads(60, 7_000), run, documents=9,
                          objective=10)

    assert [n for n in range(9) if f"RULE {n} " not in prompt] == []
    assert "not carried" in said or "more are open and did not fit here" in prompt
    assert size(prompt) <= BUDGET


def test_the_products_documents_are_counted_and_given_back(monkeypatch, tmp_path, git_bed):
    from beeverforge.runtime.pass_room import around_a_pass

    context = the_product.a_context_repository(git_bed, tmp_path / "context")
    code = the_product.a_code_repository(git_bed, tmp_path / "code")
    the_product.the_forge_serves(monkeypatch, context.path)
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    (code / ".beeverforge").mkdir()
    (code / ".beeverforge/project.yaml").write_text("validate: {test: 'true'}\n")
    card = the_product.Tracker(the_product.a_card(pin=context.pin))
    monkeypatch.setattr(start_scope, "tracker_of", lambda _p: card)

    lent = around_a_pass(the_product.a_project(code), "21")
    alone = around_a_pass(the_product.a_project(code, docs_repo=""), "21")

    assert lent.fixed - alone.fixed > size(the_product.REQUIREMENT_AT_THE_PIN)
    assert list((tmp_path / "work").iterdir()) == [], "what was lent is given back"


def test_a_remote_box_measures_its_own_log_and_threads(in_the_box, monkeypatch, tmp_path):
    forge = _threads(60, 7_000)
    forge.checks_are_typed = True
    forge.pr_checks = lambda *, pr: [
        {"name": "build", "bucket": "fail", "blocking": True, "kind": "code"}]
    forge.failed_ci_logs = lambda *, pr: bed.LOG
    ran = in_the_box(forge, env={"BEEVERFORGE_PR": PR})
    monkeypatch.setattr("beeverforge.runtime.pass_room.around_a_pass",
                        lambda _project, _card: base.Around(rest=90_000, fixed=90_000))

    boxed_job.run_ci_repair(bed.CFG, workdir=tmp_path, token=None)

    assert 20_000 < size(ran[0]["log"]) < base.ARGV_PROMPT_CEILING - 90_000


# ═══ a remote box: the words travel in one environment variable ═════════════════════════════════

@pytest.mark.parametrize("run", [_address, _adjust])
@pytest.mark.parametrize("forge", [
    _threads(60, 7_000), _threads(60, 7_000, "chinese"), ForgeWithThreads(*(
        Thread(f"PRRT_{n:024}", [("a", "x")], path="a.py") for n in range(4_000)))],
    ids=["plain", "chinese", "many short"])
def test_the_words_of_a_remote_pass_fit_the_variables_they_travel_in(monkeypatch, tmp_path, forge,
                                                                     run):
    launched: list[dict[str, str]] = []
    project = SimpleNamespace(name="p", forge=None, tracker=SimpleNamespace(
        repo="acme/shop", kind="github", options={}))
    forge.review_pr = lambda **_kw: None
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(acts, "_forge_for", lambda _p: forge)
    monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=True))
    monkeypatch.setattr(acts, "around_a_pass", lambda *_a: base.Around(), raising=False)
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **kw: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a: tmp_path / "events")
    monkeypatch.setattr(acts, "_remote_launch", lambda *_a, extra_env, **_kw: (
        launched.append(extra_env), RunResult(ticket_id="12", state=JobState.PR_OPEN))[1])

    run()

    (env,) = launched
    subprocess.run(["true"], env={"PATH": "/usr/bin:/bin", **env}, check=True)  # Linux's own answer
    assert size(env["BEEVERFORGE_ADJUST_TEXT"]) > 60_000
    assert json.loads(env["BEEVERFORGE_ADJUST_THREADS"])


# ═══ the room, and why something was left out ═══════════════════════════════════════════════════

@pytest.mark.parametrize("words", sorted(WORDS))
def test_the_threads_beside_a_log_take_bytes_with_headings_and_gaps_counted(monkeypatch, words):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "20000")
    for n, chars in ((40, 3_000), (900, 1)):
        carried = threads.beside("boom " * 500, lambda n=n, chars=chars: _threads(n, chars, words), PR)
        assert size(carried.words) <= 20_000, (n, size(carried.words))
        assert carried.carried and carried.left_out == n - len(carried.given) > 0


def test_documents_give_way_only_as_far_as_they_did():
    full = base.Around(rest=BUDGET, fixed=20_000)
    forge = _threads(60, 7_000)
    beside = threads.beside("boom", lambda: forge, PR, around=lambda: full)
    brief = threads.brief_of(forge.review_comments(pr=PR), around=lambda: full)
    assert 3_000 < size(beside.words) < 13_000 and 3_000 < size(brief.words) < 13_000
    # and a pass that is about comments is handed the first, whatever stands around it
    none = threads.brief_of(forge.review_comments(pr=PR),
                            around=lambda: base.Around(rest=BUDGET, fixed=BUDGET))
    assert len(none.carried) == 1 and "begin0. " in none.words


@pytest.mark.parametrize("n,body", [(1, "rename it"), (30, "b" * 100), (30, "请改" * 60),
                                    (5, "c" * 7_000), (1, "d\n" * 1_400)],
                         ids=["one short", "thirty short", "chinese", "long", "many lines"])
def test_what_the_ceilings_carried_is_carried_where_the_documents_fill_the_prompt(
        n, body, monkeypatch):
    """Their headings, authors, indents and ids are counted in the room kept for them."""
    forge = ForgeWithThreads(*(Thread(f"PRRT_{i}", [("ana", body)]) for i in range(n)))
    found = forge.review_comments(pr=PR)

    def both(around):
        return (threads.beside("boom", lambda: forge, PR, around=around),
                threads.brief_of(found, around=around))

    now = both(lambda: base.Around(rest=BUDGET, fixed=20_000))
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "off")
    for given, before in zip(now, both(base.Around), strict=True):
        assert given.full and not before.full and before.given
        assert given.given == before.given
        assert size(before.words) <= size(given.words) <= size(before.words) + 1_000


def test_the_note_says_what_left_them_out(monkeypatch):
    def note() -> str:
        return threads.what_was_carried(threads.brief_of([
            ReviewComment(author="ana", body="x" * 6_000)] * 40), by="ana", pass_number=1)

    assert "`BEEVERFORGE_PROMPT_BUDGET`" in note() and "at most 30" not in note()
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "off")
    assert ("37 more were not carried: one pass takes at most 30 comments and 12000 characters. "
            "Ask again after it.") in note()


def test_a_rest_that_cannot_be_measured_leaves_the_ceilings_of_before(monkeypatch, caplog):
    from beeverforge.runtime.pass_room import around_a_pass

    forge = _threads(5, 6_000)
    unread = threads.brief_of(forge.review_comments(pr=PR),
                              around=lambda: around_a_pass(object(), "12"))
    assert "BEEVERFORGE_ROOM_UNREAD" in caplog.text
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "off")
    assert unread == threads.brief_of(forge.review_comments(pr=PR))
    assert threads.beside("boom", lambda: forge, PR, whole=threads.MAX_CHARS, around=None).words


def test_with_no_budget_a_harness_shows_what_it_did(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "off")
    handed = threads.as_handed("x" * 20_000, human=True)
    assert type(handed) is str and len(base.failures_shown(handed)) <= base.FAILURES_MAX_CHARS
