"""WHO WRITES THE CARDS (ADR-0061): THE TECH LEAD, AND NOBODY ELSE.

THE PRODUCT ROLE SPEAKS BUSINESS LANGUAGE AND WRITES THE REQUIREMENT. A card is technical, and
whoever writes it is the gate before the queue: the Tech Lead knows the code, so it writes every
card. One writer is one gate, and one place a badly written card can come from.

`cards.author: product`, which had the product role write them, was the way back until #1636. It
still loads, so a registry written before is not refused, and it is ignored: the registry says so
when it reads one (`ProjectRegistry._report_keys`).
"""

from __future__ import annotations

from pathlib import Path

#: The page the Tech Lead reads when it writes cards.
TECH_LEAD_WRITES = Path(__file__).resolve().parent / "instructions" / "techlead_cards.md"
