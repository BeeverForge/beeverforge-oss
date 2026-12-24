"""Without a knowledge source switched on, the registry the platform writes for a project that never
named the source is, byte for byte, the one recorded under
`tests/fixtures/the_product_role_as_recorded/` (ADR-0052 D15): a user's file, off, gains no key."""

from __future__ import annotations

from tests.the_product_role_as_recorded import recorded, same, the_registry


def test_off_the_registry_is_the_recorded_one(tmp_path):
    same(the_registry(tmp_path), recorded())
