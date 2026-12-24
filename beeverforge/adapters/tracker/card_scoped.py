"""A tracker that writes its job's card, in the card's own repository (#725).

A job writes its card's bare id (`#1`) through the product's tracker, which never moves to the
card's repository (C-18, `card_repo._runner_view`). On a product of several GitHub repositories a
bare `#1` resolves against the tracker's default repository, so a job on `acme/web#1` edited and
commented `acme/api#1`. `CardScopedTracker` qualifies a bare ref that names the runner's OWN card
with the card's repository (`acme/web#1`) before the call reaches the tracker. Any other ref goes
through as written: another bare ref is still the default repository's, and a qualified one already
says where it lives. A card of the default repository is never wrapped (`scoped_to_card`).
"""

from __future__ import annotations

from typing import Any

from beeverforge.adapters.abilities import TRACKER
from beeverforge.contracts.refs import canonical_ref, split_repo_ref

#: the tracker methods whose first argument is a ticket ref
_REF_METHODS = frozenset({
    "get_ticket", "set_state", "comment", "comments", "assignees", "set_assignees", "add_label",
    "remove_label", "update_body", "update_title", "close_ticket", "reopen_ticket", "ticket_url",
    "ticket_summary", "link_child", "children_of",
})
#: the keyword names a ref goes by (`link_child` takes two): qualified however it is passed
_REF_PARAMS = ("ref", "parent_ref", "child_ref")


class CardScopedTracker:
    def __init__(self, inner: Any, card: str) -> None:
        self._inner = inner
        self._card_repo, bare = split_repo_ref(card, "")
        self._card_bare = canonical_ref(bare)

    def qualify(self, ref: object) -> object:
        repo, bare = split_repo_ref(str(ref or ""), "")
        if not repo and canonical_ref(bare) == self._card_bare:
            return f"{self._card_repo}#{self._card_bare}"
        return ref

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") or name == "_inner":
            raise AttributeError(name)
        attr = getattr(self._inner, name)
        if name in _REF_METHODS and callable(attr):
            def call(*args, **kwargs):
                refs = 2 if name == "link_child" else 1
                args = tuple(self.qualify(a) if i < refs else a for i, a in enumerate(args))
                kwargs = {k: self.qualify(v) if k in _REF_PARAMS else v
                          for k, v in kwargs.items()}
                return attr(*args, **kwargs)
            return call
        return attr


def scoped_to_card(tracker: Any, card: str) -> Any:
    """`tracker` writing `card` in the card's repository, when that is not the tracker's own.

    Only a tracker that declares `bare_ref_resolves_to_repo` (GitHub) resolves a bare ref against
    a repository: other rows (Jira, Azure Boards) key a card by an id that carries no
    repository, and are returned as they are."""
    if not TRACKER.ask(tracker, "bare_ref_resolves_to_repo", False):
        return tracker
    repo, _ = split_repo_ref(card, "")
    if not repo or repo.casefold() == (tracker.repo or "").casefold():
        return tracker
    return CardScopedTracker(tracker, card)
