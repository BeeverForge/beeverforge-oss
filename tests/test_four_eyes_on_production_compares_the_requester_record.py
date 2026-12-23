"""A production release can require four eyes: the person whose card it is may not approve it.

The requester compared is the identity the core recorded when it opened the card, never the card's
editable text, and never a display name or an e-mail spelling. The setting is the deployment's,
off by default so an installation behaves as before until it is set. A card with no recorded
requester the platform can compare is refused saying so, not guessed.
"""

from __future__ import annotations

import logging

import pytest

from beeverforge import actions
from beeverforge.actions.base import Actor
from beeverforge.identity.base import Subject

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
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", f"{ANA},{BRUNO},@ana")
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
    monkeypatch.setattr(catalog, "_its_forge_and_manifest",
                        lambda name, card: (project, manifest, object()))
    monkeypatch.setattr("beeverforge.orchestrator.promotion.PromotionRunner", _Runner)
    # the release is faked whole: there is no board to ask which repository the card is in
    monkeypatch.setattr("beeverforge.runtime.card_repo._runner_view",
                        lambda p, card: (p, ""))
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


async def test_a_card_with_no_record_is_refused_saying_it_cannot_tell(signals, monkeypatch):
    _project, sent = signals
    _on(monkeypatch)

    out = await _approve(_person(ANA))

    assert out.code == actions.DENIED and out.data["reason"] == "requester_unknown", out
    assert "#7" in out.message and "no recorded requester" in out.message.lower(), out.message
    assert sent == []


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


async def test_the_no_record_refusal_names_only_a_remedy_that_works(signals, monkeypatch):
    _project, sent = signals
    _on(monkeypatch)

    ana = await _approve(_person(ANA))
    bruno = await _approve(_person(BRUNO))

    assert ana.data["reason"] == bruno.data["reason"] == "requester_unknown", (ana, bruno)
    assert "another person must approve" not in bruno.message, bruno.message
    assert f"{FOUR_EYES_ENV} off" in bruno.message, bruno.message
    assert sent == []


@pytest.mark.parametrize("requester,via", [
    ("guest:slack:0123456789ab", "slack"), ("ana", "cli"), ("techlead", "techlead"),
    ("system", "internal")])
async def test_a_requester_no_signed_in_person_could_be_is_unknown_and_never_somebody_else(
        signals, monkeypatch, requester, via):
    from beeverforge import requester_record

    project, sent = signals
    assert requester_record.record_opened(project, "7", requester=requester, via=via)
    _on(monkeypatch)

    out = await _approve(_person(ANA))

    assert out.code == actions.DENIED and out.data["reason"] == "requester_unknown", out
    assert sent == []


async def test_a_card_opened_from_the_command_line_keeps_the_door_it_came_through(
        signals, monkeypatch):
    from beeverforge import requester_record

    project, _sent = signals
    made = await actions.perform("card_create", project="demo", title="From the shell",
                                 by=Actor(id="ana", display="ana", via="cli", admin=True))

    assert made.ok, made
    found = requester_record.read(project, made.data["issue"])
    assert (found.requester, found.via, found.comparable) == ("ana", "cli", False), found


async def test_an_id_written_with_a_mention_is_still_the_requesters(signals, monkeypatch):
    project, sent = signals
    _record(project, "7", "@ana")
    _on(monkeypatch)

    out = await _approve(_person("@ana"))

    assert out.code == actions.DENIED and out.data["reason"] == "four_eyes", out
    assert sent == []
