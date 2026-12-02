"""#471 — a proposal staged on one product is confirmed only on that product.

THE DEFECT. One person talks to the product roles of two products, A and B, in their own
conversation on each product's page. A person's own conversation key is the same on every product
page, so both pages staged under one `staging.key_for(conversation, person)`. The durable mirror is
kept per project, but this process's copy (`staging._PENDING`) was keyed by that key alone: once
B's role staged after A's, the person's "yes" on A's page read B's proposal, confirmed it, and
performed it with A's module — B's requirement recorded in A's context repository, B's cards
queued from A's page.

Every test drives the real `remember`, `pending_for`, `consume`, `find_waiting`, `engine.offer`
and `confirm.confirm`, with an in-memory store standing in for the durable one. Stage A first,
then B: that is the order in which B's copy took A's slot.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import staging
from beeverforge.product.key import product_key
from beeverforge.product.role import ProductAnswer, RequirementDraft
from tests.test_confirmation_by_click import _Module
from tests.the_sink_door import SINK_DOOR

PERSON = "U1"
CONVERSATION = "dm-U1"


def _product(name: str, docs: str) -> Project:
    return Project(name=name, repo_path="/t", language="pt-BR",
                   tracker=ProviderRef(kind="github", repo=f"a/{name}"),
                   forge=ProviderRef(kind="github", repo=f"a/{name}"),
                   product=ProductConfig(docs_repo=docs, admins=[PERSON], agent_name="Nina"))


A = _product("alpha", "acme/alpha-docs")
B = _product("beta", "acme/beta-docs")
KEY = staging.key_for(CONVERSATION, PERSON)


@pytest.fixture(autouse=True)
def durable_store(monkeypatch):
    """The store `remember` mirrors into and every reader reads, in memory and per project."""
    from tests.test_the_panel_is_a_channel import _Sink

    store = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: store)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: store.of_kind(project, kind,
                                                                             limit))
    staging._reset_for_tests()
    yield store
    staging._reset_for_tests()


def _draft(title: str) -> dict:
    draft = RequirementDraft(title=title, must_be_true=[f"{title} works"])
    answer = ProductAnswer(ok=True, text="Vou registrar.", is_request=True, draft=draft)
    return {"kind": "draft", "channel": CONVERSATION, "answer": answer}


def _queue(numbers: list[str]) -> dict:
    return {"kind": "queue", "channel": CONVERSATION, "numbers": list(numbers)}


def _stage(project, entry: dict) -> dict:
    """`entry` staged on `project`'s page for the person, and the copy this process keeps."""
    staging.remember(KEY, entry, lang="pt-BR", project=project, person=PERSON)
    return staging._PENDING[KEY]


def _title(entry: dict | None) -> str:
    return getattr(getattr((entry or {}).get("answer"), "draft", None), "title", "")


class _Writer(_Module):
    """A product module that records what it performed and answers as a write that landed."""

    def __init__(self):
        super().__init__()
        self.proposed: list[str] = []
        self.promoted: list[list[str]] = []

    def propose(self, answer, **_kw):
        self.proposed.append(answer.draft.title)
        return SimpleNamespace(ok=True, url="https://x/req", number=7, merged=False, detail="")

    def promote(self, numbers, **_kw):
        self.promoted.append(list(numbers))
        return [SimpleNamespace(ok=True, ref=f"#{n}", detail="", ranked="kept") for n in numbers]


def _yes_on(project, module) -> str:
    """The person's yes on `project`'s page, through the real lookup and confirmation."""
    from beeverforge.product.confirm import confirm

    key, waiting = staging.find_waiting(CONVERSATION, CONVERSATION, project=project,
                                        person=PERSON)
    assert waiting is not None, "nothing is staged on this product's page"
    return confirm(project, key=key, entry=waiting, module=module, user=PERSON, lang="pt-BR")


# ═══ the stamp ══════════════════════════════════════════════════════════════════════════════════

def test_a_staged_entry_records_its_product(durable_store):
    from beeverforge.memory import messages

    staged = _stage(A, _draft("A's"))

    assert staged["product"] == product_key(A)
    rows = list(messages.asked("alpha"))
    assert rows, "the staging was not mirrored"
    assert staging._thaw(rows[-1][0].payload)["product"] == product_key(A)
    unstamped = {k: v for k, v in staged.items() if k != "product"}
    assert staging.proposal_token(KEY, staged) == staging.proposal_token(KEY, unstamped)
    # a project-like stand-in with no product section still stages
    staging.remember("other", _queue(["1"]), project=SimpleNamespace(name="loose"))
    assert staging._PENDING["other"]["product"] == "project:loose"


# ═══ the readers ════════════════════════════════════════════════════════════════════════════════

