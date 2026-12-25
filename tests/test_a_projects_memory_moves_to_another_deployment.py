"""A project's product-role memory moves to another deployment — export, then import.

WHAT IT CLOSES. A project moved to a new host, a lost host or a new engine took its registry entry
and its context repository (git) with it, and left everything else the product role remembers in
the old deployment's stores: the conversations, the loop ledger, the card record, the intake. The
seven layers `beeverforge project forget` reaches are read the other way: one archive out of one
deployment (`project_memory_export`), and an import into another that refuses to write over what
is there (`project_memory_import`).

RUN AGAINST REAL PARTS: two deployments, each its own SQLite metrics store, registry, board and
state folders in files of the test's own, switched by the environment the way two hosts differ.
The one double is the durable engine, which the suite may not reach.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import io
import json
import logging
import tarfile
import zipfile
import zlib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import forget
from beeverforge.product.key import product_key

DOCS = "acme/books-docs"
#: A credential of the deployment's own, and one somebody pasted into a conversation — neither
#: may leave in an archive.
DEPLOYMENT_SECRET = "s3cr3t-Deployment-Value-9f2a"
PASTED_TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"


def _project(name: str, docs: str = DOCS) -> Project:
    return Project(name=name, repo_path=f"/work/{name}", language="en",
                   tracker=ProviderRef(kind="local", repo=name, options={}),
                   product=ProductConfig(docs_repo=docs, admins=["U0ADMIN"], agent_name="Nina"))


class _Deployments:
    """Two deployments in one process: `on("a")` makes every store the one host `a` runs."""

    def __init__(self, monkeypatch, root: Path) -> None:
        self.monkeypatch, self.root = monkeypatch, root

    def on(self, which: str) -> None:
        from beeverforge.product import case

        state = self.root / which
        mp = self.monkeypatch
        mp.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
        mp.setenv("BEEVERFORGE_METRICS_DB", str(state / "state" / "metrics.db"))
        mp.setenv("BEEVERFORGE_REGISTRY", str(state / "state" / "registry.yaml"))
        mp.setenv("BEEVERFORGE_BOARD_DB", str(state / "state" / "board.db"))
        mp.setenv("BEEVERFORGE_LOG_DIR", str(state / "logs"))
        case._reset_for_tests()   # a process of that host reads its stores, not this one's copies

    def register(self, which: str, *names: str) -> None:
        from beeverforge.registry import ProjectRegistry

        self.on(which)
        registry = ProjectRegistry()
        for name in names:
            registry.add(_project(name, DOCS if name == "books" else f"acme/{name}-docs"))


@pytest.fixture
def hosts(monkeypatch, tmp_path) -> _Deployments:
    """Deployment `a` drives books (and shop, another product's); `b` drives books, remembering
    nothing yet. `a` is the one in force."""
    monkeypatch.setenv("BEEVERFORGE_SHARED_SECRET_TOKEN", DEPLOYMENT_SECRET)
    both = _Deployments(monkeypatch, tmp_path)
    both.register("b", "books")
    both.register("a", "books", "shop")
    return both


def _project_here(name: str = "books") -> Project:
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get(name)


def _remember(project: Project, *, thread: str = "sala") -> None:
    """One of every carried layer, written through each store's own writer."""
    from beeverforge.lifecycle import record
    from beeverforge.memory import messages, transcript
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import DELIVERY, open_loop
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink
    from beeverforge.paths import project_memory_dir
    from beeverforge.preview import own
    from beeverforge.product import accept, attachments, case, sessions

    now = datetime.now(UTC).isoformat()
    transcript.record(project, thread=thread, role="person", actor="ana",
                      text=f"{project.name}: o saldo do extrato vem errado")
    transcript.record(project, thread="person:ana", role="person", actor="ana",
                      text=f"{project.name}: e o saldo de março?")
    transcript.record(project, thread="person:ana", role="agent", actor="",
                      text=f"{project.name}: vou ver o saldo de março. {DEPLOYMENT_SECRET}")
    transcript.record(project, thread="person:ana", role="person", actor="ana",
                      text=f"{project.name}: meu token é {PASTED_TOKEN}, se ajudar no saldo")
    loop_store.write(project.name, [open_loop(DELIVERY, "7", owner="product", ts=now)])
    sink = deployment_metrics_sink()
    assert sink.record(MetricRecord(project=project.name, ticket="7", ts=now, kind="card_verdict",
                                    role="card_verdict"))
    assert own.allow_shape(project.name, "7", "3f9a1c2b4d5e", by="ana")
    assert accept.record(project.name, accept.Acceptance(
        card="7", pr_url="https://github.com/acme/x/pull/7", head="3f9a1c2", by="ana", where=thread))
    assert messages.say(project.name, "staged: o saldo mensal", channel=project.name)
    assert record.write(sink, project.name, record.Row(
        card="7", seq=1, event_id="e-1", event="filed", by="ana", why="o saldo", after="todo"))
    case.note_turn(project, thread, "ana", "o saldo vem errado", SimpleNamespace(text="Qual tela?"))
    told = Path(project_memory_dir(project)) / "events.json"
    told.write_text(json.dumps({"told": {"delivered-x": 1.0}, "seen": {"pr-1": 2.0}}))
    key = product_key(project)
    attachments.store(key, conversation=thread, name="saldo.txt", data=b"saldo de marco: 12")
    sessions.rename(key, "ana", "", "o saldo")


def _act(name: str, *, who=None, **params):
    from beeverforge import actions

    by = who or actions.Actor(id="ana", display="Ana", via="cli", admin=True,
                              conversation="person:ana")
    return asyncio.run(actions.perform(name, by=by, **params))


def _answers() -> dict:
    """What the role answers about books on the deployment in force: what was said about the
    balance, the card's record, the conversation list — and each carried store as it reads."""
    from beeverforge.lifecycle import record
    from beeverforge.memory import messages
    from beeverforge.memory import store as loop_store
    from beeverforge.paths import project_memory_dir
    from beeverforge.preview import own
    from beeverforge.product import accept, attachments, case, sessions

    project = _project_here()
    key = product_key(project)
    told = Path(project_memory_dir(project)) / "events.json"
    recalled = _act("product_recall", project="books", query="saldo")
    listed = _act("product_sessions", project="books")
    assert recalled.ok and listed.ok, (recalled, listed)
    cards = record.cards(record.keyed_sink(), "books")
    return {
        "recall": [{k: v for k, v in hit.items() if k != "score"}
                   for hit in recalled.data["hits"]],
        "card record": {card: [(r.seq, r.event, r.by, r.why, r.after) for r in h.rows]
                        for card, h in cards.items()},
        "conversations": listed.data,
        "loops": len(loop_store.read("books")),
        "messages": [m.text for m in messages.read("books")],
        "allowed": own.allowed("books", "7"),
        "accepted": getattr(accept.standing("books", "7"), "by", None),
        "cases": [c.facts for c in case.open_cases(project, "sala")],
        "told": json.loads(told.read_text()) if told.is_file() else None,
        "files": attachments.listed_in(key, "sala"),
        "names": sessions.titles(key, "ana"),
    }


def _export(tmp_path: Path, name: str = "books") -> Path:
    from beeverforge.cli import app

    to = tmp_path / "carried.tar.gz"
    done = CliRunner().invoke(app, ["project", "export-memory", name, "--to", str(to)])
    assert done.exit_code == 0, done.output
    assert to.is_file(), done.output
    return to


def _import(archive: Path, *extra: str, name: str = "books"):
    from beeverforge.cli import app

    return CliRunner().invoke(app, ["project", "import-memory", name, str(archive), *extra])


@pytest.fixture
def remembered(hosts):
    _remember(_project_here("books"))
    _remember(_project_here("shop"))
    return hosts


# ── the round trip ──────────────────────────────────────────────────────────────────────────────

def test_what_the_role_remembers_answers_the_same_on_the_deployment_it_moved_to(
        remembered, tmp_path):
    before = _answers()
    assert before["recall"] and before["card record"]["7"] and before["cases"], before
    assert before["conversations"]["sessions"], before["conversations"]
    archive = _export(tmp_path)

    remembered.on("b")
    assert not _answers()["recall"], "the deployment moved to remembered something already"
    done = _import(archive)

    assert done.exit_code == 0, done.output
    after = json.loads(json.dumps(_answers()))
    # what was pasted as a credential is withheld in the archive, so it reads withheld here
    assert after == json.loads(json.dumps(before).replace(PASTED_TOKEN, "[credential withheld]")
                               .replace(DEPLOYMENT_SECRET, "[credential withheld]")), after
    assert "docker compose restart worker core" in done.output, "the processes were not told"


def test_another_projects_memory_does_not_travel_with_it(remembered, tmp_path):
    archive = _export(tmp_path)

    with tarfile.open(archive) as tar:
        text = b"".join(tar.extractfile(m).read() for m in tar.getmembers() if m.isfile())
    assert b"books: o saldo" in text
    assert b"shop:" not in text and b'"shop"' not in text, "another project's rows were carried"


# ── the layers are forget's ────────────────────────────────────────────────────────────────────

def test_the_layers_carried_are_the_ones_forget_forgets(remembered, tmp_path):
    from beeverforge.product import memory_archive as carry

    assert carry.LAYERS is forget.LAYERS, "the archive keeps a list of its own"
    assert set(carry.DOORS) == set(forget.LAYERS), "a layer of forget's has no door, or one more"
    archive = _export(tmp_path)
    with tarfile.open(archive) as tar:
        manifest = json.loads(tar.extractfile("manifest.json").read())
    assert [row["layer"] for row in manifest["layers"]] == list(forget.LAYERS)
    assert {row["layer"] for row in manifest["layers"] if row["carried"]} == {
        forget.CONVERSATIONS, forget.LOOPS, forget.RECORDS, forget.INTAKE}
    assert all(row["said"] for row in manifest["layers"] if not row["carried"]), manifest
    assert manifest["core"] and manifest["digest"] and manifest["project"] == "books"
    assert manifest["layers"][0]["counts"]["conversation rows"] == 4, manifest["layers"][0]


def test_a_layer_forget_learns_and_the_archive_does_not_refuses_the_export(remembered,
                                                                            monkeypatch):
    # IMPORTED BEFORE forget's list is patched: a first import here would bind the archive's `LAYERS` to the
    # patched tuple, and monkeypatch would then "restore" that same tuple, so the made-up layer would outlive this
    # test and every later test in the process would see an archive that refuses to export.
    from beeverforge.product import memory_archive as carry

    monkeypatch.setattr(forget, "LAYERS", (*forget.LAYERS, "dreams"))
    monkeypatch.setattr(carry, "LAYERS", forget.LAYERS)

    out = _act("project_memory_export", project="books")

    assert not out.ok and "'dreams'" in out.message and "Nothing was exported" in out.message, out


# ── no credential leaves ────────────────────────────────────────────────────────────────────────

def test_the_archive_holds_no_credential(remembered, tmp_path):
    from beeverforge.product import attachments
    from beeverforge.product.model import _CREDENTIAL_SHAPES, scrub_credentials

    # and a file somebody sent, holding one too
    attachments.store(product_key(_project_here()), conversation="sala", name="env.txt",
                      data=ENV_FILE)
    archive = _export(tmp_path)

    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            raw = tar.extractfile(member).read()
            for text in (raw.decode("utf-8", "replace"), raw.decode("latin-1")):
                assert scrub_credentials(text) == text, f"{member.name} holds what the redactor hides"
                assert not _CREDENTIAL_SHAPES.search(text), member.name
                assert DEPLOYMENT_SECRET not in text and PASTED_TOKEN not in text, member.name


#: A text file somebody sent holding a token, and a binary one holding the same.
ENV_FILE = f"GITHUB_TOKEN={PASTED_TOKEN}\n".encode()
SCREENSHOT = b"\x89PNG\r\n\x1a\n\x00\x00\xff" + PASTED_TOKEN.encode() + b"\x00\xfe\xff"


def test_a_text_file_holding_a_credential_is_carried_redacted(remembered, tmp_path):
    from beeverforge.memory import transcript
    from beeverforge.product import attachments
    from beeverforge.product.model import scrub_credentials

    key = product_key(_project_here())
    sent = attachments.store(key, conversation="sala", name="env.txt", data=ENV_FILE)
    transcript.record(_project_here(), thread="sala", role="person", actor="ana",
                      text="books: o arquivo", attachments=[sent.as_dict()])
    archive = _export(tmp_path)

    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            raw = tar.extractfile(member).read()
            for text in (raw.decode("utf-8", "replace"), raw.decode("latin-1")):
                assert scrub_credentials(text) == text, f"{member.name} holds a credential"
            assert PASTED_TOKEN.encode() not in raw, member.name
    remembered.on("b")
    assert _import(archive).exit_code == 0
    carried = next(f for f in attachments.listed_in(key, "sala") if f["name"] == "env.txt")
    assert carried["id"] != sent.id, "the redacted file kept the digest of what was sent"
    found = attachments.find(key, conversation="sala", ident=carried["id"])
    assert attachments.data_of(key, found) == b"GITHUB_TOKEN=[credential withheld]\n"
    said = [a for turn in transcript.recent(_project_here(), thread="sala")
            for a in turn.attachments]
    assert [a["id"] for a in said] == [carried["id"]], "the turn names a file nobody holds"


def _docx(*runs: str, comment: str = "") -> bytes:
    """A Word file, deflated as Word writes one, its paragraph in `runs` — Word splits a word
    across runs where an edit or a spell-check touched it."""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:r><w:t>{run}</w:t></w:r>" for run in runs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        if comment:
            z.writestr("word/comments.xml", f"<w:comments><w:t>{comment}</w:t></w:comments>")
        z.writestr("word/document.xml", f'<w:document xmlns:w="{w}"><w:body><w:p>{body}</w:p>'
                                        f"</w:body></w:document>")
    return buf.getvalue()


def _pdf(text: str, *, metadata: str = "") -> bytes:
    """A one-page PDF whose page says `text` in a Flate-compressed content stream — and, with
    `metadata`, a compressed metadata stream saying that, which no page shows."""
    content = zlib.compress(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode())
    described = zlib.compress(metadata.encode())
    objects = [b"<< /Type /Catalog /Pages 2 0 R%s >>" % (b" /Metadata 6 0 R" if metadata else b""),
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content) + content
               + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Type /Metadata /Length %d /Filter /FlateDecode >>\nstream\n" % len(described)
               + described + b"\nendstream"]
    out, offsets = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % at for at in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref)


