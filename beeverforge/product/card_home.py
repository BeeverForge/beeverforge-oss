"""THE REPOSITORY OF A CARD THAT IS ON THE BOARD ALREADY (#1609).

A card is given its repository when it is written. One written with none, or with another, was
held at every start and nothing could put it right. `given` is what its text then says, read back
where every start reads it (`repository_of`, `belongs_to`); `take` is the half a text cannot say,
on a board that keeps the repository beside the card."""

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.adapters.abilities import TRACKER
from beeverforge.adapters.tracker.parse import (
    repository_named,
    with_repository,
    without_repository,
)
from beeverforge.adapters.tracker.registry import holds_the_repository
from beeverforge.contracts.refs import split_repo_ref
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


def take(tracker, ref, home: str) -> None:
    """Before the text is written: a card given the project's own repository keeps none beside it.
    RAISES `CardInWork` while a job has the card."""
    away = None if home else TRACKER.ask(tracker, "take_repository")
    if away is not None:
        away(ref)
