"""A card starts only when it is ready (#1024, #1019, #1021, #1025 write side).

`product/readiness.py` is pure: the card, its siblings, the board, the project's gates and what the
builder can open go in, a list of problems comes out. Every case here is a real one: the cards of one project
whose criteria named other cards (#47, #48, #53), a layout-only card with and without a browser
gate, a card that cites table B8 of a document the builder cannot open, an ADR and a business
decision, and a card that is two of those at once.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product import readiness as r

TEST_GATE = "test: pytest -q"
LINT_GATE = "lint: ruff check ."
BROWSER_GATE = "e2e: npx playwright test"


def card(*criteria, id="#60", title="A card", objective="Do the thing.", depends_on=(),
         deliverable=None, manual_verify=False, accepted_by=None, context=None, raw=""):
    items = [AcceptanceCriterion(text=c) if isinstance(c, str)
             else AcceptanceCriterion(text=c[0], verified_by=c[1]) for c in criteria]
    return Ticket(id=id, title=title, objective=objective, acceptance_criteria=items,
                  depends_on=list(depends_on), deliverable=deliverable,
                  manual_verify=manual_verify, manual_verify_accepted_by=accepted_by,
                  context=context, repo="x/y", raw=raw)


def kinds(problems):
    return [p.kind for p in problems]


# ── (a) a criterion names another card that is not declared ───────────────────────────────────

def test_a_card_that_names_three_cards_and_declares_none_is_returned():
    found = r.readiness(card("The list shows what #29 and #30 produce, filtered by #55",
                             id="#47"), gates=[TEST_GATE])
    [problem] = found
    assert problem.kind == r.UNDECLARED_REFERENCE
    assert problem.refs == ("#29", "#30", "#55")
    assert "#29" in problem.text and "depends_on" in problem.text


def test_a_card_is_ready_once_the_three_cards_it_names_are_declared():
    ready = card("The list shows what #29 and #30 produce, filtered by #55", id="#48",
                 depends_on=["#29", "#30", "#55"])
    assert r.readiness(ready, gates=[TEST_GATE]) == []


def test_a_card_that_needs_another_cards_queue_declares_the_wait_as_data():
    undeclared = card("Each item appears in the triage queue built by card #46", id="#53")
    assert kinds(r.readiness(undeclared, gates=[TEST_GATE])) == [r.UNDECLARED_REFERENCE]
    declared = card("Each item appears in the triage queue built by card #46", id="#53",
                    depends_on=["46"])
    assert r.readiness(declared, gates=[TEST_GATE]) == []


@pytest.mark.parametrize("written, ref", [
    ("Shows what card 31 stores", "#31"),
    ("Mostra o que o cartão #31 grava", "#31"),
    ("Uses the ticket #31 table", "#31"),
])
def test_the_spellings_of_a_card_reference(written, ref):
    [problem] = r.readiness(card(written), gates=[TEST_GATE])
    assert problem.refs == (ref,)


@pytest.mark.parametrize("written", [
    "The key is #ff0000 and the anchor is doc#3",
    "Written in C#7 and `see #44 in the code`",
    "Closes the gap of this card (#60)",           # its own number is not another card
])
def test_what_looks_like_a_reference_and_is_not_one(written):
    assert r.readiness(card(written, id="#60"), gates=[TEST_GATE]) == []


@pytest.mark.parametrize("written", [
    "The totals are consistent with REQ-0003",
    "Works as REQ-0012 asks, and REQ-12 says the same",
    "Shows what the requirement REQ-7 promises",
])
def test_a_requirement_a_criterion_cites_is_not_a_card_it_waits_on(written):
    """REQ-N names a requirement of the record, not a card of the board: the criterion is ready,
    and the card is neither refused at writing nor blocked at start."""
    assert r.readiness(card(written), gates=[TEST_GATE]) == []
    assert r.readiness(card(written), board={"#12": "open"}, gates=[TEST_GATE]) == []
    assert r.mentioned(card(written)) == []


def test_a_card_cited_beside_a_requirement_is_still_the_only_dependency_named():
    c = card("Consistent with REQ-0003, and shows what #45 stores")
    [problem] = r.readiness(c, gates=[TEST_GATE])
    assert problem.kind == r.UNDECLARED_REFERENCE and problem.refs == ("#45",)
    declared = card("Consistent with REQ-0003, and shows what #45 stores", depends_on=["#45"])
    assert r.readiness(declared, gates=[TEST_GATE]) == []


def test_the_requirement_a_card_executes_is_not_a_dependency():
    own = card("Behaves as REQ-0007 says", raw="## Source\n\nExecutes **REQ-0007** in `d`.")
    assert r.readiness(own, gates=[TEST_GATE]) == []


def test_a_reference_to_a_card_already_delivered_waits_for_nothing():
    c = card("The totals match what #12 stored")
    assert kinds(r.readiness(c, gates=[TEST_GATE])) == [r.UNDECLARED_REFERENCE]
    assert r.readiness(c, board={"#12": "closed"}, gates=[TEST_GATE]) == []
    assert kinds(r.readiness(c, board={"#12": "open"}, gates=[TEST_GATE])) == [
        r.UNDECLARED_REFERENCE]


def test_a_number_that_is_no_card_of_the_board_is_not_a_reference():
    c = card("Behaves as in issue #901 of the library")
    assert r.readiness(c, board={"#12": "open"}, gates=[TEST_GATE]) == []


def test_a_sibling_on_the_board_is_a_card_and_a_jira_key_of_the_projects_own_is_too():
    sibling = card("x", id="#61")
    c = card("Reuses what #61 writes")
    assert kinds(r.readiness(c, [sibling], board={}, gates=[TEST_GATE])) == [
        r.UNDECLARED_REFERENCE]
    jira = card("Shows what PROJ-12 writes, per ADR-0019", id="PROJ-31")
    [problem] = r.readiness(jira, gates=[TEST_GATE])
    assert problem.refs == ("PROJ-12",)


# ── (b) the card cites material the builder cannot open ───────────────────────────────────────

def test_a_card_that_cites_table_b8_of_a_document_without_quoting_it():
    c = card("The 12 scenarios of table B8 of the decision package are covered")
    [problem] = r.readiness(c, gates=[TEST_GATE])
    assert problem.kind == r.UNCITED_MATERIAL
    assert "table B8" in problem.text and "quote" in problem.text


@pytest.mark.parametrize("written", [
    "Implement it as written in the questionnaire",
    "Conforme descrito no anexo da proposta",
    "Cover section 4.2 of the FRS",
    "Follow the attached spreadsheet",
])
def test_other_ways_of_pointing_at_material_nobody_gave_the_builder(written):
    assert kinds(r.readiness(card(written), gates=[TEST_GATE])) == [r.UNCITED_MATERIAL]


def test_the_quote_on_the_card_makes_the_material_the_builders():
    quoted = card("The 12 scenarios of table B8 of the decision package are covered",
                  context="Table B8, quoted:\n\n> B8.1 pays on day 1 and B8.2 pays on day 30, "
                          "B8.3 never pays\n")
    assert r.readiness(quoted, gates=[TEST_GATE]) == []


def test_a_path_the_builder_can_open_is_a_citation_and_one_it_cannot_is_not():
    c = card("Implement it as written in docs/spec/rules.md")
    assert r.readiness(c, gates=[TEST_GATE], builder_reach=lambda p: p == "docs/spec/rules.md") == []
    assert kinds(r.readiness(c, gates=[TEST_GATE], builder_reach=lambda p: False)) == [
        r.UNCITED_MATERIAL]


@pytest.mark.parametrize("written", [
    "Server-side pagination returns 20 items per page",
    "Page 2 of the results holds items 21 to 40",
    "The PDF renders the invoice total",
    "The API aligns the dates to UTC",
    "The settings tabs are saved per user",
    "Colours are stored as hex strings and fonts as family names",
    "The grid endpoint returns a style guide id",
    "Implement the retry as defined in RFC 9110",
    "Implement it as described in the README",
    "The error codes follow ISO 3166 section 2 of the standard",
])
def test_a_backend_criterion_that_merely_uses_a_ui_word_or_cites_a_public_text_is_ready(written):
    """`pages?`, `render*`, `align*`, `styles?`, `tabs?`, `grids?`, `colours?` and `fonts?` are as
    much a server's words as a screen's, and a locator or "as defined in" needs a text only the
    project's own readers lack: neither may hold a hand-written backend card."""
    assert r.readiness(card(written), gates=[TEST_GATE, LINT_GATE]) == []


