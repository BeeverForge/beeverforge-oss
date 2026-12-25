"""A fault or a small change written for another repository of the product is a card of that
repository, as a requirement's card is (#1604): the board records it, the card says it, and the job
runs there. A repository the product does not declare is refused, whatever the card is.

Through the Tech Lead's own `write_cards`, over a product of three repositories on the platform's
board and real git."""
# ruff: noqa: F811 — `git_bed` is the fixture `shelf` needs, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge import namespace
from beeverforge.adapters.tracker.parse import front_matter_of
from beeverforge.memory import transcript
from beeverforge.product.module import ProductModule
from beeverforge.product.speaker import sealed
from beeverforge.roles import door_acts, outbox, techlead_orders
from beeverforge.roles.hands import Hands
from beeverforge.roles.techlead_tools import TOOLS
from beeverforge.runtime import builders_reach
from beeverforge.runtime.card_repo import _ref_repo
from tests.a_product_session import Session, a_requirement_agreed
from tests.several_repositories import API, CONTEXT, LIB, MANIFEST, OWN, commit
from tests.several_repositories import shelf as _shelf
from tests.the_git_bed import git_bed  # noqa: F401 — the fixture, by name

CARD = {"title": "The list loses the chosen filter",
        "objective": "A person who filtered the list finds it filtered when they come back.",
        "criteria": [{"must": "a list filtered by author stays filtered after a reload",
                      "proof": "test"}]}

#: a fault, and a small change: neither has a requirement behind it
NO_REQUIREMENT = pytest.mark.parametrize("fault", [True, False], ids=["a-fault", "a-small-change"])


@pytest.fixture
def shelf(tmp_path, monkeypatch, git_bed):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.product.parked._jobs", lambda: [])
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)
    monkeypatch.setattr(transcript, "rows_of", lambda project, thread: [])
    made = _shelf(tmp_path, monkeypatch, git_bed)
    commit(made.paths[CONTEXT], {"requirements/0001-seed.md": a_requirement_agreed()}, "agreed")
    return made


def _write(shelf, turn: str = "m1", **given) -> tuple[str, bool]:
    card = {**CARD, **{k: given.pop(k) for k in ("repository",) if k in given}}
    desk = Session(project=shelf.project, root=shelf.root / "session").desk(
        person="techlead", conversation="techlead", turn=turn)
    tool = next(t for t in TOOLS if t.name == "write_cards")
    return Hands(TOOLS, desk).call(tool, {"cards": [card], **given})


def _the_card(shelf):
    [row] = shelf.tracker().list_tickets()
    return shelf.tracker().get_ticket(row.ref)


@NO_REQUIREMENT
def test_it_is_filed_as_a_card_of_the_repository_it_names(shelf, fault):
    text, refused = _write(shelf, repository=API, fault=fault)
    assert not refused, text

    card = _the_card(shelf)
    bare = card.id.lstrip("#")
    assert shelf.tracker().repository_of(bare) == API
    assert front_matter_of(card.raw)["belongs_to"] == API
    assert f"Its change belongs to `{API}`." in card.raw
    assert _ref_repo(shelf.project, f"#{bare}") == (API, bare)


@pytest.mark.parametrize("kind", [{"fault": True}, {}, {"requirement_number": 1}],
                         ids=["a-fault", "a-small-change", "a-requirements-card"])
def test_a_repository_the_product_does_not_declare_is_refused(shelf, kind):
    text, refused = _write(shelf, repository="acme/elsewhere", **kind)

    assert refused, text
    assert all(name in text for name in ("acme/elsewhere", OWN, API, LIB)), text
    assert shelf.tracker().list_tickets() == []


@NO_REQUIREMENT
def test_one_that_names_none_is_of_the_default_repository(shelf, fault):
    text, refused = _write(shelf, fault=fault)
    assert not refused, text

    card = _the_card(shelf)
    bare = card.id.lstrip("#")
    assert "belongs_to" not in front_matter_of(card.raw)
    assert shelf.tracker().repository_of(bare) == ""
    assert _ref_repo(shelf.project, bare) == (OWN, bare)


