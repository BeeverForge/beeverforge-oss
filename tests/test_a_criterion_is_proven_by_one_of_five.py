"""Every criterion's proof is one of five, named by its writer or decided from its text (proof at the
source, part 1).

WHAT HAPPENED. Of the hundred criteria of fourteen cards that reached their merge in three days,
eighty-seven named no proof, and the start check told every card "ready". At the end a reviewing
model's "unknown: nothing executed this" held seven of them for a business person — and two
readings of one unchanged pull request gave different answers.

THE RULE PINNED HERE. A proof is an oracle and a moment, from a CLOSED set: `test`, `gate:<name>`,
`reading`, `after-merge[:what]`, `manual-verify`.

  1. A writer's words are read into it: `new test: <path>` is a test; words that are not a proof of
     the set are SAID (`UNRECOGNISED`), never guessed; the platform's own legacy `check` is decided
     again.
  2. A criterion nobody named is decided DETERMINISTICALLY and conservatively: behaviour is a
     `test`; the content of a document the card delivers a `reading`; the default branch's run, its
     artefacts or a deployed environment `after-merge`. A criterion that asks for a person's
     judgement is UNDECIDED — never silently a pass.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts import criteria as c
from beeverforge.contracts.ticket import AcceptanceCriterion

# ── 1. a writer's words, read ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("said, kind, what", [
    ("gate:lint", c.GATE, "lint"),
    ("gate: `e2e`", c.GATE, "e2e"),
    ("new test: tests/test_totals.py", c.TEST, "tests/test_totals.py"),
    ("a new test: tests/test_totals.py (the sum)", c.TEST, "tests/test_totals.py"),
    ("test", c.TEST, ""),
    ("tests/orders/test_refunds.py", c.TEST, "tests/orders/test_refunds.py"),
    ("reading", c.READING, ""),
    ("read against the document", c.READING, ""),
    ("after-merge", c.AFTER_MERGE, ""),
    ("after-merge: orders.json", c.AFTER_MERGE, "orders.json"),
    ("after merge: the staging environment", c.AFTER_MERGE, "the staging environment"),
    ("manual-verify", c.MANUAL_VERIFY, ""),
    ("após o merge: imagem", c.AFTER_MERGE, "imagem"),
])
def test_a_named_proof_is_read_into_the_set(said, kind, what):
    proof = c.parse(said)

    assert proof == c.Proof(kind, what)
    assert c.parse(proof.spelled) == proof, "what the card carries reads back the same"


def test_only_after_merge_happens_after_the_merge():
    assert c.Proof(c.AFTER_MERGE).moment == c.AFTER_THE_MERGE
    assert {c.Proof(k).moment for k in c.PROOFS if k != c.AFTER_MERGE} == {c.BEFORE_THE_MERGE}
    assert c.PROOFS == (c.TEST, c.GATE, c.READING, c.AFTER_MERGE, c.MANUAL_VERIFY)


@pytest.mark.parametrize("said", ["verified by eye", "human review of the document",
                                  "the product owner looks at it", "ok", "review the output",
                                  "a review of the document by ana"])
def test_words_that_are_not_a_proof_are_said_never_guessed(said):
    named = c.declared(said)

    assert c.parse(said) is None
    assert named == c.Decided(None, c.UNRECOGNISED, said=said)
    assert named.spelled == ""


def test_nothing_named_and_the_platforms_own_legacy_word_are_decided_again():
    assert c.declared("") is None and c.declared(None) is None
    assert c.declared("check") is None, "the start check of 2026-12-12 wrote it, no writer did"


def test_a_declaration_is_read_by_its_first_clause_and_the_rest_is_said():
    named = c.declared("new test: tests/test_record.py (section present); human review of the "
                       "record's content")

    assert named.proof == c.Proof(c.TEST, "tests/test_record.py")
    assert named.because == c.DECLARED
    assert named.ignored == "human review of the record's content"
    assert named.spelled.startswith("new test: tests/test_record.py"), "kept as its writer wrote"


# ── 2. a criterion nobody named, decided ────────────────────────────────────────────────────────

def _one(text, *, document=False, documents_only=False, before=()):
    decided = c.decide([*before, text], document=document, documents_only=documents_only)
    return decided[-1]


@pytest.mark.parametrize("text", [
    "The refund endpoint returns 404 for an unknown order",
    "A refund larger than the order total fails validation",
    "o cálculo retorna o total do mês",
])
def test_behaviour_is_a_test(text):
    assert _one(text) == c.Decided(c.Proof(c.TEST), c.BEHAVIOUR)


def test_on_a_code_card_a_criterion_no_word_points_anywhere_is_a_test_and_says_why():
    decided = _one("Each order shows its buyer and the time it was placed")

    assert decided.proof == c.Proof(c.TEST)
    assert decided.because == c.CODE_CARD, "the weakest decision is told apart"


@pytest.mark.parametrize("text", [
    "The image reads its configuration at runtime; a test shows one image serving two settings",
    "PipelineTests assert that no stage after the build builds anything",
    "An executed pipeline test may demonstrate it while the environment is pending",
    "o teste mostra a mesma imagem servindo duas configurações",
])
def test_a_criterion_that_names_its_test_is_a_test_whatever_else_it_names(text):
    assert _one(text, document=True) == c.Decided(c.Proof(c.TEST), c.A_TEST_IS_NAMED)


@pytest.mark.parametrize("text", [
    "After the merge the dashboard is deployed to DEV",
    "After the merge the dashboard is deployed to production",
    "The change goes live once the trunk run on main goes green",
    "depois do merge o painel é implantado em DEV",
])
def test_what_the_watch_observes_is_seen_after_the_merge(text):
    """The watch sees that the watched run on a commit containing the merge went green — that the
    change is deployed — and nothing else."""
    assert _one(text) == c.Decided(c.Proof(c.AFTER_MERGE, "run"), c.THE_RUN_AFTER)


@pytest.mark.parametrize("text, about", [
    ("One trunk run builds the two images and publishes both to the approved registry", "run"),
    ("A run of the release pipeline on main publishes orders.json and refunds.json as "
     "pipeline artifacts", "orders.json, refunds.json"),
    ("Each image produces a digest recorded in the trunk artefact", "run"),
    ("uma execução do pipeline na main publica os artefatos do pipeline", "run"),
])
def test_what_a_run_does_or_leaves_needs_a_check_that_fails_without_it(text, about):
    """A run can go green and have published nothing: a green run alone does not prove what it
    does or leaves. The change adds a pipeline step or a test that fails without it — a `test`."""
    assert _one(text) == c.Decided(c.Proof(c.TEST), c.WHAT_THE_RUN_DOES, about=about)


def test_that_run_after_a_criterion_about_the_run_is_about_the_run_too():
    deployed = "After the merge the service is deployed to staging"
    published = "One trunk run publishes the image to the registry"

    assert _one("That run goes green", before=[deployed]) == c.Decided(
        c.Proof(c.AFTER_MERGE, "run"), c.THE_RUN_AFTER)
    assert _one("No image is built a second time in that run", before=[published]) == (
        c.Decided(c.Proof(c.TEST), c.WHAT_THE_RUN_DOES, about="run"))
    assert _one("No image is built a second time in that run").because == c.BEHAVIOUR, (
        "with nothing before it, `that run` is behaviour")


@pytest.mark.parametrize("text", [
    "The dashboard is not deployed to staging by this change",
    "Nothing is published to any environment",
])
def test_what_is_negated_is_not_seen_after_the_merge(text):
    assert _one(text).proof.kind == c.TEST


@pytest.mark.parametrize("text", [
    "The ADR states how a refund is reversed",
    "A written assessment, citing the refunds module, states whether the queue can be reused",
    "Each table lists the rules of one level",
    "There is one decision table for each level",
    "No numeric threshold is given to 'material'",
    "Changed from the earlier text: no test is required whose only purpose is to check that the "
    "document exists",
])
def test_on_a_document_card_what_the_document_holds_is_a_reading(text):
    assert _one(text, document=True).proof == c.Proof(c.READING)


def test_a_pronoun_inherits_what_the_criterion_before_it_was_about():
    about_the_record = "A new ADR under docs/adr/ is listed in the index"
    about_the_config = "The configuration expresses every rule against its inputs"

    assert _one("It defines what a confirmation references", document=True,
                before=[about_the_record]).because == c.THE_DOCUMENT
    assert _one("It defines every level combination", document=True,
                before=[about_the_config]) == c.Decided(c.Proof(c.TEST), c.BEHAVIOUR)


def test_on_a_document_card_what_runs_is_still_a_test():
    assert _one("The configuration file loads and every rule identifier is valid",
                document=True).proof == c.Proof(c.TEST)
    assert _one("The configuration is not imported anywhere", document=True).proof == c.Proof(
        c.TEST), "a configuration is something that runs"


@pytest.mark.parametrize("text", [
    "The new screen looks good on a phone",
    "The summary is approved by the business",
    "The page is easy to understand",
    "a tela fica bonita no celular",
])
def test_a_persons_judgement_is_undecided(text):
    assert _one(text) == c.Decided(None, c.JUDGEMENT)
    assert _one(text, document=True).proof is None


def test_a_card_that_delivers_only_documents_reads_every_criterion():
    assert _one("The configuration loads", documents_only=True) == c.Decided(
        c.Proof(c.READING), c.DOCUMENTS_ONLY)


def test_a_named_proof_is_never_decided_over():
    named = AcceptanceCriterion(text="The new screen looks good", verified_by="manual-verify")

    assert c.decide([named], document=False) == [c.Decided(c.Proof(c.MANUAL_VERIFY), c.DECLARED,
                                                           said="manual-verify")]


def test_every_reason_is_one_of_the_set():
    texts = ["returns 200", "The ADR states X", "One trunk run publishes it", "looks good",
             "a test shows it", "Each order shows its buyer"]
    for document in (False, True):
        for decided in c.decide(texts, document=document):
            assert decided.because in c.BECAUSE


# ── what a project can run, and what a test is ──────────────────────────────────────────────────

@pytest.mark.parametrize("gates, runs", [
    (["test: pytest -q"], True),
    (["unit: make check"], True),
    (["web: npm --prefix frontend test"], True),
    (["verify: dotnet test --nologo"], True),
    (["lint: ruff check app tests", "types: mypy app"], False),
    ([], False),
])
def test_a_project_runs_tests_by_a_gates_name_or_its_runner(gates, runs):
    assert c.runs_tests(gates) is runs


@pytest.mark.parametrize("path, test", [
    ("tests/test_refunds.py", True), ("src/Orders.Tests/RefundTests.cs", True),
    ("web/__tests__/refund.js", True), ("tests/fixtures/refunds.json", True),
    ("web/src/refund.test.ts", True), ("pkg/refund_test.go", True),
    ("app/refunds.py", False), ("docs/records/0004.md", False), ("ci/trunk.yml", False),
    ("contests/rules.md", False), ("app/latests/feed.py", False),
])
def test_a_test_file_is_told_by_its_path(path, test):
    assert c.is_a_test_path(path) is test


# ── the word lists stay silent on ordinary sentences (a check described in words is a check) ───

@pytest.mark.parametrize("said", [
    "pytest -q; review the output",
    "pytest tests/test_manual_override.py",
    "a test that reads the document",
    "run the CLI and read what it prints",
])
def test_a_check_described_in_words_is_never_a_reading_or_a_persons_verification(said):
    assert c.proof_is_reading(said) is False
    assert not c._is_manual(said)  # noqa: SLF001


#: Everyday sentences, and behaviour that merely uses a word a list knows. None is a person's
#: judgement, none is seen after the merge, none names a proof.
ORDINARY = [
    "Can you send me the report tomorrow?",
    "I read the email this morning and the numbers look fine to me.",
    "We review the totals every Friday with the finance team.",
    "A refund approved by a manager is paid the next day",
    "Errors in production are logged with the request id",
    "The request is accepted by the API and stored",
    "The customer confirms the booking and receives an email",
    "Bom dia, tudo bem? Em particular, queria falar do relatório.",
    "Você disse, em particular, que o relatório fica para depois.",
    "O pedido é validado pelo sistema antes de ser gravado",
    "O artigo foi publicado no portal da empresa",
    "No ambiente de trabalho a equipa revê os números à sexta-feira.",
    "O utilizador recebe a fatura por correio electrónico.",
]


@pytest.mark.parametrize("text", ORDINARY)
def test_the_word_lists_stay_silent_on_ordinary_sentences_in_every_language(text):
    for document in (False, True):
        decided = _one(text, document=document)
        assert decided.proof is not None, (text, decided)
        assert decided.proof.kind != c.AFTER_MERGE, text
    assert c.parse(text) is None and c.declared(text).because == c.UNRECOGNISED
