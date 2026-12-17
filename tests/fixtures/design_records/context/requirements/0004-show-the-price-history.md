# REQ-0004: Show the price history

**Status:** accepted

A buyer sees how a price moved over the last week. The history is read from the cache that
ADR-0002 describes, so it never shows a price older than one minute as the current one.

## Acceptance criteria

- The product page shows the last seven days of prices.
