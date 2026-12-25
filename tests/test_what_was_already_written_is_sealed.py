"""An installation that wrote readable is sealed by one command (ADR-0070, delivery 5).

The stores are the real ones: a sqlite file, the product's folder, the index, the keys folder."""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from beeverforge.cli import app
from beeverforge.memory import messages, recall, sealed, thread, transcript
from beeverforge.paths import journal_stem, project_memory_dir
from beeverforge.product import attachments, case, seal_written, sessions, staging
from beeverforge.product.index import retrieval
from beeverforge.product.index.search import Query
from beeverforge.product.index.store import Index
from beeverforge.product.index.sync import sync
from beeverforge.product.key import product_key
from beeverforge.roles import at_rest, desk, news, places, waiting
from tests.index_bed import ConceptEmbedder
from tests.test_what_a_person_says_rests_sealed import ANA, PHRASE, _on_disk, _said, books  # noqa: F401

WORD = "pumpernickel"
ROOM = "books"
OTHER = "the rhubarb deal is signed"
FILE = f"{PHRASE}, page two".encode()


@pytest.fixture(autouse=True)
def _alone(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("BEEVERFORGE_OPEN_DIR", "disk")
    case._reset_for_tests()
    staging._PENDING.clear()


def _written_before(project, monkeypatch) -> dict:
    """Everything as an installation left it before it sealed."""
    key = product_key(project)
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    _said(project, ANA, PHRASE, actor="ana", attachments=[{"id": "a", "name": f"{PHRASE}.pdf"}])
    _said(project, ROOM, f"in the room: {PHRASE}", actor="bruno")
    _said(project, ANA, OTHER, role="agent", performed=[{"act": "file", "said": PHRASE}])
    assert thread.write(project, ANA, thread.Cut(summary=PHRASE, notes=f"- {PHRASE}",
                                                 through="2026-01-01T00:00:00+00:00", turns=2))
    sent = attachments.store(key, conversation=ANA, name=f"{WORD}.txt", data=FILE)
    proposal = staging.key_for(ANA, "ana")
    staging.remember(proposal, {"kind": "fact", "term": "merger", "text": PHRASE}, lang="en",
                     project=project, person="ana")
    staging._PENDING.clear()
    memory = project_memory_dir(project)
    draft = waiting.put(project, person="ana", conversation=ANA, message="m1",
                        draft={"title": PHRASE}, heard={"texts": [[1, PHRASE, False]]})
    number = desk.Shelf(places.shelf(project), project).propose(
        by="ana", conversation=ANA, turn="m1", title=PHRASE, must_be_true=[PHRASE])
    assert messages.hold(project.name, PHRASE, token="card-question:c1", channel=ANA,
                         payload=json.dumps({"request": PHRASE}))
    recall.refresh(project.name, memory, partition=transcript.partition(project))
    sync(Index(key), said=retrieval.said_of(project), embedder=ConceptEmbedder())
    retrieval.run(project, Query(text=PHRASE, own=ANA), by=retrieval.ENGINE, conversation=ANA)
    case.note_turn(project, ANA, "ana", PHRASE, SimpleNamespace(text=f"is it {PHRASE}?"))
    home = places.home(project, ANA)
    (home / ".claude" / "projects").mkdir(parents=True)
    (home / ".claude" / "projects" / "s.jsonl").write_text(json.dumps({"said": PHRASE}) + "\n")
    (home / "session.json").write_text(json.dumps({"session": "s", "note": PHRASE}))
    (home / "turns").mkdir()
    desk._append(home / "turns" / "m1.jsonl", {"call": "1", "text": PHRASE})
    desk._append(home / "filed.jsonl", {"turn": "m1", "name": PHRASE})
    news.keep_untold(project, ANA, "e1", PHRASE)
    ground = places._ground_root(project, None) / journal_stem(ANA)
    (ground / "found").mkdir(parents=True)
    (ground / "found" / "attached-1.md").write_text(PHRASE)
    monkeypatch.delenv(sealed.SWITCH_ENV)
    case._reset_for_tests()
    return {"key": key, "draft": draft["id"], "number": number, "file": sent.id, "proposal": proposal, "home": home}


def _counts(project) -> dict:
    return seal_written.walk(project.name).counts[product_key(project)]


def _state(tmp_path) -> dict:
    return {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*")
            if p.is_file() and p.suffix not in (".lock", ".db", ".sqlite")
            and not p.name.endswith(("-wal", "-shm"))}


def _run(*args: str, started: bool = True):
    if started and "--apply" in args:
        sealed.say_at_start(logging.getLogger("the worker"))    # as every start of it does
    return CliRunner().invoke(app, ["seal", *args])


def _numbers(output: str) -> dict[str, list[int]]:
    """Each place's line of the output, as its numbers."""
    return {found[1]: [int(n) for n in re.findall(r"\d+", found[2])]
            for found in re.finditer(r"^  ([a-z ]+): (.*)$", output, re.M)}


def test_without_the_flag_it_counts_and_changes_nothing(books, tmp_path, monkeypatch):  # noqa: F811
    _written_before(books, monkeypatch)
    before = _state(tmp_path)

    ran = _run()
    counts = _counts(books)

    assert ran.exit_code == 0, ran.output
    assert {place: (t.readable, t.sealed) for place, t in counts.items()} == {
        "record lines": (3, 0), "conversation summaries": (1, 0), "waiting proposals": (1, 0),
        "drafts kept for a yes": (1, 0), "proposal terms": (1, 0), "card questions held": (1, 0),
        "files sent": (1, 0), "session homes": (1, 0), "files laid beside a session": (1, 0),
        "search index lines": (3, 0), "searches recorded": (1, 0), "recall index files": (1, 0),
        "intake cases": (1, 0)}
    assert _state(tmp_path) == before
    assert not sealed.keys_dir().exists()
    assert _counts(books)["record lines"].readable == 3


def test_after_it_runs_no_file_holds_the_words_and_the_readers_return_them(books, tmp_path,  # noqa: F811
                                                                           monkeypatch):
    was = _written_before(books, monkeypatch)
    assert _on_disk(tmp_path, WORD)

    ran = _run("--apply")

    assert ran.exit_code == 0, ran.output
    said = _numbers(ran.output)
    assert said["record lines"] == [3, 0, 0, 3]
    assert [numbers[2] for numbers in said.values()] == [0] * len(said)
    assert _on_disk(tmp_path, WORD) == []
    assert _on_disk(tmp_path, "rhubarb") == []
    assert sum(t.readable for t in _counts(books).values()) == 0
    assert [t.text for t in transcript.of_conversation(books, ANA)] == [PHRASE, OTHER]
    turns = transcript.of_conversation(books, ANA)
    assert turns[0].attachments[0]["name"] == f"{PHRASE}.pdf"
    assert turns[1].performed[0]["said"] == PHRASE
    assert [t.text for t in transcript.of_conversation(books, ROOM)] == [f"in the room: {PHRASE}"]
    assert thread.read(books, ANA).summary == PHRASE
    found = attachments.find(was["key"], conversation=ANA, ident=was["file"])
    assert found.name == f"{WORD}.txt" and attachments.data_of(was["key"], found) == FILE
    assert staging.pending_for(was["proposal"], project=books)["text"] == PHRASE
    assert case.open_cases(books, ANA)[0].facts == [PHRASE]
    assert waiting.get(books, was["draft"])["draft"] == {"title": PHRASE}
    assert waiting.get(books, was["draft"])["heard"]["texts"][0][1] == PHRASE
    kept = desk.Shelf(places.shelf(books), books).proposals()[was["number"]]
    assert (kept["title"], kept["must_be_true"]) == (PHRASE, [PHRASE])
    [(question, _closed)] = [h for h in messages.held(books.name)
                             if h[0].token == "card-question:c1"]
    assert question.text == PHRASE and json.loads(question.payload) == {"request": PHRASE}
    home = was["home"]
    packed = at_rest._plain(books, ANA, home / at_rest.PACK)
    assert PHRASE.encode() in packed.extractfile(".claude/projects/s.jsonl").read()
    sealing = (books, ANA)
    assert desk._rows(home / "turns" / "m1.jsonl", sealing=sealing)[0]["text"] == PHRASE
    assert desk._rows(home / "filed.jsonl", sealing=sealing)[0]["name"] == PHRASE
    assert PHRASE in news.untold(books, ANA)


def test_a_deleted_private_conversation_leaves_nothing_that_opens(books, tmp_path, monkeypatch):  # noqa: F811
    was = _written_before(books, monkeypatch)
    assert _run("--apply").exit_code == 0
    pack = (was["home"] / at_rest.PACK).read_bytes()
    copy = attachments._sealed_dir(was["key"], ANA) / was["file"]
    sent = copy.read_bytes()

    sessions.delete(books, conversation=ANA)

    for data, place in ((pack, "session"), (sent, f"file/{was['file']}")):
        with pytest.raises(sealed.Unopenable):
            sealed.unseal_bytes(books, ANA, data, place=place)
    assert all(PHRASE not in m.text + m.payload for m in messages.read(books.name))
    assert _on_disk(tmp_path, "rhubarb") == []


def test_a_second_run_changes_nothing(books, tmp_path, monkeypatch):  # noqa: F811
    _written_before(books, monkeypatch)
    assert _run("--apply").exit_code == 0
    before, counts = _state(tmp_path), _counts(books)

    again = _run("--apply")

    assert again.exit_code == 0, again.output
    assert [(n[0], n[2]) for n in _numbers(again.output).values()] == [(0, 0)] * len(seal_written.PLACES)
    assert _state(tmp_path) == before and _counts(books) == counts


def test_what_cannot_be_sealed_stays_readable_is_named_and_the_next_run_finishes(
        books, tmp_path, monkeypatch):  # noqa: F811
    was = _written_before(books, monkeypatch)

    def refuses(*args, **kwargs):
        raise OSError("no room left")

    with monkeypatch.context() as broken:
        broken.setattr(attachments, "_keep_sealed", refuses)
        broken.setattr(at_rest, "_write_pack", refuses)
        ran = _run("--apply")

    assert ran.exit_code == 1
    assert was["file"][:16] in ran.output
    left = _counts(books)
    assert (left["files sent"].readable, left["session homes"].readable) == (1, 1)
    assert left["record lines"].readable == 0
    assert (attachments._root(was["key"]) / "blobs" / was["file"]).read_bytes() == FILE
    assert (was["home"] / ".claude" / "projects" / "s.jsonl").is_file()

    assert _run("--apply").exit_code == 0
    assert _on_disk(tmp_path, WORD) == []


def test_a_copy_that_does_not_read_back_leaves_the_file_it_copies(books, monkeypatch):  # noqa: F811
    was = _written_before(books, monkeypatch)
    keep = attachments._keep_sealed

    def cut_short(key, **kwargs):
        keep(key, **{**kwargs, "data": kwargs["data"][:3]})

    monkeypatch.setattr(attachments, "_keep_sealed", cut_short)

    assert _run("--apply").exit_code == 1
    assert (attachments._root(was["key"]) / "blobs" / was["file"]).read_bytes() == FILE


def test_a_home_a_turn_is_answering_in_is_left_to_it(books, monkeypatch):  # noqa: F811
    was = _written_before(books, monkeypatch)
    held, over = threading.Event(), threading.Event()

    def a_turn() -> None:
        with places.lock_of(was["home"] / "turn.lock").held(timeout=10):
            held.set()
            over.wait(60)

    turn = threading.Thread(target=a_turn)
    turn.start()
    try:
        assert held.wait(10)
        ran = _run("--apply")
    finally:
        over.set()
        turn.join(60)

    assert ran.exit_code == 1
    assert (was["home"] / "session.json").is_file()


@pytest.mark.parametrize("why", ["switched off", "no key"])
def test_it_refuses_before_touching_anything(books, tmp_path, monkeypatch, why):  # noqa: F811
    _written_before(books, monkeypatch)
    before, rows = _state(tmp_path), _counts(books)
    if why == "switched off":
        monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    else:
        monkeypatch.setenv(sealed.SECRET_NAME, "short")

    ran = _run("--apply", started=False)

    assert ran.exit_code == 1, ran.output
    assert _state(tmp_path) == before and _counts(books) == rows


def test_the_factorys_own_questions_are_left_as_they_are(books, tmp_path):  # noqa: F811
    assert messages.ask("books", PHRASE, token="tl:run:4|0123456789ab", approve="Yes",
                        reject="No", channel="books", payload="not a staged entry")
    assert messages.ask("books", PHRASE, token="t|1", approve="Yes", reject="No", channel="books",
                        payload=json.dumps({"kind": "fact"}))

    assert _run("--apply").exit_code == 0

    assert [q.text for q in messages.pending("books")] == [PHRASE, PHRASE]


@pytest.mark.parametrize("store", ["rewrites in place", "only records"])
def test_a_row_deleted_while_it_was_being_sealed_is_not_brought_back(books, monkeypatch, store):  # noqa: F811
    _written_before(books, monkeypatch)
    if store == "only records":
        monkeypatch.delattr(type(seal_written._sink()), "rewrite_extra")
    again = transcript._sealed_extra

    def deleted_meanwhile(extra, scope, conversation):
        made = again(extra, scope, conversation)
        if conversation == ROOM:
            transcript.erase(books, thread=ROOM)
        return made

    monkeypatch.setattr(transcript, "_sealed_extra", deleted_meanwhile)
    ran = _run("--apply")

    assert ran.exit_code == 1 and "deleted while it was being sealed" in ran.output
    assert transcript.of_conversation(books, ROOM) == []
    assert not sealed._key_path(product_key(books), ROOM).exists()
    assert [t.text for t in transcript.of_conversation(books, ANA)] == [PHRASE, OTHER]


def test_a_session_a_dead_worker_left_open_is_counted_and_packed(books, tmp_path, monkeypatch):  # noqa: F811
    _written_before(books, monkeypatch)
    assert _run("--apply").exit_code == 0
    home = places.home(books, ANA)
    box, _taken = at_rest._open(books, ANA, home, True)
    (box / home.name / "late.txt").write_text(WORD)
    assert at_rest._readable(home) == []

    assert _counts(books)["session homes"].readable == 1
    ran = _run("--apply")

    assert ran.exit_code == 0, ran.output
    assert not box.exists() and _on_disk(tmp_path, WORD) == []
    assert at_rest._plain(books, ANA, home / at_rest.PACK).extractfile(
        "late.txt").read() == WORD.encode()


def test_the_files_sent_keep_their_order(books, monkeypatch):  # noqa: F811
    was = _written_before(books, monkeypatch)
    key, root = was["key"], attachments._root(was["key"])
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    sent = [attachments.store(key, conversation=ANA, name=f"{n}.txt", data=f"file {n}".encode()).id
            for n in range(6)]
    # one of them was sent in the room too: each claim is sealed on its own
    assert attachments.store(key, conversation=ROOM, name="3.txt", data=b"file 3").id == sent[3]
    monkeypatch.delenv(sealed.SWITCH_ENV)
    for at, ident in enumerate(sent):
        os.utime(root / f"{ident}.json", (1000 + at, 1000 + at))

    assert _run("--apply").exit_code == 0

    listed = [f["id"] for f in attachments.listed_in(key, ANA) if f["id"] in sent]
    assert listed == sent[::-1]
    for conversation in (ANA, ROOM):
        copy = attachments._sealed_dir(key, conversation) / f"{sent[3]}.json"
        assert copy.stat().st_mtime == 1003


@pytest.mark.parametrize("schema", ["2", "1"])
def test_counting_leaves_an_index_of_another_schema_as_it_is(books, monkeypatch, schema):  # noqa: F811
    was = _written_before(books, monkeypatch)
    path = Index(was["key"]).path
    with sqlite3.connect(path) as con:
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (schema,))
    con.close()

    assert _counts(books)["search index lines"].readable == 3

    with sqlite3.connect(path) as con:
        assert con.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone() == (schema,)
    con.close()


