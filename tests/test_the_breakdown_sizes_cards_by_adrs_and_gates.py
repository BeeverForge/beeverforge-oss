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
                           _ask=_ask)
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

    seen = SimpleNamespace(rules="never handed")

    def run(checkout=None, *, missing=None):
        tracker = _Tracker()
        mod = _module(tmp_path, tracker)
        board = _Board(tracker)
        requirement = SimpleNamespace(number=66, title="Questionário", body="b", asked_by="",
                                      path="0066.md", is_live=True, is_promise=True,
                                      came_from_the_code=False)

        def issues_for(*, sandbox, workspace, requirement, sources, carrying=None, rules=None):
            seen.rules = rules
            return SimpleNamespace(ok=True, issues=[_front(FRONT)])

        def workspace():
            mod._mounted_sources = {"acme/app": str(checkout)} if checkout else {}
            mod._missing_sources = dict(missing or {})
            return None, None

        monkeypatch.setattr(mod, "_role", lambda **k: SimpleNamespace(issues_for=issues_for))
        monkeypatch.setattr(mod, "_workspace", workspace)
        monkeypatch.setattr(mod, "_sources", lambda: ["acme/app"])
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
                 "test", "make test", "lint", "ruff check ."):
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
