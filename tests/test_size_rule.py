"""#1146 — a size rule the project declares is binding on the sizer and the planner's split."""

from __future__ import annotations

import subprocess

from beeverforge import namespace
from beeverforge.adapters.agent.base import AgentContext, ticket_brief
from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.contracts import AcceptanceCriterion, JobState, Manifest, Ticket
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.orchestrator.size_rule import (
    SizeRule,
    plan_over_rule,
    read_size_rule,
    rule_block,
)
from beeverforge.runtime.temporal import activities as acts
from tests import the_git_bed

git_bed = the_git_bed.git_bed
RULE = "One pull request is about 500 changed lines or fewer, split by behaviour."


def _manifest(**docs) -> Manifest:
    return Manifest(validate={"test": "true"}, docs=docs)


# ---- reading the rule ---------------------------------------------------------------------


def test_a_project_with_no_rule_reads_none(tmp_path):
    got = read_size_rule(_manifest(), tmp_path)
    assert got.rule is None and got.problem == ""


def test_a_declared_rule_is_read_with_its_number(tmp_path):
    (tmp_path / "rule.md").write_text(RULE + "\n")
    got = read_size_rule(_manifest(size_rule="rule.md", size_rule_max_lines=500), tmp_path)
    assert got.rule == SizeRule(RULE, 500) and got.problem == ""


def test_a_rule_that_cannot_be_read_says_so(tmp_path):
    (tmp_path / "empty.md").write_text("  \n")
    for named in ("missing.md", "../outside.md", "empty.md"):
        got = read_size_rule(_manifest(size_rule=named), tmp_path)
        assert got.rule is None and "docs.size_rule" in got.problem, named
    assert read_size_rule(_manifest(size_rule="x.md"), None).problem  # no checkout


# ---- the plan's estimate ------------------------------------------------------------------


def test_plan_over_rule_holds_only_a_stated_estimate_over_the_number():
    rule = SizeRule(RULE, 500)
    assert "620" in plan_over_rule("## Estimate\n- files: 4\n- lines: 620\n", rule)
    assert "1,200" not in plan_over_rule("- lines: 1,200", rule)  # parsed, reported as a number
    assert plan_over_rule("- lines: 1,200", rule)
    assert plan_over_rule("## Estimate\n- lines: 500\n", rule) == ""
    assert plan_over_rule("## Estimate\n- files: 40\n", rule) == ""  # none stated: not over
    assert plan_over_rule("- lines: 9000", SizeRule(RULE, None)) == ""
    assert plan_over_rule("- lines: 9000", None) == ""


# ---- what the sizer and planner read ------------------------------------------------------


def test_the_sizer_prompt_is_unchanged_without_a_rule_and_drops_the_conflict_with_one():
    plain = role_prompt("sizer")
    assert "no-size-rule" not in plain
    assert "File count is not a criterion" in plain and "prefer `fit`" in plain
    bound = role_prompt("sizer", size_rule=True)
    assert "no-size-rule" not in bound
    assert "File count is not a criterion" not in bound and "prefer `fit`" not in bound
    assert "regardless of how many files" not in bound
    assert "Small + Independent" in bound  # the INVEST test itself stays


def test_the_brief_puts_the_rule_before_the_project_guidelines():
    ctx = AgentContext(
        ticket=Ticket(id="#1", title="t", objective="o", repo="o/a"),
        size_rule=rule_block(SizeRule(RULE, 500)), guidelines=["INVEST: never by counting files"])
    brief = ticket_brief(ctx)
    assert RULE in brief
    assert brief.index(RULE) < brief.index("never by counting files")
    assert "more than 500" in brief.lower() or "More than 500" in brief
    plain = ticket_brief(AgentContext(ticket=ctx.ticket))
    assert "Size rule" not in plain


# ---- the pre-flight sizer -----------------------------------------------------------------


class _Tracker:
    def __init__(self, ticket):
        self._ticket, self.comments = ticket, []

    def get_ticket(self, ref):
        return self._ticket

    def comment(self, ref, body):
        self.comments.append((ref, body))


class _Sizer:
    def __init__(self, verdict):
        self.verdict, self.prompts = verdict, []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult

        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=f"```json\n{self.verdict}\n```")


def _preflight(git_bed, tmp_path, monkeypatch, manifest_yaml, files, verdict,
               title="Add feature"):
    from beeverforge.runtime.temporal.io import PreflightInput

    def git(*a):
        subprocess.run(["git", *a], cwd=origin, check=True, capture_output=True)

    origin = the_git_bed.a_card_repository(git_bed, tmp_path / "origin")
    (origin / namespace.DIR).mkdir()
    (origin / namespace.MANIFEST).write_text(manifest_yaml)
    for name, text in files.items():
        (origin / name).write_text(text)
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "rule")
    ticket = Ticket(id="#7", title=title, repo="o/app", objective="x",
                    acceptance_criteria=[AcceptanceCriterion(text="c")])
    tracker = _Tracker(ticket)
    monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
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
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    sizer = _Sizer(verdict)
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: sizer)
    return acts._do_preflight(PreflightInput(project="books", issue="7")), sizer, tracker


