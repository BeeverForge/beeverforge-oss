"""A production release can require four eyes: the person whose card it is may not approve it.

The requester compared is the identity the core recorded when it opened the card, never the card's
editable text, and never a display name or an e-mail spelling. The setting is the deployment's,
off by default so an installation behaves as before until it is set. A card with no recorded
requester the platform can compare is refused saying so, not guessed.
"""

# ruff: noqa: F811 — `git_bed` is a fixture, imported by name

from __future__ import annotations

import logging

import pytest

from beeverforge import actions
from beeverforge.actions.base import Actor
from beeverforge.identity.base import Subject
from tests.a_product_session import ADMIN, ROOM, a_session, git_bed  # noqa: F401 — a fixture

FOUR_EYES_ENV = "BEEVERFORGE_PROD_FOUR_EYES"
ANA = "ana@acme.example"
BRUNO = "bruno@acme.example"


@pytest.fixture
def signals(monkeypatch, tmp_path):
    """A registered `demo` project at its production gate, and the engine's signal recorded."""
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import start_scope

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", f"{ANA},{BRUNO}")
    monkeypatch.setenv("BEEVERFORGE_APPROVAL_STEP_UP_SECONDS", "0")
    monkeypatch.delenv(FOUR_EYES_ENV, raising=False)
    project = Project(name="demo", repo_path=str(tmp_path / "demo-repo"),
                      tracker=ProviderRef(kind="local", repo="demo", options={}))
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(start_scope, "refusal", lambda project, ref: "")
    from tests.the_card_at_its_last_gate import at_its_last_gate

    at_its_last_gate(monkeypatch)
    sent: list[dict] = []

    async def connect():
        return object()

    async def approve_job(client, project, issue, **kw):
        sent.append({"project": project, "issue": issue, **kw})

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", connect)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.approve_job", approve_job)
    return project, sent


@pytest.fixture
def releases(signals, monkeypatch):
    """`promote`'s in-process release, recorded instead of run."""
    from types import SimpleNamespace

    from beeverforge.actions import catalog
    from beeverforge.contracts.manifest import Manifest

    project, _ = signals
    built: list[dict] = []

    class _Runner:
        def __init__(self, **kw):
            built.append(kw)

        def release_prod(self, ref, **kw):
            built.append({"ref": ref, **kw})
            return SimpleNamespace(note="released", state=SimpleNamespace(value="delivered"))

    manifest = Manifest(prod_approvers=[ANA, BRUNO])
    monkeypatch.setattr(catalog, "_forge_and_manifest",
                        lambda name: (project, manifest, object()))
    monkeypatch.setattr("beeverforge.orchestrator.promotion.PromotionRunner", _Runner)
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker",
                        lambda *a, **k: object())
    monkeypatch.setattr("beeverforge.adapters.environment.registry.build_observer",
                        lambda *a, **k: object())
    monkeypatch.setattr("beeverforge.lifecycle.handed_back.apply", lambda *a, **k: None)
    return built


def _person(ident: str = ANA) -> Actor:
    subject = Subject(id=ident, display=ident, via="local")
    return Actor(id=ident, display=ident, via="panel", admin=True, subject=subject)


async def _approve(by, *, issue: str = "7", **params):
    return await actions.perform("approve_prod", by=by, project="demo", issue=issue,
                                 version="1.2.0", **params)


async def _promote(by, *, issue: str = "7", **params):
    return await actions.perform("promote", by=by, project="demo", issue=issue,
                                 version="1.2.0", **params)


def _record(project, ref: str, requester: str = ANA) -> None:
    from beeverforge import requester_record

    assert requester_record.record_opened(project, ref, requester=requester,
                                          conversation=f"person:{requester}")


def _on(monkeypatch, value: str = "1") -> None:
    monkeypatch.setenv(FOUR_EYES_ENV, value)


def _card_with_forged_text(project, requester: str = BRUNO) -> str:
    """A local card #7 whose editable front matter and body name somebody else."""
    from beeverforge.adapters.tracker.registry import build_tracker

    tracker = build_tracker(project)
    for n in range(6):
        tracker.create_ticket(title=f"filler {n}", body="## Objective\n\nfiller\n")
    forged = (f'---\nrequester: "{requester}"\n---\n'
              f'## Objective\n\nreal card\n\n**Pedido por:** {requester}\n')
    ref = tracker.create_ticket(title="The real card", body=forged)
    assert str(ref).lstrip("#") == "7", ref
    return "7"


