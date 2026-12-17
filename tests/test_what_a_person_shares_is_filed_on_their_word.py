"""What a person shares becomes a product document on their word, and the card and the builder get
it (K3 of the call of 2026-12-11; #1019, #1020, #1034).

WHAT HAPPENED. A person attached the source package a card needed. The role answered: "worth
keeping … with 'File into the product' on the Documents tab. I can't attach it to #310 from here.
Can you send #310 back from its card page with this package as the instruction?" The prompt told it
to say that, and the place it named does not exist in the new panel. Later: "I do not write on cards
nor attach files to them."

THE RULE PINNED HERE.

  1. the prompt never sends a person to a tab or a button: it says which files look like lasting
     documents of the product and asks which to keep, and files them with an act;
  2. the act — `[[ARQUIVAR: <file> | <title> | <audience> ; <card>]]` — is staged for the
     person's yes with its provenance (who shared each file, when, in which conversation); on the
     yes the files are filed with their title and audience, and the reply says where each is;
  3. a document filed for a card is cited on the card THROUGH ITS DOOR (an `edited` transition):
     its body lists the material, its front matter names it (`relevant_docs`), and a card that was
     held unchanged is not any more;
  4. the role gives a card the person's instruction and asks the Tech Lead to queue it — the act
     `[[INSTRUIR: <card>; <instruction>]]`, staged for their yes: the instruction is written on the
     card as theirs, through the door, and the ask to queue goes to the Tech Lead.
"""
# ruff: noqa: F811 — `table`, `ledger` and `deployment` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import acts, attachments, shared_files, staging
from beeverforge.product.authoring import WriteResult
from beeverforge.product.key import product_key
from beeverforge.product.module import ProductModule
from beeverforge.product.role import STAGING_MARKERS, ProductRole, read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _history,
    _queued,
    _refined,
    _requeued,
    _tracker,
    deployment,
)
from tests.test_the_conversation_is_pinned import ADMIN as ROOM_ADMIN
from tests.test_the_conversation_is_pinned import (  # noqa: F401
    CLIENT,
    ROOM,
    _Conversation,
    _project,
    ledger,
    table,
)
from tests.test_the_conversation_is_pinned import _Module as _PinnedModule

PACKAGE = "pacote-fonte.pdf"


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    """The product's state — its attachments, its documents' provenance — in this test's own
    directory, never the machine's."""
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))


# ── 1. the prompt never sends a person to a tab ────────────────────────────────────────────────

def test_the_role_asks_which_files_are_documents_and_files_them_with_an_act():
    role = ProductRole.__new__(ProductRole)
    role.mounted = {"facts": ".beeverforge-facts-ab12"}
    block = role._attached_block([
        {"n": 1, "name": PACKAGE, "file": "found/attached-1.md", "said": "read as pdf"}])
    assert "File into the product" not in block and "Documents tab" not in block
    assert "[[ARQUIVAR" in block
    assert "which" in block.lower() and "official" in block.lower()


def test_the_acts_are_staging_markers_named_in_the_grammar():
    assert "[[ARQUIVAR" in STAGING_MARKERS and "[[INSTRUIR" in STAGING_MARKERS
    grammar = acts.grammar(".pack")
    assert "[[ARQUIVAR:" in grammar and "[[INSTRUIR:" in grammar


def test_the_acts_are_read_from_the_roles_answer():
    filed = read_answer("Arquivo os dois.\n[[ARQUIVAR: pacote-fonte.pdf | Pacote fonte | "
                        "interno ; regras.xlsx ; #310]]")
    assert filed.gesture == "file" and "[[" not in filed.text
    assert shared_files.files_of(filed.gesture_args) == [
        ("pacote-fonte.pdf", "Pacote fonte", "internal"), ("regras.xlsx", "", "")]
    assert shared_files.card_of(filed.gesture_args) == "310"
    told = read_answer("Escrevo no cartão.\n[[INSTRUIR: #310; use o pacote e escreva 'evidência "
                       "não fornecida' onde faltar fonte]]")
    assert told.gesture == "instruct" and told.gesture_args["number"] == "#310"
    assert "evidência não fornecida" in told.gesture_args["instruction"]


