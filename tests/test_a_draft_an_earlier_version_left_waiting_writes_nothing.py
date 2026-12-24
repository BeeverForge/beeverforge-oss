"""A requirement draft that an earlier version staged for a yes is still on disk after an upgrade:
the yes is answered that it can no longer be confirmed, and nothing is written."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import confirm, staging
from beeverforge.product.role import ProductAnswer, RequirementDraft
from beeverforge.product.voice import cannot_be_confirmed_now


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path))
    staging._reset_for_tests()
    yield
    staging._reset_for_tests()


@pytest.mark.parametrize("language", ["pt-BR", "en"])
def test_a_yes_to_an_earlier_draft_is_told_to_ask_again_and_writes_nothing(language):
    project = SimpleNamespace(name="p", language=language,
                              product=SimpleNamespace(admins=["ana"], docs_repo="a/docs"))
    draft = RequirementDraft(title="Export the list", why="people ask", must_be_true=["a file"])
    staging.remember("room", {"kind": "draft", "answer": ProductAnswer(ok=True, draft=draft),
                              "asked_by": "ana", "requester": "ana"},
                     project=project, person="ana")
    written = []
    module = SimpleNamespace(propose=lambda *a, **k: written.append(a), _via="api")

    said = confirm.confirm(project, key="room",
                           entry=staging.pending_for("room", project=project),
                           module=module, user="ana", lang=language)

    assert str(said).startswith(cannot_be_confirmed_now(language=language))
    assert not written
    assert staging.pending_for("room", project=project) is None, "it was left waiting for a yes"
