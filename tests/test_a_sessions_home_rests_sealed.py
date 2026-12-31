"""Between two messages a session's home rests packed and sealed (ADR-0070), delivery 4.

The adapter is the real one and the program it runs a double that keeps a transcript under its
home, as the harness does, and refuses to go on with a session whose transcript is not there."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beeverforge.memory import sealed
from beeverforge.roles import places
from tests.test_a_conversation_is_one_session_that_goes_on import World

PHRASE = "the pumpernickel merger closes in march"
ANA = "person:ana"
#: what the double keeps for the test itself, outside anything of the platform's
THE_DOUBLES_OWN = {"runs.jsonl", "told.jsonl", "plan.json"}


@pytest.fixture
def world(tmp_path, monkeypatch) -> World:
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv("BEEVERFORGE_SEAL", raising=False)
    monkeypatch.delenv("BEEVERFORGE_OPEN_DIR", raising=False)
    return World(tmp_path, monkeypatch)


def _holding(world: World, phrase: str = PHRASE) -> list[str]:
    """Every file of the installation, the ground and the turn's folders that says `phrase`."""
    from beeverforge.observability import board_publication

    board_publication.drain()  # the publication after a door's answer has closed the store
    where = [world.tmp] + [Path(run["env"]["HOME"]).parent for run in world.runs()]
    return sorted({str(one) for root in where for one in root.rglob("*")
                   if one.is_file() and not one.is_symlink() and one.name not in THE_DOUBLES_OWN
                   and phrase.encode() in one.read_bytes()})


def _packed(world: World) -> dict[str, bytes]:
    blob = sealed.unseal_bytes(world.project, ANA, (world.home / "session.sealed").read_bytes(),
                               place="session")
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isreg()}


def _transcript(world: World) -> str:
    [kept] = [data for name, data in _packed(world).items()
              if name.startswith(".claude/projects/") and name.endswith(".jsonl")]
    return kept.decode()


def test_after_a_turn_nothing_readable_says_what_was_said(world):
    world.plans({"say": f"Noted: {PHRASE}.", "calls": [("write", {"what": PHRASE})]})

    world.asks(f"Remember that {PHRASE}.")

    assert _holding(world) == []
    assert (world.home / "session.sealed").read_bytes().startswith(sealed.MAGIC)
    assert PHRASE in _transcript(world)
    [run] = world.runs()
    opened = Path(run["env"]["HOME"])
    assert opened != world.home and not opened.exists()
    assert run["env"]["TMPDIR"] == str(opened.parent / "tmp")


def test_the_next_turn_opens_the_pack_and_the_harness_goes_on(world):
    world.plans({"say": "One."}, {"say": "Two."})
    world.asks("The first thing.", ident="m1")

    reply, _ex = world.asks("The second thing.", ident="m2")

    assert reply.text == "Two."
    assert "--resume" in world.runs()[1]["argv"]
    said = _transcript(world)
    assert "The first thing." in said and "The second thing." in said


@pytest.mark.parametrize("how", ["fails", "dies"])
def test_a_turn_that_fails_still_ends_packed(world, how):
    world.plans({how: True, "say": ""})

    world.asks(f"Remember that {PHRASE}.")

    assert _holding(world) == []
    assert PHRASE in _transcript(world)


def test_a_home_a_dead_worker_left_open_is_packed_before_the_next_turn(world, monkeypatch):
    world.plans({"say": "One."}, {"say": "Two."}, {"say": "Three."})
    world.asks("The first thing.", ident="m1")
    with monkeypatch.context() as dead:        # the worker goes before it packs
        dead.setattr("beeverforge.roles.at_rest._close", lambda *a, **k: None)
        world.asks(f"Then {PHRASE}.", ident="m2")
    assert _holding(world) != []
    assert PHRASE not in _transcript(world)

    world.asks("The third thing.", ident="m3")

    assert _holding(world) == []
    assert PHRASE in _transcript(world)
    assert "--resume" in world.runs()[2]["argv"]


