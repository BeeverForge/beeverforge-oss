"""What a ticket the factory creates carries to land inside a tracker's scope (#105).

TRACKER-NEUTRAL, SO CORE MAY READ IT. The Jira adapter applies `scope_labels` on create and
`beeverforge doctor` compares it with the project's scope; the doctor is core and may not import a
vendor's adapter (the core/add-on ledger, docs/core/07-extensibility.md §10), so the one rule for
what a valid option is lives here, below both.
"""

from __future__ import annotations

import json


def scope_labels(raw: list[str] | str | None) -> list[str]:
    """`scope_labels` as a list of labels — `[]` when unset or blank — or a `ValueError` naming
    the option (#105). Options are strings by contract, so the list arrives as JSON
    (`'["of-api"]'`); a list handed straight to the constructor is read the same way."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return []
    try:
        labels = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        labels = None
    # A LABEL HOLDS NO SPACE: Jira refuses one on create, so every filing of the project would
    # fail (the review of #809); refused here, by name, when the tracker is built.
    if (not isinstance(labels, list) or not labels
            or not all(isinstance(x, str) and x.strip() and not any(c.isspace() for c in x.strip())
                       for x in labels)):
        raise ValueError(
            f"scope_labels {raw!r} is not a list of non-empty strings without spaces, so it is "
            f"refused — the "
            f"tickets the factory creates could not be given the labels of the scope; write it "
            f"as a JSON list in tracker.options.scope_labels, for example '[\"of-api\"]'")
    return [x.strip() for x in labels]
