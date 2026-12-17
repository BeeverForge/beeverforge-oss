"""A person writing European Portuguese is answered with European Portuguese platform sentences
(#1028). The platform's tables exist in English and Brazilian Portuguese; `to_pt_pt` renders the
second as the first reads in Portugal, where the owner's team is, and the voice tables apply it for
a person whose spoken language is `pt-PT`. What a person wrote (titles in `*…*`, backticks, links)
and the placeholders a sentence is filled with are never touched.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.language.pt_pt import to_pt_pt
from beeverforge.memory import transcript
from beeverforge.product import engine, voice

#: real sentences of `voice.py`'s pt-BR tables, and how they read in Portugal
SENTENCES = [
    ("Registrado{req}. Entra na fila de correção quando o time aprovar a próxima leva",
     "Registado{req}. Entra na fila de correção quando a equipa aprovar a próxima leva"),
    ("isto está levando mais tempo do que uma resposta comporta — continuo trabalhando",
     "isto está a levar mais tempo do que uma resposta comporta — continuo a trabalhar"),
    ("Não estou conseguindo enxergar os requisitos do produto agora",
     "Não estou a conseguir enxergar os requisitos do produto agora"),
    ("O aceite ficou registrado {cards}, em seu nome.",
     "O aceite ficou registado {cards}, em seu nome."),
    ("Fica na coluna {backlog} até o time aprovar a próxima leva",
     "Fica na coluna {backlog} até a equipa aprovar a próxima leva"),
    ("Outra coisa estava sendo registrada neste produto",
     "Outra coisa estava a ser registada neste produto"),
    ("Não registrei nada: neste quadro um cartão novo nasce em '{column}'",
     "Não registei nada: neste quadro um cartão novo nasce em '{column}'"),
    ("vou registrar como problema para corrigir", "vou registar como problema para corrigir"),
    ("O usuário enviou o arquivo e viu, na tela, o contato da equipe.",
     "O utilizador enviou o ficheiro e viu, no ecrã, o contacto da equipa."),
    ("De fato, o time não está vendo o arquivo.",
     "De facto, a equipa não está a ver o ficheiro."),
]


@pytest.mark.parametrize("brazilian,european", SENTENCES)
def test_a_brazilian_sentence_reads_as_european_portuguese(brazilian, european):
    assert to_pt_pt(brazilian) == european


def test_what_the_person_wrote_is_never_touched():
    said = "Vou anotar — *time do arquivo*: `registrar` em https://x.test/arquivo/time agora"
    assert to_pt_pt(said) == "Vou anotar — *time do arquivo*: `registrar` em " \
                             "https://x.test/arquivo/time agora"


def test_the_placeholders_a_sentence_is_filled_with_survive():
    assert to_pt_pt("O {time} e o {arquivo}: {usuario}").format(
        time="a", arquivo="b", usuario="c") == "O a e o b: c"


def test_voce_stays_and_ordinary_words_are_not_cut():
    assert to_pt_pt("Você pode confirmar? Estimativa, ventilado, tempo.") == \
        "Você pode confirmar? Estimativa, ventilado, tempo."


def test_the_case_of_what_it_replaces_is_kept():
    assert to_pt_pt("Arquivo. ARQUIVO. arquivo.") == "Ficheiro. FICHEIRO. ficheiro."


def test_a_gente_becomes_nos_only_after_a_preposition():
    assert to_pt_pt("é para a gente decidir") == "é para nós decidir"
    assert to_pt_pt("a gente decide") == "a gente decide"


# ── the voice tables ────────────────────────────────────────────────────────────────────────────

def test_a_pt_pt_person_gets_the_pt_br_table_rendered_for_portugal():
    table = {"pt-BR": "O time registrou o arquivo", "en": "x"}
    assert voice._pick(table, "pt-PT") == "A equipa registou o ficheiro"
    assert voice._pick(table, "pt_pt") == "A equipa registou o ficheiro"


def test_a_pt_br_person_still_gets_the_pt_br_table():
    assert voice._pick({"pt-BR": "O time registrou", "en": "x"}, "pt-BR") == "O time registrou"
    assert voice._pick({"pt-BR": "O time registrou", "en": "x"}, "pt") == "O time registrou"


def test_a_table_that_has_a_pt_pt_entry_is_left_as_written():
    table = {"pt-BR": "o time", "pt-PT": "o arquivo da nossa equipa", "en": "x"}
    assert voice._pick(table, "pt-PT") == "o arquivo da nossa equipa"


def test_english_is_left_alone():
    assert voice._pick({"pt-BR": "o time", "en": "the time"}, "en") == "the time"


# ── the turn ────────────────────────────────────────────────────────────────────────────────────

class _Blind:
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


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "ts1")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: [])
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=[]))


def _asked(text: str, language: str = "en") -> str:
    project = Project(name="books", repo_path="/t", language=language, channel_id="C0OPS",
                      product=ProductConfig(docs_repo="a/b", channel_id="C0PROD"))
    message = engine.Message(project="books", conversation="C0PROD", room="C0PROD",
                             speaker="U1", text=text)
    return engine.turn(project, message, module=_Blind())[-1].text


def test_a_pt_pt_message_on_an_english_project_gets_pt_pt_platform_sentences():
    said = _asked("Estou a tentar exportar o ficheiro, mas o utilizador da equipa não consegue.")
    assert said == voice.unavailable(language="pt-PT")
    assert said != voice.unavailable(language="pt-BR")
    assert "conseguindo" not in said


def test_a_pt_br_message_on_an_english_project_still_gets_pt_br():
    said = _asked("Estou fazendo o arquivo, mas o usuário do time não consegue ver na tela.")
    assert said == voice.unavailable(language="pt-BR")
    assert "conseguindo" in said


@pytest.mark.parametrize("text", ["manda ver com esse título mesmo", "o estatuto está aprovado"])
def test_a_phrase_that_only_Portugal_says_is_read_as_whole_words(text):
    """"manda ver" (Brazilian) holds "a ver" and "estatuto" holds "tu": a phrase counted inside
    another word read a Brazilian as European and answered "a equipa ... a ser construído"."""
    from beeverforge.language import spoken

    assert spoken.read(text) != "pt-PT", text


def test_every_stage_a_pt_pt_person_waits_through_is_said_in_european_forms():
    """A status line stands alone, so `to_pt_pt` (which converts a gerund only after estar, ficar
    or continuar) cannot reach it: each stage has its own pt-PT words, the same stages as pt-BR."""
    assert set(voice._STAGE["pt-PT"]) == set(voice._STAGE["pt-BR"]) == set(voice._STAGE["en"])
    for stage in voice._STAGE["pt-PT"]:
        said = voice.stage_text(stage, language="pt-PT", step=2, of=3)
        assert said.startswith("a "), (stage, said)
        assert not any(w.endswith("ndo") for w in said.split()), (stage, said)
        assert said != voice.stage_text(stage, language="pt-BR", step=2, of=3)
    assert voice.stage_text("requirements", language="pt-PT") == "a ler os requisitos"
    assert voice.stage_text("composing", language="pt-PT") == "a escrever a resposta"
    assert voice.stage_text("composing", language="pt-BR") == "escrevendo a resposta"


def test_the_gate_of_a_requirement_speaks_portugal_s_portuguese():
    """A pt-PT reader is told a requirement 'pode ser aceite' and the register says 'Aceite' — never the
    Brazilian 'aceito' — and the place is named as the page names it, *Needs Business Review*."""
    from beeverforge.product import voice

    settled = voice._pick(voice._QUESTIONS_SETTLED, "pt-PT")
    forced = voice._pick(voice._ACCEPTED_FORCED, "pt-PT")
    closing = voice._pick(voice._FORCED_CLOSING, "pt-PT")
    open_ = voice._pick(voice._QUESTIONS_OPEN, "pt-PT")
    assert "aceite" in settled and "aceito" not in settled
    assert forced["many"].startswith("Aceite") and "aceite" in closing
    assert "*Needs Business Review*" in open_["many"] and "Precisa de ação" not in open_["many"]


# ── the Tech Lead's sentences too: a needs-action conversation read in Portugal ─────────────────

@pytest.mark.parametrize("key", [
    "action.ack.requirement", "action.ack.requirement-accepted", "action.blocks.requirement",
])
def test_the_tech_leads_requirement_sentences_say_aceite_in_portugal(key):
    from beeverforge.techlead import voice as techlead

    said = techlead.say(techlead.NARRATION, key, "pt-PT", card="REQ-0001")
    assert "aceite" in said and "aceito" not in said, said
    assert "REQ-0001" in said
    brazil = techlead.say(techlead.NARRATION, key, "pt-BR", card="REQ-0001")
    assert "aceito" in brazil and "aceite" not in brazil, brazil


def test_a_tech_lead_sentence_with_no_portugal_entry_is_rendered_for_portugal():
    from beeverforge.techlead import voice as techlead

    said = techlead.say(techlead.NARRATION, "action.ack.conversation", "pt-PT", card="#27")
    assert "Registrei" not in said and "registro" not in said, said
    assert "#27" in said
    assert techlead.say(techlead.NARRATION, "action.ack.conversation", "pt-BR", card="#27") != said


def test_every_verb_the_hold_comment_opens_with_is_one_the_platform_recognises_in_portugal_too():
    """`hold_verbs()` collects the catalogue's own entries; what a pt-PT reader's comment opens with
    is the entry rendered for Portugal (`pick`). A row whose rendering differs from its Brazilian
    entry (a gerund after `estar`, `registr...`) would leave a comment the platform wrote
    unrecognised as its own."""
    from beeverforge.techlead import voice as techlead

    verbs = techlead.hold_verbs()
    rows = {key: by_lang for key, by_lang in techlead.NARRATION.items()
            if key.startswith("job.verb.")}
    assert rows, "the hold verbs are catalogue rows"
    for key, by_lang in rows.items():
        for language in ("en", "pt-BR", "pt-PT"):
            assert techlead.pick(by_lang, language) in verbs, (key, language)
