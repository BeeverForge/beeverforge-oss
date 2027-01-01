"""#1174 — what a caller may do on one card: the requester, the vouched subject, a conversation."""

from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.identity import oidc
from beeverforge.login_names import CLOSING_ENVS
from beeverforge.product import attachments as files
from beeverforge.product.key import product_key
from beeverforge.registry import ProjectRegistry
from tests.test_sso_is_a_row_the_core_ships import Issuer, provider

ASKER, OTHER, PO, VOUCHED, VIEW = (
    "asker@acme.test", "other@acme.test", "po@acme.test", "vouched@acme.test", "view@acme.test")


@pytest.fixture(autouse=True)
def _fresh():
    oidc.reset_cache()
    yield
    oidc.reset_cache()


@pytest.fixture
def board(monkeypatch, tmp_path):
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.product.board import forget_board

    for name in CLOSING_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BEEVERFORGE_IDENTITY", "oidc")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv("BEEVERFORGE_APPROVAL_STEP_UP_SECONDS", raising=False)
    issuer = Issuer()
    identity = provider(issuer, **{oidc.GROUPS_ENV: "base=viewer"})
    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: identity)
    registry = ProjectRegistry()
    project = Project(
        name="acme", repo_path=str(tmp_path / "acme"), language="en",
        tracker=ProviderRef(kind="local", repo="acme", options={}),
        roles={"requester": [ASKER, OTHER], "product-owner": [PO],
               "operator": [VOUCHED], "viewer": [VIEW]},
        product=ProductConfig(docs_repo="acme/docs"))
    registry.add(project)
    floor = Project(name="floorproj", repo_path=str(tmp_path / "floor"), language="en",
                    tracker=ProviderRef(kind="local", repo="floorproj", options={}))
    registry.add(floor)
    LocalBoardSetup().create(project=project, owner="", title="acme", token=None)
    forget_board()
    from beeverforge.adapters.tracker.registry import build_tracker

    tracker = build_tracker(project)
    from beeverforge.product.authoring import ticket_body

    own = tracker.create_ticket(title="Own card", body=ticket_body(
        described="a report", reported_by=ASKER, source="chat"), requester=ASKER)
    other = tracker.create_ticket(title="Other card", body=ticket_body(
        described="another report", reported_by=OTHER, source="chat"), requester=OTHER)
    from beeverforge.api.app import app

    client = TestClient(app)
    tokens = {who: issuer.token(email=who, sub=who, email_verified=True, groups=["base"])
              for who in (ASKER, OTHER, PO, VOUCHED, VIEW)}
    return client, project, tokens, own.lstrip("#"), other.lstrip("#")


def _as(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _may(client, token, project="acme", card=""):
    query = f"project={project}" + (f"&card={card}" if card else "")
    return client.get(f"/api/v1/may?{query}", headers=_as(token))


def test_an_unknown_a_malformed_and_an_over_long_card_ref_are_refused_as_the_issue_says(board):
    client, _project, tokens, _own, _other = board
    headers = _as(tokens[PO])
    missing = client.get("/api/v1/may?project=acme&card=999", headers=headers)
    assert missing.status_code == 404, missing.text
    assert missing.json()["code"] == "no_such_card"
    assert "acme" not in missing.json()["detail"]
    for bad in ("abc", "1" * 65, "not a ref!"):
        got = client.get(f"/api/v1/may?project=acme&card={bad}", headers=headers)
        assert got.status_code == 400, (bad, got.text)
        assert got.json()["code"] == "bad_ref" and got.json()["detail"]
    # a floor project takes _clean_ref's shape: a qualified ref is accepted, then not found
    qualified = client.get("/api/v1/may?project=floorproj&card=owner/repo%2312", headers=headers)
    assert qualified.status_code == 404 and qualified.json()["code"] == "no_such_card"
    over = client.get(f"/api/v1/may?project=floorproj&card=owner/repo%23{'1' * 200}",
                      headers=headers)
    assert over.status_code == 400 and over.json()["code"] == "bad_ref"


def test_a_board_that_cannot_be_read_is_503_naming_the_board_never_an_answer_without_the_card(
        board, monkeypatch):
    client, _project, tokens, own, _other = board

    class _Broken:
        def get_ticket(self, _ref):
            raise RuntimeError("the board database is gone")

    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda *_a, **_k: _Broken())
    said = _may(client, tokens[PO], card=own)
    assert said.status_code == 503, said.text
    assert "acme" in said.json()["detail"]
    assert said.json()["code"] == "unavailable"


