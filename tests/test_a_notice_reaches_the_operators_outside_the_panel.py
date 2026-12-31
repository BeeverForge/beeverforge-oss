"""A notice to the operators reaches a channel outside the panel, when the deployment names one.

THE RULES PINNED HERE:
  1. a deployment that names a notifier kind for its operators (`BEEVERFORGE_OPERATORS_NOTIFIER`)
     has each NEW notice sent there once, with the project, the card and what was seen;
  2. a notice raised again the same day is not sent again;
  3. a notice is never sent with a credential in it;
  4. a deployment that names nothing, names the panel, or names a row that cannot post, loses
     nothing: the inbox and the log hold the notice as before;
  5. one the Tech Lead's session had first is sent when it becomes a person's, and not before;
  6. the channel is the deployment's, one for every project: never a project's own.
"""
from __future__ import annotations

import pytest

from beeverforge.adapters.notify import registry
from beeverforge.ops import notice
from tests import test_a_role_tells_the_operators_and_never_sends_the_person as shared
from tests.a_techlead_session import floor, git_bed

__all__ = ["floor", "git_bed"]  # the fixtures, imported by name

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
    notice._reset_for_tests()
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


def test_a_deployment_that_names_nothing_sends_nothing_and_loses_nothing(outside, monkeypatch):
    monkeypatch.delenv(registry.OPERATORS_ENV)
    raised = _raised()
    assert raised.inbox and outside.sent == []


def test_a_kind_nobody_installed_is_said_by_name_and_leaves_the_notice_in_the_inbox(
        monkeypatch, caplog):
    monkeypatch.setenv(registry.OPERATORS_ENV, "pigeon")
    assert _raised().inbox
    assert registry.OPERATORS_ENV in caplog.text and "'pigeon'" in caplog.text


def test_a_row_that_posts_only_to_a_projects_own_channel_is_refused_by_name(monkeypatch, caplog):
    """The operators' channel is one for the deployment: a row built for a project would send each
    notice to the project's own people, who had it already."""
    mine = _Outside()
    monkeypatch.setitem(registry.NOTIFIERS, "chatty", lambda project: mine if project is not None
                        else registry.CannotPost(missing=("the project's channel_id",)))
    monkeypatch.setenv(registry.OPERATORS_ENV, "chatty")
    assert _raised().inbox
    assert mine.sent == [] and "the project's channel_id" in caplog.text


def test_a_notice_the_inbox_does_not_take_is_sent_once_however_often_it_is_raised(
        outside, monkeypatch):
    monkeypatch.setattr(notice, "_to_the_inbox", lambda *_a, **_kw: False)
    for _ in range(3):
        assert not _raised(words="").inbox
    assert len(outside.sent) == 1


def test_a_notice_past_the_days_bound_is_sent_too(outside, monkeypatch):
    monkeypatch.setattr(notice, "PER_DAY", 1)
    _raised()
    bounded = _raised(card="#72", seen="#72 waits for a key nobody has")
    _raised(card="#72", seen="#72 waits for a key nobody has")
    assert bounded.bounded and len(outside.sent) == 2
    assert "#72" in outside.sent[1]["message"]


def test_a_slow_channel_keeps_no_other_notice_waiting(outside, monkeypatch):
    free: list[bool] = []
    monkeypatch.setattr(outside, "notify", lambda **_kw: free.append(not notice._LOCK.locked()))
    _raised()
    assert free == [True]


def _of_a_session(floor):
    from beeverforge.contracts import tech_lead as authority

    project = floor.session.project
    project.tech_lead = authority.TechLeadAuthority(mode="session")
    return project


def test_one_the_tech_leads_session_passes_on_is_sent_when_it_becomes_a_persons(floor, outside):
    project = _of_a_session(floor)
    raised = notice.notify(project, seen=SEEN, card="4", conversation=KEY)
    assert outside.sent == [], "it is the session's work first"

    assert notice.to_people(project, raised.id, tried="Its key was refused twice.")

    assert len(outside.sent) == 1
    assert raised.id in outside.sent[0]["message"] and SEEN in outside.sent[0]["message"]


def test_one_that_could_not_be_kept_for_the_session_is_sent(floor, outside, monkeypatch):
    from beeverforge.memory import messages

    project = _of_a_session(floor)
    monkeypatch.setattr(messages, "hold", lambda *_a, **_kw: False)
    assert notice.notify(project, seen=SEEN, card="4", conversation=KEY).inbox
    assert len(outside.sent) == 1


def test_naming_the_panel_is_naming_nothing_outside(monkeypatch):
    monkeypatch.setenv(registry.OPERATORS_ENV, "panel")
    assert registry.operators_notifier() is None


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
