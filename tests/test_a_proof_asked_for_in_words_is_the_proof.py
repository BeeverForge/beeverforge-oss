"""A proof asked for in words is the proof, and a check never contradicts what the card asks for.

WHAT HAPPENED, live. A person asked for a small configuration change — one value of the project's
manifest and two documents — and said the criteria were "proven by reading". The card was drafted
from the conversation, and the draft had no place for a proof: the words were lost when the card
was written. The start check then decided two of the criteria as `test`, because the manifest is a
YAML file and not under `docs/`. The builder wrote a test to satisfy that, one that asserts the
wording of a comment — and the review marked "only these three files change" as not met, because the
test was a fourth.

THE RULES:
  * the product owner role writes the proof the person asked for, per criterion, on the card they
    confirm; filing it writes `proves_with`; the start check reads it and never replaces it — nor
    the same words written by hand, in a criterion or over the whole card;
  * on a card whose change is configuration or documents ONLY, a criterion nobody named a proof for
    that says what a file holds is proven by READING; behaviour is still a `test`, and a card that
    changes code is decided as it was;
  * a criterion that limits which files change is read off the change, and on such a card no check
    asks for a test file the card does not allow.
"""

# ruff: noqa: F811 — `repo` and `deployment` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts import criteria as c
from beeverforge.contracts.handover import parse_proven_by, without_proven_by
from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.orchestrator.merge_policy import plan_of, should_auto_merge
from beeverforge.product import cards
from beeverforge.product import readiness as r
from beeverforge.review import plan as p
from tests.test_a_card_is_drafted_and_judged_before_the_yes import CONVERSATION, GOOD
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _tracker,
    deployment,
)
from tests.test_a_criterion_is_proven_by_one_of_five import ORDINARY
from tests.test_the_plan_is_verified_not_judged import (
    AUTO,
    BEHAVIOUR,
    GREEN,
    _Answers,
    _result,
    _review,
    _run,
    _Writes,
)
from tests.test_walking_skeleton import repo  # noqa: F401

#: The live card, in neutral words: one value, its comment, two documents, and the limit.
POLICY = "`.beeverforge/project.yaml` has `merge_policy: auto`"
COMMENT = "The comment above it says the factory merges when the checks pass and the proofs hold"
DEPLOY_DOC = "Line 10 of docs/DEPLOY.md states the new policy"
OPS_DOC = "docs/OPERATIONS.md says who merges now"
ONLY = "Only these three files change"
LIVE = (POLICY, COMMENT, DEPLOY_DOC, OPS_DOC, ONLY)
#: A card that changes code and sets a value beside it.
CODE_AND_CONFIG = ("The user list shows when each person last signed in",
                   "`config/app.yaml` has `page_size: 50`")


def _card(*criteria, raw: str = "", **more) -> Ticket:
    return Ticket(**{"id": "#36", "title": "Switch the merge policy", "objective": "Merge alone",
                     "repo": "o/a", "raw": raw, "acceptance_criteria": [
                         AcceptanceCriterion(text=x) if isinstance(x, str) else
                         AcceptanceCriterion(text=x[0], verified_by=x[1]) for x in criteria],
                     **more})


def _proofs(*criteria, **more) -> list[str]:
    return [d.spelled for d in r.proofs_of(_card(*criteria, **more))]


# ── 1. the words, on a criterion ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("words", [
    "The refund endpoint returns 404 — proven by reading",
    "The refund endpoint returns 404, verified by reading the file.",
    "The refund endpoint returns 404 (read it and check)",
    "The refund endpoint returns 404 (proof: reading)",
    "O endpoint responde 404, provado por leitura",
    "O endpoint responde 404; comprovado pela leitura do arquivo",
    "O endpoint responde 404 (leia e confira)",
    "O endpoint responde 404 (prova: leitura)",
])
def test_a_criterion_that_says_it_is_proven_by_reading_is_read_whatever_it_is_about(words):
    [decided] = c.decide([AcceptanceCriterion(text=words)], document=False)

    assert (decided.proof.kind, decided.because) == (c.READING, c.SAID_IN_WORDS)


@pytest.mark.parametrize("words, spelled", [
    ("The total is 3 (proof: test)", "test"), ("The style holds (proof: gate:lint)", "gate:lint"),
    ("A página agrada (prova: manual-verify)", "manual-verify"),
    ("The export lists every row, covered by tests", "test"),
    ("O relatório lista tudo, provado por um teste", "test"),
])
def test_any_proof_of_the_set_can_be_asked_for_on_the_criterion(words, spelled):
    [decided] = c.decide([AcceptanceCriterion(text=words)], document=True)

    assert decided.spelled == spelled


