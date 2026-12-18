**Platform actions this change uses, and how each failure is handled** (serial paths, #1323)

- Read the board: the cards of the column (already read by the scan) and, for each running card not among them, one `get_ticket` (bounded at 30 s, off the event loop). A card that cannot be read has no serial reading (None): the card that touches a serial path waits behind it with one sentence naming the cause; nothing is parked or moved.
- Read the running jobs: the engine's list of running workflows, already read by the lane's cut (no new question to the engine).
- Read each running card's pull request through the forge: `pr_for_head` of its job branch and `changed_files` of that pull request (each bounded, off the event loop). A forge that fails, times out, or cannot list all the files gives None for that card, never "touches nothing": the card that touches a serial path waits, with the cause in its sentence. A card with no pull request yet is read by its text; a forge with no list of files is not asked.
- Read the manifest: `serial_paths` through `load_manifest` (bounded at 60 s). A glob the manifest cannot take (not a string, absolute, with `..`, unclosed bracket) loads as no paths plus a one-sentence problem, and every card with another ahead waits, saying why. A manifest that cannot be read at all leaves the hold to the areas, as #1163 did.
- Write the card's record (`held_behind` once when a wait begins, `hold_lifted` once when it ends) through the card's door, never moving or commenting the card. The latest row is read first, so a second scan writes nothing new; a record that cannot be read or written is logged and the hold stands.

**Not in the ticket as written:** the criterion calls the wait and release records "the same as #1163's overlap records", but #1163 wrote no `card_transition` rows (it only left the lane record for the board). This change adds the two events (`held_behind`, `hold_lifted`; they move nothing) and writes them for serial holds only; the area overlap hold is unchanged.

**Needs no human CI change.** No workflow file is touched.
