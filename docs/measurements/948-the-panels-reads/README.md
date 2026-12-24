# The panel's reads, made again with nothing changed (#948)

The real API app, one product of four sources, a board of 300 cards, and a forge stood in for
(`tests/panel_reads_bed.py`): the project says `github`, and every request a hosted forge would
get, `git ls-remote`, `fetch` and `clone` included, is counted and takes 200 ms. Repositories are
on the same disk, there is no durable engine, and the box's image is not asked of a daemon.
Medians of three runs on a shared 4-processor machine.

| read | requests before | after | seconds before | after |
|---|---:|---:|---:|---:|
| `/api/v1/projects` | 2 | 1 | 0.44 | 0.30 |
| `/api/v1/floor` | 2 | 1 | 0.44 | 0.31 |
| `/api/v1/floor/{project}` | 2 | 1 | 0.44 | 0.29 |
| `/api/factory/{project}` | 2 | 1 | 0.50 | 0.30 |
| `/api/v1/board/{project}?card=` | 5 | 5 | 1.05 | 0.63 |
| `product_status` | 3 | 2 | 0.69 | 0.64 |
| `product_requirements` | 7 | 4 | 1.54 | 0.67 |

- A checkout whose remote has not moved costs one `ls-remote` and no `fetch`.
- The requirements list reads the board once, not twice, while the documents are brought up.
- The board makes the same requests. The open card is read beside the lists, not after them.

These are not the times of the issue's deployment (2.8 to 10 s): its forge, repositories and
engine are not here. What the table holds is the number of requests, and a test keeps it
(`tests/test_a_repeated_panel_read_asks_the_forge_only_what_moved.py`).
