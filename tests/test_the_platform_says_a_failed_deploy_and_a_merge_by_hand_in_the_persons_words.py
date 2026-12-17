"""The platform's lines about a deploy and a merge are said in the person's language, once.

SEEN LIVE, on a Portuguese conversation about a card parked after its deploy failed at the image
build: the line about the deploy printed the pipeline's stage path with its last segments twice and
the pipeline's own word "failure", the merge line said "Mergeado." (a word of no language), and,
about a card whose pull request a person completed by hand, the Tech Lead's answer said merged
twice and never said it was by hand.

THE RULES.
  1. A failed run's path says each segment once, whichever forge read it and whatever a record
     already holds (`stage_path`).
  2. The deploy's outcome is a word of the catalogue in the person's language, never the
     pipeline's `failure`.
  3. The merge line is the one statement of the merge: who (a display name) and by hand; the
     Tech Lead's own sentence that it is merged is dropped under it, as the product owner's is.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge import azure_devops
from beeverforge.adapters.forge.base import stage_path
from beeverforge.lifecycle import record, story
from beeverforge.techlead import comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    deployment,
)

STAGE = "Build in ACR, roll the app, verify"
FAILED = {"status": "failure", "stage": f"Deploy / {STAGE} / {STAGE} / {STAGE}"}


def _history(**facts):
    return record.History(rows=(SimpleNamespace(event="parked", by="the factory", ts="", why="",
                                                facts={"deploy": facts}),))


def test_a_path_with_a_repeated_segment_says_it_once():
    assert stage_path(f"Deploy / {STAGE} / {STAGE} / Run") == f"Deploy / {STAGE} / Run"
    assert stage_path(f"A / {STAGE} / A / {STAGE}") == f"A / {STAGE}"
    assert stage_path("") == ""


def test_the_pipelines_timeline_names_the_stage_once(monkeypatch):
    stage, job, task = ("Build in ACR", "Build in ACR", "Build in ACR")
    records = [{"id": "1", "name": stage, "type": "Stage", "parentId": ""},
               {"id": "2", "name": job, "type": "Job", "parentId": "1"},
               {"id": "3", "name": task, "type": "Task", "parentId": "2", "result": "failed"}]
    forge = azure_devops.AzureReposForge.__new__(azure_devops.AzureReposForge)
    forge._client = lambda: SimpleNamespace(call=lambda *a, **k: {"records": records},
                                            values=lambda *a, **k: [])

    assert forge.deploy_failure(run="9")["stage"] == "Build in ACR"


@pytest.mark.parametrize("language, word, at", [("en", "failed", "at"), ("pt-BR", "falhou", "em"),
                                                ("pt-PT", "falhou", "em")])
def test_the_deploy_line_says_the_outcome_in_the_persons_language_and_the_path_once(
        language, word, at):
    lines = story.key_lines(_history(**FAILED), card="7", language=language)
    line = next(x for x in lines if x.startswith("- Deploy"))

    assert line == f"- Deploy: {word} {at} Deploy / {STAGE}.", line
    assert "failure" not in line


def test_no_english_shaped_word_is_in_the_portuguese_lines():
    row = SimpleNamespace(event="merged", ts="", by="x", why="", facts={"merged_by": "ana.s"})
    deploy = _history(**FAILED).rows[0]
    text = "\n".join(story.key_lines(record.History(rows=(row, deploy)), card="7",
                                     language="pt-BR"))

    for word in ("failure", "Mergeado", "Deploy: failed", "Merged", "by hand"):
        assert word not in text, text


def _world(said: str, lines) -> comments.World:
    return comments.World(
        state_of=lambda card: SimpleNamespace(kind="ended", column="In review"),
        lifted=lambda card, pending: False, reply=lambda prompt, can: (said, ""),
        record_lines=lambda card, language: list(lines), column_names=lambda: ())


def _ask(deployment, said, language, body):
    row = SimpleNamespace(event="merged", ts="", by="the factory", why="",
                          facts={"merged_by": "an operator"})
    lines = story.key_lines(record.History(rows=(row,)), card="7", language=language)[1:]
    pending = comments.Pending(card="7", id="c1", author=ASKER, body=body, at="")
    return comments.reply_to(deployment, _world(said, lines), pending).text


def test_the_tech_leads_answer_says_the_merge_once_with_who_and_by_hand(deployment):
    said = _ask(deployment, "Good news. The change was merged earlier. Nothing holds it.", "en",
                "Where is #7?")

    assert said.lower().count("merged") == 1, said
    assert "Merged by an operator, by hand." in said
    assert "Good news." in said and "Nothing holds it." in said


def test_the_tech_leads_answer_says_the_merge_once_in_portuguese(deployment):
    said = _ask(deployment, "Tudo certo. A alteração foi integrada ontem.", "pt-BR",
                "Onde está o #7?")

    assert said.count("integrada") == 1, said
    assert "A mudança foi integrada por an operator, à mão." in said


def test_a_reply_that_denies_the_merge_is_kept(deployment):
    said = _ask(deployment, "It is not merged yet.", "en", "Where is #7?")

    assert "It is not merged yet." in said
