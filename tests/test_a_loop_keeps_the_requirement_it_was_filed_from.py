"""A loop or card keeps the requirement it was filed from (#490, criterion 2).

WHAT HAPPENED. REQ-0001 was removed from the context repository and a different requirement was
written under the same number. The delivery loop of a card merged under the old REQ-0001 had only
the bare number as its subject, so it went on asking "does requirement 1 work?" about the new
REQ-0001, which has nothing to do with that card: the acceptance judge was told "requirement 1",
a "did not work" filed a defect breaking the new REQ-0001, and every reader of a card's `## Source`
took a card of the old text for one of the new.

NOW THE PROMISE RECORDS WHERE IT CAME FROM — the requirement's path and the commit its cards cite,
as a card's `## Source` records them (`@ <commit>`) — and every reader resolves a loop or a card by
that identity: a different file under the same number is not the requirement it was filed from.
A loop opened before this, with no path, resolves by its number as it always did.

Driven on real parts: the module's promise and the card's door's own effect (`loops.owe`) over the
ledger on SQLite, the real chat turn and staging for the "did not work", the real local tracker.
The model is the one thing stood in for (the judge, recorded).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.memory import store as loop_store
from beeverforge.memory.ledger import ACCEPTANCE, DELIVERY, open_loop, waiting
from beeverforge.product import followup
from beeverforge.product.authoring import WriteResult
from beeverforge.product.corpus import Corpus, Requirement
from tests import test_the_breakdown_asks_what_its_requirement_has as breakdowns
from tests.the_removed_requirement import (
    FILED_AT,
    NEW,
    NEW_TITLE,
    OLD,
    PROJECT,
    a_card,
    a_module,
    memory,
    the_new_corpus,
)

ROOM, ASKER = "portal-room", "ana-asked-77"
FILED_AS = f"requirements/{OLD}"

breakdown = breakdowns.breakdown


def _old_delivery(**marks) -> object:
    """The delivery loop the old REQ-0001's card #5 was promised under, as the door opened it."""
    return open_loop(DELIVERY, "1", owner="product", ts="2026-11-01T10:00:00+00:00",
                     context={"issues": "5", "requirement_path": FILED_AS,
                              "requirement_commit": FILED_AT, **marks})


def test_the_delivery_promise_records_the_requirements_path_and_commit(tmp_path, monkeypatch):
    """The breakdown's promise, through the card's door (`loops.owe`): the loop holds the path its
    cards cite and the commit they were filed at — and the acceptance it opens carries both."""
    from beeverforge import lifecycle
    from beeverforge.lifecycle import loops

    memory(monkeypatch, tmp_path)
    old = Requirement(number=1, slug="old-portal", path=OLD, title="The old portal",
                      status="accepted")
    module = a_module(tmp_path, monkeypatch, corpus=Corpus(requirements=[old]))

    def door(project, card, event, *, facts, **_kw):
        loops.owe(project, card, facts["owed"])
        return SimpleNamespace(refused="", failed=[])

    monkeypatch.setattr(lifecycle, "transition", door)

    module._open_delivery(old, [WriteResult(ok=True, ref="5")])

    [loop] = [x for x in waiting(loop_store.read(PROJECT)) if x.kind == DELIVERY]
    assert loop.subject == "1"
    filed = (loop.context.get("requirement_path"), loop.context.get("requirement_commit"))
    assert filed == (FILED_AS, module.context().docs_commit[:12])
    asked = followup.acceptance_of(loop, ts="2026-11-02T10:00:00+00:00")
    assert (asked.context.get("requirement_path"),
            asked.context.get("requirement_commit")) == filed


def test_a_loop_filed_from_the_old_requirement_does_not_resolve_to_a_new_one_under_its_number():
    from beeverforge.product.followup import requirement_of

    new = the_new_corpus()

    assert requirement_of(_old_delivery(), new) is None
    # one opened before the identity was recorded resolves by its number, as it always did
    legacy = open_loop(DELIVERY, "1", owner="product", ts="t", context={"issues": "5"})
    assert requirement_of(legacy, new) == new.by_number(1)
    # …and one filed from the requirement that is still there resolves to it
    assert requirement_of(_old_delivery(requirement_path=f"requirements/{NEW}"), new) == \
        new.by_number(1)
    # a defect's or a card's loop is no requirement's, whatever its subject reads
    assert requirement_of(open_loop(DELIVERY, "1", owner="product", ts="t",
                                    context={"defect": "1"}), new) is None


