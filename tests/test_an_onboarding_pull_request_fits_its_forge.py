"""An onboarding's pull requests fit the forge that limits a description, and what a person acts on
survives whatever is cut (#216).

Observed on Azure DevOps (4,000 UTF-16 units) onboarding a product of twenty repositories whose box
could not reach its package source: each description was the verdict and the failing command's output,
once per project of the solution, and ended in the forge's own cut. The questions only the team can
answer and "Correct anything wrong and merge" were not in the pull request that asked for the merge.

Real here: the repository, the clone, the push, the worktree box and the failing restore in it
(`dotnet` is a script on the PATH that prints what NuGet prints and exits 1, as no .NET SDK is
needed to fail a restore). The forge is faked, with Azure Repos' own limit, unit and last cut.
"""

from __future__ import annotations

import json
import os

import pytest
import test_onboard_proposes_a_measured_setup as measured
import test_the_backfill_reads_every_source as sources

from beeverforge import box_prove
from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.base import description_ceiling
from beeverforge.onboarding import onboard as ob
from beeverforge.onboarding.pr_body import CLOSING, context_body, source_body

LIMIT = AzureReposForge.description_limit
MEASURE = AzureReposForge.description_length
SOURCE = "https://pkgs.dev.azure.com/acme/_packaging/internal/nuget/v3/index.json"
PROJECTS = 30


class _Azure(measured._Forge):
    """Azure Repos' limit and its adapter's own last cut, on the forge the onboarding tests fake."""

    description_limit = LIMIT
    description_length = staticmethod(MEASURE)

    def open_pr(self, *, head, base, title, body, repo=""):
        return super().open_pr(head=head, base=base, title=title,
                               body=AzureReposForge._fit_description(body), repo=repo)


class _Unlimited(measured._Forge):
    """GitHub's answer: no declared limit."""


def _a_solution_that_cannot_restore(tmp_path, monkeypatch, forge):
    """A .NET repository whose restore fails on every project, onboarded on `forge`."""
    origin = measured._origin(tmp_path, "api")
    seed = tmp_path / "seed-api"
    (seed / "Acme.sln").write_text("Microsoft Visual Studio Solution File\n")
    (seed / "pyproject.toml").unlink()
    (seed / "azure-pipelines.yml").write_text(
        "trigger: [main]\nsteps:\n- script: dotnet restore Acme.sln\n"
        "- script: dotnet test Acme.sln\n")
    for args in (["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "x"],
                 ["push", "origin", "main"]):
        measured.subprocess.run(["git", *args], cwd=seed, check=True, capture_output=True)
    tools = tmp_path / "tools"
    tools.mkdir()
    dotnet = tools / "dotnet"
    dotnet.write_text(
        f"#!/bin/sh\ni=0\nwhile [ $i -lt {PROJECTS} ]; do i=$((i+1))\n"
        'echo "/workspace/src/Acme.Module$i/Acme.Module$i.csproj : error NU1301: Unable to load '
        f'the service index for source {SOURCE}. [/workspace/Acme.sln]"\ndone\n'
        "echo '    0 Warning(s)'\nexit 1\n")
    dotnet.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda *a, **kw: forge)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda view, repo, token=None: str(origin))
    return ob.onboard_source_repo(measured._project(), "acme/api", sandbox="worktree")


def test_a_failing_restore_leaves_the_questions_and_the_instruction_in_the_pull_request(
        tmp_path, monkeypatch):
    forge = _Azure()

    out = _a_solution_that_cannot_restore(tmp_path, monkeypatch, forge)

    assert out.proof == "failed", out
    assert MEASURE("\n".join(out.proof_failures)) > LIMIT, "the output no longer exceeds the limit"
    body = forge.opened[0]["body"]
    assert MEASURE(body) <= LIMIT and "cut to fit this forge" not in body, body
    assert out.questions and all(q[:79] in body for q in out.questions), body
    assert CLOSING in body
    assert body.index("**Box proof: FAILED**") < body.index(out.questions[0][:79]) \
        < body.index(CLOSING) < body.index("**What failed in the box:**"), body