@pytest.mark.parametrize("said,status,code", [
    ("gh issue view failed: GraphQL: Could not resolve to an Issue", 404, "no_such_card"),
    ("jira GET issue/999 failed: 404 Issue does not exist", 404, "no_such_card"),
    ("gh issue view failed: connection reset", 503, "unavailable")])
def test_a_hosted_trackers_missing_card_is_told_from_a_board_that_cannot_be_read(
        board, monkeypatch, said, status, code):
    client, _project, tokens, _own, _other = board

    class _Hosted:
        def get_ticket(self, _ref):
            raise RuntimeError(said)

    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda *_a, **_k: _Hosted())
    got = _may(client, tokens[PO], card="999")
    assert (got.status_code, got.json()["code"]) == (status, code), got.text


def test_every_control_of_the_card_view_is_the_admissions_answer(board, monkeypatch):
    """Each control the module offers to everybody comes back as the read answers that card."""
    from beeverforge.adapters.board import build_board
    from beeverforge.product.module import ProductModule

    client, project, tokens, own, _other = board
    local = build_board(project)
    started = next(n for n in local.column_names() if "progress" in n.lower())
    assert local.set_column(issue=own, issue_url="", name=started)
    offered = {"offered": True, "words": {}}
    monkeypatch.setattr(ProductModule, "adjust_view", lambda self, *_a, **_k: dict(offered))
    monkeypatch.setattr(ProductModule, "accept_view", lambda self, *_a, **_k: dict(offered))
    monkeypatch.setattr(catalog, "_with_its_park",
                        lambda module, proj, shown, by: {**shown, "parked": dict(offered)})
    rows = {"adjust": "product_adjust", "accept": "product_accept_change",
            "parked": "product_resume_parked"}
    seen = set()
    for who in (PO, ASKER, OTHER, VOUCHED, VIEW):
        read = _may(client, tokens[who], card=own).json()["actions"]
        answer = client.post("/api/act/product_board", headers=_as(tokens[who]),
                             json={"params": {"project": "acme", "card": own}})
        assert answer.status_code == 200, answer.text
        card = answer.json()["data"]["card"]
        for control, row in rows.items():
            assert card[control]["offered"] is read[row]["allowed"], (who, control, card)
            seen.add((control, read[row]["allowed"]))
    assert seen == {(c, yes) for c in rows for yes in (True, False)}


def test_a_card_read_costs_one_read_of_that_card(board, monkeypatch):
    client, _project, tokens, own, _other = board
    from beeverforge.adapters.tracker.local import LocalTracker

    calls = []
    real = LocalTracker.get_ticket

    def counted(self, ref):
        calls.append(ref)
        return real(self, ref)

    monkeypatch.setattr(LocalTracker, "get_ticket", counted)
    said = _may(client, tokens[PO], card=own)
    assert said.status_code == 200, said.text
    assert calls == [own]


def test_the_read_and_perform_agree_on_every_per_card_row_for_own_other_and_vouched(
        board, monkeypatch):
    client, _project, tokens, own, other = board
    async def spy(**_kw):
        return actions.done("ran")

    original = dict(catalog.CATALOG)
    monkeypatch.setattr(catalog, "CATALOG", {
        n: dataclasses.replace(s, run=spy) for n, s in original.items()})
    per_card = [n for n, s in original.items() if s.per_card]
    assert {"product_adjust", "product_accept_change", "product_withdraw_card",
            "product_correct_card", "product_release"} <= set(per_card)
    for who in (ASKER, OTHER, PO, VOUCHED, VIEW):
        for ref in (own, other):
            read = _may(client, tokens[who], card=ref)
            assert read.status_code == 200, (who, ref, read.text)
            rows = read.json()["actions"]
            assert read.json()["card"] == ref
            if who == ASKER:
                assert rows["product_adjust"]["allowed"] is (ref == own)
                assert rows["product_accept_change"]["allowed"] is (ref == own)
                assert rows["product_withdraw_card"]["allowed"] is (ref == own)
            if who == VOUCHED:
                assert rows["product_adjust"]["allowed"] is True
                assert rows["product_accept_change"]["allowed"] is True
                assert rows["product_withdraw_card"]["allowed"] is True
            if who == PO:
                assert rows["product_adjust"]["allowed"] is True
                assert rows["product_release"]["allowed"] is True
            for name in per_card:
                spec = original[name]
                params = {}
                for p in spec.required:
                    if p == "project":
                        params[p] = "acme"
                    elif p in ("number", "issue"):
                        params[p] = ref
                    else:
                        params[p] = "x"
                got = client.post(f"/api/act/{name}", headers=_as(tokens[who]),
                                  json={"params": params})
                assert bool(rows[name]["allowed"]) == bool(got.json().get("ok")), (
                    who, ref, name, rows[name], got.json())
                assert rows[name].get("per_card") is True