@pytest.mark.parametrize("text", [
    *ORDINARY,
    "The importer is verified by reading 100 rows from the file",
    "The value is confirmed by reading it back from the database",
    "This is not proven by reading: a test covers it",
    "Isto não é provado por leitura, um teste cobre",
    "Only the files changed since the last run are imported",
    "The list shows only the files the user owns",
    "Lists only these three files in the report",
    "Apenas os arquivos do usuário aparecem na lista",
    "The page is read and checked by nobody",
    "The operator can read it to confirm the order",
    "The operator can read it and check the total",
    "The operator can read it and confirm it.",
    "O operador pode ler e confirmar.",
    "O operador pode ler e confirmar o pedido",
    "Depois de ler e conferir o pedido, o operador aprova",
    "When only one file changes the import is skipped",
    "Nothing else changes in the interface",
    "The upload is limited to these three files types",
    "Só mudam os arquivos que o usuário escolheu",
])
def test_the_words_are_not_heard_where_nobody_said_them(text):
    assert c.proof_in_words(text) is None or c.proof_in_words(text).kind != c.READING
    assert not c.limits_the_files(text)


#: Shapes a careless pattern reads in quadratic time or worse, each thousands of characters long.
HOSTILE = ["only " + "a.ae" * 3000, "only " + "a.b, " * 3000 + "x", "only " + "a.b e " * 3000,
           "a" * 20000, "a-" * 9000, "../" * 8000, "the " + "w " * 9000, "(proof: " * 3000,
           "proven by reading the " + " " * 20000 + "x", "proven by reading " * 1500]


@pytest.mark.alone
def test_a_cards_text_is_read_in_time_linear_in_its_size():
    """The text is whoever wrote the card's. Measured in PROCESSOR time: all of these take well
    under a second read once, and any one of them read over and over takes the whole bound."""
    import time

    began = time.process_time()
    for text in HOSTILE:
        c.proof_in_words(text), c.limits_the_files(text), c.proof_for_the_card([text])
        c.about_a_file(text), r.changes_only_text(_card(text, raw=text))
        c.artefacts_named(text), c._only_publishes(text)  # noqa: SLF001
        parse_proven_by(text), without_proven_by(text)
    assert time.process_time() - began < 5


def test_what_the_writer_named_in_the_fence_still_wins():
    [decided] = c.decide([AcceptanceCriterion(text="x, proven by reading", verified_by="test")],
                         document=False)
    assert (decided.spelled, decided.because) == ("test", c.DECLARED)


# ── 2. the words, over the whole card ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("said", [
    "All the criteria are proven by reading.", "Os critérios são provados por leitura.",
    "Proof: reading", "Prova: leitura", "> troca a política, provado por leitura"])
def test_a_card_whose_text_says_it_is_proven_by_reading_is(said):
    raw = f"## What was asked\n\nSwitch it.\n\n{said}\n\n## Acceptance criteria\n\n- x\n"

    proofs = _proofs(BEHAVIOUR, ("The total is 3", "test"), "A regression test shows the total",
                     raw=raw)
    assert proofs == ["reading", "test", "test"], "a criterion that names its own keeps it"


@pytest.mark.parametrize("raw", [
    "", "The bug was verified by reading the log.", "O defeito foi confirmado por leitura do log.",
    "The bug was confirmed by reading it.", "O erro foi conferido por leitura.",
    "The criteria are in the requirement. Reading it first helps.",
    "## Acceptance criteria\n\n- The comment is right, proven by reading\n- x\n"])
def test_a_card_that_says_no_such_thing_of_itself_is_decided_as_before(raw):
    assert _proofs(BEHAVIOUR, raw=raw) == ["test"]


# ── 3. a card that changes only configuration or documents ─────────────────────────────────────

def test_the_live_card_is_read_and_asks_for_no_test():
    decided = r.proofs_of(_card(*LIVE))

    assert [d.spelled for d in decided] == ["reading"] * 5, [(d.spelled, d.because)
                                                              for d in decided]
    ends = r.how_it_ends(_card(*LIVE), decided)
    assert "a test" not in ends and "criteria 1, 2, 3, 4 and 5 met in the change it makes" in ends


@pytest.mark.parametrize("behaviour", [
    "The pipeline passes with the new value", "The configuration is loaded at startup",
    "`config/app.yaml` is valid and the service starts with it", "A build with it exits 0",
    "O serviço carrega a configuração nova", "Os testes passam com o valor novo"])
def test_behaviour_is_still_a_test_on_a_card_that_changes_only_configuration(behaviour):
    assert _proofs(POLICY, behaviour, ONLY)[1] == "test"


