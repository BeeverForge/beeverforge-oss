"""A private conversation's summary leaves the context repository when its person deletes it, and
they are told that the repository's history still holds it (ADR-0070, #16).

The deletion only notes it; the round that writes summaries takes it out, before it writes any. The
repository is a real bare git repository and the store a real sqlite file. Only the model that
writes a summary is stood in for."""
# ruff: noqa: F811 — `base` is a fixture, imported by name

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge.actions import perform
from beeverforge.actions.base import Actor
from beeverforge.memory import sealed, transcript
from beeverforge.product import distil as distillation
from beeverforge.product import sessions
from beeverforge.product.documents.record import distillate_of, span_marker_path
from beeverforge.product.index.items import conversation_digest
from beeverforge.product.index.retrieval import said_of
from beeverforge.product.module import ProductModule
from tests.test_the_memory_writes import (
    BRUNO,
    CARLA,
    NOW,
    ROOM,
    _checkout,
    _conversations,
    _distillates,
    _Distiller,
    _git,
    _project,
    _recorded,
    _writer,
    base,  # noqa: F401
)


@pytest.fixture
def product(monkeypatch, tmp_path, base):
    """The product with a summary of the room and one of Bruno's own conversation in its
    repository, and every module of it cloning that repository."""
    from beeverforge.registry import ProjectRegistry

    for name, value in {"BEEVERFORGE_METRICS_SINK": "sqlite",
                        "BEEVERFORGE_METRICS_DB": str(tmp_path / "metrics.db"),
                        "BEEVERFORGE_REGISTRY": str(tmp_path / "registry.yaml"),
                        "BEEVERFORGE_LOG_DIR": str(tmp_path / "logs")}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sealed, "_HELD", {})
    monkeypatch.setattr(sealed, "_FAILED", {})
    project = _project()
    ProjectRegistry().add(project)
    monkeypatch.setattr(ProductModule, "_clone_url", lambda self, repo: str(base))
    _recorded(project)
    distillation.distil(project, module=_writer(project, base, _checkout(base, tmp_path / "a")),
                        root=tmp_path / "a", said=_conversations(),
                        distiller=_Distiller(project), now=NOW)
    return project


def _whose(base) -> set[tuple[bool, str]]:
    return {distillate_of(path) for path in _distillates(base)}


HIS, THE_ROOM = (True, conversation_digest(BRUNO)), (False, conversation_digest(ROOM))


@pytest.fixture
def rounds(product, base, tmp_path, monkeypatch):
    """The round as the worker runs it, with a checkout of the repository to read."""
    from beeverforge.runtime.temporal import activities

    work = _checkout(base, tmp_path / "work")
    context = _writer(product, base, work).context()
    monkeypatch.setattr(ProductModule, "context", lambda self, *a, **k: context)
    return lambda: activities._do_distil_conversations(SimpleNamespace(project=product.name))


def test_it_goes_at_the_next_round_and_no_other_conversations_does(product, base, rounds):
    assert _whose(base) == {HIS, THE_ROOM}

    gone = sessions.delete(product, conversation=BRUNO)
    said = rounds()

    assert said not in ("failed", "off", "no-context"), said
    assert _whose(base) == {THE_ROOM}
    assert sessions.SUMMARY_ERASED in gone.erased and sessions.SUMMARY_STAYS in gone.stays
    last = _git("log", "-1", "--format=%B", "main", cwd=base)
    assert "bruno" not in last.lower() and HIS[1] not in last, "the commit names nobody"


def test_the_mark_of_a_span_that_kept_nothing_goes_too(product, base, tmp_path, rounds):
    work = _checkout(base, tmp_path / "marks")
    mark = work / span_marker_path(private=True, digest=HIS[1], name="x.md")
    mark.parent.mkdir(parents=True)
    mark.write_text("---\nuntil: 2026-01-01\n---\n")
    _git("add", "-A", cwd=work)
    _git("commit", "-qm", "a mark", cwd=work)
    _git("push", "-q", "origin", "HEAD:main", cwd=work)

    sessions.delete(product, conversation=BRUNO)
    rounds()

    left = _git("ls-tree", "-r", "--name-only", "main", cwd=base).splitlines()
    assert not [path for path in left if HIS[1] in path]


def test_the_person_is_told_when_it_goes_and_what_keeps_it(product):
    bruno = Actor(id="bruno", display="Bruno", via="panel", conversation=BRUNO)

    said = asyncio.run(perform("product_session_delete", by=bruno, project=product.name))

    assert said.ok, said.message
    assert "next round" in said.message and "history of that repository" in said.message
    assert sessions.SUMMARY_STAYS in said.data["stays"]


def test_a_conversation_with_no_summary_leaves_the_repository_as_it_was(product, base, rounds):
    before = _git("rev-parse", "main", cwd=base)

    sessions.delete(product, conversation=CARLA)
    rounds()

    assert _git("rev-parse", "main", cwd=base) == before, "nothing is committed for nothing"


