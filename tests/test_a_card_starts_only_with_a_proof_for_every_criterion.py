"""A card starts only when every criterion has a proof this project can run — written on the card,
with how the card will end (proof at the source, part 2).

WHAT HAPPENED. The start check refused a criterion only when it NAMED a gate the project lacked, or
looked like a screen with no browser gate; a criterion that named nothing passed in silence. So
"ready" never meant "provable", and a person learned at the END that they would be asked.

THE RULE PINNED HERE.

  1. Each criterion's proof: named by its writer, else decided (`readiness.proofs_of`) — on what
     the card delivers, a document recognised by its own words too ("a written assessment", "a
     document in the repository's docs").
  2. Achievable now: `test` needs a gate that runs tests; `gate:<name>` that gate; `reading` a
     document the card delivers; `after-merge` a watched pipeline; `manual-verify` an acceptance.
     A criterion nothing can prove is NOT READY — the card's content, refined with the product
     owner; a project that cannot run a proof is a PROJECT GAP — the operators', never the
     requester's; what a run does or leaves, in a project that runs no check, is not provable.
  3. The proofs are written on EVERY card that starts, through its door, and its one comment says
     how the card will end — "merges by itself when the project's tests pass and its change adds
     or changes a test", "will wait for <requester> to verify criterion 2 by hand".
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts import criteria as c
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product import readiness as r
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _board,
    _history,
    _tracker,
    deployment,
)

TESTS = "test: pytest -q"
LINT = "lint: ruff check ."
BEHAVIOUR = "The refund endpoint returns 404 for an unknown order"
DEPLOYED = "After the merge the refunds page is deployed to staging"
RUN_LEAVES = "One run of the pipeline on main publishes refunds.json as a pipeline artifact"
JUDGED = "The refunds page looks good on a phone"


def card(*criteria, title="Refunds", objective="Refund an order.", raw="", delivers=None,
         manual_verify=False, accepted_by=None) -> Ticket:
    items = [AcceptanceCriterion(text=x) if isinstance(x, str)
             else AcceptanceCriterion(text=x[0], verified_by=x[1]) for x in criteria]
    return Ticket(id="#7", title=title, objective=objective, repo="o/shop", raw=raw,
                  acceptance_criteria=items, delivers=delivers, manual_verify=manual_verify,
                  manual_verify_accepted_by=accepted_by)


def kinds(problems):
    return [p.kind for p in problems]


# ── 1. the proofs, from the card ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("words", [
    "A written assessment, citing the refunds module, states whether the queue can be reused",
    "A document in the repository's docs maps each refund rule to its input",
    "The decision tables list every refund rule",
    "The review package contains the rule catalogue",
])
def test_a_card_that_writes_a_document_is_known_by_its_own_words(words):
    assert r.delivers_a_document(card(words))
    assert r.proofs_of(card(words))[0].proof == c.Proof(c.READING)


def test_a_card_that_delivers_code_is_not_a_document_card():
    assert not r.delivers_a_document(card(BEHAVIOUR, "Each refund shows its amount"))
    assert [d.proof.kind for d in r.proofs_of(card(BEHAVIOUR))] == [c.TEST]


def test_what_the_start_check_writes_keeps_what_was_named_and_spells_what_it_decided():
    named = card(BEHAVIOUR, (DEPLOYED, "gate:lint"))

    assert r.proofs_to_write(named) == ["test", "gate:lint"]
    assert r.proofs_to_write(card((BEHAVIOUR, "new test: tests/t.py"))) is None, "all named"
    assert r.proofs_to_write(card(BEHAVIOUR, JUDGED)) is None, "an undecided card writes nothing"
    assert r.proofs_to_write(card((BEHAVIOUR, "check"))) == ["test"], (
        "the platform's own legacy word is decided again")


# ── 2. achievable in this project now ───────────────────────────────────────────────────────────

def test_a_card_whose_every_proof_the_project_can_run_is_ready():
    assert r.readiness(card(BEHAVIOUR, DEPLOYED), gates=[TESTS, LINT], watch=True) == []


def test_a_criterion_nothing_can_prove_is_not_ready_and_says_which_and_the_five_choices():
    [problem] = r.readiness(card(BEHAVIOUR, JUDGED), gates=[TESTS], watch=True)

    from beeverforge.product.contract import _READINESS_OWNERS, PRODUCT_OWNER

    assert problem.kind == r.NO_PROOF
    assert problem.kind in r.START_BLOCKS and problem.kind in r.WRITE_REFUSES
    assert _READINESS_OWNERS[r.NO_PROOF][0] == PRODUCT_OWNER, "the card's content"
    assert "looks good" in problem.text and "a person's judgement" in problem.text
    # READ OFF ITS PROSE: a suspicion at a door, the card rehearsed; its writer is told
    assert problem.inferred and not r.stops_the_start(problem)
    for choice in ("`test`", "`gate:<name>`", "`reading`", "`after-merge", "`manual-verify`"):
        assert choice in problem.text


def test_a_proof_that_is_not_one_of_five_is_not_ready():
    [problem] = r.readiness(card((BEHAVIOUR, "verified by eye")), gates=[TESTS])

    assert problem.kind == r.NO_PROOF and "verified by eye" in problem.text
    assert not r.stops_the_start(problem), "a check in free words: the card is rehearsed"
    assert r.readiness(card((BEHAVIOUR, "lint")), gates=[TESTS, LINT]) == [], (
        "a gate named by its bare name is that gate")


def test_a_declared_reading_needs_a_review_the_project_runs_and_nothing_else():
    """A READING IS READ BY THE REVIEW — of the document the card delivers, of a file it names
    (`read: <path>`, held to the file by the door's contract), or of the change itself."""
    assert r.readiness(card((BEHAVIOUR, "reading")), gates=[TESTS], review=True) == []
    assert r.readiness(card((BEHAVIOUR, "read: the change")), gates=[TESTS]) == []
    [problem] = r.readiness(card((BEHAVIOUR, "reading")), gates=[TESTS], review=False)

    assert problem.kind == r.PROJECT_GAP and problem.causes == (r.NO_REVIEW,)
    assert r.stops_the_start(problem), "the card names a reading nothing will do"


def test_a_test_no_gate_runs_is_a_project_gap_for_the_operators():
    from beeverforge.contracts import refinement
    from beeverforge.product.contract import _READINESS_OWNERS, OPERATORS

    [declared] = r.readiness(card((BEHAVIOUR, "test")), gates=[LINT])
    [decided] = r.readiness(card(BEHAVIOUR), gates=[LINT])

    for problem in (declared, decided):
        assert problem.kind == r.PROJECT_GAP and problem.kind in r.START_BLOCKS
        assert problem.kind not in r.WRITE_REFUSES, "never the writer's to redraft"
        assert "runs tests" in problem.text and "nothing is asked of the requester" in problem.text
    assert _READINESS_OWNERS[r.PROJECT_GAP] == (OPERATORS, refinement.PLATFORM_CAPABILITY)
    assert r.stops_the_start(declared), "the card names a test no gate of the project runs"
    assert not r.stops_the_start(decided), "a test DECIDED from its words is a suspicion"
    assert kinds(r.readiness(card(BEHAVIOUR), gates=[])) == [r.NO_GATES_KNOWN], (
        "a manifest with no gate at all is unknown data: a warning, as it always was")
    assert r.NO_GATES_KNOWN not in r.START_BLOCKS


def test_something_seen_after_the_merge_needs_a_watched_pipeline():
    [problem] = r.readiness(card(DEPLOYED), gates=[TESTS], watch=False)

    assert problem.kind == r.PROJECT_GAP and "post_merge_deploy" in problem.text
    assert r.readiness(card(DEPLOYED), gates=[TESTS], watch=True) == []
    assert r.readiness(card(DEPLOYED), gates=[TESTS], watch=None) == [], "not asked: not judged"


def test_what_a_run_leaves_needs_a_check_the_project_can_run_or_it_is_not_provable():
    assert r.readiness(card(RUN_LEAVES), gates=[TESTS], watch=True) == [], (
        "a check that fails without it, run by the tests")
    [problem] = r.readiness(card(RUN_LEAVES), gates=[LINT], watch=True)
    assert problem.kind == r.NO_PROOF, "nothing could run the check the builder would add"
    assert "a green run alone does not prove" in problem.text


def test_what_is_not_known_is_not_judged():
    assert r.readiness(card(BEHAVIOUR, DEPLOYED), gates=None, watch=None) == []


def test_a_named_gate_the_project_lacks_is_still_no_check():
    [problem] = r.readiness(card((BEHAVIOUR, "gate:e2e")), gates=[TESTS])

    assert problem.kind == r.NO_CHECK


def test_a_project_gap_says_what_the_project_lacks_in_the_persons_language():
    [gap] = r.readiness(card(BEHAVIOUR), gates=[LINT])

    assert gap.causes == (r.NO_TEST_GATE,)
    assert r.said(gap, "en").endswith("(no gate of the project runs tests)")
    assert r.said(gap, "pt-BR").endswith("(nenhuma verificação do projeto roda os testes)")


def test_every_new_kind_is_said_in_both_languages():
    for kind in (r.NO_PROOF, r.PROJECT_GAP, r.NO_PROOF_NAMED):
        problem = r.Problem(kind, "x", ("“the total is 3”",))
        assert "the total is 3" in r.said(problem, "en")
        assert "the total is 3" in r.said(problem, "pt-BR")
        assert r.said(problem, "en") != r.said(problem, "pt-BR")


# ── 3. how the card will end, said at its start ─────────────────────────────────────────────────

def test_a_card_that_merges_by_itself_is_told_so_and_that_nobody_is_asked():
    said = r.how_it_ends(card(BEHAVIOUR, DEPLOYED, "The refund total is 3"), pipeline="deploy")

    assert said.startswith("It merges by itself when the project's tests pass and each criterion "
                           "proven by them has a test that is there and ran (criteria 1 and 3)")
    assert "criterion 2 is confirmed after the merge by the deploy run" in said
    assert said.endswith("nobody is asked.")


def test_the_test_proof_is_said_as_what_is_checked_one_test_per_criterion():
    """CHANGED 2026-12-13: the end looks for the test named for EACH criterion, so the card says
    that, and no more — that its change must add one is no longer asked (a test already there may
    prove it)."""
    said = r.how_it_ends(card(BEHAVIOUR, "The refund total is 3"))

    assert "each criterion proven by them has a test that is there and ran (criteria 1 and 2)" in \
        said
    assert "adds or changes" not in said
    assert "cada critério provado por eles tiver um teste que existe e foi executado" in \
        r.how_it_ends(card(BEHAVIOUR), language="pt-BR")


def test_a_card_a_person_verifies_says_who_will_be_asked_at_the_start():
    said = r.how_it_ends(card(BEHAVIOUR, (JUDGED, "manual-verify")), requester="Ana")

    assert said == "It will wait for Ana to verify criterion 2 by hand."


def test_a_project_whose_policy_is_human_says_a_person_merges():
    said = r.how_it_ends(card(BEHAVIOUR), policy="human")

    assert said.startswith("A person merges it, as this project's merge policy says, once")


def test_what_a_run_leaves_is_said_to_need_a_check_that_fails_without_it():
    said = r.how_it_ends(card(RUN_LEAVES))

    assert "Criterion 1 claims what a run does or leaves (refunds.json)" in said
    assert "a pipeline step or a test that fails without it" in said


def test_a_card_with_an_undecided_proof_has_no_ending_to_say():
    assert r.how_it_ends(card(BEHAVIOUR, JUDGED)) == ""
    assert r.how_it_ends(card()) == ""


def test_the_ending_is_said_in_portuguese_and_portugal_reads_its_own():
    br = r.how_it_ends(card(BEHAVIOUR, DEPLOYED), pipeline="deploy", language="pt-BR")

    assert br.startswith("Entra sozinho (merge) quando os testes do projeto passarem")
    assert "ninguém é consultado" in br
    assert r.how_it_ends(card(BEHAVIOUR), language="pt-PT")


# ── 4. the start check writes the proofs on every card, through its door ───────────────────────

def _queued(project, *criteria, title="Add refunds") -> str:
    body = ("## Objective\n\nRefund an order.\n\n## Acceptance criteria\n\n"
            + "\n".join(f"- [ ] {x}" for x in criteria) + "\n")
    ref = _tracker(project).create_ticket(title=title, body=body, requester=ASKER)
    _board(project).set_column(issue=ref, issue_url="", name="TO-DO")
    return ref.lstrip("#")


def test_the_start_check_writes_the_proofs_on_a_card_that_delivers_code(deployment):
    from beeverforge.contracts import Manifest
    from beeverforge.product import criterion_kinds

    ref = _queued(deployment, BEHAVIOUR, DEPLOYED)
    manifest = Manifest(validate={"test": "pytest -q"}, merge_policy="auto",
                        post_merge_deploy={"workflow": "deploy"})

    written = criterion_kinds.written_on_the_card(deployment, ref, tracker=_tracker(deployment),
                                                  manifest=manifest)

    assert written == ["test", "after-merge: run"]
    ticket = _tracker(deployment).get_ticket(ref)
    assert [x.verified_by for x in ticket.acceptance_criteria] == written
    rows = _history(deployment, ref).rows
    assert rows[-1].event == "edited"
    note = str(rows[-1].facts.get("note") or "")
    assert "1 test · 2 after-merge: run" in note
    assert "It merges by itself when" in note and "by the deploy run" in note
    assert criterion_kinds.written_on_the_card(deployment, ref, tracker=_tracker(deployment),
                                               manifest=manifest) == [], "written once"


def _told(monkeypatch) -> list[tuple[str, str]]:
    told: list[tuple[str, str]] = []

    class _Notifier:
        def notify(self, *, message, level="info", **_k):
            told.append((level, message))

    monkeypatch.setattr("beeverforge.factory.notifier_for_project", lambda project: _Notifier())
    return told


def _ticket(*criteria) -> Ticket:
    from tests.test_a_card_starts_only_when_it_is_ready import card as ready_card

    return ready_card(*criteria, id="#61", title="Add refunds")


def test_a_card_that_starts_has_its_proofs_and_its_ending_written_through_its_door(
        tmp_path, monkeypatch):
    """THROUGH THE REAL PRE-FLIGHT: the start check, the sizer, the write."""
    from tests.test_a_card_starts_only_when_it_is_ready import _preflight

    sized: list = []
    verdict, _t, moved = _preflight(tmp_path, monkeypatch, _ticket(BEHAVIOUR, DEPLOYED),
                                    sized=sized, gates="  test: pytest -q\npost_merge_deploy:\n"
                                                       "  workflow: deploy")

    assert verdict.verdict == "fit" and sized == [1]
    [(ref, event, facts)] = [p for p in moved if p[1].name != "SIZED"]
    assert ref.lstrip("#") == "61" and event.name == "EDITED" and facts["annotated"] is True
    assert "1 test · 2 after-merge: run" in facts["note"]
    assert "confirmed after the merge by the deploy run" in facts["note"]


def test_a_project_whose_gates_run_no_test_tells_the_operators_and_asks_nobody(
        tmp_path, monkeypatch):
    """THROUGH THE REAL PRE-FLIGHT: a project gap is not the card's content — it is not sent back
    to the product owner, nothing is put to the requester, and it never reaches the sizer."""
    from tests.test_a_card_starts_only_when_it_is_ready import _preflight

    told = _told(monkeypatch)
    sized: list = []
    verdict, tracker, _moved = _preflight(tmp_path, monkeypatch, _ticket((BEHAVIOUR, "test")),
                                          sized=sized, gates="  lint: ruff check .")

    assert verdict.verdict == "not_ready" and sized == []
    assert verdict.cause == "platform-capability", "a capability this deployment lacks"
    assert tracker.put_to_the_product_owner == [], "the product owner is not asked"
    assert told and "no gate of the project runs tests" in told[0][1], "the operators are told"


@pytest.mark.parametrize("declares, starts", [(False, False), (True, True)])
def test_something_seen_after_the_merge_starts_only_where_a_pipeline_is_watched(
        tmp_path, monkeypatch, declares, starts):
    from tests.test_a_card_starts_only_when_it_is_ready import _preflight

    _told(monkeypatch)
    watch = "\npost_merge_deploy:\n  workflow: deploy" if declares else ""
    verdict, _t, _m = _preflight(tmp_path, monkeypatch, _ticket((DEPLOYED, "after-merge")),
                                 sized=[], gates="  test: pytest -q" + watch)

    assert (verdict.verdict == "fit") is starts
    if not starts:
        assert "watches no pipeline after the merge (post_merge_deploy)" in verdict.reasons


def test_a_criterion_read_off_its_prose_as_undecided_is_a_suspicion_and_the_card_goes_on(
        tmp_path, monkeypatch):
    """THE DOOR'S RULE, ONE FOR EVERY KIND: what a pattern read off a card's prose is a suspicion
    at a door — the card is rehearsed, never refused for it. A criterion read as a person's
    judgement is such a reading; the card starts, nothing is written for the undecided proof, and
    its end holds it and counts the escape (`runtime/escapes.py`)."""
    from tests.test_a_card_starts_only_when_it_is_ready import _preflight

    verdict, tracker, moved = _preflight(tmp_path, monkeypatch, _ticket(BEHAVIOUR, JUDGED),
                                         sized=[])

    assert verdict.verdict == "fit"
    assert tracker.put_to_the_product_owner == [] and _moved(moved) == []


def _moved(parked):
    """The door's moves, without its annotation of a card that starts or the sizer's record-only
    `sized` row (#508)."""
    return [p for p in parked
            if not (p[2] or {}).get("annotated") and p[1].name != "SIZED"]


def test_with_the_manifest_out_of_reach_a_card_is_not_checked_never_ready_nor_without_proof(
        deployment):
    """THROUGH THE REAL `judge`: the proofs depend on the project's gates, so with the manifest
    out of reach the card is "not checked" — left out of what was judged — never cleared and never
    "no proof"."""
    from beeverforge.techlead import sight

    cards = [card(BEHAVIOUR), card((BEHAVIOUR, "verified by eye")), card(JUDGED)]
    judged: set[str] = set()

    out, asked = sight.judge(deployment, cards, judged=judged)

    assert asked and judged == set(), "nothing could be judged: nothing is called ready"
    assert all(v is None for v in out.values()), "and nothing is called stopped"


def test_a_card_whose_proofs_were_all_named_is_told_how_it_ends_once(deployment, monkeypatch):
    from beeverforge.contracts import Manifest
    from beeverforge.runtime.temporal import activities

    said: list[str] = []
    monkeypatch.setattr(activities, "_say_on_the_card",
                        lambda project, tracker, ref, sentence: said.append(sentence))
    body = ("---\nproves_with: [\"gate:test\"]\n---\n## Objective\n\nRefund.\n\n"
            "## Acceptance criteria\n\n- [ ] " + BEHAVIOUR + "\n")
    ref = _tracker(deployment).create_ticket(title="Add refunds", body=body, requester=ASKER)

    activities._say_how_it_ends(deployment, _tracker(deployment), ref,  # noqa: SLF001
                                Manifest(validate={"test": "pytest -q"}, merge_policy="auto"))

    assert said and said[0].startswith("Before this card starts: It merges by itself when the "
                                       "gate test passes (criterion 1)")


# ── the builder is told each proof ──────────────────────────────────────────────────────────────

def test_the_builders_brief_says_how_each_criterion_is_proven():
    from beeverforge.adapters.agent.base import proofs_section

    lines = proofs_section(card((BEHAVIOUR, "test"), (RUN_LEAVES, "test"), (DEPLOYED, "after-merge"),
                                ("The ADR says why", "reading")))

    assert lines[1] == "### How each criterion is proven — fixed before this card started"
    assert lines[2].startswith("- criterion 1: proven by the project's tests: your change must "
                               "add or change a test")
    assert "fails without it" in lines[3] and "fails without it" not in lines[2]
    assert "after the merge" in lines[4] and "reading what you change against it" in lines[5]
    assert proofs_section(card(BEHAVIOUR)) == [], "a card with no proof reads as it did"


@pytest.mark.parametrize("words", [
    "The API returns the order document id",
    "The request's documents are stored with the request",
    "Um documento é anexado ao pedido",
    "The written answer of the requester is kept",
    "The table of refunds lists every refund",
])
def test_a_code_card_is_not_taken_for_one_that_writes_a_document(words):
    assert not r.delivers_a_document(card(words))