def test_a_source_s_body_is_fitted_to_the_limit_its_forge_declares(tmp_path, monkeypatch):
    """The forge's own number, not Azure's: here the output in brief is still too much."""
    class _Small(measured._Forge):
        description_limit = 1500
        description_length = staticmethod(len)

    forge = _Small()

    _a_solution_that_cannot_restore(tmp_path, monkeypatch, forge)

    body = forge.opened[0]["body"]
    assert len(body) <= 1500 and CLOSING in body, (len(body), body)


def test_a_failing_command_is_said_by_its_first_failing_line_and_a_count(tmp_path, monkeypatch):
    """On a forge with no limit too: thirty copies of one error say no more than one and a count."""
    forge = _Unlimited()

    out = _a_solution_that_cannot_restore(tmp_path, monkeypatch, forge)

    body = forge.opened[0]["body"]
    assert "`dotnet restore Acme.sln` exited 1: the box could not read the feed https://" in body
    assert ". The first failure it printed: `/workspace/src/Acme.Module1/Acme.Module1.csproj : " \
           "error NU1301" in body, body
    assert f"({PROJECTS - 1} more lines say the same)" in body, body
    assert body.count("NU1301") == 1, body
    assert "/api/jobs/dsk/onboard/events" in body and "box prove dsk --repo acme/api" in body
    assert "\n".join(out.proof_failures).count("NU1301") > 10, "the journal lost the output"


# ── the order in which the parts give way ───────────────────────────────────────────────────────

def _outcome(**over) -> ob.RepoOutcome:
    given = dict(repo="acme/api", proof="failed", modules=12, records_in_context=True,
                 proof_failures=["raw"], proof_advisories=["raw"],
                 failures_in_brief=[f"failure {i} " + "x" * 190 for i in range(4)],
                 advisories_in_brief=[f"advisory {i} " + "y" * 190 for i in range(4)],
                 questions=[f"question {i} " + "z" * 190 for i in range(8)])
    return ob.RepoOutcome(**{**given, **over})


def _source(limit: int | None, **over) -> str:
    return source_body("acme/api", _outcome(**over), project="dsk", manifest_proposed=True,
                       sibling="https://forge/pr/7", ceiling=None if limit is None else (limit, len))


MAP, RECORDS = "The module map (12 modules)", "**Design records:**"


def test_the_parts_give_way_in_one_order_and_each_says_so():
    """What explains, then the evidence, then what a person must act on, which is shortened before
    any of it is left out."""
    whole = _source(None)
    assert MAP in whole and RECORDS in whole and whole.count("advisory ") >= 4

    def stands(body: str) -> tuple:
        return (MAP in body, RECORDS in body,
                sum(f"advisory {i} " in body for i in range(4)),
                sum(f"failure {i} " in body for i in range(4)),
                max(line.count("z") for line in body.splitlines()),
                sum(f"question {i} " in body for i in range(8)))

    seen = [stands(_source(limit)) for limit in range(len(whole), 1400, -40)]
    assert seen[0] == (True, True, 4, 4, 190, 8)
    for before, after in zip(seen, seen[1:], strict=False):
        assert after <= before, (before, after)   # tuples: an earlier part never comes back for a
        #                                           later one to be cut
        for i in range(1, 6):
            if after[i] < before[i]:
                assert not any(after[j] for j in range(i) if j != 4), (i, before, after)
    assert any(s[4] < 190 and s[5] == 8 for s in seen), "no question was shortened first"


