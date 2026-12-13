"""A card the pre-flight sizer splits keeps its front matter in every child (#62).

`_child_body` carries the parent's sections (#624) but wrote no front matter, so a child lost the
`base_branch`, `belongs_to`, `depends_on` and `relevant_docs` that `parse_ticket_body` reads from
the fence: it ran on the default branch, outside its epic, without what the parent waited for and
without the documents the parent named. Driven through the real `_do_split` over the real
`LocalTracker`, the children read back through the real `get_ticket`.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.local import LocalTracker
from beeverforge.adapters.tracker.parse import front_matter_of
from beeverforge.runtime.temporal import activities as acts
from tests.test_a_card_the_sizer_splits_keeps_what_its_author_wrote import (
    CHILDREN,
    PARENT_BODY,
    _split,
)


@pytest.fixture
def board(tmp_path, monkeypatch):
    """One project on the local row, with the split's outside reads pointed at it."""
    def _open():
        tracker = LocalTracker("acme", db_path=tmp_path / "board.db")
        monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
        monkeypatch.setattr(acts.ProjectRegistry, "get",
                            lambda self, name: SimpleNamespace(name="acme", language="en"))
        import beeverforge.loader
        monkeypatch.setattr(beeverforge.loader, "load_manifest",
                            lambda project: SimpleNamespace(split_to_todo=False))
        return tracker
    return _open


FENCE = (
    "---\n"
    "base_branch: release/2.4\n"
    "belongs_to: '#40'\n"
    "depends_on: ['#7', '#9']\n"
    "relevant_docs:\n  - docs/adr/0013-preflight-sizing-effort-budget-recovery.md\n"
    "labels_seen: [garden]\n"
    "---\n"
)


def test_every_child_runs_on_the_parents_base_branch_in_its_epic_with_its_documents(board):
    _parent, kids = _split(board(), body=FENCE + PARENT_BODY)

    assert len(kids) == len(CHILDREN)
    for kid in kids:
        assert kid.base_branch == "release/2.4"
        assert kid.belongs_to == "#40"
        assert kid.relevant_docs == ["docs/adr/0013-preflight-sizing-effort-budget-recovery.md"]


def test_every_child_waits_for_what_the_parent_waited_for(board):
    _parent, kids = _split(board(), body=FENCE + PARENT_BODY)

    for kid in kids:
        assert kid.depends_on[:2] == ["#7", "#9"]


def test_a_later_child_still_depends_on_the_earlier_ones_beside_the_parents_dependencies(board):
    tracker = board()
    parent, kids = _split(tracker, body=FENCE + PARENT_BODY)
    refs = tracker.children_of(parent)

    for i, kid in enumerate(kids):
        assert kid.depends_on == ["#7", "#9", *refs[:i]]


def test_a_fence_larger_than_the_limit_leaves_the_carried_block_out_without_failing():
    body = acts._child_body({"title": "t", "objective": "o", "criteria": ["c"]}, "#1", 1, 2,
                            carried=("", [("Scope", "word " * 50)]), limit=20,
                            front={"base_branch": "release/2.4"})

    assert body.startswith("---\nbase_branch: release/2.4\n")
    assert "From the parent card" not in body


def test_a_front_matter_key_nothing_reads_is_kept_as_written(board):
    _parent, kids = _split(board(), body=FENCE + PARENT_BODY)

    for kid in kids:
        assert front_matter_of(kid.raw)["labels_seen"] == ["garden"]


def test_a_parent_with_no_front_matter_gives_children_only_the_tech_leads_decision(board):
    """#1025: a child is a card the Tech Lead wrote, so what it waits for is decided — the split's
    order and nothing else — and no other key of a fence the parent did not have appears."""
    tracker = board()
    parent, kids = _split(tracker)
    refs = tracker.children_of(parent)

    for i, kid in enumerate(kids):
        assert kid.base_branch is None and kid.belongs_to is None
        assert kid.depends_on == refs[:i] and kid.waits_decided.by == "tech-lead"
        assert set(front_matter_of(kid.raw)) == {"depends_on", "depends_on_decided_by",
                                                 "depends_on_decided_at"}


def test_a_dependency_written_bare_is_one_dependency(board):
    """`depends_on: '#7'` is one ref, never `#` and `7` (its own review of #62)."""
    tracker = board()
    parent, kids = _split(tracker, body="---\ndepends_on: '#7'\n---\n" + PARENT_BODY)
    refs = tracker.children_of(parent)

    for i, kid in enumerate(kids):
        assert kid.depends_on == ["#7", *refs[:i]]


def test_the_fence_counts_toward_the_trackers_limit():
    """A body that fits the limit without a fence still fits it with one: the carried block is cut
    to make room, never the limit overrun (its own review of #62)."""
    child = {"title": "t", "objective": "o", "criteria": ["c"]}
    carried = ("", [("Scope", "word " * 60)])
    limit = len(acts._child_body(child, "#1", 1, 2, carried=carried, limit=100_000))

    body = acts._child_body(child, "#1", 1, 2, carried=carried, limit=limit,
                            front={"base_branch": "release/2.4"})

    assert body.startswith("---\nbase_branch: release/2.4\n")
    assert len(body) <= limit, (len(body), limit)
