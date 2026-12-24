"""The handoff contract: its models, its check, its command line and its page (#261).

A folder a producer hands to a deployment is read under one contract: `.beeverforge/handoff.yaml`
and `.beeverforge/answers.yaml`, requirements, facts and documents; no link, nothing that climbs
out, fixed limits, YAML read without anchors or aliases. `check(source)` answers `take`, `refuse`
or `unreadable`, each finding by file in one sentence; the command line maps the verdict to 0, 1 or
2, a command used wrongly to 3, and a failed check to 4. Every example on the page is read back by
the reader the page names.
"""

from __future__ import annotations

import importlib
import json
import stat
import struct
import zipfile
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from beeverforge import deprecations, handoff
from beeverforge.cli import app
from beeverforge.contracts.handoff import (
    FORMER_SCHEMA,
    MAX_ANSWERS,
    MAX_LANGUAGE,
    MAX_ORDER,
    MAX_QUESTIONS,
    SCHEMA,
    HandoffAnswer,
    HandoffAnswers,
    HandoffManifest,
    HandoffQuestion,
)
from beeverforge.util import yaml_io

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "reference" / "handoff.md"


def _manifest_text(**changes: object) -> str:
    good: dict[str, object] = {
        "schema": SCHEMA,
        "producer": "Prototype Builder",
        "produced_at": "2026-10-14",
        "requester": "Ana Lima",
        "language": "en",
        "origin": "the second prototyping round",
        "order": [2, 1],
        "design": "design/order-flow.md",
        "questions": [
            {"text": "Does the cut-off move on a holiday?", "requirement": 1, "ask": "ana"}
        ],
    }
    good.update(changes)
    return yaml.safe_dump(good, sort_keys=False)


def _answers_text(**changes: object) -> str:
    good: dict[str, object] = {
        "schema": SCHEMA,
        "answers": [
            {"question": "Which allergens must the label list?", "answer": "peanuts and milk",
             "answered_at": "2026-10-14"}
        ],
    }
    good.update(changes)
    return yaml.safe_dump(good, sort_keys=False)


def _folder(root: Path, files: dict[str, str | bytes] | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    base: dict[str, str | bytes] = {
        ".beeverforge/handoff.yaml": _manifest_text(),
        ".beeverforge/answers.yaml": _answers_text(),
        "requirements/0001-weekly-order-cut-off.md": "# REQ-0001 — Weekly order cut-off\n",
        "domain/glossary.md": "# Glossary\n",
        "design/order-flow.md": "# Order flow\n",
    }
    base.update(files or {})
    for rel, data in base.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            target.write_bytes(data)
        else:
            target.write_text(data, encoding="utf-8")
    return root


def _zip(root: Path, files: dict[str, str | bytes] | None = None) -> Path:
    base: dict[str, str | bytes] = {
        ".beeverforge/handoff.yaml": _manifest_text(),
        ".beeverforge/answers.yaml": _answers_text(),
        "requirements/0001-weekly-order-cut-off.md": "# REQ-0001 — Weekly order cut-off\n",
    }
    base.update(files or {})
    target = root
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as archive:
        for name, data in base.items():
            archive.writestr(name, data if isinstance(data, bytes) else data.encode("utf-8"))
    return target


def _one_sentence(result: handoff.CheckResult) -> None:
    assert result.verdict in handoff.VERDICTS
    for finding in result.findings:
        assert finding.file and finding.file in finding.sentence, finding
        assert "\n" not in finding.sentence, finding
        assert finding.sentence.endswith("."), finding


# ── 1. the page a producer reads ────────────────────────────────────────────────────────────────

_MARKED = r"<!-- reader: ([A-Za-z_][\w.]*) -->\s*\n```[A-Za-z0-9_-]*\n(.*?)\n```"


def test_every_example_on_the_page_is_read_back_by_the_reader_it_names():
    import re

    page = PAGE.read_text(encoding="utf-8")
    examples = re.findall(_MARKED, page, re.DOTALL)
    assert len(examples) >= 2, "the page carries no marked examples"
    assert page.count("```") // 2 == len(examples), (
        "the page carries a fenced example that names no reader — every example is read back")
    names = {name for name, _ in examples}
    assert any(name.endswith("read_manifest") for name in names), names
    assert any(name.endswith("read_answers") for name in names), names
    for name, block in examples:
        module, _, attr = name.rpartition(".")
        reader = getattr(importlib.import_module(module), attr)
        read = reader(block)
        assert read is not None, f"{name} read nothing back"
        if name.endswith("json.loads"):
            assert read["verdict"] in handoff.VERDICTS


