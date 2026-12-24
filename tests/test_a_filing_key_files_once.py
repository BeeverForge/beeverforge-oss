"""Filing a defect or a ticket with a caller's key: a repeat files nothing (#1170).

THE DEFECT. `product_file_defect` and `product_file_ticket` took no key, so a script, a chat
add-on or a front end that retried after a lost answer filed a second card. This file drives both
rows through `actions.perform` and `POST /api/act/{name}` over the real panel, the real
`ProductModule` over the local board, the store on disk in a temporary state directory and a fake
clock. Nothing waits on real time.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.product import filing_keys
from beeverforge.product.module import ProductModule

ROOM = "acme"
ANA, BRUNO = "ana-requester-77", "bruno-other-88"
BEARER = "fictitious-product-credential-1170"
OPERATOR_BEARER = "fictitious-operator-credential-1170"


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
    try:
        yield SimpleNamespace(project=project, module=module, tracker=tracker, board=board,
                              tmp_path=tmp_path)
    finally:
        forget_board()


def _actor(who: str = ANA) -> Actor:
    return Actor(id=who, display=who.title(), via="panel", admin=True,
                 scopes=frozenset({actions.PRODUCT}))


def _act(row: str, *, who: str = ANA, **params) -> actions.Outcome:
    return asyncio.run(actions.perform(row, by=_actor(who), project=ROOM, **params))


def _cards(world) -> list:
    return list(world.tracker.list_tickets(state="all") or [])


def _rows():
    return [
        ("product_file_ticket", {"title": "Export the monthly report", "body": "as CSV"}),
        ("product_file_defect", {"restated": "the export repeats the last line", "severity": "high",
                                 "violates": "3"}),
    ]


def _content(row: str, params: dict) -> dict:
    if row == "product_file_ticket":
        return {"title": params["title"].strip(), "body": params.get("body", "").strip()}
    return {"restated": params["restated"].strip(), "violates": 3,
            "severity": params.get("severity", "").strip()}


# ── the key itself ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("row,params", _rows())
@pytest.mark.parametrize("bad", ["short1", "a" * 129, "has a space", "slash/inside", "acentuäd0"])
def test_a_key_that_is_not_8_to_128_allowed_characters_is_refused_bad_parameters(
        world, clock, row, params, bad):
    out = _act(row, key=bad, yes=True, **params)

    assert not out.ok and out.code == actions.INVALID
    assert out.data["reason"] == "bad_parameters"
    assert _cards(world) == []


@pytest.mark.parametrize("good", ["k" * 8, "A" * 128, "a.b_c:d-9"])
def test_the_edges_of_the_key_shape_are_accepted(world, clock, good):
    out = _act("product_file_ticket", key=good, yes=True, title=f"Card {good[:6]}", body="")

    assert out.ok, out.message
    assert len(_cards(world)) == 1


@pytest.mark.parametrize("row,params", _rows())
def test_without_a_key_the_row_behaves_as_today_and_opens_no_key_store(
        world, clock, row, params):
    out = _act(row, yes=True, **params)

    assert out.ok, out.message
    assert out.data["ref"] and "card" not in out.data and "repeat" not in out.data
    assert not filing_keys.store_path(world.project).exists()
    body = world.tracker.get_ticket(out.data["ref"]).raw or ""
    assert "filing_key" not in body


# ── a lost answer, and a repeat ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("row,params", _rows())
def test_a_lost_answer_sent_again_with_the_same_key_files_nothing_and_answers_the_same_card(
        world, clock, row, params):
    key = "lost-answer-key-1"
    first = _act(row, key=key, yes=True, **params)
    assert first.ok, first.message
    assert first.data["card"] == first.data["ref"]
    assert first.data["repeat"] is False
    assert len(_cards(world)) == 1

    again = _act(row, key=key, yes=True, **params)

    assert again.ok, again.message
    assert again.message == first.message
    assert again.data["card"] == first.data["card"]
    assert again.data["repeat"] is True
    assert len(_cards(world)) == 1


@pytest.mark.parametrize("row,params", _rows())
def test_the_same_key_with_different_content_is_refused_conflict_key_reused_naming_the_card(
        world, clock, row, params):
    key = "different-content-1"
    first = _act(row, key=key, yes=True, **params)
    assert first.ok
    changed = dict(params)
    if row == "product_file_ticket":
        changed["title"] = "A totally different export"
    else:
        changed["restated"] = "the export loses every line"

    out = _act(row, key=key, yes=True, **changed)

    assert not out.ok and out.code == actions.CONFLICT
    assert out.data["reason"] == "key_reused"
    assert first.data["card"] in out.message
    assert len(_cards(world)) == 1


# ── whose key it is, and when it is in flight ───────────────────────────────────────────────────

@pytest.mark.parametrize("row,params", _rows())
def test_two_subjects_who_send_the_same_key_file_twice_and_each_repeat_answers_its_own_card(
        world, clock, row, params):
    key = "shared-between-people"
    a = _act(row, who=ANA, key=key, yes=True, **params)
    b = _act(row, who=BRUNO, key=key, yes=True, **params)
    assert a.ok and b.ok, (a.message, b.message)
    assert a.data["card"] != b.data["card"]
    assert len(_cards(world)) == 2

    assert _act(row, who=ANA, key=key, yes=True, **params).data["card"] == a.data["card"]
    assert _act(row, who=BRUNO, key=key, yes=True, **params).data["card"] == b.data["card"]
    assert len(_cards(world)) == 2


@pytest.mark.parametrize("row,params", _rows())
def test_two_keyed_filings_of_the_same_title_at_once_each_file_their_own_card(
        world, clock, monkeypatch, row, params):
    import threading

    from beeverforge.product import semaphore

    real_sequence = semaphore.sequence
    barrier = threading.Barrier(2)
    seen_threads: set[int] = set()
    seen_lock = threading.Lock()

    def sequence(project):
        value = real_sequence(project)
        with seen_lock:
            first = threading.get_ident() not in seen_threads
            if first:
                seen_threads.add(threading.get_ident())
        if first:
            barrier.wait(timeout=5)
        return value

    monkeypatch.setattr(semaphore, "sequence", sequence)
    keys = ("concurrent-key-one", "concurrent-key-two")
    results: list[tuple[str, actions.Outcome]] = []
    results_lock = threading.Lock()

    def call(key):
        out = _act(row, key=key, yes=True, **params)
        with results_lock:
            results.append((key, out))

    threads = [threading.Thread(target=call, args=(key,)) for key in keys]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive(), "a keyed filing thread did not finish"

    assert all(out.ok for _key, out in results), [(key, out.message) for key, out in results]
    assert len({out.data["card"] for _key, out in results}) == 2
    assert len(_cards(world)) == 2


def test_an_anonymous_callers_key_is_the_credentials_own_name(world, clock):
    shared = Actor(id="", display="somebody with the product token", via="panel", admin=True,
                   scopes=frozenset({actions.PRODUCT}))
    first = asyncio.run(actions.perform("product_file_ticket", by=shared, project=ROOM,
                                        title="Token filed card", body="", key="shared-token-key",
                                        yes=True))
    second = asyncio.run(actions.perform("product_file_ticket", by=shared, project=ROOM,
                                         title="Token filed card", body="", key="shared-token-key",
                                         yes=True))

    assert first.ok and second.ok
    assert second.data["repeat"] is True and second.data["card"] == first.data["card"]
    assert len(_cards(world)) == 1


@pytest.mark.parametrize("row,params", _rows())
def test_a_call_that_finds_the_key_pending_is_refused_conflict_key_in_flight_and_files_nothing(
        world, clock, row, params):
    key = "in-flight-key-1"
    filing_keys.begin(world.project, subject=ANA, key=key,
                      digest=filing_keys.content_digest(row, **_content(row, params)))

    out = _act(row, key=key, yes=True, **params)

    assert not out.ok and out.code == actions.CONFLICT
    assert out.data["reason"] == "key_in_flight"
    assert _cards(world) == []


def test_a_pending_record_past_its_write_bound_drops_and_the_call_files(world, clock):
    row, params = _rows()[0]
    key = "past-the-bound-1"
    filing_keys.begin(world.project, subject=ANA, key=key,
                      digest=filing_keys.content_digest(row, **_content(row, params)))
    clock.now += filing_keys.WRITE_BOUND_SECONDS + 1

    out = _act(row, key=key, yes=True, **params)

    assert out.ok, out.message
    assert len(_cards(world)) == 1


def test_parameters_are_compared_after_the_rows_own_normalisation(world, clock):
    ticket = _act("product_file_ticket", key="normalised-ticket-1", title="Normalised card",
                  body="as CSV", yes=True)
    same_ticket = _act("product_file_ticket", key="normalised-ticket-1",
                       title="  Normalised card  ", body="  as CSV  ", yes=True)
    assert same_ticket.ok and same_ticket.data["repeat"] is True
    assert same_ticket.data["card"] == ticket.data["card"]

    defect = _act("product_file_defect", key="normalised-defect-1",
                  restated="the export repeats a line", violates="REQ-0003", severity=" high ",
                  yes=True)
    same_defect = _act("product_file_defect", key="normalised-defect-1",
                       restated=" the export repeats a line ", violates="3", severity="high",
                       yes=True)
    assert same_defect.ok and same_defect.data["repeat"] is True
    assert same_defect.data["card"] == defect.data["card"]


# ── how long, and how many ──────────────────────────────────────────────────────────────────────

def test_a_key_answers_at_six_days_and_a_repeat_after_seven_days_files_again(world, clock):
    row, params = _rows()[0]
    key = "window-key-1234"
    first = _act(row, key=key, yes=True, **params)
    assert first.ok and len(_cards(world)) == 1

    clock.now += 6 * 24 * 60 * 60
    six = _act(row, key=key, yes=True, **params)
    assert six.ok and six.data["repeat"] is True and six.data["card"] == first.data["card"]
    assert len(_cards(world)) == 1

    clock.now += 24 * 60 * 60
    seven = _act(row, key=key, yes=True, **params)

    assert seven.ok, seven.message
    assert seven.data["repeat"] is False
    assert seven.data["card"] != first.data["card"]
    assert len(_cards(world)) == 2


def test_a_project_at_ten_thousand_live_keys_refuses_a_new_keyed_call_key_store_full(world, clock):
    row, params = _rows()[0]
    clock.now -= 86400
    oldest = _act(row, who=ANA, key="oldest-key-live", yes=True, **params)
    clock.now += 86400
    held = _act(row, who=ANA, key="held-key-at-bound", yes=True, **params)
    assert oldest.ok and held.ok, (oldest.message, held.message)
    path = filing_keys.store_path(world.project)
    data = json.loads(path.read_text(encoding="utf-8"))
    while len(data["keys"]) < filing_keys.MAX_KEYS:
        i = len(data["keys"])
        data["keys"].append({"key": f"other-key-{i:05d}", "subject": "somebody", "digest": "x",
                             "card": f"#{i}", "state": "settled", "at": clock.now})
    path.write_text(json.dumps(data), encoding="utf-8")
    assert len(data["keys"]) == 10_000

    refused = _act(row, who=BRUNO, key="brand-new-key-1", yes=True, **params)

    assert not refused.ok and refused.code == actions.UNAVAILABLE
    assert refused.data["reason"] == "key_store_full"
    assert "without a key" in refused.message
    assert "expires" in refused.message
    assert len(_cards(world)) == 2

    unkeyed = _act(row, who=BRUNO, yes=True, **{**params, "title": "Unkeyed after bound"})
    assert unkeyed.ok and len(_cards(world)) == 3

    for name, first in (("oldest-key-live", oldest), ("held-key-at-bound", held)):
        repeat = _act(row, who=ANA, key=name, yes=True, **params)
        assert repeat.ok and repeat.data["repeat"] is True
        assert repeat.data["card"] == first.data["card"]


# ── where it is kept, and failure ───────────────────────────────────────────────────────────────

def test_the_store_holds_one_file_for_the_project_with_no_person_text_and_only_its_fields(
        world, clock):
    row, params = _rows()[1]
    out = _act(row, key="stored-fields-1", yes=True, **params)
    assert out.ok

    path = filing_keys.store_path(world.project)
    data = json.loads(path.read_text(encoding="utf-8"))
    [entry] = data["keys"]
    assert set(entry) == {"key", "subject", "digest", "card", "state", "at"}
    assert entry["key"] == "stored-fields-1" and entry["subject"] == ANA
    assert entry["card"] == out.data["card"] and entry["state"] == "settled"
    assert entry["at"] == clock.now
    text = path.read_text(encoding="utf-8")
    assert "export repeats" not in text and "the export repeats the last line" not in text


def test_an_unreadable_store_refuses_a_keyed_call_unavailable_and_files_nothing(world, clock):
    path = filing_keys.store_path(world.project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not-json", encoding="utf-8")
    row, params = _rows()[0]

    out = _act(row, key="unreadable-store-1", yes=True, **params)

    assert not out.ok and out.code == actions.UNAVAILABLE
    assert _cards(world) == []


def test_a_store_that_cannot_be_written_refuses_a_keyed_call_before_filing(world, clock,
                                                                          monkeypatch):
    def broken(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(filing_keys, "replace_atomically", broken)
    row, params = _rows()[0]

    out = _act(row, key="unwritable-store-1", yes=True, **params)

    assert not out.ok and out.code == actions.UNAVAILABLE
    assert _cards(world) == []


def test_a_tracker_write_that_fails_drops_the_pending_key_so_a_retry_with_it_files(
        world, clock, monkeypatch):
    original = world.tracker.create_ticket
    calls = {"n": 0}

    def fails_once(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("tracker down")
        return original(*args, **kwargs)

    monkeypatch.setattr(world.tracker, "create_ticket", fails_once)
    key = "failed-write-key"
    title = "Filed on retry"
    first = _act("product_file_ticket", key=key, title=title, body="", yes=True)
    assert not first.ok
    assert not any(card.title == title for card in _cards(world))

    retry = _act("product_file_ticket", key=key, title=title, body="", yes=True)

    assert retry.ok, retry.message
    assert retry.data["repeat"] is False
    assert [card.title for card in _cards(world)].count(title) == 1


# ── HTTP, declarations and the audit line ───────────────────────────────────────────────────────

@pytest.fixture
def client(world, monkeypatch):
    from beeverforge.identity.local import CLOSING_ENVS, PRODUCT_PEOPLE_ENV

    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    for var in CLOSING_ENVS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv(PRODUCT_PEOPLE_ENV, f"{BEARER}:{ANA}:Ana")
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", f"{OPERATOR_BEARER}:op-1:Operator")
    from beeverforge.api.app import app

    return TestClient(app)


def test_a_repeat_through_post_api_act_answers_the_first_card_and_files_nothing(
        world, clock, client):
    payload = {"project": ROOM, "title": "Over HTTP", "body": "", "yes": True,
               "key": "over-http-key-1"}
    headers = {"Authorization": f"Bearer {BEARER}"}
    first = client.post("/api/act/product_file_ticket", headers=headers, json={"params": payload})
    assert first.status_code == 200 and first.json()["ok"], first.text

    again = client.post("/api/act/product_file_ticket", headers=headers, json={"params": payload})

    said = again.json()
    assert again.status_code == 200 and said["ok"], again.text
    assert said["message"] == first.json()["message"]
    assert said["data"]["card"] == first.json()["data"]["card"]
    assert said["data"]["repeat"] is True
    assert len(_cards(world)) == 1


@pytest.mark.parametrize("row, params", _rows())
@pytest.mark.parametrize("retried", [True, False])
def test_a_repeat_says_what_the_first_call_said_when_the_card_reached_no_column(
        world, clock, monkeypatch, row, params, retried):
    from beeverforge.product.module import ProductModule

    monkeypatch.setattr(ProductModule, "_filed_through_the_door",
                        lambda self, *a, **k: (False, "Backlog", retried))
    first = _act(row, key="unplaced-key-123", yes=True, **params)
    again = _act(row, key="unplaced-key-123", yes=True, **params)

    assert first.ok and again.data["repeat"] is True
    assert "could not place" in first.message, first.message
    assert again.message == first.message


def test_a_key_reused_and_in_flight_through_http_answer_409_with_their_reasons(client):
    headers = {"Authorization": f"Bearer {BEARER}"}
    payload = {"project": ROOM, "title": "HTTP conflict", "body": "", "yes": True,
               "key": "http-conflict-key"}
    assert client.post("/api/act/product_file_ticket", headers=headers,
                       json={"params": payload}).status_code == 200
    different = {**payload, "title": "HTTP different"}
    r = client.post("/api/act/product_file_ticket", headers=headers, json={"params": different})
    assert r.status_code == 409 and r.json()["code"] == "conflict"
    assert r.json()["data"]["reason"] == "key_reused"

    from beeverforge.registry import ProjectRegistry

    project = ProjectRegistry().get(ROOM)
    subject = ANA
    digest = filing_keys.content_digest("product_file_ticket", title="HTTP pending", body="")
    filing_keys.begin(project, subject=subject, key="http-pending-key", digest=digest)
    pending = {**payload, "title": "HTTP pending", "key": "http-pending-key"}
    r = client.post("/api/act/product_file_ticket", headers=headers, json={"params": pending})
    assert r.status_code == 409 and r.json()["data"]["reason"] == "key_in_flight", r.text


def test_the_rows_declare_key_and_its_reasons_and_actions_lists_them(client):
    listed = {row["name"]: row for row in client.get(
        "/api/actions", headers={"Authorization": f"Bearer {OPERATOR_BEARER}"}).json()}
    for name in ("product_file_defect", "product_file_ticket"):
        row = listed[name]
        assert "key" in row["optional"]
        assert {"key_reused", "key_in_flight", "key_store_full"}.issubset(row["refusals"])
        assert row["params"]["key"]
    assert "key_ambiguous" in listed["product_file_ticket"]["refusals"]
    assert "key_ambiguous" in listed["product_file_defect"]["refusals"]


def test_perform_logs_a_keyed_call_with_its_actor(world, clock, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="beeverforge.actions"):
        out = _act("product_file_ticket", key="logged-key-123", title="Logged card", body="",
                   yes=True)

    assert out.ok
    assert "action=product_file_ticket" in caplog.text
    assert str(_actor()) in caplog.text
    assert "logged-key-123" not in caplog.text


def test_a_secret_generated_on_first_use_is_never_read_empty_by_a_second_caller(
        world, clock, monkeypatch):
    import threading

    key = "secret-first-use-key"
    entered, release = threading.Event(), threading.Event()
    real_token = filing_keys.secrets.token_hex
    blocker: dict[str, int | None] = {"thread": None}

    def token_hex(n):
        if blocker["thread"] is None:
            blocker["thread"] = threading.get_ident()
        if threading.get_ident() == blocker["thread"] and not entered.is_set():
            entered.set()
            assert release.wait(timeout=5), "the test did not release the secret writer"
        return real_token(n)

    monkeypatch.setattr(filing_keys.secrets, "token_hex", token_hex)
    first: list[object] = []

    def generator():
        try:
            first.append(filing_keys.proof(world.project, ANA, key))
        except Exception as exc:  # noqa: BLE001 — asserted below as the failure it is
            first.append(exc)

    worker = threading.Thread(target=generator)
    worker.start()
    assert entered.wait(timeout=5), "the first caller did not reach the secret generation"
    mine = filing_keys.proof(world.project, ANA, key)
    release.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert not isinstance(first[0], Exception), first[0]
    assert first[0] == mine


def test_the_filed_card_carries_no_key_text_and_the_secret_is_generated_once(world, clock):
    row, params = _rows()[0]
    key = "secret-is-not-on-the-card"
    out = _act(row, key=key, yes=True, **params)
    assert out.ok

    secret_file = world.tmp_path / "filing.key"
    assert secret_file.is_file(), "the secret was not generated beside the registry on first use"
    assert (secret_file.stat().st_mode & 0o777) == 0o600
    secret = secret_file.read_text(encoding="utf-8").strip()
    assert len(secret) >= 32
    body = world.tracker.get_ticket(out.data["ref"]).raw or ""
    assert key not in body
    assert f"filing_key: {json.dumps(hmac.new(secret.encode(), f'{ROOM}|{ANA}|{key}'.encode(), hashlib.sha256).hexdigest())}" in body


def test_a_keyed_card_takes_its_labels_and_the_same_key_with_others_is_refused(world, clock):
    seed = _act("product_file_ticket", title="a card that has the label", yes=True)
    world.tracker.add_label(seed.data["ref"], "reports")
    asked = {"title": "Export the monthly report", "key": "labels-key-0001", "yes": True}

    first = _act("product_file_ticket", labels=["reports"], **asked)
    again = _act("product_file_ticket", labels=["Reports"], **asked)
    other = _act("product_file_ticket", **asked)

    assert first.ok and again.ok and again.data["card"] == first.data["card"]
    assert len(_cards(world)) == 2
    assert "reports" in world.tracker.get_ticket(first.data["card"]).labels
    assert (other.ok, other.data["reason"]) == (False, "key_reused")


def _labelled(world) -> None:
    seed = _act("product_file_ticket", title="a card that has the label", yes=True)
    world.tracker.add_label(seed.data["ref"], "reports")


def test_a_repeat_says_the_labels_that_were_not_written(world, clock, monkeypatch):
    _labelled(world)

    def refuse(ref, label):
        raise RuntimeError("the tracker takes no labels")

    monkeypatch.setattr(world.tracker, "add_label", refuse)
    asked = {"title": "Export the monthly report", "key": "labels-lost-0001",
             "labels": ["Reports"], "yes": True}      # the board spells it `reports`

    first = _act("product_file_ticket", **asked)
    again = _act("product_file_ticket", **asked)

    assert "Labels not written: Reports." in first.message, first.message
    assert again.data["repeat"] is True and again.message == first.message, again.message


def test_a_retry_with_labels_answers_its_card_without_reading_the_board(world, clock,
                                                                        monkeypatch):
    _labelled(world)
    asked = {"title": "Export the monthly report", "key": "labels-retry-001",
             "labels": ["reports"], "yes": True}
    first = _act("product_file_ticket", **asked)
    monkeypatch.setattr(world.module, "_read_board", lambda **_kw: ([], "unreadable"))

    again = _act("product_file_ticket", **asked)

    assert again.ok and again.data["card"] == first.data["card"], again.message


def test_a_keyed_call_refused_for_its_labels_leaves_the_key_free(world, clock):
    asked = {"title": "Export the monthly report", "key": "labels-free-0001", "yes": True}

    refused_ = _act("product_file_ticket", labels=["nobody-uses-this"], **asked)
    then = _act("product_file_ticket", **asked)

    assert not refused_.ok and "does not use the labels" in refused_.message, refused_.message
    assert then.ok and then.data["repeat"] is False, then.message
