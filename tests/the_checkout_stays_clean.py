"""A test never leaves the metrics store in the checkout.

`metrics_db_path()` answers a file named `beeverforge-metrics.db` in the current directory when
nothing names another. A test that writes through the deployment's sink without naming one leaves
that file at the checkout's root, and a card built after it commits the binary.
"""

from __future__ import annotations

from pathlib import Path

import pytest

STORE = "beeverforge-metrics.db"


def the_guard_for(root: Path):
    """An autouse fixture failing the test that makes `STORE` appear under `root`."""

    @pytest.fixture(autouse=True)
    def _a_test_leaves_no_metrics_store_in_the_checkout(request):
        existed = (root / STORE).exists()
        yield
        if not existed and (root / STORE).exists():
            pytest.fail(
                f"{request.node.nodeid} left {STORE} in {root}: point BEEVERFORGE_METRICS_DB "
                "at a file under the test's own temporary directory", pytrace=False)

    return _a_test_leaves_no_metrics_store_in_the_checkout