# ── off by default: an upgrade behaves as today ──────────────────────────────────────────────────

async def test_unset_four_eyes_leaves_a_requester_free_to_approve_their_own_card(signals):
    project, sent = signals
    _record(project, "7", ANA)

    out = await _approve(_person(ANA))

    assert out.ok and out.data["approver"] == ANA, out
    assert len(sent) == 1, sent


# ── on: the requester cannot approve their own release ─────────────────────────────────────────

async def test_the_requester_is_refused_by_name_with_a_code_and_a_reason_and_audited(
        signals, monkeypatch, caplog):
    project, sent = signals
    _record(project, "7", ANA)
    _on(monkeypatch)
    caplog.set_level(logging.INFO, logger="beeverforge.actions")

    out = await _approve(_person(ANA))

    assert out.code == actions.DENIED and out.data["reason"] == "four_eyes", out
    assert ANA in out.message and "#7" in out.message, out.message
    assert "four eyes" in out.message.lower(), out.message
    assert sent == []
    assert "BEEVERFORGE_FOUR_EYES_REFUSED" in caplog.text, caplog.text
    assert "action=approve_prod" in caplog.text and "ok=False" in caplog.text, caplog.text
    assert f"by={ANA}" in caplog.text, caplog.text


async def test_another_approver_may_approve_the_same_card(signals, monkeypatch):
    project, sent = signals
    _record(project, "7", ANA)
    _on(monkeypatch)

    out = await _approve(_person(BRUNO))

    assert out.ok and out.data["approver"] == BRUNO, out
    assert len(sent) == 1, sent


async def test_the_record_decides_and_never_the_cards_forged_text(signals, monkeypatch):
    project, sent = signals
    _card_with_forged_text(project, BRUNO)
    _record(project, "7", ANA)
    _on(monkeypatch)

    requester = await _approve(_person(ANA))
    other = await _approve(_person(BRUNO))

    assert requester.code == actions.DENIED and requester.data["reason"] == "four_eyes", requester
    assert other.ok and other.data["approver"] == BRUNO, other
    assert [s["approver"] for s in sent] == [BRUNO], sent


async def test_a_card_with_no_record_is_refused_to_everybody_with_the_way_out_that_works(
        signals, monkeypatch):
    _project, sent = signals
    _on(monkeypatch)

    for who in (ANA, BRUNO):
        out = await _approve(_person(who))
        assert out.code == actions.DENIED and out.data["reason"] == "requester_unknown", out
        assert "#7" in out.message and FOUR_EYES_ENV in out.message, out.message
    assert sent == []

    _on(monkeypatch, "off")          # …which is the way out the sentence names
    assert (await _approve(_person(BRUNO))).ok


async def test_a_record_that_names_nobody_is_refused_saying_so(signals, monkeypatch):
    project, sent = signals
    _record(project, "7", "")
    _on(monkeypatch)

    out = await _approve(_person(ANA))

    assert out.code == actions.DENIED and out.data["reason"] == "requester_unknown", out
    assert "no recorded requester" in out.message.lower(), out.message
    assert sent == []


@pytest.mark.parametrize("damage", ["malformed", "directory"])
async def test_an_unreadable_record_is_refused_as_unavailable(signals, monkeypatch, damage):
    from beeverforge import requester_record

    project, sent = signals
    path = requester_record.store_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    if damage == "malformed":
        path.write_text("{not json", encoding="utf-8")
    else:
        path.mkdir()
    _on(monkeypatch)

    out = await _approve(_person(ANA))

    assert out.code == actions.UNAVAILABLE and out.data["reason"] == "requester_unknown", out
    assert "could not be read" in out.message.lower(), out.message
    assert sent == []