@pytest.mark.parametrize("says", [
    "O comentário explica que a fábrica integra quando as verificações passam",
    "A chave `merge_policy` passa a ser `auto`", "The timeout value is 30",
    "In `deploy/app.toml` the region reads `eu-west`", "It says why"])
def test_what_a_file_holds_is_read_on_such_a_card(says):
    assert _proofs(POLICY, says, ONLY)[1] == "reading"


def test_a_card_with_no_limit_is_such_a_card_only_when_every_criterion_is_about_a_file():
    assert _proofs(POLICY, COMMENT, DEPLOY_DOC) == ["reading"] * 3
    assert _proofs(POLICY, "The factory merges by itself")[1] == "test"


def test_a_card_that_changes_code_is_decided_as_it_was():
    assert _proofs(*CODE_AND_CONFIG) == ["test", "test"], "a value named beside a behaviour"
    limited = ("`app/refunds.py` rounds half up", "Only app/refunds.py changes")
    assert _proofs(*limited) == ["test", "reading"]
    both = ("`config/app.yaml` has `rounding: half_up`", "The value in app/refunds.py is that one",
            "Only config/app.yaml and app/refunds.py change")
    assert _proofs(*both) == ["test", "test", "reading"], "a file of code is in the change"
    assert _proofs(*both[::2], raw="## Context\n\nIt is read in app/refunds.py.\n")[0] == "test"


def test_configuration_a_card_puts_out_of_scope_is_not_what_it_changes():
    raw = "## Out of scope\n\nThe code that reads it, app/policy.py, stays.\n\n- app/policy.py\n"

    assert _proofs(*LIVE, raw=raw, out_of_scope=["app/policy.py"]) == ["reading"] * 5


# ── 4. a limit on the files is never contradicted ──────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    ONLY, "Only `a.yaml`, `b.md` and `c.md` are changed", "No other file is changed.",
    "Only these three files (project.yaml, DEPLOY.md, OPERATIONS.md) are altered",
    "Only the three files listed change", "The change is limited to these three files",
    "No files other than these three are changed", "No file besides these changes",
    "Só mudam estes três arquivos", "Só estes três arquivos (a.yaml, b.md) são alterados",
    "A mudança altera apenas estes arquivos", "Nenhum arquivo além destes é alterado",
    "The change touches only docs/DEPLOY.md", "Nothing else changes",
    "Só estes três arquivos mudam", "Apenas estes ficheiros são alterados",
    "Nenhum outro arquivo é alterado", "Nada mais muda"])
def test_a_criterion_that_limits_the_files_is_read_off_the_change(text):
    assert c.limits_the_files(text)
    for document in (False, True):
        [decided] = c.decide([AcceptanceCriterion(text=text)], document=document)
        assert (decided.proof.kind, decided.because) == (c.READING, c.THE_FILES_IT_CHANGES)


def test_a_limited_card_leaves_room_for_the_test_it_lists_itself():
    assert c.leaves_no_room_for_a_test(_card(BEHAVIOUR, ONLY))
    assert not c.leaves_no_room_for_a_test(_card(BEHAVIOUR))
    assert not c.leaves_no_room_for_a_test(
        _card(BEHAVIOUR, "Only app/refunds.go and app/refunds_test.go change"))
    assert not c.leaves_no_room_for_a_test(
        _card(BEHAVIOUR, "Only these two files change", in_scope=["app/a.py", "tests/test_a.py"]))
    for own in ("No other file is changed, except its tests",
                "Nenhum outro arquivo é alterado, fora os testes"):
        assert c.limits_the_files(own) and not c.leaves_no_room_for_a_test(_card(BEHAVIOUR, own))


@pytest.mark.parametrize("named, changed", [(None, False), (None, None), ([], False)])
def test_the_end_asks_for_no_test_the_card_does_not_allow(named, changed):
    limited = _result(["test"], _review("passed"), tests_changed=changed, named_tests=named,
                      files_limited=True)

    plan = plan_of(limited)
    assert not plan.holds and plan.repairable == ()
    assert "gate:test" in plan.proven[0][1] and "limits the files" in plan.proven[0][1]
    assert should_auto_merge(AUTO, limited)
    free = limited.model_copy(update={"files_limited": False})
    assert not should_auto_merge(AUTO, free)


def test_a_limited_cards_test_still_needs_its_gates_and_a_name_that_is_true():
    from beeverforge.contracts.run import NamedTest

    red = [v.model_copy(update={"passed": False, "exit_code": 1}) for v in GREEN]
    gone = [NamedTest(criterion=1, test="tests/gone.py", found=False)]

    assert p.verify(["test"], validations=red, named=[], files_limited=True).not_proven == (
        (0, p.GATES_FAILED),)
    assert p.verify(["test"], validations=GREEN, named=gone, files_limited=True).not_proven == (
        (0, p.NAMED_MISSING),)