def test_a_feature_that_merely_handles_attachments_cites_nothing():
    assert r.readiness(card("The user can upload an attachment up to 10 MB"),
                       gates=[TEST_GATE]) == []
    assert r.readiness(card("Section 2 of this card is out of scope"), gates=[TEST_GATE]) == []


# ── (c) a criterion no check of the project can execute ───────────────────────────────────────

LAYOUT = "The two panels are aligned side by side on the screen"


def test_a_layout_only_card_in_a_project_without_a_browser_gate_cannot_be_proven():
    [problem] = r.readiness(card(LAYOUT), gates=[TEST_GATE, LINT_GATE])
    assert problem.kind == r.NO_CHECK
    assert "browser" in problem.text and "manual-verify" in problem.text


def test_the_same_card_with_a_browser_gate_is_ready():
    assert r.readiness(card(LAYOUT), gates=[TEST_GATE, BROWSER_GATE]) == []


def test_a_criterion_that_names_a_check_the_project_has_is_ready_and_one_it_lacks_is_not():
    assert r.readiness(card((LAYOUT, "gate:test")), gates=[TEST_GATE]) == []
    [problem] = r.readiness(card((LAYOUT, "gate:e2e")), gates=[TEST_GATE])
    assert problem.kind == r.NO_CHECK and "e2e" in problem.text


