"""The reads the panel makes on every page, made again with nothing changed, ask the forge only
whether something moved (#948). What is held is the number of requests, never a time."""

from __future__ import annotations

import threading

import pytest

from tests import the_git_bed
from tests.panel_reads_bed import PROJECT, Bed, publish
from tests.the_git_bed import a_repository_with_files

git_bed = the_git_bed.git_bed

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
def bed(tmp_path, monkeypatch, git_bed):
    from beeverforge.product.board import forget_board

    yield Bed(tmp_path / "bed", monkeypatch, git_bed, cards=95)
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

    requirements = bed.tree("context") / "requirements"
    first = sorted(requirements.glob("0*.md"))[0].read_text()
    (requirements / "0009-a-new-promise.md").write_text(first.replace("# ", "# New: ", 1))
    publish(bed.origins, "context")
    manifest = bed.tree(PROJECT) / ".beeverforge" / "project.yaml"
    manifest.write_text(manifest.read_text() + "review_mode: blocking\n")
    publish(bed.origins, PROJECT)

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


def test_the_requirements_list_reads_the_board_while_the_documents_come(bed, monkeypatch):
    """Each waits for the other to have started, so reading them one after the other leaves the
    first of them waiting for nothing."""
    from beeverforge.actions import catalog
    from beeverforge.product.module import ProductModule

    documents, board, met = threading.Event(), threading.Event(), {}
    context, read = ProductModule.context, catalog._read_for_the_list

    def waiting(name, mine, other, real):
        def call(module):
            mine.set()
            met.setdefault(name, other.wait(5))
            return real(module)

        return call

    client = bed.client()
    monkeypatch.setattr(ProductModule, "context", waiting("documents", documents, board, context))
    monkeypatch.setattr(catalog, "_read_for_the_list", waiting("board", board, documents, read))

    bed.read(client, "product_requirements")

    assert met == {"documents": True, "board": True}


def test_an_unmoved_checkout_holding_a_file_git_ignores_is_cleaned(tmp_path, git_bed):
    """A checkout served from the cache is what its branch holds, and a file git ignores is not."""
    from beeverforge.runtime.repo_cache import RepoCache

    url = a_repository_with_files(git_bed, tmp_path / "repo", {"a.txt": "a"}).as_uri()
    cache = RepoCache(root=tmp_path / "cache")
    assert cache.sync("p", url, "main") is not None
    master = tmp_path / "cache" / ".masters" / "p"
    (master / ".git" / "info").mkdir(exist_ok=True)
    (master / ".git" / "info" / "exclude").write_text("left.log\n")
    (master / "left.log").write_text("left behind")

    assert cache.sync("p", url, "main") is not None

    assert not (master / "left.log").exists()