# ── 2. filed on the person's yes, with its provenance ──────────────────────────────────────────

class _Module(_PinnedModule):
    """The pinned module, with the product's documents stood in for: what is filed is kept."""

    filed: list = []

    def file_document(self, *, name, data, brought_by, conversation):
        _Module.filed.append({"name": name, "by": brought_by, "conversation": conversation})
        return WriteResult(ok=True, ref=f"from-chat/2026-12-11-{name}")

    def context(self, **_kw):
        return SimpleNamespace(available=True, reason="", docs_path="", docs_commit="",
                               domain=SimpleNamespace(live=lambda: []))

    # THE REAL `set_document_audience`, with only what leaves the process stood in (the repository's
    # write and the index): its signature, its gate on who may and its refusals are the production
    # ones, so a call that leaves out `actor` fails here as it fails there
    set_document_audience = ProductModule.set_document_audience
    _via = "product"
    # THE REAL REQUESTER RULE (`may_send_back` -> `asked_for`), over a card's requester kept here
    may_send_back = ProductModule.may_send_back
    asked_for = ProductModule.asked_for
    requesters: dict = {}

    def _asked_by(self, number):
        return self.requesters.get(str(number).lstrip("#"), "")
    refuse_the_move: WriteResult | None = None

    def _record_of(self, path):
        return None

    def _document_write(self, *, path, actor, act, do, uploader=False):
        from beeverforge.product.module import NOT_YOURS, may_act, unauthorized_message

        if not uploader and not may_act(self.project, actor, via=self._via):
            return WriteResult(ok=False, detail=unauthorized_message(self.project),
                               refusal=NOT_YOURS)
        if self.refuse_the_move is not None:
            return self.refuse_the_move
        from beeverforge.product import documents_view

        _Module.filed.append({"audience": "moved", "path": path, "actor": actor,
                              "uploader": uploader})
        return WriteResult(ok=True, ref=documents_view.audience_path(path, "client"))

    def _the_document_moved(self, old, new, audience=""):
        return None


def _shared(project, name: str, *, by: str = CLIENT, data: bytes = b"%PDF-1.4 the rules") -> str:
    """A file `by` sent in the room, as the panel stores it, and the line that carried it."""
    from beeverforge.memory import transcript

    found = attachments.store(product_key(project), conversation=ROOM, name=name,
                              data=data)
    transcript.record(project, thread=ROOM, role="person", text="segue o pacote", actor=by,
                      attachments=[found.as_dict()])
    return found.id


def test_a_yes_files_what_the_person_shared_with_its_title_audience_and_provenance(
        table, ledger, monkeypatch):
    project = _project()
    _Module.filed = []
    _shared(project, PACKAGE)
    said = read_answer(f"O pacote é documento do produto; o print não.\n[[ARQUIVAR: {PACKAGE} | "
                       "Pacote fonte das regras | interno]]")
    module = _Module(project, replies={"arquiva": said})
    talk = _Conversation(project, module)

    offered = talk.say("arquiva o pacote, por favor", user=CLIENT)

    entry = staging.pending_for(staging.key_for(ROOM, CLIENT), project=project)
    assert entry is not None and entry["kind"] == "file", offered
    [one] = entry["files"]
    assert (one["name"], one["title"], one["audience"]) == (PACKAGE, "Pacote fonte das regras",
                                                            "internal")
    assert one["shared_by"] == CLIENT and one["shared_at"] and entry["conversation"] == ROOM
    assert PACKAGE in offered

    reply = talk.say("sim", user=CLIENT)

    assert [f["name"] for f in _Module.filed if "name" in f] == [PACKAGE]
    assert f"from-chat/2026-12-11-{PACKAGE}" in reply
    from beeverforge.product.documents import provenance

    line = provenance.read(product_key(project))[f"from-chat/2026-12-11-{PACKAGE}"]
    assert line["by"] == CLIENT and line["title"] == "Pacote fonte das regras"