def test_a_repository_that_is_away_keeps_nothing_of_it_from_being_erased_and_is_asked_again(
        product, base, tmp_path, monkeypatch, rounds):
    transcript.record(product, thread=BRUNO, channel="panel", role="person", text="at six",
                      actor="bruno")
    with monkeypatch.context() as away:
        away.setattr(ProductModule, "_clone_url", lambda self, repo: str(tmp_path / "away.git"))
        sessions.delete(product, conversation=BRUNO)
        assert transcript.of_conversation(product, BRUNO) == []
        assert rounds() != "off"
    assert _whose(base) == {HIS, THE_ROOM}

    rounds()

    assert _whose(base) == {THE_ROOM}
    assert sessions.take_summaries_out(product, module=None) == 0, "done, and asked no more"


@pytest.mark.parametrize("why", ["the push is refused", "the note is damaged"])
def test_what_cannot_be_taken_out_stops_nothing_else_of_the_round(
        product, base, monkeypatch, caplog, rounds, why):
    """The role's memory is read in the same round, and it needs nothing of that repository."""
    from beeverforge.product.key import product_key
    from beeverforge.runtime.temporal import activities

    remembered: list[str] = []
    monkeypatch.setattr(activities, "_remember_conversations",
                        lambda project: remembered.append(project.name) or "memory: read")
    sessions.delete(product, conversation=BRUNO)
    if why == "the push is refused":
        hook = base / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
    else:
        sessions._summaries_file(product_key(product)).write_text("not a list")

    said = rounds()

    assert remembered == [product.name] and "memory: read" in said
    assert "BEEVERFORGE_PRODUCT_SUMMARIES_NOT_TAKEN_OUT" in caplog.text
    assert _whose(base) == {HIS, THE_ROOM}


def test_one_written_by_a_round_that_was_running_goes_at_the_next(product, base, tmp_path, rounds):
    """Its person deleted it after the record was last asked, and it was written all the same."""
    sessions.delete(product, conversation=BRUNO)
    rounds()
    _recorded(product)
    module = _writer(product, base, _checkout(base, tmp_path / "b"))
    write = module.record_distillate

    def deleted_just_before(*, path, **rest):
        if distillate_of(path) == HIS:
            sessions.delete(product, conversation=BRUNO)
        return write(path=path, **rest)

    module.record_distillate = deleted_just_before
    distillation.distil(product, module=module, root=tmp_path / "b", said=_conversations(),
                        distiller=_Distiller(product), now=NOW)
    assert HIS in _whose(base)

    rounds()

    assert _whose(base) == {THE_ROOM}


def test_a_shared_conversation_leaves_no_private_summary_behind(product, base, rounds):
    transcript.record(product, thread=BRUNO, channel="panel", role="person", text="at six",
                      actor="bruno")

    done = sessions.share(product, conversation=BRUNO, name="the reminder job", by="bruno")
    rounds()

    assert done.private_erased and _whose(base) == {THE_ROOM}


def test_a_shared_conversations_own_summary_is_the_projects_and_stays(product):
    gone = sessions.delete(product, conversation="shared:abc123")

    assert not gone.summarised and gone.stays == sessions.STAYS


def test_a_note_that_cannot_be_written_does_not_keep_the_conversations_key(product, monkeypatch):
    """The person is told it did not all go, and asks again; what they said opens nowhere."""
    from beeverforge.product.key import product_key

    noted = sessions._summaries_file(product_key(product))
    noted.parent.mkdir(parents=True, exist_ok=True)
    noted.write_text("not a list")
    gone: list[str] = []
    real = sealed.forget
    monkeypatch.setattr(sealed, "forget",
                        lambda key, conversation: gone.append(conversation) or real(
                            key, conversation))

    with pytest.raises(ValueError):
        sessions.delete(product, conversation=BRUNO)

    assert gone == [BRUNO]


@pytest.mark.parametrize("reading", [BRUNO, ROOM])
def test_one_deleted_during_the_pass_is_not_written(product, base, tmp_path, reading):
    """While the model read it, or one before it. Another project of the product may have taken the
    note out by then: nothing would ever take this one out."""
    later = datetime.now(UTC)
    for where in (ROOM, BRUNO):
        for role, text in (("person", "the job should run at six"), ("agent", "Understood.")):
            later += timedelta(seconds=1)
            transcript.record(product, thread=where, channel="panel", role=role, text=text,
                              actor="bruno" if role == "person" else "", at=later.isoformat())
    module = _writer(product, base, _checkout(base, tmp_path / "late"))

    class _DeletedMeanwhile(_Distiller):
        def distil(self, span):
            if span.conversation == reading:
                sessions.delete(product, conversation=BRUNO)
                sessions.take_summaries_out(product, module=module)
            return super().distil(span)

    distiller = _DeletedMeanwhile(product)
    distillation.distil(product, module=module, root=tmp_path / "late", said=said_of(product),
                        distiller=distiller, now=later + timedelta(days=1))

    read = [span.conversation for span in distiller.spans]
    assert read == ([ROOM, BRUNO] if reading == BRUNO else [ROOM])
    assert _whose(base) == {THE_ROOM}
