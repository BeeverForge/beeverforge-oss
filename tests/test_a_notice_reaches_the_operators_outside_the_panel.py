"""A notice to the operators reaches a channel outside the panel, when the deployment names one.

THE RULES PINNED HERE:
  1. a deployment that names a notifier kind for its operators (`BEEVERFORGE_OPERATORS_NOTIFIER`)
     has each NEW notice sent there once, with the project, the card and what was seen;
  2. a notice raised again the same day is not sent again;
  3. a notice is never sent with a credential in it;
  4. a deployment that names nothing, names the panel, or names a row that cannot post, loses
     nothing: the inbox and the log hold the notice as before.
"""
from __future__ import annotations

import pytest

from beeverforge.adapters.notify import registry
from beeverforge.ops import notice
from tests import test_a_role_tells_the_operators_and_never_sends_the_person as shared

KEY = shared.KEY
_Project = shared._Project
# the autouse fixtures of the shared file, bound here so pytest applies them to this module too
sink = shared.sink
commented = shared.commented

SEEN = "#71 still says it waits for #57, which was split into its parts"
SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


class _Outside:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def notify(self, *, message: str, level: str = "info", about: str = "") -> str | None:
        self.sent.append({"message": message, "level": level, "about": about})
        return "1"


@pytest.fixture
def outside(monkeypatch):
    chat = _Outside()
    monkeypatch.setitem(registry.NOTIFIERS, "chatty", lambda project: chat)
    monkeypatch.setenv(registry.OPERATORS_ENV, "chatty")
    return chat


def _raised(**kw) -> notice.Notice:
    given = {"seen": SEEN, "words": "why does #71 not move?", "card": "#71", "conversation": KEY}
    return notice.notify(_Project(), **{**given, **kw})


def test_a_new_notice_is_sent_outside_the_panel_with_the_project_the_card_and_what_was_seen(
        outside):
    raised = _raised()
    assert len(outside.sent) == 1
    one = outside.sent[0]
    assert "books" in one["message"] and "#71" in one["message"] and SEEN in one["message"]
    assert raised.id in one["message"]
    assert one["level"] == "action_required"


def test_the_same_notice_raised_again_is_sent_once(outside):
    _raised()
    again = _raised(words="")
    assert again.again and len(outside.sent) == 1


def test_a_credential_is_never_sent_outside(outside):
    _raised(seen=f"{SEEN}; the token {SECRET} was rejected", words=f"my key is {SECRET}")
    assert len(outside.sent) == 1
    assert SECRET not in outside.sent[0]["message"]


def test_a_deployment_that_names_nothing_sends_nothing_and_loses_nothing(monkeypatch):
    monkeypatch.delenv(registry.OPERATORS_ENV, raising=False)
    raised = _raised()
    assert raised.inbox


def test_naming_the_panel_is_naming_nothing_outside(monkeypatch):
    monkeypatch.setenv(registry.OPERATORS_ENV, "panel")
    assert registry.operators_notifier(_Project()) is None


def test_a_row_that_cannot_post_leaves_the_notice_in_the_inbox(monkeypatch, caplog):
    monkeypatch.setitem(registry.NOTIFIERS, "chatty",
                        lambda project: registry.CannotPost(missing=("CHATTY_TOKEN",)))
    monkeypatch.setenv(registry.OPERATORS_ENV, "chatty")
    raised = _raised()
    assert raised.inbox and "CHATTY_TOKEN" in caplog.text


def test_a_row_that_raises_when_it_speaks_leaves_the_notice_in_the_inbox(monkeypatch, caplog):
    class _Broken:
        def notify(self, **_):
            raise RuntimeError("down")

    monkeypatch.setitem(registry.NOTIFIERS, "chatty", lambda project: _Broken())
    monkeypatch.setenv(registry.OPERATORS_ENV, "chatty")
    raised = _raised()
    assert raised.inbox and "OPERATOR_NOTICE_UNSENT" in caplog.text
