"""#1146 — a size rule the project declares is binding on the sizer and the planner's split."""

from __future__ import annotations

import subprocess
from pathlib import Path

from beeverforge import namespace
from beeverforge.adapters.agent.base import AgentContext, ticket_brief
from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.contracts import AcceptanceCriterion, AgentRunResult, JobState, Manifest, Ticket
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


def test_a_rule_with_a_byte_order_mark_is_read_without_it(tmp_path):
    (tmp_path / "rule.md").write_bytes(("\ufeff" + RULE + "\n").encode("utf-8"))
    got = read_size_rule(_manifest(size_rule="rule.md", size_rule_max_lines=500), tmp_path)
    assert got.rule == SizeRule(RULE, 500) and got.problem == ""


def test_a_rule_that_cannot_be_read_says_so(tmp_path):
    (tmp_path / "empty.md").write_text("  \n")
    for named in ("missing.md", "../outside.md", "empty.md"):
        got = read_size_rule(_manifest(size_rule=named), tmp_path)
        assert got.rule is None and "docs.size_rule" in got.problem, named
    # no checkout at all is not an unreadable rule: the sizer still sizes (see the preflight test)
    assert read_size_rule(_manifest(size_rule="x.md"), None).problem == ""


# ---- the plan's estimate ------------------------------------------------------------------


def test_plan_over_rule_holds_only_a_stated_estimate_over_the_number():
    rule = SizeRule(RULE, 500)
    assert "620" in plan_over_rule("## Estimate\n- files: 4\n- lines: 620\n", rule)
    assert "1,200" not in plan_over_rule("## Estimate\n- lines: 1,200", rule)  # a number, parsed
    assert plan_over_rule("## Estimate\n- lines: 1,200", rule)
    assert plan_over_rule("## Estimate\n- lines: 500\n", rule) == ""
    assert plan_over_rule("## Estimate\n- files: 40\n", SizeRule(RULE, None)) == ""
    assert plan_over_rule("## Estimate\n- lines: 9000", SizeRule(RULE, None)) == ""
    assert plan_over_rule("## Estimate\n- lines: 9000", None) == ""


def test_lines_are_read_only_from_the_estimate_section():
    rule = SizeRule(RULE, 500)
    other_places = (
        "## Steps\n1. read the log that says\n- lines: 9000\n\n## Estimate\n- files: 3\n",
        "- lines: 9000\n## Estimate\n- lines: 40\n## Watch out\n- lines: 9000\n",
        "lines: 9000 in the existing module\n",
        "## Estimates of others\n- lines: 9000\n",  # a heading that only resembles it
    )
    for plan in other_places:
        # never read as an over-estimate: either within the rule, or "lines are missing"
        assert "9000" not in plan_over_rule(plan, rule), plan
    # the Estimate section, wherever it sits and however the heading is written
    assert "700" in plan_over_rule("## Steps\n- a\n### estimate\n- lines: 700\n## Watch out\n",
                                   rule)
    assert "700" in plan_over_rule("# Estimate #\n* **lines**: ~700", rule)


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


#: sha256 of `role_prompt("sizer")` as a project with no size rule reads it: the role's own text,
#: with no word about rules (#1146). Re-pinned when the sizer's own instructions change, last
#: for what the rehearsal may call missing (#1241): material, a dependency, a criterion nothing
#: can prove — and a detail the builder settles, which is a decision — and for the sizes and turns
#: the sizer now states (#508); and for a criterion the card's own "Out of scope" excludes (#965);
#: and for the repository what is needed lives in, when it is another one (#1609); and for the
#: card-writing rule, and the `how_to_build` a child may carry (BOSS-170).
_SIZER_BEFORE = "b2937abf52aaf7a92dd5e66b0b4d830ab65149dd6480a64c11c5123f01ddb4e1"


def test_the_sizer_prompt_is_byte_identical_with_no_rule():
    import hashlib

    plain = role_prompt("sizer")
    assert "<!--" not in plain
    assert hashlib.sha256(plain.encode()).hexdigest() == _SIZER_BEFORE
    assert role_prompt("sizer", size_rule=False) == plain