def _png_saying(text: str) -> bytes:
    """A PNG whose compressed comment chunk (`zTXt`) holds `text`."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (len(data).to_bytes(4, "big") + kind + data
                + zlib.crc32(kind + data).to_bytes(4, "big"))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", bytes(13))
            + chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(text.encode()))
            + chunk(b"IEND", b""))


def _eml_in_base64(text: str) -> bytes:
    """An e-mail whose body is `text`, base64-encoded as a mail client sends a pasted file."""
    return (b"From: ana@example.com\r\nSubject: o env\r\nMIME-Version: 1.0\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: base64\r\n"
            b"\r\n" + base64.encodebytes(text.encode()).replace(b"\n", b"\r\n"))


#: Each file a person may send that holds a token where no redactor reaches it: in plain bytes of
#: a picture, split across a Word file's runs and deflated, in a PDF's compressed page, in a
#: picture's compressed comment, in an e-mail's base64 body.
HIDDEN = {
    "shot.png": SCREENSHOT,
    "notes.docx": _docx("meu token " + PASTED_TOKEN[:12], PASTED_TOKEN[12:]),
    "extrato.pdf": _pdf(f"meu token {PASTED_TOKEN}"),
    "comment.png": _png_saying(f"token {PASTED_TOKEN}"),
    "env.eml": _eml_in_base64(f"GITHUB_TOKEN={PASTED_TOKEN}\n"),
    # where the reading rows do not look: a Word comment, a PDF's metadata, a page's data URI
    "reviewed.docx": _docx("o saldo", comment=f"token {PASTED_TOKEN}"),
    "described.pdf": _pdf("o saldo", metadata=f"token {PASTED_TOKEN}"),
    "page.html": b'<p>o saldo</p><img src="data:text/plain;base64,'
                 + base64.b64encode(f"GITHUB_TOKEN={PASTED_TOKEN}".encode()) + b'">',
}


@pytest.mark.parametrize("name", list(HIDDEN))
def test_a_file_that_is_not_text_and_holds_a_credential_refuses_the_export_by_name(remembered,
                                                                                    name):
    from beeverforge.product import attachments
    from beeverforge.product import memory_archive as carry

    attachments.store(product_key(_project_here()), conversation="sala", name=name,
                      data=HIDDEN[name])

    out = _act("project_memory_export", project="books")

    assert not out.ok and out.code == "conflict", out
    assert name in out.message and "Nothing was exported" in out.message, out.message
    assert "product_discard_attachment" in out.message, "the remedy is not named"
    root = carry.exports_root()
    assert not (root.is_dir() and list(root.glob("*.tar.gz"))), "an archive was left"


#: Files no reading row of this deployment opens whole: a Word file that is no ZIP, and one in
#: the old binary format (also how a password-protected one is kept).
UNREAD = {
    "broken.docx": b"PK\x03\x04" + bytes(40),
    "old.doc": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(504),
    "broken.pdf": b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Kids [ >>\nnot a document\n",
}


@pytest.mark.parametrize("name", list(UNREAD))
def test_a_file_that_cannot_be_read_whole_refuses_the_export_by_name(remembered, name):
    from beeverforge.product import attachments

    attachments.store(product_key(_project_here()), conversation="sala", name=name,
                      data=UNREAD[name])

    out = _act("project_memory_export", project="books")

    assert not out.ok and out.code == "conflict", out
    assert name in out.message and "cannot be read whole" in out.message, out.message
    assert "product_discard_attachment" in out.message, "the remedy is not named"


def test_a_pdf_is_refused_by_name_where_the_pdf_reader_is_not_installed(remembered, monkeypatch):
    """`pypdf` is an extra, not a dependency: a deployment without it cannot read a PDF's text,
    so a PDF it holds is refused with the remedy — never carried unread."""
    import sys

    from beeverforge.adapters.extract import pdf
    from beeverforge.product import attachments

    def without_pypdf(_self, source):
        monkeypatch.setitem(sys.modules, "pypdf", None)   # `import pypdf` raises ImportError
        return pdf.read_pdf(source.data)

    monkeypatch.setattr(pdf.PdfRow, "extract", without_pypdf)
    attachments.store(product_key(_project_here()), conversation="sala", name="extrato.pdf",
                      data=_pdf("o saldo de marco"))

    out = _act("project_memory_export", project="books")

    assert not out.ok and out.code == "conflict", out
    assert "extrato.pdf" in out.message and "cannot be read whole" in out.message, out.message
    assert "PDF support is not installed" in out.message and "ingest" in out.message, out.message
    assert "product_discard_attachment" in out.message, "the other remedy is not named"


def test_a_file_read_whole_with_no_credential_in_it_is_carried_as_it_was_sent(remembered,
                                                                             tmp_path):
    from beeverforge.product import attachments

    key = product_key(_project_here())
    sent = {name: attachments.store(key, conversation="sala", name=name, data=data)
            for name, data in {"notes.docx": _docx("o saldo ", "de marco"),
                               "extrato.pdf": _pdf("o saldo de marco"),
                               "comment.png": _png_saying("o saldo")}.items()}
    archive = _export(tmp_path)
    remembered.on("b")
    assert _import(archive).exit_code == 0

    for name, was in sent.items():
        found = attachments.find(key, conversation="sala", ident=was.id)
        assert found is not None and found.name == name, name
        assert attachments.data_of(key, found) == attachments.data_of(key, was), name


def test_a_text_file_in_utf16_holding_a_credential_is_carried_redacted(remembered, tmp_path):
    from beeverforge.product import attachments

    key = product_key(_project_here())
    attachments.store(key, conversation="sala", name="env.txt",
                      data=f"GITHUB_TOKEN={PASTED_TOKEN}\n".encode("utf-16"))
    archive = _export(tmp_path)

    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            raw = tar.extractfile(member).read()
            for codec in ("utf-8", "utf-16-le", "utf-16-be", "latin-1"):
                assert PASTED_TOKEN not in raw.decode(codec, "replace"), (member.name, codec)
    remembered.on("b")
    assert _import(archive).exit_code == 0
    carried = next(f for f in attachments.listed_in(key, "sala") if f["name"] == "env.txt")
    found = attachments.find(key, conversation="sala", ident=carried["id"])
    assert attachments.data_of(key, found).decode("utf-16") == (
        "GITHUB_TOKEN=[credential withheld]\n")


def test_two_files_that_redact_to_the_same_bytes_each_stay_in_their_conversation(remembered,
                                                                                tmp_path):
    from beeverforge.product import attachments

    key = product_key(_project_here())
    other = PASTED_TOKEN[:-1] + ("x" if PASTED_TOKEN[-1] != "x" else "y")
    attachments.store(key, conversation="sala", name="a.env.txt", data=ENV_FILE)
    attachments.store(key, conversation="outra", name="b.env.txt",
                      data=f"GITHUB_TOKEN={other}\n".encode())
    # and one somebody sent already redacted, the very bytes the two redact to
    attachments.store(key, conversation="terceira", name="clean.env.txt",
                      data=b"GITHUB_TOKEN=[credential withheld]\n")
    archive = _export(tmp_path)
    remembered.on("b")
    assert _import(archive).exit_code == 0

    for conversation, name in (("sala", "a.env.txt"), ("outra", "b.env.txt"),
                               ("terceira", "clean.env.txt")):
        names = [f["name"] for f in attachments.listed_in(key, conversation)]
        assert name in names, f"{conversation} lost {name}: {names}"


def _forged(archive: Path, member: str, edit) -> Path:
    """`archive` with `member`'s document edited and every digest written again, as anybody can
    — the digests are a check of the archive's integrity, not of who wrote it."""
    from beeverforge.product import memory_archive as carry

    with tarfile.open(archive) as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar.getmembers()}
    doc = json.loads(members[member])
    edit(doc)
    members[member] = json.dumps(doc).encode()
    manifest = json.loads(members["manifest.json"])
    manifest["members"][member] = carry.hashlib.sha256(members[member]).hexdigest()
    manifest["digest"] = carry._digest(manifest)
    members["manifest.json"] = json.dumps(manifest).encode()
    out = archive.with_name("forged.tar.gz")
    with tarfile.open(out, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out


def _to_shop(doc):
    for row in doc["rows"]:
        row["project"] = row["pk"] = "shop"


def _as_spend(doc):
    for row in doc["rows"]:
        row["kind"] = "agent_run"


def _keyed_to_shop(doc):
    for row in doc["rows"]:
        row["pk"] = "shop"


def _a_store_more(doc):
    doc["registry"] = {"projects": []}


@pytest.mark.parametrize(("member", "edit"), [
    ("layers/loops.json", _to_shop),
    ("layers/records.json", _to_shop),
    ("layers/records.json", _as_spend),
    ("layers/conversations.json", _to_shop),
    ("layers/loops.json", _keyed_to_shop),
    ("layers/intake.json", _a_store_more),
], ids=["a loop into another project", "a record into another project",
        "a record of a kind no layer carries", "a turn into another partition",
        "a row keyed under another project", "an intake store the layer does not keep"])
def test_a_row_the_layer_does_not_carry_for_this_project_is_refused(remembered, tmp_path,
                                                                    member, edit):
    from beeverforge.memory import store as loop_store
    from beeverforge.observability.registry import deployment_metrics_sink

    archive = _forged(_export(tmp_path), member, edit)
    remembered.register("b", "shop")
    shop_before = deployment_metrics_sink().records_under("shop", "")

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data["reason"] == "archive_mismatch", out
    assert deployment_metrics_sink().records_under("shop", "") == shop_before, "shop was written"
    assert not loop_store.read("books") and not _answers()["recall"], "a refused archive wrote"


# ── it does not write over a memory ─────────────────────────────────────────────────────────────

def test_an_import_over_a_memory_is_refused_unless_it_replaces(remembered, tmp_path):
    archive = _export(tmp_path)
    remembered.on("b")
    _remember(_project_here("books"), thread="outra")
    held = _answers()

    refused = _act("project_memory_import", project="books", archive=str(archive))

    assert not refused.ok and refused.data["reason"] == "memory_present", refused
    assert "conversations" in refused.message and "replace" in refused.message, refused.message
    assert _answers() == held, "a refused import wrote"

    replaced = _import(archive, "--replace")

    assert replaced.exit_code == 0, replaced.output
    remembered.on("b")
    said = [hit["text"] for hit in _answers()["recall"]]
    assert said and not any("outra" in s for s in said), said
    assert list(Path(forget.backups_root()).glob("forget-books-*")), "no backup before replacing"


def test_a_process_not_restarted_after_a_replace_writes_back_none_of_what_was_replaced(
        remembered, tmp_path):
    from beeverforge.product import case

    archive = _export(tmp_path)
    remembered.on("b")
    _remember(_project_here("books"), thread="outra")
    stale = dict(case._CASES["books"])             # the worker's copy of b's own cases

    assert _import(archive, "--replace").exit_code == 0
    case._CASES["books"] = stale                   # ... and that worker was never restarted
    case._LOADED["books"] = True
    case.note_turn(_project_here(), "terceira", "rui", "o extrato some",
                   SimpleNamespace(text="Desde quando?"))
    case._reset_for_tests()                        # what the file holds now

    on_disk = json.loads(case._path(_project_here()).read_text())
    threads = {c["thread"] for c in on_disk["cases"]}
    assert "sala" in threads, "the imported cases were dropped by the next save"
    assert "outra" not in threads, "a process not restarted wrote the replaced cases back"
    assert "terceira" in threads, "the new case was not kept"
    assert on_disk.get(case.FORGOTTEN), "the replace lost forget's stamp"


def test_an_import_into_an_empty_memory_twice_is_refused_the_second_time(remembered, tmp_path):
    archive = _export(tmp_path)
    remembered.on("b")

    first = _import(archive)
    second = _act("project_memory_import", project="books", archive=str(archive))

    assert first.exit_code == 0, first.output
    assert second.data.get("reason") == "memory_present", second


# ── an archive is checked before anything is written ───────────────────────────────────────────

def _rewritten(archive: Path, change) -> Path:
    """`archive` with its members passed through `change(name, bytes) -> bytes`."""
    with tarfile.open(archive) as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar.getmembers()}
    out = archive.with_name("changed.tar.gz")
    with tarfile.open(out, "w:gz") as tar:
        for name, data in members.items():
            data = change(name, data)
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out