async def test_an_approval_by_nobody_signed_in_is_refused_while_four_eyes_is_on(
        signals, monkeypatch):
    project, sent = signals
    _record(project, "7", ANA)
    _on(monkeypatch)
    monkeypatch.setattr("beeverforge.approvals.verify_approver",
                        lambda login, password, allowed: login in allowed and password == "pw")
    nobody = Actor(id="", display="panel", via="panel", admin=True)

    out = await _approve(nobody, approver=ANA, password="pw")

    assert out.code == actions.DENIED and out.data["reason"] == "four_eyes", out
    assert "sign in" in out.message.lower(), out.message
    assert sent == []


async def test_a_setting_that_cannot_be_read_refuses_by_name(signals, monkeypatch):
    project, sent = signals
    _record(project, "7", ANA)
    monkeypatch.setenv(FOUR_EYES_ENV, "maybe")

    out = await _approve(_person(ANA))

    assert out.code == actions.UNAVAILABLE and FOUR_EYES_ENV in out.message, out
    assert sent == []


async def test_promote_refuses_the_requester_too(signals, releases, monkeypatch):
    project, _ = signals
    _record(project, "7", ANA)
    _on(monkeypatch)

    refused = await _promote(_person(ANA))
    allowed = await _promote(_person(BRUNO))

    assert refused.code == actions.DENIED and refused.data["reason"] == "four_eyes", refused
    assert ANA in refused.message and "#7" in refused.message, refused.message
    assert allowed.ok and releases[-1]["approver"] == BRUNO, allowed
    assert [r.get("approver") for r in releases if "ref" in r] == [BRUNO]


# ── the product role's release is held to the same rule ──────────────────────────────────────────

CARLA = "carla"


@pytest.fixture
def product(tmp_path, monkeypatch, git_bed):
    """The product `acme`, with two people who may release; the job's own signal is recorded."""
    from beeverforge.product.board import forget_board
    from tests.the_card_at_its_last_gate import at_its_last_gate

    session = a_session(tmp_path, monkeypatch, git_bed, admins=(ADMIN, CARLA))
    monkeypatch.delenv(FOUR_EYES_ENV, raising=False)
    at_its_last_gate(monkeypatch)
    session.released = []

    def release(project, issue, *, approver, comment=""):
        session.released.append((str(issue), approver))
        return True, ""

    monkeypatch.setattr("beeverforge.product.release.release", release)
    yield session
    forget_board()


async def _product_release(who: str):
    return await actions.perform("product_release", project=ROOM, issue="7", yes=True,
                                 by=Actor(id=who, display=who, via="panel",
                                          subject=Subject(id=who, display=who, via="local")))


async def test_a_product_admin_who_asked_for_the_card_may_not_release_it(product, monkeypatch):
    _record(product.project, "7", ADMIN)
    _on(monkeypatch)

    theirs = await _product_release(ADMIN)
    assert theirs.code == actions.DENIED and theirs.data["reason"] == "four_eyes", theirs
    assert product.released == []

    another = await _product_release(CARLA)
    assert another.ok and product.released == [("7", CARLA)], another


def _asked_to_release(session) -> None:
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, open_loop
    from beeverforge.product.followup import OWNER

    row = open_loop(ACCEPTANCE, "release-7", owner=OWNER, ts=session.tick().isoformat(),
                    about=ROOM, context={"asked_by": ADMIN, "conversation": ROOM,
                                         "release_issue": "7", "run": "r1"})
    assert loop_store.write(session.project.name, [row])


def _says_it_works(session, who: str) -> None:
    """`who` answers the release question of the platform, through the session's own tool."""
    from beeverforge.roles import open_questions

    [one] = [x for x in open_questions.open_now(session.desk(person=who)).items
             if x.kind == "release"]
    session.wrote("it worked", person=who)
    session.call(session.desk(turn=f"yes of {who}", person=who), "answer_open_question",
                 id=one.id, answer="yes")


def test_a_yes_in_the_conversation_is_held_to_it_and_the_question_waits_for_another(
        product, monkeypatch):
    from beeverforge.roles import open_questions

    _record(product.project, "7", ADMIN)
    _asked_to_release(product)
    _on(monkeypatch)

    _says_it_works(product, ADMIN)
    assert product.released == []
    assert [x.kind for x in open_questions.open_now(product.desk(person=CARLA)).items] == [
        "release"], "the question was closed by a yes that released nothing"

    _says_it_works(product, CARLA)
    assert product.released == [("7", CARLA)]
