"""The platform's lines under a role's answer say where a deploy stopped once, speak the language
of the person asking, and read a short question in the language it is written in.

SEEN LIVE, on a Portuguese question about a card whose deploy failed ("Porque falhou o deploy do
#165?"): the stage path was printed twice, the line that says the operators were told was English
under a Portuguese answer, and the whole block of platform lines was English because the question
was read as English.

THE RULES.
  1. The stage a deploy stopped at is said once in the record's lines, by the deploy line; the line
     that says why gives the reason, in every language of the catalogue.
  2. What a person reads about a notice to the operators follows the language of the person's own
     message, not the project's; what is written for the operators keeps its own.
  3. A short Portuguese question made of loanwords and common words ("Porque falhou o deploy?") is
     read as Portuguese, and a short English one never is. When the words cannot tell, the answer
     keeps what the conversation was speaking, then the project's language (unchanged).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.language import spoken
from beeverforge.lifecycle import record, story
from beeverforge.techlead import comments, conversation

STAGE = "Ship / Roll the app out"
REASON = "tar: ./lib.so: Cannot write: No space left on device"
FAILED = {"status": "failure", "stage": STAGE, "excerpt": REASON}


def _lines(language: str) -> list[str]:
    row = SimpleNamespace(event="parked", by="the factory", ts="", why="", facts={"deploy": FAILED})
    return story.key_lines(record.History(rows=(row,)), card="9", language=language)


# ── 1. where it stopped, once ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_stage_a_deploy_stopped_at_is_said_once_and_the_reason_line_gives_the_reason(language):
    lines = _lines(language)

    assert "\n".join(lines).count(STAGE) == 1, lines
    assert any(STAGE in x and x.startswith("- Deploy:") for x in lines), lines
    why = [x for x in lines if "No space left on device" in x]
    assert len(why) == 1 and STAGE not in why[0], why


def test_the_portuguese_reason_line_is_in_portuguese():
    for language in ("pt-BR", "pt-PT"):
        why = [x for x in _lines(language) if "No space left" in x]
        assert why and why[0].startswith("- Por que o deploy falhou: "), why


def test_a_deploy_that_names_no_stage_still_gets_its_reason_line():
    row = SimpleNamespace(event="parked", by="x", ts="", why="",
                          facts={"deploy": {"status": "failure", "excerpt": REASON}})
    lines = story.key_lines(record.History(rows=(row,)), card="9", language="en")

    assert any("No space left on device" in x for x in lines), lines


# ── 2. the notice line is the asker's language ─────────────────────────────────────────────────

class _Project:
    name, language = "books", "en"


def _capture(monkeypatch) -> list:
    from beeverforge.ops import notice

    seen: list = []

    def notify(project, **kw):
        seen.append(kw["language"])
        return SimpleNamespace(said="told")

    monkeypatch.setattr(notice, "notify", notify)
    return seen

TAG = "Nothing to do here.\n[[AVISO_OPERADORES: the disk of the build machine is full; #9]]"


def test_a_notice_is_told_in_the_language_of_the_comment_not_the_projects(monkeypatch):
    seen = _capture(monkeypatch)

    conversation.tell_the_operators(_Project(), TAG, question="Porque falhou o deploy?",
                                    language="pt-PT")

    assert seen == ["pt-PT"]


@pytest.mark.parametrize("own_room", [False, True])
def test_the_answer_hands_the_askers_language_to_its_notice(monkeypatch, tmp_path, own_room):
    from beeverforge.adapters import agent as agent_module

    seen = _capture(monkeypatch)

    class _Harness:
        def chat(self, **_kw):
            return SimpleNamespace(final_text=TAG, result="", ok=True)

    monkeypatch.setattr(conversation, "gather_jobs", lambda _p: [])
    monkeypatch.setattr(conversation, "clone_repo", lambda _p: (tmp_path / "checkout", False))
    monkeypatch.setattr(agent_module, "build_techlead", lambda _p: _Harness())
    monkeypatch.setattr(conversation, "answer_text", lambda res: res.final_text)

    conversation.answer(_Project(), "Porque falhou o deploy?", thread="t", language="pt-PT",
                        in_its_own_room=own_room)

    assert seen == ["pt-PT"]


def test_a_notice_without_a_known_language_keeps_the_projects(monkeypatch):
    seen = _capture(monkeypatch)

    conversation.tell_the_operators(_Project(), TAG, question="Why?")

    assert seen == ["en"]


def test_the_comments_answer_asks_the_tech_lead_in_the_comments_language(monkeypatch):
    got: dict = {}

    def answer(project, prompt, **kw):
        got.update(kw)
        return SimpleNamespace(text="ok", suggestion=None, failed="")

    monkeypatch.setattr(conversation, "answer", answer)
    world = comments.live_world(_Project(), SimpleNamespace(), language="pt-PT")

    world.reply("a prompt", ())

    assert got.get("language") == "pt-PT", got


# ── 3. a short question is read in its language ────────────────────────────────────────────────

PORTUGUESE = [
    "Porque falhou o deploy do #165?",
    "Porque falhou o build?",
    "Falhou o pipeline do #20?",
    "O pipeline passou?",
    "O build quebrou outra vez?",
    "Por que o pipeline falhou?",
    "O deploy do #3 terminou?",
    "Porque parou o deploy do #8?",
    "Mudou o card de coluna?",
    "Fizeram o merge?",
    "O merge do #12 foi feito?",
    "O pull request já foi aprovado?",
    "Quem aprovou o pull request?",
    "O card #31 está parado porquê?",
    "Cadê o pull request do #4?",
    "O que aconteceu com o deploy?",
    "O pull request do #8?",
]
ENGLISH = [
    "Why did the deploy of #165 fail?",
    "Is it done?",
    "Deploy failed?",
    "Merge failed?",
    "Build failed again",
    "Pipeline passed?",
    "Did the merge of #12 happen?",
    "Why is the pipeline red?",
    "Has the pull request been approved?",
    "What happened to the build?",
    "Is the card #31 stuck?",
    "Who approved the pull request?",
    "Did the build break again?",
    "Is #14 in production?",
    "Deploy done?",
    "Where is the card #6?",
]


@pytest.mark.parametrize("text", PORTUGUESE)
def test_a_short_portuguese_question_with_loanwords_reads_as_portuguese(text):
    assert (spoken.read(text) or "").startswith("pt"), text
    assert spoken.speaking(text, project="en").startswith("pt"), text


@pytest.mark.parametrize("text", ENGLISH)
def test_a_short_english_question_never_reads_as_portuguese(text):
    assert not (spoken.read(text) or "").startswith("pt"), text
    assert spoken.speaking(text, project="en") == "en", text


@pytest.mark.parametrize("text", ["Deploy failed?", "Merge failed?", "Build failed again"])
def test_words_that_cannot_tell_keep_the_conversations_language_then_the_projects(text):
    assert spoken.read(text) is None
    assert spoken.speaking(text, before=["Porque falhou o deploy?"], project="en").startswith("pt")
    assert spoken.speaking(text, project="pt-PT") == "pt-PT"
    assert spoken.speaking(text, project="en") == "en"


@pytest.mark.parametrize("text", ["O sea, no sé", "O sea que no funciona", "Il bijou o il genou",
                                  "Un bayou", "Mete el #12 o el #13"])
def test_other_languages_are_not_read_as_portuguese_by_these_endings(text):
    assert not (spoken.read(text) or "").startswith("pt"), text
