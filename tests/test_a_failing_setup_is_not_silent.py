# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.contracts import AcceptanceCriterion, Ticket


def _ticket():
    return Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])