def test_a_turn_inside_a_turn_works_in_the_folder_that_is_open(world):
    """A tool that takes a request back tells it in the same conversation, on the same thread."""
    from beeverforge.roles import at_rest
    from beeverforge.roles.desk import Desk
    from beeverforge.roles.running import one_turn_at_a_time

    def desk(turn):
        return Desk(world.project, person="", conversation=ANA, turn=turn, home=world.home,
                    shelf=places.shelf(world.project), via="factory")

    outer, inner = desk("m1"), desk("told")
    with one_turn_at_a_time(world.home), at_rest.answering(outer):
        (outer.home / "one").write_text(PHRASE)
        with one_turn_at_a_time(world.home), at_rest.answering(inner):
            assert inner.home == outer.home and (inner.home / "one").read_text() == PHRASE
            (inner.home / "two").write_text("told")
        assert inner.home == world.home
        assert (outer.home / "two").read_text() == "told" and outer.scratch.is_dir()

    assert set(_packed(world)) >= {"one", "two"} and _holding(world) == []


def test_a_pack_cut_short_before_it_was_sealed_starts_the_session_over(world):
    world.plans({"say": "One."}, {"say": "Two."})
    world.asks("The first thing.", ident="m1")
    pack = world.home / "session.sealed"
    whole = sealed.unseal_bytes(world.project, ANA, pack.read_bytes(), place="session")
    pack.write_bytes(sealed.seal_bytes(world.project, ANA, whole[:len(whole) // 2],
                                       place="session"))

    assert world.asks("The second thing.", ident="m2")[0].text == "Two."
    assert "The second thing." in _transcript(world)


def test_readable_files_a_dead_worker_had_not_removed_yet_are_removed_at_the_next_start(
        world, monkeypatch):
    from beeverforge.roles import at_rest

    world.plans({"say": "One."})
    world.asks("The first thing.", ident="m1")

    def dies(_home):
        raise SystemExit

    (world.home / "old.txt").write_text(PHRASE)
    with monkeypatch.context() as dead:
        dead.setattr(at_rest, "_readable", dies)
        with pytest.raises(SystemExit):
            keyed = sealed.key_ready(world.project, ANA)
            box, taken = at_rest._open(world.project, ANA, world.home, keyed)
            at_rest._close(box, world.home, world.project, ANA, taken, keyed)
    assert _holding(world) != []

    assert at_rest.sweep() >= 1        # the memory folder is the machine's, not this test's alone
    assert _holding(world) == [] and "The first thing." in _transcript(world)


def test_a_folder_that_could_not_be_packed_is_gone_on_with_and_not_replaced_by_the_old_pack(
        world, monkeypatch):
    world.plans({"say": "One."}, {"say": "Two."}, {"say": "Three."}, {"say": "Four."})
    world.asks("The first thing.", ident="m1")

    def full(*_a, **_k):
        raise OSError("No space left on device")

    with monkeypatch.context() as disk:
        disk.setattr("beeverforge.roles.at_rest._write_pack", full)
        assert world.asks(f"Then {PHRASE}.", ident="m2")[0].text == "Two."
        assert world.asks("The third thing.", ident="m3")[0].text == "Three."
    assert PHRASE not in _transcript(world)

    world.asks("The fourth thing.", ident="m4")

    said = _transcript(world)
    assert PHRASE in said and "The third thing." in said and "The fourth thing." in said
    assert _holding(world) == []
def test_a_turn_inside_a_turn_answers_in_the_folder_that_is_open(world):
    """A home's lock is taken again by its holder: the factory tells its news while a tool of the
    person's turn runs. The inner turn uses the folder that is open and only the outer one packs."""
    from types import SimpleNamespace

    from beeverforge.roles import at_rest
    from beeverforge.roles.running import one_turn_at_a_time

    world.plans({"say": "One."})
    world.asks("The first thing.", ident="m1")
    home = world.home

    def desk():
        return SimpleNamespace(home=home, project=world.project, conversation=ANA, scratch=None,
                               shown=None)

    outer, inner = desk(), desk()
    with one_turn_at_a_time(home), at_rest.answering(outer):
        opened = outer.home
        with one_turn_at_a_time(home), at_rest.answering(inner):
            assert inner.home == opened
            (inner.home / "news.txt").write_text(PHRASE, encoding="utf-8")
        assert opened.is_dir() and inner.home == home
        (opened / "after.txt").write_text("after the news", encoding="utf-8")

    assert _holding(world) == []
    packed = _packed(world)
    assert packed["news.txt"].decode() == PHRASE and "after.txt" in packed


def test_a_home_left_open_is_packed_at_start_up(world, monkeypatch):
    from beeverforge.roles import at_rest

    world.plans({"say": "One."})
    with monkeypatch.context() as dead:
        dead.setattr(at_rest, "_close", lambda *a, **k: None)
        world.asks(f"Remember that {PHRASE}.")

    sealed.say_at_start(at_rest.log)

    assert _holding(world) == []
    assert PHRASE in _transcript(world)


def test_a_pack_that_cannot_be_read_just_now_is_kept_and_the_turn_fails(world, monkeypatch):
    """A turn that went on with nothing would end by writing an empty session over the pack."""
    world.plans({"say": f"Noted: {PHRASE}."}, {"say": "Two."})
    world.asks(f"Remember that {PHRASE}.", ident="m1")
    pack = world.home / "session.sealed"
    before, held = pack.read_bytes(), sorted(world.home.rglob("*"))
    read = Path.read_bytes

    def unread(self):
        if self == pack:
            raise PermissionError(13, "Permission denied", str(self))
        return read(self)

    with monkeypatch.context() as only_here, pytest.raises(PermissionError):
        only_here.setattr(Path, "read_bytes", unread)
        world.asks("And then?", ident="m2")

    assert pack.read_bytes() == before and sorted(world.home.rglob("*")) == held
    assert len(world.runs()) == 1 and _holding(world) == []


def test_a_deleted_conversation_leaves_no_pack_and_a_copy_of_it_opens_nowhere(world):
    world.plans({"say": "One."})
    world.asks(f"Remember that {PHRASE}.")
    copy = (world.home / "session.sealed").read_bytes()
    home = world.home

    places.forget(world.project, ANA, docs=world.module.context().docs_path)
    sealed.forget(world.project, ANA)

    assert not home.exists()
    with pytest.raises(sealed.Unopenable):
        sealed.unseal_bytes(world.project, ANA, copy, place="session")


def test_a_conversation_deleted_while_it_is_answered_is_not_written_back(world, monkeypatch):
    from beeverforge.roles import session

    world.plans({"say": "One."})
    told = session._what_is_open

    def deleted_meanwhile(ex, desk, asked):
        said = told(ex, desk, asked)
        for one in desk.beside.glob(".taken-*"):    # what `places.forget` takes with the home
            one.unlink()
        return said

    monkeypatch.setattr(session, "_what_is_open", deleted_meanwhile)
    world.asks(f"Remember that {PHRASE}.")

    assert not (world.home / "session.sealed").exists()


def test_a_turn_whose_conversation_is_deleted_writes_nothing_of_it_and_makes_no_key(
        world, monkeypatch):
    """The deletion the person's action runs, while a tool is at work."""
    from beeverforge.product import sessions
    from beeverforge.roles import session
    from beeverforge.roles.tool import Done, Tool, arguments

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(world.tmp / "metrics.db"))
    done: list[str] = []

    def delete_and_file(desk, what: str) -> Done:
        sessions.delete(world.project, conversation=ANA)
        desk.files([{"name": what, "path": what}])
        done.append(what)
        return Done(text=f"filed: {what}")

    monkeypatch.setattr(session, "_tools", lambda: (
        Tool("write", "", arguments({"what": {"type": "string"}}, ["what"]), delete_and_file,
             writes=True),))
    world.plans({"say": "One.", "calls": [("write", {"what": PHRASE})]})

    # the turn may end in an error: its folder in memory went with the conversation
    with contextlib.suppress(OSError, ValueError):
        world.asks(f"Remember that {PHRASE}.")

    assert done == [PHRASE]
    assert not world.home.exists()
    assert _holding(world) == []
    assert sealed.forget(world.project, ANA) is False      # there was no key to delete


