"""A card starts only when it is ready (#1024, #1019, #1021, #1025 write side).

`product/readiness.py` is pure: the card, its siblings, the board, the project's gates and what the
builder can open go in, a list of problems comes out. Every case here is a real one: the cards of one project
whose criteria named other cards (#47, #48, #53) and are ready whatever they name (#1025: a mention
is not a wait), a layout-only card with and without a browser gate, a card that cites table B8 of a document the builder cannot open, an ADR and a business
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


# ── (a) a card that names other cards is ready: what it waits for is its decision (#1025) ─────

@pytest.mark.parametrize("written", [
    "The list shows what #29 and #30 produce, filtered by #55",
    "Each item appears in the triage queue built by card #46",
    "Shows what card 31 stores",
    "Mostra o que o cartão #31 grava",
    "Shows what PROJ-12 writes, per ADR-0019",
    "The key is #ff0000 and the anchor is doc#3",
])
def test_a_card_that_names_other_cards_is_ready_and_never_refused_for_it(written):
    """A mention means many things, and no pattern tells them apart: the wait is the card's
    `depends_on`, decided by somebody (`runtime/waits.py`), never a refusal of this check."""
    assert r.readiness(card(written), gates=[TEST_GATE]) == []
    assert r.readiness(card(written), board={"#29": "open", "#46": "open", "#31": "open"},
                       gates=[TEST_GATE]) == []
    assert r.readiness(card(written, depends_on=["#29"]), gates=[TEST_GATE]) == []


@pytest.mark.parametrize("written", [
    "The totals are consistent with REQ-0003",
    "Works as REQ-0012 asks, and REQ-12 says the same",
])
def test_a_requirement_a_criterion_cites_is_not_a_card_it_waits_on(written):
    assert r.readiness(card(written), gates=[TEST_GATE]) == []


def test_the_requirement_a_card_executes_is_not_a_dependency():
    own = card("Behaves as REQ-0007 says", raw="## Source\n\nExecutes **REQ-0007** in `d`.")
    assert r.readiness(own, gates=[TEST_GATE]) == []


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

def test_a_business_mapping_declared_a_document_is_the_builders_proven_by_reading():
    """DECIDED (proof at the source): `deliverable: document` has one meaning — the builder writes
    it, and what it holds is proven by reading it. Only a decision is not the builder's."""
    c = card("The rule-to-input mapping lists every rule", deliverable="document", id="#67")
    assert r.NOT_CODE not in kinds(r.readiness(c, gates=[TEST_GATE]))
    assert [d.proof.kind for d in r.proofs_of(c)] == ["reading"]


def test_a_decision_is_not_for_the_builder_and_an_adr_in_the_code_repository_is():
    decision = card("The retention period is chosen", deliverable="decision")
    assert kinds(r.readiness(decision, gates=[TEST_GATE])) == [r.NOT_CODE]
    adr = card("docs/adr/0042-retention.md exists and names the chosen period",
               deliverable="code", title="Write ADR 0042 on retention")
    assert r.readiness(adr, gates=[TEST_GATE]) == []


def test_a_card_with_no_deliverable_written_is_code_unless_its_title_says_otherwise():
    assert r.readiness(card("It works", title="Fix the totals"), gates=[TEST_GATE]) == []
    # a title that asks to write a business document makes a DOCUMENT card — the builder's
    assert r.NOT_CODE not in kinds(r.readiness(
        card("It works", title="Escrever o termo de aceite do cliente"), gates=[TEST_GATE]))
    assert r.deliverable_of(card("It works", title="Escrever o termo de aceite do cliente")) == (
        "document")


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
             (LAYOUT, "manual-verify"), "The list shows what #29 produced", deliverable="decision",
             manual_verify=True)
    found = r.readiness(c, gates=[TEST_GATE])
    assert kinds(found) == [r.NOT_CODE, r.UNCITED_MATERIAL, r.MANUAL_UNACCEPTED]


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
    # THE REFINEMENT IS THE PRODUCT OWNER'S: what the start check found is put to the product
    # owner (`endings.ask_the_product_owner`), recorded here on the tracker for the test to read
    from beeverforge.runtime import endings

    tracker.put_to_the_product_owner = []
    monkeypatch.setattr(endings, "ask_the_product_owner", lambda project, tracker_, ticket_, reason,
                        **kw: tracker.put_to_the_product_owner.append((reason, kw)) or "asked")
    # THE ONE PRE-FLIGHT CALL PLANS THE CARD TOO (ready-before-the-lane): its answer carries a plan
    # of every criterion, or the platform refuses to start the card
    from tests.a_rehearsed_plan import planned

    sizer = planned('{"verdict": "fit", "reasons": "ok"}', len(ticket.acceptance_criteria))
    monkeypatch.setitem(harnesses.HARNESSES, "claude_code",
                        lambda **kw: sized.append(1) or _FakeSizerAdapter(sizer))
    return acts._do_preflight(PreflightInput(project="books", issue=ticket.id)), tracker, parked


