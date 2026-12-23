"""The PO answers in the language the person writes (#1028), "exactly like ChatGPT".

the project is English, a person wrote Portuguese, and every platform sentence after the first
message came back in English: the answer language followed the project's setting. Now it follows
the message: the model's own words, and the sentences the platform adds (`voice.py`'s tables).
What is RECORDED (requirements, cards, decisions) stays in the project's language.

What is pinned here:
  - the detector: Portuguese in an English project, a change of language followed at once, a bare
    "sim" or "ok" keeping what the conversation spoke, European Portuguese told from Brazilian;
  - the turn: an English project answered in Portuguese, the platform's sentences included, while
    the project keeps its own language for what it writes down (`recorded_language`);
  - the model: told which language it answers in, and which one the record is in when they differ.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.language import spoken
from beeverforge.memory import transcript
from beeverforge.product import engine, language, voice

PT = "Preciso que o sistema permita exportar os relatórios em CSV para o financeiro."
EN = "I need the system to let finance export the reports as CSV, please."


# ── the detector ────────────────────────────────────────────────────────────────────────────────

def test_a_portuguese_message_in_an_english_project_is_answered_in_portuguese():
    assert spoken.speaking(PT, project="en") == "pt-BR"


def test_an_english_message_in_a_portuguese_project_is_answered_in_english():
    assert spoken.speaking(EN, project="pt-BR") == "en"


def test_a_change_of_language_is_followed_at_once_whatever_came_before():
    assert spoken.speaking(EN, before=[PT, PT, PT], project="pt-BR") == "en"
    assert spoken.speaking(PT, before=[EN, EN, EN], project="en") == "pt-BR"


@pytest.mark.parametrize("bare", ["ok", "👍", "#42", "2"])
def test_a_bare_word_keeps_the_language_the_conversation_was_speaking(bare):
    assert spoken.speaking(bare, before=[PT], project="en") == "pt-BR"
    assert spoken.speaking(bare, before=[EN], project="pt-BR") == "en"


def test_a_bare_sim_is_portuguese_even_where_the_conversation_was_english():
    assert spoken.speaking("sim", before=[PT], project="en") == "pt-BR"
    assert spoken.speaking("Sim.", before=[], project="en") == "pt-BR"


def test_with_nothing_said_before_a_bare_word_takes_the_projects_language():
    assert spoken.speaking("ok", before=[], project="en") == "en"
    assert spoken.speaking("ok", before=[], project="pt-BR") == "pt-BR"


def test_european_portuguese_is_answered_in_european_portuguese():
    said = "Estou a tentar exportar o ficheiro, mas o utilizador da equipa não consegue."
    assert spoken.speaking(said, project="en") == "pt-PT"
    assert spoken.speaking("diz-me o que falta", before=[said], project="en") == "pt-PT"


def test_brazilian_portuguese_is_not_taken_for_european():
    said = "Estou fazendo o arquivo, mas o usuário do time não consegue ver na tela."
    assert spoken.speaking(said, project="pt-PT") == "pt-BR"


def test_a_portuguese_that_names_no_variant_takes_the_projects_when_it_is_european():
    assert spoken.speaking(PT, project="pt-PT") == "pt-PT"
    assert spoken.speaking(PT, project="en") == "pt-BR"


@pytest.mark.parametrize("brazilian", [
    "Eu gostaria que o sistema exportasse os relatorios para o financeiro",
    "Isso tem a ver com o relatorio de reservas do financeiro",
    "O que ele faz com os dados do relatorio de reservas?",
    "Eu nao consigo exportar o relatorio de reservas do financeiro",
    "Ele diz que o relatorio de reservas do financeiro esta errado",
    "Nos estamos esperando o relatorio de reservas do financeiro",
    "Tenho muito para fazer com o relatorio de reservas do financeiro",
    "manda ver com esse titulo mesmo",
])
def test_a_brazilian_sentence_with_a_word_both_use_is_not_taken_for_european(brazilian):
    """`gostaria`, `consigo`, `consegue`, `faz`, `diz`, `estamos` and "a ver" are Brazilian speech
    as much as European: on a pt-BR project they sent "Write in EUROPEAN Portuguese"."""
    assert spoken.speaking(brazilian, project="pt-BR") == "pt-BR"
    assert spoken._portuguese(brazilian) in (None, "pt-BR")


def test_a_phrase_is_whole_words_never_the_end_of_one():
    assert spoken._portuguese("O estatu do relatorio de reservas") is None
    # "protestou" ends in "estou": only the word `estou` starts the European progressive
    assert spoken._portuguese("O diretor protestou a mudar o relatorio de reservas") is None
    assert spoken._portuguese("Estou a mudar o relatorio de reservas") == "pt-PT"


def test_a_european_progressive_is_still_european():
    assert spoken._portuguese("Estou a ver o relatorio de reservas") == "pt-PT"
    assert spoken._portuguese("Estamos a fazer o relatorio de reservas") == "pt-PT"
    assert spoken._portuguese("Estás a ver o relatorio de reservas") == "pt-PT"


@pytest.mark.parametrize("brazilian", [
    "Eu pretendo exportar isso, não é muito urgente",
    "Pois é, isso não saiu e eu preciso do relatório",
    "A encomenda não chegou e eu preciso dela já",
    "As encomendas não saíram, isso é muito urgente",
    "Não entendi o porquê disso, eu preciso muito saber",
    "Tu podes me mandar isso? Eu preciso muito",
    "Tu queres que eu exporte isso também?",
    "Tens isso aí? Eu preciso também",
    "Estás vendo isso? Eu não estou",
    "Preciso que envie-me isso, é muito urgente",
    "Por favor, informe-nos quando isso estiver pronto, obrigado",
    "Solicito-lhe isso, eu preciso muito",
    "O pedido já está a caminho, isso é muito urgente",
    "Eu já estou a par disso, obrigado",
    "Ela vai começar a trabalhar nisso também, já é urgente",
    "Ele gostava muito disso, eu também",
])
def test_a_word_or_form_brazilians_use_every_day_is_not_taken_for_european(brazilian):
    """`pretendo`, `pois`, `encomenda`, `porquê`, the forms of `tu` and the pronoun after the verb
    of formal writing ("envie-me", "informe-nos") are Brazilian as much as European; so are
    "está a caminho", "estou a par" and "começar a trabalhar". Any of them told a pt-BR project to
    write in EUROPEAN Portuguese."""
    assert spoken.read(brazilian) in ("pt", "pt-BR")
    assert spoken.speaking(brazilian, project="pt-BR") == "pt-BR"
    assert spoken._portuguese(brazilian) in (None, "pt-BR")


def test_the_words_that_say_european_are_words_no_brazilian_says():
    """Each word left in the European list is a spelling or a word Brazil does not use."""
    for word in ("utilizador", "ficheiro", "equipa", "ecrã", "telemóvel", "connosco",
                 "planeamento", "contacto", "facto", "registo", "secção", "autocarro"):
        assert spoken._portuguese(f"O {word} do relatorio de reservas") == "pt-PT", word


def test_a_language_with_no_table_is_still_read_so_the_model_follows_it():
    assert spoken.speaking("Quiero exportar el informe de la semana pasada", project="en") == "es"
    # …and the platform's own sentences fall back to English for it
    assert voice.unavailable(language="es") == voice.unavailable(language="en")


# ── the turn ────────────────────────────────────────────────────────────────────────────────────

def _project(language: str = "en") -> Project:
    return Project(name="books", repo_path="/t", language=language, channel_id="C0OPS",
                   product=ProductConfig(docs_repo="a/b", channel_id="C0PROD", agent_name="Nina"))


class _Blind:
    """A module that cannot see the product: what the turn then says is the platform's own."""

    project = None

    def settle_acceptance(self, text):
        return None

    def confirmed(self, reply, *, proposal):
        return "neither"

    def close_decisions_answered(self, *, channel=""):
        return 0

    def context(self, **_kw):
        return SimpleNamespace(available=False, reason="x", corpus=None)

    def release(self):
        pass


