# Harbourline — bookings

Freight bookings for a shipping line. The product's requirements live in the context repository,
`harbourline-context`; the price is `harbourline-pricing`'s, the tracking `harbourline-tracking`'s.

- `harbourline/bookings.py` — a booking, and the quote it must rest on
- `harbourline/capacity.py` — how many kilograms a sailing has left
- `harbourline/server.py` — the HTTP service; `harbourline/store.py` keeps quotes and bookings,
  in PostgreSQL where `DATABASE_URL` names one and in memory otherwise

    python3 -m harbourline          # serves on port 8000
