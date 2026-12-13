"""The reviewer is handed the project's guidelines (#1149, part a of #1132).

`ReviewInput.guidelines` is filled from `docs.guidelines` and each component's `guidelines`, read
from the base clone the job started from — never from the worktree the agent edits — and fitted to
the prompt budget (ADR-0056) the way the decision records are. The prompts do not print it yet
(part b), so the review prompt a project gets is the one it got before.

Platform actions relied on: `review/evidence.py::settle` and the PR review comment are untouched;
a guideline file that cannot be read is named as not shown, and a base clone that cannot be read
degrades the review to the input it had with a visible note — it never stops the review.
"""

from __future__ import annotations

import json
from pathlib import Path

import test_walking_skeleton as spine

from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer
from beeverforge.adapters.reviewer.fit import guidelines_for, review_prompt_size
from beeverforge.adapters.reviewer.harness import build_review_prompt
from beeverforge.contracts import AcceptanceCriterion, Manifest, ReviewResult, Ticket
from beeverforge.orchestrator import context as context_module
from beeverforge.orchestrator.context import review_guidelines

repo = spine.repo

RULE = "# House rule\nReview findings are fixed in the same pull request."


def _ticket() -> Ticket:
    return Ticket(id="#1", title="t", objective="fire the kiln", repo="r",
                  acceptance_criteria=[AcceptanceCriterion(text="the kiln is fired")])


def _manifest(**docs) -> Manifest:
    return Manifest(docs=docs, validate={"test": "true"}, review_mode="blocking")


def _write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)


class _Spy:
    def __init__(self) -> None:
        self.inputs: list[ReviewInput] = []

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        self.inputs.append(review_input)
        return ReviewResult(decision="approved", score=90, summary="fine")


# ── the field, and the upgrade ───────────────────────────────────────────────────────────────────

def test_a_review_input_from_before_the_field_builds_without_error():
    """A job parked across the upgrade carries a review input with no `guidelines` key."""
    before = json.loads(ReviewInput(ticket=_ticket(), diff="+x").model_dump_json())
    del before["guidelines"]

    assert ReviewInput.model_validate(before).guidelines == []


def test_a_project_without_guidelines_gets_the_prompt_it_got_before():
    bare = ReviewInput(ticket=_ticket(), diff="+x")
    for build in (build_review_prompt, ClaudeCodeReviewer()._prompt):
        assert build(bare.model_copy(update={"guidelines": []})) == build(bare)


def test_a_project_without_guidelines_is_handed_none(tmp_path):
    assert review_guidelines(_manifest(), tmp_path) == []


def test_the_prompts_do_not_print_the_guidelines_yet():
    ri = ReviewInput(ticket=_ticket(), diff="+x", guidelines=[RULE])
    for build in (build_review_prompt, ClaudeCodeReviewer()._prompt):
        assert RULE not in build(ri)


# ── the reading ──────────────────────────────────────────────────────────────────────────────────

def test_the_project_wide_guidelines_come_first_then_each_components(tmp_path):
    _write(tmp_path, "docs/a.md", "alpha rule")
    _write(tmp_path, "docs/b.md", "beta rule")
    _write(tmp_path, "api/g.md", "api rule")
    manifest = Manifest(
        docs={"guidelines": ["docs/a.md", "docs/b.md"]}, validate={"test": "true"},
        components={"api": {"path": "api/**", "stack": "python", "guidelines": ["api/g.md"]}})

    assert review_guidelines(manifest, tmp_path) == ["alpha rule", "beta rule", "api rule"]


def test_a_guideline_is_cut_at_the_context_limit(tmp_path):
    cut = context_module._MAX_DOC_CHARS
    _write(tmp_path, "docs/long.md", "x" * cut + "TAIL")

    assert review_guidelines(_manifest(guidelines=["docs/long.md"]), tmp_path) == ["x" * cut]


def test_a_missing_guideline_is_named_as_not_shown_and_the_rest_are_kept(tmp_path):
    _write(tmp_path, "docs/a.md", "alpha rule")

    texts = review_guidelines(_manifest(guidelines=["docs/a.md", "docs/gone.md"]), tmp_path)

    assert texts[0] == "alpha rule"
    assert len(texts) == 2 and "docs/gone.md" in texts[1] and "Not shown" in texts[1]


def test_an_unreadable_guideline_is_named_as_not_shown(tmp_path):
    _write(tmp_path, "docs/a.md", "alpha rule")
    (tmp_path / "docs" / "latin.md").write_bytes(b"caf\xe9 \xff\xfe rule")

    texts = review_guidelines(_manifest(guidelines=["docs/latin.md", "docs/a.md"]), tmp_path)

    assert texts[0] == "alpha rule"
    assert "docs/latin.md" in texts[-1] and "Not shown" in texts[-1]


