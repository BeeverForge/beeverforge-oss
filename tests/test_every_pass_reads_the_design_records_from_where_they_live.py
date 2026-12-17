"""Every pass that builds a context reads the design records from where they live.

WHAT HAPPENED. A product's design records had moved to its context repository. The run of a card was
lent them; the rehearsal that checked the card minutes before was not, and the log said so: "docs.
records says the design records are in the product's context repository, and this pass was not lent
them — the agent runs WITHOUT them". A card was judged ready by a reader that could not see the
decisions its builder must follow. The onboarding's first round, `beeverforge explain`, the doctor
and the box proof built their contexts the same way.

THE RULE, for a product whose context repository keeps its design records — moved whole
(`docs.records: context`) or half-done (the folder is there and the code repository's manifest still
declares `docs/adr/**`):

  1. the rehearsal is handed what the run is: the records the card cites whole, the others named;
  2. the onboarding's first round lends its box the product's documents and hands its agent and its
     reviewer the records;
  3. `beeverforge explain`, the doctor and the box proof read them too, for a registered project;
  4. a new caller of a context builder that leaves the records out fails the guard at the end of
     this file.
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.agent.base import ticket_brief
from beeverforge.contracts import AgentRunResult, Manifest
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.runtime import product_material as pm
from beeverforge.runtime import rehearsal
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.a_product_with_its_context import a_code_repository, a_project
from tests.the_tree_read_once import parsed

git_bed = the_git_bed.git_bed

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "design_records"
CITED = "design-records/0002-prices-are-cached-for-a-minute.md"
FIRST = "design-records/0001-record-architecture-decisions.md"
THIRD = "design-records/0003-the-api-is-versioned.md"
CITED_TEXT = (FIXTURE / "context" / CITED).read_text()
WITHOUT = "the agent runs WITHOUT them"
#: the two states a product that keeps its records in its context repository is in
MOVED = {"records": "context"}
HALF_DONE = {"constraints": "docs/adr/**"}


@pytest.fixture
def context(git_bed, tmp_path, monkeypatch):
    repo = the_git_bed.a_served_tree(git_bed, FIXTURE / "context", tmp_path / "context")
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(repo))
    for name, value in {"BEEVERFORGE_LOG_DIR": "logs", "BEEVERFORGE_WORK_DIR": "work",
                        "BEEVERFORGE_REPO_CACHE": "cache",
                        "BEEVERFORGE_REGISTRY": "registry.yaml"}.items():
        monkeypatch.setenv(name, str(tmp_path / value))
    return repo


@pytest.fixture
def code(git_bed, tmp_path) -> Path:
    """A checkout of the code, holding a copy of one record that moved — the half-done state."""
    repo = a_code_repository(git_bed, tmp_path / "code")
    moved = repo / "docs" / "adr" / Path(CITED).name
    moved.parent.mkdir(parents=True, exist_ok=True)
    moved.write_text("# ADR-0002: the copy left behind in the code repository\n")
    return repo


def _card() -> Ticket:
    return Ticket(id="#41", title="Show the price history", repo="acme/shop",
                  objective="Show the price history, as ADR-0002 says.",
                  acceptance_criteria=[AcceptanceCriterion(text="The page shows a week.")])


def _project(where: Path):
    return a_project(where, docs_repo="acme/shop-context")


def _manifest(docs: dict) -> Manifest:
    return Manifest(validate={"test": "true"}, docs=docs)


# ── 1. the rehearsal ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("docs", [MOVED, HALF_DONE], ids=["moved", "half-done"])
def test_the_rehearsal_is_handed_the_records_the_run_is(context, code, tmp_path, monkeypatch,
                                                        caplog, docs):
    asked: list = []

    class _TechLead:
        def size(self, *, sandbox, workspace, context):
            asked.append(context)
            return AgentRunResult(ok=True, summary="{}")

    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead", lambda project: _TechLead())
    project, card = _project(code), _card()
    material = pm.lend(project, card, cache=RepoCache(root=tmp_path / "cache"), for_a_run=False)
    try:
        with caplog.at_level(logging.WARNING):
            rehearsal.ask(project, card, checkout=code, manifest=_manifest(docs),
                          material=material)
        [ctx] = asked
        brief = ticket_brief(ctx)
        root = str(material.host_dir)
    finally:
        pm.give_back(material)

    assert CITED_TEXT in brief, "the record the card cites is not whole in the rehearsal's brief"
    assert "the copy left behind" not in brief, "the moved record was read from the code"
    assert any(line.startswith(f"`{root}/{FIRST}`") for line in ctx.records_index)
    assert any(line.startswith(f"`{root}/{THIRD}`") for line in ctx.records_index)
    assert WITHOUT not in caplog.text


# ── 2. the onboarding's first round ────────────────────────────────────────────────────────────

class _Box:
    """The first round's box, as far as the probes ask it: where it opens what it is lent."""

    def __init__(self, at: str | None, opens: bool = True):
        self.at, self.opens, self.lent = at, opens, []

    def lend_read_only(self, host_dir):
        self.lent.append(Path(host_dir))
        return self.at

    def run(self, *, workspace, command, timeout):
        return (0, "x") if self.opens else (1, "Permission denied")


