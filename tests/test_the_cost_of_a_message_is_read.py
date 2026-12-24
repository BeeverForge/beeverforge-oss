"""The cost page gives the median and the maximum cost per message of the product role's and the
Tech Lead's conversations, from the turns as they were metered; an unreported cost is not zero."""
from __future__ import annotations

import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.api.metrics_view import cost_dashboard
from beeverforge.product.role import meter
from tests.test_the_panel_is_a_chat import _function


def test_the_median_and_the_maximum_per_message_and_what_was_not_reported(tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH — the page's JavaScript cannot be executed here")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    for phase, cost in [("product_answer", 0.1), ("product_answer", 0.2), ("product_answer", 0.9),
                        ("product_answer", None), ("techlead_session", None),
                        ("product_news", 5.0)]:
        meter("acme", "claude_code", SimpleNamespace(cost_usd=cost), phase)

    data = cost_dashboard("acme")
    program = (_function("_perMessage")
               + f";console.log(JSON.stringify(_perMessage({json.dumps(data['runs'])})))")
    done = subprocess.run([node, "-e", program], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr

    assert json.loads(done.stdout) == [
        {"who": "per_product", "messages": 4, "unreported": 1, "median": 0.2, "max": 0.9},
        {"who": "per_techlead", "messages": 1, "unreported": 1, "median": None, "max": None}]
    labels = data["product"]["said"]["labels"]
    assert labels["per_median"] == "median" and labels["per_product"]