@pytest.fixture
def said_before(monkeypatch):
    """The conversation's earlier turns, as the person said them — a test sets `.turns`."""
    held = SimpleNamespace(turns=[])
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "ts1")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: list(held.turns))
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=list(held.turns)))
    return held


def _asked(text: str, language: str = "en") -> str:
    message = engine.Message(project="books", conversation="C0PROD", room="C0PROD",
                             speaker="U1", text=text)
    replies = engine.turn(_project(language), message, module=_Blind())
    return replies[-1].text


def test_an_english_project_answers_a_portuguese_message_in_portuguese(said_before):
    assert _asked(PT) == voice.unavailable(language="pt-BR")
    assert voice.unavailable(language="pt-BR") != voice.unavailable(language="en")


def test_the_same_project_follows_the_person_back_to_english(said_before):
    said_before.turns = [transcript.Turn(role="person", text=PT)]
    assert _asked(EN) == voice.unavailable(language="en")


def test_a_bare_sim_keeps_portuguese_in_an_english_project(said_before):
    said_before.turns = [transcript.Turn(role="person", text=PT),
                         transcript.Turn(role="agent", text="Do you want it as a CSV file?")]
    assert _asked("sim") == voice.unavailable(language="pt-BR")


def test_a_neutral_portuguese_message_follows_the_variant_the_conversation_showed(said_before):
    """A message that is Portuguese but names no variant takes the conversation's, as `speaking`
    promises — `of_the_turn` used to read only the message, and fell to the project's."""
    said_before.turns = [transcript.Turn(
        role="person", text="Estou a tentar exportar o ficheiro, o utilizador da equipa não vê.")]
    message = engine.Message(project="books", conversation="C0PROD", room="C0PROD",
                             speaker="U1", text=PT)

    assert spoken.read(message.text) == "pt"
    assert language.of_the_turn(_project("pt-BR"), message) == "pt-PT"


