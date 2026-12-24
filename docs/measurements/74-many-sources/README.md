# What a turn of the product role spends at many sources (#74)

`tools/measure_a_turns_footprint.py window --turns 5 --copies 10|50|100` (N = 40, 200, 400), with
the fixture's maps stamped with the running version so that they are read against the code. A turn
here is what the role does before the model: sources brought up, view composed, maps and concepts
checked, the session's copy of the view made. Nothing moved, inside the freshness window: turns 2–4,
three runs, medians of 9 turns, seconds. Before and after alternated on one shared 4-processor
machine with other work on it, so compare the columns, not the last digit.

"Before" reads every file behind each map on every turn. "After" keeps a map's YES for the same map
over the same commit of its source.

| part | N = 40 before → after | N = 200 before → after | N = 400 before → after |
|---|---:|---:|---:|
| sources brought up | 0.05 → 0.04 | 0.20 → 0.23 | 0.40 → 0.42 |
| view (`compose` + `turn_view`) | 0.20 → 0.21 | 1.03 → 1.23 | 1.86 → 2.26 |
| module maps | 0.11 → 0.01 | 0.59 → 0.13 | 1.34 → 0.40 |
| concepts | 0.05 → 0.04 | 0.28 → 0.29 | 0.74 → 0.71 |
| the session's copy and the rest | 0.10 → 0.18 | 0.47 → 0.58 | 0.88 → 0.93 |
| **turn** (median of whole turns) | **0.49 → 0.49** | **2.59 → 2.30** | **5.59 → 4.73** |
| git processes / of them to a forge | 199 / 1 → 169 / 1 | 959 / 1 → 809 / 1 | 1909 / 1 → 1609 / 1 |

At 200 sources a turn with nothing moved still spends about 2 seconds before the model, most of it
linking and copying every file of every source (the view and the session's copy) and checking the
concepts, all of which grow with N.

Not in the table: the first turn (10 s at N = 200, 17–27 s at N = 400, every source cloned) and a
turn after the window (one `ls-remote` per source; 4–8 s at N = 200). The fixture's sources hold a
handful of files each; a product whose sources hold more spends more in the view and in the checks.
The fixture as published names no generator, and today's check refuses such a map before reading a
file: without the stamp the map's cost is not in the measure, which may also be so of the 0.089 s in
`docs/measurements/369-the-window/`.