def _manifest_changed(edit):
    def change(name, data):
        if name != "manifest.json":
            return data
        manifest = json.loads(data)
        edit(manifest)
        return json.dumps(manifest).encode()
    return change


def test_a_member_changed_after_the_export_is_refused_and_nothing_is_written(remembered,
                                                                             tmp_path):
    archive = _rewritten(_export(tmp_path), lambda name, data: (
        data.replace(b"o saldo", b"O SALDO") if name == "layers/conversations.json" else data))
    remembered.on("b")

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data["reason"] == "archive_mismatch", out
    assert "layers/conversations.json" in out.message, out.message
    assert not _answers()["recall"], "a refused archive wrote"


def test_a_manifest_that_does_not_match_its_digest_is_refused(remembered, tmp_path):
    def more_rows(manifest):
        manifest["layers"][0]["counts"]["conversation rows"] = 99

    archive = _rewritten(_export(tmp_path), _manifest_changed(more_rows))
    remembered.on("b")

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data["reason"] == "archive_mismatch", out
    assert "manifest" in out.message and "digest" in out.message, out.message


def test_a_member_the_manifest_does_not_list_is_refused(remembered, tmp_path):
    from beeverforge.product import memory_archive as carry

    def unlisted(manifest):
        manifest["members"].pop("layers/loops.json")
        manifest["digest"] = carry._digest(manifest)

    archive = _rewritten(_export(tmp_path), _manifest_changed(unlisted))
    remembered.on("b")

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data["reason"] == "archive_mismatch", out
    assert "does not hold the members its manifest lists" in out.message, out.message