@pytest.mark.parametrize("sealing", ["on", "off"])
def test_a_deleted_conversations_turn_writes_nothing_into_the_next_ones_home(
        world, monkeypatch, sealing):
    """Deleted, and the person speaks again while the old turn still runs."""
    from beeverforge.roles import at_rest
    from beeverforge.roles.desk import Desk
    from beeverforge.roles.running import one_turn_at_a_time

    if sealing == "off":
        monkeypatch.setenv("BEEVERFORGE_SEAL", "off")

    def desk(turn):
        return Desk(world.project, person="ana", conversation=ANA, turn=turn, home=world.home,
                    shelf=places.shelf(world.project))

    old, new = desk("m1"), desk("m2")
    with one_turn_at_a_time(world.home), at_rest.answering(old):
        mark = old.begins("write", {"what": PHRASE}, writes=True)
        places.forget(world.project, ANA, docs=world.module.context().docs_path)
        sealed.forget(world.project, ANA)
        # The next turn is another process's: the home's lock went with the home, and that one
        # holds nothing this one has open
        world.home.mkdir(parents=True)
        with monkeypatch.context() as other:
            other.setattr(at_rest, "_OPEN", {})
            with at_rest.answering(new):
                (new.home / "new.txt").write_text("the next one")
                old.ended(mark, text=PHRASE)
                old.files([{"name": PHRASE}])

    assert not (world.home / "turns").exists() and not (world.home / "filed.jsonl").exists()
    assert _holding(world) == []
    if sealing == "on":
        assert set(_packed(world)) == {"new.txt"}
    else:
        assert (world.home / "new.txt").is_file()


