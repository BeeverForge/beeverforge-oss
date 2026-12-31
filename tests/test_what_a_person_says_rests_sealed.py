"""What a person says rests sealed, under a key of its conversation (ADR-0070), delivery 1: the
record, the running summary and the files people send.

The store is a real sqlite file and the keys a real folder; the vault is faked at the socket."""

from __future__ import annotations

import base64
import multiprocessing
import socket
import sqlite3
import urllib.request
from io import BytesIO

import pytest

from beeverforge.adapters.credential import foundry
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import sealed, thread, transcript
from beeverforge.product import attachments, sessions
from beeverforge.product.key import product_key

ANA, BRUNO = "person:ana", "person:bruno"
PHRASE = "the pumpernickel merger closes in march"
VAULT = "https://acme.vault.azure.net/secrets/conversations"


@pytest.fixture
def books(monkeypatch, tmp_path) -> Project:
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(sealed, "_HELD", {})
    monkeypatch.setattr(sealed, "_FAILED", {})
    project = Project(name="books", repo_path="/work/books", language="en",
                      tracker=ProviderRef(kind="local", repo="books", options={}),
                      product=ProductConfig(docs_repo="acme/books-docs", admins=["ana"],
                                            agent_name="Nina"))
    ProjectRegistry().add(project)
    return project


def _on_disk(tmp_path, needle: str) -> list[str]:
    """Every file under the deployment's state that holds `needle` as bytes."""
    from beeverforge.observability import board_publication

    board_publication.drain()  # the publication after a door's answer has closed the store
    return sorted(p.name for p in tmp_path.rglob("*")
                  if p.is_file() and needle.encode() in p.read_bytes())


def _raw_rows(tmp_path) -> list[str]:
    with sqlite3.connect(tmp_path / "metrics.db") as con:
        table = con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone()[0]
        return [r[0] for r in con.execute(f"SELECT data FROM {table}")]


def _said(project, conversation: str, text: str, role: str = "person", **more) -> None:
    assert transcript.record(project, thread=conversation, role=role, text=text, **more)


def _texts(project, conversation: str) -> list[str]:
    return [t.text for t in transcript.of_conversation(project, conversation)]


# ── the module ──────────────────────────────────────────────────────────────────────────────────

def test_a_sealed_text_opens_where_it_was_sealed_and_nowhere_else(books):
    line = sealed.seal("p", ANA, PHRASE, place="message")

    assert line.startswith("bf1:") and PHRASE not in line
    assert sealed.unseal("p", ANA, line, place="message") == PHRASE
    sealed.seal("p", BRUNO, "his own key", place="message")
    for scope, conversation, place in (("p", BRUNO, "message"), ("q", ANA, "message"),
                                       ("p", ANA, "summary")):
        with pytest.raises(sealed.Unopenable):
            sealed.unseal(scope, conversation, line, place=place)
    assert sealed.unseal("p", ANA, "written before", place="message") == "written before"
    blob = sealed.seal_bytes("p", ANA, b"\x00bytes", place="file/x")
    assert b"bytes" not in blob
    assert sealed.unseal_bytes("p", ANA, blob, place="file/x") == b"\x00bytes"


def _make_the_key(queue) -> None:
    queue.put(sealed.seal("p", ANA, PHRASE, place="message"))


def test_two_processes_making_one_conversations_key_end_with_one_key(books):
    context = multiprocessing.get_context("fork")
    queue = context.Queue()
    makers = [context.Process(target=_make_the_key, args=(queue,)) for _ in range(4)]
    for one in makers:
        one.start()
    lines = [queue.get(timeout=60) for _ in makers]
    for one in makers:
        one.join(timeout=60)

    assert [sealed.unseal("p", ANA, line, place="message") for line in lines] == [PHRASE] * 4
    assert len(list(sealed.key_folder("p").glob("*.key"))) == 1
    assert (sealed.keys_dir() / "installation.key").stat().st_mode & 0o777 == 0o600
    assert sealed.keys_dir().stat().st_mode & 0o777 == 0o700


# ── the record and the summary ──────────────────────────────────────────────────────────────────

