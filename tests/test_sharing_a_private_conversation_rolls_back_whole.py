"""A private conversation that fails to be shared is left exactly as it was (review of the
flow-v2 PR).

`sessions.share` moves four stores to the new shared conversation: the lines, the files, the plan
and the registry entry. Its rollback took back the lines, the files and the entry, and not the
plan; a plan move that failed after it wrote left the plan under a conversation that was then
forgotten. The rollback now takes back all four, each on its own, so that one that fails does not
hide the others, and it says which one in the log.
"""

from __future__ import annotations

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import transcript
from beeverforge.product import attachments, plans, sessions, shared
from beeverforge.product.key import product_key

PRIVATE = "person:ana~aaaa1"
_SENT: dict[str, str] = {}


@pytest.fixture
def acme(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    project = Project(name="acme", repo_path="/t", language="en",
                      tracker=ProviderRef(kind="github", repo="a/b"),
                      forge=ProviderRef(kind="github", repo="a/b"),
                      product=ProductConfig(docs_repo="acme/docs", agent_name="Clara",
                                            admins=["boss"]))
    transcript.record(project, thread=PRIVATE, role="person", actor="ana", text="export to CSV?")
    transcript.record(project, thread=PRIVATE, role="agent", text="Yes, I can write that down.")
    plans.record(project, PRIVATE, ["Export to CSV", "Filter by month"], by="ana")
    sent = attachments.store(product_key(project), conversation=PRIVATE, name="notes.txt",
                             data=b"hello")
    _SENT[project.name] = sent.id          # what the tests look for again
    return project


def _write_then_fail(real):
    """A plan move that writes and then fails: the case a rollback has to undo."""
    def move(project, old, new):
        real(project, old, new)
        raise OSError("the disk went away after the plan was written")
    return move


def test_a_plan_move_that_fails_leaves_the_plan_with_the_private_conversation(acme, monkeypatch):
    monkeypatch.setattr(plans, "move_conversation", _write_then_fail(plans.move_conversation))
    with pytest.raises(OSError, match="plan was written"):
        sessions.share(acme, conversation=PRIVATE, name="Export", by="ana")
    assert plans.current(acme, PRIVATE) is not None
    assert [i.title for i in plans.current(acme, PRIVATE).items] == [
        "Export to CSV", "Filter by month"]
    assert shared.listed(product_key(acme)) == []


def test_a_failed_share_leaves_every_store_as_it_was(acme, monkeypatch):
    monkeypatch.setattr(plans, "move_conversation", _write_then_fail(plans.move_conversation))
    with pytest.raises(OSError):
        sessions.share(acme, conversation=PRIVATE, name="Export", by="ana")
    key = product_key(acme)
    assert [t.text for t in transcript.recent(acme, thread=PRIVATE)] == [
        "export to CSV?", "Yes, I can write that down."]
    assert attachments.find(key, conversation=PRIVATE, ident=_SENT[acme.name]) is not None
    assert [p.conversation for p in plans._all(acme)] == [PRIVATE]  # noqa: SLF001


def test_a_rollback_step_that_fails_does_not_hide_the_others_and_is_said(
        acme, monkeypatch, caplog):
    monkeypatch.setattr(plans, "move_conversation", _write_then_fail(plans.move_conversation))
    real = attachments.move_conversation
    calls = []

    def flaky(key, old, new):
        calls.append((old, new))
        if len(calls) == 2:        # the move back
            raise OSError("cannot take the files back")
        return real(key, old, new)

    monkeypatch.setattr(attachments, "move_conversation", flaky)
    with caplog.at_level("WARNING"), pytest.raises(OSError, match="plan was written"):
        sessions.share(acme, conversation=PRIVATE, name="Export", by="ana")
    assert plans.current(acme, PRIVATE) is not None          # the plan was still taken back
    assert "BEEVERFORGE_PRODUCT_SHARE_NOT_ROLLED_BACK" in caplog.text and "step=files" in caplog.text