def test_a_named_gate_the_project_does_not_declare_is_not_proof_even_when_others_exist():
    [problem] = r.readiness(card(("The total is 10", "gate:lint")), gates=[TEST_GATE])
    assert problem.kind == r.NO_CHECK and "gate:lint" in problem.text
    assert r.readiness(card(("The total is 10", "gate:lint")), gates=[TEST_GATE, LINT_GATE]) == []


def test_a_manifest_with_no_gate_at_all_is_unknown_data_and_only_warns():
    found = r.readiness(card("The total is 10"), gates=[])
    assert kinds(found) == [r.NO_GATES_KNOWN]
    assert r.NO_GATES_KNOWN not in r.START_BLOCKS and r.NO_GATES_KNOWN not in r.WRITE_REFUSES
    assert r.readiness(card(LAYOUT), gates=[])[0].kind == r.NO_GATES_KNOWN
    assert r.readiness(card("The total is 10"), gates=None) == []


def test_a_silent_manifest_still_blocks_a_card_that_names_a_check_the_project_lacks():
    assert kinds(r.readiness(card(("The total is 10", "gate:test")), gates=[])) == [r.NO_CHECK]


def test_a_criterion_the_card_gives_its_own_test_for_needs_a_gate_to_run_it():
    c = card(("The total is 10", "new test: tests/test_total.py"))
    assert r.readiness(c, gates=[TEST_GATE]) == []
    assert kinds(r.readiness(c, gates=[])) == [r.NO_GATES_KNOWN]


# ── manual-verify: a person accepts it once per card, before it may start ─────────────────────

def test_a_manual_verify_card_does_not_start_until_a_person_accepts_it():
    c = card((LAYOUT, "manual-verify"), manual_verify=True)
    [problem] = r.readiness(c, gates=[TEST_GATE])
    assert problem.kind == r.MANUAL_UNACCEPTED and r.MANUAL_UNACCEPTED in r.START_BLOCKS
    assert r.MANUAL_UNACCEPTED not in r.WRITE_REFUSES, "written with the marker, accepted later"
    assert "manual_verify_accepted_by" in problem.text, "the card says what clears it"
    accepted = card((LAYOUT, "manual-verify"), manual_verify=True, accepted_by="<@U1>")
    assert r.readiness(accepted, gates=[TEST_GATE]) == []


def test_a_criterion_marked_manual_without_the_card_marker_is_still_unaccepted():
    c = card((LAYOUT, "manual-verify"))
    assert kinds(r.readiness(c, gates=[TEST_GATE])) == [r.MANUAL_UNACCEPTED]


def test_accepting_writes_one_line_in_the_fence_and_reads_back():
    body = ("---\nrequester: \"<@U1>\"\nmanual_verify: true\n---\n## Objective\n\nO\n\n"
            "## Acceptance criteria\n\n- [ ] The panels are aligned\n")
    done = r.accept_manual_verify(body, "<@U9>")
    ticket = parse_ticket_body(id="#5", title="t", body=done, repo="x/y")
    assert ticket.manual_verify and ticket.manual_verify_accepted_by == "<@U9>"
    assert r.accept_manual_verify(done, "<@U2>") == done, "once per card: the first acceptance stays"


# ── (d) a deliverable that is a document or a decision ────────────────────────────────────────

def test_a_business_mapping_is_not_for_the_builder():
    c = card("The rule-to-input mapping is approved", deliverable="document", id="#67")
    [problem] = r.readiness(c, gates=[TEST_GATE])
    assert problem.kind == r.NOT_CODE and "requirements" in problem.text