def test_the_page_names_every_key_of_the_models():
    page = PAGE.read_text(encoding="utf-8")
    for model in (HandoffManifest, HandoffQuestion, HandoffAnswers, HandoffAnswer):
        for name in model.model_fields:
            assert f"`{name}`" in page, f"{model.__name__}.{name} is not on the page"


def test_the_limits_the_page_states_are_the_constants_the_code_reads():
    import re

    page = PAGE.read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([A-Za-z_][\w.]*)` \| `([0-9,]+)` \|", page, re.M)
    assert len(rows) >= 8, f"the limits table has {len(rows)} rows — it lost its subject"
    from beeverforge.contracts import handoff as contract
    from beeverforge.util import yaml_io as door

    for name, value in rows:
        if "." in name:
            module, attr = name.split(".", 1)
            found = getattr({"yaml_io": door}[module], attr)
        else:
            found = getattr(contract, name, None)
            if found is None:
                found = getattr(handoff, name)
        assert found == int(value.replace(",", "")), (
            f"the page says {name} is {value}; the code reads {found}")


# ── 2. the models ───────────────────────────────────────────────────────────────────────────────

def test_the_manifest_and_answers_read_back_and_are_closed_to_unknown_keys():
    manifest = handoff.read_manifest(_manifest_text())
    answers = handoff.read_answers(_answers_text())
    assert manifest.schema == SCHEMA and manifest.requester == "Ana Lima"
    assert answers.answers[0].answer == "peanuts and milk"
    for model, text in ((HandoffManifest, _manifest_text(colour=1)),
                        (HandoffAnswers, _answers_text(colour=1))):
        with pytest.raises(ValidationError) as caught:
            model.model_validate(yaml.safe_load(text))
        assert "colour" in str(caught.value)
    with pytest.raises(ValueError, match="colour"):
        handoff.read_manifest(_manifest_text(colour=1))
    with pytest.raises(ValueError, match="colour"):
        handoff.read_answers(_answers_text(colour=1))


@pytest.mark.parametrize("reader, text", [
    (handoff.read_manifest, lambda schema: _manifest_text(schema=schema)),
    (handoff.read_answers, lambda schema: _answers_text(schema=schema)),
])
@pytest.mark.parametrize("schema", ["beeverforge.handoff/2", "openfactory.handoff/2",
                                    "beeverforge.handoff", "BEVERFORGE.HANDOFF/1"])
def test_another_contract_version_is_refused_by_name(reader, text, schema):
    with pytest.raises(ValueError) as caught:
        reader(text(schema))
    said = str(caught.value)
    assert schema in said, said
    assert SCHEMA in said, said


def test_the_former_name_of_the_contract_is_still_read():
    manifest = handoff.read_manifest(_manifest_text(schema=FORMER_SCHEMA))
    answers = handoff.read_answers(_answers_text(schema=FORMER_SCHEMA))
    assert manifest.schema == FORMER_SCHEMA and answers.schema == FORMER_SCHEMA


@pytest.mark.parametrize("key, value", [
    ("producer", ""), ("producer", "x" * 201), ("origin", ""), ("origin", "x" * 201),
    ("requester", ""), ("requester", "x" * 201), ("language", "english"),
    ("order", [1, 1]), ("order", [0]), ("design", "../outside"),
    ("questions", [{"text": ""}]), ("questions", [{"text": "x" * 401}]),
    ("questions", [{"text": "a question", "ask": "x" * 121}]),
    ("produced_at", "not-a-date"),
])
def test_a_manifest_value_outside_the_contract_is_refused(key, value):
    with pytest.raises(ValueError):
        handoff.read_manifest(_manifest_text(**{key: value}))


@pytest.mark.parametrize("answer", [
    {"question": "", "answer": "yes"},
    {"question": "why?", "answer": ""},
    {"question": "why?", "answer": "x" * 4001},
    {"question": "why?", "answer": "yes", "unknown": 1},
])
def test_an_answer_outside_the_contract_is_refused(answer):
    with pytest.raises(ValueError):
        handoff.read_answers(_answers_text(answers=[answer]))


# ── 3. the check: a folder and a .zip ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("shape", ["folder", "zip"])
def test_a_handoff_that_keeps_the_contract_is_taken(tmp_path, shape):
    source = _folder(tmp_path / "h") if shape == "folder" else _zip(tmp_path / "h.zip")

    result = handoff.check(source)

    assert result.verdict == "take", result.as_dict()
    assert result.findings == []
    _one_sentence(result)


@pytest.mark.parametrize("shape", ["folder", "zip"])
def test_a_handoff_under_the_former_names_is_still_taken(tmp_path, shape):
    files = {
        ".openfactory/handoff.yaml": _manifest_text(schema=FORMER_SCHEMA),
        ".openfactory/answers.yaml": _answers_text(schema=FORMER_SCHEMA),
    }
    if shape == "folder":
        source = _folder(tmp_path / "h", files)
        (source / ".beeverforge" / "handoff.yaml").unlink()
        (source / ".beeverforge" / "answers.yaml").unlink()
        (source / ".beeverforge").rmdir()
    else:
        with zipfile.ZipFile(tmp_path / "h.zip", "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        source = tmp_path / "h.zip"

    result = handoff.check(source)

    assert result.verdict == "take", result.as_dict()
    assert any(FORMER_SCHEMA in note for note in result.notes), result.notes


def test_a_source_that_cannot_be_read_is_unreadable_not_refused(tmp_path):
    missing = tmp_path / "absent"
    not_a_handoff = tmp_path / "file.txt"
    not_a_handoff.write_text("x", encoding="utf-8")
    corrupt = tmp_path / "broken.zip"
    corrupt.write_bytes(b"this is not a zip")

    for source in (missing, not_a_handoff, corrupt):
        result = handoff.check(source)
        assert result.verdict == "unreadable", (source, result.as_dict())
        assert result.findings, source
        _one_sentence(result)


def test_a_corrupt_zip_member_name_is_unreadable_not_a_failed_check(tmp_path):
    source = tmp_path / "bad-name.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(".beeverforge/handoff.yaml", _manifest_text())
    data = bytearray(source.read_bytes())
    for offset, flag_at in ((0, 6), (data.rfind(b"PK\x01\x02"), 8)):
        struct.pack_into("<H", data, offset + flag_at,
                         struct.unpack_from("<H", data, offset + flag_at)[0] | 0x800)
        name_at = offset + (30 if offset == 0 else 46)
        data[name_at] = 0xFF
    source.write_bytes(data)

    result = handoff.check(source)

    assert result.verdict == "unreadable", result.as_dict()
    _one_sentence(result)


@pytest.mark.parametrize("shape", ["folder", "zip"])
def test_a_link_anywhere_is_refused(tmp_path, shape):
    if shape == "folder":
        source = _folder(tmp_path / "h")
        outside = tmp_path / "outside.md"
        outside.write_text("outside\n", encoding="utf-8")
        (source / "docs").mkdir()
        (source / "docs" / "link.md").symlink_to(outside)
    else:
        source = tmp_path / "h.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr(".beeverforge/handoff.yaml", _manifest_text())
            info = zipfile.ZipInfo("docs/link.md")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "outside.md")

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any(f.file == "docs/link.md" and "is a link" in f.sentence
               for f in result.findings), result.as_dict()
    _one_sentence(result)


def test_a_directory_entry_marked_as_a_link_is_refused(tmp_path):
    source = tmp_path / "h.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(".beeverforge/handoff.yaml", _manifest_text())
        info = zipfile.ZipInfo("docs/link/")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "")

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert [f.file for f in result.findings if "is a link" in f.sentence] == ["docs/link"], (
        result.as_dict())
    _one_sentence(result)


@pytest.mark.parametrize("name", ["../climbs.yaml", "/absolute.yaml", "a/../../out.yaml",
                                  "C:/drive.yaml"])
def test_a_path_that_climbs_out_is_refused(tmp_path, name):
    source = tmp_path / "h.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(".beeverforge/handoff.yaml", _manifest_text())
        archive.writestr(name, "x")

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any("climbs" in f.sentence for f in result.findings), result.as_dict()
    _one_sentence(result)


@pytest.mark.parametrize("name", ["../evil/", "/", "//", "C:/dir/"])
def test_a_directory_that_climbs_out_is_refused(tmp_path, name):
    source = tmp_path / "h.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(".beeverforge/handoff.yaml", _manifest_text())
        archive.writestr(name, "")

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any("climbs" in f.sentence for f in result.findings), result.as_dict()
    _one_sentence(result)


@pytest.mark.parametrize("shape", ["folder", "zip"])
def test_a_path_rules_finding_comes_before_any_reader_opens_a_file(tmp_path, monkeypatch, shape):
    later = _manifest_text(schema="beeverforge.handoff/2")
    if shape == "folder":
        source = _folder(tmp_path / "h", {".beeverforge/handoff.yaml": later, ".env": "x"})
        refused = ".env"
    else:
        source = tmp_path / "h.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("../climbs.yaml", "x")
            archive.writestr(".beeverforge/handoff.yaml", later)
        refused = "../climbs.yaml"

    def opened(_text: str):
        raise AssertionError("a reader opened a file the path rules had already refused")

    monkeypatch.setattr(handoff, "read_manifest", opened)

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any(f.file == refused for f in result.findings), result.as_dict()


@pytest.mark.parametrize("shape", ["folder", "zip"])
@pytest.mark.parametrize("name", [".beeverforge/notes.yaml", ".beeverforge/sub/handoff.yaml",
                                  ".git/config", ".DS_Store"])
def test_only_the_files_the_contract_defines_may_be_hidden_or_under_the_folder(tmp_path,
                                                                              shape, name):
    if shape == "folder":
        source = _folder(tmp_path / "h", {name: "x: 1\n"})
    else:
        source = _zip(tmp_path / "h.zip", {name: "x: 1\n"})

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any(f.file == name for f in result.findings), result.as_dict()
    _one_sentence(result)


@pytest.mark.parametrize("shape", ["folder", "zip"])
@pytest.mark.parametrize("name", [".git", ".beeverforge/sub"])
def test_a_hidden_or_extra_folder_is_refused_even_when_empty(tmp_path, shape, name):
    if shape == "folder":
        source = _folder(tmp_path / "h")
        (source / name).mkdir()
    else:
        source = _zip(tmp_path / "h.zip")
        with zipfile.ZipFile(source, "a") as archive:
            archive.writestr(f"{name}/", "")

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any(f.file == name for f in result.findings), result.as_dict()
    if name == ".beeverforge/sub":
        assert any("not a directory" in f.sentence for f in result.findings), result.as_dict()
    _one_sentence(result)


def test_a_duplicate_member_in_a_zip_is_refused(tmp_path):
    source = tmp_path / "h.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(".beeverforge/handoff.yaml", _manifest_text())
        archive.writestr(".beeverforge/answers.yaml", _answers_text())
        archive.writestr(".beeverforge/answers.yaml", _answers_text())

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any("more than once" in f.sentence for f in result.findings), result.as_dict()


def test_a_missing_manifest_is_refused_by_file(tmp_path):
    source = tmp_path / "h"
    source.mkdir()
    (source / "design.md").write_text("# Design\n", encoding="utf-8")

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert result.findings[0].file == ".beeverforge/handoff.yaml"
    _one_sentence(result)


def test_a_handoff_without_answers_is_taken(tmp_path):
    source = _folder(tmp_path / "h")
    (source / ".beeverforge" / "answers.yaml").unlink()

    assert handoff.check(source).verdict == "take"


# ── 4. the limits and the YAML rules ────────────────────────────────────────────────────────────

def test_the_limits_are_constants_of_the_contract_never_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_DOCUMENTS_MAX_BYTES", "1")
    source = _folder(tmp_path / "h")

    result = handoff.check(source)

    assert result.verdict == "take", result.as_dict()
    assert len((source / ".beeverforge" / "handoff.yaml").read_bytes()) > 1


@pytest.mark.parametrize("shape", ["folder", "zip"])
@pytest.mark.parametrize("constant, limit", [
    ("MAX_FILES", 1),
    ("MAX_FILE_BYTES", 2000),
    ("MAX_TOTAL_BYTES", 10),
    ("MAX_PATH_CHARS", 5),
])
def test_a_limit_one_past_is_refused_naming_the_limit(tmp_path, monkeypatch, shape, constant,
                                                        limit):
    monkeypatch.setattr(handoff, constant, limit)
    extra = ({"big.md": "x" * (limit + 1)} if constant == "MAX_FILE_BYTES" else {})
    source = (_folder(tmp_path / "h", extra) if shape == "folder"
              else _zip(tmp_path / "h.zip", extra))

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any(str(limit) in f.sentence for f in result.findings), result.as_dict()
    _one_sentence(result)


def _tag(length: int) -> str:
    """A well-formed language tag of exactly `length` characters."""
    tag = "en" + "-abcdefgh" * 3
    return tag + "-" + "a" * (length - len(tag) - 1)


@pytest.mark.parametrize("make, limit", [
    (lambda n: handoff.read_manifest(_manifest_text(questions=["why?"] * n)), MAX_QUESTIONS),
    (lambda n: handoff.read_manifest(_manifest_text(order=list(range(1, n + 1)))), MAX_ORDER),
    (lambda n: handoff.read_manifest(_manifest_text(language=_tag(n))), MAX_LANGUAGE),
    (lambda n: handoff.read_answers(_answers_text(
        answers=[{"question": "q", "answer": "a"} for _ in range(n)])), MAX_ANSWERS),
], ids=["questions", "order", "language", "answers"])
def test_the_manifest_and_answers_limits_take_the_limit_and_refuse_one_past(make, limit):
    make(limit)
    with pytest.raises(ValueError, match=str(limit)):
        make(limit + 1)


def test_the_import_reads_the_contracts_manifest_and_the_page_says_so(tmp_path):
    from beeverforge.product import importing

    brought = importing.read(_folder(tmp_path / "h"))

    assert brought.manifest_source == ".beeverforge/handoff.yaml", brought.left_out
    assert "does not read this contract yet" not in PAGE.read_text(encoding="utf-8")


def test_the_former_folder_is_registered_with_the_release_that_stops_reading_it():
    [entry] = [e for e in deprecations.REMOVALS if e.key == "openfactory-handoff"]

    assert "`.openfactory/`" in entry.said and "beeverforge/handoff.py" in entry.paths


@pytest.mark.parametrize("shape", ["folder", "zip"])
@pytest.mark.parametrize("kind, text, said", [
    ("anchor", "a: &a [1]\nb: *a\n", "anchor"),
    ("deep", "deep: " + "[" * 150 + "]" * 150 + "\n", "nested deeper"),
    ("oversized", 'big: "' + "a" * yaml_io.MAX_BYTES + '"\n', "byte ceiling"),
])
def test_the_yaml_rules_apply_before_yaml_is_parsed(tmp_path, shape, kind, text, said):
    if shape == "folder":
        source = _folder(tmp_path / "h", {".beeverforge/handoff.yaml": text})
    else:
        source = _zip(tmp_path / "h.zip", {".beeverforge/handoff.yaml": text})

    result = handoff.check(source)

    assert result.verdict == "refuse", (kind, result.as_dict())
    assert any(said in f.sentence for f in result.findings), (kind, result.as_dict())
    _one_sentence(result)


def test_a_manifest_not_in_utf8_is_refused_by_file(tmp_path):
    source = _folder(tmp_path / "h", {".beeverforge/handoff.yaml":
                                      "producer: café\n".encode("latin-1")})

    result = handoff.check(source)

    assert result.verdict == "refuse", result.as_dict()
    assert any("UTF-8" in f.sentence and f.file == ".beeverforge/handoff.yaml"
               for f in result.findings), result.as_dict()
    _one_sentence(result)


# ── 5. a failed check raises, never a refusal ───────────────────────────────────────────────────

def test_a_failure_of_the_check_itself_raises_with_a_sentence(tmp_path, monkeypatch):
    def boom(_source):
        raise RuntimeError("the disk went away\nwith a message")

    monkeypatch.setattr(handoff, "_check", boom)

    with pytest.raises(handoff.HandoffCheckError) as caught:
        handoff.check(tmp_path)
    said = str(caught.value)
    assert said.startswith("the handoff check failed:")
    assert "the disk went away" in said and "\n" not in said


# ── 6. the command line ─────────────────────────────────────────────────────────────────────────

def _cli(*args: str):
    return CliRunner().invoke(app, ["handoff", "check", *args])


def test_the_command_maps_each_verdict_to_its_exit_code(tmp_path):
    taken = _folder(tmp_path / "taken")
    refused = _folder(tmp_path / "refused", {".beeverforge/handoff.yaml":
                                            _manifest_text(schema="beeverforge.handoff/2")})
    unreadable = tmp_path / "absent"

    assert _cli(str(taken)).exit_code == 0
    assert _cli(str(refused)).exit_code == 1
    assert _cli(str(unreadable)).exit_code == 2


def test_json_prints_the_verdict(tmp_path):
    source = _folder(tmp_path / "h")

    result = _cli(str(source), "--json")

    assert result.exit_code == 0, result.output
    document = json.loads(result.output)
    assert document["verdict"] == "take" and document["findings"] == []

    refused = _folder(tmp_path / "r", {".beeverforge/handoff.yaml":
                                      _manifest_text(schema="beeverforge.handoff/2")})
    result = _cli(str(refused), "--json")
    assert result.exit_code == 1
    document = json.loads(result.output)
    assert document["verdict"] == "refuse"
    assert document["findings"] and all("file" in f and "sentence" in f
                                        for f in document["findings"])


@pytest.mark.parametrize("argv", [
    [], ["one", "two"], ["--not-an-option", "x"],
])
def test_a_command_used_wrongly_exits_3(argv):
    result = CliRunner().invoke(app, ["handoff", "check", *argv])

    assert result.exit_code == 3, result.output


def test_a_check_that_fails_exits_4_with_a_sentence(tmp_path, monkeypatch):
    def boom(_source):
        raise RuntimeError("boom")

    monkeypatch.setattr("beeverforge.handoff.check", boom)

    result = _cli(str(tmp_path))

    assert result.exit_code == 4, result.output
    assert "the handoff check failed: boom" in result.output
    assert "Traceback" not in result.output


def test_a_check_that_fails_inside_says_the_failure_once(tmp_path, monkeypatch):
    def boom(_source):
        raise RuntimeError("boom")

    monkeypatch.setattr("beeverforge.handoff._check", boom)

    result = _cli(str(tmp_path))

    assert result.exit_code == 4, result.output
    assert result.output.splitlines() == ["the handoff check failed: boom"]