def test_under_a_rule_the_cohesion_only_wording_goes_with_the_prefer_fit_wording():
    bound = role_prompt("sizer", size_rule=True)
    assert "<!--" not in bound
    for gone in ("conceptual cohesion", "not by counting files", "not to tally files",
                 "cohesive, testable outcome", "one cohesive outcome", "is this INVEST?",
                 "regardless of how many files", "prefer `fit`", "File count is not a criterion",
                 "Do NOT split a single cohesive change"):
        assert gone not in bound, gone
    assert "size rule" in bound  # what stands in their place points at the rule
    assert "`split` when" in bound and "`fit` when" in bound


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

    def update_body(self, ref, body):
        """A card whose proof plan cannot be written does not start: this board takes it."""


class _Sizer:
    def __init__(self, verdict):
        self.verdict, self.prompts = verdict, []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult

        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=f"```json\n{self.verdict}\n```")


def _preflight(git_bed, tmp_path, monkeypatch, manifest_yaml, files, verdict,
               title="Add feature", native=False, checkout=None, manifest=None, raw="",
               gate=False):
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
                    acceptance_criteria=[AcceptanceCriterion(text="c")], raw=raw)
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
    # THE DOOR AS IT SHIPS (`ready.DEFAULT_DOOR`: a witness, which holds nothing new): these are
    # tests of the sizing, and their scripted sizer answers no plan — which a gate, the suite's own
    # default (`tests/conftest.py`), would hold the card for before its sizing is read. `gate`:
    # the test is about a card the pre-flight could not check, which only a gate says on the card
    from beeverforge.runtime import ready

    monkeypatch.setattr(ready, "DEFAULT_DOOR", ready.GATE if gate else ready.SHADOW)
    sizer = _Sizer(verdict)
    if native:
        # THE REAL CLAUDE CODE SIZER (`ClaudeCodeAdapter.size`), only its model call faked, as the
        # #82 test does: the prompt recorded is the one a deployment's sizer is handed
        from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

        monkeypatch.setattr(ClaudeCodeAdapter, "_invoke", lambda self, sandbox, workspace, prompt,
                            phase, **kw: sizer.ask(sandbox=sandbox, workspace=workspace,
                                                   prompt=prompt, phase=phase))
    else:
        monkeypatch.setitem(harnesses.HARNESSES, "claude_code", lambda **kw: sizer)
    if checkout is not None:  # the pass is handed a checkout that is not there (ADR-0013 D6)
        from beeverforge import loader
        from beeverforge.runtime.repo_cache import RepoCache

        monkeypatch.setattr(RepoCache, "sync", lambda self, *a, **kw: checkout)
        monkeypatch.setattr(loader, "load_manifest", lambda project, *a, **kw: manifest)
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


def test_the_real_claude_code_sizer_is_handed_the_rule_and_none_of_the_conflicting_wording(
        git_bed, tmp_path, monkeypatch):
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE, {"rule.md": RULE},
                               _SPLIT, native=True)
    assert got.verdict == "split" and got.degraded is None
    prompt = sizer.prompts[0]
    assert RULE in prompt and "More than 500" in prompt
    for gone in ("File count is not a criterion", "prefer `fit`", "regardless of how many files",
                 "never by counting files", "not by counting files", "conceptual cohesion"):
        assert gone not in prompt, gone
    # the rule is read before the project's guidelines, where the sizing sentence is appended
    assert prompt.index(RULE) < prompt.index("Judge size by the project's size rule above")
    assert prompt.index("Size rule") < prompt.index("Project guidelines")


def test_the_real_claude_code_sizer_keeps_the_built_in_wording_with_no_rule(
        git_bed, tmp_path, monkeypatch):
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _BASE, {}, '{"verdict": "fit"}',
                               native=True)
    assert got.verdict == "fit" and got.degraded is None
    prompt = sizer.prompts[0]
    assert "never by counting files" in prompt and "File count is not a criterion" in prompt
    assert "Size rule" not in prompt