def _moved(parked):
    """The door's moves of the card, without the platform's own annotation of a card that starts:
    its proofs, written before it runs (proof at the source) — and without the sizer's `sized`
    record row, which moves nothing (#508)."""
    return [p for p in parked
            if not (p[2] or {}).get("annotated") and p[1].name != "SIZED"]


def test_a_layout_card_that_names_no_check_is_a_suspicion_and_goes_on_to_the_rehearsal(
        tmp_path, monkeypatch):
    """MEASURED: a screen word in a criterion, in a project whose gates' commands do not say
    "browser", refused 13 cards of one real project that were all delivered with unit tests — four
    of them server criteria. At a start door the pattern is a suspicion: the card is rehearsed, and
    the rehearsal names the check; nothing returns it."""
    from beeverforge.product import contract, readiness

    ticket = card(LAYOUT, id="#61", title="Align the panels")
    [found] = readiness.readiness(ticket, gates=["test: pytest -q"])
    assert found.kind == readiness.NO_CHECK and found.inferred
    assert not readiness.stops_the_start(found)
    at_the_door = contract.validate(ticket, contract.Reach(gates=("test: pytest -q",)))
    assert at_the_door.missing == () and not at_the_door.complete
    assert [p.kind for p in at_the_door.suspected] == [readiness.NO_CHECK]
    # A WRITER IS STILL TOLD: a role's card names each criterion's proof (proof at the source),
    # and a `test` of a look in a project with no browser gate is the suspicion it is told of
    a_writer = contract.validate(ticket, contract.Reach(gates=("test: pytest -q",)), writing=True)
    assert [m.kind for m in a_writer.missing] == [readiness.NO_PROOF_NAMED]
    named = card((LAYOUT, "test"), id="#61", title="Align the panels")
    a_writer = contract.validate(named, contract.Reach(gates=("test: pytest -q",)), writing=True)
    assert [m.kind for m in a_writer.missing] == [readiness.NO_CHECK], "a writer is still told"

    sized: list = []
    verdict, _tracker, parked = _preflight(tmp_path, monkeypatch, ticket, sized=sized)
    assert verdict.verdict == "fit" and sized == [1] and _moved(parked) == []


def test_the_tech_leads_view_of_the_queue_calls_stopped_only_what_stops_the_start(monkeypatch):
    """ONE READING OF A CARD. The Tech Lead's view of the queue says which cards will not start;
    a suspicion — a screen word, no check named, no browser gate — stops nothing at the door, so
    the view does not announce it as a card that will stop. What the card DECLARES does stop it,
    and the view says so."""
    from types import SimpleNamespace

    from beeverforge.contracts.manifest import Manifest
    from beeverforge.techlead import sight

    monkeypatch.setattr(sight, "_manifest_of",
                        lambda project: Manifest(validate={"test": "pytest -q"}))
    monkeypatch.setattr(sight, "_product_reach", lambda project: None)
    suspected = card(LAYOUT, id="#61", title="Align the panels")
    declared = card((LAYOUT, "gate:e2e"), id="#62", title="Align the panels, proven end to end")

    verdicts, asked = sight.judge(SimpleNamespace(name="books", language="en"),
                                  [suspected, declared])

    assert asked and verdicts["61"] is None, "a suspicion: the card is rehearsed, not stopped"
    assert verdicts["62"] is not None and verdicts["62"].kinds == (r.NO_CHECK,)


def test_a_card_that_names_a_gate_the_project_lacks_is_returned_before_the_sizer(tmp_path,
                                                                                monkeypatch):
    """What the card DECLARES and the manifest contradicts is data, not a suspicion: it names
    `gate:e2e`, the project has no such gate, and it is returned before any model is paid."""
    from beeverforge.product import readiness

    ticket = card((LAYOUT, "gate:e2e"), id="#61", title="Align the panels")
    [found] = readiness.readiness(ticket, gates=["test: pytest -q"])
    assert not found.inferred and readiness.stops_the_start(found)
    sized: list = []

    verdict, tracker, parked = _preflight(tmp_path, monkeypatch, ticket, sized=sized)

    from beeverforge.runtime import endings

    assert verdict.verdict == "not_ready"
    assert verdict.reasons.startswith("It cannot start yet") and "\n" not in verdict.reasons
    assert sized == [], "the sizer was never paid for a card nobody can prove"
    [(ref, event, facts)] = parked
    # A CARD THAT IS NOT READY IS THE PRODUCT OWNER'S, NEVER A PARK: back in the backlog awaiting
    # refinement (`refused`), what the start check found on its record — it went to Needs Action,
    # the column of the parked jobs, with nobody asked and nothing that would ever answer it
    assert ref == "#61" and event.name == "REFUSED", event.name
    ended = facts[endings.ENDED]
    assert ended["outcome"] == endings.REFINEMENT and ended["cause"] == "card-content"
    assert ended["found_by"] == endings.START_CHECK
    assert ended["reason"] == " ".join(verdict.reasons.split())[:endings.REASON_LIMIT]
    assert facts["note"].startswith("_Back in the backlog, awaiting refinement with the product "
                                    "owner") and verdict.reasons in facts["note"]
    assert tracker.comments == [], "one door, one comment: the door's own carries the reason"
    [(reason, how)] = tracker.put_to_the_product_owner
    assert reason == verdict.reasons and how["found_by"] == endings.START_CHECK
    assert how["cause"] == "card-content" and how["twice"] is False


