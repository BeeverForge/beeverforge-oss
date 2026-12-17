"""Asked to file the evidence that a card's tests pass as a document, the product owner files it as a
document, through the act that files any document, and the reply says where it is.

SEEN ON A LIVE CHECK: asked for the evidence that a delivered card's tests pass, the product owner
gave the run, its commit, its date, the tests and their results. Asked to file it as a document, it
only wrote it under its reply: nothing reached the product's documents, and nothing said where the
evidence would be kept.

THE RULE, held here:
  * `[[TESTES: <card>; arquivar]]` is the evidence AND the ask to file it: the platform writes the
    evidence under the reply as ever, keeps it as a file of this conversation, and stages the act
    that files any file of a conversation (`[[ARQUIVAR]]`, `shared_files`) for the yes;
  * on the yes that act files it into the context repository (`module.file_document`), with the
    run, the commit, the date and each test with its result, and the reply names its path and
    carries the document for the page to link;
  * evidence nobody asked to file stays under the reply and files nothing;
  * beside another act of the same reply, the filing is named as not in this proposal, never lost.
"""
# ruff: noqa: F811 — `deployment` and `given` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.product.authoring import WriteResult
from beeverforge.runtime import test_evidence as evidence
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_the_evidence_that_a_cards_tests_pass_is_given_with_its_run import (  # noqa: F401
    HELD,
    REVOKED,
    RUN_URL,
    Forge,
    _turn,
    given,
)


class _Documents:
    """The product's documents, stood in for where they leave the process: what is filed is kept,
    and the module reads no checkout afterwards."""

    def __init__(self, project) -> None:
        self.project = project
        self.filed: list[dict] = []

    def file_document(self, *, name, data, brought_by, conversation):
        self.filed.append({"name": name, "data": data, "by": brought_by,
                           "conversation": conversation})
        return WriteResult(ok=True, ref=f"from-chat/2026-12-15-{name}")

    def context(self, **_kw):
        return SimpleNamespace(available=True, docs_path="", docs_commit="",
                               domain=SimpleNamespace(live=lambda: []))


def _text(said) -> str:
    return said if isinstance(said, str) else said.text


def _staged(project):
    from beeverforge.product import staging

    return staging.pending_for(f"person:{ADMIN}", project=project)


def test_THE_CHECK_evidence_asked_to_be_filed_is_filed_as_a_document_and_its_path_said(
        deployment, given):
    from beeverforge.product import confirm

    card = given(Forge({"77": HELD}))
    said = _turn(deployment, ADMIN, f"Here it is, and I will file it.\n"
                                    f"[[TESTES: #{card}; arquivar]]")
    text = _text(said)
    name = f"test-evidence-{card}.md"
    # THE EVIDENCE IS UNDER THE REPLY, AS EVER, and the filing is asked for, with its one question
    assert f"- `{REVOKED}`: passed" in text and RUN_URL in text
    assert name in text and "as documents of the product" in text, text
    assert getattr(said, "options", None) is not None
    entry = _staged(deployment)
    assert entry is not None and entry["kind"] == "file", entry
    [one] = entry["files"]
    assert one["name"] == name and one["audience"] == "internal"
    assert f"#{card}" in one["title"]

    documents = _Documents(deployment)
    done = confirm._EXECUTORS["file"](deployment, entry, module=documents, user=ADMIN, lang="en")

    # FILED THROUGH THE ACT THAT FILES ANY DOCUMENT, with what the evidence holds
    [filed] = documents.filed
    body = filed["data"].decode("utf-8")
    assert filed["name"] == name and filed["by"] == ADMIN
    assert "run 77" in body and "abc123456789" in body and "2026-12-13 20:05 UTC" in body
    assert f"`{REVOKED}`: passed" in body and RUN_URL in body
    assert body.startswith("# "), "a document of the product has its title"
    # …AND THE REPLY SAYS WHERE IT IS, AND CARRIES IT FOR THE PAGE TO LINK
    assert f"from-chat/2026-12-15-{name}" in done
    assert [d["name"] for d in done.filed] == [one["title"]] and done.filed[0]["id"]


def test_the_english_word_files_it_too_and_the_marker_never_reaches_a_person():
    from beeverforge.product.role import read_answer

    answer = read_answer("Here.\n[[TESTES: #55, #56; file]]")
    assert answer.tests_of == ["55", "56"] and answer.tests_filed == ["55", "56"]
    assert answer.text == "Here." and answer.ok
    answer = read_answer("Here.\n[[TESTES: #55; arquivar]]")
    assert answer.tests_of == ["55"] and answer.tests_filed == ["55"] and answer.text == "Here."
    plain = read_answer("Here.\n[[TESTES: #55]]")
    assert plain.tests_of == ["55"] and plain.tests_filed == []


def test_evidence_nobody_asked_to_file_files_nothing_and_keeps_no_file(deployment, given):
    from beeverforge.product import attachments
    from beeverforge.product.key import product_key

    card = given(Forge({"77": HELD}))
    said = _turn(deployment, ADMIN, f"Here it is.\n[[TESTES: #{card}]]")
    assert isinstance(said, str) and f"- `{REVOKED}`: passed" in said
    assert _staged(deployment) is None
    assert attachments.listed_in(product_key(deployment), f"person:{ADMIN}") == []