def test_pending_for_on_one_product_never_returns_the_others():
    _stage(A, _draft("A's"))
    _stage(B, _queue(["5"]))

    on_a = staging.pending_for(KEY, project=A)
    on_b = staging.pending_for(KEY, project=B)

    assert on_a is not None and on_a["kind"] == "draft" and _title(on_a) == "A's"
    assert on_b is not None and on_b["kind"] == "queue" and on_b["numbers"] == ["5"]


def test_a_caller_with_no_product_never_reads_a_stamped_entry():
    _stage(A, _draft("A's"))

    assert staging.pending_for(KEY) is None

    staging.remember(KEY, _queue(["9"]), project=None, person=PERSON)
    unstamped = staging.pending_for(KEY)
    assert unstamped is not None and unstamped["numbers"] == ["9"]


def test_a_read_on_one_product_never_pops_or_overwrites_the_others():
    _stage(A, _draft("A's"))
    b_entry = _stage(B, _draft("B's"))
    b_entry["staged_at"] = b_entry["staged_at"] - staging.PROPOSAL_TTL_SECONDS - 60

    on_a = staging.pending_for(KEY, project=A)

    assert _title(on_a) == "A's"
    assert staging._PENDING.get(KEY) is b_entry
    assert KEY not in staging._EXPIRED_TOMBSTONES


def test_find_waiting_on_one_product_never_finds_the_others():
    _stage(A, _draft("A's"))
    _stage(B, _draft("B's"))

    _, on_a = staging.find_waiting(CONVERSATION, CONVERSATION, project=A, person=PERSON)
    _, on_b = staging.find_waiting(CONVERSATION, CONVERSATION, project=B, person=PERSON)

    assert _title(on_a) == "A's"
    assert _title(on_b) == "B's"


def test_the_scan_behind_find_waiting_keeps_only_its_products_entries():
    _stage(A, _draft("A's"))
    _stage(B, _draft("B's"))

    found = staging._staged_here(CONVERSATION, CONVERSATION, A)

    assert found, "A's own proposal is not found on A's page"
    assert [_title(entry) for _, entry in found] == ["A's"]


# ═══ consume ════════════════════════════════════════════════════════════════════════════════════

def test_consume_on_one_product_never_takes_the_others():
    _stage(A, _draft("A's"))
    b_entry = _stage(B, _draft("B's"))

    taken = staging.consume(KEY, b_entry, project=A, by=PERSON)

    assert taken is None
    assert staging._PENDING.get(KEY) is b_entry


def test_consuming_ones_own_from_the_store_leaves_the_others_slot():
    _stage(A, _draft("A's"))
    b_entry = _stage(B, _draft("B's"))
    a_entry = staging.pending_for(KEY, project=A)
    assert _title(a_entry) == "A's"

    taken = staging.consume(KEY, a_entry, project=A, by=PERSON)

    assert taken is a_entry
    assert staging._PENDING.get(KEY) is b_entry
    assert _title(staging.pending_for(KEY, project=B)) == "B's"


# ═══ remember and offer ═════════════════════════════════════════════════════════════════════════

def test_staging_on_another_product_displaces_nothing(monkeypatch):
    from beeverforge.product import case

    _stage(A, _draft("A's"))
    hooked = []
    monkeypatch.setattr(case, "hook", lambda event, *a, **kw: hooked.append((event, kw)))

    said = staging.remember(KEY, _queue(["5"]), lang="pt-BR", project=B, person=PERSON)

    assert said == ""
    assert hooked == [("proposed", {"displaced": None})]


def test_offer_on_one_product_offers_its_own_proposal():
    from beeverforge.product import engine

    a_entry = _stage(A, _draft("A's"))
    _stage(B, _draft("B's"))

    offered = engine.offer(A, KEY, "x")

    assert not isinstance(offered, str), "no buttons were offered for A's own proposal"
    assert offered.options.token == staging.proposal_token(KEY, a_entry)


# ═══ the yes, end to end ════════════════════════════════════════════════════════════════════════

def test_a_yes_on_one_products_page_records_its_own_requirement():
    mod_a, mod_b = _Writer(), _Writer()
    _stage(A, _draft("A's"))
    _stage(B, _draft("B's"))

    _yes_on(A, mod_a)

    assert mod_a.proposed == ["A's"]
    assert mod_b.proposed == [] and mod_b.promoted == []
    assert _title(staging.pending_for(KEY, project=B)) == "B's"


def test_a_yes_on_one_products_page_queues_its_own_cards():
    mod_a, mod_b = _Writer(), _Writer()
    _stage(A, _queue(["1", "2"]))
    _stage(B, _queue(["8", "9"]))

    _yes_on(A, mod_a)

    assert mod_a.promoted == [["1", "2"]]
    assert mod_b.promoted == [] and mod_b.proposed == []
    still = staging.pending_for(KEY, project=B)
    assert still is not None and still["numbers"] == ["8", "9"]