def test_a_decision_is_not_for_the_builder_and_an_adr_in_the_code_repository_is():
    decision = card("The retention period is chosen", deliverable="decision")
    assert kinds(r.readiness(decision, gates=[TEST_GATE])) == [r.NOT_CODE]
    adr = card("docs/adr/0042-retention.md exists and names the chosen period",
               deliverable="code", title="Write ADR 0042 on retention")
    assert r.readiness(adr, gates=[TEST_GATE]) == []


def test_a_card_with_no_deliverable_written_is_code_unless_its_title_says_otherwise():
    assert r.readiness(card("It works", title="Fix the totals"), gates=[TEST_GATE]) == []
    assert kinds(r.readiness(card("It works", title="Escrever o termo de aceite do cliente"),
                             gates=[TEST_GATE])) == [r.NOT_CODE]


@pytest.mark.parametrize("title", [
    "Write contract tests for the payments API",
    "Author the IAM policy for the bucket",
    "Write a retry policy for the HTTP client",
    "Write the contract for the payments API",
    "Draft the policy engine",
    "Prepare the proposal endpoint",
    "Elaborar o contrato da API de pagamentos",
    "Escrever os testes de contrato",
])
def test_a_code_card_whose_title_holds_a_document_word_is_still_a_card(title):
    """`contract`, `policy` and `proposal` are words of code too: a contract test, an IAM or retry
    policy, an API contract. Read as a business document, a hand-written backend card was parked
    at pre-flight as "the deliverable is a document"."""
    c = card("It works", title=title)
    assert r.deliverable_of(c) == "code", title
    assert r.readiness(c, gates=[TEST_GATE]) == []


@pytest.mark.parametrize("title", [
    "Escrever o termo de aceite do cliente",
    "Draft the contract with the supplier",
    "Write the business case for the new pricing",
    "Prepare the minutes of the steering meeting",
    "Redigir a minuta do contrato de fornecimento",
    "Write a memo",
])
def test_a_title_that_asks_for_a_business_document_is_one(title):
    assert r.deliverable_of(card("It is approved", title=title)) == "document", title


# ── a mixed card: every problem at once, each said once ───────────────────────────────────────

def test_a_mixed_card_reports_each_kind_once_in_a_fixed_order():
    c = card("The 12 scenarios of table B8 of the package pass, as #29 stores them",
             (LAYOUT, "manual-verify"), "The list shows what #29 produced", deliverable="document",
             manual_verify=True)
    found = r.readiness(c, gates=[TEST_GATE])
    assert kinds(found) == [r.NOT_CODE, r.UNDECLARED_REFERENCE, r.UNCITED_MATERIAL,
                            r.MANUAL_UNACCEPTED]
    assert found[1].refs == ("#29",)


def test_a_card_that_is_ready_has_no_problem_and_the_start_says_one_plain_line():
    assert r.readiness(card("The total is 10"), gates=[TEST_GATE]) == []
    c = card("Shows #29 and #30", deliverable="decision")
    line = r.start_reason(r.readiness(c, gates=[TEST_GATE]))
    assert "\n" not in line and line.endswith(".") and len(line) < 400


# ── the data the manifest holds ────────────────────────────────────────────────────────────────

def test_the_gates_of_a_manifest_are_its_own_and_its_components():
    from beeverforge.contracts.manifest import Manifest

    manifest = Manifest.model_validate({
        "validate": {"test": "pytest -q", "lint": {"command": "ruff check .", "advisory": True}},
        "components": {"web": {"path": "web/**", "stack": "node", "validate": {"e2e": "npx playwright test"}}}})
    named = r.gates_of(manifest)
    assert any(g.startswith("test") for g in named) and any("playwright" in g for g in named)
    assert not any(g.startswith("lint") for g in named), "an advisory gate proves nothing"


# ── the fence round trip: what the writer puts on the card is what the start reads ────────────

def test_the_fence_carries_the_deliverable_the_marker_and_the_checks():
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    draft = IssueDraft(title="t", objective="o", acceptance_criteria=["A holds", "B looks right"],
                       deliverable="decision", proves_with=["gate:test", "manual-verify"],
                       depends_on=["#12"], cites=3)
    body = issue_body(draft, requirement_path="requirements/3.md", docs_repo="a/docs")
    ticket = parse_ticket_body(id="#9", title="t", body=body, repo="x/y")
    assert ticket.deliverable == "decision" and ticket.manual_verify
    assert [c.verified_by for c in ticket.acceptance_criteria] == ["gate:test", "manual-verify"]
    assert ticket.depends_on == ["#12"]