@NO_REQUIREMENT
def test_one_title_in_two_repositories_is_two_cards(shelf, fault):
    for turn, repository in enumerate((API, LIB, API)):
        text, refused = _write(shelf, turn=f"m{turn}", repository=repository, fault=fault)
        assert not refused, text

    assert sorted(shelf.tracker().repositories().values()) == [API, LIB]


# ── what a card is judged against, and where the fault of a "no" goes (#1336) ───────────────────

def _gated(gate: str) -> str:
    return MANIFEST + f"validate:\n  {gate}: make {gate}\n"


def test_a_card_of_another_repository_is_judged_against_that_repositorys_checks_and_files(
        shelf, monkeypatch):
    # the code is read for real: a loaded machine must not leave the card unjudged
    monkeypatch.setattr(builders_reach, "WRITING_SECONDS", 300)
    commit(shelf.paths[OWN], {namespace.MANIFEST: _gated("own-check")}, "a check")
    commit(shelf.paths[API], {namespace.MANIFEST: _gated("api-check"),
                              "docs/rates.csv": "a,b\n"}, "a check and the rates")

    def write(must: str, proof: str, turn: str):
        card = {**CARD, "criteria": [{"must": must, "proof": proof}]}
        desk = Session(project=shelf.project, root=shelf.root / "session").desk(
            person="techlead", conversation="techlead", turn=turn)
        tool = next(t for t in TOOLS if t.name == "write_cards")
        return Hands(TOOLS, desk).call(tool, {"cards": [{**card, "repository": API}],
                                              "fault": True})

    text, refused = write("the list is checked", "gate:own-check", "m1")
    assert refused and "own-check" in text, text
    assert shelf.tracker().list_tickets() == []

    text, refused = write("the rates are those of `docs/rates.csv`", "gate:api-check", "m2")
    assert not refused, text


@pytest.mark.parametrize("delivered, goes_to", [(API, API), ("", "")],
                         ids=["another-repository", "the-projects-own"])
def test_the_fault_of_a_no_goes_to_the_repository_of_the_delivered_card(shelf, monkeypatch,
                                                                        delivered, goes_to):
    text, refused = _write(shelf, **({"repository": delivered} if delivered else {}))
    assert not refused, text
    card = _the_card(shelf).id.lstrip("#")
    orders = []
    monkeypatch.setattr(outbox, "start", lambda project, row: (
        orders.append(row["order"]), outbox.BEGUN)[1])
    module = ProductModule(shelf.project, via="api")
    door_acts._its_fault(shelf.project, module, SimpleNamespace(context={
        "issues": card, "requester": sealed("ana")}), {
        "text": "the filter is still lost", "asked_in": "room"}, "ana", "en")

    desk = Session(project=shelf.project, root=shelf.root / "session").desk(
        person="techlead", conversation="techlead", turn="m9")
    work = techlead_orders._Order(shelf.project, module, orders[0], run="")
    work.place.home.mkdir(parents=True, exist_ok=True)
    work._write(desk, [{**CARD, "title": "The filter is still lost"}])

    [made] = [t for t in shelf.tracker().list_tickets() if t.ref.lstrip("#") != card]
    assert shelf.tracker().repository_of(made.ref.lstrip("#")) == goes_to


def test_a_delivery_in_two_repositories_or_one_that_cannot_be_read_names_none(shelf, monkeypatch):
    module = ProductModule(shelf.project, via="api")
    monkeypatch.setattr(module, "_repository_of_card", lambda n: {"1": API, "2": ""}[n])
    assert door_acts._delivered_in(module, ["1"]) == API
    assert door_acts._delivered_in(module, ["1", "2"]) == ""

    def unread():
        raise OSError("the product's sources could not be read")

    monkeypatch.setattr(module, "_sources", unread)
    assert door_acts._delivered_in(module, ["1"]) == ""