def test_did_not_work_on_the_old_requirements_delivery_does_not_cite_the_new_requirement(
        tmp_path, monkeypatch):
    """THE HEADLINE: the fault filed for the "no" to the old REQ-0001's card breaks no promise of
    the new REQ-0001; a delivery still at its path breaks its own."""
    from beeverforge.product.engine import _violated_promise

    module = a_module(tmp_path, monkeypatch, corpus=the_new_corpus())
    old = followup.acceptance_of(_old_delivery(), ts="t")
    kept = followup.acceptance_of(_old_delivery(requirement_path=f"requirements/{NEW}"), ts="t")

    assert _violated_promise(old, module) is None
    assert _violated_promise(kept, module) == 1


def test_the_acceptance_judge_is_not_asked_about_the_new_requirement(tmp_path, monkeypatch):
    """The judge reads what the person was told was delivered: the cards of the requirement as it
    was filed — never "requirement 1", now another text, nor that text's title."""
    from beeverforge.product import module as product_module

    module = a_module(tmp_path, monkeypatch, corpus=the_new_corpus())
    asked = followup.acceptance_of(_old_delivery(), ts="2026-11-02T10:00:00+00:00")
    heard: list[str] = []
    monkeypatch.setattr(product_module, "_acceptances_here", lambda *_a, **_k: [asked])
    monkeypatch.setattr(module, "_workspace", lambda: (None, None))
    monkeypatch.setattr(module, "_role", lambda **_k: SimpleNamespace(
        judge_acceptance=lambda **kw: heard.append(kw["delivered"]) or "worked"))

    assert module._judge_acceptance("it is fine now", conversation=ROOM) == "worked"
    [delivered] = heard
    assert "requirement 1" not in delivered and NEW_TITLE not in delivered, delivered
    assert FILED_AS in delivered and "#5" in delivered, delivered


def test_a_card_filed_from_the_old_requirement_is_not_one_of_the_new_requirements_cards(
        tmp_path, monkeypatch):
    from beeverforge.product.module import _cited_identity, _executing

    old_card = a_card("5")
    bare = SimpleNamespace(number="6", body="## Source\n\nExecutes **REQ-0001**.\n", state="open")

    cited = _cited_identity(old_card.body)
    assert (cited.number, cited.path, cited.commit) == (1, FILED_AS, FILED_AT)
    assert _executing([old_card, bare], 1, path=NEW) == [bare]
    assert _executing([old_card, bare], 1) == [old_card, bare]
    assert _executing([old_card], 1, path=OLD) == [old_card]
    # the open cards a requested card is held for are the live REQ-0001's — not the old one's
    module = a_module(tmp_path, monkeypatch, corpus=the_new_corpus(), cards=[old_card])
    assert module._cards_executing(1) == []


def test_an_acceptance_loop_is_still_waiting_on_the_card_it_was_filed_for():
    """Nothing about the loop's own subject changed: it is the requirement's number, as the sweep,
    the agenda and the announcement read it."""
    asked = followup.acceptance_of(_old_delivery(), ts="t")

    assert (asked.kind, asked.subject, asked.context["issues"]) == (ACCEPTANCE, "1", "5")


def test_a_breakdown_is_not_handed_the_cards_of_a_removed_requirement_under_its_number(breakdown):
    """The breakdown of REQ-0066 (`0066.md`) is handed the cards that execute it — not one filed
    from another file that carried the number before, which delivered nothing of this one."""
    def filed_from(ref: str, path: str):
        card = breakdowns._card(ref, executes=None, state="closed")
        card.body += (f"## Source\n\nExecutes **REQ-0066** in `a/docs` — `requirements/{path}` @ "
                      f"`{FILED_AT}`.\n")
        return card

    breakdown([breakdowns._front(breakdowns.STORAGE)],
              before=[filed_from("41", "0066-old.md"), filed_from("42", "0066.md"),
                      breakdowns._card("43")])

    assert [c.number for c in breakdown.seen.carrying] == ["42", "43"]


def _filed_from(ref: str, path: str, *, state: str = "closed"):
    """A card of REQ-0066 as the breakdown files one: its `## Source` names the file it came from."""
    card = breakdowns._card(ref, executes=None, state=state)
    card.body += (f"## Source\n\nExecutes **REQ-0066** in `a/docs` — `requirements/{path}` @ "
                  f"`{FILED_AT}`.\n")
    return card


