"""The worker installs a `temporalio` whose wheel lists no `aws-smithy-json` CVE-2026-18140 is in (#779).

An image scan of the worker reported that crate as a HIGH finding with a fixed version. MEASURED
2026-12-19 on the Linux wheels with Trivy 0.76.2: in 1.37.0 the finding is in
`temporalio/bridge/sdk-core/Cargo.lock`, the Rust core's own lock file, which that wheel ships and
which names aws-smithy-json 0.62.3; in 1.38.0 there is no finding. The compiled library links no
aws-smithy crate in either release. What changed is the wheel: 1.38.0 leaves the core's source tree
out of it. (Nor do the wheels of 1.29.0, 1.33.0, 1.35.0 and 1.36.1 ship that tree; the floor is the
release after the finding, so no resolver settles on the one that has it.)

So the floor is 1.38.0, and these read what is INSTALLED: the package's own metadata, and every list
of crates its wheel carries. The requirement itself is parsed, never searched for as text.
"""

from __future__ import annotations

import importlib.metadata
import json
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]

#: The release after the finding, and the floor.
FLOOR = Version("1.38.0")
#: The release whose wheel lists the vulnerable `aws-smithy-json`.
VULNERABLE_RELEASE = Version("1.37.0")

CRATE = "aws-smithy-json"
#: Where CVE-2026-18140 is fixed (GHSA-8ffr-xgwf-xj56: `<= 0.62.6` is vulnerable).
CRATE_FIXED_IN = Version("0.62.7")


def _crates(name: str, text: str) -> list[tuple[str, str]]:
    """`(crate, version)` for each crate a Cargo lock file or a CycloneDX document lists."""
    if name.endswith("Cargo.lock"):
        listed = tomllib.loads(text)["package"]
    else:
        listed = json.loads(text)["components"]
    return [(crate["name"], str(crate.get("version") or "0")) for crate in listed]


def _vulnerable(lists: dict[str, str]) -> list[str]:
    """Every entry of `lists` (`{file: its text}`) that names the crate below its fix."""
    return [f"{name}: {crate} {version}" for name, text in lists.items()
            for crate, version in _crates(name, text)
            if crate == CRATE and Version(version) < CRATE_FIXED_IN]


def test_the_installed_temporalio_is_the_floor_or_later():
    installed = Version(importlib.metadata.version("temporalio"))
    assert installed >= FLOOR, (
        f"temporalio {installed} is installed and the floor is {FLOOR}: {VULNERABLE_RELEASE} lists "
        f"{CRATE} with CVE-2026-18140. Run `make install` again")


def test_no_list_of_crates_in_the_installed_wheel_names_a_vulnerable_one():
    files = importlib.metadata.files("temporalio") or []
    lists = {str(f): f.read_text(encoding="utf-8") for f in files
             if f.name == "Cargo.lock" or f.name.endswith(".cyclonedx.json")}
    assert lists, "the installed temporalio lists its crates nowhere, so this reads nothing"
    assert _vulnerable(lists) == []


def test_a_wheel_that_lists_the_crate_below_its_fix_is_caught():
    """The reading above would see it: the entry as 1.37.0's lock file has it, and in a CycloneDX
    document, beside the fixed version, which is not reported."""
    lock = '[[package]]\nname = "aws-smithy-json"\nversion = "{}"\n'
    sbom = json.dumps({"components": [{"name": CRATE, "version": "0.62.6"}]})
    found = _vulnerable({"a/Cargo.lock": lock.format("0.62.3"), "b/Cargo.lock": lock.format("0.62.7"),
                         "c.cyclonedx.json": sbom})
    assert found == [f"a/Cargo.lock: {CRATE} 0.62.3", f"c.cyclonedx.json: {CRATE} 0.62.6"]


@pytest.mark.parametrize("extra", ["runtime", "dev"])
def test_an_older_release_cannot_be_resolved(extra):
    """`runtime` is what the worker image installs, `dev` is what the suite runs on."""
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "optional-dependencies"]
    asked = [r for r in map(Requirement, extras[extra]) if r.name == "temporalio"]
    assert len(asked) == 1, f"the `{extra}` extra asks for temporalio {len(asked)} times"
    assert FLOOR in asked[0].specifier
    assert VULNERABLE_RELEASE not in asked[0].specifier, (
        f"the `{extra}` extra asks for `{asked[0]}`, which {VULNERABLE_RELEASE} satisfies")
