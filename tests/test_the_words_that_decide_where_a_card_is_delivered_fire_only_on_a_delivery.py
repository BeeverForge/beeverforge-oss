"""What decides where a card is delivered reads ordinary sentences, in every supported language.

MEASURED by the review of the step: "Implement the retry policy the ADR describes", "The ADRs list
is empty on the panel" and "Show the design records in the Documents page" were read as a card
that ASKS for a record, so the card was told to change nothing in the code repository and its code
was never built; "ADR proposal: use Node.js for the price service" was read as a card that also
changes code, because `Node.js` looked like a file, so the record the builder wrote was lost to a
refinement. The rule is pinned here on a corpus: ordinary sentences of each language, none taken
for a delivery; the sentences that do ask for a record, each taken for one; and a name that is a
technology, never a file.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts.ticket import AcceptanceCriterion, Ticket
from beeverforge.product.delivery import BOTH, CODE, DOCUMENTS, delivery_of

RECORDS = "design-records"

#: Ordinary sentences of a code card, which cite or mention a record without asking for one, or
#: name a technology. By language: English, Brazilian Portuguese, European Portuguese.
ORDINARY = [
    # en
    "Implement the retry policy the ADR describes",
    "The ADRs list is empty on the panel",
    "Show the design records in the Documents page",
    "Fix the search box of the design records page",
    "Make the ADR page load faster",
    "Create the ADR list page",
    "Create the design records page",
    "Add a filter to the design records list",
    "Upgrade the service to Node.js 20",
    "Migrate the frontend to Vue.js",
    "Switch the site to Next.js",
    "Read appsettings.json at start",
    "Cache the prices as ADR-0002 says",
    # pt-BR
    "Implementar o cache como o ADR decidiu",
    "A lista de ADRs está vazia no painel",
    "Mostrar os registros de decisão de arquitetura na página de Documentos",
    "Corrigir a busca de design records",
    "Crie a página de ADRs",
    "Migrar o front para Vue.js",
    "Ler o appsettings.json na inicialização",
    # pt-PT
    "Implementar a cache conforme o ADR decidiu",
    "A lista de ADR está vazia no painel",
    "Mostrar os registos de decisão de arquitetura na página de Documentos",
    "Ajustar o ecrã dos registos de decisão de arquitetura",
    "Migrar o frontend para Next.js",
]

#: What does ask for a record as the deliverable.
ASKED = [
    "ADR proposal: keep a week of price history",
    "ADR proposal: use Node.js for the price service",
    "ADR: choose Vue.js for the frontend",
    "Write an ADR for the cache",
    "Draft the architecture decision record for the retry policy",
    "Write the design record for the price history",
    "Escreva um ADR sobre o cache",
    "Elabore o registro de decisão de arquitetura do cache",
    "ADR: escolher Vue.js para o front",
    "Propor um ADR para o front",
    "Redigir um registo de decisão de arquitetura sobre a cache",
    "Amend ADR-0002 to say two minutes",
]


def _card(title: str, objective: str = "Do it.") -> Ticket:
    return Ticket(id="#31", title=title, objective=objective, repo="acme/shop",
                  acceptance_criteria=[AcceptanceCriterion(text="It is done.")])


@pytest.mark.parametrize("sentence", ORDINARY)
def test_an_ordinary_sentence_is_not_taken_for_a_delivery_of_documents(sentence):
    for card in (_card(sentence), _card("Do the work", sentence)):
        decided = delivery_of(card, context=True, records_dir=RECORDS)
        assert decided.kind == CODE, f"{sentence!r} was read as {decided.kind}: {decided.why}"


@pytest.mark.parametrize("sentence", ASKED)
def test_a_sentence_that_asks_for_a_record_delivers_documents(sentence):
    decided = delivery_of(_card(sentence), context=True, records_dir=RECORDS)
    assert decided.kind == DOCUMENTS, f"{sentence!r} was read as {decided.kind}: {decided.why}"


@pytest.mark.parametrize("sentence", ["Write an ADR for the cache, and change `setup.py`",
                                      "ADR proposal: split the job, and edit src/jobs/run.py",
                                      "Escreva o ADR e altere `config.yaml`"])
def test_a_record_card_that_names_a_file_of_the_code_also_delivers_code(sentence):
    assert delivery_of(_card(sentence), context=True, records_dir=RECORDS).kind == BOTH