def test_what_failed_is_said_without_what_a_person_wrote(books, monkeypatch):  # noqa: F811
    _written_before(books, monkeypatch)
    path = case._path(books)
    held = json.loads(path.read_text())
    held["cases"][0]["facts"] = {WORD: PHRASE}
    path.write_text(json.dumps(held))

    ran = _run()

    assert ran.exit_code == 1 and "intake cases" in ran.output
    assert WORD not in ran.output and "ValidationError" in ran.output


def test_a_line_of_a_proposal_a_crash_cut_is_counted_and_goes(books, tmp_path, monkeypatch):  # noqa: F811
    was = _written_before(books, monkeypatch)
    rows = places.shelf(books) / "proposals.jsonl"
    rows.write_text('{"proposal": 7, "title": "' + PHRASE + "\n" + rows.read_text())

    assert _counts(books)["proposal terms"].readable == 2
    ran = _run("--apply")

    assert ran.exit_code == 0, ran.output
    assert _on_disk(tmp_path, WORD) == []
    assert desk.Shelf(places.shelf(books), books).proposals()[was["number"]]["title"] == PHRASE


def test_naming_a_project_leaves_the_other_product_as_it_is(books, monkeypatch):  # noqa: F811
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    other = Project(name="films", repo_path="/work/films", language="en",
                    tracker=ProviderRef(kind="local", repo="films", options={}),
                    product=ProductConfig(docs_repo="acme/films-docs", admins=["ana"]))
    ProjectRegistry().add(other)
    _written_before(books, monkeypatch)
    monkeypatch.setenv(sealed.SWITCH_ENV, "off")
    _said(other, "films", PHRASE, actor="ana")
    monkeypatch.delenv(sealed.SWITCH_ENV)

    ran = _run("books", "--apply")

    assert ran.exit_code == 0, ran.output
    assert product_key(other) not in ran.output
    assert _counts(other)["record lines"].readable == 1
    assert _counts(books)["record lines"].readable == 0