@pytest.mark.parametrize("limit,said", [
    (4000, "advisory warnings fit this description; the rest: the onboarding's journal"),
    (3000, "failed checks fit this description; the rest: the onboarding's journal"),
    (2300, "A question that ends in … is cut to fit this description"),
])
def test_a_part_that_gave_way_says_how_much_is_shown_and_where_the_rest_is(limit, said):
    body = _source(limit)

    assert len(body) <= limit and said in body, body


def test_questions_over_the_limit_on_their_own_are_counted_and_the_instruction_stands():
    body = _source(2000, questions=[f"question {i} " + "z" * 60 for i in range(60)])

    assert len(body) <= 2000 and CLOSING in body and "https://forge/pr/7" in body
    assert "question 0 " in body and "of 60 questions fit this description" in body, body


def test_a_limit_is_counted_in_the_forge_s_own_unit():
    """A pictograph is two of Azure's units and one of Python's."""
    body = source_body("acme/api", _outcome(questions=["🟢" * 150 for _ in range(12)]),
                       project="dsk", manifest_proposed=True,
                       ceiling=description_ceiling(_Azure()))

    assert MEASURE(body) <= LIMIT and CLOSING in body


def test_a_body_too_long_with_everything_left_out_is_said_by_name(caplog):
    body = _source(300)

    assert CLOSING in body and "BEEVERFORGE_PR_BODY_OVER_LIMIT" in caplog.text


def test_the_job_s_pull_request_and_the_onboarding_s_are_fitted_by_the_same_function(monkeypatch):
    """The issue's own "not the fix" is a second composer: the limit is fitted to in one place."""
    from beeverforge.adapters.forge import base
    from beeverforge.onboarding import pr_body
    from beeverforge.orchestrator import machine

    assert pr_body.fitted is base.fitted and machine.fitted is base.fitted
    asked = []
    for module in (pr_body, machine):
        monkeypatch.setattr(module, "fitted", lambda compose, most, ceiling, *, what: (
            asked.append(what) or compose(*most)))

    source_body("acme/api", _outcome(), project="dsk", manifest_proposed=True, ceiling=(10, len))
    machine._fit_to_forge(["x"], machine._Account(quote=[], total=0), ["y"], (10, len))

    assert len(asked) == 2, asked


def test_a_failure_said_by_its_own_first_line_is_not_called_the_first_failing_one():
    body = source_body("acme/api", _outcome(failures_in_brief=["tools: git is missing"],
                                            proof="FAILED"),
                       project="dsk", manifest_proposed=True)

    assert "- tools: git is missing" in body and "Each is said in short: " in body, body
    assert "first failing line" not in body


# ── the context repository's ────────────────────────────────────────────────────────────────────

def _written(path):
    path.write_text("x")
    return path


def test_the_context_s_pull_request_keeps_what_is_still_to_commit(monkeypatch, sources_wired):
    """Twenty sources' backfill costs were over the limit on their own, and what the team still has
    to commit came after them."""
    forge = _Azure()
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda *a, **kw: forge)
    monkeypatch.setattr(ob, "_backfill", lambda project, docs, **_kw: (
        "; ".join(f"acme/repo{i}: " + "semantic (one agent pass) " * 10 for i in range(20)),
        [str(_written(docs / "new.md"))]))

    out = ob.onboard_product_context(sources._project(), sources=["acme/api", "acme/web"])

    body = forge.opened[0]["body"]
    assert out.todo and all(f"- still yours to commit: {t}" in body for t in out.todo), body
    assert MEASURE(body) <= LIMIT and "cut to fit this forge" not in body
    assert f"of {len(out.backfill)} characters on how the backfill ran" in body, body
    assert "/api/jobs/dsk/onboard/events" in body


@pytest.fixture
def sources_wired(tmp_path, monkeypatch):
    """The backfill's two sources and a context repository that has a first commit, so its
    declaration goes in a pull request."""
    origins = {"acme/api": sources._bare(tmp_path, "api", seed=sources.API),
               "acme/web": sources._bare(tmp_path, "web", seed=sources.WEB),
               "acme/dsk-context": sources._bare(tmp_path, "ctx", seed={"README.md": "# ctx\n"})}
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda view, repo, token=None: str(origins[repo]))
    return origins


