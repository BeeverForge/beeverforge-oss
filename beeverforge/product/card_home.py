"""THE REPOSITORY OF A CARD THAT IS ON THE BOARD ALREADY (#1609).

A card is given its repository when it is written. One written with none, or with another, was
held at every start and nothing could put it right. `given` is what its text then says, read back
where every start reads it (`repository_of`, `belongs_to`); `take` is the half a text cannot say,
on a board that keeps the repository beside the card. `refused` is asked before either.

A card is not moved from under its change: one with an open pull request, or held by a job, keeps
its repository."""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.adapters.abilities import TRACKER
from beeverforge.adapters.tracker.parse import (
    repository_named,
    with_repository,
    without_repository,
)
from beeverforge.adapters.tracker.registry import holds_the_repository
from beeverforge.contracts.refs import canonical_ref, split_repo_ref
from beeverforge.product import card_text
from beeverforge.product.authoring import _whose_change_on
from beeverforge.product.config import repo_match


def home_of(module, ref, repository: str) -> str:
    """What is recorded for card `ref` when it is given `repository`, a name the product declares:
    `""` for the project's own, and for the one the card's own number already names."""
    home = module._home_of(SimpleNamespace(target_repo=repository))
    named, _bare = split_repo_ref(ref, "")
    return "" if named and repo_match(home, named) else home


def given(module, ref, body: str, repository: str) -> str:
    """`body` as it reads once card `ref` is given `repository`: its front matter and its line about
    whose change it is, both. `body` itself when it already says so."""
    home = home_of(module, ref, repository)
    there = holds_the_repository(module.project)
    lined = _whose_change_on(body, home, there)
    if repository_named(body) == home and lined == body:
        return body
    said = _whose_change_on(without_repository(body), home, there)
    return with_repository(said, home) if home else said


def take(tracker, ref, read: str, made: str) -> None:
    """Write `made` of the text `read` (`card_text.write`) for a card given its repository. The
    project's own is taken off the record IN THE SAME TRANSACTION as the text, so record, front
    matter and line change together or not at all. RAISES what `card_text.write` raises."""
    away = None if repository_named(made) else TRACKER.ask(tracker, "take_repository")
    card_text.write(tracker, ref, read, made, put=away)


def refused(module, ref, repository: str) -> str:
    """Why card `ref` may not be given `repository`, a name the product declares, as one sentence;
    `""` when it may. Asked BEFORE ANYTHING IS WRITTEN. A card already there is never refused for a
    job or a pull request: nothing moves."""
    from beeverforge.product.voice import card_repository_refused
    from beeverforge.runtime import card_state, job_branch
    from beeverforge.runtime.card_repo import _is_default_repo, coordinate

    project, number = module.project, canonical_ref(ref).lstrip("#")

    def no(why: str, detail: str = "") -> str:
        return card_repository_refused(why, ref=f"#{number}", detail=detail,
                                       language=getattr(project, "language", None))

    if not holds_the_repository(project):
        return no("board")
    try:
        here = coordinate(module._tracker().repository_of(f"#{number}"))
    except Exception:  # noqa: BLE001 — an unread record is not the project's own repository
        return no("unread_record")
    if here and _is_default_repo(project, here):
        here = ""
    if here.casefold() == home_of(module, ref, repository).casefold():
        return ""
    change = job_branch.change_still_open(project, number)
    if change is None:
        return no("unread_change")
    if change:
        return no("open_change", change)
    try:
        state = card_state.of(project, number)
    except Exception:  # noqa: BLE001 — not known is not free
        return no("unread_job")
    if state.started:
        return no("held")
    return no("unread_job") if state.kind == card_state.UNREADABLE else ""