def test_the_same_card_in_a_project_with_a_browser_gate_is_sized_and_goes_on(tmp_path, monkeypatch):
    sized: list = []
    verdict, _tracker, parked = _preflight(
        tmp_path, monkeypatch, card(LAYOUT, id="#61"), sized=sized,
        gates="  test: pytest -q\n  e2e: npx playwright test")
    assert verdict.verdict == "fit" and sized == [1] and _moved(parked) == []
    [(_ref, event, facts)] = [p for p in parked if p[1].name != "SIZED"]
    assert event.name == "EDITED" and facts["annotated"], "its proofs, written before it runs"


def test_a_card_naming_two_open_cards_is_not_returned_for_it(tmp_path, monkeypatch):
    """#1025: a mention is not a wait. The card goes on to the sizer, whose judgement decides what
    it waits for (`test_a_wait_is_a_decision_never_a_mention.py`); nothing returns it."""
    ticket = card("Shows what #29 and #30 produce", id="#61")
    sized: list = []
    verdict, tracker, parked = _preflight(tmp_path, monkeypatch, ticket, sized=sized)
    assert verdict.verdict != "not_ready" and sized == [1]
    assert not [p for p in parked if p[1].name in ("PARKED", "REFUSED")]


def test_a_silent_manifest_starts_the_card_with_a_warning(tmp_path, monkeypatch, capsys):
    sized: list = []
    verdict, _t, parked = _preflight(tmp_path, monkeypatch, card(LAYOUT, id="#61"), sized=sized,
                                     gates="  {}")
    assert verdict.verdict == "fit" and sized == [1] and _moved(parked) == []
    assert "BEEVERFORGE_READINESS_WARNING" in capsys.readouterr().out


def test_a_door_that_refuses_the_move_still_says_why_on_the_card(tmp_path, monkeypatch, caplog):
    sized: list = []
    with caplog.at_level("WARNING"):
        verdict, tracker, parked = _preflight(
            tmp_path, monkeypatch, card((LAYOUT, "gate:e2e"), id="#61"), sized=sized,
            door_refuses="not here")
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
    assert verdict.verdict == "fit" and sized == [1] and _moved(parked) == []
    assert "BEEVERFORGE_READINESS_DEGRADED" in capsys.readouterr().out


# ── "changed nothing" names the deliverable that is missing ────────────────────────────────────

def test_a_pass_that_changed_nothing_says_the_builder_gave_no_reason_and_quotes_its_last_words():
    """Without the builder's missing-material block the end says the builder GAVE NO REASON — the
    platform cannot tell "nothing was needed" from "the agent found nothing to do" — and quotes
    what the agent did leave as its last words, never as a finding. Never the generic "name the
    file or behaviour that should change": refining the card is the product owner's."""
    from beeverforge.orchestrator.machine import _changed_nothing

    last = "The totals already round half up in src/report.py; nothing asks for a change."
    code = _changed_nothing(card("x", title="Fix the totals"), "bf/61", account=last)
    document = _changed_nothing(card("x", title="Map the rules to the inputs",
                                     deliverable="document"), "bf/61")
    for text in (code, document):
        assert "\n" not in text and "factory does not perform" not in text
        assert "name the file or behaviour" not in text and "the builder gave no reason" in text
    assert "“Fix the totals”" in code and "requirements" not in code
    assert f"Its last words: “{last}”" in code
    assert "document" in document and "requirements" in document
    assert "It left no account of what it looked at or what it would need." in document


def test_the_builders_finding_and_its_last_words_never_both_speak():
    """With the builder's block the sentence carries the finding and nothing else of its account:
    the block is the account, and quoting the message that ends in it would say it twice."""
    from beeverforge.contracts import parse_missing_material
    from beeverforge.orchestrator.machine import _changed_nothing

    found = parse_missing_material(
        '```json\n{"missing_material": {"needed": "the input rule R3 reads", '
        '"looked": ["documents/rule-catalogue.md"], "unblocks": "the pricing team names it"}}\n```')
    account = "I read the catalogue. Rule R3 names no input. " + found.text
    text = _changed_nothing(card("x", title="Map the rules"), "bf/61", found, account)
    assert found.text in text and text.count("the input rule R3 reads") == 1
    assert "Its last words" not in text and "gave no reason" not in text
    assert "name the file or behaviour" not in text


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
