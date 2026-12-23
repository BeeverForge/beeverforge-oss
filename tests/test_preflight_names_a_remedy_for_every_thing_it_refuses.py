# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge import preflight


def _probes(**overrides) -> preflight.Probes:
    """A machine where everything is fine, so each test can break exactly one thing.

    A HEALTHY BASELINE IS THE ONLY WAY TO ATTRIBUTE A FINDING. Building a broken machine per test
    would make every report red for several reasons at once, and "the check I meant to break went
    red" would be unprovable."""
    healthy = dict(
        compose=lambda: (True, "v2.29.1"),
        daemon=lambda: (True, "linux/arm64"),
        host_arch=lambda: "arm64",
        port_free=lambda port: True,
        free_disk=lambda: 200 * 1024 ** 3,
        work_dir=lambda: "/home/ana/.local/share/beeverforge/work",
        writable_without_root=lambda where: (True, "created and written as this user"),
        image_present=lambda image: True,
        sandbox_image=lambda: "ghcr.io/beeverforge/beeverforge-sandbox:v1.0.0",
        env_file=lambda: (True, 0o600, ""),
        agent_credential=lambda: (True, "CLAUDE_CODE_OAUTH_TOKEN is set"),
        ports=lambda: (("panel", 8787), ("engine UI", 8080), ("engine", 7233)),
    )
    return preflight.Probes(**{**healthy, **overrides})