def _first_round(code, monkeypatch, box, docs=MOVED):
    from beeverforge.onboarding import firstrun as fr

    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.build_sandbox",
                        lambda *a, **k: box)
    monkeypatch.setattr("beeverforge.factory.resolve_box_image", lambda *a, **k: "python:3.12")
    monkeypatch.setattr("beeverforge.loader.load_manifest", lambda *a, **k: _manifest(docs))
    return fr, fr.probes_for(_project(code))


@pytest.mark.parametrize("docs", [MOVED, HALF_DONE], ids=["moved", "half-done"])
def test_the_first_round_lends_its_box_the_products_records(context, code, monkeypatch, caplog,
                                                            docs):
    box = _Box("/beeverforge-product")
    _fr, probes = _first_round(code, monkeypatch, box, docs)
    workspace = SimpleNamespace(host_path=None)

    with caplog.at_level(logging.WARNING):
        probes.build_box()
        ctx = probes.context(_card(), workspace)
        records = probes.records(_card())
    [lent] = box.lent
    assert lent.is_dir()
    probes.give_back()

    assert CITED_TEXT in ticket_brief(ctx)
    assert f"`/beeverforge-product/{FIRST}`" in "\n".join(ctx.records_index)
    assert ctx.product is not None and ctx.product.root == "/beeverforge-product"
    assert [r.path for r in records.cited] == [CITED], "the round's reviewer is not handed them"
    assert WITHOUT not in caplog.text
    assert not lent.exists(), "what the round was lent was not given back"


@pytest.mark.parametrize("box", [_Box(None), _Box("/beeverforge-product", opens=False)],
                         ids=["cannot-lend", "cannot-open"])
def test_a_first_round_whose_box_cannot_open_them_names_no_path_there(context, code, monkeypatch,
                                                                      box):
    """UNREADABLE IS SAID, never a path the agent cannot open."""
    _fr, probes = _first_round(code, monkeypatch, box)

    probes.build_box()
    ctx = probes.context(_card(), SimpleNamespace(host_path=None))
    probes.give_back()

    assert ctx.records_index == [] and probes.records(_card()) is None
    assert ctx.product is not None and ctx.product.unread and not ctx.product.root


def test_the_first_rounds_reviewer_is_handed_the_records(context, code, monkeypatch):
    """THROUGH THE ROUND ITSELF: its review stage hands `records_for` what its box was lent."""
    from dataclasses import replace

    from tests.test_onboarding_firstrun import APPROVED, FakeAgent, FakeBox, FakeReviewer

    class _RoundBox(FakeBox):
        def lend_read_only(self, host_dir):
            return "/beeverforge-product"

    reviewer, agent = FakeReviewer(), FakeAgent()
    fr, probes = _first_round(code, monkeypatch, _RoundBox())
    given: list[bool] = []
    back = probes.give_back
    probes = replace(probes, box_ready=lambda: (True, "proven", ""),
                     sandbox_kind=lambda: "container", gates_already_proven=lambda: True,
                     executor=lambda: agent, reviewer=lambda: reviewer,
                     past_runs=lambda: [], turn_cap_enforced=lambda: True,
                     route_env_names=lambda: (),
                     give_back=lambda: (given.append(True), back())[1])

    run = fr.rehearse(probes, consent=APPROVED)

    assert run.verdict != "", run.render()
    assert reviewer.calls == 1, "\n".join(run.render())
    named = "\n".join(reviewer.last_input.constraints)
    assert f"/beeverforge-product/{FIRST}" in named and "design records" in named
    assert given == [True], "the round did not give back what it was lent"


# ── 3. explain, the doctor and the box proof ───────────────────────────────────────────────────

def _registered(code: Path, docs: str):
    """A registered project whose checkout is `code`, its manifest declaring `docs`."""
    from beeverforge import namespace
    from beeverforge.registry import ProjectRegistry

    (code / namespace.DIR).mkdir(exist_ok=True)
    (code / namespace.MANIFEST).write_text(
        f"version: 1\nbase_branch: main\nvalidate:\n  test: 'true'\ndocs:\n  {docs}\n")
    ProjectRegistry().add(_project(code))


@pytest.mark.parametrize("docs", ["records: context", "constraints: docs/adr/**"],
                         ids=["moved", "half-done"])
def test_explain_names_the_records_a_run_of_a_registered_project_is_handed(context, code, docs):
    from beeverforge.orchestrator.explain import explain

    _registered(code, docs)
    for language in ("en", "pt-BR"):
        said = explain(str(code), language=language)
        for record in (FIRST, CITED, THIRD):
            assert f"acme/shop-context/{record}" in said, (language, said)
        assert WITHOUT not in said


