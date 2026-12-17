"""The breakdown sizes every card by the ADRs and declared gates of the repositories it files into
(#486).

WHAT HAPPENED. A requirement's breakdown filed one card asking, in one change, for a versioned
questionnaire configuration, the show/hide/mandatory conditions inside it and an administration
screen. The job failed the gates, two repair passes did not fix it, and the card parked. The
tech-lead's triage then said what the breakdown could have known before filing: the card was too
big for one change and conflicted with an ADR of the repository, which puts conditions in a
separate ruleset with its own dependency and a cross-evaluator test.

THE RULE THIS FILE HOLDS:
  1. the breakdown's prompt carries each source repository's ADRs (number, title, status, path)
     and the gates its `.beeverforge/project.yaml` declares, read by the platform from the
     checkout and handed to the role as facts;
  2. the prompt states the sizing rules: one card is one change that can pass every declared
     gate; split along the ADRs' boundaries; a new dependency that needs cross-language tests gets
     its own card; UI and backend are split when both are large;
  3. an unreadable ADR index or project.yaml never stops the breakdown: the prompt says it could
     not be read, and the cards are still filed.

The names this run adds are imported inside each test, so the file imports on the base.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests import test_every_source_is_mounted as _mounting
from tests.test_the_breakdown_asks_what_its_requirement_has import _Board, _front, _Tracker

ADR_PATH = "docs/adr/0007-conditions-in-a-ruleset.md"
ADR_TITLE = "Conditions live in a separate ruleset"
TWO_GATES = 'validate:\n  test: "make test"\n  lint: "ruff check ."\n'
FRONT = "Guardar o questionário versionado"


def _checkout(root, *, manifest: str | None = TWO_GATES):
    """A source repository on disk: one ADR, and the project.yaml the test gives it."""
    adr = root / ADR_PATH
    adr.parent.mkdir(parents=True)
    adr.write_text(f"# {ADR_TITLE}\n\nStatus: Accepted\n\nConditions are a ruleset.\n")
    if manifest is not None:
        (root / ".beeverforge").mkdir()
        (root / ".beeverforge" / "project.yaml").write_text(manifest)
    return root


class _Asked(Exception):
    pass


def _prompt_of(rules=None) -> str:
    from beeverforge.product.role import ProductRole

    def _ask(_sandbox, _workspace, prompt, _phase):
        raise _Asked(prompt)

    role = SimpleNamespace(_prompt=lambda instruction, body, schema="": f"{instruction}\n{body}",
                           _ask=_ask, records_rule="")
    requirement = SimpleNamespace(number=66, title="Questionário", path="0066.md", body="b")
    with pytest.raises(_Asked) as asked:
        ProductRole.issues_for(role, sandbox=None, workspace=None, requirement=requirement,
                               sources=["acme/app"], carrying=None, rules=rules)
    return str(asked.value)


@pytest.fixture
def breakdown(tmp_path, monkeypatch):
    """`file_issues` over one front, with "acme/app" as the product's one source, mounted at the
    checkout the test gives (or not mounted at all); what the role was handed is recorded."""
    from beeverforge.product import module as module_
    from tests.test_the_product_owner_opens_a_card_as_described import _module

    seen = SimpleNamespace(rules="never handed", sources_read=0)

    def run(checkout=None, *, missing=None, sources=("acme/app",), mounted=None,
            manifest_path=None):
        tracker = _Tracker()
        mod = _module(tmp_path, tracker)
        if manifest_path:   # the registry's row names where the project keeps its manifest
            mod.project = mod.project.model_copy(update={"manifest_path": manifest_path})
        board = _Board(tracker)
        requirement = SimpleNamespace(number=66, title="Questionário", body="b", asked_by="",
                                      path="0066.md", is_live=True, is_promise=True,
                                      came_from_the_code=False)

        def issues_for(*, sandbox, workspace, requirement, sources, carrying=None, rules=None):
            seen.rules = rules
            return SimpleNamespace(ok=True, issues=[_front(FRONT)])

        def workspace():
            mod._mounted_sources = dict(mounted or ({"acme/app": str(checkout)} if checkout
                                                    else {}))
            mod._missing_sources = dict(missing or {})
            return None, None

        def read_sources():
            seen.sources_read += 1
            return list(sources)

        monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=issues_for))
        monkeypatch.setattr(mod, "_workspace", workspace)
        monkeypatch.setattr(mod, "_sources", read_sources)
        monkeypatch.setattr(mod, "_source_repo", lambda: "acme/app")
        monkeypatch.setattr(mod, "_read_board", board.read)
        monkeypatch.setattr(mod, "context", lambda **k: SimpleNamespace(
            available=True, docs_path=str(tmp_path), link=SimpleNamespace(docs_repo="a/docs"),
            corpus=SimpleNamespace(by_number=lambda n: requirement), docs_commit="",
            requirements_dir="requirements"))
        monkeypatch.setattr(mod, "_open_delivery", lambda *a, **k: None)
        monkeypatch.setattr(mod, "_vetter", lambda req, tr: (lambda draft: (draft, "")))
        monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)

        results = mod.file_issues(requirement, actor="<@U1>", tracker=tracker, board=None)
        return SimpleNamespace(results=results, tracker=tracker)

    run.seen = seen
    return run


# ── 1. the ADRs and the declared gates are in the prompt ────────────────────────────────────────

def test_the_prompt_carries_each_adr_and_each_declared_gate(tmp_path):
    from beeverforge.product import sizing

    rules = [sizing.read_rules("acme/app", _checkout(tmp_path), "")]
    said = _prompt_of(rules)

    assert "## What each source repository decided and must pass" in said, said
    for fact in ("acme/app", "0007", ADR_TITLE, "Accepted", ADR_PATH,
                 "gate `test`: make test", "gate `lint`: ruff check ."):
        assert fact in said, (fact, said)


def test_the_breakdown_hands_the_role_the_adrs_and_gates_of_each_mounted_source(
        tmp_path, breakdown):
    checkout = _checkout(tmp_path / "app")
    got = breakdown(checkout)

    assert got.tracker.created == [FRONT]
    (rules,) = breakdown.seen.rules
    assert rules.repo == "acme/app" and not rules.adrs_unread and not rules.gates_unread, rules
    assert [(a.number, a.path) for a in rules.adrs] == [("0007", ADR_PATH)], rules.adrs
    commands = {g.command for g in rules.gates}
    assert {"make test", "ruff check ."} <= commands, commands


def test_a_component_s_gates_are_listed_after_the_repository_s(tmp_path):
    from beeverforge.product import sizing

    manifest = (TWO_GATES + "components:\n  web:\n    path: 'web/**'\n    stack: node\n"
                "    validate:\n      e2e: \"npm run e2e\"\n")
    rules = sizing.read_rules("acme/app", _checkout(tmp_path, manifest=manifest), "")

    assert ("web", "e2e", "npm run e2e") in {(g.component, g.name, g.command)
                                             for g in rules.gates}, rules.gates
    said = sizing.rules_section([rules])
    assert said.index("make test") < said.index("npm run e2e") and "web" in said, said


# ── 2. the sizing rules ─────────────────────────────────────────────────────────────────────────

def test_the_prompt_states_every_sizing_rule(tmp_path):
    """Each rule is pinned as the sentence the model reads, on the built prompt, so a reword that
    keeps a few words and weakens the instruction fails here."""
    from beeverforge.product import sizing

    every_rule = (
        "One card is one change that can pass every declared gate of the repository it lands in",
        "if one change could not pass them all, the card is too big",
        "Split along the ADRs' boundaries",
        "is split along that ADR's boundary rather than filed whole",
        "A new dependency that needs cross-language tests gets its own card.",
        "UI and backend are split when both are large.",
    )
    read = [sizing.read_rules("acme/app", _checkout(tmp_path), "")]
    for handed in (None, read):
        said = _prompt_of(handed)
        for rule in every_rule:
            assert rule in said, (handed, rule, said)
    assert "were not read for this breakdown" in _prompt_of(None)


# ── 3. what could not be read is said, and stops nothing ────────────────────────────────────────

def test_an_unreadable_project_yaml_is_said_and_the_breakdown_still_files(tmp_path, breakdown):
    from beeverforge.product import sizing

    checkout = _checkout(tmp_path / "app", manifest="validate: [unclosed\n")
    rules = sizing.read_rules("acme/app", checkout, "")

    assert rules.gates_unread and not rules.gates, rules
    assert [a.number for a in rules.adrs] == ["0007"], "the ADRs went with the gates"
    said = _prompt_of([rules])
    assert "the declared gates of acme/app could not be read" in said, said
    assert breakdown(checkout).tracker.created == [FRONT]
    (handed,) = breakdown.seen.rules
    assert handed.gates_unread, handed


def test_a_project_yaml_the_manifest_refuses_is_said_as_unread(tmp_path):
    from beeverforge.product import sizing

    rules = sizing.read_rules("acme/app", _checkout(tmp_path, manifest="nonsense_key: 1\n"), "")

    assert rules.gates_unread and not rules.no_manifest, rules
    assert "could not be read" in sizing.rules_section([rules])


def test_no_project_yaml_is_said_as_none_declared_not_as_unread(tmp_path):
    from beeverforge.product import sizing

    rules = sizing.read_rules("acme/app", _checkout(tmp_path, manifest=None), "")

    assert rules.no_manifest and not rules.gates_unread, rules
    said = sizing.rules_section([rules])
    assert "declares no .beeverforge/project.yaml" in said and "could not be read" not in said


def test_an_unreadable_adr_index_is_said_and_the_breakdown_still_files(
        tmp_path, breakdown, monkeypatch):
    from beeverforge.product import sizing

    def walk(*_a, **_k):
        raise PermissionError("permission denied")

    monkeypatch.setattr(sizing.os, "walk", walk)
    checkout = _checkout(tmp_path / "app")
    rules = sizing.read_rules("acme/app", checkout, "")

    assert rules.adrs_unread and not rules.adrs, rules
    assert {"make test", "ruff check ."} <= {g.command for g in rules.gates}, "gates went too"
    said = _prompt_of([rules])
    assert "the ADRs of acme/app could not be read" in said, said
    assert breakdown(checkout).tracker.created == [FRONT]
    (handed,) = breakdown.seen.rules
    assert handed.adrs_unread, handed


def test_one_adr_that_cannot_be_read_is_skipped_and_counted(tmp_path):
    from beeverforge.product import sizing

    checkout = _checkout(tmp_path)
    (checkout / "docs/adr/0008-binary.md").write_bytes(b"\xff\xfe\x00broken")
    rules = sizing.read_rules("acme/app", checkout, "")

    assert [a.number for a in rules.adrs] == ["0007"], rules.adrs
    assert "1 ADR file" in rules.adrs_unread, rules


def test_some_adrs_unread_is_said_apart_from_all_of_them_unread(tmp_path):
    """The review of PR #836: when one ADR file fails to decode, the ADRs that were read stay
    listed, so the prompt must not tell the model to size without them."""
    from beeverforge.product import sizing

    checkout = _checkout(tmp_path)
    (checkout / "docs/adr/0008-binary.md").write_bytes(b"\xff\xfe\x00broken")
    said = sizing.rules_section([sizing.read_rules("acme/app", checkout, "")])

    assert ADR_PATH in said, said
    assert "the ADRs of acme/app could not be read" not in said, said
    assert ("- 1 ADR file(s) could not be read and are left out; size by the ADRs listed "
            "above") in said, said


def test_the_adr_list_is_capped_and_names_what_it_leaves_out(tmp_path, monkeypatch):
    from beeverforge.product import sizing

    monkeypatch.setattr(sizing, "ADRS_PER_REPOSITORY", 1)
    checkout = _checkout(tmp_path)
    (checkout / "docs/adr/0009-later.md").write_text("# Later\n\nStatus: Proposed\n")
    rules = sizing.read_rules("acme/app", checkout, "")

    assert [a.number for a in rules.adrs] == ["0007"] and rules.adrs_left_out == 1, rules
    assert "1 more ADR" in sizing.rules_section([rules])


def test_a_source_not_checked_out_is_said_and_a_failing_reader_stops_nothing(
        tmp_path, breakdown, monkeypatch):
    got = breakdown(None, missing={"acme/app": "the clone was refused"})

    assert got.tracker.created == [FRONT]
    (rules,) = breakdown.seen.rules
    assert "the clone was refused" in rules.adrs_unread, rules
    assert "the clone was refused" in rules.gates_unread, rules

    from beeverforge.product import sizing

    def broken(*_a, **_k):
        raise RuntimeError("the reader broke")

    monkeypatch.setattr(sizing, "read_rules", broken)
    assert breakdown(_checkout(tmp_path / "app")).tracker.created == [FRONT]
    (rules,) = breakdown.seen.rules
    assert rules.repo == "acme/app" and "reader failed" in rules.adrs_unread, rules
    assert "reader failed" in rules.gates_unread, rules


# ── the review of PR #836: where the ADRs, the conventions and the gates are read from ───────────

DECLARED_ADR = "records/0012-pricing-is-its-own-service.md"
CONSTRAINED = 'docs:\n  constraints: "records/*.md"\n' + TWO_GATES


def test_the_adrs_are_read_from_what_docs_constraints_declares(tmp_path):
    """The records the job's executor is held to (`docs.constraints`, ADR-0056), not only the
    directories the heuristic knows: `records/` is none of them."""
    from beeverforge.product import sizing

    checkout = _checkout(tmp_path, manifest=CONSTRAINED)
    (checkout / DECLARED_ADR).parent.mkdir()
    (checkout / DECLARED_ADR).write_text("# Pricing is its own service\n\nStatus: Accepted\n")
    rules = sizing.read_rules("acme/app", checkout, "")

    assert [(a.number, a.path) for a in rules.adrs] == [("0012", DECLARED_ADR)], rules.adrs
    said = _prompt_of([rules])
    assert "Pricing is its own service" in said and DECLARED_ADR in said, said
    assert "records/*.md" in said, "the prompt does not say where the ADRs were read from"


def test_a_declared_constraints_path_that_finds_nothing_is_never_said_as_no_adrs(tmp_path):
    from beeverforge.product import sizing

    rules = sizing.read_rules("acme/app", _checkout(tmp_path, manifest=CONSTRAINED), "")

    assert not rules.adrs and "records/*.md" in rules.adrs_unread, rules
    said = sizing.rules_section([rules])
    assert "could not be shown" in said and "declares no ADRs" not in said, said


def test_a_declared_constraints_path_never_reads_outside_the_checkout(tmp_path):
    from beeverforge.product import sizing

    outside = tmp_path / "outside" / "0001-elsewhere.md"
    outside.parent.mkdir()
    outside.write_text("# Somebody else's decision\n\nStatus: Accepted\n")
    manifest = 'docs:\n  constraints: "../outside/*.md"\n' + TWO_GATES
    rules = sizing.read_rules("acme/app", _checkout(tmp_path / "app", manifest=manifest), "")

    assert not rules.adrs and rules.adrs_unread, rules


GUIDED = ('docs:\n  guidelines: ["docs/conventions.md"]\n' + TWO_GATES
          + "components:\n  web:\n    path: 'web/**'\n    stack: node\n"
            "    guidelines: [\"web/STYLE.md\"]\n")
CONVENTION = "Every money value is an integer count of cents."


def _guided(root):
    checkout = _checkout(root, manifest=GUIDED)
    (checkout / "docs/conventions.md").write_text(f"# Conventions\n\n{CONVENTION}\n")
    (checkout / "web").mkdir()
    (checkout / "web/STYLE.md").write_text("# Web\n\nComponents are function components.\n")
    return checkout


def test_a_declared_guideline_reaches_the_prompt_beside_the_adrs(tmp_path):
    from beeverforge.product import sizing

    rules = sizing.read_rules("acme/app", _guided(tmp_path), "")
    said = _prompt_of([rules])

    assert CONVENTION in said and "docs/conventions.md" in said, said
    assert "Components are function components." in said and "web/STYLE.md" in said, said


def test_the_conventions_are_bounded_and_name_what_they_leave_out(tmp_path, monkeypatch):
    from beeverforge.product import sizing

    monkeypatch.setattr(sizing, "CONVENTIONS_PER_REPOSITORY", 1)
    monkeypatch.setattr(sizing, "CONVENTION_CHARS", 20)
    said = sizing.rules_section([sizing.read_rules("acme/app", _guided(tmp_path), "")])

    assert CONVENTION not in said, "a convention was not cut at its bound"
    assert "`docs/conventions.md` (docs.guidelines)" in said, said
    assert "`web/STYLE.md` (components" not in said, "a convention past the bound was put in"
    assert "1 more convention file(s) left out of this prompt: `web/STYLE.md`" in said, said


def test_the_gates_are_read_from_the_projects_declared_manifest_path(tmp_path, breakdown):
    checkout = _checkout(tmp_path / "app", manifest=None)
    (checkout / "ci").mkdir()
    (checkout / "ci/factory.yaml").write_text(TWO_GATES)

    breakdown(checkout, manifest_path="ci/factory.yaml")

    (rules,) = breakdown.seen.rules
    assert not rules.gates_unread and not rules.no_manifest, rules
    assert {"make test", "ruff check ."} <= {g.command for g in rules.gates}, rules.gates


def test_the_projects_own_source_is_read_by_the_loader_with_its_context(tmp_path, breakdown,
                                                                         monkeypatch):
    """The loader validates with what only the registry knows (#518's context); reading the own
    source through `load_manifest` is what keeps the breakdown and the job on one verdict."""
    from beeverforge import loader

    real, asked = loader.load_manifest, []

    def load_manifest(project, *, repo_root=None):
        asked.append((project.name, str(repo_root)))
        return real(project, repo_root=repo_root)

    monkeypatch.setattr(loader, "load_manifest", load_manifest)
    checkout = _checkout(tmp_path / "app")
    breakdown(checkout)

    assert [root for _, root in asked] == [str(checkout)], asked


def test_one_failing_source_leaves_every_other_source_read(tmp_path, breakdown, monkeypatch):
    from beeverforge.product import sizing

    real = sizing.read_rules

    def read_rules(repo, *args, **kwargs):
        if repo == "acme/web":
            raise RuntimeError("the reader broke on this one")
        return real(repo, *args, **kwargs)

    monkeypatch.setattr(sizing, "read_rules", read_rules)
    app = _checkout(tmp_path / "app")
    got = breakdown(sources=("acme/app", "acme/web"),
                    mounted={"acme/app": str(app), "acme/web": str(tmp_path / "web")})

    assert got.tracker.created == [FRONT]
    app_rules, web_rules = breakdown.seen.rules
    assert app_rules.repo == "acme/app" and not app_rules.adrs_unread, app_rules
    assert [a.number for a in app_rules.adrs] == ["0007"], app_rules
    assert web_rules.repo == "acme/web" and "reader failed" in web_rules.adrs_unread, web_rules


def test_the_sources_are_read_once_per_breakdown(tmp_path, breakdown):
    breakdown(_checkout(tmp_path / "app"))

    assert breakdown.seen.sources_read == 1


# ── the real workspace fills what the breakdown reads ───────────────────────────────────────────

bed = _mounting.bed
git_bed = _mounting.git_bed


def test_the_real_workspace_mounts_what_the_breakdown_reads(bed, monkeypatch):
    """`file_issues` with the real `ProductModule._workspace()` — real git, real sparse checkouts
    of the multi-repository fixture — hands the role each source's ADRs and gates as mounted."""
    from beeverforge.product import module as module_

    pricing = bed.repos["harbourline-pricing"]
    (pricing / "docs/adr").mkdir(parents=True)
    (pricing / "docs/adr/0004-prices-are-cents.md").write_text(
        "# Prices are cents\n\nStatus: Accepted\n")
    with (pricing / ".beeverforge/project.yaml").open("a") as manifest:
        manifest.write('validate:\n  test: "pytest -q"\n')
    _mounting._commit(pricing, "an ADR and a gate")

    mod = bed.module()
    asked = []

    def issues_for(*, sandbox, workspace, requirement, sources, carrying=None, rules=None):
        asked.append(rules)
        raise _Asked("the role was asked")

    monkeypatch.setattr(module_, "may_act", lambda *a, **k: True)
    monkeypatch.setattr(mod, "_read_board", lambda **k: ([], ""))
    monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=issues_for))
    requirement = SimpleNamespace(number=1, title="Quote", path="0001.md", body="b")
    with pytest.raises(_Asked):
        mod.file_issues(requirement, actor="ines", tracker=_Tracker(), board=None)

    (rules,) = asked
    by_repo = {r.repo: r for r in rules}
    assert sorted(by_repo) == sorted(_mounting.REPOS), by_repo
    for one in rules:
        assert "not checked out" not in one.adrs_unread + one.gates_unread, one
        assert "reader failed" not in one.adrs_unread, one
    pricing_rules = by_repo["harbourline-pricing"]
    assert [a.path for a in pricing_rules.adrs] == ["docs/adr/0004-prices-are-cents.md"]
    assert "pytest -q" in {g.command for g in pricing_rules.gates}, pricing_rules