@pytest.mark.parametrize("still_a_requester", [True, False])
def test_the_read_and_perform_agree_on_a_release_by_the_cards_requester(board, monkeypatch,
                                                                      still_a_requester):
    """`release_by_requester` asks the requester role of them too, as the row does."""
    client, project, tokens, own, _other = board
    changed = project.model_copy(update={"release_by_requester": True, "roles": {
        **project.roles, "requester": [ASKER] if still_a_requester else [OTHER]}})
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: changed)

    rows = _may(client, tokens[ASKER], card=own).json()["actions"]

    assert rows["product_release"]["allowed"] is still_a_requester, rows["product_release"]


def test_a_parameter_dependent_row_answers_for_its_conversation_and_says_per_param(
        board, monkeypatch):
    client, project, tokens, own, _other = board
    # a real attachment in the requester's own conversation
    asker_key = f"person:{ASKER}"
    files.store(product_key(project), conversation=asker_key, name="spec.txt", data=b"hello")
    own_read = _may(client, tokens[ASKER], card=own)
    row = own_read.json()["actions"]["product_discard_attachment"]
    assert row["per_param"] == "room"
    assert row["allowed"] is True
    # a viewer is refused the same row in their own conversation: they hold no requester role
    viewer = _may(client, tokens[VIEW], card=own)
    assert viewer.json()["actions"]["product_discard_attachment"]["allowed"] is False
    # the project's room needs a product-owner: an anonymous product credential resolves to it
    from beeverforge.identity.local import LocalIdentity

    local = LocalIdentity(env={"BEEVERFORGE_PRODUCT_TOKEN": "anon-product"})
    from beeverforge.api.app import app as panel_app

    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: local)
    said = TestClient(panel_app).get("/api/v1/may?project=acme",
                                     headers={"Authorization": "Bearer anon-product"})
    assert said.status_code == 200, said.text
    assert said.json()["actions"]["product_discard_attachment"]["allowed"] is False
    assert said.json()["actions"]["product_discard_attachment"]["reason"] == "not_role"


def test_the_product_cards_controls_use_the_same_admission_as_the_read(board):
    client, _project, tokens, own, _other = board
    for who in (PO, ASKER):
        read = _may(client, tokens[who], card=own)
        assert read.status_code == 200, read.text
        board_answer = client.post("/api/act/product_board", headers=_as(tokens[who]),
                                   json={"params": {"project": "acme", "card": own}})
        assert board_answer.status_code == 200, board_answer.text
        card = board_answer.json()["data"]["card"]
        assert card["readable"] is True
        allowed = read.json()["actions"]["product_promote"]["allowed"]
        assert card["queue"]["offered"] is bool(allowed), (who, card["queue"])


def test_a_control_a_broader_view_offers_is_still_the_admissions_answer(board, monkeypatch):
    """The controls are computed by the same function, not by a second policy: even a module
    view that offered the button to everybody comes back filtered by the admission."""
    from beeverforge.product.module import ProductModule

    client, _project, tokens, own, _other = board
    monkeypatch.setattr(ProductModule, "queue_view",
                        lambda self, number, *, actor, column, board=None:
                        {"offered": True, "words": {}})
    for who, offered in ((PO, True), (ASKER, False)):
        read = _may(client, tokens[who], card=own)
        answer = client.post("/api/act/product_board", headers=_as(tokens[who]),
                             json={"params": {"project": "acme", "card": own}})
        assert answer.status_code == 200, answer.text
        card = answer.json()["data"]["card"]
        assert read.json()["actions"]["product_promote"]["allowed"] is offered
        assert card["queue"]["offered"] is offered, (who, card["queue"])


