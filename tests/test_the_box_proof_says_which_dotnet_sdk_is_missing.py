"""The proof of the box says which .NET SDK the repository asks for and the box does not have, with
what adds it. The answers of `dotnet` are the tool's own, recorded."""

from __future__ import annotations

from pathlib import Path

import pytest

from beeverforge.box_prove import Probes, prove
from beeverforge.onboarding import dotnet_sdk

NO_FIT = """The command could not be loaded, possibly because:
  * You intended to execute a .NET SDK command:
      A compatible .NET SDK was not found.

Requested SDK version: 8.0.400
global.json file: /work/global.json

Installed SDKs:
"""
SDKS = "10.0.403 [/usr/share/dotnet/sdk]\n"
RUNTIMES = ("Microsoft.AspNetCore.App 10.0.14 [/usr/share/dotnet/shared/Microsoft.AspNetCore.App]\n"
            "Microsoft.NETCore.App 10.0.14 [/usr/share/dotnet/shared/Microsoft.NETCore.App]\n")


def _project(frameworks: str = "net10.0", more: str = "") -> str:
    tag = "TargetFrameworks" if ";" in frameworks else "TargetFramework"
    return (f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><{tag}>{frameworks}</{tag}>'
            f"</PropertyGroup>{more}</Project>")


A_TEST = '<ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" /></ItemGroup>'


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    return tmp_path


class _Box:
    """A box whose `dotnet` answers what the tool does for the versions it is given."""

    def __init__(self, sdk="10.0.403", version=(0, "10.0.403\n"), runtimes=RUNTIMES, fails=()):
        self.ran: list[str] = []
        self.fails = dict(fails)
        self.says = {"dotnet --version": version, "dotnet --list-sdks": (0, SDKS),
                     "dotnet --list-runtimes": (0, runtimes)}

    def run(self, command: str) -> tuple[int, str]:
        self.ran.append(command)
        said = self.says.get(command.rpartition(" && ")[2], (0, ""))
        return self.fails.get(command, said)


def _prove(box: _Box, root: Path, *, setup=("dotnet restore",), image=True, **validate):
    return prove("ledger", "img:1", Probes(
        resolve_digest=lambda _i: "sha256:" + "a" * 64,
        image_platform=lambda _i: ("linux", "x64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-x64-glibc", "harnesses": ["claude"]},
        contract=lambda _i: {}, run_in_box=box.run, harness_reachable=lambda: (True, "200"),
        setup_commands=lambda: list(setup),
        validate_commands=lambda: validate or {"test": "dotnet test"},
        harness_name=lambda: "claude", honours_image=image,
        dotnet_wants=lambda: dotnet_sdk.wants(root)))


def _said(proof, check=".NET SDK"):
    return next((f for f in proof.findings if f.check == check), None)


def test_an_sdk_the_tool_refuses_fails_the_proof_and_says_what_adds_it(tmp_path):
    root = _repo(tmp_path, {"global.json": '{ // pinned\n "sdk": {"version": "8.0.400"}}',
                            "src/Ledger.csproj": _project("net8.0")})
    box = _Box(version=(155, NO_FIT), fails={"dotnet restore": (155, NO_FIT)})

    proof = _prove(box, root)

    said = _said(proof)
    assert not proof.ok and not said.advisory
    assert said.message == ("this repository asks for the .NET SDK 8.0.400 (global.json), and the "
                            "box has 10.0.403")
    assert "`mcr.microsoft.com/dotnet/sdk:8.0`" in said.remedy
    assert "`dotnet-install.sh --version 8.0.400`" in said.remedy and "box.image" in said.remedy
    assert "does not exist in this image" not in _said(proof, "setup").remedy, (
        "`dotnet` is in the box: it is the version that is not")


def test_a_box_with_the_sdk_is_told_which_and_goes_on(tmp_path):
    root = _repo(tmp_path, {"global.json": '{"sdk": {"version": "10.0.400"}}',
                            "src/Ledger.csproj": _project()})

    proof = _prove(_Box(), root)

    assert _said(proof).ok and _said(proof).message == ".NET SDK 10.0.403, as global.json asks"
    assert _said(proof, "validate").ok


