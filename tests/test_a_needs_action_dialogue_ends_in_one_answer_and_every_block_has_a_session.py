# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.techlead.sight import NotReady


def _blocked(ref="41", kinds=("no_check",), about=(("the report is kept",),)):
    return NotReady(ref, "Pay the scenarios", "It cannot start yet: no check of the project can "
                    "prove: the report is kept.", kinds, about)
