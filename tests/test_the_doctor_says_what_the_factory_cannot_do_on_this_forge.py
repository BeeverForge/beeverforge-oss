"""#1299: the doctor says what the factory cannot do on a project's forge, and so does the guide."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

from beeverforge import doctor
from beeverforge.adapters.forge import base
from beeverforge.contracts import Manifest
from beeverforge.contracts.forge_capabilities import CAPABILITIES, can, missing
from beeverforge.contracts.project import Project, ProviderRef
from tests.pinned_probes import a_fully_pinned_probe_set
from tests.test_a_forge_says_what_the_factory_cannot_do_there import (
    AZURE,
    NO_CHECKS,
    ROWS,
)

ROOT = Path(__file__).resolve().parents[1]


# ═══ the doctor ═════════════════════════════════════════════════════════════════════════════════

def _line(manifest=None, **probes) -> doctor.Finding:
    pinned = a_fully_pinned_probe_set()
    changed = {"manifest": lambda: manifest} if manifest else {}
    found = doctor.diagnose(dataclasses.replace(pinned, **changed, **probes)).findings
    return next(f for f in found if f.check == "forge_limits")


def _azure_limits():
    return base.display_name(NO_CHECKS), missing(NO_CHECKS), True


def test_the_doctor_says_what_the_factory_cannot_do_on_this_forge():
    said = _line(forge_limits=_azure_limits)
    assert said.ok and not said.note
    assert said.message.startswith("on Azure DevOps the factory cannot: ")
    assert all(CAPABILITIES[n].what in said.message for n in missing(NO_CHECKS))
    assert CAPABILITIES["rerun_failed"].what not in said.message
    assert "can do everything" in _line().message


@pytest.mark.parametrize("asks, name", [
    ({"merge_policy": "auto", "merge_verified_by": "opus/review"}, "named_check"),
    ({"checks": {"opus/review": {"findings": "comment", "marker": "<!-- review -->",
                                 "author": "reviewer[bot]"}}}, "check_findings")])
def test_a_manifest_that_asks_for_it_gets_a_note_the_verdict_repeats(asks, name):
    said = _line(Manifest.model_validate(asks), forge_limits=_azure_limits)
    assert CAPABILITIES[name].what in said.note and CAPABILITIES[name].instead in said.note
    assert not _line(Manifest.model_validate(asks)).note, "the forge offers it"


def test_the_printed_verdict_repeats_the_note(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    runner = CliRunner()
    assert runner.invoke(app, ["project", "add", "demo", str(tmp_path)]).exit_code == 0
    pinned = a_fully_pinned_probe_set(forge_limits=_azure_limits)
    asks = pinned.manifest().model_copy(update={
        "merge_policy": "auto", "merge_verified_by": "opus/review"})
    monkeypatch.setattr(doctor, "probes_for",
                        lambda _p: dataclasses.replace(pinned, manifest=lambda: asks))

    result = runner.invoke(app, ["doctor", "demo"])

    assert result.exit_code == 0, result.output
    said = _line(asks, forge_limits=_azure_limits).note
    assert said and CAPABILITIES["named_check"].what in said
    tail = result.output.split("OK — 'demo' can run a ticket", 1)[1]
    assert f"  · {said}" in tail, tail


def test_the_doctor_says_when_an_adapter_declares_nothing():
    assert "declares no `capabilities`" in _line(forge_limits=lambda: ("Acme", [], False)).message


def test_a_forge_that_cannot_be_built_is_no_second_failure(tmp_path):
    probes = doctor.probes_for(Project(
        name="p", repo_path=str(tmp_path), tracker=ProviderRef(kind="github", repo="acme/api"),
        forge=ProviderRef(kind="nobodys_forge", repo="api")))
    said = _line(forge_limits=probes.forge_limits)
    assert said.ok and "could not be built" in said.message and "nobodys_forge" in said.message


def test_the_real_doctor_reads_the_projects_forge(tmp_path):
    probes = doctor.probes_for(Project(
        name="p", repo_path=str(tmp_path), tracker=ProviderRef(kind="github", repo="acme/api"),
        forge=ProviderRef(kind="azure_devops", repo="api",
                          options={"organization": "acme", "project": "Desk"})))
    assert probes.forge_limits() == (base.display_name(AZURE), missing(AZURE), True)


# ═══ the document ═══════════════════════════════════════════════════════════════════════════════

def test_the_operators_table_is_this_table():
    text = (ROOT / "docs" / "operations.md").read_text()
    rows = re.findall(r"^\| (.+?) \| (yes|no) \| (yes|no) \| (yes|no) \| (.+?) \|$", text, re.M)
    yes = {True: "yes", False: "no"}
    assert rows == [(c.what, *(yes[can(ROWS[k], n)] for k in ("github", "azure_devops", "local")),
                     c.instead) for n, c in CAPABILITIES.items()]