def test_a_breakdown_files_its_front_beside_a_removed_requirements_card(breakdown):
    """The card the old `0066-old.md` filed is no stranger that appeared meanwhile: the re-read
    before each card (`_Fence`) reads the board by the requirement's file too, so the front of the
    new REQ-0066 is filed, not held on the old one's card."""
    got = breakdown([breakdowns._front(breakdowns.STORAGE)],
                    before=[_filed_from("41", "0066-old.md")])

    assert got.tracker.created == [breakdowns.STORAGE], [r.detail for r in got.results]


def test_a_removed_requirements_card_is_not_reused_as_one_executing_the_new_one(breakdown):
    """THE REUSE CHECK (`_reused_card`): a front the breakdown says the old file's open card #41
    carries is not taken as a card that already executes the new REQ-0066 — #41 is told it also
    serves REQ-0066, as any card of another requirement is, so the link is on the card."""
    got = breakdown([breakdowns._front(breakdowns.STORAGE, carried_by="41")],
                    before=[_filed_from("41", "0066-old.md", state="open")])

    assert got.results[0].ok and got.results[0].ref == "#41", got.results[0].detail
    assert got.tracker.commented == ["#41"]


@pytest.fixture
def told(tmp_path, monkeypatch):
    """The product role of `portal`, its ledger on SQLite, what it tells heard in process, and its
    context repository's corpus — the new REQ-0001 — read where a delivery is announced."""
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project
    from beeverforge.product import events
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.product.module import ProductModule
    from tests.the_room_heard import through

    memory(monkeypatch, tmp_path)
    project = Project(name=PROJECT, repo_path=str(tmp_path), language="en",
                      product=ProductConfig(docs_repo="acme/docs", admins=["po"],
                                            agent_name="Nina"))
    ctx = ProductContext(link=ProductLink(active=True, docs_repo="acme/docs", kind="ok",
                                          reason="fine"),
                         corpus=the_new_corpus(), docs_path=str(tmp_path), docs_commit="d" * 40,
                         requirements_dir="requirements")
    monkeypatch.setattr(ProductModule, "context", lambda self, **_k: ctx)
    monkeypatch.setattr(events, "_delivered_elsewhere", lambda *_a: set())
    heard = through(monkeypatch, SimpleNamespace(say=lambda **_k: True))
    return SimpleNamespace(project=project, heard=heard)


def test_the_person_is_told_the_requirement_as_it_was_filed_not_the_new_one(told):
    """THE ANNOUNCEMENT AND ITS "DID IT WORK?": card #5 of the old REQ-0001 delivered — the person
    reads the requirement as it was filed (its path, since removed), the way the judge is told
    (`module._delivered_as`), never "requirement 1", now another text."""
    from beeverforge.lifecycle import loops

    loop_store.write(PROJECT, [_old_delivery()])

    _written, missed = loops.announce(told.project, delivered={"5"})

    [said] = told.heard
    assert missed == 0
    assert FILED_AS in said["text"] and "requirement 1" not in said["text"], said["text"]
    assert NEW_TITLE not in said["text"], said["text"]


def test_a_requirement_still_at_its_path_is_announced_by_its_number_as_before(told):
    from beeverforge.lifecycle import loops

    loop_store.write(PROJECT, [_old_delivery(requirement_path=f"requirements/{NEW}")])

    loops.announce(told.project, delivered={"5"})

    [said] = told.heard
    assert "requirement 1" in said["text"] and FILED_AS not in said["text"], said["text"]


def test_a_corpus_that_cannot_be_read_leaves_the_announcement_as_it_always_was(
        told, monkeypatch):
    """The read behind the filed-as sentence raises: the delivery is still announced, by its
    number as before #490, and nothing is missed."""
    from beeverforge.lifecycle import loops
    from beeverforge.product.module import ProductModule

    def unreadable(self, **_k):
        raise RuntimeError("the context repository is down")

    monkeypatch.setattr(ProductModule, "context", unreadable)
    loop_store.write(PROJECT, [_old_delivery()])

    _written, missed = loops.announce(told.project, delivered={"5"})

    [said] = told.heard
    assert missed == 0
    assert "requirement 1" in said["text"] and FILED_AS not in said["text"], said["text"]