def test_a_setup_that_installs_the_sdk_is_not_stopped_for_it(tmp_path):
    """The question is asked after `setup:`, so the answer is about the box the gates run in."""
    root = _repo(tmp_path, {"src/Ledger.csproj": _project()})
    box = _Box()

    _prove(box, root, setup=("curl -sSL https://example.test/dotnet-install.sh | sh",))

    assert box.ran.index("dotnet --version") > 1


def test_a_gate_is_not_run_where_the_tool_cannot_start(tmp_path):
    root = _repo(tmp_path, {"global.json": '{"sdk": {"version": "8.0.400"}}',
                            "src/Ledger.csproj": _project("net8.0")})
    box = _Box(version=(155, NO_FIT))

    proof = _prove(box, root, setup=())

    assert not proof.ok and "dotnet test" not in box.ran


@pytest.mark.parametrize(("files", "box", "words", "adds"), [
    ({"src/L.csproj": _project("net11.0")}, _Box(),
     "the box has the .NET SDK 10.0.403, which cannot build for net11.0",
     "`dotnet-install.sh --channel 11.0`"),
    ({"src/L.csproj": _project("net8.0"), "t/T.csproj": _project("net8.0;net10.0", A_TEST)},
     _Box(), "a test project of this repository runs on net8.0, and the box has the runtimes 10.0",
     "`dotnet-install.sh --runtime dotnet --channel 8.0`"),
    ({"Directory.Build.props": _project("net8.0"), "t/T.csproj": f"<Project>{A_TEST}</Project>"},
     _Box(), "a test project of this repository runs on net8.0",
     "--runtime dotnet --channel 8.0"),
    ({"src/L.csproj": _project(), "old/O.csproj":
      "<Project><TargetFrameworkVersion>v4.7.2</TargetFrameworkVersion></Project>"}, _Box(),
     "targets .NET Framework (net472), which only Windows builds and runs", "a Windows build"),
    ({"src/L.csproj": _project()}, _Box(version=(127, "sh: 1: dotnet: not found")),
     "this repository asks for the .NET SDK net10.0, and the box has", "sdk:10.0"),
    ({"tools/global.json": '{"sdk": {"version": "8.0.400"}}', "src/L.csproj": _project()},
     _Box(version=(155, NO_FIT)), "asks for the .NET SDK 8.0.400 (tools/global.json)", "8.0.400"),
])
def test_what_is_read_from_the_files_is_told_and_holds_nothing(tmp_path, files, box, words, adds):
    """One of the projects may be one nobody builds here, so a reading of ours stops no card."""
    proof = _prove(box, _repo(tmp_path, files))

    said = _said(proof)
    assert said.advisory and not said.ok and words in said.message and adds in said.remedy
    assert not proof.failures()


def test_a_library_for_an_older_framework_is_served_by_a_newer_sdk(tmp_path):
    root = _repo(tmp_path, {"src/L.csproj": _project("netstandard2.0;net8.0"),
                            "t/T.csproj": _project("net10.0", A_TEST)})

    assert _said(_prove(_Box(), root)).ok


@pytest.mark.parametrize(("files", "validate"), [
    ({"src/L.csproj": _project()}, {"test": "pytest"}),
    ({"src/L.csproj": _project()}, {"test": "./.dotnet/dotnet test"}),
    ({"package.json": "{}"}, {"test": "dotnet test"}),
])
def test_a_box_nobody_asks_for_dotnet_is_not_asked(tmp_path, files, validate):
    box = _Box()

    proof = _prove(box, _repo(tmp_path, files), setup=(), **validate)

    assert _said(proof) is None and not [c for c in box.ran if "--version" in c and "dotnet" in c]


def test_where_no_image_is_run_the_sdk_is_installed_on_this_machine(tmp_path):
    root = _repo(tmp_path, {"global.json": '{"sdk": {"version": "8.0.400"}}',
                            "src/L.csproj": _project("net8.0")})

    said = _said(_prove(_Box(version=(155, NO_FIT)), root, image=False))

    assert "on this machine" in said.remedy and "image" not in said.remedy


def test_folders_of_build_output_are_not_read_for_what_the_repository_asks(tmp_path):
    root = _repo(tmp_path, {"src/L.csproj": _project("net8.0"),
                            "src/obj/Copy.csproj": _project("net99.0")})

    assert dotnet_sdk.wants(root).frameworks == ((8, 0),)
    assert dotnet_sdk.wants(root / "src" / "obj").frameworks == ((99, 0),)