def test_a_file_for_the_client_is_filed_and_moved_to_the_clients_audience(table, ledger):
    project = _project()
    _Module.filed = []
    _Module.refuse_the_move = None
    _shared(project, PACKAGE)
    said = read_answer(f"O cliente pode ler.\n[[ARQUIVAR: {PACKAGE} | Pacote fonte das regras | "
                       "cliente]]")
    module = _Module(project, replies={"arquiva": said})
    talk = _Conversation(project, module)
    talk.say("arquiva o pacote, por favor", user=CLIENT)

    reply = talk.say("sim", user=CLIENT)

    moved = [f for f in _Module.filed if f.get("audience") == "moved"]
    assert [(m["path"], m["actor"], m["uploader"]) for m in moved] == [
        (f"from-chat/2026-12-11-{PACKAGE}", CLIENT, True)]
    where = f"shared/from-chat/2026-12-11-{PACKAGE}"
    assert where in reply, reply
    from beeverforge.product.documents import provenance

    assert provenance.read(product_key(project))[where]["title"] == "Pacote fonte das regras"


def test_an_audience_that_could_not_be_set_is_said_not_claimed(table, ledger):
    """The yes promised the client may read it; the move was refused, so the reply says the file
    is filed but the client cannot read it yet, and why."""
    project = _project()
    _Module.filed = []
    _Module.refuse_the_move = WriteResult(ok=False, detail="the folder is for the team only",
                                          refusal="not_valid")
    try:
        _shared(project, PACKAGE)
        said = read_answer(f"Arquivo.\n[[ARQUIVAR: {PACKAGE} | Pacote | cliente]]")
        talk = _Conversation(project, _Module(project, replies={"arquiva": said}))
        talk.say("arquiva", user=CLIENT)

        reply = talk.say("sim", user=CLIENT)
    finally:
        _Module.refuse_the_move = None

    assert f"from-chat/2026-12-11-{PACKAGE}" in reply
    assert "the folder is for the team only" in reply
    assert "shared/from-chat" not in reply


def test_filing_a_file_already_filed_keeps_who_brought_it_and_adds_the_title(table, ledger):
    from beeverforge.product.documents import provenance

    project = _project()
    _Module.filed = []
    _Module.refuse_the_move = None
    ident = _shared(project, PACKAGE)
    key = product_key(project)
    before = f"from-chat/2026-12-01-{PACKAGE}"
    attachments.mark_filed(key, ident, before)
    provenance.record(key, before, by=ROOM_ADMIN, source="panel", thread=ROOM,
                      name=PACKAGE, at="2026-12-01T08:00:00+00:00")
    entry = {"conversation": ROOM, "files": [{"id": ident, "name": PACKAGE, "title": "Pacote",
                                              "audience": "", "shared_by": CLIENT,
                                              "shared_at": "2026-12-11T11:22:00+00:00"}]}

    filed, failed = shared_files.file_them(project, _Module(project), entry, by=CLIENT)

    assert [f.path for f in filed] == [before] and not failed
    line = provenance.read(key)[before]
    assert (line["by"], line["at"], line["title"]) == (ROOM_ADMIN, "2026-12-01T08:00:00+00:00",
                                                      "Pacote")


def test_a_file_that_vanished_is_said_as_not_filed_and_logged(table, ledger, caplog):
    project = _project()
    entry = {"conversation": ROOM, "files": [{"id": "0" * 64, "name": PACKAGE}]}

    filed, failed = shared_files.file_them(project, _Module(project), entry, by=CLIENT)

    assert filed == [] and failed == [PACKAGE]
    assert "BEEVERFORGE_SHARED_FILE_GONE" in caplog.text


def test_a_file_nobody_shared_here_is_said_and_nothing_is_staged(table, ledger):
    project = _project()
    said = read_answer("Arquivo.\n[[ARQUIVAR: nada-disso.pdf]]")
    module = _Module(project, replies={"arquiva": said})
    reply = _Conversation(project, module).say("arquiva", user=CLIENT)

    assert staging.pending_for(staging.key_for(ROOM, CLIENT), project=project) is None
    assert "nada-disso.pdf" in reply


