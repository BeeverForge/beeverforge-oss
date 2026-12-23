"""A filing cut off between the card and its record files once on retry (#1171).

THE DEFECT. A key pending past its write bound was dropped, so a call cut off after the tracker
wrote the card could file a second card on retry. The card now carries a proof of its key in its
front matter, and a pending record past its bound is settled by reading the board for that proof.
The planted key, the ambiguous value, the unreadable board and two concurrent calls are all driven
through `actions.perform`, the real `ProductModule` over the local board, the store and secret on
disk in a temporary directory and a fake clock. Nothing waits on real time.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import threading
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.adapters.tracker.parse import front_matter_of, parse_ticket_body
from beeverforge.product import filing_keys
from beeverforge.product.module import ProductModule

ROOM = "acme"
ANA, BRUNO = "ana-requester-77", "bruno-other-88"
SECRET = "fictitious-filing-key-secret-1171"


class Clock:
    def __init__(self, now: float = 1_800_000_000.0) -> None:
        self.now = now


@pytest.fixture
def clock(monkeypatch):
    moved = Clock()
    monkeypatch.setattr(filing_keys, "_now", lambda: moved.now)
    return moved


@pytest.fixture
def world(tmp_path, monkeypatch):
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.product.config import ProductLink
    from beeverforge.product.loader import ProductContext
    from beeverforge.registry import ProjectRegistry
    from tests.test_card_maintenance import (
        COMMIT,
        DOCS,
        REQUIREMENTS_DIR,
        _corpus,
        _Harness,
    )

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.delenv("BEEVERFORGE_FILING_KEY_SECRET", raising=False)
    monkeypatch.delenv("BEEVERFORGE_CREDENTIAL_STORE", raising=False)

    registry = ProjectRegistry()
    registry.add(Project(
        name=ROOM, repo_path=str(tmp_path), language="en",
        tracker=ProviderRef(kind="local", repo=ROOM, options={}),
        product=ProductConfig(docs_repo=DOCS, admins=[ANA]),
    ))
    project = registry.get(ROOM)
    LocalBoardSetup().create(project=project, owner="", title=ROOM, token=None)
    forget_board()
    tracker, board = build_tracker(project), build_board(project)
    ctx = ProductContext(
        link=ProductLink(active=True, docs_repo=DOCS, kind="ok", reason="fine"),
        corpus=_corpus(), docs_path=str(tmp_path), docs_commit=COMMIT,
        requirements_dir=REQUIREMENTS_DIR,
    )
    module = ProductModule(project, context=ctx, agent=_Harness("{}"), tracker=tracker,
                           board=board)
    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, *, by=None: (module, project, None))
    secret_file = tmp_path / filing_keys.FILENAME
    secret_file.write_text(SECRET, encoding="utf-8")
    secret_file.chmod(0o600)
    try:
        yield SimpleNamespace(project=project, module=module, tracker=tracker, board=board,
                              tmp_path=tmp_path, monkeypatch=monkeypatch)
    finally:
        forget_board()


def _actor(who: str = ANA) -> Actor:
    return Actor(id=who, display=who.title(), via="panel", admin=True,
                 scopes=frozenset({actions.PRODUCT}))


def _act(row: str, *, who: str = ANA, **params) -> actions.Outcome:
    return asyncio.run(actions.perform(row, by=_actor(who), project=ROOM, **params))


def _cards(world) -> list:
    return list(world.tracker.list_tickets(state="all") or [])


def _proof(who: str, key: str) -> str:
    return hmac.new(SECRET.encode(), f"{ROOM}|{who}|{key}".encode(),
                    hashlib.sha256).hexdigest()


def _plant(world, title: str, proof: str) -> str:
    body = f"---\nfiling_key: {json.dumps(proof)}\n---\n## Objective\n\n{title}\n"
    return world.tracker.create_ticket(title=title, body=body)


def _ticket_content(title: str = "Monthly export", body: str = "as CSV") -> dict:
    return {"title": title, "body": body}


def _row_params(title: str = "Monthly export", body: str = "as CSV") -> dict:
    return {"title": title, "body": body, "yes": True}


def _begin_pending(world, key: str, *, who: str = ANA, row: str = "product_file_ticket",
                   params: dict | None = None) -> None:
    content = _ticket_content(**(params or {}))
    digest = filing_keys.content_digest(row, **content)
    filing_keys.begin(world.project, subject=who, key=key, digest=digest)


def _stored(world, key: str) -> dict | None:
    path = filing_keys.store_path(world.project)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return next((e for e in data.get("keys", []) if e.get("key") == key), None)


# ── the proof on the card ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("row,params,did", [
    ("product_file_ticket", {"title": "Monthly export", "body": "as CSV", "yes": True},
     "opened the card"),
    ("product_file_defect", {"restated": "the export repeats a line", "severity": "high",
                             "violates": "3", "yes": True}, "filed the defect"),
])
def test_the_filed_card_front_matter_carries_the_hmac_of_the_key_and_never_the_key(
        world, clock, row, params, did):
    key = "proof-on-the-card-1"
    out = _act(row, key=key, **params)
    assert out.ok, out.message

    body = world.tracker.get_ticket(out.data["ref"]).raw or ""
    front = front_matter_of(body)
    assert hmac.compare_digest(front.get("filing_key", ""), _proof(ANA, key))
    assert key not in body
    assert world.tracker.get_ticket(out.data["ref"]).title


def test_a_card_with_a_filing_key_field_reads_as_before():
    body = (f"---\nfiling_key: {json.dumps('a' * 64)}\nrequester: {json.dumps(ANA)}\n---\n"
            "## Objective\n\nThe card\n")
    ticket = parse_ticket_body(id="#9", title="Card", body=body, repo=ROOM)
    assert ticket.objective == "The card" and ticket.requester == ANA
    assert front_matter_of(body)["filing_key"] == "a" * 64


# ── a cut-off filing is settled by the board read ───────────────────────────────────────────────

def test_stopped_after_the_tracker_write_and_before_the_record_retry_answers_it_as_a_repeat(
        world, clock, monkeypatch):
    key = "cut-after-write-1"
    params = _row_params()
    with monkeypatch.context() as block:
        block.setattr(filing_keys, "settled", lambda *_a, **_k: None)
        first = _act("product_file_ticket", key=key, **params)
    assert first.ok, first.message
    assert len(_cards(world)) == 1
    assert _stored(world, key)["state"] == "pending"

    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    retry = _act("product_file_ticket", key=key, **params)

    assert retry.ok, retry.message
    assert retry.data["repeat"] is True
    assert retry.data["card"] == first.data["card"]
    assert retry.message == first.message
    assert len(_cards(world)) == 1
    assert _stored(world, key)["state"] == "settled"


def test_stopped_before_the_tracker_write_is_not_found_then_the_record_is_dropped_and_it_files(
        world, clock):
    key = "cut-before-write-1"
    params = _row_params("Never written", "")
    old = world.tracker.create_ticket(title="Old card", body="## Objective\n\nOld\n")
    _begin_pending(world, key, params={"title": params["title"], "body": ""})
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1

    out = _act("product_file_ticket", key=key, **params)

    assert out.ok, out.message
    assert out.data["repeat"] is False
    assert out.data["card"] != old
    assert len(_cards(world)) == 2
    entry = _stored(world, key)
    assert entry["state"] == "settled" and entry["card"] == out.data["card"]


# ── two calls at once, with settling in place ───────────────────────────────────────────────────

@pytest.mark.parametrize("card_exists", [False, True])
def test_two_concurrent_calls_with_a_stale_pending_record_file_one_card_and_the_other_is_refused_or_repeats(
        world, clock, monkeypatch, card_exists):
    key = "concurrent-stale-key" if not card_exists else "concurrent-settled-key"
    params = _row_params()
    if card_exists:
        _plant(world, "Existing card", _proof(ANA, key))
    _begin_pending(world, key)
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    entered, release = threading.Event(), threading.Event()
    real_reader = world.module.cards_with_filing_key

    def blocking_reader(proof):
        entered.set()
        assert release.wait(timeout=5), "the test did not release the settling read"
        return real_reader(proof)

    monkeypatch.setattr(world.module, "cards_with_filing_key", blocking_reader)
    results: list[actions.Outcome] = []

    def first_call():
        results.append(_act("product_file_ticket", key=key, **params))

    worker = threading.Thread(target=first_call)
    worker.start()
    assert entered.wait(timeout=5), "the first call did not reach the settling board read"
    other = _act("product_file_ticket", key=key, **params)
    release.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    first = results[0]

    assert first.ok, first.message
    assert (other.ok and other.data["repeat"] is True) or (
        other.code == actions.CONFLICT and other.data["reason"] == "key_in_flight")
    assert len(_cards(world)) == 1
    if card_exists:
        assert first.data["repeat"] is True
    else:
        assert first.data["repeat"] is False


def test_a_settling_call_that_loses_its_claim_answers_a_card_settled_meanwhile_as_a_repeat(
        world, clock, monkeypatch):
    key = "two-settling-with-card"
    params = _row_params()
    card = _plant(world, "Already there", _proof(ANA, key))
    _begin_pending(world, key)
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    entered, release = threading.Event(), threading.Event()
    real_reader = world.module.cards_with_filing_key
    calls = {"n": 0}

    def reader(proof):
        calls["n"] += 1
        if calls["n"] == 1:
            result = real_reader(proof)
            entered.set()
            assert release.wait(timeout=5), "the test did not release the settling read"
            return result
        return real_reader(proof)

    monkeypatch.setattr(world.module, "cards_with_filing_key", reader)
    first: list[actions.Outcome] = []

    def first_call():
        first.append(_act("product_file_ticket", key=key, **params))

    worker = threading.Thread(target=first_call)
    worker.start()
    assert entered.wait(timeout=5), "the first call did not reach the settling board read"
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    second = _act("product_file_ticket", key=key, **params)
    release.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    first_out = first[0]

    assert second.ok and second.data["repeat"] is True
    assert first_out.ok and first_out.data["repeat"] is True
    assert first_out.data["card"] == second.data["card"] == card
    assert len(_cards(world)) == 1


def test_a_settling_call_whose_pending_record_another_call_replaced_is_refused_in_flight(
        world, clock, monkeypatch):
    key = "two-settling-no-card"
    params = _row_params("Only once", "")
    _begin_pending(world, key, params={"title": params["title"], "body": ""})
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    entering, release_first = threading.Event(), threading.Event()
    filing, release_second = threading.Event(), threading.Event()
    real_reader = world.module.cards_with_filing_key
    calls = {"n": 0}

    def reader(proof):
        calls["n"] += 1
        if calls["n"] == 1:
            result = real_reader(proof)
            entering.set()
            assert release_first.wait(timeout=5), "the test did not release the first read"
            return result
        return real_reader(proof)

    real_file = world.module.file_ticket

    def blocking_file(**kwargs):
        if not filing.is_set():
            filing.set()
            assert release_second.wait(timeout=5), "the test did not release the second filing"
        return real_file(**kwargs)

    monkeypatch.setattr(world.module, "cards_with_filing_key", reader)
    monkeypatch.setattr(world.module, "file_ticket", blocking_file)
    first: list[actions.Outcome] = []
    second: list[actions.Outcome] = []

    def first_call():
        first.append(_act("product_file_ticket", key=key, **params))

    def second_call():
        second.append(_act("product_file_ticket", key=key, **params))

    worker = threading.Thread(target=first_call)
    worker.start()
    assert entering.wait(timeout=5), "the first call did not reach the settling board read"
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    other = threading.Thread(target=second_call)
    other.start()
    assert filing.wait(timeout=5), "the second call did not reach its filing"
    release_first.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    release_second.set()
    other.join(timeout=5)
    assert not other.is_alive()

    assert first[0].code == actions.CONFLICT
    assert first[0].data["reason"] == "key_in_flight"
    assert second[0].ok and second[0].data["repeat"] is False
    assert len(_cards(world)) == 1
    assert _stored(world, key)["state"] == "settled"


# ── a first call that is slow, not dead ─────────────────────────────────────────────────────────

def test_a_retry_while_the_first_call_is_still_writing_answers_its_card(world, clock, monkeypatch):
    key = "slow-tracker-key"
    params = _row_params()
    writing, release, looked = threading.Event(), threading.Event(), threading.Event()
    create, read = world.tracker.create_ticket, world.module.cards_with_filing_key

    def slow_create(**kwargs):
        writing.set()
        assert release.wait(timeout=10), "the test did not release the tracker's write"
        return create(**kwargs)

    def reader(proof):
        found = read(proof)
        looked.set()
        return found

    monkeypatch.setattr(world.tracker, "create_ticket", slow_create)
    monkeypatch.setattr(world.module, "cards_with_filing_key", reader)
    first: list[actions.Outcome] = []
    second: list[actions.Outcome] = []
    one = threading.Thread(target=lambda: first.append(
        _act("product_file_ticket", key=key, **params)))
    one.start()
    assert writing.wait(timeout=10), "the first call did not reach the tracker"
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    two = threading.Thread(target=lambda: second.append(
        _act("product_file_ticket", key=key, **params)))
    two.start()
    assert looked.wait(timeout=10), "the retry did not look at the board"
    release.set()
    for thread in (one, two):
        thread.join(timeout=20)
        assert not thread.is_alive()

    assert first[0].ok and first[0].data["repeat"] is False
    assert second[0].ok and second[0].data["repeat"] is True
    assert second[0].data["card"] == first[0].data["card"]
    assert len(_cards(world)) == 1


@pytest.mark.parametrize("retry", ["the same content", "another content"])
def test_a_first_call_that_waited_past_the_bound_writes_nothing_once_the_retry_filed(
        world, clock, monkeypatch, retry):
    key = "overtaken-key"
    waiting, release = threading.Event(), threading.Event()
    file_ticket = world.module.file_ticket

    def held(**kwargs):
        if not waiting.is_set():
            waiting.set()
            assert release.wait(timeout=10), "the test did not release the first call"
        return file_ticket(**kwargs)

    monkeypatch.setattr(world.module, "file_ticket", held)
    first: list[actions.Outcome] = []
    one = threading.Thread(target=lambda: first.append(
        _act("product_file_ticket", key=key, **_row_params())))
    one.start()
    assert waiting.wait(timeout=10), "the first call did not reach its filing"
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    second = _act("product_file_ticket", key=key, **(
        _row_params() if retry == "the same content" else _row_params("Another export")))
    release.set()
    one.join(timeout=20)
    assert not one.is_alive()

    assert second.ok and second.data["repeat"] is False
    if retry == "the same content":
        assert first[0].ok and first[0].data["repeat"] is True
        assert first[0].data["card"] == second.data["card"]
    else:
        assert first[0].data["reason"] == "key_reused"
    assert len(_cards(world)) == 1


def test_a_tracker_write_that_failed_after_making_the_card_is_found_by_the_retry(
        world, clock, monkeypatch):
    key = "timed-out-key"
    create = world.tracker.create_ticket

    def timed_out(**kwargs):
        create(**kwargs)
        raise TimeoutError("the tracker did not answer in time")

    with monkeypatch.context() as block:
        block.setattr(world.tracker, "create_ticket", timed_out)
        assert not _act("product_file_ticket", key=key, **_row_params()).ok
    [card] = _cards(world)

    retry = _act("product_file_ticket", key=key, **_row_params())

    assert retry.ok and retry.data["repeat"] is True, retry.message
    assert retry.data["card"].lstrip("#") == card.ref.lstrip("#")
    assert len(_cards(world)) == 1


# ── a planted key, and an ambiguous value ───────────────────────────────────────────────────────

def test_a_planted_proof_with_non_ascii_text_does_not_break_the_settling_read(world, clock):
    key = "non-ascii-proof-key"
    params = _row_params("Another card", "")
    planted = _plant(world, "Planted accent", "café")
    _begin_pending(world, key, params={"title": params["title"], "body": ""})
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1

    out = _act("product_file_ticket", key=key, **params)

    assert out.ok, out.message
    assert out.data["repeat"] is False
    assert out.data["card"] != planted
    assert len(_cards(world)) == 2
    assert _stored(world, key)["state"] == "settled"

def test_a_proof_planted_on_another_persons_card_matches_only_the_subject_it_was_computed_for(
        world, clock):
    key = "planted-proof-key"
    proof_ana = _proof(ANA, key)
    planted = _plant(world, "Ana's legend", proof_ana)
    _begin_pending(world, key, who=BRUNO, params={"title": "Bruno's own", "body": ""})
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1

    other = _act("product_file_ticket", key=key, who=BRUNO, **_row_params("Bruno's own", ""))

    assert other.ok, other.message
    assert other.data["repeat"] is False
    assert other.data["card"] != planted
    assert len(_cards(world)) == 2

    _begin_pending(world, key, who=ANA, params={"title": "Ana's own", "body": ""})
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    mine = _act("product_file_ticket", key=key, who=ANA, **_row_params("Ana's own", ""))
    assert mine.ok and mine.data["repeat"] is True and mine.data["card"] == planted


def test_the_same_proof_on_two_cards_is_refused_key_ambiguous_naming_both_and_files_nothing(
        world, clock):
    key = "ambiguous-proof-key"
    proof = _proof(ANA, key)
    first_card = _plant(world, "Copied proof one", proof)
    second_card = _plant(world, "Copied proof two", proof)
    _begin_pending(world, key)
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    before = len(_cards(world))

    out = _act("product_file_ticket", key=key, **_row_params("A third card", ""))

    assert not out.ok and out.code == actions.CONFLICT
    assert out.data["reason"] == "key_ambiguous"
    assert first_card in out.message and second_card in out.message
    assert len(_cards(world)) == before == 2
    assert _stored(world, key)["state"] == "pending"


# ── failure, retry and cleanup ──────────────────────────────────────────────────────────────────

def test_a_board_that_cannot_be_read_while_settling_refuses_unavailable_and_keeps_the_record_pending(
        world, clock, monkeypatch):
    key = "unreadable-board-key"
    params = _row_params("Filed next time", "")
    _begin_pending(world, key, params={"title": params["title"], "body": ""})
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    original = _stored(world, key)["at"]

    with monkeypatch.context() as block:
        block.setattr(world.tracker, "list_tickets",
                      lambda *_a, **_k: None)
        out = _act("product_file_ticket", key=key, **params)

    assert not out.ok and out.code == actions.UNAVAILABLE
    assert _cards(world) == []
    still = _stored(world, key)
    assert still["state"] == "pending" and still["at"] == original

    retry = _act("product_file_ticket", key=key, **params)
    assert retry.ok, retry.message
    assert len(_cards(world)) == 1


def test_a_board_read_only_in_part_settles_nothing(world, clock, monkeypatch):
    from beeverforge.contracts.in_part import ListInPart

    key = "board-in-part-key"
    _begin_pending(world, key)
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1
    monkeypatch.setattr(world.tracker, "list_tickets",
                        lambda *_a, **_k: ListInPart(why="the first cards were read"))

    out = _act("product_file_ticket", key=key, **_row_params())

    assert not out.ok and out.code == actions.UNAVAILABLE
    assert _stored(world, key)["state"] == "pending"


def test_a_secret_that_cannot_be_read_refuses_a_keyed_call_unavailable_before_anything_is_filed(
        world, clock, monkeypatch):
    def unreadable():
        raise filing_keys.Unavailable("the filing key secret could not be read")

    monkeypatch.setattr(filing_keys, "_secret", unreadable)

    out = _act("product_file_ticket", key="secret-unreadable-1", **_row_params())

    assert not out.ok and out.code == actions.UNAVAILABLE
    assert _cards(world) == []
    assert not filing_keys.store_path(world.project).exists()


def test_key_ambiguous_is_declared_in_both_rows_refuses():
    for name in ("product_file_defect", "product_file_ticket"):
        assert "key_ambiguous" in catalog.CATALOG[name].refuses
