"""WHO IS SHOWN A PARKED CARD'S DIAGNOSIS AS IT WAS WRITTEN (`product/briefing.py`): an engineer
talking in private, and nobody else."""

from __future__ import annotations

import pytest

from beeverforge.product import briefing
from beeverforge.product.speaker import ADMIN, CLIENT, ENGINEER, Person


@pytest.mark.parametrize(("role", "private", "raw"), [
    (ENGINEER, True, True),
    (ENGINEER, False, False),
    (CLIENT, True, False),
    (ADMIN, True, False),
    (CLIENT, False, False),
], ids=["engineer-in-private", "engineer-in-a-room", "client-in-private", "admin-in-private",
        "client-in-a-room"])
def test_the_raw_diagnosis_is_an_engineer_s_in_private_and_nobody_else_s(role, private, raw):
    assert briefing.raw_for(Person(id="p", role=role), private=private) is raw
    assert briefing.raw_for(None, private=True) is False
