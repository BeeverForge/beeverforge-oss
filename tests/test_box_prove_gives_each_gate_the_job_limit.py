# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.box_prove import Probes
from beeverforge.orchestrator.validation import gate_commands

GATES = {"suite": {"command": "pytest -q", "timeout_minutes": 60}, "lint": "ruff check"}


def _probes(**overrides) -> Probes:
    """A box that satisfies everything, declaring one long gate and one plain one."""
    base = dict(
        resolve_digest=lambda image: "sha256:" + "a" * 64,
        image_platform=lambda image: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc",
                               "harnesses": ["claude", "codex", "kimi"]},
        contract=lambda image: {},
        run_in_box=lambda cmd: (0, ""),
        harness_reachable=lambda: (True, ""),
        setup_commands=lambda: ["pip install -q pytest"],
        validate_commands=lambda: gate_commands(GATES),
        validation_gates=lambda: dict(GATES),
        harness_name=lambda: "claude",
    )
    base.update(overrides)
    return Probes(**base)
