Platform actions this change relies on, and how each failure is handled:

- Read the board (the pickup column, already read by `scan_todo`; no new call). A failed read returns an empty queue, as before.
- Read the running jobs (the engine's list of `JobWorkflow`s that `_within_the_projects_lane` already reads, once; the overlap hold uses the same list, so the engine is not asked again). A job holds its place until its pull request is merged or closed (ADR-0007), so "running or parked with an open PR" is this list. If the list cannot be read the lane starts nothing, as before.
- Read each running card's areas: one bounded (30 s) `get_ticket` per running card, off the event loop, only when the project's lane is above one and a card is waiting. If the read fails or times out, that card's areas are unread: the waiting card is held with a sentence that says so, nothing is started on a guess and no card is parked or moved.
- Read the project's area map from its manifest (already read by the scan). If it cannot be read, a card's areas come from the record already on it.
- Start a job: unchanged (the poller starts what the scan returns; the engine still refuses a duplicate id).
- Write the lane record the board reads (a small file in the state directory, now also carrying each overlap hold): a failed write is logged and the board says nothing, as before.

Not covered: the panel's "Scan TO-DO now" button has its own cut and does not apply the overlap hold yet. The poller does.
Default change: a project with a lane above one and no area map has `unknown` areas on every card, so it keeps one card at a time until it declares `areas:` or sets `hold_overlap: false`. Existing tests with a lane above one and cards without areas now set `hold_overlap: false`, since they are about order, dependencies or the lane.