def test_explain_of_a_checkout_nobody_registered_says_where_the_records_are(context, code):
    """NOT SAID AS WHAT THE JOB'S LOG SAYS ON EVERY PASS: a job of the project is lent them."""
    from beeverforge import namespace
    from beeverforge.orchestrator.explain import explain

    (code / namespace.DIR).mkdir(exist_ok=True)
    (code / namespace.MANIFEST).write_text(
        "version: 1\nvalidate:\n  test: 'true'\ndocs:\n  records: context\n")

    said = explain(str(code), language="en")

    assert "docs.records" in said and "no registered project" in said
    assert WITHOUT not in said


def _doctors(project, code, monkeypatch, tmp_path):
    from beeverforge import doctor

    return doctor.probes_for(project).inlined_documents()


def _box_proves(project, code, monkeypatch, tmp_path):
    from beeverforge import box_prove

    class _Box:
        def prepare(self, **_kw):
            return SimpleNamespace(path=str(code))

        def cleanup(self, **_kw):
            pass

    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.installed_box_traits",
                        lambda _kind: SimpleNamespace(honours_image=True))
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.build_sandbox",
                        lambda *_a, **_kw: _Box())
    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path / "proofs")  # its lock, never /var/lib
    with box_prove.box_probes(project, "img", repo_path=code, manifest=_manifest(HALF_DONE),
                              key="shop", sandbox="container") as probes:
        return probes.inlined_documents()


@pytest.mark.parametrize("measured_by", [_doctors, _box_proves], ids=["doctor", "box-prove"])
def test_the_documents_are_measured_with_the_records_where_they_live(
        context, code, tmp_path, monkeypatch, caplog, measured_by):
    """THE HALF-DONE STATE: the copy of a moved record left in the code repository is in no pass,
    so it is not in the measure; and every measure reads the records the run would be lent."""
    from beeverforge.orchestrator import context as ctx

    _registered(code, "constraints: docs/adr/**")
    seen: list = []
    real = ctx.build_context

    def spy(*args, **kwargs):
        seen.append(kwargs.get("records"))
        return real(*args, **kwargs)

    monkeypatch.setattr(ctx, "build_context", spy)

    per_role, _note, _fit = measured_by(_project(code), code, monkeypatch, tmp_path)

    assert per_role["docs.constraints"] == 0, "the copy left behind was counted as inlined"
    assert len(seen) == 2 and all(r is not None for r in seen), seen
    assert {r.path for r in seen[0].others} == {FIRST, CITED, THIRD} and not seen[0].cited


def test_a_project_with_no_context_repository_reads_no_records_and_asks_nobody(code, tmp_path,
                                                                               monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("a repository was read for a project that names none")

    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for", refuse)

    assert pm.records_at_rest(a_project(code, docs_repo="")) is None


def test_a_context_repository_that_cannot_be_read_is_said_and_lends_no_records(code, tmp_path,
                                                                               monkeypatch, caplog):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo_name="", *, token=None: str(tmp_path / "nowhere"))

    with caplog.at_level(logging.WARNING):
        assert pm.records_at_rest(_project(code)) is None

    assert "BEEVERFORGE_PRODUCT_MATERIAL_UNREAD" in caplog.text


# ── 4. the guard ───────────────────────────────────────────────────────────────────────────────

PACKAGE = Path(__file__).resolve().parent.parent / "beeverforge"
#: WHAT BUILDS OR MEASURES A PASS'S CONTEXT FROM A MANIFEST, each reading `docs.constraints`: every
#: call of one says where the records are, or it reads the code repository's alone.
BUILDERS = frozenset({"build_context", "review_constraints", "records_for", "blank_card_fit",
                      "prompt_floor_bytes", "inlined_document_bytes"})


def _leaves_them_out(tree: ast.AST) -> list[int]:
    """The lines of `tree` that call a builder without `records=`, or with a literal None."""
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
        if name not in BUILDERS:
            continue
        given = next((k.value for k in node.keywords if k.arg == "records"), None)
        if given is None or (isinstance(given, ast.Constant) and given.value is None):
            lines.append(node.lineno)
    return lines


@pytest.mark.whole_tree
def test_no_caller_of_a_context_builder_leaves_the_records_out():
    calls, left_out = 0, []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = parsed(path)
        calls += sum(1 for n in ast.walk(tree) if isinstance(n, ast.Call) and (
            getattr(n.func, "id", "") or getattr(n.func, "attr", "")) in BUILDERS)
        left_out += [f"{path.relative_to(PACKAGE.parent)}:{n}" for n in _leaves_them_out(tree)]

    assert calls >= 12, f"the guard saw {calls} call(s): it is not reading the package"
    assert left_out == [], (
        "a pass builds its context without saying where the product's design records are — once "
        "they live in the context repository it runs without them. Pass `records=` "
        "(`product_material.lent_records` for a pass that was lent the product, "
        f"`product_material.records_at_rest` for one that runs no card): {left_out}")


@pytest.mark.parametrize("call, held", [
    ("build_context(m, p, t)", False), ("ctx.build_context(m, p, t, records=None)", False),
    ("records_for(m, p, ri)", False), ("build_context(m, p, t, records=lent)", True),
    ("other(m, p)", True)])
def test_the_guard_sees_a_caller_that_leaves_them_out(call, held):
    assert (_leaves_them_out(ast.parse(call)) == []) is held
