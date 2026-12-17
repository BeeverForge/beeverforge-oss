"""The Tech Lead's reply to a comment on a card is in the commenter's language, in the project's
variant, every sentence of it.

SEEN ON A LIVE CHECK: replies on cards mixed English and Portuguese, and used Brazilian Portuguese on
a project that declares European Portuguese. Three causes, one pattern — a sentence in the comment's
language filled with a detail some other part wrote in its own:

  * the comment's language was the language reader's bare answer: Portuguese that names no variant
    read as Brazilian, whatever the project declares;
  * the acts done on the commenter's word answered in the PROJECT's language (the module that sends
    a change back, the Tech Lead's queue), and their sentence went inside the reply;
  * what a held job waits on ("a decision", "a merge") went into a Portuguese sentence in English.

THE RULE, held here: the reply's language is the comment's, and when that is the project's
language, the project's variant (`comments._language`); every act done for the comment speaks it
(`live_world(language=…)`, `product.language.speaking_in`); and what a job waits on is said in it
(`card_state.said_waiting_on`), as `voice.wait_cannot_be` did for a refused wait.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from beeverforge.techlead import comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _queued,
    _refined,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import answered_whole

#: what each English phrase of a held job's wait reads in a sentence a person gets
WAITS = ("a decision", "a merge", "a production approval", "the provider's rate limit",
         "nothing that can advance it", "a person")


def _in(language: str, **more):
    return SimpleNamespace(name="acme", language=language, **more)


@pytest.mark.parametrize(("declared", "body", "expected"), [
    # Portuguese that names no variant takes the project's
    ("pt-PT", "Podem avançar com este cartão, por favor?", "pt-PT"),
    # …and so does Portuguese whose words are Brazilian: the project's variant is the reply's
    ("pt-PT", "Vocês podem registrar isso no cartão? Estou esperando a resposta.", "pt-PT"),
    ("pt-BR", "Podem avançar com este cartão, por favor?", "pt-BR"),
    # a comment in another language is answered in it
    ("pt-PT", "Can you start this card, please? The data is ready now.", "en"),
    ("en", "Podem avançar com este cartão, por favor?", "pt-BR"),
])
def test_the_reply_is_in_the_comments_language_and_the_projects_variant(declared, body, expected):
    assert comments._language(_in(declared), body) == expected


def test_a_project_that_says_which_portuguese_it_speaks_is_answered_in_it():
    english = _in("en", portuguese="pt-PT")
    assert comments._language(english, "Podem avançar com este cartão, por favor?") == "pt-PT"


def test_a_sentence_of_the_reply_reads_as_portugal_writes_it():
    said = comments._say("nobody_known", comments._language(
        _in("pt-PT"), "Podem avançar com este cartão, por favor?"))
    assert "está a pedir" in said and "está pedindo" not in said


@pytest.mark.parametrize("language", ["pt-BR", "pt-PT"])
@pytest.mark.parametrize("on", WAITS)
def test_what_a_held_job_waits_on_is_said_in_the_comments_language(language, on):
    said = comments.held_reply("12", None, waiting_on=on, language=language)
    assert on not in said, said
    assert card_state.said_waiting_on(on, language) in said
    parked = card_state.CardState(ref="12", kind=card_state.PARKED, waiting_on=on)
    assert on not in card_state.said(parked, language=language)


def test_a_wait_nobody_has_a_sentence_for_is_said_as_it_was_written():
    assert card_state.said_waiting_on("the build service", "pt-BR") == "the build service"
    assert card_state.said_waiting_on("", "pt-BR") == card_state.said_waiting_on("a person",
                                                                                 "pt-BR")


def test_the_queue_the_tech_lead_asks_for_answers_in_the_comments_language(
        deployment, monkeypatch):
    """The hold lifted and the card queued: the Tech Lead's queue answered in the project's language
    inside a reply in the comment's."""
    import beeverforge.product.techlead_asks as asks
    from beeverforge.adapters.agent import registry
    from beeverforge.contracts.run import AgentRunResult

    project = deployment.model_copy(update={"language": "pt-PT"})
    ref = _queued(project)
    _refined(project, ref)
    tracker = _tracker(project)
    # a product admin's word: only theirs queues a card (`comments.World.act`, the one rule)
    tracker.say(ref, "The data is on the card now, so you can go ahead with it.", author=ADMIN)
    spoken: list[str] = []

    async def queued(world, card, *, by):
        spoken.append(world.language)
        return {"ok": True, "said": "It is in the queue."}

    monkeypatch.setattr(asks, "ask_queue", queued)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    monkeypatch.setattr(registry, "build_asker", lambda project, role="techlead": SimpleNamespace(
        name="stub", ask=lambda **kw: AgentRunResult(ok=True, summary='{"go_on": true}')))

    [out] = answered_whole(project, tracker)

    assert spoken == ["en"], "the queue was asked in another language than the reply's"
    assert out["outcome"] == "queued" and "I read your comment" in out["text"], out


def test_the_change_sent_back_on_the_comment_answers_in_its_language(deployment, monkeypatch):
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.module import ProductModule

    project = deployment.model_copy(update={"language": "pt-PT"})
    spoken: list[str] = []

    def send_back(self, card, *, actor, instruction, vouched):
        spoken.append(self.project.language)
        return WriteResult(ok=False, detail="recusado", refusal="not_waiting")

    monkeypatch.setattr(ProductModule, "send_back", send_back)
    world = comments.live_world(project, _tracker(project), language="en")
    pending = comments.Pending(card="12", id="c1", author="ops", body="Please fix the export.",
                               at="", operator=True)

    sent, said, _left = world.send_back(pending)

    assert spoken == ["en"] and not sent and said == "recusado"
    assert project.language == "pt-PT", "the project the module was told of is a copy"