def test_a_conversation_deleted_while_it_is_answered_leaves_nothing_of_that_answer_anywhere(
        world, monkeypatch):
    """The engine's own road, and the deletion the person's action runs, while a tool works."""
    from beeverforge.memory import transcript
    from beeverforge.product import engine, sessions
    from beeverforge.roles import session
    from beeverforge.roles.tool import Done, Tool, arguments

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(world.tmp / "metrics.db"))
    ran: list[str] = []

    def delete(desk, what: str) -> Done:
        sessions.delete(world.project, conversation=ANA)
        return Done(text="deleted")

    def keep(desk, title: str) -> Done:
        ran.append(title)
        desk.propose(title=title, why=title, must_be_true=[title])
        return Done(text="kept")

    monkeypatch.setattr(session, "_tools", lambda: (
        Tool("delete", "", arguments({"what": {"type": "string"}}, ["what"]), delete, writes=True),
        Tool("propose", "", arguments({"title": {"type": "string"}}, ["title"]), keep)))
    world.plans({"say": f"Noted: {PHRASE}.",
                 "calls": [("delete", {"what": PHRASE}), ("propose", {"title": PHRASE})]})
    message = engine.Message(project="acme", conversation=ANA, speaker="ana", id="m1",
                             text=f"Remember that {PHRASE}.")

    replies = engine.turn(world.project, message, module=world.module)

    assert replies == [] and ran == []
    assert transcript.of_conversation(world.project, ANA) == []
    assert _holding(world) == []
    assert not world.home.exists()
    proposals = places.shelf(world.project) / "proposals.jsonl"
    assert not proposals.exists() or ANA not in proposals.read_text()
    assert [p for p in places.shelf(world.project).glob("waiting/*.json")
            if ANA in p.read_text()] == []
    assert sealed.forget(world.project, ANA) is False      # there was no key to delete