def test_an_old_draft_parses_and_writes_the_body_it_always_wrote():
    from beeverforge.product.authoring import issue_body
    from beeverforge.product.role import IssueDraft

    old = IssueDraft(**{"title": "t", "objective": "o", "acceptance_criteria": ["A holds"],
                        "cites": 3})
    # a draft that never answered what the card waits for has answered nothing: `None`, not `[]`
    assert (old.deliverable, old.proves_with, old.depends_on) == ("code", [], None)
    assert issue_body(old, requirement_path="r.md", docs_repo="a/d").startswith("## Objective")


def test_an_adr_title_with_no_deliverable_written_stays_a_card():
    """An ADR or a runbook is a document that lives in the code repository: it is the builder's."""
    adr = card("docs/adr/0042-retention.md exists", title="Write ADR 0042 on the retention policy")
    assert r.deliverable_of(adr) == "code" and r.readiness(adr, gates=[TEST_GATE]) == []
    for title in ("Draft the proposal of ADR 0042 on retention", "Write the policy in the runbook"):
        assert r.deliverable_of(card("It exists", title=title)) == "code", title


def test_a_sentence_is_said_in_the_persons_language():
    c = card("Shows #29 and #30", deliverable="decision")
    en = r.start_reason(r.readiness(c, gates=[TEST_GATE]), "en")
    pt = r.start_reason(r.readiness(c, gates=[TEST_GATE]), "pt-BR")
    assert en.startswith("It cannot start yet") and "decision" in en
    assert pt.startswith("Não pode começar") and "uma decisão" in pt


# ── the pre-flight asks it before the sizer, and the card goes back with its reason ───────────

def _origin_with_gates(tmp_path, gates: str):
    import subprocess as sp

    from beeverforge import namespace
    from tests.test_preflight import _make_origin

    origin = _make_origin(tmp_path)
    (origin / namespace.DIR).mkdir()
    (origin / namespace.MANIFEST).write_text(
        f"version: 1\nbase_branch: main\nvalidate:\n{gates}\npreflight:\n  enabled: true\n"
        "  code_check: true\n")
    sp.run(["git", "add", "-A"], cwd=origin, check=True, capture_output=True)
    sp.run(["git", "commit", "-m", "manifest"], cwd=origin, check=True, capture_output=True)
    return origin


def _preflight(tmp_path, monkeypatch, ticket, *, gates="  test: pytest -q", sized=None,
               door_refuses=""):
    import beeverforge.credentials as bot_mod
    import beeverforge.factory as factory_mod
    import beeverforge.lifecycle as door
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.adapters.agent import registry as harnesses
    from beeverforge.adapters.forge import registry as forge_registry
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.temporal.io import PreflightInput
    from tests.test_preflight import _FakeSizerAdapter, _PreflightTracker

    origin = _origin_with_gates(tmp_path, gates)
    tracker = _PreflightTracker(ticket)
    parked = []
    monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: Project(
        name="books", repo_path="/work/books", language="en",
        tracker=ProviderRef(kind="github", repo="o/app")))
    monkeypatch.setattr(forge_registry, "clone_url_for",
                        lambda project, repo="", *, token=None: str(origin))
    monkeypatch.setattr(bot_mod, "forge_token", lambda: None)
    monkeypatch.setattr(factory_mod, "github_app_token_from_env", lambda: None)
    monkeypatch.setattr(acts, "_pf_emit", lambda *a, **kw: None)

    class _Moved:
        refused = door_refuses

    monkeypatch.setattr(door, "transition", lambda project, ref, event, **kw: (
        parked.append((ref, event, kw["facts"])) or _Moved()))
    sizer = '{"verdict": "fit", "reasons": "ok"}'
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code",
                        lambda **kw: sized.append(1) or _FakeSizerAdapter(sizer))
    return acts._do_preflight(PreflightInput(project="books", issue=ticket.id)), tracker, parked