def test_beside_another_act_the_filing_is_named_as_not_proposed_never_lost(deployment, given):
    card = given(Forge({"77": HELD}))
    said = _turn(deployment, ADMIN, f"Here it is.\n[[TESTES: #{card}; arquivar]]\n"
                                    f"[[CORRIGIR: #{card}; the export is a CSV]]")
    text = _text(said)
    assert f"- `{REVOKED}`: passed" in text
    assert "prepare filing the documents" in text, text
    entry = _staged(deployment)
    assert entry is None or entry["kind"] != "file"


def test_the_document_is_written_in_the_language_the_product_records_in():
    found = evidence.Evidence(card="55", named=(REVOKED,), runs=(evidence.Pipeline(
        id="77", name="checks", url=RUN_URL, commit="abc1234567890def", branch="main",
        at="2026-12-13T20:05:00Z", status="success", counts=(1, 0, 0),
        tests=((REVOKED, "passed"),)),))
    name, data, title = evidence.as_document(found, language="pt-BR", at="2026-12-15T09:00:00Z")
    text = data.decode("utf-8")
    assert name == "test-evidence-55.md" and title in text.splitlines()[0]
    assert "2026-12-15" in title and "#55" in title
    assert "**O pipeline do projeto `checks`**, execução 77" in text and "`main`" in text
    unheld = evidence.Evidence(card="55", runs=(evidence.Pipeline(id="78", name="checks"),),
                               pipeline="checks", branch="main")
    assert unheld.offers and "Posso executar" in evidence.told(unheld, language="pt-BR")
    text = evidence.as_document(unheld, language="pt-BR", at="2026-12-15T09:00:00Z")[1].decode()
    assert "Posso executar" not in text and "Executo?" not in text, (
        "a document is the record of the evidence, never the offer to run it")
    qualified = evidence.Evidence(card="acme/web#4")
    assert evidence.as_document(qualified, language="en", at="")[0] == "test-evidence-acme-web-4.md"


def test_evidence_that_could_not_be_kept_is_said_and_nothing_is_staged(deployment, given,
                                                                       monkeypatch, caplog):
    from beeverforge.product import attachments

    def full(*a, **k):
        raise OSError("the disk is full")

    monkeypatch.setattr(attachments, "store", full)
    card = given(Forge({"77": HELD}))
    with caplog.at_level("WARNING"):
        said = _turn(deployment, ADMIN, f"Here it is.\n[[TESTES: #{card}; arquivar]]")
    text = _text(said)
    assert f"- `{REVOKED}`: passed" in text
    assert "could not keep this evidence to file it as a document" in text, text
    assert _staged(deployment) is None
    assert "BEEVERFORGE_TEST_EVIDENCE_NOT_KEPT" in caplog.text


def test_the_role_is_taught_to_ask_for_the_filing_and_never_to_claim_it():
    from beeverforge.product import acts

    # THE FIXED PROMPT DOES NOT GROW FOR IT: its line points to the act file, which teaches it
    assert "[[TESTES: <card>]]" in acts.always("facts") and "acts/tests.md" in acts.always("facts")
    taught = acts.procedure("tests")
    assert "[[TESTES: <card>; arquivar]]" in taught and "Never say it is filed yourself" in taught


def test_evidence_shown_in_an_earlier_turn_is_filed_by_a_later_one_with_one_yes(deployment, given):
    """THE TWO-MESSAGE CONVERSATION: the evidence is given in one turn, and a later turn asks for
    the file the evidence would be (`[[ARQUIVAR]]`). The conversation holds no such file, so the
    platform reads the evidence from the records again, keeps it, and the filing is staged as ever."""
    from beeverforge.product import confirm

    card = given(Forge({"77": HELD}))
    first = _turn(deployment, ADMIN, f"Here it is.\n[[TESTES: #{card}]]")
    assert f"- `{REVOKED}`: passed" in _text(first) and _staged(deployment) is None
    name = f"test-evidence-{card}.md"
    said = _turn(deployment, ADMIN, f"I will file it.\n[[ARQUIVAR: {name} | Evidence of #{card} "
                                    f"| internal]]")
    assert "only accepts a file" not in _text(said), _text(said)
    entry = _staged(deployment)
    assert entry is not None and entry["kind"] == "file", entry
    [one] = entry["files"]
    assert one["name"] == name and one["audience"] == "internal"

    documents = _Documents(deployment)
    done = confirm._EXECUTORS["file"](deployment, entry, module=documents, user=ADMIN, lang="en")
    [filed] = documents.filed
    body = filed["data"].decode("utf-8")
    assert filed["name"] == name and "run 77" in body and f"`{REVOKED}`: passed" in body
    assert f"from-chat/2026-12-15-{name}" in done


def test_a_file_that_is_not_evidence_and_was_never_sent_is_still_said_missing(deployment, given):
    given(Forge({"77": HELD}))
    said = _turn(deployment, ADMIN, "I will file it.\n[[ARQUIVAR: report.md | Report | internal]]")
    assert "report.md" in _text(said) and _staged(deployment) is None