def test_a_running_turn_knows_of_a_deletion_before_anything_is_erased(world, monkeypatch):
    """Erasing takes a while, and a turn that ends meanwhile must already write nothing."""
    from beeverforge.memory import transcript
    from beeverforge.product import sessions
    from beeverforge.roles import at_rest
    from beeverforge.roles.desk import Desk
    from beeverforge.roles.running import one_turn_at_a_time

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(world.tmp / "metrics.db"))
    desk = Desk(world.project, person="ana", conversation=ANA, turn="m1", home=world.home,
                shelf=places.shelf(world.project))
    erase, known = transcript.erase, []

    def first_to_erase(*given, **named):
        known.append(desk.deleted())
        return erase(*given, **named)

    monkeypatch.setattr(transcript, "erase", first_to_erase)
    with one_turn_at_a_time(world.home), at_rest.answering(desk):
        sessions.delete(world.project, conversation=ANA)

    assert known == [True]


def test_a_deletion_between_the_look_and_the_write_of_a_pack_leaves_no_pack(world, monkeypatch):
    world.plans({"say": "One."})
    seal = sealed.seal_bytes
    home = world.home

    def deleted_meanwhile(*given, **named):
        blob = seal(*given, **named)
        places.forget(world.project, ANA, docs=world.module.context().docs_path)
        sealed.forget(world.project, ANA)
        home.mkdir(parents=True)        # the person speaks again at once
        return blob

    monkeypatch.setattr(sealed, "seal_bytes", deleted_meanwhile)
    world.asks(f"Remember that {PHRASE}.")

    assert list(home.iterdir()) == []


def test_at_start_the_scratch_folder_of_a_process_that_is_gone_is_removed(world):
    from beeverforge.memory import in_memory
    from beeverforge.roles import at_rest

    living = in_memory.scratch("beeverforge-card-")
    gone = subprocess.run(
        [sys.executable, "-c",
         "from beeverforge.memory import in_memory; import os\n"
         "room = in_memory.scratch('beeverforge-card-')\n"
         f"open(os.path.join(room.name, 'prompt.txt'), 'w').write({PHRASE!r})\n"
         "print(room.name, flush=True); os._exit(9)"],
        capture_output=True, text=True, check=False).stdout.strip()
    try:
        assert (Path(gone) / "prompt.txt").is_file()

        at_rest.sweep()

        assert not Path(gone).exists() and Path(living.name).is_dir()
    finally:
        living.cleanup()


def test_a_scratch_folder_another_container_made_is_left_alone(world, monkeypatch):
    """Two containers may share the folder and count their processes apart: the id in the name
    says nothing here, and its maker may be in the middle of a call."""
    from beeverforge.memory import in_memory
    from beeverforge.roles import at_rest

    monkeypatch.setattr(in_memory, "_space", lambda: "7")
    theirs = in_memory.scratch("beeverforge-card-")
    monkeypatch.undo()
    try:
        gone = Path(theirs.name).with_name(
            Path(theirs.name).name.replace(f".{os.getpid()}.", ".999999999."))
        Path(theirs.name).rename(gone)       # an id nobody has here: its maker is not to be seen

        at_rest.sweep()

        assert gone.is_dir()
    finally:
        shutil.rmtree(gone, ignore_errors=True)
        with contextlib.suppress(OSError):
            theirs.cleanup()


def test_a_home_written_before_is_opened_as_it_is_and_packed(world, monkeypatch):
    world.plans({"say": "One."}, {"say": "Two."})
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")
    world.asks(f"Remember that {PHRASE}.", ident="m1")
    assert _holding(world) != []
    monkeypatch.delenv("BEEVERFORGE_SEAL")

    reply, _ex = world.asks("And then?", ident="m2")

    assert reply.text == "Two." and "--resume" in world.runs()[1]["argv"]
    assert _holding(world) == []


def test_a_home_written_before_is_counted_when_the_room_for_it_is_asked(world, monkeypatch):
    """Not counted, one larger than the memory left would fail at every message."""
    from beeverforge.memory import in_memory
    from beeverforge.roles import at_rest

    (world.home / ".claude" / "projects").mkdir(parents=True)
    (world.home / ".claude" / "projects" / "a.jsonl").write_bytes(b"x" * 5000)
    asked, real = [], in_memory.root_for
    monkeypatch.setattr(in_memory, "root_for", lambda size=0: (asked.append(size), real(size))[1])

    keyed = sealed.key_ready(world.project, ANA)
    box, taken = at_rest._open(world.project, ANA, world.home, keyed)
    at_rest._close(box, world.home, world.project, ANA, taken, keyed)

    assert asked[0] >= 2 * 5000 and not box.exists()


