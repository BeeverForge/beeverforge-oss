"""A Portuguese message with no variant evidence takes this installation's variant (2026-12-09).

WHAT WAS MEASURED. A person in Portugal wrote "Olá, preciso de ajuda": no word that only Portugal
uses, so the detector read plain `pt`, and the default for plain `pt` is Brazilian. The answer came
back "registrado", "você", "time". This installation is in Portugal.

THE ORDER, when the words say Portuguese and not which:
  1. the variant this conversation last showed (the person's own earlier messages);
  2. the project's `portuguese: pt-PT | pt-BR`;
  3. the environment's `BEEVERFORGE_PORTUGUESE`;
  4. what it always was: the project's own variant when it is Portuguese, else Brazilian.
A message whose words DO say which variant decides before any of them.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.language import spoken
from beeverforge.memory import transcript
from beeverforge.product import engine, voice
from beeverforge.product import language as turn_language

PLAIN = "Olá, preciso de ajuda"
EUROPEAN = "Estou a tentar exportar o ficheiro, mas o utilizador da equipa não consegue."
BRAZILIAN = "Estou fazendo o arquivo, mas o usuário do time não consegue ver na tela."


@pytest.fixture(autouse=True)
def _no_environment(monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_PORTUGUESE", raising=False)


def _project(**kw) -> Project:
    return Project(name="books", repo_path="/t", language=kw.pop("language", "en"),
                   channel_id="C0OPS",
                   product=ProductConfig(docs_repo="a/b", channel_id="C0PROD", agent_name="Nina"),
                   **kw)


# ── the contract ────────────────────────────────────────────────────────────────────────────────

def test_a_project_may_name_its_portuguese():
    assert _project(portuguese="pt-PT").portuguese == "pt-PT"
    assert _project(portuguese="pt-BR").portuguese == "pt-BR"
    assert _project().portuguese == ""


@pytest.mark.parametrize("spelled,kept", [("pt-pt", "pt-PT"), ("PT_BR", "pt-BR")])
def test_it_is_read_however_a_person_spells_it(spelled, kept):
    assert _project(portuguese=spelled).portuguese == kept


@pytest.mark.parametrize("bad", ["pt", "pt-AO", "portugues", "en", "european"])
def test_a_value_that_names_no_variant_is_refused_at_load(bad):
    with pytest.raises(ValidationError, match="portuguese"):
        _project(portuguese=bad)


# ── the detector's order ────────────────────────────────────────────────────────────────────────

def test_without_anything_said_it_is_what_it_always_was():
    assert spoken.read(PLAIN) == "pt"
    assert spoken.speaking(PLAIN, project="en") == "pt-BR"
    assert spoken.speaking(PLAIN, project="pt-PT") == "pt-PT"


def test_the_installations_setting_decides_a_plain_portuguese():
    assert spoken.speaking(PLAIN, project="en", portuguese="pt-PT") == "pt-PT"
    assert spoken.speaking(PLAIN, project="pt-BR", portuguese="pt-PT") == "pt-PT"
    assert spoken.speaking(PLAIN, project="en", portuguese="pt-BR") == "pt-BR"


def test_the_conversation_s_last_variant_beats_the_setting():
    assert spoken.speaking(PLAIN, before=[BRAZILIAN], project="en", portuguese="pt-PT") == "pt-BR"
    assert spoken.speaking(PLAIN, before=[PLAIN, EUROPEAN], project="en",
                           portuguese="pt-BR") == "pt-PT"


def test_the_words_of_the_message_beat_everything():
    assert spoken.speaking(EUROPEAN, project="pt-BR", portuguese="pt-BR") == "pt-PT"
    assert spoken.speaking(BRAZILIAN, project="pt-PT", portuguese="pt-PT") == "pt-BR"


def test_the_setting_never_turns_another_language_into_portuguese():
    assert spoken.speaking("I need the system to let finance export the reports, please.",
                           project="en", portuguese="pt-PT") == "en"


def test_the_environment_decides_when_the_project_says_nothing(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PORTUGUESE", "pt-PT")
    assert turn_language.installation_portuguese(_project()) == "pt-PT"


def test_the_project_beats_the_environment(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PORTUGUESE", "pt-PT")
    assert turn_language.installation_portuguese(_project(portuguese="pt-BR")) == "pt-BR"


def test_an_environment_value_that_names_no_variant_is_said_and_ignored(monkeypatch, caplog):
    monkeypatch.setenv("BEEVERFORGE_PORTUGUESE", "european")
    assert turn_language.installation_portuguese(_project()) == ""
    assert "BEEVERFORGE_PORTUGUESE" in caplog.text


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


@pytest.fixture
def said_before(monkeypatch):
    held = SimpleNamespace(turns=[])
    monkeypatch.setattr(transcript, "record", lambda *a, **k: "ts1")
    monkeypatch.setattr(transcript, "recent", lambda *a, **k: list(held.turns))
    monkeypatch.setattr(transcript, "recent_window",
                        lambda *a, **k: transcript.Window(turns=list(held.turns)))
    return held


def _asked(project: Project, text: str) -> str:
    message = engine.Message(project="books", conversation="C0PROD", room="C0PROD",
                             speaker="U1", text=text)
    return engine.turn(project, message, module=_Blind())[-1].text


def test_a_plain_portuguese_message_on_a_pt_pt_installation_gets_pt_pt_sentences(said_before):
    said = _asked(_project(portuguese="pt-PT"), PLAIN)

    assert said == voice.unavailable(language="pt-PT")
    assert said != voice.unavailable(language="pt-BR")


def test_without_the_setting_the_same_message_is_answered_as_before(said_before):
    assert _asked(_project(), PLAIN) == voice.unavailable(language="pt-BR")


def test_the_model_is_given_the_european_rule_for_such_a_turn(said_before):
    message = engine.Message(project="books", conversation="C0PROD", room="C0PROD",
                             speaker="U1", text=PLAIN)
    seen, _module = turn_language.held_in(_project(portuguese="pt-PT"), message)

    assert seen.language == "pt-PT" and seen.recorded_language == "en"
    rule = voice.language_rules(seen.language, replying=True)
    for word in ("registar", "ecrã", "equipa", "a fazer"):
        assert word in rule, f"the European rule does not say {word!r}"
    assert "Brazilian" in rule and "gerund" in rule
    assert "você" in rule, "the address is not left to the model's default"