def test_where_nobody_s_yes_could_count_filing_another_person_s_file_is_refused_at_once(
        table, ledger):
    """No question nobody can answer (#667): off the admin list, where an admin's yes does not
    count for them, a person asking to file somebody else's file is told at once."""
    from beeverforge.product.module import unauthorized_message

    project = _project(accept_on_behalf=False)
    _shared(project, PACKAGE, by=CLIENT)
    said = read_answer(f"Certo.\n[[ARQUIVAR: {PACKAGE}]]")
    module = _Module(project, replies={"arquiva": said})

    reply = _Conversation(project, module).say("arquiva", user="U0OTHER")

    # the refusal ALONE, since 2026-12-13: it stood under the reply that announced the act
    assert reply == unauthorized_message(project)
    assert staging.pending_for(staging.key_for(ROOM, "U0OTHER"), project=project) is None


def test_where_nobody_s_yes_could_count_an_instruction_to_another_s_card_is_refused(table,
                                                                                  ledger):
    from beeverforge.product.module import unauthorized_message

    project = _project(accept_on_behalf=False)
    said = read_answer("Certo.\n[[INSTRUIR: #310; use o pacote fonte]]")
    _Module.requesters = {"310": "U0SOMEONE"}
    module = _Module(project, replies={"instrução": said})

    reply = _Conversation(project, module).say("põe essa instrução no #310", user=CLIENT)

    # the refusal ALONE, since 2026-12-13: it stood under the reply that announced the act
    assert reply == unauthorized_message(project)


def test_somebody_else_cannot_file_what_another_person_shared(table, ledger):
    project = _project()
    _Module.filed = []
    _shared(project, PACKAGE, by=CLIENT)
    said = read_answer(f"Arquivo.\n[[ARQUIVAR: {PACKAGE}]]")
    module = _Module(project, replies={"arquiva": said})
    talk = _Conversation(project, module)
    talk.say("arquiva", user="U0OTHER")

    talk.say("sim", user="U0OTHER")

    assert not [f for f in _Module.filed if "name" in f]


# ── 3. a document filed for a card is cited on it, through its door ────────────────────────────

def test_a_document_filed_for_a_card_is_cited_on_it_through_its_door(deployment):
    ref = _queued(deployment)
    _refined(deployment, ref)
    _requeued(deployment, ref)

    cited = shared_files.cite_on_card(deployment, ref, [
        shared_files.Filed(path="from-chat/2026-12-11-pacote-fonte.pdf",
                           title="Pacote fonte das regras", shared_by=ASKER,
                           shared_at="2026-12-11T11:22:00+00:00")], by=ASKER)

    assert cited.ok, cited.why
    card = _tracker(deployment).get_ticket(ref)
    assert "from-chat/2026-12-11-pacote-fonte.pdf" in card.raw
    assert "from-chat/2026-12-11-pacote-fonte.pdf" in (card.relevant_docs or [])
    assert [r.event for r in _history(deployment, ref).rows][-1] == "edited"
    from beeverforge.runtime import endings

    assert endings.held_for(deployment, card, tracker=_tracker(deployment)) is None


# ── 4. the card's instruction, as the person's, and the ask to queue ───────────────────────────

def test_the_persons_instruction_is_written_on_the_card_as_theirs_and_lifts_the_hold(deployment):
    ref = _queued(deployment)
    _refined(deployment, ref)
    _requeued(deployment, ref)
    words = "use the source package and write 'evidence not provided' where a rule has none"

    told = shared_files.instruct_card(deployment, ref, words, by=ASKER,
                                      conversation="room:abcdef12")

    assert told.ok, told.why
    card = _tracker(deployment).get_ticket(ref)
    assert words in card.raw and ASKER in card.raw
    assert [r.event for r in _history(deployment, ref).rows][-1] == "edited"
    from beeverforge.runtime import endings

    assert endings.held_for(deployment, card, tracker=_tracker(deployment)) is None


