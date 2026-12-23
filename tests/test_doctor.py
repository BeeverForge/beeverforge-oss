# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.doctor import Probes


def _probes(**over) -> Probes:
    base = dict(
        docker_running=lambda: (True, ""),
        harness_on_path=lambda kind: True,
        manifest=lambda: _MANIFEST,
        forge_reachable=lambda: (True, ""),
        board_columns=lambda: ["Backlog", "TO-DO", "In progress", "Needs Action", "In review",
                               "Done"],
        pickup_column=lambda: "TO-DO",
        floor_enforced=lambda: False,
        harness_kind=lambda: "claude_code",
        product_link=lambda: _no_product(),
        merge_gates=lambda: [],
    )
    base.update(over)
    return Probes(**base)


def _no_product():
    from beeverforge.product.config import ProductLink

    return ProductLink(active=False, kind="off", reason="no product module")


def _manifest_obj(**over):
    """A REAL `Manifest` that satisfies the floor, unless a test takes something away.

    This was a two-attribute stub carrying `merge_policy` and nothing else. It could not answer
    `declared_keys()` and could not carry a `validate:` block, so the manifest and floor checks
    would have been proven against an object no loader can produce — the same trap this suite's
    sibling names about the board double that answered "TO-DO" while listing "A Fazer". A double
    that cannot exist proves nothing about the code that meets the real thing.
    """
    from beeverforge.contracts import Manifest

    base = dict(
        version=1,
        base_branch="main",
        validate={"test": "pytest -q",
                  "security": {"command": "semgrep --config=auto .", "advisory": True}},
    )
    base.update(over)
    return Manifest(**base)


_MANIFEST = _manifest_obj()