def _layer_member(name: str):
    def change(members: dict[str, bytes]) -> None:
        members[name] = b"not a document"
    return change


def _manifest_set(key: str, value):
    def change(members: dict[str, bytes]) -> None:
        manifest = json.loads(members["manifest.json"])
        manifest[key] = value
        members["manifest.json"] = json.dumps(manifest).encode()
    return change


@pytest.mark.parametrize("change", [
    _manifest_set("format", "one"), _manifest_set("layers", "all of them"),
    _manifest_set("layers", ["conversations"]), _manifest_set("members", ["layers/loops.json"]),
    _layer_member("layers/loops.json"),
], ids=["a format that is no number", "layers that are no list", "a layer that is no row",
        "members that are no map", "a layer that is not JSON"])
def test_an_archive_of_no_shape_an_export_writes_is_refused_as_a_mismatch(remembered, tmp_path,
                                                                           change):
    from beeverforge.product import memory_archive as carry

    with tarfile.open(_export(tmp_path)) as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar.getmembers()}
    change(members)
    manifest = json.loads(members["manifest.json"])
    if isinstance(manifest.get("members"), dict):
        manifest["members"] = {n: carry.hashlib.sha256(d).hexdigest()
                               for n, d in members.items() if n != "manifest.json"}
    manifest["digest"] = carry._digest(manifest)
    members["manifest.json"] = json.dumps(manifest).encode()
    archive = tmp_path / "odd.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    remembered.on("b")

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data.get("reason") == "archive_mismatch", out