def test_what_is_recorded_stays_in_the_projects_language():
    from beeverforge.product.language import recorded

    seen = _project("en").model_copy(update={"language": "pt-BR", "recorded_language": "en"})
    assert recorded(seen) == "en" and seen.language == "pt-BR"
    assert recorded(_project("en")) == "en"
    assert "recorded_language" not in _project("en").model_dump()


# ── the model, and what is recorded ─────────────────────────────────────────────────────────────

def _the_prompt(tmp_path, into="ctx", **role) -> str:
    from beeverforge.product.role import ProductRole
    from tests import index_bed as bed
    from tests.the_product_role_as_recorded import QUESTION, _Recorded

    harness = _Recorded()
    ProductRole(harness, corpus=bed.corpus(bed.context(tmp_path, into=into)), agent_name="Nina",
                cards=bed.cards(), mounted={"docs": "docs"}, project_name="tidewater",
                **role).answer(sandbox=None, workspace=None, question=QUESTION)
    return harness.prompts[-1]


def test_the_model_answers_in_the_language_of_the_message_and_is_told_what_is_recorded(tmp_path):
    prompt = _the_prompt(tmp_path, language="en", spoken="pt-BR")
    assert "Write in BRAZILIAN Portuguese" in prompt
    assert "Write in English." not in prompt
    assert "# The language of the record" in prompt
    assert "This project records in en" in prompt


def test_it_is_not_told_about_two_languages_when_there_is_one(tmp_path):
    for n, role in enumerate(({"language": "en"}, {"language": "en", "spoken": "en"})):
        prompt = _the_prompt(tmp_path, into=f"ctx{n}", **role)
        assert "# The language of the record" not in prompt
        assert "Write in English." in prompt


def test_european_portuguese_gets_the_european_rule_for_the_model(tmp_path):
    prompt = _the_prompt(tmp_path, language="en", spoken="pt-PT")
    assert "EUROPEAN Portuguese" in prompt and "BRAZILIAN Portuguese" not in prompt


def test_a_card_is_composed_in_the_projects_language_not_the_persons(monkeypatch, tmp_path):
    from beeverforge.product import cards
    from beeverforge.product.module import ProductModule

    seen = {}
    monkeypatch.setattr(cards, "as_json", lambda x: x)
    monkeypatch.setattr(cards, "in_a_room", lambda *a: None)
    monkeypatch.setattr(cards, "load_rubric", lambda p: None)
    monkeypatch.setattr(cards, "load_template",
                        lambda path, kind, language: seen.setdefault("template", language))
    monkeypatch.setattr(cards, "compose", lambda **kw: seen.setdefault("language", kw["language"]))
    module = SimpleNamespace(
        project=_project("en").model_copy(update={"language": "pt-BR", "recorded_language": "en"}),
        context=lambda: SimpleNamespace(available=True, docs_path=str(tmp_path)),
        _agent=object(), _card_judge=lambda harness: None)
    ProductModule.compose_card(module, request="r", conversation="c", reply="")
    assert seen == {"template": "en", "language": "en"}


def test_a_requirement_a_portuguese_sim_confirms_is_recorded_in_the_projects_language(
        monkeypatch):
    """The turn speaks the person's language (`held_in`) and the file the proposal writes stays in
    the project's: `propose` reads `recorded`, never the spoken `language`."""
    from beeverforge.product import module as product_module
    from beeverforge.product.module import ProductModule
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    written = {}
    monkeypatch.setattr(product_module, "propose_requirement",
                        lambda **kw: written.update(kw) or SimpleNamespace(
                            ok=True, number=7, url="", existed=False, merged=True,
                            revised=False))
    project = _project("en").model_copy(update={"language": "pt-BR", "recorded_language": "en"})
    project.product.admins = ["U1"]
    context = SimpleNamespace(available=True, requirements_dir="r",
                              link=SimpleNamespace(docs_repo="a/b"))
    module = SimpleNamespace(
        project=project, context=lambda: context, _via="api", token="t",
        _clone_url=lambda docs: "u", _forge_kind=lambda: "github", _forge=lambda: None,
        next_requirement_number=lambda: 7, _same_as=None,
        _checked_write=lambda **kw: kw["write"]())

    ProductModule.propose(module, ProductAnswer(ok=True, draft=RequirementDraft(title="T")),
                          actor="U1")

    assert written["language"] == "en"