def test_what_is_still_to_commit_gives_way_last_and_is_counted():
    out = ob.ContextOutcome(docs_repo="acme/ctx", backfill="b" * 500,
                            todo=[f"todo {i} " + "t" * 100 for i in range(20)])
    body = context_body(".beeverforge/product.yaml", out, project="dsk", ceiling=(1500, len))

    assert len(body) <= 1500 and "todo 0 " in body
    assert "of 20 things to commit fit this description" in body
    assert "b" * 500 in context_body(".beeverforge/product.yaml", out, project="dsk")


# ── where the rest is ───────────────────────────────────────────────────────────────────────────

def test_the_journal_holds_what_the_description_points_at(tmp_path, monkeypatch):
    """The description names the journal for what it leaves out, so the journal has it whole."""
    from beeverforge.paths import events_file

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    project = measured._project()
    monkeypatch.setattr(ob, "onboard_source_repo", lambda project, repo, **_kw: ob.RepoOutcome(
        repo=repo, ok=True, pr="https://forge/pr/1", proof="failed", questions=["which port?"],
        proof_failures=["setup: `x` exited 1\nline one\nline two"]))
    monkeypatch.setattr(ob, "onboard_product_context", lambda project, **_kw: ob.ContextOutcome(
        docs_repo="acme/ctx", ok=True, backfill="api: US$ 1.20", todo=["commit the line"]))
    monkeypatch.setattr(ob, "_a_context_repository_for", lambda project, *_a: (project, False, ""))

    ob.onboard_the_product(project, repos=["acme/api"], create_context=lambda _name: None)

    events = [json.loads(line) for line in events_file(project, ob.ONBOARDING).read_text()
              .splitlines()]
    by_step = {e["data"]["step"]: e for e in events if "step" in e["data"]}
    assert by_step["manifest"]["data"]["questions"] == ["which port?"]
    assert "line one\nline two" in by_step["proof"]["message"]
    assert by_step["context"]["data"]["backfill"] == "api: US$ 1.20"
    assert by_step["context"]["data"]["todo"] == ["commit the line"]


# ── what a failing command is said by ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("out,said", [
    ("Core: 0 Error(s)\nrestoring\nerror A\n", "The first failure it printed: `error A`"),
    ("FAILED tests/a.py::one\nFAILED tests/b.py::two\n",
     "`FAILED tests/a.py::one` (1 other line says a failure)"),
    ("checking\nbye\n", "The last line it printed: `bye`"),
    ("", "It printed nothing"),
    ("error: no `x` here\n", "`error: no 'x' here`"),
])
def test_a_finding_s_brief_reads_the_output(out, said):
    line = f"test: `make test` exited 2\n{box_prove._tail(out)}"

    brief = box_prove._in_brief(line, out)

    assert brief.startswith("test: `make test` exited 2. ") and said in brief, brief
    assert "\n" not in brief


def test_each_gate_that_failed_is_an_item_of_its_own():
    """Every failing gate is in ONE finding: as one item, a body with room for two of three would
    keep none of them."""
    finding = box_prove.Finding("validate", False, "raw", "fix them",
                                brief="test: `a` exited 1\nlint: `b` exited 1\ntypes: `c` exited 1")

    whole, brief = ob._both([("raw", ob._in_short(finding))])

    assert whole == ["raw"] and [b.split(":")[0] for b in brief] == ["test", "lint", "types"]


def test_the_first_failure_is_read_from_the_whole_output_not_from_its_kept_end():
    out = "error CS0246: the cause\n" + "\n".join(f"note {i}" for i in range(50))

    assert "error CS0246: the cause" in box_prove._in_brief("`x` exited 1\n" + box_prove._tail(out),
                                                           out)