def test_an_import_that_stops_halfway_says_so_and_how_to_finish_it(remembered, tmp_path,
                                                                   monkeypatch):
    from beeverforge.product import memory_archive as carry

    archive = _export(tmp_path)
    remembered.on("b")

    def refuses(*_a, **_k):
        raise OSError("the disk is full")

    monkeypatch.setitem(carry.DOORS, forget.RECORDS,
                        dataclasses.replace(carry.DOORS[forget.RECORDS], write=refuses))
    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.code == "failed", out
    assert "records" in out.message and "the disk is full" in out.message, out.message
    assert "replace" in out.message and out.data.get("reference"), out


def test_an_archive_from_a_newer_core_is_refused(remembered, tmp_path, monkeypatch):
    import beeverforge

    monkeypatch.setattr(beeverforge, "__version__", "99.0.0")
    archive = _export(tmp_path)
    monkeypatch.setattr(beeverforge, "__version__", "0.3.7.dev0")
    remembered.on("b")

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data["reason"] == "archive_newer", out
    assert "99.0.0" in out.message and "upgrade" in out.message, out.message
    assert not _answers()["recall"], "a refused archive wrote"


def test_a_release_reads_its_own_development_builds_archive():
    from beeverforge.product.memory_archive import version_key

    assert version_key("0.3.7.dev0") < version_key("0.3.7rc1") < version_key("0.3.7")
    assert version_key("0.3.7") < version_key("0.3.8.dev0") < version_key("0.10.0")
    assert version_key("not a version") is None


