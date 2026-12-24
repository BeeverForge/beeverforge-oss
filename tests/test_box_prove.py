# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.box_prove import Probes


def _probes(**overrides) -> Probes:
    """A box that satisfies everything. Each test breaks exactly one thing."""
    base = dict(
        resolve_digest=lambda image: "sha256:" + "a" * 64,
        image_platform=lambda image: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc",
                               "harnesses": ["claude", "codex", "kimi"]},
        contract=lambda image: {},          # {requirement: what is wrong} — empty is satisfied
        run_in_box=lambda cmd: (0, ""),     # setup / validate / harness smoke
        harness_reachable=lambda: (True, ""),
        setup_commands=lambda: ["pip install -q pytest"],
        validate_commands=lambda: {"test": "pytest -q"},
        harness_name=lambda: "claude",
    )
    base.update(overrides)
    return Probes(**base)
