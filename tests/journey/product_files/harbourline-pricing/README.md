# Harbourline — pricing

The freight price of a quote.

- `pricing/freight.py` — the chargeable weight, and the freight on a lane
- `pricing/surcharges.py` — what is added on top, each on its own line

    python3 -m pricing PTLIS BRSSZ 100 0.5     # lane, kilograms, cubic metres