def test_a_text_only_sizer_is_still_bound_by_the_rule(git_bed, tmp_path, monkeypatch):
    # ADR-0013 D6: `code_check: false` gives the sizer no checkout to explore and it judges from
    # the card's text. The rule is read from the synced checkout all the same, so it still binds.
    manifest = _WITH_RULE + "preflight:\n  enabled: true\n  code_check: false\n"
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, manifest, {"rule.md": RULE}, _SPLIT,
                               native=True)
    assert got.verdict == "split" and got.degraded is None
    prompt = sizer.prompts[0]
    assert RULE in prompt and "No code checkout was provided" in prompt
    assert "File count is not a criterion" not in prompt


def test_a_project_with_no_rule_is_sized_with_the_built_in_wording(
        git_bed, tmp_path, monkeypatch):
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _BASE, {}, '{"verdict": "fit"}')
    assert got.verdict == "fit" and got.degraded is None
    assert "File count is not a criterion" in sizer.prompts[0]
    assert "Size rule" not in sizer.prompts[0]


def test_an_unreadable_rule_degrades_to_fit_with_a_note_on_the_card(
        git_bed, tmp_path, monkeypatch):
    got, sizer, tracker = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE, {}, _SPLIT,
                                     gate=True)
    assert got.verdict == "fit" and got.degraded and "size rule" in got.degraded
    assert not sizer.prompts  # nothing was spent on a sizing that could not follow the rule
    assert tracker.comments  # visible: the card says it went unsized


def test_a_sizer_with_no_verdict_still_degrades_to_fit_under_a_rule(
        git_bed, tmp_path, monkeypatch):
    got, _, tracker = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE,
                                 {"rule.md": RULE}, "no json", gate=True)
    assert got.verdict == "fit" and got.degraded and tracker.comments


def test_a_split_child_is_still_fit_under_a_rule(git_bed, tmp_path, monkeypatch):
    # A child with no generation marker was made before generations were written: it counts as
    # spent (#1147), so it is never split again — even under a rule — and a resume re-splits
    # nothing. It is rehearsed once for its plan, as every card nobody wrote by contract is, and
    # the `split` the rehearsal answers is read as `fit`.
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE, {"rule.md": RULE},
                               _SPLIT, title="Part a [auto-split of #1]")
    assert got.verdict == "fit" and not got.children and len(sizer.prompts) == 1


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


# ---- where the job's repo is --------------------------------------------------------------


def test_plan_gate_reads_the_rule_where_the_jobs_repo_really_is(git_bed, tmp_path):
    # The job's own checkout on this machine is `host_path`, and the rule is read from the commit
    # it started from there (#5) — never from the working tree the agent edits; `repo_path` is the
    # shared base clone, which on a container or remote box holds nothing to read.
    from test_walking_skeleton import FakeTracker, _runner, _sizing_ticket

    from beeverforge.adapters.sandbox.base import Workspace

    host = _a_repo_with_the_rule(git_bed, tmp_path)
    base_commit = subprocess.run(["git", "-C", str(host), "rev-parse", "main"], check=True,
                                 capture_output=True, text=True).stdout.strip()
    ticket = _sizing_ticket()
    base_clone = tmp_path / "base-clone"
    base_clone.mkdir()
    runner = _runner(base_clone, FakeTracker(ticket),
                     _manifest(size_rule="rule.md", size_rule_max_lines=500), tmp_path)
    ws = Workspace(path=Path("/work"), host_path=host, branch="b", base_branch="main",
                   base_commit=base_commit)
    (host / "rule.md").unlink()  # the working tree no longer has the rule; the base commit does
    held = {}
    runner._hold = lambda t, owner, why, state, **kw: held.update(why=why) or "held"
    assert runner._plan_gate(ticket, "## Estimate\n- lines: 900\n", None, "b", ws=ws) == "held"
    assert "900" in held["why"]
    # with no host path the base clone is asked, and it carries no rule: nothing is held, and said
    said = []
    runner._emit = lambda t, kind, msg, **kw: said.append((kind, msg))
    none_here = Workspace(path=Path("/work"), branch="b", base_branch="main")
    assert runner._plan_gate(ticket, "## Estimate\n- lines: 900\n", None, "b", ws=none_here) is None
    assert said and "size rule not applied" in said[0][1]


# ---- who is told ---------------------------------------------------------------------------


