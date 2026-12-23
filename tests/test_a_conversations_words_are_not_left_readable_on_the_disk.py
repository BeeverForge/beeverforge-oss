"""What a person said or sent is in no file another user of the machine can open, in no file left
behind a session's run, and in no log line (#16).

What the platform keeps of a conversation on purpose (its record, its index, the harness's own
session) is not this: that needs a decision."""

from __future__ import annotations

import logging
import stat
from types import SimpleNamespace

from beeverforge.adapters.agent.base import SessionTurn
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.product import attachments
from beeverforge.product.index import retrieval
from beeverforge.product.index.search import Found, Query
from beeverforge.product.role import ProductRole
from beeverforge.roles.desk import Shelf

WORDS = "the orange ledger is closed on fridays"


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_the_record_of_searches_and_a_file_somebody_sent_are_this_users_alone(tmp_path,
                                                                              monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path))
    retrieval.record("acme", by="turn", found=Found(Query(WORDS), []), conversation="person:ana")
    searches = retrieval.searches_path("acme")
    assert WORDS in searches.read_text() and _mode(searches) == 0o600

    sent = attachments.store("acme", conversation="person:ana", name="note.txt",
                             data=WORDS.encode())
    blob = next(tmp_path.rglob(f"blobs/{sent.id}"))
    assert blob.read_bytes() == WORDS.encode() and _mode(blob) == 0o600


def test_the_proposals_of_a_product_are_in_a_folder_closed_to_others(tmp_path):
    shelf = Shelf(tmp_path / "roles")
    shelf.propose(said=WORDS)
    assert _mode(shelf.where) == 0o700


def test_the_message_handed_to_a_session_is_gone_when_the_run_ends(tmp_path):
    harness = tmp_path / "harness"
    harness.write_text("#!/bin/sh\ncat > \"$HOME/heard\"\n")
    harness.chmod(0o755)
    home, page = tmp_path / "home", tmp_path / "page.md"
    page.write_text("page")
    turn = SessionTurn(message=WORDS, session="s", home=home, instructions=page,
                       tools=("true",), seconds=30)

    ClaudeCodeAdapter()._converse_once(
        turn, SimpleNamespace(harness_path=lambda _name: str(harness), extra_env=()),
        SimpleNamespace(path=tmp_path))

    assert WORDS in (home / "heard").read_text(), "the harness was handed the message"
    assert not (home / "message.txt").exists()


def test_a_verdict_that_cannot_be_read_is_logged_without_its_words(caplog):
    role = SimpleNamespace(_prompt=lambda *_a, **_k: "", _ask=lambda *_a, **_k: SimpleNamespace(
        ok=True, summary=f"well, {WORDS}", final_text=f"well, {WORDS}", raw_tail=""))
    with caplog.at_level(logging.WARNING, logger="beeverforge"):
        said = ProductRole.judge_acceptance(role, sandbox=None, workspace=None, reply="hm",
                                            delivered="a report")
    assert said not in ("worked", "did-not-work")
    assert "unparseable acceptance verdict" in caplog.text and "orange" not in caplog.text