def test_step_up_marks_the_production_rows_only_while_it_is_on(board, monkeypatch):
    client, _project, tokens, _own, _other = board
    po = _may(client, tokens[PO])
    assert "step_up" not in po.json()["actions"]["approve_prod"]
    ProjectRegistry().set_axes("acme", lambda held: {
        "roles": {**held.roles, "approver": [PO]}})
    got = _may(client, tokens[PO])
    assert got.json()["actions"]["approve_prod"]["allowed"] is True
    assert got.json()["actions"]["approve_prod"].get("step_up") is True
    monkeypatch.setenv("BEEVERFORGE_APPROVAL_STEP_UP_SECONDS", "0")
    off = _may(client, tokens[PO])
    assert "step_up" not in off.json()["actions"]["approve_prod"]


def test_the_version_read_lists_may_card(board):
    client, _project, tokens, _own, _other = board
    said = client.get("/api/v1/version", headers=_as(tokens[PO]))
    assert said.status_code == 200 and "may_card" in said.json()["reads"]


# ── a file of the project's room ────────────────────────────────────────────────────────────────

DISCARD = "product_discard_attachment"


def _discard_read(client, token: str, query: str) -> bool:
    said = client.get(f"/api/v1/may?project=acme{query}", headers=_as(token))
    assert said.status_code == 200, said.text
    return said.json()["actions"][DISCARD]["allowed"]


@pytest.mark.parametrize("query, room, expected", [
    pytest.param("&room=1", "1", {ASKER: False, OTHER: False, PO: True, VOUCHED: False,
                                  VIEW: False}, id="the project's room"),
    pytest.param("&room=true", "true", {ASKER: False, OTHER: False, PO: True, VOUCHED: False,
                                        VIEW: False}, id="the room, as the act also reads it"),
    pytest.param("", "0", {ASKER: True, OTHER: True, PO: True, VOUCHED: False, VIEW: False},
                 id="their own conversation"),
    pytest.param("&room=0", "0", {ASKER: True, OTHER: True, PO: True, VOUCHED: False,
                                  VIEW: False}, id="their own, said"),
])
def test_who_is_told_they_may_discard_a_file_is_who_the_act_lets_discard_it(
        board, query, room, expected):
    client, project, tokens, _own, _other = board
    key = product_key(project)
    for who, token in tokens.items():
        conversation = project.name if room != "0" else f"person:{who}"
        kept = files.store(key, conversation=conversation, name="notes.pdf",
                           data=b"%PDF " + who.encode())

        told = _discard_read(client, token, query)
        said = client.post(f"/api/act/{DISCARD}", headers=_as(token), json={"params": {
            "project": "acme", "attachment": kept.id, "room": room}})

        assert said.status_code in (200, 403), said.text
        left = files.find(key, conversation=conversation, ident=kept.id)
        assert (told, said.status_code == 200, left is None) == (expected[who],) * 3, (who,
                                                                                      said.text)


def test_saying_the_room_changes_no_row_but_the_ones_that_answer_by_it(board):
    client, _project, tokens, own, _other = board
    for token in tokens.values():
        plain = client.get(f"/api/v1/may?project=acme&card={own}", headers=_as(token)).json()
        room = client.get(f"/api/v1/may?project=acme&card={own}&room=1",
                          headers=_as(token)).json()

        assert "question" not in plain
        differs = {name for name, row in plain["actions"].items() if room["actions"][name] != row}
        assert differs <= {name for name, row in plain["actions"].items() if row.get("per_param")}


# ── a file attached in the room and not sent ────────────────────────────────────────────────────

REQUESTERS_AND_OWNER = {ASKER: True, OTHER: True, PO: True, VOUCHED: False, VIEW: False}


def _upload_to_the_room(client, token: str, data: bytes):
    return client.post("/api/product/acme/attachments?room=1", content=data,
                       headers={**_as(token), "x-attachment-name": "notes.pdf"})


