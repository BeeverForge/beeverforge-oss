"""`docs/reference/configuration.md` says how many fields the manifest has; the model is where
that number comes from."""
from __future__ import annotations

import re
from pathlib import Path

from beeverforge.contracts import Manifest

PAGE = Path(__file__).resolve().parents[1] / "docs" / "reference" / "configuration.md"

#: Fields the loader fills in itself: what a manifest writes under these names is discarded.
THE_LOADERS_OWN = ("areas_problem", "serial_paths_refused")


def test_the_number_of_fields_the_page_states_is_the_number_a_manifest_can_set():
    [stated] = re.findall(r"^(\d+) fields, \*\*all optional\*\*", PAGE.read_text(encoding="utf-8"),
                          re.MULTILINE)

    assert int(stated) == len(Manifest.model_fields) - len(THE_LOADERS_OWN)


def test_the_fields_left_out_of_that_number_are_ones_no_manifest_can_set():
    written = Manifest.model_validate({"areas_problem": "x", "serial_paths_refused": ["x", "y"]})

    assert all(not getattr(written, name) for name in THE_LOADERS_OWN)