def test_the_yes_to_the_instruction_writes_it_and_asks_the_tech_lead_to_queue(table, ledger,
                                                                            monkeypatch):
    project = _project()
    written, asked = [], []
    monkeypatch.setattr(shared_files, "instruct_card",
                        lambda project, card, text, *, by, conversation="": written.append(
                            (card, text, by)) or shared_files.Written(ok=True))
    monkeypatch.setattr(shared_files, "ask_to_queue",
                        lambda project, card, *, by: asked.append((card, by)) or
                        shared_files.Written(ok=True, said="queued: #310 is in To do"))
    said = read_answer("Escrevo no cartão e peço para entrar na fila.\n[[INSTRUIR: #310; use o "
                       "pacote fonte]]")
    module = _Module(project, replies={"instrução": said})
    talk = _Conversation(project, module)
    talk.say("põe essa instrução no #310", user=ROOM_ADMIN)

    reply = talk.say("sim", user=ROOM_ADMIN)

    assert written == [("310", "use o pacote fonte", ROOM_ADMIN)]
    assert asked == [("310", ROOM_ADMIN)]
    assert "#310" in reply


# ── 5. who may say yes, through the real rule ──────────────────────────────────────────────────

GUEST = "guest:slack:3f9a1c2b"


def test_a_guest_cannot_file_what_they_shared(table, ledger):
    """A chat user the add-on could not map to a person is nobody: their own yes files nothing
    (the act waits for an admin's, as for any file somebody else shared)."""
    from beeverforge.product import confirm

    project = _project()
    _Module.filed = []
    _shared(project, PACKAGE, by=GUEST)
    said = read_answer(f"Arquivo.\n[[ARQUIVAR: {PACKAGE} | Pacote | cliente]]")
    talk = _Conversation(project, _Module(project, replies={"arquiva": said}))
    talk.say("arquiva", user=GUEST)

    talk.say("sim", user=GUEST)

    assert not [f for f in _Module.filed if "name" in f], "a guest filed into the documents"
    entry = {"kind": "file", "files": [{"id": "x", "name": PACKAGE, "shared_by": GUEST}]}
    assert confirm._may_say_yes(project, entry, GUEST, via="product")  # noqa: SLF001


def test_the_persons_own_yes_to_a_file_they_shared_is_not_a_guests(table, ledger):
    from beeverforge.product import confirm

    entry = {"kind": "file", "files": [{"id": "x", "name": PACKAGE, "shared_by": CLIENT}]}
    assert confirm._may_say_yes(_project(), entry, CLIENT, via="product") == ""  # noqa: SLF001


def test_the_requesters_own_yes_writes_their_instruction(table, ledger, monkeypatch):
    """Not an admin: the one who asked for #310 says yes to the instruction for it, through the
    module's real `may_send_back`."""
    project = _project()
    written, asked = [], []
    monkeypatch.setattr(shared_files, "instruct_card",
                        lambda project, card, text, *, by, conversation="": written.append(
                            (card, by)) or shared_files.Written(ok=True))
    monkeypatch.setattr(shared_files, "ask_to_queue",
                        lambda project, card, *, by: asked.append((card, by)) or
                        shared_files.Written(ok=True, said="queued"))
    _Module.requesters = {"310": CLIENT}
    said = read_answer("Escrevo no cartão.\n[[INSTRUIR: #310; use o pacote fonte]]")
    talk = _Conversation(project, _Module(project, replies={"instrução": said}))
    talk.say("põe essa instrução no #310", user=CLIENT)

    reply = talk.say("sim", user=CLIENT)

    assert written == [("310", CLIENT)] and asked == [("310", CLIENT)]
    assert "#310" in reply


def test_somebody_elses_yes_to_an_instruction_writes_nothing_and_names_that_act(table, ledger):
    """The refusal names what they tried — an instruction — and not "a pass sent back"."""
    from beeverforge.product import confirm

    project = _project()
    _Module.requesters = {"310": "U0SOMEONE"}
    module = _Module(project)
    entry = {"kind": "instruct", "number": "#310", "instruction": "use o pacote"}

    refusal = confirm._may_say_yes(project, entry, CLIENT, via="product",  # noqa: SLF001
                                   module=module)

    assert refusal
    from beeverforge.product.voice import instruction_refused

    assert refusal == instruction_refused("not_yours", card="#310", language=project.language)
    mine = {**entry, "number": "#135"}
    _Module.requesters = {"135": CLIENT}
    assert confirm._may_say_yes(project, mine, CLIENT, via="product",  # noqa: SLF001
                                module=module) == ""