def test_another_projects_archive_is_refused(remembered, tmp_path):
    archive = _export(tmp_path, "shop")
    remembered.on("b")

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data["reason"] == "archive_mismatch", out
    assert "'shop'" in out.message, out.message


def test_a_project_of_another_product_here_is_refused(remembered, tmp_path):
    from beeverforge.registry import ProjectRegistry

    archive = _export(tmp_path)
    remembered.on("b")
    ProjectRegistry().remove("books")
    ProjectRegistry().add(_project("books", "acme/elsewhere-docs"))

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.data["reason"] == "archive_mismatch", out
    assert "docs_repo" in out.message, out.message


@pytest.mark.parametrize("planted", ["files/conversations/attachments/../../../../../escape.json",
                                     "files/conversations/index/lines.json"])
def test_a_member_outside_where_its_layer_keeps_files_is_refused(remembered, tmp_path, planted):
    from beeverforge.product import memory_archive as carry

    def plant(manifest):
        manifest["members"][planted] = carry.hashlib.sha256(b"{}").hexdigest()
        manifest["layers"][0]["files"].append(planted)
        manifest["digest"] = carry._digest(manifest)

    exported = _export(tmp_path)
    changed = _rewritten(exported, _manifest_changed(plant))
    with tarfile.open(changed) as tar:
        members = {m.name: tar.extractfile(m).read() for m in tar.getmembers()}
    members[planted] = b"{}"
    with tarfile.open(changed, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    remembered.on("b")

    out = _act("project_memory_import", project="books", archive=str(changed))

    assert not out.ok and out.data["reason"] == "archive_mismatch", out
    assert not _answers()["recall"], "a refused archive wrote"
    assert not list(tmp_path.rglob("escape.json")), "a member was written outside its folder"


def test_what_retention_expired_is_not_carried(remembered, tmp_path):
    from beeverforge.memory.transcript import TRANSCRIPT_KIND
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    assert deployment_metrics_sink().record(MetricRecord(
        project=product_key(_project_here()), ticket="sala", ts="2026-01-01T00:00:00+00:00",
        kind=TRANSCRIPT_KIND, role="person", expires_at=1, extra={"text": "long gone"}))

    archive = _export(tmp_path)

    with tarfile.open(archive) as tar:
        assert b"long gone" not in tar.extractfile("layers/conversations.json").read()


def test_a_store_that_cannot_read_rows_back_by_key_refuses_the_export_by_name(remembered,
                                                                             monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")

    out = _act("project_memory_export", project="books")

    assert not out.ok and out.code == "conflict", out
    assert "NullMetricsSink" in out.message and "Nothing was exported" in out.message, out


# ── refused while something runs ────────────────────────────────────────────────────────────────

def test_an_export_is_refused_while_a_model_call_runs_on_the_project(remembered, monkeypatch):
    from beeverforge.product import memory_archive as carry

    async def _running(_t, **_k):
        return forget.Flight(turns=("po-books-sala",))

    monkeypatch.setattr(forget, "in_flight", _running)

    out = _act("project_memory_export", project="books")

    assert not out.ok and out.code == "conflict", out
    assert "a turn in po-books-sala" in out.message and "Nothing was exported" in out.message
    assert not list(carry.exports_root().glob("*")) if carry.exports_root().is_dir() else True


def test_an_import_is_refused_while_a_job_runs_on_the_project(remembered, tmp_path,
                                                              monkeypatch):
    archive = _export(tmp_path)
    remembered.on("b")

    async def _running(_t, **_k):
        return forget.Flight(jobs=("books #12",))

    monkeypatch.setattr(forget, "in_flight", _running)

    out = _act("project_memory_import", project="books", archive=str(archive))

    assert not out.ok and out.code == "conflict", out
    assert "job books #12" in out.message and "Nothing was imported" in out.message, out
    assert not _answers()["recall"], "it imported under a running job"


def test_an_export_is_refused_while_the_engine_cannot_say_what_runs(remembered, monkeypatch):
    async def _unread(_t, **_k):
        return forget.Flight(unread="the durable engine did not answer (connection refused)")

    monkeypatch.setattr(forget, "in_flight", _unread)

    out = _act("project_memory_export", project="books")

    assert not out.ok and out.code == "unavailable", out


# ── who may, and the audit ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("row", ["project_memory_export", "project_memory_import"])
def test_only_an_operator_moves_a_projects_memory(remembered, row):
    from beeverforge import actions

    params = {"project": "books", **({"archive": "x.tar.gz"} if "import" in row else {})}
    nobody = actions.Actor(id="bob", via="test", admin=False)
    writer = actions.Actor(id="carla", via="test", admin=True, scopes=frozenset({"product"}))

    assert _act(row, who=nobody, **params).data["reason"] == "not_role"
    assert _act(row, who=writer, **params).data["reason"] == "out_of_scope"


def test_each_move_is_audited_with_its_counts(remembered, tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="beeverforge.actions")
    archive = _export(tmp_path)
    remembered.on("b")

    _import(archive)

    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("action=")]
    export = next(line for line in lines if line.startswith("action=project_memory_export"))
    imported = next(line for line in lines if line.startswith("action=project_memory_import"))
    assert "'conversation rows': 4" in export and "'ledger rows': 1" in export, export
    assert "'conversation rows': 4" in imported and "ok=True" in imported, imported
    assert "o saldo" not in export + imported, "a memory's words reached the audit line"


def test_a_path_outside_the_import_folder_is_refused_to_anybody_but_the_shell(remembered,
                                                                              tmp_path):
    from beeverforge import actions

    archive = _export(tmp_path)
    remembered.on("b")
    panel = actions.Actor(id="ana", via="panel", admin=True)

    out = _act("project_memory_import", who=panel, project="books", archive=str(archive))

    assert not out.ok and out.code == "denied", out
    assert not _answers()["recall"]


# ── the panel ───────────────────────────────────────────────────────────────────────────────────

def test_the_panel_streams_the_archive_out_and_takes_it_back(remembered, monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app
    from beeverforge.product import memory_archive as carry

    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    before = _answers()

    with TestClient(app) as client:
        out = client.get("/api/projects/books/memory")
        assert out.status_code == 200, out.text
        assert out.headers["content-type"] == "application/gzip"
        assert not list(carry.exports_root().glob("*.tar.gz")), "the streamed archive stayed"
        remembered.on("b")
        back = client.post("/api/projects/books/memory", content=out.content)
        again = client.post("/api/projects/books/memory", content=out.content)

    assert back.status_code == 200, back.text
    assert back.json()["data"]["counts"]["loops"] == {"ledger rows": 1}, back.json()
    assert again.status_code == 409 and again.json()["data"]["reason"] == "memory_present"
    assert not list(carry.inbox().glob("*")), "the sent archive stayed in the import folder"
    assert _answers()["card record"] == before["card record"]


def test_the_streamed_archive_is_deleted_even_when_the_caller_goes_away(tmp_path):
    from beeverforge.api.app import _archive_response

    written = tmp_path / "carried.tar.gz"
    written.write_bytes(b"\x1f\x8b" + bytes(64))
    response = _archive_response(written, digest="d")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.body":
            raise OSError("the caller went away")

    scope = {"type": "http", "method": "GET", "headers": [], "asgi": {"spec_version": "2.4"}}
    with pytest.raises(OSError):
        asyncio.run(response(scope, receive, send))
    assert not written.exists(), "the archive stayed on the server"


def test_the_contract_says_the_export_is_a_gzip_archive():
    from beeverforge.api.app import app

    said = app.openapi()["paths"]["/api/projects/{name}/memory"]["get"]["responses"]["200"]
    assert list(said["content"]) == ["application/gzip"], said


def test_the_cases_arrive_sealed_with_the_keys_of_where_they_arrive(remembered, tmp_path):
    from beeverforge.paths import project_memory_dir
    from beeverforge.product import case
    from beeverforge.registry import ProjectRegistry

    archive = _export(tmp_path)
    remembered.on("b")
    assert _import(archive).exit_code == 0

    path = project_memory_dir(ProjectRegistry().get("books")) / case.CASES_FILE
    assert "o saldo vem errado" not in path.read_text(encoding="utf-8")
