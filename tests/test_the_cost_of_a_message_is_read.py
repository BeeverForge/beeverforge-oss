"""The cost page's rows say what each message of the product role's and the Tech Lead's conversations
cost, as it was metered: a cost nobody reported is said as unreported, and is not a zero."""
from __future__ import annotations

from types import SimpleNamespace

from beeverforge.api.metrics_view import cost_dashboard
from beeverforge.product.role import meter


def test_each_message_carries_its_cost_and_whether_it_was_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    for phase, cost in [("product_answer", 0.1), ("product_answer", 0.2), ("product_answer", 0.9),
                        ("product_answer", None), ("techlead_session", None),
                        ("product_news", 5.0)]:
        meter("acme", "claude_code", SimpleNamespace(cost_usd=cost), phase)

    data = cost_dashboard("acme")

    said = {role: sorted((run["cost_reported"], run["cost_usd"]) for run in data["runs"]
                         if run["role"] == role)
            for role in ("product_answer", "techlead_session")}
    assert [cost for reported, cost in said["product_answer"] if reported] == [0.1, 0.2, 0.9]
    assert [reported for reported, _ in said["product_answer"]].count(False) == 1
    assert [reported for reported, _ in said["techlead_session"]] == [False]
    labels = data["product"]["said"]["labels"]
    assert labels["per_median"] == "median" and labels["per_product"]