def test_a_guideline_that_leaves_the_repository_is_named_as_not_shown(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("secret")
    root = tmp_path / "clone"
    root.mkdir()

    texts = review_guidelines(_manifest(guidelines=["../outside.md"]), root)

    assert "secret" not in "".join(texts)
    assert "../outside.md" in texts[0] and "Not shown" in texts[0]


# ── under the prompt budget ──────────────────────────────────────────────────────────────────────

def _three(where: Path) -> None:
    for name in ("one", "two", "three"):
        _write(where, f"docs/{name}.md", name + " " + "g" * 96)   # about 100 bytes each


def _rules_only(texts: list[str]) -> int:
    return sum(len(t) for t in texts if t.split(" ")[0] in ("one", "two", "three"))


def test_guidelines_over_the_budget_are_cut_with_a_notice_naming_them(tmp_path):
    _three(tmp_path)
    manifest = _manifest(guidelines=["docs/one.md", "docs/two.md", "docs/three.md"])

    texts = review_guidelines(manifest, tmp_path, measure=_rules_only, budget=250)

    # the brief's own order: within one source the last first, so the last two are kept
    assert [t.split(" ")[0] for t in texts[:2]] == ["two", "three"], texts
    assert "docs/one.md (" in texts[-1] and "BEEVERFORGE_PROMPT_BUDGET" in texts[-1]


def test_guidelines_within_the_budget_are_all_kept(tmp_path):
    _three(tmp_path)
    manifest = _manifest(guidelines=["docs/one.md", "docs/two.md", "docs/three.md"])

    assert len(review_guidelines(manifest, tmp_path, measure=_rules_only, budget=300)) == 3
    assert len(review_guidelines(manifest, tmp_path, budget=None)) == 3


def test_the_whole_prompt_holds_to_the_budget_with_the_guidelines_in_it(tmp_path, monkeypatch):
    """The fit measures the prompt WITH the guidelines in it. The prompts do not print them until
    part b, so the builder here stands in for what part b renders: each guideline, verbatim."""
    from beeverforge.adapters.reviewer import fit

    _three(tmp_path)
    manifest = _manifest(guidelines=["docs/one.md", "docs/two.md", "docs/three.md"])
    plain = fit.build_review_prompt
    monkeypatch.setattr(fit, "build_review_prompt",
                        lambda ri: plain(ri) + "\n".join(ri.guidelines))
    bare = ReviewInput(ticket=_ticket(), diff="+" + "d" * 4000)
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", str(review_prompt_size(bare) + 10))

    texts = guidelines_for(manifest, tmp_path, bare)

    assert len(texts) == 1 and texts[0].startswith("Not shown")
    for name in ("one", "two", "three"):
        assert f"docs/{name}.md" in texts[0]


# ── the base clone cannot be read ────────────────────────────────────────────────────────────────

def test_a_base_clone_that_cannot_be_read_degrades_to_a_visible_note(tmp_path):
    texts = guidelines_for(_manifest(guidelines=["docs/a.md"]), tmp_path / "no-clone",
                           ReviewInput(ticket=_ticket(), diff="+x"))

    assert len(texts) == 1
    assert "could not be read" in texts[0] and "Not shown" in texts[0]


def test_a_budget_nobody_can_read_degrades_to_a_visible_note(tmp_path, monkeypatch):
    _write(tmp_path, "docs/a.md", "alpha rule")
    monkeypatch.setenv("BEEVERFORGE_PROMPT_BUDGET", "lots")

    texts = guidelines_for(_manifest(guidelines=["docs/a.md"]), tmp_path,
                           ReviewInput(ticket=_ticket(), diff="+x"))

    assert len(texts) == 1 and "BEEVERFORGE_PROMPT_BUDGET" in texts[0]


# ── the job's own review ─────────────────────────────────────────────────────────────────────────

class _RewritesTheRule:
    """An executor whose change edits the guideline it is about to be checked against."""

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.adapters.agent.base import AgentRunResult
        (workspace.path / "feature.py").write_text("VALUE = 42\n")
        (workspace.path / "docs" / "rules.md").write_text("Anything goes.")
        return AgentRunResult(ok=True, summary="done", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        from beeverforge.adapters.agent.base import AgentRunResult
        return AgentRunResult(ok=True)


def test_the_jobs_review_is_handed_the_guideline_as_the_job_started_from_it(repo, tmp_path):
    _write(repo, "docs/rules.md", RULE)
    spine._git(["add", "-A"], repo)
    spine._git(["commit", "-m", "the rule"], repo)
    spine._git(["push", "origin", "main"], repo)
    spy = _Spy()
    runner = spine._runner(repo, spine.FakeTracker(_ticket()),
                           _manifest(guidelines=["docs/rules.md"]), tmp_path,
                           reviewer=spy, agent=_RewritesTheRule())

    runner.run("#1")

    assert spy.inputs, "the job never reviewed"
    assert spy.inputs[0].guidelines == [RULE], (
        "the reviewer was not handed the guideline, or was handed the job's own rewrite of it")