_SPLIT = ('{"verdict": "split", "reasons": "over the rule", "children": ['
          '{"title": "a", "objective": "o", "criteria": ["c"]},'
          '{"title": "b", "objective": "o2", "criteria": ["c2"]}]}')
_BASE = "version: 1\nbase_branch: main\n"
_WITH_RULE = _BASE + "docs:\n  size_rule: rule.md\n  size_rule_max_lines: 500\n"


def test_a_declared_rule_leads_the_sizer_prompt_and_replaces_the_built_in_wording(
        git_bed, tmp_path, monkeypatch):
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE, {"rule.md": RULE},
                               _SPLIT)
    assert got.verdict == "split" and got.degraded is None
    prompt = sizer.prompts[0]
    assert RULE in prompt
    assert "File count is not a criterion" not in prompt and "prefer `fit`" not in prompt
    assert prompt.index("Size rule") < prompt.index("# Ticket")


def test_a_project_with_no_rule_is_sized_with_the_built_in_wording(
        git_bed, tmp_path, monkeypatch):
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _BASE, {}, '{"verdict": "fit"}')
    assert got.verdict == "fit" and got.degraded is None
    assert "File count is not a criterion" in sizer.prompts[0]
    assert "Size rule" not in sizer.prompts[0]


def test_an_unreadable_rule_degrades_to_fit_with_a_note_on_the_card(
        git_bed, tmp_path, monkeypatch):
    got, sizer, tracker = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE, {}, _SPLIT)
    assert got.verdict == "fit" and got.degraded and "size rule" in got.degraded
    assert not sizer.prompts  # nothing was spent on a sizing that could not follow the rule
    assert tracker.comments  # visible: the card says it went unsized


def test_a_sizer_with_no_verdict_still_degrades_to_fit_under_a_rule(
        git_bed, tmp_path, monkeypatch):
    got, _, tracker = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE,
                                 {"rule.md": RULE}, "no json")
    assert got.verdict == "fit" and got.degraded and tracker.comments


def test_a_split_child_is_still_fit_under_a_rule(git_bed, tmp_path, monkeypatch):
    # Part b re-sizes children; until then the unconditional fit stays.
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE, {"rule.md": RULE},
                               _SPLIT, title="Part a [auto-split of #1]")
    assert got.verdict == "fit" and not sizer.prompts


# ---- the planner's gate -------------------------------------------------------------------


def _gate_runner(tmp_path, manifest):
    from test_walking_skeleton import FakeTracker, _runner, _sizing_ticket

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "rule.md").write_text(RULE)
    return _runner(repo, FakeTracker(_sizing_ticket()), manifest, tmp_path), _sizing_ticket()


def _gate(runner, ticket, plan):
    held = {}
    runner._hold = lambda t, owner, why, state, **kw: held.update(why=why, state=state) or "held"
    return runner._plan_gate(ticket, plan, None, "b"), held


def test_plan_gate_holds_a_plan_the_rule_says_is_too_large(tmp_path):
    runner, ticket = _gate_runner(tmp_path, _manifest(size_rule="rule.md",
                                                      size_rule_max_lines=500))
    out, held = _gate(runner, ticket, "## Estimate\n- files: 6\n- lines: 900\n")
    assert out == "held" and held["state"] is JobState.NEEDS_REFINEMENT
    assert "too large" in held["why"] and "900" in held["why"]
    assert _gate(runner, ticket, "## Estimate\n- lines: 400\n")[0] is None


def test_plan_gate_without_a_rule_ignores_a_stated_line_count(tmp_path):
    runner, ticket = _gate_runner(tmp_path, _manifest())
    assert _gate(runner, ticket, "## Estimate\n- lines: 90000\n")[0] is None


def test_plan_gate_with_an_unreadable_rule_lets_the_plan_run(tmp_path):
    runner, ticket = _gate_runner(tmp_path, _manifest(size_rule="gone.md", size_rule_max_lines=5))
    assert _gate(runner, ticket, "- lines: 900")[0] is None


def test_plan_gate_still_holds_the_planners_own_split_verdict(tmp_path):
    runner, ticket = _gate_runner(tmp_path, _manifest(size_rule="rule.md"))
    assert _gate(runner, ticket, "SPLIT NEEDED: too big\n- a")[0] == "held"


def test_build_context_carries_the_rule_into_every_brief(tmp_path):
    from beeverforge.orchestrator.context import build_context

    (tmp_path / "rule.md").write_text(RULE)
    ctx = build_context(_manifest(size_rule="rule.md", size_rule_max_lines=500), tmp_path,
                        Ticket(id="#1", title="t", objective="o", repo="o/a"))
    assert RULE in ctx.size_rule and "500" in ctx.size_rule
    none = build_context(_manifest(), tmp_path, ctx.ticket)
    assert none.size_rule == ""