def test_a_layout_card_without_a_browser_gate_is_returned_before_the_sizer(tmp_path, monkeypatch):
    ticket = card(LAYOUT, id="#61", title="Align the panels")
    sized: list = []

    verdict, tracker, parked = _preflight(tmp_path, monkeypatch, ticket, sized=sized)

    assert verdict.verdict == "not_ready"
    assert verdict.reasons.startswith("It cannot start yet") and "\n" not in verdict.reasons
    assert sized == [], "the sizer was never paid for a card nobody can prove"
    [(ref, event, facts)] = parked
    assert ref == "#61" and event.name == "PARKED"
    assert facts["note"].startswith("Not started:") and verdict.reasons in facts["note"]
    assert tracker.comments == [], "one door, one comment: the park carries the note"


def test_the_same_card_in_a_project_with_a_browser_gate_is_sized_and_goes_on(tmp_path, monkeypatch):
    sized: list = []
    verdict, _tracker, parked = _preflight(
        tmp_path, monkeypatch, card(LAYOUT, id="#61"), sized=sized,
        gates="  test: pytest -q\n  e2e: npx playwright test")
    assert verdict.verdict == "fit" and sized == [1] and parked == []


def test_a_card_naming_two_open_cards_it_does_not_declare_is_returned_naming_them(tmp_path, monkeypatch):
    ticket = card("Shows what #29 and #30 produce", id="#61")
    sized: list = []
    verdict, tracker, _ = _preflight(tmp_path, monkeypatch, ticket, sized=sized)
    # the fake tracker answers every number with the card itself, which is open: both are waited on
    assert verdict.verdict == "not_ready" and "#29, #30" in verdict.reasons


def test_a_silent_manifest_starts_the_card_with_a_warning(tmp_path, monkeypatch, capsys):
    sized: list = []
    verdict, _t, parked = _preflight(tmp_path, monkeypatch, card(LAYOUT, id="#61"), sized=sized,
                                     gates="  {}")
    assert verdict.verdict == "fit" and sized == [1] and parked == []
    assert "BEEVERFORGE_READINESS_WARNING" in capsys.readouterr().out


def test_a_door_that_refuses_the_move_still_says_why_on_the_card(tmp_path, monkeypatch, caplog):
    sized: list = []
    with caplog.at_level("WARNING"):
        verdict, tracker, parked = _preflight(
            tmp_path, monkeypatch, card(LAYOUT, id="#61"), sized=sized, door_refuses="not here")
    assert verdict.verdict == "not_ready" and len(parked) == 1
    [(_, body)] = tracker.comments
    assert body.startswith("Not started:")
    assert "BEEVERFORGE_NOT_READY_STAYED" in caplog.text


def test_a_failure_to_ask_is_said_and_the_card_goes_on_to_the_sizer(tmp_path, monkeypatch, capsys):
    import beeverforge.product.readiness as ready

    def broken(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(ready, "readiness", broken)
    sized: list = []
    verdict, _t, parked = _preflight(tmp_path, monkeypatch, card(LAYOUT, id="#61"), sized=sized)
    assert verdict.verdict == "fit" and sized == [1] and parked == []
    assert "BEEVERFORGE_READINESS_DEGRADED" in capsys.readouterr().out


# ── "changed nothing" names the deliverable that is missing ────────────────────────────────────

def test_a_pass_that_changed_nothing_is_one_plain_sentence_naming_the_deliverable():
    from beeverforge.orchestrator.machine import _changed_nothing

    code = _changed_nothing(card("x", title="Fix the totals"), "bf/61")
    document = _changed_nothing(card("x", title="Map the rules to the inputs",
                                     deliverable="document"), "bf/61")
    for text in (code, document):
        assert text.count(".") == 1 and text.endswith(".") and "\n" not in text
        assert "factory does not perform" not in text
    assert "“Fix the totals”" in code and "requirements" not in code
    assert "document" in document and "requirements" in document


def test_a_card_the_door_will_not_move_is_told_why_once_not_on_every_poll(monkeypatch):
    """The card stays in TO-DO when the door refuses, so every poll returned it again and said the
    same reason again, for ever."""
    from types import SimpleNamespace

    import beeverforge.lifecycle as door
    import beeverforge.runtime.temporal.activities as acts

    said: list[str] = []

    class _Tracker:
        def comment(self, ref, body):
            said.append(body)

        def comments(self, ref, *, limit=0):
            return [SimpleNamespace(body=b) for b in said]

    monkeypatch.setattr(door, "transition", lambda *a, **kw: SimpleNamespace(refused="not here"))
    acts._WAITS_SAID.clear()
    project = SimpleNamespace(name="books", language="en")

    for _ in range(3):
        acts._return_unready(project, _Tracker(), card(LAYOUT, id="#61"), "no check", "en")

    assert len(said) == 1, said
