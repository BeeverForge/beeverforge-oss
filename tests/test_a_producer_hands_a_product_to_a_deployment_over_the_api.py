"""A producer on another machine hands a product to a deployment over the API (#263): it reads what
the deployment accepts, checks an archive with nothing kept, submits it into one product's import
inbox, and reads where the submission stands. Nothing lands on submit, the archive is hostile
input, and the producer's credential reaches those four verbs only.

Exercised over the real HTTP app, against the import's own deployment: one product whose context is
a real git repository.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import io
import json
import stat
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.contracts import handoff as limits
from beeverforge.identity import oidc
from beeverforge.observability import audit
from beeverforge.product import handoff_door, importing
from tests.test_requirements_are_imported_under_the_corpus_rules import (  # noqa: F401
    NAME,
    _commits,
    _file,
    _requirement,
    _seeded,
    deployment,
)
from tests.test_sso_is_a_row_the_core_ships import Issuer, provider

PRODUCER = {"authorization": "Bearer intake-token"}
ANA = {"authorization": "Bearer ana-token"}
MANIFEST = (f"schema: {limits.SCHEMA}\nproducer: Studio\nproduced_at: 2026-10-14\n"
            "requester: Ana\nlanguage: en\norigin: the studio\n")


def _files() -> dict[str, str]:
    return {".beeverforge/handoff.yaml": MANIFEST,
            _file(1, "Totals"): _requirement(1, "Totals"),
            "design/flow.md": "# The flow\n"}


def _zip(files: dict[str, str | bytes] | None = None, *, extra=(), deflate=False) -> bytes:
    held = io.BytesIO()
    how = zipfile.ZIP_DEFLATED if deflate else zipfile.ZIP_STORED
    with zipfile.ZipFile(held, "w", how) as archive:
        for name, data in (_files() if files is None else files).items():
            info = zipfile.ZipInfo(name)  # a fixed date: the same files are the same bytes
            info.compress_type = how
            archive.writestr(info, data)
        for info, data in extra:
            archive.writestr(info, data)
    return held.getvalue()


def _special(name: str, kind: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    info.external_attr = (kind | 0o777) << 16
    return info


@pytest.fixture
def door(deployment, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PRODUCER_TOKENS", "intake-token:intake:Intake")
    _seeded(deployment)
    from beeverforge.api.app import app

    deployment.client = TestClient(app)
    deployment.inbox = importing.inbox(deployment.project)
    return deployment


def _submit(door, data: bytes, project: str = NAME, headers=PRODUCER):
    return door.client.post(f"/api/product/{project}/handoff", headers=headers, content=data)


def _check(door, data: bytes, headers=PRODUCER):
    return door.client.post("/api/product/handoff/check", headers=headers, content=data)


def _act(door, row: str, headers=PRODUCER, **params):
    return door.client.post(f"/api/act/{row}", headers=headers, json={"params": params})


def _status(door, reference: str, project: str = NAME):
    return _act(door, "product_handoff_status", project=project, reference=reference)


def _kept(door) -> list[str]:
    """Every file under the product's inbox and the upload folder."""
    found = []
    for root in (door.inbox, handoff_door.uploads()):
        if root.exists():
            found += [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    return sorted(found)


def _import(door, source: str, **params):
    return _act(door, "product_import", headers=ANA, project=NAME, source=source, **params)


# ── discover ─────────────────────────────────────────────────────────────────────────────────────

def test_discover_answers_the_contracts_versions_and_limits_with_no_product_named(door):
    said = _act(door, "product_handoff_discover")

    assert said.status_code == 200, said.text
    data = said.json()["data"]
    assert data["schema"] == limits.SCHEMA and limits.SCHEMA in data["schemas"]
    assert data["limits"]["MAX_TOTAL_BYTES"] == limits.MAX_TOTAL_BYTES
    assert data["limits"]["MAX_ARCHIVE_BYTES"] == limits.MAX_ARCHIVE_BYTES
    assert data["archives"] == [".zip"]
    assert "product_start" in data["before_code"] and "administrator" in data["before_code"]


# ── check ────────────────────────────────────────────────────────────────────────────────────────

def test_a_check_answers_the_verdict_and_keeps_nothing(door):
    taken = _check(door, _zip())
    refused = _check(door, _zip({"requirements/0001-x.md": "x"}))
    unreadable = _check(door, b"not a zip")

    assert taken.json()["data"]["verdict"] == "take", taken.text
    assert refused.json()["data"]["verdict"] == "refuse"
    assert "handoff.yaml" in refused.json()["data"]["findings"][0]
    assert unreadable.json()["data"]["verdict"] == "unreadable", unreadable.text
    assert _kept(door) == []
    assert not list(handoff_door.uploads().iterdir())


def test_a_check_that_fails_halfway_leaves_no_temporary_file(door, monkeypatch):
    def broken(archive, into, **_kw):
        (into / "half").write_text("x")
        raise OSError("disk full")

    monkeypatch.setattr(handoff_door, "examine", broken)

    said = _check(door, _zip())

    assert said.status_code == 500, said.text
    assert not list(handoff_door.uploads().iterdir())


def test_a_folder_that_contradicts_itself_is_refused_by_the_check_as_by_the_import(door):
    files = _files() | {_file(1, "Other"): _requirement(1, "Other")}

    said = _check(door, _zip(files)).json()["data"]

    assert said["verdict"] == "refuse" and said["findings"], said


# ── submit, status, and landing ──────────────────────────────────────────────────────────────────

def test_a_submission_waits_for_a_person_and_lands_only_on_their_yes(door):
    said = _submit(door, _zip())

    assert said.status_code == 200, said.text
    ref = said.json()["data"]["reference"]
    assert said.json()["data"]["state"] == "waiting"
    assert (door.inbox / ref / ".beeverforge" / "handoff.yaml").is_file()
    assert _commits(door.bare) == 1, "a submission landed something"
    assert _status(door, ref).json()["data"]["state"] == "waiting"

    shown = _import(door, ref)
    assert shown.json()["data"]["written"] is False and _commits(door.bare) == 1
    assert _status(door, ref).json()["data"]["state"] == "waiting"
    landed = _import(door, ref, yes=True, token=shown.json()["data"]["token"])

    assert landed.status_code == 200, landed.text
    status = _status(door, ref).json()["data"]
    assert status["state"] == "landed" and status["import_id"], status
    assert status["import_id"] in _main(door, status["import_id"])
    assert not (door.inbox / ref).exists(), "a landed submission's folder stayed"
    assert (door.inbox / ".submissions" / f"{ref}.json").is_file()
    assert _submit(door, _zip()).json()["data"]["state"] == "landed"
    assert not (door.inbox / ref).exists()


def test_a_landed_submission_keeps_its_folder_until_the_room_has_been_told(door, monkeypatch):
    from beeverforge.product import events

    ref = _submit(door, _zip()).json()["data"]["reference"]
    shown = _import(door, ref).json()["data"]
    with monkeypatch.context() as unreached:
        unreached.setattr(events, "imported", lambda *_a, **_kw: False)
        assert _import(door, ref, yes=True, token=shown["token"]).status_code == 200
    assert _status(door, ref).json()["data"]["state"] == "landed"
    assert (door.inbox / ref).is_dir(), "the retry that tells the room has nothing to read"

    again = _import(door, ref, yes=True)

    assert again.status_code == 200, again.text
    assert not (door.inbox / ref).exists()


def _main(door, ident: str) -> str:
    from tests.test_requirements_are_imported_under_the_corpus_rules import _main as show

    return show(door.bare, f".beeverforge/imports/{ident}/record.json")


def test_the_same_archive_finds_the_same_submission(door):
    first = _submit(door, _zip()).json()["data"]
    again = _submit(door, _zip()).json()["data"]
    other = _submit(door, _zip(_files() | {"design/more.md": "more\n"})).json()["data"]

    assert again["reference"] == first["reference"] != other["reference"]
    assert sorted(p.name for p in door.inbox.iterdir() if p.name.startswith("sub-")) == sorted(
        {first["reference"], other["reference"]})


def test_a_producer_named_in_a_projects_roles_reaches_the_rows_that_name_no_project(door):
    from beeverforge.registry import ProjectRegistry

    registry = ProjectRegistry()
    project = registry.get(NAME)
    given = actions.Actor(id="studio@example.invalid", via="panel",
                          scopes=frozenset({actions.PRODUCT}))
    rows = [actions.CATALOG[f"product_handoff_{verb}"] for verb in ("discover", "check")]
    assert not any(actions.admit(row, by=given).allowed for row in rows)

    registry.remove(NAME)
    registry.add(project.model_copy(update={"roles": {"producer": [given.id]}}))

    assert all(actions.admit(row, by=given).allowed for row in rows)
    elsewhere = replace(given, projects=frozenset({"another"}))
    assert not any(actions.admit(row, by=elsewhere).allowed for row in rows)


def test_only_so_many_submissions_wait_at_once_and_one_that_waits_is_still_found(
        door, monkeypatch):
    monkeypatch.setattr(handoff_door, "MAX_WAITING", 1)
    first = _submit(door, _zip()).json()["data"]["reference"]
    other = _zip(_files() | {"design/more.md": "more\n"})
    refused = _submit(door, other)

    assert refused.status_code == 400 and "already wait for a person" in refused.json()["message"]
    assert refused.json()["data"]["reference"] == "", "a reference the status read cannot find"
    assert _submit(door, _zip()).json()["data"]["reference"] == first
    assert [p.name for p in door.inbox.iterdir() if p.name.startswith("sub-")] == [first]
    shown = _import(door, first).json()["data"]
    assert _import(door, first, yes=True, token=shown["token"]).status_code == 200
    assert _submit(door, other).json()["data"]["state"] == "waiting"


def test_only_the_latest_refused_submissions_are_remembered(door, monkeypatch):
    monkeypatch.setattr(handoff_door, "MAX_REFUSED", 2)
    waits = _submit(door, _zip()).json()["data"]["reference"]
    refused = [_submit(door, _zip({"notes.md": f"{n}\n"})).json()["data"] for n in range(4)]

    assert {one["state"] for one in refused} == {"refused"}
    kept = sorted(p.name for p in (door.inbox / ".submissions").glob("sub-*.json"))
    assert kept == sorted(f"{ref}.json" for ref in (
        waits, refused[2]["reference"], refused[3]["reference"]))
    assert sorted(p.name for p in (door.inbox / ".submissions").iterdir()) == kept, (
        "nothing outlives a record that was forgotten")


def test_two_submissions_at_once_are_one(door, tmp_path, monkeypatch):
    import threading

    together = threading.Barrier(2)
    examine = handoff_door.examine

    def both_unpacked(*args, **kwargs):
        found = examine(*args, **kwargs)
        together.wait(timeout=10)
        return found

    monkeypatch.setattr(handoff_door, "examine", both_unpacked)
    monkeypatch.setattr(handoff_door, "MAX_WAITING", 1)  # one submission is not two of them
    archive = tmp_path / "a.zip"
    archive.write_bytes(_zip())
    with ThreadPoolExecutor(2) as pool:
        records = list(pool.map(
            lambda _n: handoff_door.submit(door.project, archive), range(2)))

    assert [r["state"] for r in records] == ["waiting", "waiting"]
    assert records[0]["reference"] == records[1]["reference"]
    assert not list((door.inbox / ".staging").iterdir())


def test_submissions_unpacked_at_once_do_not_pass_the_waiting_limit(door, tmp_path, monkeypatch):
    import threading

    together = threading.Barrier(2)
    examine = handoff_door.examine

    def both_unpacked(*args, **kwargs):
        found = examine(*args, **kwargs)
        together.wait(timeout=10)  # both have passed the first count
        return found

    monkeypatch.setattr(handoff_door, "examine", both_unpacked)
    monkeypatch.setattr(handoff_door, "MAX_WAITING", 1)
    archives = []
    for n in range(2):
        archives.append(tmp_path / f"{n}.zip")
        archives[n].write_bytes(_zip(_files() | {"design/more.md": f"{n}\n"}))
    with ThreadPoolExecutor(2) as pool:
        records = list(pool.map(
            lambda one: handoff_door.submit(door.project, one), archives))

    assert sorted(r["state"] for r in records) == ["refused", "waiting"]
    assert len([p for p in door.inbox.iterdir() if p.name.startswith("sub-")]) == 1
    assert not list((door.inbox / ".staging").iterdir())


def test_a_refused_submission_is_followed_by_its_reference_with_the_sentence(door):
    said = _submit(door, _zip({"requirements/0001-x.md": "x"}))

    assert said.status_code == 400, said.text
    data = said.json()["data"]
    assert data["state"] == "refused" and "handoff.yaml" in data["sentence"]
    status = _status(door, data["reference"])
    assert status.status_code == 200
    assert status.json()["data"]["state"] == "refused"
    assert status.json()["data"]["sentence"] == data["sentence"]
    assert not (door.inbox / data["reference"]).exists()
    assert not list((door.inbox / ".staging").iterdir())


def test_an_import_of_what_the_product_already_holds_refuses_the_submission(door):
    files = {".beeverforge/handoff.yaml": MANIFEST,
             _file(1, "Login"): _requirement(1, "Login")}
    ref = _submit(door, _zip(files)).json()["data"]["reference"]

    _import(door, ref, yes=True)

    status = _status(door, ref).json()["data"]
    assert status["state"] == "refused" and status["sentence"], status


def test_a_landed_submission_is_never_written_over(door, tmp_path):
    path = door.inbox / ".submissions" / ("sub-" + "0" * 32 + ".json")
    handoff_door._write_record(path, {"state": "landed", "import_id": "x"})

    held = handoff_door._write_record(path, {"state": "waiting"})

    assert held["state"] == "landed" and json.loads(path.read_text())["state"] == "landed"


@pytest.mark.parametrize("reference", ["sub-" + "1" * 32, "../../registry", "round-two"])
def test_a_reference_nobody_submitted_is_not_found(door, reference):
    assert _status(door, reference).status_code == 404


def test_a_reference_is_never_a_path_to_a_record(door):
    ref = _submit(door, _zip()).json()["data"]["reference"]

    assert _status(door, f"../.submissions/{ref}").status_code == 404


def test_a_submission_is_followed_only_under_the_project_it_was_sent_to(door):
    ref = _submit(door, _zip()).json()["data"]["reference"]
    record = door.inbox / ".submissions" / f"{ref}.json"
    held = json.loads(record.read_text())
    record.write_text(json.dumps(held | {"project": "another-of-the-same-product"}))

    assert _status(door, ref).status_code == 404


def test_a_product_that_does_not_exist_yet_is_answered_with_who_starts_it(door):
    for said in (_submit(door, _zip(), project="newco"),
                 _status(door, "sub-" + "1" * 32, project="newco")):
        assert said.status_code == 404, said.text
        assert "product_start" in said.text and "administrator" in said.text
        assert NAME not in said.text, "the refusal listed the deployment's projects"
    started = _act(door, "product_start", project="newco", docs_repo="newco-context")
    assert started.status_code == 403
    assert not handoff_door.uploads().exists() or not list(handoff_door.uploads().iterdir())


def test_a_product_started_before_its_code_takes_a_submission(door):
    import asyncio

    admin = actions.Actor(id="root", via="cli", admin=True)
    started = asyncio.run(actions.perform("product_start", by=admin, project="newco",
                                          docs_repo="newco-context"))
    assert started.ok, started.message

    said = _submit(door, _zip(), project="newco")

    assert said.status_code == 200 and said.json()["data"]["state"] == "waiting", said.text
    assert (importing.inbox(_registered("newco")) / said.json()["data"]["reference"]).is_dir()


def _registered(name: str):
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get(name)


# ── the archive is hostile input ─────────────────────────────────────────────────────────────────

def _unpack(tmp_path: Path, data: bytes) -> Path:
    archive, into = tmp_path / "a.zip", tmp_path / "into"
    archive.write_bytes(data)
    into.mkdir()
    handoff_door.unpack(archive, into)
    return into


@pytest.mark.parametrize("name", ["/etc/passwd", "../escape", "a/../../escape", "C:/x",
                                  "a\\..\\..\\escape"])
def test_a_path_that_leaves_the_folder_is_never_written(tmp_path, name):
    with pytest.raises(handoff_door.Refused, match="relative path"):
        _unpack(tmp_path, _zip({name: "x"}))
    assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize("kind", [stat.S_IFLNK, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO])
def test_a_link_or_a_device_is_refused(tmp_path, kind):
    with pytest.raises(handoff_door.Refused, match="link or a device"):
        _unpack(tmp_path, _zip({}, extra=[(_special("a", kind), "/etc/passwd")]))


@pytest.mark.parametrize("names", [["a", "a"], ["Readme.md", "readme.md"], ["a", "a/b"],
                                   ["a/b", "a"], ["Dir/x", "dir/y"], ["é", "é"]])
def test_names_that_collide_are_refused(tmp_path, names):
    with pytest.warns(UserWarning) if len(set(names)) == 1 else _quiet():
        data = _zip({}, extra=[(zipfile.ZipInfo(name), "x") for name in names])
    with pytest.raises(handoff_door.Refused):
        _unpack(tmp_path, data)


def _quiet():
    import contextlib

    return contextlib.nullcontext()


@pytest.mark.parametrize(("limit", "value", "files", "said"), [
    ("MAX_FILE_BYTES", 10, {"a": "x" * 11}, "one file"),
    ("MAX_TOTAL_BYTES", 10, {"a": "x" * 6, "b": "x" * 6}, "together"),
    ("MAX_FILES", 1, {"a": "x", "b": "x"}, "more than 1 files"),
    ("MAX_FILES", 1, {"a/": "", "b/": "", "c/": ""}, "files and folders"),
    ("MAX_PATH_CHARS", 3, {"abcd": "x"}, "character limit"),
    ("MAX_DIRECTORY_BYTES", 10, {"a": "x"}, "directory"),
])
def test_unpacking_holds_each_bound_itself(tmp_path, monkeypatch, limit, value, files, said):
    monkeypatch.setattr(handoff_door, limit, value)
    with pytest.raises(handoff_door.Refused, match=said):
        _unpack(tmp_path, _zip(files, deflate=True))


def test_a_size_is_counted_as_it_is_written_and_not_read_from_the_header(tmp_path, monkeypatch):
    monkeypatch.setattr(handoff_door, "MAX_FILE_BYTES", 1 << 20)
    data = bytearray(_zip({"a": b"x" * (3 << 20)}, deflate=True))
    real = (3 << 20).to_bytes(4, "little")
    assert data.count(real) == 2
    data = data.replace(real, (1).to_bytes(4, "little"))

    with pytest.raises(handoff_door.Refused):
        _unpack(tmp_path, bytes(data))
    written = tmp_path / "into" / "a"
    assert not written.exists() or written.stat().st_size <= 1 << 20


def test_an_encrypted_file_is_refused(tmp_path):
    data = bytearray(_zip({"a": "x"}))
    for header, flags in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        data[data.index(header) + flags] |= 1

    with pytest.raises(handoff_door.Refused, match="encrypted"):
        _unpack(tmp_path, bytes(data))


def test_a_name_no_file_system_holds_is_refused_and_not_raised(tmp_path):
    with pytest.raises(handoff_door.Refused, match="longer than a file name"):
        _unpack(tmp_path, _zip({"a" * 280: "x"}))


def test_an_end_record_the_reader_rejects_is_unreadable(tmp_path, monkeypatch):
    def rejects(_handle):
        raise zipfile.BadZipFile("zip64 across disks")

    monkeypatch.setattr(zipfile, "_EndRecData", rejects)

    with pytest.raises(handoff_door.Refused) as refused:
        _unpack(tmp_path, b"x")
    assert refused.value.verdict == "unreadable"


def test_a_well_formed_archive_is_unpacked_as_it_is(tmp_path):
    into = _unpack(tmp_path, _zip({"d/": "", "d/a": "one", "b": "two"}))

    assert (into / "d" / "a").read_text() == "one" and (into / "b").read_text() == "two"


def test_an_archive_past_the_compressed_bound_is_not_kept(door, monkeypatch):
    monkeypatch.setattr(limits, "MAX_ARCHIVE_BYTES", 100)

    for said in (_submit(door, _zip()), _check(door, _zip())):
        assert said.status_code == 413, said.text
    assert _kept(door) == []


@pytest.mark.parametrize("row", ["product_handoff_submit", "product_handoff_check"])
def test_a_row_reads_only_an_upload_and_never_a_path(door, tmp_path, row):
    archive = tmp_path / "a.zip"
    archive.write_bytes(_zip())
    named = {"project": NAME} if row == "product_handoff_submit" else {}

    for path in (str(archive), "../a.zip"):
        said = _act(door, row, archive=path, **named)
        assert said.status_code == 400, said.text
    assert _kept(door) == []


# ── the producer's credential ────────────────────────────────────────────────────────────────────

FOUR = {"product_handoff_discover", "product_handoff_check", "product_handoff_submit",
        "product_handoff_status"}


def test_the_producer_role_holds_the_four_rows_and_no_other():
    from beeverforge.actions.catalog import CATALOG
    from beeverforge.policy import vocabulary

    assert {n for n, s in CATALOG.items() if s.role == vocabulary.PRODUCER} == FOUR
    assert {n for n, s in CATALOG.items()
            if vocabulary.satisfies(vocabulary.PRODUCER, s.role)} == FOUR
    for held in vocabulary.ROLES:
        if held != vocabulary.PRODUCER:
            assert not vocabulary.satisfies(held, vocabulary.PRODUCER), held


def test_a_mapped_producer_group_is_no_product_credential():
    mapped = {oidc.GROUPS_ENV: "intake=producer"}

    assert not oidc.product_group_is_mapped(mapped)
    assert oidc.product_group_is_mapped({oidc.GROUPS_ENV: "intake=producer,ba=product"})


@pytest.mark.parametrize("path", [
    f"/api/product/{NAME}/documents", f"/api/product/{NAME}/system",
    f"/api/product/{NAME}/search?q=a", f"/api/product/{NAME}/attachments",
    "/api/product/projects", f"/api/board/{NAME}", "/api/v1/may", "/api/projects",
    f"/api/preview/{NAME}/1", "/api/v1/version",
])
def test_a_producer_reads_nothing_else_of_the_deployment(door, path):
    said = door.client.get(path, headers=PRODUCER)

    assert said.status_code == 403, (path, said.text)


def test_a_producer_may_not_import_what_it_submitted(door):
    ref = _submit(door, _zip()).json()["data"]["reference"]

    for row, params in (("product_import", {"project": NAME, "source": ref, "yes": True}),
                        ("product_say", {"project": NAME, "text": "hi"})):
        assert _act(door, row, **params).status_code == 403
    by = actions.Actor(id="intake", via="panel", roles=frozenset({"producer"}))
    import asyncio

    out = asyncio.run(actions.perform("product_import", by=by, project=NAME, source=ref, yes=True))
    assert out.data["reason"] == "not_role" and _commits(door.bare) == 1


@pytest.mark.parametrize("credential", ["ana-token", "bia-token"])
def test_another_role_submits_nothing_and_its_upload_is_never_read(door, credential):
    read = []

    def body():
        read.append(True)
        yield _zip()

    said = door.client.post(f"/api/product/{NAME}/handoff", content=body(),
                            headers={"authorization": f"Bearer {credential}"})

    assert said.status_code == 403 and said.json()["data"]["role"] == "producer", said.text
    assert _kept(door) == []


def test_a_refused_upload_is_admitted_before_the_body_is_read(door, monkeypatch):
    from starlette.requests import Request

    async def stream(_self):
        raise AssertionError("the body was read")
        yield b""

    monkeypatch.setattr(Request, "stream", stream)

    for said in (_submit(door, b"x", headers=ANA), _check(door, b"x", headers=ANA),
                 _submit(door, b"x", project="newco")):
        assert said.status_code in (403, 404), said.text


def test_submissions_and_refusals_leave_the_audit_row(door, tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    ref = _submit(door, _zip()).json()["data"]["reference"]
    _submit(door, _zip(), headers=ANA)
    _submit(door, _zip(), project="newco")

    rows = audit.records(action="product_handoff_submit")

    assert sorted((r.ok, r.reason) for r in rows) == [
        (False, "not_found"), (False, "not_role"), (True, "")]
    assert [r.params["reference"] for r in rows if r.ok] == [ref]


def test_a_producer_confined_to_projects_stays_within_them(door, monkeypatch):
    oidc.reset_cache()
    issuer = Issuer()
    identity = provider(issuer, **{oidc.GROUPS_ENV:
                                   f"intake=producer,intake=project:{NAME}"})
    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: identity)
    token = issuer.token(email="i@acme.test", sub="intake", email_verified=True,
                         groups=["intake"])
    headers = {"authorization": f"Bearer {token}"}

    assert _act(door, "product_handoff_discover", headers=headers).status_code == 200
    assert _check(door, _zip(), headers=headers).status_code == 200
    ref = _submit(door, _zip(), headers=headers).json()["data"]["reference"]
    assert _act(door, "product_handoff_status", headers=headers, project=NAME,
                reference=ref).status_code == 200

    for said in (_submit(door, _zip(), project="other", headers=headers),
                 _act(door, "product_handoff_status", headers=headers, project="other",
                      reference=ref)):
        assert said.status_code == 404, said.text
        assert actions.no_project_sentence("other") in said.text
        assert "product_start" not in said.text
    oidc.reset_cache()


def test_a_record_another_call_trimmed_does_not_fail_the_trim(
        tmp_path, monkeypatch):
    records = tmp_path / handoff_door._RECORDS
    records.mkdir()
    for name in ("sub-a", "sub-b"):
        (records / f"{name}.json").write_text(json.dumps({"state": handoff_door.REFUSED}))
    read = handoff_door._read_record

    def trimmed_by_another(path):
        held = read(path)
        if path.name == "sub-a.json":
            path.unlink(missing_ok=True)  # gone between the read and the stat
        return held

    monkeypatch.setattr(handoff_door, "_read_record", trimmed_by_another)
    monkeypatch.setattr(handoff_door, "MAX_REFUSED", 0)

    handoff_door._forget_old_refusals(tmp_path)

    assert not (records / "sub-b.json").exists()