def _take_back(client, token: str, ident: str, **said):
    return client.post(f"/api/act/{DISCARD}", headers=_as(token), json={"params": {
        "project": "acme", "attachment": ident, "room": "1", **said}})


def _draft_of(project, client, tokens, who: str):
    """`who`'s unsent file in the room, sent up through the real door: `(id, is it still there)`."""
    said = _upload_to_the_room(client, tokens[who], b"%PDF unsent, " + who.encode())
    assert said.status_code == 200, said.text
    ident = said.json()["id"]
    key = product_key(project)

    def there() -> bool:
        root = files._root(key) / "drafts"
        return any(root.rglob(f"{ident}.json*"))

    assert there()
    return ident, there


def test_a_requester_takes_back_their_own_unsent_draft_in_the_room(board):
    client, project, tokens, _own, _other = board
    ident, there = _draft_of(project, client, tokens, ASKER)

    got = _take_back(client, tokens[ASKER], ident, draft="1")

    assert got.status_code == 200 and got.json()["data"]["discarded"] == ident, got.text
    assert not there()


@pytest.mark.parametrize("who", [OTHER, PO])
def test_another_persons_draft_is_answered_as_a_file_that_does_not_exist(board, who):
    client, project, tokens, _own, _other = board
    ident, there = _draft_of(project, client, tokens, ASKER)

    theirs = _take_back(client, tokens[who], ident, draft="1")
    unknown = _take_back(client, tokens[who], "0" * len(ident), draft="1")

    assert theirs.status_code == unknown.status_code == 404, theirs.text
    assert theirs.json() == unknown.json()
    assert there()


@pytest.mark.parametrize("who", [ASKER, PO])
def test_a_removal_of_a_draft_never_reaches_a_file_already_sent_in_the_room(board, who):
    client, project, tokens, _own, _other = board
    key = product_key(project)
    sent = files.store(key, conversation=project.name, name="notes.pdf", data=b"%PDF sent")

    got = _take_back(client, tokens[who], sent.id, draft="1")

    assert got.status_code == 404, got.text
    assert files.find(key, conversation=project.name, ident=sent.id) is not None


def test_without_saying_draft_the_room_is_still_a_product_owners(board):
    client, project, tokens, _own, _other = board
    key = product_key(project)
    sent = files.store(key, conversation=project.name, name="notes.pdf", data=b"%PDF sent")
    ident, there = _draft_of(project, client, tokens, ASKER)

    for named in (ident, sent.id):
        refused = _take_back(client, tokens[ASKER], named)
        assert refused.status_code == 403 and "product-owner" in refused.json()["message"]
    assert there() and files.find(key, conversation=project.name, ident=sent.id) is not None

    got = _take_back(client, tokens[PO], sent.id)
    assert got.status_code == 200, got.text
    assert files.find(key, conversation=project.name, ident=sent.id) is None


@pytest.mark.parametrize("who", [VIEW, VOUCHED], ids=["a viewer", "no product role"])
def test_who_may_not_attach_in_the_room_may_not_take_a_draft_back_there(board, who):
    client, project, tokens, _own, _other = board
    ident, there = _draft_of(project, client, tokens, ASKER)

    assert _upload_to_the_room(client, tokens[who], b"%PDF theirs").status_code == 403
    got = _take_back(client, tokens[who], ident, draft="1")

    assert got.status_code == 403, got.text
    assert there()


@pytest.mark.parametrize("draft", ["1", "true"])
def test_who_is_told_they_may_take_back_a_draft_in_the_room_is_who_may(board, draft):
    client, project, tokens, _own, _other = board
    for who, token in tokens.items():
        attached = _upload_to_the_room(client, token, b"%PDF by " + who.encode())
        # who could not attach has no draft of theirs: the act is asked about an id all the same
        ident = attached.json()["id"] if attached.status_code == 200 else "0" * 16

        told = _discard_read(client, token, f"&room=1&draft={draft}")
        got = _take_back(client, token, ident, draft=draft)

        expected = REQUESTERS_AND_OWNER[who]
        assert (attached.status_code == 200, told, got.status_code == 200) == (expected,) * 3, (
            who, got.text)
        assert _discard_read(client, token, "&room=1") is (who == PO), who
