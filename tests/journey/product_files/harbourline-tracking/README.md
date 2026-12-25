# Harbourline — tracking

What is at sea: the events a sailing emits, and when it is expected to arrive.

- `tracking/events.py` — the events, by name
- `tracking/eta.py` — the expected arrival, and when a move of it is a delay worth telling

    python3 -m tracking LIS-SSZ-01 2026-05-02T08:00 2026-05-02T18:00    # sailing, told, new