def test_a_limited_card_with_a_test_proof_merges_with_no_extra_file_and_no_repair(repo, tmp_path):
    """Through the real run: the live conflict, where the builder was sent to add a fourth file."""
    card = _card((BEHAVIOUR, "test"), (ONLY, "reading"))
    agent = _Writes({"settings.yaml": "a: 1\n"})

    runner, result = _run(repo, tmp_path, card, agent, _Answers({1: "passed", 2: "passed"}))

    assert agent.repairs == [] and runner.forge.merged, result.note
    assert result.files_limited
    assert result.review.acceptance[0].executed_by == "test", "the verdict says the same"


def test_the_builder_of_a_limited_card_is_told_to_add_no_file():
    from beeverforge.adapters.agent.base import proofs_section

    limited = "\n".join(proofs_section(_card((BEHAVIOUR, "test"), (ONLY, "reading")),
                                       name_the_tests=True))
    free = "\n".join(proofs_section(_card((BEHAVIOUR, "test")), name_the_tests=True))

    assert "limits which files change" in limited and "must add" not in limited
    assert "write or extend" not in limited and "Where a test already there proves one" in limited
    assert "is not proven" not in limited and "write or extend" in free
    assert "limits which files change" not in free


def _rehearsed(card, *steps):
    """`steps` planned for `card` by a rehearsal, as the platform verifies and hands them on."""
    from beeverforge.product import contract
    from beeverforge.runtime import rehearsal

    tree = {"docs/DEPLOY.md", "docs/OPERATIONS.md", ".beeverforge/project.yaml", "tests"}
    reach = contract.Reach(code=lambda path: path in tree, code_commit="c0ffee",
                           gates=("test: pytest -q",))
    read = rehearsal.verify(rehearsal.parse({"plan": list(steps)}), card, reach)
    return read, rehearsal.render(read.steps, card)


def test_the_rehearsals_plan_never_sends_the_builder_to_add_a_file_the_card_does_not_allow():
    """The plan is handed to the builder as verified, to be followed: the one of the live card said
    to create the test that broke it."""
    test = "new test: tests/test_merge_policy.py"
    steps = [{"criterion": n, "check": test, "changes": ["docs/DEPLOY.md"],
              "creates": ["tests/test_merge_policy.py"]} for n in range(1, 6)]

    read, plan = _rehearsed(_card(*LIVE), *steps)
    assert not read.missing, [m.needed for m in read.missing]
    assert "tests/" not in plan and "change: `docs/DEPLOY.md`" in plan
    assert plan.count("proven by: reading") == 5

    limited, kept = _card((BEHAVIOUR, "test"), (ONLY, "reading")), {
        "criterion": 1, "check": test, "creates": ["tests/test_merge_policy.py", "docs/new.md"]}
    read, plan = _rehearsed(limited, kept, {"criterion": 2, "check": "reading"})
    assert "tests/" not in plan and "proven by: test" in plan and "`docs/new.md`" in plan
    assert not read.missing, [m.needed for m in read.missing]

    _read, free = _rehearsed(_card((BEHAVIOUR, "test")), kept)
    assert "create: `tests/test_merge_policy.py`" in free and test in free


# ── 5. from the person's words to the fence ────────────────────────────────────────────────────

def _drafted(proves_with, done_when=("The policy is `auto`", "The comment is right")) -> dict:
    return {**GOOD, "done_when": list(done_when), "proves_with": proves_with}


def test_the_role_is_asked_for_the_proof_the_person_asked_for_and_never_its_own():
    said = " ".join(cards.draft_prompt(
        conversation=CONVERSATION, request="x", reply="", intake="", title="", template="t",
        feedback=[]).split())

    assert "`proves_with`: one entry per `done_when`" in said
    assert "provado por leitura" in said and "read it and check" in said
    assert 'leave "" where they said nothing' in said and '"proves_with": [str]' in said


@pytest.mark.parametrize("language, shown", [
    ("en", "- The policy is `auto` (proof: reading)"),
    ("pt-BR", "- The policy is `auto` (prova: leitura)")])
def test_the_proof_is_on_the_card_the_person_confirms(language, shown):
    card = cards.CardDraft.from_answer(_drafted(["reading", ""]))
    body = cards.render(card, cards.load_template("", "ticket", language), language=language)

    assert shown in body.splitlines() and "- The comment is right" in body.splitlines()


