"""The reads the panel makes on every page, made again with nothing changed, ask the forge only
whether something moved (#948). What is held is the number of requests, never a time."""

from __future__ import annotations

import threading

import pytest

from tests.panel_reads_bed import PROJECT, Bed, publish

#: What each read asks of the forge when nothing has changed since the last one. One `ls-remote`
#: per repository it stands on, and for the board what a hosted board cannot say without being read.
AGAIN = {
    "projects": {"git ls-remote": 1},
    "floor": {"git ls-remote": 1},
    "floor of one": {"git ls-remote": 1},
    "factory": {"git ls-remote": 1},
    "board and card": {"board.columns": 1, "tracker.list_tickets": 2, "tracker.get_ticket": 1,
                       "tracker.comments": 1},
    "product_status": {"git ls-remote": 2},
    "product_requirements": {"git ls-remote": 2, "tracker.list_tickets": 1, "board.columns": 1},
}


@pytest.fixture
def bed(tmp_path, monkeypatch):
    from beeverforge.product.board import forget_board

    yield Bed(tmp_path / "bed", monkeypatch, cards=95)
    forget_board()


@pytest.mark.parametrize("name", list(AGAIN))
def test_a_read_made_again_asks_only_what_could_have_changed(bed, name):
    client = bed.client()
    bed.read(client, name)
    bed.calls.take()

    bed.read(client, name)

    assert dict(bed.calls.take()) == AGAIN[name]


def test_what_was_merged_since_the_last_read_is_in_the_next_one(bed):
    client = bed.client()
    before = bed.read(client, "product_status")["data"]["requirements"]
    assert bed.read(client, "factory")["review_mode"] == "advisory"

    requirements = bed.trees / "context" / "requirements"
    first = sorted(requirements.glob("0*.md"))[0].read_text()
    (requirements / "0009-a-new-promise.md").write_text(first.replace("# ", "# New: ", 1))
    publish(bed.origins, "context", bed.trees / "context")
    manifest = bed.trees / PROJECT / ".beeverforge" / "project.yaml"
    manifest.write_text(manifest.read_text() + "review_mode: blocking\n")
    publish(bed.origins, PROJECT, bed.trees / PROJECT)

    assert bed.read(client, "product_status")["data"]["requirements"] == before + 1
    assert bed.read(client, "factory")["review_mode"] == "blocking"


def test_a_card_filed_since_the_last_read_is_on_the_next_board(bed):
    from beeverforge.adapters.tracker.registry import build_tracker

    client = bed.client()
    bed.read(client, "board and card")
    ref = build_tracker(bed.project).create_ticket(title="filed just now", body="x").lstrip("#")

    assert ref in {c["ref"] for c in bed.read(client, "board and card")["cards"]}


def test_the_open_card_is_read_beside_the_lists(bed, monkeypatch):
    """Its two requests do not wait for the board's lists: a list that is still being answered
    finds the card already asked for."""
    from beeverforge.adapters.tracker.local import LocalTracker

    asked, seen = threading.Event(), []
    one, many = LocalTracker.get_ticket, LocalTracker.list_tickets

    def get_ticket(self, ref):
        asked.set()
        return one(self, ref)

    def list_tickets(self, **kw):
        seen.append(asked.wait(5))
        return many(self, **kw)

    client = bed.client()
    monkeypatch.setattr(LocalTracker, "get_ticket", get_ticket)
    monkeypatch.setattr(LocalTracker, "list_tickets", list_tickets)

    card = bed.read(client, "board and card")["card"]

    assert seen and all(seen) and card["readable"]