def test_the_rule_reaches_the_planner_and_not_the_executor_or_a_repair(tmp_path):
    runner, ticket = _gate_runner(tmp_path, _manifest(size_rule="rule.md",
                                                      size_rule_max_lines=500))
    planner = runner._build_context(ticket, None, sizing=True)
    assert RULE in planner.size_rule and RULE in ticket_brief(planner)
    for context in (runner._build_context(ticket), runner._build_context(ticket, None)):
        assert context.size_rule == ""  # the executor's pass and every repair's
        assert RULE not in ticket_brief(context)


def _a_repo_with_the_rule(git_bed, tmp_path) -> Path:
    """A repository with a remote, from the bed, whose base branch carries the rule: a job reads it
    from the commit it starts from (#5), so a file nobody committed is no rule of the project."""
    repo = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "door")
    (repo / "rule.md").write_text(RULE)
    for args in (["add", "rule.md"], ["commit", "-q", "-m", "the rule"],
                 ["push", "-q", "origin", "main"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    return repo


def test_the_machine_hands_the_rule_to_the_planner_and_takes_it_back_for_the_executor(
        git_bed, tmp_path):
    from test_walking_skeleton import FakeAgent, FakeTracker, _runner, _sizing_ticket

    seen: dict[str, str] = {}

    class _Agent(FakeAgent):
        def plan(self, *, sandbox, workspace, context):
            seen["planner"] = context.size_rule
            return AgentRunResult(ok=True, summary="## Estimate\n- lines: 40\n")

        def execute(self, *, sandbox, workspace, context):
            seen["executor"] = context.size_rule
            return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    repo = _a_repo_with_the_rule(git_bed, tmp_path)
    manifest = Manifest(validate={"test": "true"}, planner_stage=True,
                        docs={"size_rule": "rule.md", "size_rule_max_lines": 500})
    runner = _runner(repo, FakeTracker(_sizing_ticket()), manifest, tmp_path, agent=_Agent())
    runner.run("#40")
    assert RULE in seen.get("planner", "") and seen.get("executor") == ""


# ---- what the person who runs it can see ---------------------------------------------------


def _checkout(tmp_path, docs: str, rule: str | None = RULE) -> Path:
    (tmp_path / namespace.DIR).mkdir()
    (tmp_path / namespace.MANIFEST).write_text("version: 1\n" + docs)
    if rule is not None:
        (tmp_path / "rule.md").write_text(rule)
    return tmp_path


def test_explain_says_the_rule_it_read_and_who_reads_it(tmp_path):
    from beeverforge.orchestrator import explain as ex

    out = ex.explain(str(_checkout(tmp_path,
                                   "docs:\n  size_rule: rule.md\n  size_rule_max_lines: 500\n")))
    line = next(row for row in out.splitlines() if "docs.size_rule" in row)
    assert "rule.md" in line and "binding" in line and "500" in line
    assert "sizer and the planner only" in line
    pt = ex.explain(str(tmp_path), language="pt-BR")
    assert "vinculante" in next(row for row in pt.splitlines() if "docs.size_rule" in row)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert "docs.size_rule" not in ex.explain(str(_checkout(plain, "")))


def test_explain_says_a_rule_it_could_not_read(tmp_path):
    from beeverforge.orchestrator import explain as ex

    out = ex.explain(str(_checkout(tmp_path, "docs:\n  size_rule: gone.md\n", rule=None)))
    line = next(row for row in out.splitlines() if "docs.size_rule" in row)
    assert "gone.md" in line and "could not be read" in line


def _doctor_probes(manifest, checkout):
    from beeverforge.doctor import Probes

    return Probes(
        docker_running=lambda: (True, ""), harness_on_path=lambda kind: True,
        manifest=lambda: manifest, forge_reachable=lambda: (True, ""), board_columns=lambda: [],
        pickup_column=lambda: "TO-DO", floor_enforced=lambda: False,
        harness_kind=lambda: "claude_code", product_link=lambda: None, merge_gates=lambda: [],
        checkout=lambda: checkout)


def test_the_doctor_checks_the_path_docs_size_rule_names(tmp_path):
    from beeverforge.doctor import _guidelines

    (tmp_path / "rule.md").write_text(RULE)
    (tmp_path / "empty.md").write_text("\n")
    good = _guidelines(_doctor_probes(_manifest(size_rule="rule.md"), tmp_path))
    assert good.ok
    for named in ("../outside.md", "missing.md", "empty.md"):
        bad = _guidelines(_doctor_probes(_manifest(size_rule=named), tmp_path))
        assert not bad.ok and "docs.size_rule" in bad.message, named
    # with no checkout at hand the text is read, and a path out of the repository is still named
    out = _guidelines(_doctor_probes(_manifest(size_rule="/etc/rule.md"), None))
    assert not out.ok and "docs.size_rule" in out.message
    assert _guidelines(_doctor_probes(_manifest(), tmp_path)).ok


# ---- review of #1146: a number without a rule, no checkout, a plan with no estimate -----------


def test_a_line_limit_without_a_rule_is_refused_by_the_manifest():
    import pytest

    with pytest.raises(ValueError) as err:
        _manifest(size_rule_max_lines=500)
    msg = str(err.value)
    assert "docs.size_rule_max_lines" in msg and "docs.size_rule" in msg and "name" in msg
    assert _manifest(size_rule="rule.md", size_rule_max_lines=500)  # with the rule it loads


def test_the_doctor_reports_a_line_limit_without_a_rule(tmp_path):
    from beeverforge.doctor import _manifest as doctor_manifest

    def load():
        return _manifest(size_rule_max_lines=500)

    probes = _doctor_probes(None, tmp_path)
    probes = type(probes)(**{**probes.__dict__, "manifest": load})
    got = doctor_manifest(probes)
    assert not got.ok and "docs.size_rule_max_lines" in got.message


def test_no_checkout_is_sized_from_the_text_with_the_number_the_manifest_carries():
    got = read_size_rule(_manifest(size_rule="rule.md", size_rule_max_lines=500), None)
    assert got.problem == "" and got.rule is not None and got.rule.max_lines == 500
    assert "rule.md" in got.rule.text and "500" in got.rule.text
    bare = read_size_rule(_manifest(size_rule="rule.md"), None)
    assert bare.problem == "" and bare.rule is not None and "rule.md" in bare.rule.text


def test_a_project_with_a_rule_and_no_checkout_is_still_sized_through_preflight(
        git_bed, tmp_path, monkeypatch):
    # The manifest is read, then the checkout is not there (the cache was lost under the pass):
    # ADR-0013 D6 — the card is sized from its text, never left unsized.
    gone = tmp_path / "no-such-checkout"
    manifest = _manifest(size_rule="rule.md", size_rule_max_lines=500)
    got, sizer, _ = _preflight(git_bed, tmp_path, monkeypatch, _WITH_RULE, {"rule.md": RULE},
                               _SPLIT, native=True, checkout=gone, manifest=manifest)
    assert got.verdict == "split" and got.degraded is None
    prompt = sizer.prompts[0]
    assert "rule.md" in prompt and "More than 500" in prompt
    assert "File count is not a criterion" not in prompt


def test_a_plan_under_a_rule_with_a_number_must_state_its_lines():
    rule = SizeRule(RULE, 500)
    said = plan_over_rule("## Estimate\n- files: 4\n- steps: 3\n", rule)
    assert "lines" in said and "missing" in said
    assert plan_over_rule("## Steps\n1. a\n", rule)  # no Estimate section at all
    assert plan_over_rule("## Estimate\n- lines: 40\n", rule) == ""
    assert plan_over_rule("## Estimate\n- steps: 3\n", SizeRule(RULE, None)) == ""


def test_plan_gate_holds_a_plan_that_states_no_lines_under_a_rule(tmp_path):
    runner, ticket = _gate_runner(tmp_path, _manifest(size_rule="rule.md",
                                                      size_rule_max_lines=500))
    out, held = _gate(runner, ticket, "## Estimate\n- files: 3\n- steps: 2\n")
    assert out == "held" and held["state"] is JobState.NEEDS_REFINEMENT
    assert "lines" in held["why"] and "missing" in held["why"]


def test_the_planner_estimate_template_has_a_lines_field():
    text = role_prompt("planner")
    estimate = text[text.index("## Estimate"):]
    assert "- lines:" in estimate.split("```")[0]