# ── 6. what the yes to an instruction says, for every outcome it depends on ────────────────────

def test_the_reply_to_an_instruction_says_each_thing_that_happened(monkeypatch):
    from beeverforge.product.voice import instruction_written

    first = "use the source package"
    both = instruction_written(card="#310", written=True, queued=True, first=first,
                               said="queued: #310 is in To do", language="en")
    refused = instruction_written(card="#310", written=True, queued=False, first=first,
                                  said="not now: another card holds the lane", language="en")
    unasked = instruction_written(card="#310", written=True, first=first, asked=False,
                                  why="the Tech Lead could not be asked just now", language="en")
    nothing = instruction_written(card="#310", written=False, why="the card is running",
                                  language="en")
    assert "answered: queued" in both and "I asked" not in both
    assert "I asked the Tech Lead to queue it, and it answered: not now" in refused
    assert "I could not ask the Tech Lead" in unasked and "it answered" not in unasked
    assert nothing.endswith("nothing was asked.") and "I wrote" not in nothing


def test_a_tech_lead_that_could_not_be_asked_is_not_quoted_as_having_answered(table, ledger,
                                                                            monkeypatch):
    """`ask_to_queue` is the real function here: the row it performs raises."""
    from beeverforge import actions

    project = _project()
    _Module.requesters = {"310": CLIENT}
    monkeypatch.setattr(shared_files, "instruct_card",
                        lambda *_a, **_k: shared_files.Written(ok=True))

    async def _down(*_a, **_k):
        raise RuntimeError("the Tech Lead's row is down")

    monkeypatch.setattr(actions, "perform", _down)
    said = read_answer("Escrevo no cartão.\n[[INSTRUIR: #310; use o pacote fonte]]")
    talk = _Conversation(project, _Module(project, replies={"instrução": said}))
    talk.say("põe essa instrução no #310", user=CLIENT)

    reply = talk.say("sim", user=CLIENT)

    assert "Não consegui pedir ao Tech Lead" in reply and "respondeu" not in reply, reply


def test_the_files_beyond_what_one_yes_files_are_named_not_dropped(table, ledger):
    project = _project()
    names = [f"regra-{i:02d}.pdf" for i in range(shared_files.MAX_FILES + 2)]
    for name in names:
        _shared(project, name, data=name.encode())
    said = read_answer("Arquivo todos.\n[[ARQUIVAR: " + " ; ".join(names) + "]]")
    talk = _Conversation(project, _Module(project, replies={"arquiva": said}))

    reply = talk.say("arquiva tudo", user=CLIENT)

    entry = staging.pending_for(staging.key_for(ROOM, CLIENT), project=project)
    assert len(entry["files"]) == shared_files.MAX_FILES
    assert all(f"*{n}*" in reply for n in names[shared_files.MAX_FILES:]), reply
    assert shared_files.left_out({"files": ";".join(names)}) == names[shared_files.MAX_FILES:]


def test_where_nobody_s_yes_could_count_a_guest_is_refused_at_once(table, ledger):
    from beeverforge.product.module import unauthorized_message

    project = _project(accept_on_behalf=False)
    _shared(project, PACKAGE, by=GUEST)
    said = read_answer(f"Certo.\n[[ARQUIVAR: {PACKAGE}]]")
    talk = _Conversation(project, _Module(project, replies={"arquiva": said}))

    reply = talk.say("arquiva", user=GUEST)

    # the refusal ALONE, since 2026-12-13: it stood under the reply that announced the act
    assert reply == unauthorized_message(project)
    assert staging.pending_for(staging.key_for(ROOM, GUEST), project=project) is None