def test_the_run_shows_the_key_it_seals_with(books, monkeypatch):  # noqa: F811
    _written_before(books, monkeypatch)

    ran = _run("--apply")

    now, first = sealed.state(), ran.output.splitlines()[0]
    assert now.folder_id and f"key id {now.key_id}, keys folder id {now.folder_id}" in first


@pytest.mark.parametrize("key", ["the factory's own", "a named one", "another command's"])
def test_it_refuses_beside_a_keys_folder_the_worker_never_used(books, tmp_path, monkeypatch, key):  # noqa: F811
    _written_before(books, monkeypatch)
    if key == "a named one":
        monkeypatch.setenv(sealed.SECRET_NAME, "an operator's own secret, long enough")
    if key == "another command's":
        sealed.derived(b"what a command sends to the engine")
    before, rows = _state(tmp_path), _counts(books)

    ran = _run("--apply", started=False)

    assert ran.exit_code == 1 and "was never used" in ran.output
    assert _state(tmp_path) == before and _counts(books) == rows


def test_a_keys_folder_that_cannot_be_written_is_said_in_a_sentence(books, monkeypatch):  # noqa: F811
    _written_before(books, monkeypatch)
    sealed.say_at_start(logging.getLogger("the worker"))

    def denied(*_a, **_kw):
        raise PermissionError(13, "Permission denied", "/keys/installation.id")

    monkeypatch.setattr(sealed, "derived", denied)

    ran = _run("--apply", started=False)

    assert ran.exit_code == 1 and "could not be read or written (Permission denied)" in ran.output