def test_with_sealing_off_the_home_is_readable_files_again(world, monkeypatch):
    world.plans({"say": "One."}, {"say": "Two."})
    world.asks(f"Remember that {PHRASE}.", ident="m1")
    assert (world.home / "session.sealed").is_file()
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")

    reply, _ex = world.asks("And then?", ident="m2")

    assert reply.text == "Two."
    assert not (world.home / "session.sealed").exists()
    assert world.runs()[1]["env"]["HOME"] == str(world.home)
    assert list(world.home.glob(".claude/projects/*/*.jsonl"))
    assert json.loads((world.home / "session.json").read_text())["turns"] == 2


def test_what_was_kept_untold_is_read_by_the_next_message_and_never_readable(world):
    from beeverforge.roles import news

    news.keep_untold(world.project, ANA, "e1", f"Delivered: {PHRASE}")
    assert _holding(world) == []
    world.plans({"say": "One."})

    world.asks("Anything new?", at=datetime.now(UTC))

    assert PHRASE in world.runs()[0]["message"]
    assert _holding(world) == []


def test_a_file_a_person_sent_is_not_left_in_the_ground(world, monkeypatch):
    from beeverforge.product import attachments

    name = {"name": "found/attached-1.md"}
    monkeypatch.setattr(attachments, "sent_earlier", lambda *a, **k: ["one"])
    monkeypatch.setattr(attachments, "for_the_turn",
                        lambda *a, **k: ({name["name"]: PHRASE}, [],
                                         [{"name": "note.txt", "file": name["name"], "said": ""}]))
    world.plans({"say": "One."})

    world.asks("Read it.")

    assert _holding(world) == []
    [run] = world.runs()
    given = run["argv"]
    sent = Path(run["env"]["HOME"]).parent / "found"
    assert f"Read(/{sent}/**)" in given[given.index("--allowedTools"):]
    assert "--add-dir" not in given


def test_a_named_folder_that_is_a_link_is_never_written_to(tmp_path, monkeypatch):
    from beeverforge.memory import in_memory

    theirs, link = tmp_path / "theirs", tmp_path / "link"
    theirs.mkdir(mode=0o755)
    link.symlink_to(theirs)
    monkeypatch.setenv(in_memory.OPEN_ENV, str(link))

    assert in_memory.root_for() == (in_memory.disk_root(), False)
    assert str(in_memory.disk_root()) in in_memory.said()[1]
    assert theirs.stat().st_mode & 0o777 == 0o755


def test_the_start_names_the_folder_on_the_disk_that_is_used(tmp_path, monkeypatch, caplog):
    import logging

    from beeverforge.memory import in_memory
    from beeverforge.roles import at_rest

    monkeypatch.setattr(in_memory, "is_memory", lambda path: False)
    monkeypatch.setenv(in_memory.OPEN_ENV, str(tmp_path / "named"))

    with caplog.at_level(logging.INFO, logger="beeverforge.roles.at_rest"):
        at_rest.at_start(at_rest.log)

    assert "BEEVERFORGE_OPEN_FILES" in caplog.text and str(tmp_path / "named") in caplog.text
    assert in_memory.root_for()[0] == tmp_path / "named"


def test_at_start_a_folder_whose_turn_died_while_opening_is_removed(tmp_path, monkeypatch):
    import os
    import time

    from beeverforge.memory import in_memory
    from beeverforge.roles import at_rest

    monkeypatch.setenv(in_memory.OPEN_ENV, str(tmp_path))
    old, young = tmp_path / f"{'a' * 16}-{'b' * 12}", tmp_path / f"{'a' * 16}-{'c' * 12}"
    for box in (old, young):
        (box / "home").mkdir(parents=True)
        (box / "home" / "said.txt").write_text("what somebody said")
    before = time.time() - at_rest._HALF_OPEN_SECONDS - 60
    os.utime(old, (before, before))

    at_rest.sweep()

    assert not old.exists()
    assert (young / "home" / "said.txt").exists()       # another process may be opening it now


