"""A turn's facts are cut by its audience, and a turn that is not shown a document is told how many (#269).

Two guards of `tools/mutations/269_ingestion.py` that no test saw cut:

  * `facts.gather` hands the turn's audience to `render` — a client's turn never reads an internal
    document, by name or by content, and an internal turn does;
  * `_render_documents` says how many internal documents could not be read and are not listed — to
    a client's turn, and to nobody else.
"""

from __future__ import annotations

from beeverforge.product import facts
from beeverforge.product.model import ProductModel

SECRET_NAME = "plano-de-demissoes.pdf"
SECRET_WHY = "the scan of the layoffs plan is unreadable"
SECRET_TITLE = "Layoffs of the second quarter"
CLIENT_NAME = "contrato-do-cliente.pdf"


def the_model() -> ProductModel:
    documents = {
        "product": "acme",
        "checked_at": "2026-11-29T10:00:00+00:00",
        "read": 2,
        "listed_all": True,
        "documents": [{"path": "client/brief.md", "title": "The public brief",
                       "type": "markdown", "audience": "client"}],
        "documents_internal": [{"path": "internal/strategy.md", "title": SECRET_TITLE,
                                "type": "markdown", "audience": "internal"}],
        "unreadable": [{"path": CLIENT_NAME, "type": "pdf", "audience": "client",
                        "reason": "password protected"}],
        "unreadable_internal": [{"path": SECRET_NAME, "type": "pdf", "audience": "internal",
                                 "reason": SECRET_WHY}],
    }
    return ProductModel(key="acme", members=["acme-web"], documents=documents)


def documents_file(audience: str) -> str:
    files, _ = facts.gather("acme-web", None, model=the_model(), audience=audience)
    return files["documents.md"]


def test_a_clients_turn_is_shown_no_internal_document_by_name_or_by_content():
    text = documents_file("client")
    for secret in (SECRET_NAME, SECRET_WHY, SECRET_TITLE, "internal/strategy.md"):
        assert secret not in text
    assert CLIENT_NAME in text
    assert "client/brief.md" in text


def test_an_internal_turn_is_shown_the_internal_documents():
    text = documents_file("internal")
    for shown in (SECRET_NAME, SECRET_WHY, SECRET_TITLE, "internal/strategy.md", CLIENT_NAME):
        assert shown in text


def test_a_clients_turn_is_told_how_many_internal_documents_it_is_not_shown():
    text = documents_file("client")
    assert "1 internal document(s) that could not be read are not listed here" in text


def test_an_internal_turn_is_not_told_of_withheld_documents():
    assert "are not listed here" not in documents_file("internal")