def test_the_store_holds_nothing_readable_and_the_readers_return_the_words(books, tmp_path):
    _said(books, ANA, PHRASE, actor="ana", attachments=[{"id": "a", "name": f"{PHRASE}.pdf"}])
    _said(books, ANA, f"noted: {PHRASE}", role="agent",
          filed=[{"id": "D1", "name": PHRASE, "cards": []}],
          performed=[{"act": "file", "card": "", "written": True, "said": PHRASE}])

    assert _on_disk(tmp_path, "pumpernickel") == []
    turns = transcript.of_conversation(books, ANA)
    assert [t.text for t in turns] == [PHRASE, f"noted: {PHRASE}"]
    assert turns[0].attachments[0]["name"] == f"{PHRASE}.pdf"
    assert turns[1].filed[0]["name"] == PHRASE and turns[1].performed[0]["said"] == PHRASE
    assert transcript.said_by(books, "ana") == [PHRASE]
    assert [t.text for t in transcript.page(books, thread=ANA)[0]][0] == PHRASE
    assert any('"actor": "ana"' in row or '"actor":"ana"' in row for row in _raw_rows(tmp_path))


def test_with_the_switch_off_it_writes_as_before_and_both_forms_are_read(books, tmp_path,
                                                                         monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")
    _said(books, ANA, PHRASE)
    assert _on_disk(tmp_path, "pumpernickel")
    assert not sealed.keys_dir().exists()

    monkeypatch.delenv("BEEVERFORGE_SEAL")
    _said(books, ANA, "sealed afterwards")
    assert _texts(books, ANA) == [PHRASE, "sealed afterwards"]
    assert not _on_disk(tmp_path, "sealed afterwards")

    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")
    assert _texts(books, ANA) == [PHRASE, "sealed afterwards"]


def test_the_running_summary_rests_sealed(books, tmp_path):
    assert thread.write(books, ANA, thread.Cut(summary=PHRASE, notes=f"- {PHRASE}",
                                               through="2026-01-01T00:00:00+00:00", turns=2))

    assert _on_disk(tmp_path, "pumpernickel") == []
    cut = thread.read(books, ANA)
    assert (cut.summary, cut.notes) == (PHRASE, f"- {PHRASE}")


def test_a_deleted_conversation_does_not_open_from_a_copy_taken_before(books, tmp_path):
    _said(books, ANA, PHRASE)
    _said(books, BRUNO, "his stays")
    with sqlite3.connect(tmp_path / "metrics.db") as con, \
            sqlite3.connect(tmp_path / "copy.db") as copy:
        con.backup(copy)
    keys = sealed.key_folder(product_key(books))
    assert len(list(keys.glob("*.key"))) == 2

    sessions.delete(books, conversation=ANA)

    assert len(list(keys.glob("*.key"))) == 1
    (tmp_path / "metrics.db").write_bytes((tmp_path / "copy.db").read_bytes())
    assert _texts(books, ANA) == []
    assert _texts(books, BRUNO) == ["his stays"]


def test_sharing_a_conversation_seals_it_again_and_drops_the_private_key(books, tmp_path):
    key = product_key(books)
    _said(books, ANA, PHRASE, actor="ana")
    attachments.store(key, conversation=ANA, name="plan.txt", data=PHRASE.encode())

    shared = sessions.share(books, conversation=ANA, name="the merger", by="ana")

    assert shared.lines == 1 and shared.files == 1 and shared.private_erased
    assert _texts(books, shared.thread) == [PHRASE]
    [file] = attachments.listed_in(key, shared.thread)
    found = attachments.find(key, conversation=shared.thread, ident=file["id"])
    assert attachments.data_of(key, found) == PHRASE.encode()
    assert len(list(sealed.key_folder(key).glob("*.key"))) == 1
    assert _on_disk(tmp_path, "pumpernickel") == []


# ── the files ───────────────────────────────────────────────────────────────────────────────────

def test_a_file_sent_in_two_conversations_is_two_sealed_copies(books, tmp_path):
    key = product_key(books)
    sent = attachments.store(key, conversation=ANA, name="pumpernickel.txt", data=PHRASE.encode())
    attachments.store(key, conversation=BRUNO, name="pumpernickel.txt", data=PHRASE.encode())
    copies = sorted((tmp_path / "logs").rglob(sent.id))

    assert len(copies) == 2 and copies[0].read_bytes() != copies[1].read_bytes()
    assert _on_disk(tmp_path, "pumpernickel") == []
    attachments.mark_filed(key, sent.id, "docs/plan.txt")
    assert [f["filed"] for f in attachments.listed_in(key, BRUNO)] == ["docs/plan.txt"]

    sessions.delete(books, conversation=ANA)

    assert attachments.find(key, conversation=ANA, ident=sent.id) is None
    theirs = attachments.find(key, conversation=BRUNO, ident=sent.id)
    assert theirs.name == "pumpernickel.txt"
    assert attachments.data_of(key, theirs) == PHRASE.encode()


def test_a_file_kept_before_this_change_is_still_read(books, monkeypatch):
    key = product_key(books)
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")
    sent = attachments.store(key, conversation=ANA, name="old.txt", data=b"kept before")
    monkeypatch.delenv("BEEVERFORGE_SEAL")

    found = attachments.find(key, conversation=ANA, ident=sent.id)
    assert attachments.data_of(key, found) == b"kept before"
    assert [f["name"] for f in attachments.listed_in(key, ANA)] == ["old.txt"]
    assert attachments.forget_conversation(key, ANA) == 1
    assert attachments.listed_in(key, ANA) == []


def test_an_export_is_readable_and_its_import_is_sealed_again(books, tmp_path, monkeypatch):
    key = product_key(books)
    attachments.store(key, conversation=ANA, name="plan.txt", data=PHRASE.encode())
    carried = attachments.as_kept_before(key)
    assert PHRASE.encode() in carried.values()

    attachments.forget_product(key)
    root = attachments._root(key)
    for rel, data in carried.items():
        target = root.parent / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    assert attachments.seal_kept(key) == 1
    assert _on_disk(tmp_path, "pumpernickel") == []
    assert [f["name"] for f in attachments.listed_in(key, ANA)] == ["plan.txt"]


# ── what was written is what is read ────────────────────────────────────────────────────────────

LOOKS_SEALED = "bf1:" + "A" * 44


@pytest.mark.parametrize("switch", ["on", "off"])
@pytest.mark.parametrize("text", [LOOKS_SEALED, sealed.ESCAPE + "as typed",
                                  sealed.ESCAPE + LOOKS_SEALED, "bf0: not the escape"])
def test_a_line_that_looks_sealed_is_read_as_written(books, monkeypatch, switch, text):
    monkeypatch.setenv("BEEVERFORGE_SEAL", switch)
    _said(books, ANA, text)

    assert _texts(books, ANA) == [text]
    monkeypatch.setenv("BEEVERFORGE_SEAL", "on" if switch == "off" else "off")
    assert _texts(books, ANA) == [text]


def test_what_an_earlier_version_wrote_in_the_shape_of_a_sealed_text_is_still_read(books,
                                                                                  monkeypatch):
    """Its shape alone made it a line whose key is gone: a line that is no longer there."""
    with monkeypatch.context() as earlier:      # the text itself, as it was written then
        earlier.setattr(sealed, "seal", lambda project, conversation, text, *, place: text)
        _said(books, ANA, LOOKS_SEALED)
        assert thread.write(books, ANA, thread.Cut(
            summary=LOOKS_SEALED, notes="", through="2026-01-01T00:00:00+00:00", turns=2))
    _said(books, ANA, PHRASE)                   # and the installation has sealed since

    assert _texts(books, ANA) == [LOOKS_SEALED, PHRASE]
    assert thread.read(books, ANA).summary == LOOKS_SEALED
    assert sealed.unseal_bytes(books, ANA, sealed.MAGIC + b"x" * 40, place="file") \
        == sealed.MAGIC + b"x" * 40

    # what WAS sealed here and lost its key is still a line that is no longer there
    assert sealed.forget(books, ANA)
    assert _texts(books, ANA) == [LOOKS_SEALED]


def _as_the_first_sealing_wrote(value: str) -> str:
    """A sealed text in the form the first sealing gave it: the same, with no stamp."""
    raw = base64.b64decode(value[len(sealed.PREFIX):])
    return sealed.PREFIX + base64.b64encode(raw[:12] + raw[20:]).decode("ascii")


def test_what_the_first_sealing_wrote_without_a_stamp_is_still_opened(books, monkeypatch):
    """Its own key says it was sealed. Without that key it is a text of that shape, as written."""
    seal = sealed.seal
    with monkeypatch.context() as first:
        first.setattr(sealed, "seal", lambda project, conversation, text, *, place:
                      _as_the_first_sealing_wrote(seal(project, conversation, text, place=place)))
        _said(books, ANA, PHRASE)
        assert thread.write(books, ANA, thread.Cut(
            summary=PHRASE, notes="", through="2026-01-01T00:00:00+00:00", turns=1))
    _said(books, ANA, "and one more")           # written since, with its stamp

    assert _texts(books, ANA) == [PHRASE, "and one more"]
    assert thread.read(books, ANA).summary == PHRASE

    assert sealed.forget(books, ANA)
    assert PHRASE not in " ".join(_texts(books, ANA))


def _proposed(project, conversation: str, text: str) -> str:
    """The role proposes to record `text` in `conversation`; the key it waits under."""
    from beeverforge.product import staging

    key = staging.key_for(conversation, "ana")
    staging.remember(key, {"kind": "fact", "term": "merger", "text": text}, lang="en",
                     project=project, person="ana")
    return key


def test_what_the_role_proposes_rests_sealed_until_somebody_says_yes(books, tmp_path):
    """A proposal waiting for its yes is still the conversation: the words are in no file, the
    panel and a restarted worker read them as they were proposed, and with the conversation gone
    nothing of it opens."""
    from beeverforge.memory import messages
    from beeverforge.product import staging

    key = _proposed(books, ANA, PHRASE)

    assert _on_disk(tmp_path, "pumpernickel") == []
    waiting = [q for q in messages.pending("books") if q.token.startswith(key)]
    assert len(waiting) == 1 and PHRASE in waiting[0].text and PHRASE in waiting[0].payload
    staging._PENDING.clear()                    # another process: only the store remembers
    assert staging.pending_for(key, project=books)["text"] == PHRASE

    assert sealed.forget(books, ANA)
    assert all(PHRASE not in m.text + m.payload for m in messages.read("books"))


def test_a_question_that_is_the_factorys_own_work_rests_as_it_is_written(books, tmp_path):
    """A notice, a question of the tech lead: the work, read by whoever does it (ADR-0070, 5)."""
    from beeverforge.memory import messages

    assert messages.ask("books", PHRASE, token="t|1", approve="Yes", reject="No", channel="books")

    assert _on_disk(tmp_path, "pumpernickel") == ["metrics.db"]
    assert [q.text for q in messages.pending("books")] == [PHRASE]


@pytest.mark.parametrize("lost", ["the whole folder", "another folder in its place"])
def test_a_lost_keys_folder_never_hands_the_cipher_to_a_reader(books, monkeypatch, tmp_path, lost):
    """A backup does not carry the keys: restored without them, a line is no longer there."""
    _said(books, ANA, PHRASE)
    whole = sealed.seal(books, ANA, PHRASE, place="message")
    monkeypatch.setenv(sealed.KEYS_ENV, str(tmp_path / "other-keys"))
    if lost == "another folder in its place":
        sealed.seal(books, "person:bruno", "somebody else's", place="message")

    with pytest.raises(sealed.SealError):
        sealed.unseal(books, ANA, whole, place="message")
    try:
        read = _texts(books, ANA)
    except sealed.NoInstallationKey:
        read = []
    assert read == []


def test_a_summary_whose_key_cannot_be_had_is_an_error_and_not_no_summary(books, monkeypatch):
    assert thread.write(books, ANA, thread.Cut(summary=PHRASE, notes="",
                                               through="2026-01-01T00:00:00+00:00", turns=2))

    def lost(*, make):
        raise sealed.NoInstallationKey("the vault did not answer")

    monkeypatch.setattr(sealed, "_installation", lost)
    with pytest.raises(sealed.NoInstallationKey):
        thread.read(books, ANA)


def test_a_key_that_is_away_does_not_take_the_factorys_own_questions_with_it(books, monkeypatch):
    """A proposal of a conversation cannot be read then; the notices the factory raised, never
    sealed, are read and answered all the same."""
    from beeverforge.memory import messages

    assert messages.ask("books", PHRASE, token="p|1", approve="Yes", reject="No", channel=ANA,
                        payload=PHRASE, said_in=books)
    assert messages.ask("books", "the deploy stopped", token="n|1", approve="Yes", reject="No",
                        channel="books")

    def away(*, make):
        raise sealed.NoInstallationKey("the vault did not answer")

    monkeypatch.setattr(sealed, "_installation", away)
    with pytest.raises(sealed.NoInstallationKey):
        messages.pending("books")
    assert [(q.token, q.text, q.payload) for q in messages.pending("books", whole=False)] == [
        ("p|1", "", ""), ("n|1", "the deploy stopped", "")]


def test_a_key_that_is_away_does_not_take_what_the_tech_leads_session_has_with_it(
        books, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.memory import messages
    from beeverforge.ops import notice

    assert messages.ask("books", PHRASE, token="p|1", approve="Yes", reject="No", channel=ANA,
                        payload=PHRASE, said_in=books)
    token = f"{notice.TOKEN}N1"
    assert messages.hold("books", "the deploy stopped", token=token)

    def away(*, make):
        raise sealed.NoInstallationKey("the vault did not answer")

    monkeypatch.setattr(sealed, "_installation", away)
    monkeypatch.setattr(notice, "is_a_session", lambda project: True)

    assert [(n["token"], n["text"]) for n in notice.raised(SimpleNamespace(name="books"))] == [
        (token, "the deploy stopped")]
    assert notice._kept_for_the_session("books", notice.id_of(token)).token == token


@pytest.mark.parametrize("data", [sealed.MAGIC + b"x" * 40, sealed.ESCAPE_BYTES + b"x"])
def test_a_file_that_looks_sealed_is_read_as_written_through_a_move(books, monkeypatch, data):
    key = product_key(books)
    sent = attachments.store(key, conversation=ANA, name="odd.txt", data=data)
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")
    # a sealed copy moved with the switch off is written again, unsealed, in the same layout
    assert attachments.move_conversation(key, ANA, BRUNO) == 1

    moved = attachments.find(key, conversation=BRUNO, ident=sent.id)
    assert attachments.data_of(key, moved) == data


def test_each_process_says_which_key_and_which_keys_folder_it_holds(books, monkeypatch, caplog,
                                                                    tmp_path):
    from beeverforge import doctor

    def lines() -> tuple[str, str]:
        caplog.clear()
        with caplog.at_level("INFO"):
            sealed.say_at_start(sealed.log)
        [said] = [r.getMessage() for r in caplog.records
                  if r.getMessage().startswith("BEEVERFORGE_SEALING")]
        return said, doctor._sealing_probe()[1]

    monkeypatch.setenv("BEEVERFORGE_SEAL_KEY", "0" * 64)
    said, doctored = lines()
    now = sealed.state()
    ids = (f"[key id {now.key_id}, keys folder id {now.folder_id}: "
           f"the worker and the panel must show the same]")
    assert len(now.key_id) == 8 and now.folder_id and ids in said and ids in doctored

    # the same named key over another folder shows it by the folder's id
    monkeypatch.setenv("BEEVERFORGE_KEYS_DIR", str(tmp_path / "elsewhere"))
    lines()
    other = sealed.state()
    assert other.key_id == now.key_id and other.folder_id != now.folder_id


def _says_sealing(caplog, logger: str) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == logger and r.getMessage().startswith("BEEVERFORGE_SEALING")]


def test_the_worker_says_it_when_it_starts(books, monkeypatch, caplog):
    import asyncio

    from beeverforge.runtime.temporal import schedule
    from tests.test_an_openfactory_0_7_deployments_temporal_work_is_picked_up import (
        _boot_faked,
        _decided_upgrade,
    )

    worker = _boot_faked(monkeypatch)
    monkeypatch.setattr(schedule, "decide_former", _decided_upgrade, raising=False)
    with caplog.at_level("INFO"):
        asyncio.run(asyncio.wait_for(worker.main(), timeout=10))

    [said] = _says_sealing(caplog, worker.log.name)
    assert "sealing is on" in said


def test_the_panel_says_it_when_it_starts(books, caplog):
    from fastapi.testclient import TestClient

    from beeverforge.api import app as api

    with caplog.at_level("INFO"), TestClient(api.app):
        pass

    [said] = _says_sealing(caplog, "beeverforge.panel")
    assert "sealing is on" in said


def test_the_doctor_of_a_project_has_the_sealing_line(books, monkeypatch):
    from beeverforge import doctor
    from tests.test_doctor import _probes

    monkeypatch.setenv("BEEVERFORGE_SEAL_KEY", "0" * 64)
    report = doctor.diagnose(_probes(sealing=doctor.probes_for(books).sealing))

    [line] = [f for f in report.findings if f.check == "sealing"]
    assert line.ok and f"key id {sealed.state().key_id}" in line.message


# ── the installation's key ──────────────────────────────────────────────────────────────────────

def test_a_vault_that_does_not_answer_fails_by_name_and_makes_no_key(books, monkeypatch, caplog):
    monkeypatch.setenv("BEEVERFORGE_SEAL_VAULT_URL", VAULT)
    monkeypatch.setenv("BEEVERFORGE_SEAL_KEY", "a secret the store holds, never used instead")
    monkeypatch.setattr(foundry, "machine_token", lambda resource, client_id="": ("t", 0.0))

    def refused(*_a, **_k):
        raise ConnectionRefusedError("nobody there")

    monkeypatch.setattr(socket, "create_connection", refused)
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(sealed.NoInstallationKey, match="BEEVERFORGE_SEAL_VAULT_URL"):
        sealed.seal("p", ANA, PHRASE, place="message")
    assert transcript.record(books, thread=ANA, role="person", text=PHRASE) == ""
    assert not (sealed.keys_dir() / "installation.key").exists()
    assert not sealed.keys_dir().exists() or not list(sealed.keys_dir().rglob("*.key"))
    level, said = sealed.said()
    assert level == 40 and "did not answer" in said


def _vault_answers(monkeypatch, secret: str) -> list[tuple[str, str]]:
    asked: list[tuple[str, str]] = []

    def answer(_opener, request, *_a, **_k):
        asked.append((request.full_url, request.get_header("Authorization")))
        return BytesIO(b'{"value": "%s"}' % secret.encode())

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", answer)
    monkeypatch.setattr(foundry, "machine_token",
                        lambda resource, client_id="": (f"token for {resource}", 0.0))
    monkeypatch.setenv("BEEVERFORGE_SEAL_VAULT_URL", VAULT)
    return asked


def test_the_vault_is_read_once_with_a_token_for_the_vault(books, monkeypatch):
    asked = _vault_answers(monkeypatch, "0123456789abcdef0123456789abcdef")
    _said(books, ANA, PHRASE)
    assert _texts(books, ANA) == [PHRASE]

    assert asked == [(f"{VAULT}?api-version=7.4", "Bearer token for https://vault.azure.net")]
    assert not (sealed.keys_dir() / "installation.key").exists()


def test_naming_a_vault_later_moves_the_factorys_keys_to_it(books, monkeypatch):
    _said(books, ANA, PHRASE)
    assert (sealed.keys_dir() / "installation.key").exists()
    assert "name a vault" in sealed.said()[1]

    _vault_answers(monkeypatch, "0123456789abcdef0123456789abcdef")
    assert _texts(books, ANA) == [PHRASE]
    assert not (sealed.keys_dir() / "installation.key").exists()

    # and once moved, a process without the setting makes no second key
    monkeypatch.delenv("BEEVERFORGE_SEAL_VAULT_URL")
    with pytest.raises(sealed.NoInstallationKey):
        transcript.of_conversation(books, ANA)
    assert transcript.record(books, thread=BRUNO, role="person", text="x") == ""
    assert not (sealed.keys_dir() / "installation.key").exists()


def test_the_secret_store_is_asked_before_the_factory_makes_a_key(books, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SEAL_KEY", "a secret of at least sixteen characters")
    _said(books, ANA, PHRASE)

    assert not (sealed.keys_dir() / "installation.key").exists()
    assert sealed.state().source == sealed.STORE
    assert len(sealed.derived(b"engine")) == 32
    assert sealed.derived(b"engine") != sealed.derived(b"other")
    monkeypatch.setenv("BEEVERFORGE_SEAL_KEY", "another secret, not the one that wrapped")
    with pytest.raises(sealed.NoInstallationKey):
        _texts(books, ANA)


def test_the_doctor_says_where_the_key_comes_from(books, monkeypatch):
    from beeverforge import doctor

    ok, message, _remedy, note = doctor._sealing_probe()
    assert ok and message.startswith("WARN") and note and "same disk" in message
    monkeypatch.setenv("BEEVERFORGE_SEAL_KEY", "short")
    ok, message, remedy, _note = doctor._sealing_probe()
    assert not ok and remedy and "fewer than" in message
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")
    assert "OFF" in doctor._sealing_probe()[1]