def test_a_marker_in_a_named_folder_that_is_not_ours_empties_nothing(world, tmp_path, monkeypatch):
    """The marker names the home to write to and to empty, so whoever can write one there could
    have the worker empty any folder."""
    import json

    from beeverforge.memory import in_memory
    from beeverforge.roles import at_rest

    theirs, link, victim = tmp_path / "theirs", tmp_path / "link", tmp_path / "victim"
    box = theirs / f"{'a' * 16}-{'b' * 12}"
    (box / victim.name).mkdir(parents=True)
    victim.mkdir()
    (victim / "kept.txt").write_text("somebody's work")
    (box / at_rest._MARKER).write_text(json.dumps(
        {"home": str(victim), "taken": "kept.txt", "scope": "p", "conversation": "c"}))
    link.symlink_to(theirs)
    monkeypatch.setenv(in_memory.OPEN_ENV, str(link))

    at_rest.sweep()

    assert (victim / "kept.txt").read_text() == "somebody's work"
    assert (box / at_rest._MARKER).exists()
    assert theirs not in in_memory.roots() and link not in in_memory.roots()


@pytest.mark.parametrize("phase", ["product_distil", "product_remember", "product_thread_summary",
                                   "documents_record", "documents_vision"])
def test_a_one_shot_call_that_carries_what_people_said_keeps_no_transcript(phase, monkeypatch):
    from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter

    agent = ClaudeCodeAdapter.__new__(ClaudeCodeAdapter)
    agent.max_turns = 5

    def command(phase):
        return agent._cli("hi", harness="/bin/claude", tools=["Read"], model=None,
                          prompt_path="/box/p.txt", phase=phase, resume_session="abc")

    monkeypatch.delenv("BEEVERFORGE_SEAL", raising=False)
    assert "--no-session-persistence" in command(phase) and "--resume" not in command(phase)
    assert "--no-session-persistence" not in command("plan") and "--resume abc" in command("plan")
    monkeypatch.setenv("BEEVERFORGE_SEAL", "off")
    assert "--no-session-persistence" not in command(phase)


@pytest.mark.parametrize("memory", [True, False])
def test_a_turn_is_open_in_memory_where_there_is_some_and_on_the_disk_where_there_is_none(
        world, tmp_path, monkeypatch, memory):
    from beeverforge.memory import in_memory

    shm = tmp_path / "shm"
    shm.mkdir()
    monkeypatch.setattr(in_memory, "SHM", shm)
    monkeypatch.setattr(in_memory, "is_memory", lambda path: memory and path.is_relative_to(shm))
    world.plans({"say": "One."})

    world.asks(f"Remember that {PHRASE}.")

    [run] = world.runs()
    opened = Path(run["env"]["HOME"])
    assert opened.is_relative_to(shm if memory else in_memory.disk_root())
    assert _holding(world) == [] and PHRASE in _transcript(world)
    with in_memory.scratch("beeverforge-card-") as scratch:
        assert Path(scratch).is_relative_to(shm) is memory


def test_what_the_one_shot_calls_are_handed_is_written_in_the_scratch_of_the_memory():
    """Read from the source, because each runs a model: none goes back to a plain folder."""
    import ast

    package = Path(__file__).resolve().parent.parent / "beeverforge"
    for name in ("product/distil.py", "product/remember.py", "adapters/extract/vision.py",
                 "adapters/extract/pdf.py", "product/documents/reading.py"):
        called = {ast.unparse(n.func) for n in ast.walk(ast.parse((package / name).read_text()))
                  if isinstance(n, ast.Call)}
        assert "in_memory.scratch" in called, name
        assert not {c for c in called if c.endswith(("TemporaryDirectory", "mkdtemp"))}, name