def test_an_empty_criterion_goes_with_its_own_proof_and_shifts_nobody_elses():
    card = cards.CardDraft.from_answer(_drafted(["test", "", "reading"],
                                                ["The total is 3", " ", "The comment is right"]))

    assert list(zip(card.done_when, card.proves_with, strict=True)) == [
        ("The total is 3", "test"), ("The comment is right", "reading")]


def test_words_already_in_the_criterion_are_not_said_twice():
    card = cards.CardDraft.from_answer(_drafted(
        ["reading", "reading"], ["The policy is auto, proven by reading", "The comment is right"]))
    body = cards.render(card, cards.load_template("", "ticket", "en"), language="en")

    assert "- The policy is auto, proven by reading" in body.splitlines()


def test_a_proof_that_is_not_one_of_the_five_is_sent_back_to_the_writer():
    card = cards.CardDraft.from_answer(_drafted(["by looking hard", ""]))
    body = cards.render(card, cards.load_template("", "ticket", "en"), language="en")

    found = cards.floor(card, body, request="x", conversation=CONVERSATION)
    assert [q.kind for q in found if getattr(q, "kind", "") == "proof_unknown"] == ["proof_unknown"]
    for language in ("en", "pt-BR"):
        assert cards.review_said(
            [q for q in found if q.kind == "proof_unknown"], None, language)[0]


@pytest.mark.parametrize("kind", ["ticket", "defect"])
def test_filing_the_confirmed_card_writes_the_proofs_the_person_asked_for(deployment, kind):
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.authoring import defect_body, ticket_body

    card = cards.CardDraft.from_answer(_drafted(["reading", ""]))
    shown = cards.render(card, cards.load_template("", kind, "pt-BR"), language="pt-BR")
    if kind == "ticket":
        body = ticket_body(described="d", reported_by=ASKER, source="s", card=shown)
    else:
        body = defect_body(restated="d", reported_by=ASKER, severity="", source="s",
                           requirement=None, requirement_path="", docs_repo="", card=shown)

    read = parse_ticket_body(id="#1", title="t", body=body, repo="o/a")
    assert [x.verified_by for x in read.acceptance_criteria] == ["reading", None]
    assert read.requester == ASKER, "the card's other facts were lost"
    plain = ticket_body(described="d", reported_by=ASKER, source="s", card="## x\n\ny\n")
    assert "proves_with" not in plain, "a card nobody asked a proof for reads as it did"


def test_the_start_check_writes_the_rest_and_never_replaces_the_persons(deployment):
    """The card of the conversation, filed, then its start check — over the real board."""
    from beeverforge.contracts import Manifest
    from beeverforge.product import criterion_kinds
    from beeverforge.product.authoring import ticket_body

    card = cards.CardDraft.from_answer(_drafted(["reading", ""], [BEHAVIOUR, "The total is 3"]))
    body = ticket_body(described="d", reported_by=ASKER, source="s", card=cards.render(
        card, cards.load_template("", "ticket", "en"), language="en"))
    tracker = _tracker(deployment)
    ref = tracker.create_ticket(title="Refunds", body=body, requester=ASKER).lstrip("#")

    written = criterion_kinds.written_on_the_card(
        deployment, ref, tracker=tracker, manifest=Manifest(validate={"test": "pytest -q"}))

    assert written == ["reading", "test"]
    assert [x.verified_by for x in tracker.get_ticket(ref).acceptance_criteria] == written


def test_a_corrected_criterion_keeps_its_own_proof_and_gives_it_to_no_other():
    """The fence is read by position: a correction that drops the first criterion would hand its
    proof to the second."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.product.authoring import proofs_follow_their_criteria

    def body(*criteria, fence=""):
        return (f"---\nrequester: ana\n{fence}---\n## Acceptance criteria\n\n"
                + "\n".join(f"- {x}" for x in criteria) + "\n")

    before = body("The total is 3", "The comment is right", fence='proves_with: ["test", "reading"]\n')
    after = body("The comment is right", "A new one", "It is so, proven by reading",
                 fence='proves_with: ["test", "reading"]\n')

    read = parse_ticket_body(id="#1", title="t", repo="r",
                             body=proofs_follow_their_criteria(before, after))
    assert [x.verified_by for x in read.acceptance_criteria] == ["reading", None, "reading"]
    plain = body("x")
    assert proofs_follow_their_criteria(plain, plain) == plain
    said = body("It is so, proven by reading", fence='proves_with: ["test"]\n')
    assert 'proves_with:\n- test\n' in proofs_follow_their_criteria(said, said), (
        "what the card names for a criterion comes before its words, here as at the start")
